variable "state_bucket" {
  description = "Terraform state bucket for every layer. Random suffix, so the account ID stays out of a public repo."
  type        = string
  default     = "rwp-tfstate-7k3q9d"
}

variable "domain" {
  description = "Public zone, delegated from the parent domain with four NS records."
  type        = string
  default     = "incode-exercise.gorshunov.net"
}

variable "github_subjects" {
  description = "OIDC subject prefix for this repo, in the immutable form GitHub issues for it (owner and repo IDs)."
  type        = list(string)
  default     = ["repo:gorshunovr@34521622/realworld-eks-platform@1507938900"]
}
