terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }

  # State is local by default so `terraform apply` works in a fresh account.
  # For a team, copy backend.tf.example to backend.tf (S3 with native locking).
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "eventflow"
      Environment = var.environment
      ManagedBy   = "terraform"
      Repository  = "github.com/FRED2030/aws-serverless-event-pipeline"
    }
  }
}
