terraform {
  required_version = ">= 1.6"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.0"
    }
  }
}

provider "aws" {
  region = var.aws_region

  # LocalStack: override all service endpoints
  dynamic "endpoints" {
    for_each = var.aws_endpoint_url != "" ? [1] : []
    content {
      apigatewayv2   = var.aws_endpoint_url
      cloudwatch     = var.aws_endpoint_url
      cloudwatchlogs = var.aws_endpoint_url
      dynamodb       = var.aws_endpoint_url
      iam            = var.aws_endpoint_url
      lambda         = var.aws_endpoint_url
      s3             = var.aws_endpoint_url
      sqs            = var.aws_endpoint_url
      sts            = var.aws_endpoint_url
    }
  }

  # Skip validations when using LocalStack
  skip_credentials_validation = var.aws_endpoint_url != ""
  skip_metadata_api_check     = var.aws_endpoint_url != ""
  skip_requesting_account_id  = var.aws_endpoint_url != ""

  # Fake creds for LocalStack (tflocal injects these automatically too)
  access_key = var.aws_endpoint_url != "" ? "test" : null
  secret_key = var.aws_endpoint_url != "" ? "test" : null

  default_tags {
    tags = {
      Project     = "CampusPulse"
      Environment = var.environment
      ManagedBy   = "Terraform"
    }
  }
}
