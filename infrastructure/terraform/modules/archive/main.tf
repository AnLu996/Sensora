# Archivo histórico privado de eventos.
data "aws_caller_identity" "current" {}

resource "aws_s3_bucket" "archive" {
  bucket        = "${var.project}-${var.environment}-archive-${data.aws_caller_identity.current.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "archive" {
  bucket                  = aws_s3_bucket.archive.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "archive" {
  bucket = aws_s3_bucket.archive.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "archive" {
  bucket = aws_s3_bucket.archive.id
  rule {
    id     = "expire-events"
    status = "Enabled"
    filter { prefix = "events/" }
    expiration { days = 30 }
  }
}

# Endpoint de tipo Gateway (sin costo) para que las Lambdas lleguen a S3.
resource "aws_vpc_endpoint" "s3" {
  count             = var.create_vpc_endpoint ? 1 : 0
  vpc_id            = var.vpc_id
  service_name      = "com.amazonaws.${var.aws_region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [var.private_route_table_id]

  tags = { Name = "${var.project}-${var.environment}-ep-s3" }
}

output "bucket_name" {
  value = aws_s3_bucket.archive.bucket
}

variable "project" { type = string }
variable "environment" { type = string }
variable "aws_region" { type = string }
variable "create_vpc_endpoint" { type = bool }
variable "vpc_id" { type = string }
variable "private_route_table_id" { type = string }
