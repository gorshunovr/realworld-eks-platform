#!/usr/bin/env python3
"""Alert bridge: Alertmanager webhook in, one redacted evidence bundle per alert in S3.

It runs a fixed set of queries, never one taken from the alert, holds no GitHub
credentials and can only write to its bucket. Standard library only, so it runs
on a pinned public Python image with no build.

  bundles/<env>/<alert>-<fingerprint>-<start>.json   the evidence
  index/<env>/<same name>.json                       names and firing/resolved; incidents.yml reads these
"""
import collections
import datetime
import hashlib
import hmac
import http.server
import json
import os
import re
import ssl
import sys
import threading
import time
import urllib.parse
import urllib.request

from redact import redact

RUNBOOKS = "https://github.com/gorshunovr/realworld-eks-platform/blob/main/docs/runbooks/"
SA = os.environ.get("SERVICEACCOUNT_DIR", "/var/run/secrets/kubernetes.io/serviceaccount")
MAX_PER_HOUR = int(os.environ.get("MAX_PER_HOUR", "6"))
QUERIES = {
    "api_requests_by_status": 'sum by (status) (rate(http_requests_total{namespace="app"}[5m]))',
    "api_5xx_by_route": 'sum by (route, status) (rate(http_requests_total{namespace="app",status=~"5.."}[5m]))',
    "api_p95_by_route": 'histogram_quantile(0.95, sum by (le, route) (rate(http_request_duration_seconds_bucket{namespace="app"}[5m])))',
    "api_cache": 'sum by (result) (rate(cache_requests_total{namespace="app"}[5m]))',
    "api_db_pool_in_use": 'sum by (pod) (go_sql_in_use_connections{namespace="app"})',
    "restarts": "sum by (namespace, pod) (increase(kube_pod_container_status_restarts_total[15m])) > 0",
    "pending_pods": 'sum by (namespace, pod) (kube_pod_status_phase{phase="Pending"}) > 0',
    "node_memory_available": "node_memory_MemAvailable_bytes",
    "targets_down": "up == 0",
    "firing_alerts": 'ALERTS{alertstate="firing"}',
}
LOG_FILTER = '|~ "(?i)(error|warn|panic|fatal|timeout|denied|refused)"'

seen = {}  # (fingerprint, startsAt) -> time written; the object name repeats too, so a restart only rewrites
closed = {}  # the same, for resolved
written = collections.deque()
lock = threading.Lock()


def log(msg, level="INFO", **fields):
    print(json.dumps({"level": level, "msg": msg, **fields}), flush=True)


def get_json(url, headers=None, context=None):
    request = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(request, timeout=10, context=context) as response:
        return json.load(response)


# ---------- the fixed collectors

def prometheus(start, end):
    out = {}
    for name, query in QUERIES.items():
        params = urllib.parse.urlencode({"query": query, "start": start, "end": end, "step": 60})
        result = get_json(f"{os.environ['PROM_URL']}/api/v1/query_range?{params}")["data"]["result"]
        out[name] = result[:20]
    return out


def loki(namespace, start, end):
    params = urllib.parse.urlencode({
        "query": f'{{namespace="{namespace}"}} {LOG_FILTER}', "limit": 200, "direction": "backward",
        "start": int(start * 1e9), "end": int(end * 1e9),
    })
    streams = get_json(f"{os.environ['LOKI_URL']}/loki/api/v1/query_range?{params}")["data"]["result"]
    lines = [(v[0], s["stream"].get("app", ""), redact(v[1])[:1000]) for s in streams for v in s["values"]]
    return [{"ns": ts, "app": app, "line": line} for ts, app, line in sorted(lines)[-200:]]


def kube(path):
    with open(f"{SA}/token") as token:
        headers = {"Authorization": f"Bearer {token.read().strip()}"}
    url = os.environ.get("KUBE_URL", "https://kubernetes.default.svc") + path
    context = ssl.create_default_context(cafile=f"{SA}/ca.crt") if url.startswith("https") else None
    return get_json(url, headers, context)


def events():
    items = [{
        "namespace": e["metadata"].get("namespace"), "kind": e["involvedObject"].get("kind"),
        "name": e["involvedObject"].get("name"), "type": e.get("type"), "reason": e.get("reason"),
        "message": redact(e.get("message", ""))[:500], "count": e.get("count"),
        "last": e.get("lastTimestamp") or e.get("eventTime") or "",
    } for e in kube("/api/v1/events?limit=500")["items"]]
    return sorted(items, key=lambda e: (e["type"] == "Warning", e["last"]))[-100:]


def argocd():
    return [{
        "name": a["metadata"]["name"],
        "sync": a.get("status", {}).get("sync", {}).get("status"),
        "health": a.get("status", {}).get("health", {}).get("status"),
        "history": [{"revision": h.get("revision"), "deployedAt": h.get("deployedAt")}
                    for h in a.get("status", {}).get("history", [])[-3:]],
    } for a in kube("/apis/argoproj.io/v1alpha1/namespaces/argocd/applications")["items"]]


def scrub(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: scrub(v) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v) for v in value]
    return value


def collect(alert, started):
    end = time.time()
    start = max(started - 1800, end - 6 * 3600)
    namespace = alert["labels"].get("namespace", "app")
    if not re.fullmatch(r"[a-z0-9-]{1,63}", namespace):
        namespace = "app"
    bundle = {"alert": {k: alert.get(k) for k in ("labels", "annotations", "startsAt", "fingerprint")}}
    for name, source in (("metrics", lambda: prometheus(start, end)), ("logs", lambda: loki(namespace, start, end)),
                         ("events", events), ("argocd", argocd)):
        try:
            bundle[name] = source()
        except Exception as error:  # a broken source is evidence too; keep the rest
            bundle[name] = {"error": type(error).__name__}
            log("collector failed", "WARN", source=name, error=type(error).__name__)
    return scrub(bundle)


# ---------- S3 PutObject, signed by hand (Signature Version 4) with Pod Identity credentials

def credentials():
    with open(os.environ["AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE"]) as token:
        return get_json(os.environ["AWS_CONTAINER_CREDENTIALS_FULL_URI"], {"Authorization": token.read().strip()})


def signed_headers(host, path, body, creds, region, now):
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    payload = hashlib.sha256(body).hexdigest()
    headers = {"host": host, "x-amz-content-sha256": payload, "x-amz-date": stamp,
               "x-amz-security-token": creds["Token"]}
    names = ";".join(sorted(headers))
    canonical = "\n".join(["PUT", path, "", "".join(f"{k}:{headers[k]}\n" for k in sorted(headers)), names, payload])
    scope = f"{stamp[:8]}/{region}/s3/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", stamp, scope, hashlib.sha256(canonical.encode()).hexdigest()])
    key = ("AWS4" + creds["SecretAccessKey"]).encode()
    for part in (stamp[:8], region, "s3", "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    signature = hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()
    headers["authorization"] = (f"AWS4-HMAC-SHA256 Credential={creds['AccessKeyId']}/{scope}, "
                                f"SignedHeaders={names}, Signature={signature}")
    return headers


def put_object(key, document):
    region, bucket = os.environ["AWS_REGION"], os.environ["BUCKET"]
    endpoint = os.environ.get("S3_ENDPOINT", f"https://{bucket}.s3.{region}.amazonaws.com")
    path = "/" + urllib.parse.quote(key)
    body = json.dumps(document, indent=1).encode()
    headers = signed_headers(urllib.parse.urlsplit(endpoint).netloc, path, body, credentials(), region,
                             datetime.datetime.now(datetime.timezone.utc))
    with urllib.request.urlopen(urllib.request.Request(endpoint + path, body, headers, method="PUT"), timeout=20):
        pass


# ---------- rollout state
# GitHub cannot reach the cluster, so staging-verify reads this object instead: names,
# sync and health states and revisions of the ArgoCD applications, nothing else.

def rollout_state(applications, env, now):
    return {"env": env, "time": f"{now:%Y-%m-%dT%H:%M:%SZ}", "apps": {
        a["metadata"]["name"]: {
            "sync": a.get("status", {}).get("sync", {}).get("status"),
            "health": a.get("status", {}).get("health", {}).get("status"),
            "revision": a.get("status", {}).get("sync", {}).get("revision"),
            "phase": a.get("status", {}).get("operationState", {}).get("phase"),
        } for a in applications}}


def report_rollout():
    env = os.environ["ENVIRONMENT"]
    items = kube("/apis/argoproj.io/v1alpha1/namespaces/argocd/applications")["items"]
    put_object(f"index/status/{env}.json", rollout_state(items, env, datetime.datetime.now(datetime.timezone.utc)))


def report_forever():
    while True:
        try:
            report_rollout()
        except Exception as error:  # the next minute tries again
            log("rollout report failed", "WARN", error=type(error).__name__)
        time.sleep(60)


# ---------- the webhook

def app_of(labels):
    """"api" or "frontend" when the alert is about that app, else "". Not its jobs."""
    if labels.get("alertname") == "ArgoCDAppDegraded":
        return labels["name"] if labels.get("name") in ("api", "frontend") else ""
    match = re.match(r"(api|frontend)-(?!migrate)", labels.get("pod", ""))
    return match[1] if match and labels.get("namespace") == "app" else ""


def handle(alert):
    """Writes the bundle of a firing alert, or marks its index object resolved, unless that
    was done already or too much was written."""
    resolved = alert.get("status") == "resolved"
    done = closed if resolved else seen
    labels = alert.get("labels", {})
    name = labels.get("alertname", "")
    fingerprint = alert.get("fingerprint", "")
    if not (re.fullmatch(r"[A-Za-z0-9_]{1,80}", name) and re.fullmatch(r"[0-9a-f]{8,64}", fingerprint)):
        log("ignored a malformed alert", "WARN")
        return
    began = datetime.datetime.fromisoformat(alert["startsAt"].replace("Z", "+00:00"))
    identity = (fingerprint, alert["startsAt"])
    now = time.time()
    if now - done.get(identity, 0) < 86400:
        return
    while written and now - written[0] > 3600:
        written.popleft()
    # Resolving an alert that was written is always allowed: else its incident never closes.
    if len(written) >= MAX_PER_HOUR and not (resolved and identity in seen):
        log("rate limit reached, nothing written", "WARN", alert=name)
        return  # Alertmanager sends it again after repeat_interval

    env = os.environ["ENVIRONMENT"]
    key = f"{env}/{name}-{fingerprint}-{began:%Y%m%dT%H%M}.json"
    severity = labels.get("severity")
    runbook = alert.get("annotations", {}).get("runbook_url", "")
    record = {
        "env": env, "alert": name, "startsAt": f"{began:%Y-%m-%dT%H:%MZ}", "bundle": f"bundles/{key}",
        "app": app_of(labels),
        "severity": severity if severity in ("critical", "warning") else "unknown",
        "runbook": runbook if re.fullmatch(re.escape(RUNBOOKS) + r"[a-z0-9-]+\.md", runbook) else "",
    }
    if resolved:
        # Only the index object is rewritten: the evidence of the firing alert stays.
        ended = datetime.datetime.fromisoformat(alert["endsAt"].replace("Z", "+00:00"))
        put_object(f"index/{key}", {**record, "state": "resolved", "endsAt": f"{ended:%Y-%m-%dT%H:%MZ}"})
    else:
        put_object(f"bundles/{key}", collect(alert, began.timestamp()))
        put_object(f"index/{key}", {**record, "state": "firing"})
    done[identity] = now
    if not (resolved and identity in seen):
        written.append(now)
    log("resolved" if resolved else "bundle written", alert=name)


class Handler(http.server.BaseHTTPRequestHandler):
    timeout = 30

    def reply(self, status):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.reply(200 if self.path == "/healthz" else 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if self.path != "/alerts" or not 0 < length <= 1_000_000:
            return self.reply(404 if self.path != "/alerts" else 413)
        try:
            alerts = json.loads(self.rfile.read(length))["alerts"]
            with lock:
                for alert in alerts:
                    if alert.get("status") in ("firing", "resolved"):
                        handle(alert)
        except Exception as error:  # 500 makes Alertmanager retry
            log("request failed", "ERROR", error=type(error).__name__)
            return self.reply(500)
        self.reply(200)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    for required in ("BUCKET", "ENVIRONMENT", "AWS_REGION", "PROM_URL", "LOKI_URL"):
        if not os.environ.get(required):
            sys.exit(f"{required} is not set")
    log("listening")
    threading.Thread(target=report_forever, daemon=True).start()
    http.server.ThreadingHTTPServer(("", int(os.environ.get("PORT", "8080"))), Handler).serve_forever()
