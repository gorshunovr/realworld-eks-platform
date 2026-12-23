# Certificate expiring

**Alert:** `CertificateExpiring` (warning, under 14 days)

**Meaning:** cert-manager has not renewed an internal certificate. It is the one Kubernetes uses to call the load balancer controller. The public certificate is another one: ACM renews it, and the job `uptime` in `incidents.yml` checks the site.

## First checks
1. `kubectl get certificate -A`
2. `kubectl -n <namespace> describe certificate <name>`
3. `kubectl -n cert-manager logs deploy/cert-manager --tail=50`

## Likely causes and fixes
| Sign | Do |
|---|---|
| cert-manager is not running | Repair it; it renews by itself. |
| Renewed, but still an error `x509: unknown authority` | `cert-manager-cainjector` did not update the webhook. Check its log. |

If it expires, the running site keeps working, but changes to an Ingress are refused.

**Escalate** when the public certificate is the problem: check its validation record in Route 53.
