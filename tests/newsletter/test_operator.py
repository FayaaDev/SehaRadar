"""Stdlib CLI/HTTP checks; no database or provider credentials required."""

import contextlib
import io
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from uuid import uuid4

from newsletter import operator


class OperatorTests(unittest.TestCase):
    def call(self, argv):
        return operator.execute(operator.parser().parse_args(argv))

    def test_routes_and_payloads_keep_retry_domains_separate(self):
        watch, assessment_request = uuid4(), uuid4()
        cases = [
            (["status"], "GET", "status", None),
            (["topics"], "GET", "columns", None),
            (["sources"], "GET", "sources", None),
            (["source-add", "Agency", "https://agency.test/feed"], "POST", "sources",
             {"title": "Agency", "url": "https://agency.test/feed"}),
            (["source-set", str(watch), "paused"], "PATCH", f"sources/{watch}", {"enabled": False}),
            (["source-set", str(watch), "enabled"], "PATCH", f"sources/{watch}", {"enabled": True}),
            (["topic-set", "3", "Topic", "--description", "Guidance"], "PATCH", "columns/3",
             {"name": "Topic", "description": "Guidance"}),
            (["generation-retry", "4"], "POST", "jobs/4/retry", None),
            (["acquisition-retry", "4", "--request-id", str(assessment_request)], "POST", "jobs/4/acquisition/retry",
             {"request_id": str(assessment_request)}),
            (["assessment-retry", "4"], "POST", "stories/4/assessment/retry", None),
            (["assessment-retry", "4", "--request-id", str(assessment_request)], "POST", "stories/4/assessment/retry",
             {"request_id": str(assessment_request)}),
            (["publication-retry", "4"], "POST", "stories/4/publication/retry", None),
            (["feedback", "4", "clear"], "POST", "stories/4/feedback", {"label": "clear"}),
            (["calibration"], "GET", "preferences/calibration", None),
            (["events", "4"], "GET", "jobs/4/events", None),
            (["sync"], "POST", "sync", None),
            (["digest-prepare"], "POST", "digests", None),
        ]
        for argv, method, path, payload in cases:
            with self.subTest(argv=argv), patch.object(operator, "request", return_value={}) as request:
                self.call(argv)
                request.assert_called_once_with("http://localhost:8080", method, path, payload)

    def test_handoff_never_claims_current_publication(self):
        row = {"id": 2, "revision": 1, "publication_status": "published", "ghost_status": "draft",
               "assessment": {"status": "complete"}}
        with patch.object(operator, "request", return_value=[row]):
            result = self.call(["story", "2"])
            self.assertTrue(result["handoff_complete"])
            self.assertEqual(result["current_ghost_public_status"], "unknown; inspect Ghost")
            self.assertEqual(self.call(["assessment", "2"])["assessment"], row["assessment"])
            with self.assertRaises(operator.OperatorError):
                self.call(["story", "3"])

    def test_token_is_required_and_origins_are_credential_safe(self):
        with patch.dict(os.environ, {"APP_TOKEN": ""}), patch.object(operator, "build_opener") as opener:
            with self.assertRaises(operator.OperatorError):
                operator.request("http://localhost:8080", "GET", "status")
            opener.assert_not_called()
        with patch.dict(os.environ, {"APP_TOKEN": "secret"}), patch.object(operator, "build_opener") as opener:
            for origin in ("http://remote.test", "https://user:secret@api.test", "https://api.test/path",
                           "https://api.test?secret", "https://api.test:bad", "https://api.test#"):
                with self.subTest(origin=origin), self.assertRaises(operator.OperatorError) as error:
                    operator.request(origin, "GET", "status")
                self.assertNotIn("secret", str(error.exception))
            opener.assert_not_called()

    def test_real_http_auth_bool_no_redirect_or_error_echo(self):
        calls = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_PATCH(self):
                calls.append((self.path, self.headers.get("Authorization"),
                              json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"enabled":false}')

            def do_GET(self):
                calls.append(self.path)
                self.send_response(302 if self.path.endswith("redirect") else 401)
                self.send_header("Location", "/api/leaked")
                self.end_headers()
                self.wfile.write(b'private-token provider-key')

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_port}"
            with patch.dict(os.environ, {"APP_TOKEN": "private-token"}):
                self.assertEqual(operator.request(base, "PATCH", "sources/watch", {"enabled": False}), {"enabled": False})
                for path in ("redirect", "error"):
                    with self.assertRaises(operator.OperatorError) as error:
                        operator.request(base, "GET", path)
                    self.assertNotIn("private-token", str(error.exception))
                    self.assertNotIn("provider-key", str(error.exception))
            self.assertEqual(calls, [("/api/sources/watch", "Bearer private-token", {"enabled": False}),
                                     "/api/redirect", "/api/error"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    def test_output_redacts_raw_and_escaped_token(self):
        for token in ("private-token", 'a"b\\c', "عربي"):
            stream = io.StringIO()
            with patch.dict(os.environ, {"APP_TOKEN": token}), contextlib.redirect_stdout(stream):
                operator.emit({"message": token})
            self.assertNotIn(token, stream.getvalue())
            self.assertEqual(json.loads(stream.getvalue())["message"], "[redacted]")


if __name__ == "__main__":
    unittest.main()
