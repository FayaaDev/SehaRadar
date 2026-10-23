"""Loopback-published smoke entry; supplies only the synthetic owner assertion."""
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import httpx

from monitoring_fixture import token


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, body=b"", content_type="text/plain", location=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("CDN-Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        if location:
            self.send_header("Location", location)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def proxy(self):
        host = self.headers.get("Host", "")
        if host not in {"localhost:19082", "127.0.0.1:19082"}:
            return self.respond(403)
        path = urlsplit(self.path).path
        if path != "/monitoring" and not path.startswith("/monitoring/"):
            return self.respond(404)
        headers = {"Cf-Access-Jwt-Assertion": token()}
        body = None
        if self.command == "POST":
            if path != "/monitoring/api/telemetry":
                return self.respond(405)
            if self.headers.get("Origin") != "http://" + host:
                return self.respond(403)
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                return self.respond(400)
            if not 0 <= length <= 4096 or self.headers.get("Transfer-Encoding"):
                return self.respond(413)
            body = self.rfile.read(length)
            headers.update({"Content-Type": self.headers.get("Content-Type", "application/json"),
                "Origin": os.environ["MONITORING_PUBLIC_ORIGIN"], "Sec-Fetch-Site": "same-origin"})
        try:
            with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
                response = client.request(self.command, os.environ["MONITORING_LOCAL_UPSTREAM"] + self.path,
                    headers=headers, content=body)
            self.respond(response.status_code, response.content,
                response.headers.get("Content-Type", "application/octet-stream"), response.headers.get("Location"))
        except httpx.HTTPError:
            self.respond(502, b"Smoke monitoring origin unavailable")

    do_GET = do_HEAD = do_POST = proxy


def check():
    with httpx.Client(base_url="http://127.0.0.1:8080", headers={"Host": "localhost:19082"},
            trust_env=False, timeout=30) as client:
        shell = client.get("/monitoring/")
        assert shell.status_code == 200 and "text/html" in shell.headers["Content-Type"]
        assets = re.findall(r'(?:src|href)="(/monitoring/[^"?#]+\.(?:js|css))', shell.text)
        assert assets
        for path in ["/monitoring/jobs", *assets, "/monitoring/api/overview", "/monitoring/api/jobs"]:
            response = client.get(path)
            assert response.status_code == 200, (path, response.status_code)
            assert "no-store" in response.headers["Cache-Control"]
        assert client.get("/monitoring/api/auth").status_code == 204
        assert client.get("/monitoring/", headers={"Host": "other.test:19082"}).status_code == 403
        assert client.get("/api/sources").status_code == 404
        assert client.get("/ghost/").status_code == 404
        assert client.post("/monitoring/api/jobs/1/retry").status_code == 405
        assert client.post("/monitoring/api/telemetry", headers={"Origin": "http://other.test"}).status_code == 403
        assert client.post("/monitoring/api/telemetry", content="{}",
            headers={"Origin": "http://localhost:19082", "Content-Type": "application/json"}).status_code == 422
        assert client.get("/monitoring/", headers={"Cf-Access-Jwt-Assertion": "invalid"}).status_code == 200
    assert httpx.get(os.environ["MONITORING_LOCAL_UPSTREAM"] + "/monitoring/api/auth",
        trust_env=False, timeout=30).status_code == 401
    print("Local entry shell/assets/API, origin, route scope and upstream authentication checks passed")


if __name__ == "__main__":
    if os.environ.get("MONITORING_ENVIRONMENT") != "epinews-smoke":
        raise RuntimeError("Smoke configuration required")
    if sys.argv[1:] == ["--check"]:
        check()
    else:
        ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
