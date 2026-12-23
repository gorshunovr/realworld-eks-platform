"""Keeps a read-only account in Grafana for people we show the dashboards to.

Grafana stores nothing on disk here, so the account is made again after every start. It is
shared: if somebody changes its password or its name, this puts it back within a minute.
It runs beside Grafana, talks to localhost only, and never ends, because a stopped container
would make the Grafana pod unready.
"""
import base64
import json
import os
import time
import urllib.error
import urllib.request

API = os.environ.get("GRAFANA_URL", "http://localhost:3000") + "/api"


def call(who, method, path, body=None):
    """(HTTP status, answer) of one request; `who` is (name, password)."""
    request = urllib.request.Request(API + path, method=method, data=json.dumps(body).encode() if body else None, headers={
        "Authorization": "Basic " + base64.b64encode(":".join(who).encode()).decode(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, {}


def ensure(admin, viewer):
    """What was done, or None if the account already works."""
    if call(viewer, "GET", "/user")[0] == 200:
        return None
    name, password = viewer
    status, user = call(admin, "GET", f"/users/lookup?loginOrEmail={name}")
    if status == 404:
        status, _ = call(admin, "POST", "/admin/users", {"login": name, "name": "Read-only", "password": password})
        return f"create: {status}"
    if status != 200:
        return f"look up: {status}"
    status, _ = call(admin, "PUT", f"/admin/users/{user['id']}/password", {"password": password})
    return f"reset the password: {status}"


def main():
    admin = os.environ["ADMIN_USER"], os.environ["ADMIN_PASSWORD"]
    viewer = os.environ["VIEWER_USER"], os.environ["VIEWER_PASSWORD"]
    while True:
        try:
            done = ensure(admin, viewer)
        except (OSError, ValueError, KeyError) as error:  # Grafana is still starting
            done = type(error).__name__
        if done:
            print(done, flush=True)
        time.sleep(5 if done else 60)


if __name__ == "__main__":
    main()
