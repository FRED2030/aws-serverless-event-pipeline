variable "aws_region" {
  description = "AWS region to deploy into."
  type        = string
  default     = "eu-west-1"
}

variable "environment" {
  description = "Environment name, used in resource names (dev, staging, prod)."
  type        = string
  default     = "dev"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{1,15}$", var.environment))
    error_message = "environment must be 2-16 lowercase letters, digits or dashes."
  }
}

variable "alarm_email" {
  description = "Email address subscribed to alarm notifications. Empty = no subscription."
  type        = string
  default     = ""
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention for function, API and workflow logs."
  type        = number
  default     = 30
}

variable "risk_limit_cents" {
  description = "Orders above this total (in cents) are rejected by the risk check."
  type        = number
  default     = 500000
}

variable "blocked_customers" {
  description = "Customer IDs the risk check always rejects."
  type        = list(string)
  default     = ["cust-blocked"]
}

variable "processor_max_concurrency" {
  description = "Upper bound on concurrent processor invocations. Protects DynamoDB and downstream systems during a burst."
  type        = number
  default     = 5
}

variable "api_throttle" {
  description = "API Gateway default route throttling (steady-state requests/second and burst)."
  type = object({
    rate  = number
    burst = number
  })
  default = { rate = 50, burst = 100 }
}
