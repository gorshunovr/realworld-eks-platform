# GitOps

## How it bootstraps
1. Terraform installs ArgoCD in `argocd`, the cluster secret (label `environment`, annotations) and one root Application for `gitops/bootstrap` on `main`.
2. `bootstrap/` adds the AppProjects and an ApplicationSet. For the cluster secret it creates `rwp-<env>`, which renders `platform/` with the annotations as values.
3. `platform/values.yaml` lists every Application with its sync wave; `platform/versions/<env>.yaml` pins each chart's version per environment, so a new version reaches staging before prod.

| Wave | Applications |
|---|---|
| -2 | monitoring CRDs |
| -1 | cert-manager |
| 0 | load balancer controller, External Secrets, Kyverno, Argo Rollouts, Karpenter, ExternalDNS |
| 1 | Reloader, StorageClass, NodePool, secret store, image policies |
| 2 | namespace `app`, network policies, Ingress, monitoring |
| 3 | `api`, `frontend` |

**Ordering:** app-of-apps sync waves. ArgoCD has no built-in health check for `Application`, so `bootstrap/argocd.yaml` adds one to `argocd-cm`; without it a wave would not wait. Progressive syncs were not used: they need a controller feature flag and turn off automated sync. Waves order the first install; later commits sync each Application on its own, with retries.

**ArgoCD does not manage itself.** Terraform owns its Helm release, and a second owner would fight it. Git owns only the health-check key.

## How a digest moves
CI writes `image.digest` in `apps/<app>/envs/staging.yaml`. A promotion pull request copies it, with the chart versions, to prod. ArgoCD then:
1. reads the master credentials (`db-migrate`, a PreSync hook) and runs `api migrate`;
2. rolls `api` out as a canary (10, 50, 100 %) and `frontend` as a rolling update;
3. Kyverno admits the pods only if the image is referenced by digest and signed by `build.yml` on `main`.

A zero digest is a placeholder: `api` and `frontend` stay unhealthy until CI writes a real one.

## Add an app
1. Create `apps/<name>/` (a chart) with `envs/staging.yaml` and `envs/prod.yaml`.
2. Add it to `components` in `platform/values.yaml` with `project: apps`, `wave: 3`, `envFile: true`.
3. Add its NetworkPolicy and Ingress path in `apps/base` (everything is denied by default).

## Add an environment
Create it in Terraform with the cluster secret's label and annotations, then add `envs/<env>.yaml` to each app. ExternalDNS treats anything but `prod` as a subdomain of the zone.

## Monitoring
`platform/monitoring` holds the dashboards, alert rules, log shipping and the alert bridge; the charts are in `platform/values.yaml`. The bridge appears once the cluster secret has the annotation `incidents_bucket`. Every alert links to a page in `docs/runbooks`.

## Before destroying an environment
The ALB, DNS records, volumes and Karpenter nodes must go while their controllers still run. `infra/env.sh <env> destroy` does this: see [build and destroy](../infra/README.md#build-and-destroy).

## Check
`gitops/validate.sh` renders both environments with fake facts and runs kubeconform, the Kyverno tests and trivy. Signature verification itself can only be tested on a cluster.
