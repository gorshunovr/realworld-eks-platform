provider "aws" {
  region = "us-east-1"
  default_tags {
    tags = {
      Project     = "realworld-eks-platform"
      Environment = "staging"
      ManagedBy   = "terraform"
      Layer       = "network"
    }
  }
}
