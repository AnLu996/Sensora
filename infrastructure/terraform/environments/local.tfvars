# LocalStack — desarrollo local
environment      = "local"
aws_region       = "us-east-1"
aws_endpoint_url = "http://localhost:4566"
lab_role_arn     = ""   # LocalStack crea un rol local

dynamodb_table_name   = "campuspulse-events"
dynamodb_ttl_days     = 7

sqs_queue_name        = "campuspulse-events"
sqs_dlq_name          = "campuspulse-events-dlq"
sqs_max_receive_count = 3
sqs_visibility_timeout = 120

lambda_timeout            = 15
lambda_memory             = 256
lambda_log_retention_days = 3

# VPC deshabilitada en LocalStack (usa la VPC por defecto del mock)
create_vpc         = false
enable_nat_gateway = false
