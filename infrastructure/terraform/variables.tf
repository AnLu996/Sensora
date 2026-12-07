variable "aws_region" {
  description = "AWS region"
  type        = string
  default     = "us-east-1"
}

variable "aws_endpoint_url" {
  description = "Override AWS endpoint (LocalStack). Leave empty for real AWS."
  type        = string
  default     = ""
}

variable "environment" {
  description = "Deployment environment (local | academy)"
  type        = string
  default     = "local"

  validation {
    condition     = contains(["local", "academy"], var.environment)
    error_message = "environment must be 'local' or 'academy'."
  }
}

variable "project" {
  description = "Project prefix for resource names"
  type        = string
  default     = "campuspulse"
}

# ── IAM ──────────────────────────────────────────────────────────────────────
variable "lab_role_arn" {
  description = "ARN of the existing LabRole (AWS Academy). Leave empty to create a local role (LocalStack)."
  type        = string
  default     = ""
}

# ── DynamoDB ──────────────────────────────────────────────────────────────────
variable "dynamodb_table_name" {
  description = "DynamoDB table name for events"
  type        = string
  default     = "campuspulse-events"
}

variable "dynamodb_ttl_days" {
  description = "Event TTL in days"
  type        = number
  default     = 7
}

# ── SQS ───────────────────────────────────────────────────────────────────────
variable "sqs_queue_name" {
  description = "Main SQS queue name"
  type        = string
  default     = "campuspulse-events"
}

variable "sqs_dlq_name" {
  description = "Dead-letter queue name"
  type        = string
  default     = "campuspulse-events-dlq"
}

variable "sqs_max_receive_count" {
  description = "Number of receives before sending to DLQ"
  type        = number
  default     = 3
}

variable "sqs_visibility_timeout" {
  description = "SQS visibility timeout in seconds (must be >= Lambda timeout)"
  type        = number
  default     = 120
}

# ── Lambda ────────────────────────────────────────────────────────────────────
variable "lambda_timeout" {
  description = "Default Lambda timeout in seconds"
  type        = number
  default     = 15
}

variable "lambda_memory" {
  description = "Default Lambda memory in MB"
  type        = number
  default     = 256
}

variable "lambda_log_retention_days" {
  description = "CloudWatch log retention in days"
  type        = number
  default     = 3
}

variable "cloud_functions_path" {
  description = "Relative path to the cloud/functions directory from the terraform root"
  type        = string
  default     = "../../cloud/functions"
}

# ── VPC ───────────────────────────────────────────────────────────────────────
variable "create_vpc" {
  description = "Create a dedicated VPC (true for AWS Academy, false for LocalStack)"
  type        = bool
  default     = false
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "public_subnet_cidrs" {
  description = "CIDR blocks for public subnets (one per AZ)"
  type        = list(string)
  default     = ["10.0.1.0/24", "10.0.2.0/24"]
}

variable "private_subnet_cidrs" {
  description = "CIDR blocks for private subnets (one per AZ)"
  type        = list(string)
  default     = ["10.0.10.0/24", "10.0.20.0/24"]
}

variable "availability_zones" {
  description = "AZs for subnets (must match subnet count)"
  type        = list(string)
  default     = ["us-east-1a", "us-east-1b"]
}

variable "enable_nat_gateway" {
  description = "Create NAT Gateway for private subnet egress"
  type        = bool
  default     = true
}

# ── EKS ───────────────────────────────────────────────────────────────────────
variable "kubernetes_version" {
  type    = string
  default = "1.31"
}

variable "eks_instance_type" {
  type    = string
  default = "t3.medium"
}

variable "eks_min_size" {
  type    = number
  default = 1
}

variable "eks_max_size" {
  type    = number
  default = 3
}

variable "eks_desired_size" {
  type    = number
  default = 2
}

# ── Alertas y autenticación ──────────────────────────────────────────────────
# Pasar por entorno (TF_VAR_alert_email, TF_VAR_api_key); no escribirlos en el repo.
variable "alert_email" {
  description = "Correo que recibe las alertas SNS. Vacío = sin suscripción."
  type        = string
  default     = ""
}

variable "api_key" {
  description = "Clave exigida en la cabecera x-api-key. Vacío = API sin autenticación."
  type        = string
  default     = ""
}
