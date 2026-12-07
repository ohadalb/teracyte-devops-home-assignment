output "images_bucket" {
  description = "Bucket for raw images and masks."
  value       = aws_s3_bucket.images_bucket.bucket
}

output "models_bucket" {
  description = "Bucket for published model artifacts (versioned, no expiration)."
  value       = aws_s3_bucket.models_bucket.bucket
}

output "raw_images_uri" {
  description = "Location for raw images."
  value       = "s3://${aws_s3_bucket.images_bucket.bucket}/${local.raw_prefix}"
}

output "masks_uri" {
  description = "Location for masks."
  value       = "s3://${aws_s3_bucket.images_bucket.bucket}/${local.mask_prefix}"
}

output "models_uri" {
  description = "Model registry root; versions go under published/<version>/ (model.json, evaluation.json, handoff.json)."
  value       = "s3://${aws_s3_bucket.models_bucket.bucket}/published/"
}

output "bucket_arns" {
  description = "Bucket ARNs, for IAM / IRSA policies."
  value = {
    images = aws_s3_bucket.images_bucket.arn
    models = aws_s3_bucket.models_bucket.arn
  }
}

output "retention_summary" {
  description = "Lifecycle settings applied to the images bucket."
  value = {
    raw_hot_days           = var.raw_hot_days
    raw_cool_storage_class = var.raw_cool_storage_class
    raw_retention_days     = var.raw_retention_days
    mask_retention_days    = var.mask_retention_days
    models                 = "no expiration"
  }
}
