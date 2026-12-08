# Opt-in IRSA binding to an existing EKS IAM OIDC provider.
locals {
  eks_oidc_issuer = var.eks_workload_identity == null ? "" : split("oidc-provider/", var.eks_workload_identity.provider_arn)[1]
}

resource "aws_iam_role" "outbox_irsa" {
  count = var.eks_workload_identity == null ? 0 : 1
  name  = "${var.project_name}-outbox-irsa"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = var.eks_workload_identity.provider_arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = {
          "${local.eks_oidc_issuer}:aud" = "sts.amazonaws.com"
          "${local.eks_oidc_issuer}:sub" = "system:serviceaccount:${var.eks_workload_identity.namespace}:sentinel-outbox-worker"
        }
      }
    }]
  })

  lifecycle {
    precondition {
      condition     = split(":", var.eks_workload_identity.provider_arn)[4] == data.aws_caller_identity.current.account_id
      error_message = "The EKS OIDC provider must belong to the current AWS account."
    }
  }

  tags = local.common_tags
}

resource "aws_iam_role_policy_attachment" "outbox_irsa" {
  count      = var.eks_workload_identity == null ? 0 : 1
  role       = aws_iam_role.outbox_irsa[0].name
  policy_arn = aws_iam_policy.firehose_writer.arn
}

output "outbox_irsa_role_arn" {
  description = "Optional IAM role ARN for the exact sentinel-outbox-worker service account."
  value       = one(aws_iam_role.outbox_irsa[*].arn)
}
