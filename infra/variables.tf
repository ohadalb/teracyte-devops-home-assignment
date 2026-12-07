variable "aws_region" {
  description = "AWS region for the storage buckets."
  type        = string
  default     = "eu-central-1"
}

variable "name_prefix" {
  description = "Prefix for bucket names. S3 bucket names are global, so make it unique to your organization."
  type        = string

  validation {
    condition     = can(regex("^[a-z0-9][a-z0-9-]{1,40}[a-z0-9]$", var.name_prefix))
    error_message = "name_prefix must be 3-42 characters of lowercase letters, digits and hyphens."
  }
}

variable "environment" {
  description = "Environment name, part of every bucket name (e.g. dev, staging, prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = can(regex("^[a-z0-9]{2,10}$", var.environment))
    error_message = "environment must be 2-10 lowercase letters or digits."
  }
}

variable "raw_hot_days" {
  description = "Days a raw image stays in S3 Standard (hot) before moving to the cool storage class."
  type        = number
  default     = 7

  validation {
    condition     = var.raw_hot_days >= 1
    error_message = "raw_hot_days must be at least 1."
  }
}

variable "raw_retention_days" {
  description = "Age in days at which raw images are deleted."
  type        = number
  default     = 30
}

variable "mask_retention_days" {
  description = "Age in days at which masks are deleted. Masks stay hot until then."
  type        = number
  default     = 30

  validation {
    condition     = var.mask_retention_days >= 1
    error_message = "mask_retention_days must be at least 1."
  }
}

variable "raw_cool_storage_class" {
  description = "S3 storage class used as the cool tier for raw images. STANDARD_IA and ONEZONE_IA only accept a transition at 30 days or later."
  type        = string
  default     = "GLACIER_IR"

  validation {
    condition     = contains(["GLACIER_IR", "STANDARD_IA", "ONEZONE_IA", "INTELLIGENT_TIERING"], var.raw_cool_storage_class)
    error_message = "raw_cool_storage_class must be GLACIER_IR, STANDARD_IA, ONEZONE_IA or INTELLIGENT_TIERING."
  }
}

variable "force_destroy" {
  description = "If true, allow terraform destroy of non-empty buckets. Keep false outside throwaway test accounts."
  type        = bool
  default     = false
}

variable "tags" {
  description = "Extra tags added to every resource."
  type        = map(string)
  default     = {}
}
