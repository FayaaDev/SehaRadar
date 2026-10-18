"""Test-only HTTP source and synthetic OpenAI fixture; no external requests."""

import base64
import html
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit


PNG_BASE64 = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
PNG = base64.b64decode(PNG_BASE64, validate=True)


class Handler(BaseHTTPRequestHandler):
    revision = 1
    fail = False
    image_requests = 0

    def reply(self, status, value, content_type="application/json"):
        body = value if isinstance(value, bytes) else (
            json.dumps(value) if content_type == "application/json" else value).encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/health":
            self.reply(200, {"status": "ok", "revision": Handler.revision, "fail": Handler.fail,
                             "image_requests": Handler.image_requests})
        elif path in ("/source-image.png", "/broken-image.png"):
            if self.headers.get("Authorization") or self.headers.get("Cookie") or self.headers.get("x-api-key"):
                self.reply(400, {"error": "Source image requests must not carry credentials"})
                return
            self.reply(200, PNG if path == "/source-image.png" else b"\x89PNG\r\n\x1a\ncorrupt smoke image", "image/png")
        elif path == "/source":
            self.reply(200, "<!doctype html><html><head><title>Synthetic smoke source</title>"
                       "</head><body><h1>SYNTHETIC SMOKE SOURCE</h1>"
                       f"<p>Revision {Handler.revision}</p>"
                       f"<p>Run {html.escape(urlsplit(self.path).query)}</p>"
                       f'<h2><a href="/source/article-{Handler.revision}?{html.escape(urlsplit(self.path).query, quote=True)}">'
                       f'Synthetic article {Handler.revision}</a></h2>'
                       "<p>This listing is test data, not model input.</p></body></html>", "text/html; charset=utf-8")
        elif match := re.fullmatch(r"/source/article-([1-9][0-9]*)", path):
            revision = int(match[1])
            if revision > Handler.revision:
                self.reply(404, {"error": "Unknown fixture revision"})
                return
            image = parse_qs(urlsplit(self.path).query).get("image", [""])[0]
            image_meta = (f'<meta property="og:image" content="/{image}-image.png">'
                          if image in ("source", "broken") else "")
            self.reply(200, "<!doctype html><html><head><title>Synthetic fixture article</title>"
                        f'<meta property="article:published_time" content="{datetime.now(ZoneInfo("Asia/Riyadh")).date().isoformat()}">'
                       f'{image_meta}'
                        "</head><body><article>"
                       f"<h1>SYNTHETIC SMOKE SOURCE — Revision {revision}</h1>"
                       f"<p>SYNTHETIC SMOKE SOURCE. Revision {revision}. Run {html.escape(urlsplit(self.path).query)}</p>"
                       "<p>Invented test laboratory reports a synthetic milestone. "
                       "Researchers describe repeatable measurements and a controlled experiment, "
                       "with independent checks planned for the next stage. This fictional article "
                       "exists only to exercise capture, model retry and Ghost delivery; it is not real news."
                       "</p></article></body></html>", "text/html; charset=utf-8")
        else:
            self.reply(404, {"error": "Unknown fixture route"})

    def do_POST(self):
        try:
            payload = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            self.reply(400, {"error": "Expected JSON object"})
            return
        if self.path == "/revision":
            Handler.revision += 1
            self.reply(200, {"revision": Handler.revision})
        elif self.path == "/control" and type(payload.get("fail")) is bool:
            Handler.fail = payload["fail"]
            self.reply(200, {"fail": Handler.fail})
        elif self.path == "/v1/images/generations":
            Handler.image_requests += 1
            if self.headers.get("Authorization") != "Bearer smoke-image-key":
                self.reply(401, {"error": "Fixture image key required"})
                return
            if (payload.get("model") != "synthetic-smoke-image" or payload.get("size") != "1536x1024"
                    or type(payload.get("n")) is not int or payload["n"] != 1
                    or "response_format" in payload
                    or not isinstance(payload.get("prompt"), str)
                    or "SYNTHETIC SMOKE STORY" not in payload["prompt"]):
                self.reply(400, {"error": "Expected smoke image model, size and synthetic brief"})
                return
            self.reply(200, {"data": [{"b64_json": PNG_BASE64}]})
        elif self.path == "/v1/chat/completions":
            if self.headers.get("Authorization") != "Bearer smoke-model-key":
                self.reply(401, {"error": "Fixture model key required"})
                return
            if Handler.fail:
                self.reply(503, {"error": "Intentional synthetic provider failure smoke-model-key"})
                return
            try:
                source = json.loads(payload["messages"][1]["content"])["source_content"]
                if payload["model"] != "synthetic-smoke" or "SYNTHETIC SMOKE SOURCE" not in source:
                    raise ValueError
            except (KeyError, IndexError, TypeError, ValueError):
                self.reply(400, {"error": "Expected smoke model and captured synthetic source"})
                return
            story = {"headline": "SYNTHETIC SMOKE STORY — not real news",
                     "body": "SYNTHETIC TEST OUTPUT. Captured source follows:\n\n" + source,
                     "column_id": 1}
            self.reply(200, {"id": "synthetic-smoke", "object": "chat.completion",
                             "model": "synthetic-smoke", "choices": [{"index": 0,
                             "finish_reason": "stop", "message": {"role": "assistant",
                             "content": json.dumps(story)}}]})
        else:
            self.reply(404, {"error": "Unknown fixture route or invalid control"})


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 8090), Handler).serve_forever()
