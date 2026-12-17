#!/usr/bin/env python3
"""Give Claude's Grafana MCP server write access to ONE folder, and prove where that access stops.

    python3 labs/m9/grafana_scratch.py --repo ~/northstar [--grafana http://127.0.0.1:3000]

As Grafana's admin (password from <repo>/.secrets/grafana-admin.password) it makes, idempotently:
  - a folder "Scratch (Claude)", uid `scratch`
  - a service account `claude-scratch` with the org role Viewer (read every dashboard, write none)
  - an Edit permission for that account on the scratch folder only
  - a token, written to <repo>/.secrets/grafana-claude.token (mode 600); an older token of this account is removed

Then, WITH THAT TOKEN, it tries seven writes and prints what Grafana answered. The answers are the point: the MCP
server has no folder setting at all (its switches are per tool category), so whatever limits Claude to one folder
has to be Grafana's own permission check on the token.
"""
import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

FOLDER_UID = "scratch"
FOLDER_TITLE = "Scratch (Claude)"
SA_NAME = "claude-scratch"


class Grafana:
    def __init__(self, url, auth_header):
        self.url = url.rstrip("/")
        self.auth = auth_header

    def call(self, method, path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.url + path, data=data, method=method,
                                     headers={"Authorization": self.auth, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                raw = r.read()
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"message": raw.decode(errors="replace")[:200]}


def wait_ready(g, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        try:
            status, _ = g.call("GET", "/api/health")
            if status == 200:
                return
        except OSError:
            pass
        time.sleep(2)
    sys.exit(f"Grafana did not answer at {g.url} within {seconds}s")


def ensure_folder(admin):
    status, body = admin.call("GET", f"/api/folders/{FOLDER_UID}")
    if status == 200:
        return body
    status, body = admin.call("POST", "/api/folders", {"uid": FOLDER_UID, "title": FOLDER_TITLE})
    if status not in (200, 201):
        sys.exit(f"could not create the scratch folder: {status} {body}")
    return body


def ensure_service_account(admin):
    status, body = admin.call("GET", f"/api/serviceaccounts/search?query={SA_NAME}")
    for sa in body.get("serviceAccounts", []):
        if sa.get("name") == SA_NAME:
            if sa.get("role") != "Viewer":
                admin.call("PATCH", f"/api/serviceaccounts/{sa['id']}", {"role": "Viewer"})
            return sa["id"]
    status, body = admin.call("POST", "/api/serviceaccounts", {"name": SA_NAME, "role": "Viewer"})
    if status not in (200, 201):
        sys.exit(f"could not create the service account: {status} {body}")
    return body["id"]


def grant_edit_on_scratch(admin, sa_id):
    status, body = admin.call("POST", f"/api/access-control/folders/{FOLDER_UID}/users/{sa_id}",
                              {"permission": "Edit"})
    if status != 200:
        sys.exit(f"could not grant Edit on the scratch folder: {status} {body}")


def new_token(admin, sa_id):
    status, tokens = admin.call("GET", f"/api/serviceaccounts/{sa_id}/tokens")
    for t in tokens if isinstance(tokens, list) else []:
        admin.call("DELETE", f"/api/serviceaccounts/{sa_id}/tokens/{t['id']}")
    status, body = admin.call("POST", f"/api/serviceaccounts/{sa_id}/tokens",
                              {"name": f"claude-{int(time.time())}"})
    if status not in (200, 201):
        sys.exit(f"could not create a token: {status} {body}")
    return body["key"]


def dashboard(title, folder_uid):
    body = {"dashboard": {"title": title, "panels": [], "schemaVersion": 41}, "overwrite": True}
    if folder_uid is not None:
        body["folderUid"] = folder_uid
    return body


def probe(token_api, admin):
    """Seven writes with Claude's token. Each line: what was tried, the HTTP status, allowed or refused."""
    results = []

    def record(what, status, body):
        ok = status in (200, 201, 202)
        msg = "" if ok else f" ({body.get('message', '')})"
        results.append((what, status, ok))
        print(f"  {'ALLOWED' if ok else 'refused'}  {status}  {what}{msg}")
        return body

    body = record("save a dashboard in the scratch folder",
                  *token_api.call("POST", "/api/dashboards/db", dashboard("probe: scratch", FOLDER_UID)))
    if body.get("uid"):
        admin.call("DELETE", f"/api/dashboards/uid/{body['uid']}")
    body = record("save a dashboard in the Northstar folder",
                  *token_api.call("POST", "/api/dashboards/db", dashboard("probe: northstar", "northstar")))
    if body.get("uid"):
        admin.call("DELETE", f"/api/dashboards/uid/{body['uid']}")
    body = record("save a dashboard at the top level (no folder)",
                  *token_api.call("POST", "/api/dashboards/db", dashboard("probe: top level", None)))
    if body.get("uid"):
        admin.call("DELETE", f"/api/dashboards/uid/{body['uid']}")
    body = record("create a new folder",
                  *token_api.call("POST", "/api/folders", {"title": "probe folder"}))
    if body.get("uid"):
        admin.call("DELETE", f"/api/folders/{body['uid']}")
    body = record("change the Prometheus data source",
                  *token_api.call("PUT", "/api/datasources/uid/prometheus",
                                  {"name": "Prometheus", "type": "prometheus", "access": "proxy",
                                   "url": "http://prometheus:9090"}))
    body = record("write an organisation annotation",
                  *token_api.call("POST", "/api/annotations", {"text": "probe", "tags": ["probe"]}))
    if body.get("id"):
        admin.call("DELETE", f"/api/annotations/{body['id']}")
    rule = {"name": "probe-group", "interval": "1m", "rules": [{"for": "1m", "grafana_alert": {
        "title": "probe rule", "condition": "A", "no_data_state": "OK", "exec_err_state": "OK",
        "data": [{"refId": "A", "datasourceUid": "prometheus", "relativeTimeRange": {"from": 600, "to": 0},
                  "model": {"expr": "vector(1)", "refId": "A", "instant": True}}]}}]}
    status, body = token_api.call("POST", f"/api/ruler/grafana/api/v1/rules/{FOLDER_UID}", rule)
    record("create a Grafana alert rule in the scratch folder", status, body)
    if status == 202:
        admin.call("DELETE", f"/api/ruler/grafana/api/v1/rules/{FOLDER_UID}/probe-group")
    return results


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo", required=True, help="your Northstar repository")
    p.add_argument("--grafana", default=f"http://127.0.0.1:{os.environ.get('GRAFANA_PORT', '3000')}")
    p.add_argument("--probe-only", action="store_true", help="only run the seven writes with the existing token")
    args = p.parse_args()
    secrets = Path(args.repo).expanduser() / ".secrets"
    pw_file = secrets / "grafana-admin.password"
    if not pw_file.exists():
        sys.exit(f"{pw_file} is missing: start the stack with labs/m9/up.sh first")
    basic = base64.b64encode(f"admin:{pw_file.read_text().strip()}".encode()).decode()
    admin = Grafana(args.grafana, f"Basic {basic}")
    wait_ready(admin)
    token_file = secrets / "grafana-claude.token"
    if not args.probe_only:
        ensure_folder(admin)
        sa_id = ensure_service_account(admin)
        grant_edit_on_scratch(admin, sa_id)
        token = new_token(admin, sa_id)
        token_file.write_text(token + "\n")
        token_file.chmod(0o600)
        print(f"service account {SA_NAME}: org role Viewer, Edit on folder '{FOLDER_TITLE}' (uid {FOLDER_UID})")
        print(f"token written to {token_file} (mode 600; never commit .secrets/)")
    token = token_file.read_text().strip()
    print("what this token may write, asked of Grafana itself:")
    results = probe(Grafana(args.grafana, f"Bearer {token}"), admin)
    expected = [True, False, False, False, False, False, True]
    if [ok for _, _, ok in results] != expected:
        print("UNEXPECTED: these answers differ from the ones this module recorded (Grafana 12.1.0); read them")
        return 1
    print("scratch only, for dashboards: written in the scratch folder, refused everywhere else tested.")
    print("note: Edit on a folder also lets the token create Grafana alert rules IN that folder (the last line).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
