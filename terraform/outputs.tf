output "eks_cluster_name" {
  value       = aws_eks_cluster.docintel_cluster.name
  description = "EKS Cluster Name"
}

output "eks_cluster_endpoint" {
  value       = aws_eks_cluster.docintel_cluster.endpoint
  description = "Kubernetes API server endpoint for EKS"
}

output "kms_encryption_key_arn" {
  value       = aws_kms_key.docintel_kms_key.arn
  description = "AWS KMS Key ARN used to encrypt the document storage volume"
}

output "encrypted_ebs_volume_id" {
  value       = aws_ebs_volume.docintel_storage.id
  description = "KMS Encrypted EBS Volume ID for document storage"
}
