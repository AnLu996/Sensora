locals {
  functions_path = "${path.module}/${var.cloud_functions_path}"

  # VPC outputs only available when create_vpc = true
  private_subnet_ids = var.create_vpc ? module.vpc[0].private_subnet_ids : []
  lambda_sg_ids      = var.create_vpc ? [module.security_groups[0].lambda_sg_id] : []
}

# ── VPC ───────────────────────────────────────────────────────────────────────
module "vpc" {
  source = "./modules/vpc"
  count  = var.create_vpc ? 1 : 0

  project              = var.project
  environment          = var.environment
  vpc_cidr             = var.vpc_cidr
  public_subnet_cidrs  = var.public_subnet_cidrs
  private_subnet_cidrs = var.private_subnet_cidrs
  availability_zones   = var.availability_zones
  enable_nat_gateway   = var.enable_nat_gateway
}

# ── Security Groups ───────────────────────────────────────────────────────────
module "security_groups" {
  source = "./modules/security_groups"
  count  = var.create_vpc ? 1 : 0

  project     = var.project
  environment = var.environment
  vpc_id      = module.vpc[0].vpc_id
}

# ── VPC Endpoints (DynamoDB, SQS, ECR, CloudWatch Logs) ──────────────────────
module "vpc_endpoints" {
  source = "./modules/vpc_endpoints"
  count  = var.create_vpc ? 1 : 0

  project     = var.project
  environment = var.environment
  aws_region  = var.aws_region

  vpc_id                 = module.vpc[0].vpc_id
  vpc_cidr               = module.vpc[0].vpc_cidr
  private_subnet_ids     = module.vpc[0].private_subnet_ids
  private_route_table_id = module.vpc[0].private_route_table_id

  depends_on = [module.security_groups]
}

# ── ECR ───────────────────────────────────────────────────────────────────────
module "ecr" {
  source = "./modules/ecr"

  project      = var.project
  environment  = var.environment
  repositories = ["fog", "control-plane"]
}

# ── EKS ───────────────────────────────────────────────────────────────────────
module "eks" {
  source = "./modules/eks"
  count  = var.create_vpc ? 1 : 0

  project     = var.project
  environment = var.environment

  kubernetes_version = var.kubernetes_version
  cluster_role_arn   = var.lab_role_arn
  node_role_arn      = var.lab_role_arn

  subnet_ids         = module.vpc[0].private_subnet_ids
  private_subnet_ids = module.vpc[0].private_subnet_ids
  cluster_sg_id      = module.security_groups[0].eks_cluster_sg_id

  instance_type = var.eks_instance_type
  min_size      = var.eks_min_size
  max_size      = var.eks_max_size
  desired_size  = var.eks_desired_size

  # Nodes need VPC endpoints to pull ECR images without internet
  depends_on = [module.vpc_endpoints, module.ecr]
}

# ── IAM ───────────────────────────────────────────────────────────────────────
module "iam" {
  source = "./modules/iam"

  project      = var.project
  environment  = var.environment
  lab_role_arn = var.lab_role_arn

  dynamodb_table_arn = module.dynamodb.table_arn
  sqs_queue_arn      = module.sqs.queue_arn
  sqs_dlq_arn        = module.sqs.dlq_arn
}

# ── DynamoDB ──────────────────────────────────────────────────────────────────
module "dynamodb" {
  source = "./modules/dynamodb"

  table_name  = var.dynamodb_table_name
  ttl_days    = var.dynamodb_ttl_days
  project     = var.project
  environment = var.environment
}

# ── SQS ───────────────────────────────────────────────────────────────────────
module "sqs" {
  source = "./modules/sqs"

  queue_name         = var.sqs_queue_name
  dlq_name           = var.sqs_dlq_name
  max_receive_count  = var.sqs_max_receive_count
  visibility_timeout = var.sqs_visibility_timeout
  project            = var.project
  environment        = var.environment
}

# ── SNS (alertas) y S3 (archivo histórico) ───────────────────────────────────
module "notifications" {
  source = "./modules/notifications"

  project             = var.project
  environment         = var.environment
  aws_region          = var.aws_region
  alert_email         = var.alert_email
  create_vpc_endpoint = var.create_vpc
  vpc_id              = var.create_vpc ? module.vpc[0].vpc_id : ""
  private_subnet_ids  = local.private_subnet_ids
  endpoints_sg_id     = var.create_vpc ? module.vpc_endpoints[0].endpoints_sg_id : ""
}

module "archive" {
  source = "./modules/archive"

  project                = var.project
  environment            = var.environment
  aws_region             = var.aws_region
  create_vpc_endpoint    = var.create_vpc
  vpc_id                 = var.create_vpc ? module.vpc[0].vpc_id : ""
  private_route_table_id = var.create_vpc ? module.vpc[0].private_route_table_id : ""
}

# ── Lambda: ingest_handler ────────────────────────────────────────────────────
module "lambda_ingest" {
  source = "./modules/lambda"

  function_name      = "ingest"
  project            = var.project
  environment        = var.environment
  source_dir         = "${local.functions_path}/ingest_handler"
  role_arn           = module.iam.role_arn
  timeout            = var.lambda_timeout
  memory_size        = var.lambda_memory
  log_retention_days = var.lambda_log_retention_days

  enable_vpc             = var.create_vpc
  vpc_subnet_ids         = local.private_subnet_ids
  vpc_security_group_ids = local.lambda_sg_ids

  environment_variables = {
    SQS_QUEUE_URL   = module.sqs.queue_url
    AWS_REGION_NAME = var.aws_region
  }

  depends_on = [module.vpc_endpoints]
}

# ── Lambda: process_handler (SQS consumer) ───────────────────────────────────
module "lambda_process" {
  source = "./modules/lambda"

  function_name      = "process"
  project            = var.project
  environment        = var.environment
  source_dir         = "${local.functions_path}/process_handler"
  role_arn           = module.iam.role_arn
  timeout            = var.lambda_timeout
  memory_size        = var.lambda_memory
  log_retention_days = var.lambda_log_retention_days
  enable_sqs_trigger = true
  sqs_trigger_arn    = module.sqs.queue_arn
  sqs_batch_size     = 10

  enable_vpc             = var.create_vpc
  vpc_subnet_ids         = local.private_subnet_ids
  vpc_security_group_ids = local.lambda_sg_ids

  environment_variables = {
    DYNAMODB_TABLE  = module.dynamodb.table_name
    AWS_REGION_NAME = var.aws_region
    SNS_TOPIC_ARN   = module.notifications.topic_arn
    ARCHIVE_BUCKET  = module.archive.bucket_name
  }

  depends_on = [module.vpc_endpoints]
}

# ── Lambda: query_handler ─────────────────────────────────────────────────────
module "lambda_query" {
  source = "./modules/lambda"

  function_name      = "query"
  project            = var.project
  environment        = var.environment
  source_dir         = "${local.functions_path}/query_handler"
  role_arn           = module.iam.role_arn
  timeout            = var.lambda_timeout
  memory_size        = var.lambda_memory
  log_retention_days = var.lambda_log_retention_days

  enable_vpc             = var.create_vpc
  vpc_subnet_ids         = local.private_subnet_ids
  vpc_security_group_ids = local.lambda_sg_ids

  environment_variables = {
    DYNAMODB_TABLE  = module.dynamodb.table_name
    AWS_REGION_NAME = var.aws_region
  }

  depends_on = [module.vpc_endpoints]
}

# ── Lambda: cloud_rules_handler ───────────────────────────────────────────────
module "lambda_cloud_rules" {
  source = "./modules/lambda"

  function_name      = "cloud-rules"
  project            = var.project
  environment        = var.environment
  source_dir         = "${local.functions_path}/cloud_rules_handler"
  role_arn           = module.iam.role_arn
  timeout            = var.lambda_timeout
  memory_size        = var.lambda_memory
  log_retention_days = var.lambda_log_retention_days

  enable_vpc             = var.create_vpc
  vpc_subnet_ids         = local.private_subnet_ids
  vpc_security_group_ids = local.lambda_sg_ids

  environment_variables = {
    DYNAMODB_TABLE  = module.dynamodb.table_name
    AWS_REGION_NAME = var.aws_region
  }

  depends_on = [module.vpc_endpoints]
}

# ── Lambda: predict_handler ───────────────────────────────────────────────────
module "lambda_predict" {
  source = "./modules/lambda"

  function_name      = "predict"
  project            = var.project
  environment        = var.environment
  source_dir         = "${local.functions_path}/predict_handler"
  role_arn           = module.iam.role_arn
  timeout            = var.lambda_timeout
  memory_size        = var.lambda_memory
  log_retention_days = var.lambda_log_retention_days

  enable_vpc             = var.create_vpc
  vpc_subnet_ids         = local.private_subnet_ids
  vpc_security_group_ids = local.lambda_sg_ids

  environment_variables = {
    AWS_REGION_NAME = var.aws_region
  }

  depends_on = [module.vpc_endpoints]
}

# ── API Gateway ───────────────────────────────────────────────────────────────
module "api_gateway" {
  source = "./modules/api_gateway"

  project     = var.project
  environment = var.environment
  aws_region  = var.aws_region

  ingest_invoke_arn    = module.lambda_ingest.invoke_arn
  ingest_function_name = module.lambda_ingest.function_name

  query_invoke_arn    = module.lambda_query.invoke_arn
  query_function_name = module.lambda_query.function_name

  cloud_rules_invoke_arn    = module.lambda_cloud_rules.invoke_arn
  cloud_rules_function_name = module.lambda_cloud_rules.function_name

  predict_invoke_arn    = module.lambda_predict.invoke_arn
  predict_function_name = module.lambda_predict.function_name

  api_key                  = var.api_key
  authorizer_invoke_arn    = var.api_key == "" ? "" : module.lambda_authorizer[0].invoke_arn
  authorizer_function_name = var.api_key == "" ? "" : module.lambda_authorizer[0].function_name
}

# ── Lambda: authorizer (valida la cabecera x-api-key) ─────────────────────────
module "lambda_authorizer" {
  source = "./modules/lambda"
  count  = var.api_key == "" ? 0 : 1

  function_name      = "authorizer"
  project            = var.project
  environment        = var.environment
  source_dir         = "${local.functions_path}/authorizer"
  role_arn           = module.iam.role_arn
  timeout            = 5
  memory_size        = 128
  log_retention_days = var.lambda_log_retention_days

  environment_variables = {
    API_KEY = var.api_key
  }
}

# ── CloudWatch Alarms (Observabilidad: DLQ, errores Lambda, latencia p99) ────
module "cloudwatch_alarms" {
  source = "./modules/cloudwatch_alarms"

  project       = var.project
  environment   = var.environment
  dlq_name      = var.sqs_dlq_name
  alarm_actions = [module.notifications.topic_arn]

  lambda_function_names = {
    ingest      = module.lambda_ingest.function_name
    process     = module.lambda_process.function_name
    query       = module.lambda_query.function_name
    cloud_rules = module.lambda_cloud_rules.function_name
    predict     = module.lambda_predict.function_name
  }
}
