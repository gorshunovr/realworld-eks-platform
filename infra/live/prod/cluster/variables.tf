variable "operator_cidrs" {
  type        = list(string)
  description = "Who may reach the EKS API. No default: pass TF_VAR_operator_cidrs."
}

variable "domain" {
  type        = string
  description = "Public zone created by infra/bootstrap"
  default     = "incode-exercise.gorshunov.net"
}
