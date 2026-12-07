locals {
  images_bucket = "${var.name_prefix}-${var.environment}-images"
  models_bucket = "${var.name_prefix}-${var.environment}-models"

  # Prefixes inside the images bucket. The pipeline's data/objects/raw and masks map here.
  raw_prefix  = "raw/"
  mask_prefix = "masks/"
}


resource "aws_s3_bucket" "images_bucket" {
  bucket        = local.images_bucket
  force_destroy = var.force_destroy
}

resource "aws_s3_bucket" "models_bucket" {
  bucket        = local.models_bucket
  force_destroy = var.force_destroy
}

# Images bucket
# Block every kind of public access (public ACLs and public bucket policies).
resource "aws_s3_bucket_public_access_block" "images_block_public_access" {
  bucket                  = aws_s3_bucket.images_bucket.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Set all files to be owned by the bucket owner, and disable ACLs.
resource "aws_s3_bucket_ownership_controls" "images_ownership_controls_enforced" {
  bucket = aws_s3_bucket.images_bucket.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Encrypt every file at rest with S3-managed keys.
resource "aws_s3_bucket_server_side_encryption_configuration" "images_server_side_encryption" {
  bucket = aws_s3_bucket.images_bucket.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Deny any request that does not use HTTPS.
resource "aws_s3_bucket_policy" "images_deny_insecure_transport" {
  bucket = aws_s3_bucket.images_bucket.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.images_bucket.arn, "${aws_s3_bucket.images_bucket.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  # Apply the policy after the public access block, not at the same moment (S3 rejects parallel changes).
  depends_on = [aws_s3_bucket_public_access_block.images_block_public_access]
}


# Models bucket
# Block every kind of public access (public ACLs and public bucket policies).
resource "aws_s3_bucket_public_access_block" "models_block_public_access" {
  bucket                  = aws_s3_bucket.models_bucket.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

# Set all files to be owned by the bucket owner, and disable ACLs.
resource "aws_s3_bucket_ownership_controls" "models_ownership_controls_enforced" {
  bucket = aws_s3_bucket.models_bucket.id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

# Encrypt every file at rest with S3-managed keys.
resource "aws_s3_bucket_server_side_encryption_configuration" "models_server_side_encryption" {
  bucket = aws_s3_bucket.models_bucket.id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Deny any request that does not use HTTPS.
resource "aws_s3_bucket_policy" "models_deny_insecure_transport" {
  bucket = aws_s3_bucket.models_bucket.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.models_bucket.arn, "${aws_s3_bucket.models_bucket.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  # Apply the policy after the public access block, not at the same moment (S3 rejects parallel changes).
  depends_on = [aws_s3_bucket_public_access_block.models_block_public_access]
}


# Enable versioning on the models bucket.
resource "aws_s3_bucket_versioning" "models_versioning" {
  bucket = aws_s3_bucket.models_bucket.id
  versioning_configuration {
    status = "Enabled"
  }
}

# Images: worksheet alternative retention policy
#   raw/   : hot (Standard) for raw_hot_days, cool class until raw_retention_days, then deleted
#   masks/ : hot (Standard) until mask_retention_days, then deleted
resource "aws_s3_bucket_lifecycle_configuration" "images_lifecycle" {
  bucket = aws_s3_bucket.images_bucket.id

  rule {
    id     = "raw-images-hot-cool-expire"
    status = "Enabled"

    filter {
      prefix = local.raw_prefix
    }

    transition {
      days          = var.raw_hot_days
      storage_class = var.raw_cool_storage_class
    }

    expiration {
      days = var.raw_retention_days
    }
  }

  rule {
    id     = "masks-hot-expire"
    status = "Enabled"

    filter {
      prefix = local.mask_prefix
    }

    expiration {
      days = var.mask_retention_days
    }
  }

  rule {
    id     = "abort-incomplete-uploads"
    status = "Enabled"

    filter {}

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }

  # Ensure that the hot period is shorter than the retention period, otherwise the lifecycle configuration is invalid.
  lifecycle {
    precondition {
      condition     = var.raw_hot_days < var.raw_retention_days
      error_message = "raw_hot_days must be smaller than raw_retention_days."
    }
  }
}
