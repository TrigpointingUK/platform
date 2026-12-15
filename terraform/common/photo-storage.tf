# Photo soft delete: hide objects by tag, enforced by S3 itself
#
# A deleted photo's objects (original, thumbnail and every _rN revision) are tagged
# state=deleted. The bucket policies below deny reads of tagged objects to anyone
# outside this AWS account: anonymous browsers, direct S3 links in forum and wiki
# posts, and CloudFront (which reaches the buckets anonymously, see photos-cdn.tf).
# Removing the tag restores the photo. Requests signed by this account (the API's
# task role, presigned URLs, operators) are unaffected, so a hidden photo can still
# be reviewed and restored.
#
# An explicit Deny overrides both the per-object public-read ACLs used in production
# and the PublicRead bucket policy used in staging, so one mechanism works for both.
#
# The tag is applied per object version, so a version that later becomes noncurrent
# (after a hard delete adds a delete marker) stays denied as well.
#
# The buckets predate Terraform and are deliberately not imported; only their
# policies are managed here, the same way s3-access-logs.tf manages their logging.
# aws_s3_bucket_policy replaces the whole policy, so any statement the bucket needs
# must be listed here.

locals {
  photo_hidden_tag_key   = "state"
  photo_hidden_tag_value = "deleted"

  deny_hidden_photo_reads = {
    for env, cfg in local.photos_cdn : env => {
      Sid       = "DenyReadsOfHiddenPhotosOutsideAccount"
      Effect    = "Deny"
      Principal = "*"
      Action    = ["s3:GetObject", "s3:GetObjectVersion"]
      Resource  = "arn:aws:s3:::${cfg.bucket}/*"
      Condition = {
        StringEquals = {
          "s3:ExistingObjectTag/${local.photo_hidden_tag_key}" = local.photo_hidden_tag_value
        }
        # Anonymous requests carry no aws:PrincipalAccount, and a negated operator
        # matches a missing key, so they are denied too.
        StringNotEquals = {
          "aws:PrincipalAccount" = data.aws_caller_identity.current.account_id
        }
      }
    }
  }
}

# Production objects are public through per-object ACLs, so the policy only adds the deny.
resource "aws_s3_bucket_policy" "photos_production" {
  bucket = local.photos_cdn.production.bucket
  policy = jsonencode({
    Version   = "2012-10-17"
    Statement = [local.deny_hidden_photo_reads.production]
  })
}

# Staging objects are public through this bucket policy. The PublicRead statement is
# carried over unchanged from the policy that existed before Terraform managed it.
resource "aws_s3_bucket_policy" "photos_staging" {
  bucket = local.photos_cdn.staging.bucket
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "PublicRead"
        Effect    = "Allow"
        Principal = "*"
        Action    = ["s3:GetObject", "s3:GetObjectVersion"]
        Resource  = "arn:aws:s3:::${local.photos_cdn.staging.bucket}/*"
      },
      local.deny_hidden_photo_reads.staging,
    ]
  })
}

# Cloudflare API token for purging photo URLs from the edge cache after a photo is
# hidden or restored. Create the token by hand in the Cloudflare dashboard with the
# single permission Zone > Cache Purge > Purge, scoped to the trigpointing.uk and
# trigpointing.me zones, then store it:
#
#   aws secretsmanager put-secret-value \
#     --secret-id trigpointing-photo-cdn-purge \
#     --secret-string '{"cloudflare_api_token":"<token>"}'
#
# Until then the API logs a warning on each purge and carries on; CloudFront is still
# invalidated, and the origin already refuses hidden objects.
resource "aws_secretsmanager_secret" "photo_cdn_purge" {
  name        = "trigpointing-photo-cdn-purge"
  description = "Cloudflare API token (Cache Purge only) used by the API to purge hidden photos"

  tags = {
    Name = "trigpointing-photo-cdn-purge"
  }
}

resource "aws_secretsmanager_secret_version" "photo_cdn_purge" {
  secret_id = aws_secretsmanager_secret.photo_cdn_purge.id
  secret_string = jsonencode({
    cloudflare_api_token = ""
  })

  # The real token is set by hand (see above); never overwrite it.
  lifecycle {
    ignore_changes = [secret_string]
  }
}

# ECS injects the token into the API container, so the execution role reads it.
resource "aws_iam_role_policy" "ecs_task_execution_photo_cdn_purge" {
  name = "${var.project_name}-photo-cdn-purge-secret"
  role = aws_iam_role.ecs_task_execution_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.photo_cdn_purge.arn
      }
    ]
  })
}

# What the API task may do to hide, restore and purge photos. Deliberately excludes
# s3:DeleteObjectVersion, s3:PutLifecycleConfiguration and s3:PutBucketPolicy: in the
# versioned photo buckets the API can add delete markers and tags but can never
# destroy a stored version, so anything it does can be undone.
resource "aws_iam_role_policy" "ecs_task_photo_storage" {
  name = "${var.project_name}-photo-storage"
  role = aws_iam_role.ecs_task_role.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid    = "TagPhotoObjects"
        Effect = "Allow"
        Action = [
          "s3:GetObjectTagging",
          "s3:PutObjectTagging",
          "s3:DeleteObjectTagging",
        ]
        Resource = [for cfg in local.photos_cdn : "arn:aws:s3:::${cfg.bucket}/*"]
      },
      {
        Sid      = "InvalidatePhotoCdn"
        Effect   = "Allow"
        Action   = ["cloudfront:CreateInvalidation", "cloudfront:GetInvalidation"]
        Resource = [for d in aws_cloudfront_distribution.photos : d.arn]
      },
    ]
  })
}
