"""Self-test of the alert bridge against fake Alertmanager, Prometheus, Loki, Kubernetes,
credential and S3 endpoints. python3 -I tests/bridge_test.py (from tests/check.sh)."""
import http.server
import json
import os
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "files"))
sys.dont_write_bytecode = True
import bridge  # noqa: E402
import redact  # noqa: E402

JWT = "eyJhbGciOiJIUzI1NiJ9.eyJpZCI6MX0.c2lnbmF0dXJl"
SECRETS = [JWT, "someone@example.net", "10.10.3.7", "2001:db8::1", "123456789012", "hunter2hunter2",
           "AKIAABCDEFGHIJKLMNOP", "ip-10-10-3-7", "mydb.abc.us-east-1.rds.amazonaws.com"]
NASTY = f"error Authorization: Token {JWT} user someone@example.net from 10.10.3.7 and 2001:db8::1 " \
        "account 123456789012 password=hunter2hunter2 key AKIAABCDEFGHIJKLMNOP on ip-10-10-3-7 " \
        "db mydb.abc.us-east-1.rds.amazonaws.com at 12:34:56"
store, requests, fail = {}, [], set()


class Fake(http.server.BaseHTTPRequestHandler):
    def send(self, document, status=200):
        body = json.dumps(document).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        requests.append(self.path)
        if any(self.path.startswith(p) for p in fail):
            return self.send({}, 500)
        if self.path.startswith("/api/v1/query_range"):
            return self.send({"data": {"result": [{"metric": {"instance": "10.10.3.7:9100"}, "values": [[1, "2"]]}]}})
        if self.path.startswith("/loki/"):
            return self.send({"data": {"result": [{"stream": {"app": "api"}, "values": [["1", NASTY]]}]}})
        if self.path.startswith("/api/v1/events"):
            return self.send({"items": [{"metadata": {"namespace": "app"}, "involvedObject": {"name": "api-x"},
                                         "type": "Warning", "message": NASTY}]})
        if self.path.startswith("/apis/argoproj.io"):
            return self.send({"items": [{"metadata": {"name": "api"}, "spec": {"values": "123456789012"},
                                         "status": {"health": {"status": "Degraded"},
                                                    "history": [{"revision": "abc"}]}}]})
        if self.path == "/creds":
            assert self.headers["Authorization"] == "pod-token"
            return self.send({"AccessKeyId": "id", "SecretAccessKey": "key", "Token": "session"})
        self.send({}, 404)

    def do_PUT(self):
        assert self.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=id/")
        assert self.headers["x-amz-security-token"] == "session"
        if "/s3" in fail:
            return self.send({}, 500)
        store[self.path] = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.send({})

    def log_message(self, *args):
        pass


def serve(handler):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}"


def webhook(fingerprint="0123456789abcdef", status="firing", **labels):
    return {"version": "4", "alerts": [{
        "status": status, "fingerprint": fingerprint, "startsAt": "2026-01-02T03:04:05.123456789Z",
        "labels": {"alertname": "APIDown", "severity": "critical", "namespace": "app", **labels},
        "annotations": {"runbook_url": bridge.RUNBOOKS + "api-down.md", "summary": "down"},
    }]}


class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        token = pathlib.Path(cls.tmp.name, "token")
        token.write_text("pod-token")
        fake = serve(Fake)
        os.environ.update(BUCKET="b", ENVIRONMENT="staging", AWS_REGION="us-east-1", PROM_URL=fake, LOKI_URL=fake,
                          KUBE_URL=fake, S3_ENDPOINT=fake, AWS_CONTAINER_CREDENTIALS_FULL_URI=fake + "/creds",
                          AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE=str(token))
        bridge.SA = cls.tmp.name
        bridge.log = lambda *args, **fields: None
        cls.url = serve(bridge.Handler) + "/alerts"

    def setUp(self):
        for thing in (store, requests, fail, bridge.seen, bridge.closed, bridge.written):
            thing.clear()

    def post(self, payload):
        request = urllib.request.Request(self.url, json.dumps(payload).encode())
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    def test_bundle_and_index(self):
        self.assertEqual(self.post(webhook()), 200)
        name = "staging/APIDown-0123456789abcdef-20260102T0304.json"
        self.assertEqual(sorted(store), [f"/bundles/{name}", f"/index/{name}"])
        bundle = store[f"/bundles/{name}"]
        for secret in SECRETS:
            self.assertNotIn(secret, bundle)
        self.assertIn("12:34:56", bundle)  # a time is not an address
        parsed = json.loads(bundle)
        self.assertEqual(sorted(parsed), ["alert", "argocd", "events", "logs", "metrics"])
        self.assertEqual(set(parsed["metrics"]), set(bridge.QUERIES))
        self.assertEqual(parsed["argocd"][0]["health"], "Degraded")
        self.assertEqual(json.loads(store[f"/index/{name}"]), {
            "env": "staging", "alert": "APIDown", "startsAt": "2026-01-02T03:04Z", "bundle": f"bundles/{name}",
            "app": "", "severity": "critical", "runbook": bridge.RUNBOOKS + "api-down.md", "state": "firing"})

    def test_credentials_in_many_shapes(self):
        for text, secret in (("postgres://app:S3c!etPw@db:5432/x", "S3c!etPw"),
                             ("aws_secret_access_key=abcDEF123/x+y", "abcDEF123"),
                             ('"SecretAccessKey":"abcDEF123"', "abcDEF123"),
                             ('{\\"password\\":\\"hunter2pw\\"}', "hunter2pw"),
                             ('password "hunter2pw"', "hunter2pw"), ("DB_PASSWORD=hunter2pw", "hunter2pw"),
                             ("to=alice%40example.net", "alice"), ("redis://:pa55word@cache:6379", "pa55word")):
            self.assertNotIn(secret, redact.redact(text), text)
            self.assertTrue(redact.findings(text, loose=True), text)
        for text in ("password=<redacted>", "roll back the api: the password is missing", "see https://example.com:443/a",
                     "JWT_SECRET: ${JWT_SECRET}"):
            self.assertEqual(redact.findings(text, loose=True), [], text)
        self.assertNotIn("eyJ", redact.redact("x" * 990 + " " + JWT)[:1000])

    def test_rollout_state_holds_names_states_and_revisions_only(self):
        bridge.report_rollout()
        self.assertEqual(list(store), ["/index/status/staging.json"])
        written = json.loads(store["/index/status/staging.json"])
        self.assertEqual(written["apps"], {"api": {"sync": None, "health": "Degraded", "revision": None,
                                                   "phase": None}})
        self.assertNotIn("123456789012", store["/index/status/staging.json"])

    def test_which_app_an_alert_is_about(self):
        for labels, app in (({"namespace": "app", "pod": "api-6d5-x"}, "api"),
                            ({"namespace": "app", "pod": "frontend-6d5-x"}, "frontend"),
                            ({"namespace": "app", "pod": "api-migrate-x"}, ""),
                            ({"namespace": "app", "pod": "db-backup-x"}, ""),
                            ({"namespace": "kyverno", "pod": "api-6d5-x"}, ""),
                            ({"alertname": "ArgoCDAppDegraded", "namespace": "argocd", "name": "api"}, "api"),
                            ({"alertname": "ArgoCDAppDegraded", "namespace": "argocd", "name": "loki"}, "")):
            self.assertEqual(bridge.app_of(labels), app, labels)

    def test_duplicates_and_malformed_are_ignored(self):
        self.post(webhook())
        store.clear()
        for payload in (webhook(), webhook(fingerprint="../../x"),
                        webhook(fingerprint="feedfacefeedface", alertname="a/b")):
            self.assertEqual(self.post(payload), 200)
        self.assertEqual(store, {})

    def test_resolved_rewrites_only_the_index_once(self):
        self.post(webhook())
        store.clear()
        requests.clear()
        done = webhook(status="resolved")
        done["alerts"][0]["endsAt"] = "2026-01-02T03:20:00Z"
        self.assertEqual(self.post(done), 200)
        name = "staging/APIDown-0123456789abcdef-20260102T0304.json"
        self.assertEqual(list(store), [f"/index/{name}"])
        index = json.loads(store[f"/index/{name}"])
        self.assertEqual((index["state"], index["endsAt"]), ("resolved", "2026-01-02T03:20Z"))
        self.assertFalse(any(r.startswith("/loki/") for r in requests))  # no evidence collected
        store.clear()
        self.assertEqual(self.post(done), 200)
        self.assertEqual(store, {})

    def test_resolving_a_written_alert_is_not_rate_limited(self):
        for number in range(bridge.MAX_PER_HOUR):
            self.post(webhook(fingerprint=f"{number:016x}"))
        store.clear()
        for fingerprint, expected in ((f"{0:016x}", 1), ("feedfacefeedface", 0)):
            done = webhook(fingerprint=fingerprint, status="resolved")
            done["alerts"][0]["endsAt"] = "2026-01-02T03:20:00Z"
            self.post(done)
            self.assertEqual(len(store), expected)
            store.clear()

    def test_rate_limit(self):
        for number in range(bridge.MAX_PER_HOUR + 3):
            self.post(webhook(fingerprint=f"{number:016x}"))
        self.assertEqual(len(store), 2 * bridge.MAX_PER_HOUR)

    def test_a_namespace_cannot_change_the_log_query(self):
        self.post(webhook(namespace='x"} or {a="b'))
        self.assertTrue(any("namespace%3D%22app%22" in r for r in requests))

    def test_broken_source_still_writes_and_failed_upload_is_retried(self):
        fail.add("/loki/")
        fail.add("/s3")
        self.assertEqual(self.post(webhook()), 500)
        fail.discard("/s3")
        self.assertEqual(self.post(webhook()), 200)
        bundle = json.loads(next(v for k, v in store.items() if k.startswith("/bundles/")))
        self.assertEqual(bundle["logs"], {"error": "HTTPError"})


class RedactTest(unittest.TestCase):
    def test_check_of_model_output(self):
        self.assertEqual(redact.findings("cidr 0.0.0.0/0, a@example.com, version 1.36.0, at 10:11:12"), [])
        self.assertEqual(redact.findings("mail bob@corp.io from 10.10.3.7"), ["email", "ip address"])
        self.assertEqual(redact.findings("sk-ant-api03-abcdefghijklmnop"), ["api key"])
        self.assertEqual(redact.findings('password: {{ .Values.password }}'), [])


if __name__ == "__main__":
    unittest.main()
