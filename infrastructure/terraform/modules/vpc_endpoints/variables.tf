variable "project" { type = string }
variable "environment" { type = string }

variable "vpc_id" {
  description = "VPC where endpoints are created"
  type        = string
}

variable "vpc_cidr" {
  description = "VPC CIDR — used to allow inbound 443 to interface endpoints"
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnets for interface endpoint ENIs"
  type        = list(string)
}

variable "private_route_table_id" {
  description = "Private route table for DynamoDB gateway endpoint association"
  type        = string
}

variable "aws_region" {
  type    = string
  default = "us-east-1"
}
