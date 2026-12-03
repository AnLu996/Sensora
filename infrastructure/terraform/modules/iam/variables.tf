variable "project" {
  type = string
}

variable "environment" {
  type = string
}

variable "lab_role_arn" {
  description = "Existing LabRole ARN. Empty string = create local role for LocalStack."
  type        = string
  default     = ""
}

variable "dynamodb_table_arn" {
  type = string
}

variable "sqs_queue_arn" {
  type = string
}

variable "sqs_dlq_arn" {
  type = string
}
