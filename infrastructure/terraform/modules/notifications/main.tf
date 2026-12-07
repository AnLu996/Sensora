# Tema SNS para anomalías del campus y alarmas de CloudWatch.
# Sin cifrado KMS administrado: CloudWatch no podría publicar en el tema.
resource "aws_sns_topic" "alerts" {
  name = "${var.project}-${var.environment}-alerts"
}

resource "aws_sns_topic_subscription" "email" {
  count     = var.alert_email == "" ? 0 : 1
  topic_arn = aws_sns_topic.alerts.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

# Las Lambdas están en subredes privadas y solo salen hacia la VPC.
resource "aws_vpc_endpoint" "sns" {
  count               = var.create_vpc_endpoint ? 1 : 0
  vpc_id              = var.vpc_id
  service_name        = "com.amazonaws.${var.aws_region}.sns"
  vpc_endpoint_type   = "Interface"
  subnet_ids          = var.private_subnet_ids
  security_group_ids  = [var.endpoints_sg_id]
  private_dns_enabled = true

  tags = { Name = "${var.project}-${var.environment}-ep-sns" }
}

output "topic_arn" {
  value = aws_sns_topic.alerts.arn
}

variable "project" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "alert_email" { type = string }
variable "create_vpc_endpoint" { type = bool }
variable "vpc_id" { type = string }
variable "private_subnet_ids" { type = list(string) }
variable "endpoints_sg_id" { type = string }
