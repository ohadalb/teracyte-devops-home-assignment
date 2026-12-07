terraform {
  required_version = ">= 1.6.0, < 2.0.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }

  # No backend block: state stays local for validation. Production uses a remote
  # S3 backend with locking (see ARCHITECTURE_AND_DECISIONS.md, Task 5).
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = merge(var.tags, {
      project     = var.name_prefix
      environment = var.environment
      managed_by  = "terraform"
    })
  }
}
