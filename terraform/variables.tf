variable "aws_region" {
  type        = string
  description = "The target Amazon AWS deployment region"
  default     = "us-east-1"
}

variable "storage_volume_gb" {
  type        = number
  description = "Document storage disk size in gigabytes (fully encrypted)"
  default     = 100
}
