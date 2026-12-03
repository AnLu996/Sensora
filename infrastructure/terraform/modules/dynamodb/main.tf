resource "aws_dynamodb_table" "events" {
  name         = var.table_name
  billing_mode = "PAY_PER_REQUEST"  # on-demand — no provisioned capacity cost
  hash_key     = "event_id"

  attribute {
    name = "event_id"
    type = "S"
  }

  attribute {
    name = "building_id"
    type = "S"
  }

  attribute {
    name = "timestamp"
    type = "S"
  }

  attribute {
    name = "event_type"
    type = "S"
  }

  # GSI: query by building + time range
  global_secondary_index {
    name            = "building_id-timestamp-index"
    hash_key        = "building_id"
    range_key       = "timestamp"
    projection_type = "ALL"
  }

  # GSI: query by event type + time range
  global_secondary_index {
    name            = "event_type-timestamp-index"
    hash_key        = "event_type"
    range_key       = "timestamp"
    projection_type = "ALL"
  }

  # TTL: auto-delete old events (cost optimization)
  ttl {
    attribute_name = "ttl"
    enabled        = true
  }

  # Point-in-time recovery disabled to reduce cost on student account
  point_in_time_recovery {
    enabled = false
  }

  tags = {
    Name = var.table_name
  }
}
