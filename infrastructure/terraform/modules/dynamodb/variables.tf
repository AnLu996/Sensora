variable "table_name" {
  type = string
}

variable "ttl_days" {
  type    = number
  default = 7
}

variable "project" {
  type = string
}

variable "environment" {
  type = string
}
