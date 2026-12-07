# AWS Academy — us-east-1
environment      = "academy"
aws_region       = "us-east-1"
aws_endpoint_url = ""

lab_role_arn = "arn:aws:iam::266903886771:role/LabRole"

# ── VPC ───────────────────────────────────────────────────────────────────────
create_vpc           = true
vpc_cidr             = "10.0.0.0/16"
public_subnet_cidrs  = ["10.0.1.0/24", "10.0.2.0/24"]
private_subnet_cidrs = ["10.0.10.0/24", "10.0.20.0/24"]
availability_zones   = ["us-east-1a", "us-east-1b"]
enable_nat_gateway   = true

# ── DynamoDB ──────────────────────────────────────────────────────────────────
dynamodb_table_name   = "campuspulse-events"
dynamodb_ttl_days     = 7

# ── SQS ───────────────────────────────────────────────────────────────────────
sqs_queue_name        = "campuspulse-events"
sqs_dlq_name          = "campuspulse-events-dlq"
sqs_max_receive_count = 3
sqs_visibility_timeout = 120

# ── Lambda ────────────────────────────────────────────────────────────────────
lambda_timeout            = 15
lambda_memory             = 256
lambda_log_retention_days = 3

# ── EKS ───────────────────────────────────────────────────────────────────────
kubernetes_version = "1.31"
eks_instance_type  = "t3.medium"
eks_min_size       = 1
eks_max_size       = 3
eks_desired_size   = 2
