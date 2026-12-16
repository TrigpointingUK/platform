# Account-wide CloudTrail trail (originally created by hand in the console;
# imported into Terraform so the event selectors are reviewed like everything else).
#
# Cost note: S3 data events are billed per event, and CloudTrail ingestion and
# CloudWatch Logs processing bill again on the same volume. In Dec 2026 an rclone
# backup of the photos bucket made ~2.2M read events in a day and added ~$25 to
# the bill. The data-event selector is therefore limited to WRITE events
# (PutObject, DeleteObject, tagging, ...), which are the ones worth auditing and
# are low volume. Read attribution comes from S3 server access logging
# (s3-access-logs.tf), which is not billed per request.
#
# The log-delivery buckets are excluded: their writes are our own logging noise.

import {
  to = aws_cloudtrail.management_events
  id = "arn:aws:cloudtrail:eu-west-1:534526983272:trail/management-events"
}

resource "aws_cloudtrail" "management_events" {
  name                          = "management-events"
  s3_bucket_name                = "aws-cloudtrail-logs-534526983272-97df3058"
  include_global_service_events = true
  is_multi_region_trail         = true
  enable_log_file_validation    = false
  cloud_watch_logs_group_arn    = "arn:aws:logs:eu-west-1:534526983272:log-group:aws-cloudtrail-logs-534526983272-9126bf0d:*"
  cloud_watch_logs_role_arn     = "arn:aws:iam::534526983272:role/service-role/CloudTrailRoleForCloudWatchLogs"

  advanced_event_selector {
    name = "S3 object write events"

    field_selector {
      field  = "eventCategory"
      equals = ["Data"]
    }
    field_selector {
      field  = "resources.type"
      equals = ["AWS::S3::Object"]
    }
    field_selector {
      field  = "readOnly"
      equals = ["false"]
    }
    field_selector {
      field = "resources.ARN"
      not_starts_with = [
        "arn:aws:s3:::trigpointinguk-s3-access-logs/",
        "arn:aws:s3:::aws-cloudtrail-logs-534526983272-97df3058/",
      ]
    }
  }

  advanced_event_selector {
    name = "Management events selector"

    field_selector {
      field  = "eventCategory"
      equals = ["Management"]
    }
  }

  insight_selector {
    insight_type = "ApiCallRateInsight"
  }
  insight_selector {
    insight_type = "ApiErrorRateInsight"
  }
}
