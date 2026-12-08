terraform {
  required_version = ">= 1.7.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

data "aws_caller_identity" "current" {}

locals {
  telemetry_bucket_name = var.telemetry_bucket_name != "" ? var.telemetry_bucket_name : "${var.project_name}-telemetry-${data.aws_caller_identity.current.account_id}-${var.aws_region}"
  common_tags = {
    Project   = var.project_name
    ManagedBy = "Terraform"
    Component = "telemetry"
  }
}

resource "aws_s3_bucket" "sentinel_logs" {
  bucket        = local.telemetry_bucket_name
  force_destroy = var.telemetry_bucket_force_destroy
  tags          = local.common_tags
}

resource "aws_s3_bucket_public_access_block" "sentinel_logs" {
  bucket = aws_s3_bucket.sentinel_logs.id

  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "sentinel_logs" {
  bucket = aws_s3_bucket.sentinel_logs.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_versioning" "sentinel_logs" {
  bucket = aws_s3_bucket.sentinel_logs.id

  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "sentinel_logs" {
  bucket = aws_s3_bucket.sentinel_logs.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "sentinel_logs" {
  bucket = aws_s3_bucket.sentinel_logs.id

  rule {
    id     = "expire-telemetry"
    status = "Enabled"

    filter {}

    expiration {
      days = var.telemetry_retention_days
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 7
    }

    noncurrent_version_expiration {
      noncurrent_days = var.telemetry_retention_days
    }
  }
}

resource "aws_s3_bucket_policy" "transport" {
  bucket = aws_s3_bucket.sentinel_logs.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.sentinel_logs.arn, "${aws_s3_bucket.sentinel_logs.arn}/*"]
      Condition = {
        Bool = {
          "aws:SecureTransport" = "false"
        }
      }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.sentinel_logs]
}

resource "aws_ecr_repository" "sentinel_repo" {
  name                 = "${var.project_name}-repo"
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = true
  }

  tags = local.common_tags
}

resource "aws_cloudwatch_log_group" "firehose" {
  name              = "/aws/firehose/${var.project_name}-telemetry"
  retention_in_days = 14
  tags              = local.common_tags
}

resource "aws_cloudwatch_log_stream" "firehose" {
  name           = "S3Delivery"
  log_group_name = aws_cloudwatch_log_group.firehose.name
}

resource "aws_iam_role" "firehose" {
  name = "${var.project_name}-firehose-delivery"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "firehose.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
  tags = local.common_tags
}

resource "aws_iam_role_policy" "firehose_delivery" {
  name = "${var.project_name}-firehose-delivery"
  role = aws_iam_role.firehose.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "S3BucketMetadata"
        Effect   = "Allow"
        Action   = ["s3:GetBucketLocation", "s3:ListBucket", "s3:ListBucketMultipartUploads"]
        Resource = [aws_s3_bucket.sentinel_logs.arn]
      },
      {
        Sid      = "S3ObjectDelivery"
        Effect   = "Allow"
        Action   = ["s3:AbortMultipartUpload", "s3:GetObject", "s3:PutObject"]
        Resource = [
          "${aws_s3_bucket.sentinel_logs.arn}/inference/*",
          "${aws_s3_bucket.sentinel_logs.arn}/errors/*"
        ]
      },
      {
        Sid      = "CloudWatchDeliveryLogs"
        Effect   = "Allow"
        Action   = ["logs:PutLogEvents"]
        Resource = [aws_cloudwatch_log_stream.firehose.arn]
      }
    ]
  })
}

resource "aws_kinesis_firehose_delivery_stream" "sentinel_telemetry" {
  name        = "${var.project_name}-telemetry"
  destination = "extended_s3"
  tags        = local.common_tags

  server_side_encryption {
    enabled  = true
    key_type = "AWS_OWNED_CMK"
  }

  extended_s3_configuration {
    role_arn           = aws_iam_role.firehose.arn
    bucket_arn         = aws_s3_bucket.sentinel_logs.arn
    buffering_interval = 60
    buffering_size     = 5
    compression_format = "GZIP"

    prefix              = "inference/year=!{timestamp:yyyy}/month=!{timestamp:MM}/day=!{timestamp:dd}/hour=!{timestamp:HH}/"
    error_output_prefix = "errors/!{firehose:error-output-type}/year=!{timestamp:yyyy}/month=!{timestamp:MM}/day=!{timestamp:dd}/"

    cloudwatch_logging_options {
      enabled         = true
      log_group_name  = aws_cloudwatch_log_group.firehose.name
      log_stream_name = aws_cloudwatch_log_stream.firehose.name
    }
  }

  depends_on = [
    aws_iam_role_policy.firehose_delivery,
    aws_s3_bucket_policy.transport,
    aws_s3_bucket_ownership_controls.sentinel_logs,
    aws_s3_bucket_versioning.sentinel_logs,
    aws_s3_bucket_server_side_encryption_configuration.sentinel_logs,
    aws_s3_bucket_lifecycle_configuration.sentinel_logs
  ]
}

resource "aws_iam_policy" "firehose_writer" {
  name        = "${var.project_name}-firehose-writer"
  description = "Allows SentinelAI ingestion workloads to publish telemetry to Amazon Data Firehose."
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid      = "PublishSentinelTelemetry"
      Effect   = "Allow"
      Action   = ["firehose:PutRecord", "firehose:PutRecordBatch"]
      Resource = [aws_kinesis_firehose_delivery_stream.sentinel_telemetry.arn]
    }]
  })
  tags = local.common_tags
}
