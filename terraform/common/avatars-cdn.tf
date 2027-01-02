# Avatar delivery: browser -> CloudFlare (proxied) -> CloudFront -> S3, for the
# same reasons as photos (see photos-cdn.tf). Served straight from S3, avatars took
# about 150 ms each, and the slowest twentieth over 600 ms.
#
# One hostname serves both environments, because staging and production share the
# avatars bucket.
#
# Avatars are overwritten in place (U00001.jpg), unlike photos, so CloudFront keeps
# no copy. CloudFlare caches them for a day (rule in production/cache_rules.tf) and
# the production API purges the URL when an avatar is replaced or deleted.

locals {
  avatars_hostname = "avatars.trigpointing.uk"
}

resource "aws_acm_certificate" "avatars" {
  provider = aws.us_east_1

  domain_name       = local.avatars_hostname
  validation_method = "DNS"

  lifecycle {
    create_before_destroy = true
  }
}

# Unproxied, or ACM would never see the record
resource "cloudflare_dns_record" "avatars_cert_validation" {
  zone_id = data.cloudflare_zones.production.result[0].id
  name    = trimsuffix(tolist(aws_acm_certificate.avatars.domain_validation_options)[0].resource_record_name, ".")
  content = trimsuffix(tolist(aws_acm_certificate.avatars.domain_validation_options)[0].resource_record_value, ".")
  type    = tolist(aws_acm_certificate.avatars.domain_validation_options)[0].resource_record_type
  proxied = false
  ttl     = 60

  comment = "ACM DNS validation for avatar CDN - managed by Terraform"
}

resource "aws_acm_certificate_validation" "avatars" {
  provider = aws.us_east_1

  certificate_arn         = aws_acm_certificate.avatars.arn
  validation_record_fqdns = [cloudflare_dns_record.avatars_cert_validation.name]
}

data "aws_cloudfront_cache_policy" "caching_disabled" {
  name = "Managed-CachingDisabled"
}

resource "aws_cloudfront_distribution" "avatars" {
  enabled         = true
  comment         = "TrigpointingUK avatars"
  aliases         = [local.avatars_hostname]
  price_class     = "PriceClass_100" # NA + Europe; the audience is overwhelmingly UK
  is_ipv6_enabled = true
  http_version    = "http2and3"

  origin {
    origin_id   = aws_s3_bucket.avatars.id
    domain_name = aws_s3_bucket.avatars.bucket_regional_domain_name

    # Objects are publicly readable through their ACLs, so no origin access
    # control is needed
    custom_origin_config {
      origin_protocol_policy = "https-only"
      http_port              = 80
      https_port             = 443
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id       = aws_s3_bucket.avatars.id
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    compress               = false # JPEGs don't compress
    cache_policy_id        = data.aws_cloudfront_cache_policy.caching_disabled.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.avatars.certificate_arn
    ssl_support_method       = "sni-only"
    minimum_protocol_version = "TLSv1.2_2021"
  }
}

resource "cloudflare_dns_record" "avatars" {
  zone_id = data.cloudflare_zones.production.result[0].id
  name    = "avatars"
  content = aws_cloudfront_distribution.avatars.domain_name
  type    = "CNAME"
  proxied = true # Enable CloudFlare proxy (orange cloud)
  ttl     = 1    # Auto TTL when proxied

  comment = "Avatar CDN (CloudFront) behind CloudFlare cache - managed by Terraform"
}
