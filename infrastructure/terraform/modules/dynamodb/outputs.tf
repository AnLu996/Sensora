output "table_name" {
  value = aws_dynamodb_table.events.name
}

output "table_arn" {
  value = aws_dynamodb_table.events.arn
}

output "table_id" {
  value = aws_dynamodb_table.events.id
}
