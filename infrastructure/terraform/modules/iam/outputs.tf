output "role_arn" {
  description = "ARN of the Lambda execution role (LabRole or locally created)"
  value       = var.lab_role_arn != "" ? var.lab_role_arn : aws_iam_role.lambda_local[0].arn
}

output "dynamodb_policy_arn" {
  value = length(aws_iam_policy.dynamodb) > 0 ? aws_iam_policy.dynamodb[0].arn : ""
}

output "sqs_policy_arn" {
  value = length(aws_iam_policy.sqs) > 0 ? aws_iam_policy.sqs[0].arn : ""
}
