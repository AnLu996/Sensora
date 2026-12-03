output "alb_sg_id" {
  description = "Security group ID for the ALB"
  value       = aws_security_group.alb.id
}

output "eks_cluster_sg_id" {
  description = "Security group ID for the EKS control plane"
  value       = aws_security_group.eks_cluster.id
}

output "eks_nodes_sg_id" {
  description = "Security group ID for EKS worker nodes"
  value       = aws_security_group.eks_nodes.id
}

output "lambda_sg_id" {
  description = "Security group ID for Lambda functions in VPC"
  value       = aws_security_group.lambda.id
}

output "mqtt_sg_id" {
  description = "Security group ID for the MQTT broker"
  value       = aws_security_group.mqtt.id
}
