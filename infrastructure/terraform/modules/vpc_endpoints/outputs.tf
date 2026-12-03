output "dynamodb_endpoint_id" { value = aws_vpc_endpoint.dynamodb.id }
output "sqs_endpoint_id"      { value = aws_vpc_endpoint.sqs.id }
output "ecr_api_endpoint_id"  { value = aws_vpc_endpoint.ecr_api.id }
output "ecr_dkr_endpoint_id"  { value = aws_vpc_endpoint.ecr_dkr.id }
output "logs_endpoint_id"     { value = aws_vpc_endpoint.logs.id }
output "endpoints_sg_id"      { value = aws_security_group.endpoints.id }
