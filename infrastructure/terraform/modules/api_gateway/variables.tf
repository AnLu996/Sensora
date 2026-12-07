variable "project" {
  type = string
}

variable "environment" {
  type = string
}

variable "aws_region" {
  type = string
}

variable "ingest_invoke_arn" {
  type = string
}

variable "ingest_function_name" {
  type = string
}

variable "query_invoke_arn" {
  type = string
}

variable "query_function_name" {
  type = string
}

variable "cloud_rules_invoke_arn" {
  type = string
}

variable "cloud_rules_function_name" {
  type = string
}

variable "predict_invoke_arn" {
  type = string
}

variable "predict_function_name" {
  type = string
}

variable "api_key" {
  type    = string
  default = ""
}

variable "authorizer_invoke_arn" {
  type    = string
  default = ""
}

variable "authorizer_function_name" {
  type    = string
  default = ""
}
