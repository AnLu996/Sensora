output "api_endpoint" {
  description = "API Gateway base URL"
  value       = module.api_gateway.api_endpoint
}

output "dynamodb_table" {
  value = module.dynamodb.table_name
}

output "sqs_queue_url" {
  value = module.sqs.queue_url
}

output "sqs_dlq_url" {
  value = module.sqs.dlq_url
}

output "lambda_ingest" {
  value = module.lambda_ingest.function_name
}

output "lambda_process" {
  value = module.lambda_process.function_name
}

output "lambda_query" {
  value = module.lambda_query.function_name
}

output "lambda_cloud_rules" {
  value = module.lambda_cloud_rules.function_name
}

output "lambda_predict" {
  value = module.lambda_predict.function_name
}

output "lambda_role_arn" {
  value = module.iam.role_arn
}

# ── VPC outputs (solo cuando create_vpc = true) ───────────────────────────────
output "vpc_id" {
  description = "VPC ID (empty when using LocalStack)"
  value       = var.create_vpc ? module.vpc[0].vpc_id : ""
}

output "public_subnet_ids" {
  description = "Public subnet IDs"
  value       = var.create_vpc ? module.vpc[0].public_subnet_ids : []
}

output "private_subnet_ids" {
  description = "Private subnet IDs"
  value       = var.create_vpc ? module.vpc[0].private_subnet_ids : []
}

output "sg_alb_id" {
  value = var.create_vpc ? module.security_groups[0].alb_sg_id : ""
}

output "sg_eks_nodes_id" {
  value = var.create_vpc ? module.security_groups[0].eks_nodes_sg_id : ""
}

output "sg_lambda_id" {
  value = var.create_vpc ? module.security_groups[0].lambda_sg_id : ""
}

output "sg_mqtt_id" {
  value = var.create_vpc ? module.security_groups[0].mqtt_sg_id : ""
}

# ── ECR ───────────────────────────────────────────────────────────────────────
output "ecr_repository_urls" {
  description = "Map of repo → URI"
  value       = module.ecr.repository_urls
}

# ── EKS ───────────────────────────────────────────────────────────────────────
output "eks_cluster_name" {
  value = var.create_vpc ? module.eks[0].cluster_name : ""
}

output "eks_cluster_endpoint" {
  value = var.create_vpc ? module.eks[0].cluster_endpoint : ""
}

output "eks_node_group_name" {
  value = var.create_vpc ? module.eks[0].node_group_name : ""
}

# ── VPC Endpoints ─────────────────────────────────────────────────────────────
output "vpc_endpoints_sg_id" {
  value = var.create_vpc ? module.vpc_endpoints[0].endpoints_sg_id : ""
}

# ── CloudWatch Alarms ─────────────────────────────────────────────────────────
output "cloudwatch_alarm_names" {
  description = "Alarmas CloudWatch configuradas para observabilidad"
  value       = module.cloudwatch_alarms.alarm_names
}

# ── Alertas y archivo ─────────────────────────────────────────────────────────
output "sns_alerts_topic_arn" {
  value = module.notifications.topic_arn
}

output "archive_bucket" {
  value = module.archive.bucket_name
}
