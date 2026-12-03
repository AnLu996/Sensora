variable "project"     { type = string }
variable "environment" { type = string }

variable "repositories" {
  description = "List of ECR repository names to create"
  type        = list(string)
  default     = ["fog", "control-plane"]
}

variable "image_count_to_keep" {
  description = "Number of latest images to retain per repo"
  type        = number
  default     = 5
}
