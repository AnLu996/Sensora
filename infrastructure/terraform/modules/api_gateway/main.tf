locals {
  api_name = "${var.project}-api-${var.environment}"
}

# ── HTTP API v2 ───────────────────────────────────────────────────────────────
resource "aws_apigatewayv2_api" "this" {
  name          = local.api_name
  protocol_type = "HTTP"
  description   = "CampusPulse API — Edge-Fog-Cloud monitoring"

  cors_configuration {
    allow_origins = ["*"]
    allow_methods = ["GET", "POST", "OPTIONS"]
    allow_headers = ["content-type", "authorization", "x-trace-id", "x-api-key"]
    max_age       = 300
  }

  tags = {
    Name = local.api_name
  }
}

# ── Auto-deploy stage ─────────────────────────────────────────────────────────
resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.this.id
  name        = "$default"
  auto_deploy = true

  access_log_settings {
    destination_arn = aws_cloudwatch_log_group.api.arn
    format          = jsonencode({ requestId = "$context.requestId", ip = "$context.identity.sourceIp", status = "$context.status", duration = "$context.responseLatency" })
  }

  tags = {
    Stage = "default"
  }
}

resource "aws_cloudwatch_log_group" "api" {
  name              = "/aws/apigateway/${local.api_name}"
  retention_in_days = 3
}

# ── Helper: create integration + route ───────────────────────────────────────
# ingest_handler  POST /v1/events
resource "aws_apigatewayv2_integration" "ingest" {
  api_id                 = aws_apigatewayv2_api.this.id
  integration_type       = "AWS_PROXY"
  integration_uri        = var.ingest_invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "ingest" {
  api_id = aws_apigatewayv2_api.this.id

  authorization_type = var.api_key == "" ? "NONE" : "CUSTOM"
  authorizer_id      = var.api_key == "" ? null : aws_apigatewayv2_authorizer.api_key[0].id

  route_key = "POST /v1/events"
  target    = "integrations/${aws_apigatewayv2_integration.ingest.id}"
}

resource "aws_lambda_permission" "ingest" {
  statement_id  = "AllowAPIGW-ingest"
  action        = "lambda:InvokeFunction"
  function_name = var.ingest_function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*"
}

# query_handler  GET /v1/events/{id}  GET /v1/history
resource "aws_apigatewayv2_integration" "query" {
  api_id                 = aws_apigatewayv2_api.this.id
  integration_type       = "AWS_PROXY"
  integration_uri        = var.query_invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "query_by_id" {
  api_id = aws_apigatewayv2_api.this.id

  authorization_type = var.api_key == "" ? "NONE" : "CUSTOM"
  authorizer_id      = var.api_key == "" ? null : aws_apigatewayv2_authorizer.api_key[0].id

  route_key = "GET /v1/events/{id}"
  target    = "integrations/${aws_apigatewayv2_integration.query.id}"
}

resource "aws_apigatewayv2_route" "query_history" {
  api_id = aws_apigatewayv2_api.this.id

  authorization_type = var.api_key == "" ? "NONE" : "CUSTOM"
  authorizer_id      = var.api_key == "" ? null : aws_apigatewayv2_authorizer.api_key[0].id

  route_key = "GET /v1/history"
  target    = "integrations/${aws_apigatewayv2_integration.query.id}"
}

resource "aws_lambda_permission" "query" {
  statement_id  = "AllowAPIGW-query"
  action        = "lambda:InvokeFunction"
  function_name = var.query_function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*"
}

# cloud_rules_handler  POST /v1/decisions
resource "aws_apigatewayv2_integration" "cloud_rules" {
  api_id                 = aws_apigatewayv2_api.this.id
  integration_type       = "AWS_PROXY"
  integration_uri        = var.cloud_rules_invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "decisions" {
  api_id = aws_apigatewayv2_api.this.id

  authorization_type = var.api_key == "" ? "NONE" : "CUSTOM"
  authorizer_id      = var.api_key == "" ? null : aws_apigatewayv2_authorizer.api_key[0].id

  route_key = "POST /v1/decisions"
  target    = "integrations/${aws_apigatewayv2_integration.cloud_rules.id}"
}

resource "aws_lambda_permission" "cloud_rules" {
  statement_id  = "AllowAPIGW-cloud-rules"
  action        = "lambda:InvokeFunction"
  function_name = var.cloud_rules_function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*"
}

# predict_handler  POST /v1/predictions
resource "aws_apigatewayv2_integration" "predict" {
  api_id                 = aws_apigatewayv2_api.this.id
  integration_type       = "AWS_PROXY"
  integration_uri        = var.predict_invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "predictions" {
  api_id = aws_apigatewayv2_api.this.id

  authorization_type = var.api_key == "" ? "NONE" : "CUSTOM"
  authorizer_id      = var.api_key == "" ? null : aws_apigatewayv2_authorizer.api_key[0].id

  route_key = "POST /v1/predictions"
  target    = "integrations/${aws_apigatewayv2_integration.predict.id}"
}

resource "aws_lambda_permission" "predict" {
  statement_id  = "AllowAPIGW-predict"
  action        = "lambda:InvokeFunction"
  function_name = var.predict_function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*"
}

# ── Autorizador por clave (x-api-key) ─────────────────────────────────────────
resource "aws_apigatewayv2_authorizer" "api_key" {
  count                             = var.api_key == "" ? 0 : 1
  api_id                            = aws_apigatewayv2_api.this.id
  name                              = "${local.api_name}-api-key"
  authorizer_type                   = "REQUEST"
  authorizer_uri                    = var.authorizer_invoke_arn
  authorizer_payload_format_version = "2.0"
  enable_simple_responses           = true
  identity_sources                  = ["$request.header.x-api-key"]
  authorizer_result_ttl_in_seconds  = 300
}

resource "aws_lambda_permission" "authorizer" {
  count         = var.api_key == "" ? 0 : 1
  statement_id  = "AllowAPIGW-authorizer"
  action        = "lambda:InvokeFunction"
  function_name = var.authorizer_function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.this.execution_arn}/*/*"
}
