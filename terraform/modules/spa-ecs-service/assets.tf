# Archive of the SPA's hashed JS and CSS files.
#
# Each container image holds only its own build. Open tabs still ask for the
# previous build's files after a deploy, and during a rollout either container may
# be asked for the other's. nginx falls back to this bucket for files it lacks
# (see web/nginx.conf); web-build.yml fills it before each deploy.
#
# The bucket name is repeated in web/nginx.conf and web-build.yml.

# Private subnets reach S3 through this address (see common/fck-nat.tf).
data "aws_eip" "nat" {
  tags = {
    Name = "${var.project_name}-fck-nat-eip"
  }
}

resource "aws_s3_bucket" "assets" {
  bucket        = "${var.project_name}-spa-assets-${var.environment}"
  force_destroy = false

  tags = {
    Name = "${var.project_name}-spa-assets-${var.environment}"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "assets" {
  bucket = aws_s3_bucket.assets.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_ownership_controls" "assets" {
  bucket = aws_s3_bucket.assets.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_public_access_block" "assets" {
  bucket                  = aws_s3_bucket.assets.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = true
  restrict_public_buckets = true
}

# Every deploy uploads the outgoing build again, so the 90 days run from when a
# build was replaced, not from when it was made.
resource "aws_s3_bucket_lifecycle_configuration" "assets" {
  bucket = aws_s3_bucket.assets.id

  rule {
    id     = "expire-superseded-builds"
    status = "Enabled"

    filter {}

    expiration {
      days = 90
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }
  }
}

# nginx sends unsigned requests, so access is by network. The second statement
# isn't used today: it keeps reads working if an S3 endpoint is ever attached to
# the private subnets, when requests would stop coming from the NAT address.
resource "aws_s3_bucket_policy" "assets" {
  bucket = aws_s3_bucket.assets.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "ReadFromNatAddress"
        Effect    = "Allow"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.assets.arn}/assets/*"
        Condition = {
          IpAddress = { "aws:SourceIp" = "${data.aws_eip.nat.public_ip}/32" }
        }
      },
      {
        Sid       = "ReadFromVpcEndpoint"
        Effect    = "Allow"
        Principal = "*"
        Action    = "s3:GetObject"
        Resource  = "${aws_s3_bucket.assets.arn}/assets/*"
        Condition = {
          StringEquals = { "aws:SourceVpc" = var.vpc_id }
        }
      }
    ]
  })

  depends_on = [aws_s3_bucket_public_access_block.assets]
}
