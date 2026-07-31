terraform {
  required_version = ">= 1.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

# --- VPC ARCHITECTURE ---
resource "aws_vpc" "docintel_vpc" {
  cidr_block           = "10.0.0.0/16"
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = {
    Name = "docintel-vpc"
  }
}

resource "aws_subnet" "public_1" {
  vpc_id            = aws_vpc.docintel_vpc.id
  cidr_block        = "10.0.1.0/24"
  availability_zone = "${var.aws_region}a"
  map_public_ip_on_launch = true

  tags = {
    Name = "docintel-public-subnet-1"
  }
}

resource "aws_subnet" "public_2" {
  vpc_id            = aws_vpc.docintel_vpc.id
  cidr_block        = "10.0.2.0/24"
  availability_zone = "${var.aws_region}b"
  map_public_ip_on_launch = true

  tags = {
    Name = "docintel-public-subnet-2"
  }
}

resource "aws_internet_gateway" "igw" {
  vpc_id = aws_vpc.docintel_vpc.id

  tags = {
    Name = "docintel-igw"
  }
}

resource "aws_route_table" "public_rt" {
  vpc_id = aws_vpc.docintel_vpc.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.igw.id
  }

  tags = {
    Name = "docintel-public-rt"
  }
}

resource "aws_route_table_association" "a" {
  subnet_id      = aws_subnet.public_1.id
  route_table_id = aws_route_table.public_rt.id
}

resource "aws_route_table_association" "b" {
  subnet_id      = aws_subnet.public_2.id
  route_table_id = aws_route_table.public_rt.id
}

# --- AWS KMS ENCRYPTION ---
resource "aws_kms_key" "docintel_kms_key" {
  description             = "KMS Key for encrypting Document Storage Volume"
  deletion_window_in_days = 7
  enable_key_rotation     = true

  tags = {
    Name = "docintel-kms-key"
  }
}

resource "aws_kms_alias" "docintel_kms_alias" {
  name          = "alias/docintel-storage-key"
  target_key_id = aws_kms_key.docintel_kms_key.key_id
}

# --- ENCRYPTED STORAGE VOLUMES ---
resource "aws_ebs_volume" "docintel_storage" {
  availability_zone = "${var.aws_region}a"
  size              = var.storage_volume_gb
  encrypted         = true
  kms_key_id        = aws_kms_key.docintel_kms_key.arn

  tags = {
    Name = "docintel-encrypted-document-storage"
  }
}

# --- EKS CLUSTER PROVISIONING ---
resource "aws_iam_role" "eks_cluster" {
  name = "docintel-eks-cluster-role"

  assume_role_policy = <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Service": "eks.amazonaws.com"
      },
      "Action": "sts:AssumeRole"
    }
  ]
}
EOF
}

resource "aws_iam_role_policy_attachment" "eks_cluster_policy" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSClusterPolicy"
  role       = aws_iam_role.eks_cluster.name
}

resource "aws_eks_cluster" "docintel_cluster" {
  name     = "docintel-production-cluster"
  role_arn = aws_iam_role.eks_cluster.arn

  vpc_config {
    subnet_ids = [aws_subnet.public_1.id, aws_subnet.public_2.id]
  }

  depends_on = [
    aws_iam_role_policy_attachment.eks_cluster_policy
  ]
}

# --- IAM ROLE FOR EKS NODE GROUP ---
resource "aws_iam_role" "node_group" {
  name = "docintel-node-group-role"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Action = "sts:AssumeRole"
        Effect = "Allow"
        Principal = {
          Service = "ec2.amazonaws.com"
        }
      }
    ]
  })
}

resource "aws_iam_role_policy_attachment" "node_group_worker" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKSWorkerNodePolicy"
  role       = aws_iam_role.node_group.name
}

resource "aws_iam_role_policy_attachment" "node_group_cni" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEKS_CNI_Policy"
  role       = aws_iam_role.node_group.name
}

resource "aws_iam_role_policy_attachment" "node_group_registry" {
  policy_arn = "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly"
  role       = aws_iam_role.node_group.name
}

# --- EKS NODE GROUP PROVISIONING ---
resource "aws_eks_node_group" "docintel_nodes" {
  cluster_name    = aws_eks_cluster.docintel_cluster.name
  node_group_name = "docintel-node-group"
  node_role_arn   = aws_iam_role.node_group.arn
  subnet_ids      = [aws_subnet.public_1.id, aws_subnet.public_2.id]

  scaling_config {
    desired_size = 2
    max_size     = 4
    min_size     = 1
  }

  instance_types = ["t3.medium"]

  depends_on = [
    aws_iam_role_policy_attachment.node_group_worker,
    aws_iam_role_policy_attachment.node_group_cni,
    aws_iam_role_policy_attachment.node_group_registry,
  ]
}
