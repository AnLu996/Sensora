locals {
  name = "${var.project}-${var.environment}"
}

# ── ALB — internet-facing load balancer para Fog / Control-plane ──────────────
resource "aws_security_group" "alb" {
  name        = "${local.name}-sg-alb"
  description = "ALB: HTTPS from internet, forward to EKS pods"
  vpc_id      = var.vpc_id

  ingress {
    description = "HTTPS from internet"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "HTTP redirect (optional)"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description     = "Forward to EKS pods"
    from_port       = 8000
    to_port         = 8000
    protocol        = "tcp"
    security_groups = [aws_security_group.eks_nodes.id]
  }

  tags = { Name = "${local.name}-sg-alb" }
}

# ── EKS Cluster control plane ─────────────────────────────────────────────────
resource "aws_security_group" "eks_cluster" {
  name        = "${local.name}-sg-eks-cluster"
  description = "EKS control plane: API server communication"
  vpc_id      = var.vpc_id

  ingress {
    description     = "Nodes to control plane"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    security_groups = [aws_security_group.eks_nodes.id]
  }

  egress {
    description     = "Control plane to nodes (kubelet)"
    from_port       = 10250
    to_port         = 10250
    protocol        = "tcp"
    security_groups = [aws_security_group.eks_nodes.id]
  }

  tags = { Name = "${local.name}-sg-eks-cluster" }
}

# ── EKS Worker Nodes ──────────────────────────────────────────────────────────
resource "aws_security_group" "eks_nodes" {
  name        = "${local.name}-sg-eks-nodes"
  description = "EKS worker nodes: inter-node + ALB + control plane traffic"
  vpc_id      = var.vpc_id

  tags = {
    Name = "${local.name}-sg-eks-nodes"
    # Requerido por EKS para descubrir los SGs de los nodos
    "kubernetes.io/cluster/${var.project}" = "owned"
  }
}

# Reglas separadas para evitar referencias circulares entre SGs

resource "aws_security_group_rule" "nodes_ingress_self" {
  description              = "Inter-node communication (pod-to-pod)"
  type                     = "ingress"
  from_port                = 0
  to_port                  = 65535
  protocol                 = "-1"
  security_group_id        = aws_security_group.eks_nodes.id
  source_security_group_id = aws_security_group.eks_nodes.id
}

resource "aws_security_group_rule" "nodes_ingress_alb" {
  description              = "Traffic from ALB to pods"
  type                     = "ingress"
  from_port                = 8000
  to_port                  = 8000
  protocol                 = "tcp"
  security_group_id        = aws_security_group.eks_nodes.id
  source_security_group_id = aws_security_group.alb.id
}

resource "aws_security_group_rule" "nodes_ingress_cluster" {
  description              = "Control plane to kubelet"
  type                     = "ingress"
  from_port                = 10250
  to_port                  = 10250
  protocol                 = "tcp"
  security_group_id        = aws_security_group.eks_nodes.id
  source_security_group_id = aws_security_group.eks_cluster.id
}

resource "aws_security_group_rule" "nodes_egress_all" {
  description       = "All outbound (AWS APIs, ECR pull, NAT)"
  type              = "egress"
  from_port         = 0
  to_port           = 0
  protocol          = "-1"
  cidr_blocks       = ["0.0.0.0/0"]
  security_group_id = aws_security_group.eks_nodes.id
}

data "aws_region" "current" {}

data "aws_prefix_list" "dynamodb" {
  name = "com.amazonaws.${data.aws_region.current.name}.dynamodb"
}

data "aws_prefix_list" "s3" {
  name = "com.amazonaws.${data.aws_region.current.name}.s3"
}

# ── Lambda ────────────────────────────────────────────────────────────────────
resource "aws_security_group" "lambda" {
  name        = "${local.name}-sg-lambda"
  description = "Lambda in VPC: outbound to VPC endpoints only"
  vpc_id      = var.vpc_id

  egress {
    description = "HTTPS to Interface VPC endpoints (SQS, ECR, CloudWatch)"
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["10.0.0.0/16"]
  }

  egress {
    description     = "HTTPS to DynamoDB Gateway VPC endpoint (managed prefix list)"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    prefix_list_ids = [data.aws_prefix_list.dynamodb.id]
  }

  egress {
    description     = "HTTPS to S3 Gateway VPC endpoint"
    from_port       = 443
    to_port         = 443
    protocol        = "tcp"
    prefix_list_ids = [data.aws_prefix_list.s3.id]
  }

  tags = { Name = "${local.name}-sg-lambda" }
}

# ── MQTT Broker ───────────────────────────────────────────────────────────────
resource "aws_security_group" "mqtt" {
  name        = "${local.name}-sg-mqtt"
  description = "MQTT broker: Edge devices connect on 1883/8883"
  vpc_id      = var.vpc_id

  ingress {
    description = "MQTT plain (Edge simulators)"
    from_port   = 1883
    to_port     = 1883
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "MQTT over TLS"
    from_port   = 8883
    to_port     = 8883
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "All outbound"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = { Name = "${local.name}-sg-mqtt" }
}
