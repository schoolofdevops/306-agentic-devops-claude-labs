"""Offline tests for labs/m1/probe.sh, the GET-only probe validate.sh gives Claude instead of curl.

No Docker and no Claude: a throwaway HTTP server on localhost stands in for orders-api.
"""
import http.server
import os
import pathlib
import subprocess
import threading

import pytest

PROBE = pathlib.Path(__file__).resolve().parents[3] / "labs" / "m1" / "probe.sh"


def run(*args, env_extra=None):
    env = dict(os.environ, **(env_extra or {}))
    return subprocess.run(["bash", str(PROBE), *args], capture_output=True, text=True, env=env, timeout=20)


@pytest.fixture
def server():
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _reply(self):
            seen.append((self.command, self.path))
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = do_DELETE = do_PUT = _reply

        def log_message(self, *a):
            pass

    httpd = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd.server_address[1], seen
    httpd.shutdown()


@pytest.mark.parametrize("args", [
    [],
    ["postgres", "/healthz"],                      # only the two HTTP services
    ["orders-api"],                               # a path is required
    ["orders-api", "healthz"],                    # the path starts with /
    ["orders-api", "/api/v1/orders -X POST"],     # no spaces, so no extra curl options
    ["orders-api", "/x;rm -rf /"],                # no shell characters
    ["orders-api", "/healthz", "-X", "POST"],      # no extra arguments
    ["orders-api", "http://example.com/"],        # never another host
])
def test_probe_refuses_anything_but_a_service_and_a_plain_path(args):
    r = run(*args)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "usage" in r.stderr


def test_probe_sends_one_get_to_the_service_port(server):
    port, seen = server
    r = run("orders-api", "/api/v1/orders?limit=5", env_extra={"ORDERS_API_PORT": str(port)})
    assert r.returncode == 0, r.stderr
    assert seen == [("GET", "/api/v1/orders?limit=5")]
    assert '{"status":"ok"}' in r.stdout
    assert "HTTP 200" in r.stdout


def test_probe_uses_the_inventory_port_variable(server):
    port, seen = server
    r = run("inventory-api", "/healthz", env_extra={"INVENTORY_API_PORT": str(port)})
    assert r.returncode == 0, r.stderr
    assert seen == [("GET", "/healthz")]


def test_probe_reports_no_answer_when_nothing_listens():
    r = run("orders-api", "/healthz", env_extra={"ORDERS_API_PORT": "1"})
    assert r.returncode == 1
    assert "no answer" in r.stdout
