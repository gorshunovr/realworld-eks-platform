data "aws_caller_identity" "current" {}

resource "helm_release" "argocd" {
  name             = "argocd"
  repository       = "https://argoproj.github.io/argo-helm"
  chart            = "argo-cd"
  version          = "10.20.13" # ArgoCD v3.6.7
  namespace        = "argocd"
  create_namespace = true
  timeout          = 900

  # ArgoCD doesn't manage itself. GitOps server-side-applies one health check
  # key into argocd-cm: set no resource.customizations.health.* here, and Helm's
  # three-way merge leaves that key alone.
  values = [yamlencode({
    dex           = { enabled = false }
    notifications = { enabled = false }
    "redis-ha"    = { enabled = var.ha }
    controller = {
      replicas  = 1
      resources = { requests = { cpu = "100m", memory = "384Mi" } }
    }
    server = {
      replicas  = var.ha ? 2 : 1
      resources = { requests = { cpu = "50m", memory = "128Mi" } }
    }
    repoServer = {
      replicas  = var.ha ? 2 : 1
      resources = { requests = { cpu = "50m", memory = "192Mi" } }
    }
    applicationSet = {
      replicas  = var.ha ? 2 : 1
      resources = { requests = { cpu = "25m", memory = "96Mi" } }
    }
  })]
}

# What Terraform tells GitOps. ApplicationSets read these labels and annotations.
resource "kubernetes_secret_v1" "in_cluster" {
  metadata {
    name      = "in-cluster"
    namespace = helm_release.argocd.namespace
    labels = {
      "argocd.argoproj.io/secret-type" = "cluster"
      environment                      = var.env
    }
    annotations = {
      region              = var.region
      account_id          = data.aws_caller_identity.current.account_id
      vpc_id              = var.vpc_id
      cluster_name        = var.cluster_name
      domain              = var.domain
      host                = var.host
      loki_bucket         = var.loki_bucket
      backup_bucket       = var.backup_bucket
      incidents_bucket    = var.incidents_bucket
      karpenter_node_role = var.karpenter_node_role
      karpenter_queue     = var.karpenter_queue

      db_master_secret_arn = var.db_master_secret_arn
    }
  }

  data = {
    name   = "in-cluster"
    server = "https://kubernetes.default.svc"
    config = jsonencode({ tlsClientConfig = { insecure = false } })
  }
}

# The root Application, through a chart so plan doesn't need ArgoCD's CRDs.
resource "helm_release" "root" {
  name       = "root"
  repository = "https://argoproj.github.io/argo-helm"
  chart      = "argocd-apps"
  version    = "2.0.10"
  namespace  = helm_release.argocd.namespace

  values = [yamlencode({
    applications = {
      root = {
        namespace = "argocd"
        project   = "default"
        source = {
          repoURL        = "https://github.com/gorshunovr/realworld-eks-platform"
          path           = "gitops/bootstrap"
          targetRevision = "main"
        }
        destination = {
          server    = "https://kubernetes.default.svc"
          namespace = "argocd"
        }
        syncPolicy = {
          automated = { prune = true, selfHeal = true }
        }
      }
    }
  })]

  depends_on = [kubernetes_secret_v1.in_cluster]
}
