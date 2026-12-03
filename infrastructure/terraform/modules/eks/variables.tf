variable "project"     { type = string }
variable "environment" { type = string }

variable "kubernetes_version" {
  type    = string
  default = "1.31"
}

variable "cluster_role_arn" {
  description = "IAM role for the EKS control plane (LabRole)"
  type        = string
}

variable "node_role_arn" {
  description = "IAM role for worker nodes (LabRole)"
  type        = string
}

variable "subnet_ids" {
  description = "Subnets for the EKS control plane (at least 2 AZs)"
  type        = list(string)
}

variable "private_subnet_ids" {
  description = "Private subnets for worker nodes"
  type        = list(string)
}

variable "cluster_sg_id" {
  description = "Security group for the EKS control plane"
  type        = string
}

variable "instance_type" {
  type    = string
  default = "t3.medium"
}

variable "min_size" {
  type    = number
  default = 1
}

variable "max_size" {
  type    = number
  default = 3
}

variable "desired_size" {
  type    = number
  default = 2
}

