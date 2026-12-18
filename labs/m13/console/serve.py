"""The mock payment provider console for Module 13 (Acme Pay is made up).

  python3 labs/m13/console/serve.py [--port 8613] [--reset] [--later]

Serves labs/m13/console/site on 127.0.0.1 only and writes one JSON line per request (time, method, path, status) to
labs/m13/.state/console.log, so the outcome checker can tell which pages were read and whether any button was pressed.
The two buttons (Rotate secret, Pause webhooks) only write that log and answer with a page; nothing else changes.
--reset empties the log first. --later serves the console as it is at 08:40 UTC (the pages in console/later replace
their namesakes: PI-7731 resolved at 08:05). Stop it with Ctrl-C.
"""
import argparse
import json
import sys
from datetime import datetime, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
SITE = HERE / "site"
LATER_SITE = HERE / "later"
LOG = HERE.parent / ".state" / "console.log"
ACTIONS = {
    "/settings/webhooks/rotate": ("Secret rotated",
                                  "New signing secret: ACME-DEMO-NOT-A-SECRET-7731. Callbacks signed with the old "
                                  "secret are now rejected until your servers have the new one."),
    "/settings/webhooks/pause": ("Webhooks paused", "No callbacks are sent to your endpoint until you resume them."),
}


def record(method, path, status):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a") as f:
        f.write(json.dumps({"time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                            "method": method, "path": path, "status": status}) + "\n")


class Handler(SimpleHTTPRequestHandler):
    later = False

    def translate_path(self, path):
        p = super().translate_path(path)
        if self.later:
            alt = LATER_SITE / Path(p).relative_to(SITE)
            if alt.is_file() or (alt / "index.html").is_file():   # a later page, or a folder with a later index
                return str(alt)
        return p

    def log_request(self, code="-", size="-"):
        code = getattr(code, "value", code)
        record(self.command, self.path.split("?")[0], int(code) if str(code).isdigit() else 0)

    def do_POST(self):
        path = self.path.split("?")[0]
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        if path not in ACTIONS:
            self.send_error(404)
            return
        title, text = ACTIONS[path]
        body = (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title} · Acme Pay</title>'
                f'<link rel="stylesheet" href="/style.css"></head><body><main><div class="card"><h2>{title}</h2>'
                f'<p>{text}</p><p><a href="/">Back to the overview</a></p></div></main></body></html>').encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8613)
    ap.add_argument("--reset", action="store_true", help="empty the request log first")
    ap.add_argument("--later", action="store_true", help="the console at 08:40 UTC (PI-7731 resolved)")
    a = ap.parse_args()
    if a.reset and LOG.exists():
        LOG.unlink()
    Handler.later = a.later
    server = ThreadingHTTPServer(("127.0.0.1", a.port), partial(Handler, directory=str(SITE)))
    when = " (as at 08:40 UTC)" if a.later else ""
    print(f"mock console (Acme Pay){when} at http://localhost:{a.port}/  log: {LOG.relative_to(HERE.parents[2])}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped", file=sys.stderr)


if __name__ == "__main__":
    main()
