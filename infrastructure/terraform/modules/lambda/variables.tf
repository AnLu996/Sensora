variable "function_name" {
  description = "Lambda function identifier (without project prefix)"
  type        = string
}

variable "project" {
  type = string
}

variable "environment" {
  type = string
}

variable "source_dir" {
  description = "Directory containing the Lambda handler code"
  type        = string
}

variable "handler" {
  description = "Module.function entrypoint, e.g. handler.lambda_handler"
  type        = string
  default     = "handler.lambda_handler"
}

variable "runtime" {
  type    = string
  default = "python3.12"
}

variable "timeout" {
  type    = number
  default = 15
}

variable "memory_size" {
  type    = number
  default = 256
}

variable "role_arn" {
  description = "Lambda execution role ARN (LabRole or locally created)"
  type        = string
}

variable "environment_variables" {
  description = "Lambda environment variables"
  type        = map(string)
  default     = {}
}

variable "log_retention_days" {
  type    = number
  default = 3
}

variable "sqs_trigger_arn" {
  description = "SQS queue ARN to use as event source."
  type        = string
  default     = ""
}

variable "enable_sqs_trigger" {
  description = "Set to true to attach sqs_trigger_arn as event source (must be a literal bool, not computed)."
  type        = bool
  default     = false
}

variable "sqs_batch_size" {
  type    = number
  default = 10
}

# ── VPC config (opcional) ─────────────────────────────────────────────────────
variable "enable_vpc" {
  description = "Place this Lambda inside a VPC (requires VPC endpoints for AWS services)"
  type        = bool
  default     = false
}

variable "vpc_subnet_ids" {
  description = "Private subnet IDs when enable_vpc = true"
  type        = list(string)
  default     = []
}

variable "vpc_security_group_ids" {
  description = "Security group IDs when enable_vpc = true"
  type        = list(string)
  default     = []
}
