terraform {
  backend "s3" {
    bucket       = "rwp-tfstate-7k3q9d"
    key          = "staging/argocd.tfstate"
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}
