mock_provider "aws" {
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
      arn        = "arn:aws:iam::123456789012:role/ci"
      user_id    = "ci"
    }
  }

  mock_resource "aws_iam_role" {
    defaults = {
      arn = "arn:aws:iam::123456789012:role/sentinelai-firehose-delivery"
    }
  }

  mock_resource "aws_iam_policy" {
    defaults = {
      arn = "arn:aws:iam::123456789012:policy/sentinelai-firehose-writer"
    }
  }

  mock_resource "aws_s3_bucket" {
    defaults = {
      arn = "arn:aws:s3:::sentinelai-telemetry-123456789012-us-east-1"
    }
  }

  mock_resource "aws_cloudwatch_log_stream" {
    defaults = {
      arn = "arn:aws:logs:us-east-1:123456789012:log-group:/aws/firehose/sentinelai-telemetry:log-stream:S3Delivery"
    }
  }

  mock_resource "aws_kinesis_firehose_delivery_stream" {
    defaults = {
      arn = "arn:aws:firehose:us-east-1:123456789012:deliverystream/sentinelai-telemetry"
    }
  }
}

run "private_encrypted_telemetry" {
  command = apply

  assert {
    condition     = aws_s3_bucket_public_access_block.sentinel_logs.block_public_acls && aws_s3_bucket_public_access_block.sentinel_logs.block_public_policy && aws_s3_bucket_public_access_block.sentinel_logs.ignore_public_acls && aws_s3_bucket_public_access_block.sentinel_logs.restrict_public_buckets
    error_message = "All four S3 public access protections must remain enabled."
  }

  assert {
    condition     = !aws_s3_bucket.sentinel_logs.force_destroy && one(aws_s3_bucket_versioning.sentinel_logs.versioning_configuration).status == "Enabled"
    error_message = "Default bucket must be versioned and protected against forced deletion."
  }

  assert {
    condition     = one(aws_s3_bucket_ownership_controls.sentinel_logs.rule).object_ownership == "BucketOwnerEnforced" && one(one(aws_s3_bucket_server_side_encryption_configuration.sentinel_logs.rule).apply_server_side_encryption_by_default).sse_algorithm == "AES256"
    error_message = "Bucket ownership and encryption must remain enforced."
  }

  assert {
    condition     = one(aws_kinesis_firehose_delivery_stream.sentinel_telemetry.server_side_encryption).enabled && one(aws_kinesis_firehose_delivery_stream.sentinel_telemetry.server_side_encryption).key_type == "AWS_OWNED_CMK"
    error_message = "Direct PUT stream encryption must be enabled."
  }

  assert {
    condition     = one(jsondecode(aws_s3_bucket_policy.transport.policy).Statement).Effect == "Deny" && one(jsondecode(aws_s3_bucket_policy.transport.policy).Statement).Condition.Bool["aws:SecureTransport"] == "false" && toset(one(jsondecode(aws_s3_bucket_policy.transport.policy).Statement).Resource) == toset([aws_s3_bucket.sentinel_logs.arn, "${aws_s3_bucket.sentinel_logs.arn}/*"]) && one(jsondecode(aws_s3_bucket_policy.transport.policy).Statement).Principal == "*" && one(jsondecode(aws_s3_bucket_policy.transport.policy).Statement).Action == "s3:*"
    error_message = "Bucket policy must deny all insecure bucket and object requests."
  }

  assert {
    condition     = toset(one(jsondecode(aws_iam_policy.firehose_writer.policy).Statement).Action) == toset(["firehose:PutRecord", "firehose:PutRecordBatch"]) && toset(one(jsondecode(aws_iam_policy.firehose_writer.policy).Statement).Resource) == toset([aws_kinesis_firehose_delivery_stream.sentinel_telemetry.arn]) && one(jsondecode(aws_iam_policy.firehose_writer.policy).Statement).Effect == "Allow"
    error_message = "Writer policy must allow only publishing to the designated stream."
  }

  assert {
    condition     = length(jsondecode(aws_iam_role_policy.firehose_delivery.policy).Statement) == 3 && alltrue([for s in jsondecode(aws_iam_role_policy.firehose_delivery.policy).Statement : s.Effect == "Allow"]) && toset(flatten([for s in jsondecode(aws_iam_role_policy.firehose_delivery.policy).Statement : s.Action])) == toset(["s3:GetBucketLocation", "s3:ListBucket", "s3:ListBucketMultipartUploads", "s3:AbortMultipartUpload", "s3:GetObject", "s3:PutObject", "logs:PutLogEvents"])
    error_message = "Delivery role must contain only the required S3 and logging actions."
  }

  assert {
    condition     = toset(one([for s in jsondecode(aws_iam_role_policy.firehose_delivery.policy).Statement : s.Resource if s.Sid == "S3ObjectDelivery"])) == toset(["${aws_s3_bucket.sentinel_logs.arn}/inference/*", "${aws_s3_bucket.sentinel_logs.arn}/errors/*"]) && toset(one([for s in jsondecode(aws_iam_role_policy.firehose_delivery.policy).Statement : s.Resource if s.Sid == "S3BucketMetadata"])) == toset([aws_s3_bucket.sentinel_logs.arn]) && toset(one([for s in jsondecode(aws_iam_role_policy.firehose_delivery.policy).Statement : s.Resource if s.Sid == "CloudWatchDeliveryLogs"])) == toset([aws_cloudwatch_log_stream.firehose.arn])
    error_message = "Delivery resources must be restricted to the bucket, designated prefixes and exact log stream."
  }

  assert {
    condition     = one(jsondecode(aws_iam_role.firehose.assume_role_policy).Statement).Principal.Service == "firehose.amazonaws.com" && one(jsondecode(aws_iam_role.firehose.assume_role_policy).Statement).Action == "sts:AssumeRole"
    error_message = "The delivery role must trust Firehose only."
  }

  assert {
    condition     = one(one(aws_s3_bucket_lifecycle_configuration.sentinel_logs.rule).abort_incomplete_multipart_upload).days_after_initiation == 7 && one(one(aws_s3_bucket_lifecycle_configuration.sentinel_logs.rule).expiration).days == 30 && one(one(aws_s3_bucket_lifecycle_configuration.sentinel_logs.rule).noncurrent_version_expiration).noncurrent_days == 30
    error_message = "Retention and abandoned multipart cleanup must remain bounded by default."
  }
}

run "reject_invalid_retention" {
  command = plan

  variables {
    telemetry_retention_days = 0
  }

  expect_failures = [var.telemetry_retention_days]
}

run "reject_invalid_project" {
  command = plan

  variables {
    project_name = "BAD/Name"
  }

  expect_failures = [var.project_name]
}

run "irsa_default_disabled" {
  command = plan

  assert {
    condition     = length(aws_iam_role.outbox_irsa) == 0 && length(aws_iam_role_policy_attachment.outbox_irsa) == 0
    error_message = "Default deployment must not create an EKS workload identity."
  }
}

run "irsa_exact_subject" {
  command = apply

  variables {
    eks_workload_identity = {
      provider_arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.us-east-1.amazonaws.com/id/EXAMPLE"
      namespace    = "sentinel-delivery"
    }
  }

  assert {
    condition     = one(jsondecode(aws_iam_role.outbox_irsa[0].assume_role_policy).Statement).Principal.Federated == "arn:aws:iam::123456789012:oidc-provider/oidc.eks.us-east-1.amazonaws.com/id/EXAMPLE" && one(jsondecode(aws_iam_role.outbox_irsa[0].assume_role_policy).Statement).Action == "sts:AssumeRoleWithWebIdentity"
    error_message = "IRSA trust must identify one federated provider."
  }

  assert {
    condition     = tomap(one(jsondecode(aws_iam_role.outbox_irsa[0].assume_role_policy).Statement).Condition.StringEquals) == tomap({ "oidc.eks.us-east-1.amazonaws.com/id/EXAMPLE:aud" = "sts.amazonaws.com", "oidc.eks.us-east-1.amazonaws.com/id/EXAMPLE:sub" = "system:serviceaccount:sentinel-delivery:sentinel-outbox-worker" })
    error_message = "IRSA trust must match exact audience and service account, without wildcard."
  }

  assert {
    condition     = aws_iam_role_policy_attachment.outbox_irsa[0].policy_arn == aws_iam_policy.firehose_writer.arn
    error_message = "IRSA must attach only the Firehose publisher policy."
  }
}

run "reject_cross_account_provider" {
  command = plan

  variables {
    eks_workload_identity = {
      provider_arn = "arn:aws:iam::999999999999:oidc-provider/oidc.eks.us-east-1.amazonaws.com/id/EXAMPLE"
      namespace    = "sentinel-delivery"
    }
  }

  expect_failures = [aws_iam_role.outbox_irsa]
}

run "reject_wildcard_namespace" {
  command = plan

  variables {
    eks_workload_identity = {
      provider_arn = "arn:aws:iam::123456789012:oidc-provider/oidc.eks.us-east-1.amazonaws.com/id/EXAMPLE"
      namespace    = "*"
    }
  }

  expect_failures = [var.eks_workload_identity]
}
