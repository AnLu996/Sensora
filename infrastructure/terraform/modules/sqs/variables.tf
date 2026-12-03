variable "queue_name" {
  type = string
}

variable "dlq_name" {
  type = string
}

variable "max_receive_count" {
  type    = number
  default = 3
}

variable "visibility_timeout" {
  description = "Must be >= Lambda timeout"
  type        = number
  default     = 120
}

variable "message_retention_seconds" {
  type    = number
  default = 86400  # 1 day
}

variable "project" {
  type = string
}

variable "environment" {
  type = string
}
