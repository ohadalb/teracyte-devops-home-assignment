# Example inputs. No credentials: AWS credentials come from the environment
# (AWS_PROFILE, SSO or an OIDC role in CI), never from this file.
aws_region  = "eu-central-1"
name_prefix = "teracyte-ohad-lab"
environment = "dev"

# Worksheet alternative policy
raw_hot_days           = 7
raw_cool_storage_class = "GLACIER_IR"
raw_retention_days     = 30
mask_retention_days    = 30

force_destroy = false

tags = {
  owner = "devops"
}
