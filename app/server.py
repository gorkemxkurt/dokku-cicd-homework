"""Dokku'ya deploy edilen küçük demo uygulama (yalnızca Python standart kütüphanesi)."""
import json
import os
import socket
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

VERSION = "1.0.0"
STARTED = datetime.now(timezone.utc).isoformat(timespec="seconds")


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype):
        data = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        info = {
            "app": "dokku-demo",
            "version": VERSION,
            "git_rev": os.environ.get("GIT_REV", "unknown")[:7],
            "hostname": socket.gethostname(),
            "started_at": STARTED,
        }
        if self.path == "/health":
            self._send(200, "ok\n", "text/plain")
        elif self.path == "/version":
            self._send(200, json.dumps(info) + "\n", "application/json")
        elif self.path == "/":
            self._send(200, (
                "<!doctype html><meta charset=utf-8><title>Dokku Demo</title>"
                "<body style='font-family:sans-serif;max-width:40em;margin:4em auto'>"
                f"<h1>Merhaba Dokku! 🚀</h1><p>Sürüm: <b>{VERSION}</b></p>"
                f"<p>Commit: <code>{info['git_rev']}</code></p>"
                f"<p>Container: <code>{info['hostname']}</code> · Başlangıç: {STARTED}</p>"
                "<p>GitHub Actions (self-hosted runner) → Dokku ile deploy edildi.</p>"
            ), "text/html; charset=utf-8")
        else:
            self._send(404, "not found\n", "text/plain")

    def log_message(self, fmt, *args):
        print("%s - %s" % (self.address_string(), fmt % args), flush=True)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"dokku-demo {VERSION} listening on :{port}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
