"""Real ASGI request boundary checks; no workflow database or providers required."""

import json
import unittest
from contextlib import ExitStack
from unittest.mock import patch
from uuid import UUID

import psycopg
from fastapi import HTTPException
from fastapi.testclient import TestClient

from newsletter import app as module
from newsletter import monitoring
from newsletter.services import ServiceError


class RequestObservationTests(unittest.TestCase):
    def setUp(self):
        self.routes = list(module.app.router.routes)
        self.events = []
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict("os.environ", {"APP_TOKEN": "request-test-secret",
            "EPINEWS_TELEGRAM_FEEDBACK_TOKEN": "telegram-test-secret"}))
        self.stack.enter_context(patch("newsletter.monitoring_observations.record_event",
            side_effect=lambda event: self.events.append(event) or "persisted"))
        self.client = TestClient(module.app, raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.addCleanup(lambda: setattr(module.app.router, "routes", self.routes))

    def event(self, response, outcome, status):
        identity = response.headers["x-request-id"]
        self.assertEqual(str(UUID(identity)), identity)
        self.assertEqual(len(self.events), 1)
        event = self.events.pop()
        self.assertEqual(event["references"], {"request_id": identity})
        self.assertEqual(event["scope"], {"kind": "request", "id": identity})
        self.assertEqual(event["operation_id"], identity)
        self.assertEqual(event["outcome"], outcome)
        self.assertEqual(event["severity"], "error" if outcome == "failure" else "info")
        self.assertEqual(event["detail"], {"http_status": status})
        return event

    def test_operator_auth_preserves_challenge_and_does_not_reach_db(self):
        with patch.object(module, "connect") as connect:
            response = self.client.get("/api/jobs?password=query-secret",
                headers={"Authorization": "Bearer header-secret", "X-Request-ID": "caller-secret"})
        connect.assert_not_called()
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"detail": "Bearer token required"})
        self.assertEqual(response.headers["www-authenticate"], "Bearer")
        event = self.event(response, "expected", 401)
        self.assertEqual(event["code"], "request_auth_denied")
        self.assertNotIn("secret", json.dumps(event))

    def test_validation_path_query_and_body_never_echo_into_observation(self):
        cases = [("GET", "/api/jobs/path-secret/events", None),
                 ("GET", "/api/stories?order=query-secret", None),
                 ("POST", "/api/columns", {"name": "", "password": "body-secret"})]
        with patch.object(module, "connect") as connect:
            for method, path, body in cases:
                response = self.client.request(method, path, json=body,
                    headers={"Authorization": "Bearer request-test-secret"})
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json(), {"detail": "Invalid request payload or identifier"})
                event = self.event(response, "expected", 422)
                self.assertNotIn("secret", json.dumps(event))
        connect.assert_not_called()

    def test_scoped_telegram_auth_and_unavailable_configuration(self):
        response = self.client.get("/api/telegram/drafts",
            headers={"Authorization": "Bearer request-test-secret"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["www-authenticate"], "Bearer")
        self.event(response, "expected", 401)
        with patch.dict("os.environ", {"EPINEWS_TELEGRAM_FEEDBACK_TOKEN": ""}):
            response = self.client.get("/api/telegram/drafts")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "Telegram feedback authentication unavailable"})
        self.event(response, "failure", 503)
        with patch.dict("os.environ", {"APP_TOKEN": ""}), patch.object(module, "connect") as connect:
            connect.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = []
            response = self.client.get("/api/columns")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])
        self.assertEqual(self.events, [])

    def test_service_and_database_exception_handlers_keep_responses(self):
        cases = [(ServiceError("upstream unavailable"), 502, "upstream unavailable"),
                 (psycopg.OperationalError("password=exception-secret"), 503, "Database unavailable"),
                 (psycopg.errors.UniqueViolation("exception-secret"), 409, "Conflicting name or referenced record"),
                 (psycopg.errors.ForeignKeyViolation("exception-secret"), 409, "Conflicting name or referenced record")]
        for error, status, detail in cases:
            with patch.object(module, "connect", side_effect=error):
                response = self.client.get("/health?token=query-secret")
            self.assertEqual(response.status_code, status)
            self.assertEqual(response.json(), {"detail": detail})
            event = self.event(response, "failure" if status >= 500 else "expected", status)
            self.assertNotIn("secret", json.dumps(event))

    def test_http_exceptions_and_unmatched_routes_are_expected(self):
        @module.app.get("/request-test/{identity}")
        def reject(identity: str):
            raise HTTPException(403, "existing denial", headers={"X-Test": "retained"})

        response = self.client.get("/request-test/path-secret")
        self.assertEqual(response.json(), {"detail": "existing denial"})
        self.assertEqual(response.headers["x-test"], "retained")
        event = self.event(response, "expected", 403)
        self.assertEqual(event["operation"], "GET:%2Frequest-test%2F%7Bidentity%7D")
        response = self.client.get("/unknown/path-secret?key=query-secret")
        self.assertEqual(response.json(), {"detail": "Not Found"})
        self.assertEqual(self.event(response, "expected", 404)["operation"], "GET:unmatched")
        response = self.client.post("/health")
        self.assertEqual(response.status_code, 405)
        self.event(response, "expected", 405)

    def test_unhandled_default_response_and_server_reraise_are_preserved(self):
        with patch.object(module, "connect", side_effect=RuntimeError("https://private/?token=exception-secret")):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.content, b"Internal Server Error")
        self.assertEqual(self.event(response, "failure", 500)["code"], "request_unhandled")
        client = TestClient(module.app)
        try:
            with patch.object(module, "connect", side_effect=RuntimeError("synthetic")):
                with self.assertRaises(RuntimeError):
                    client.get("/health")
        finally:
            client.close()
        self.assertEqual(len(self.events), 1)

    def test_success_ids_are_fresh_even_with_valid_caller_uuid(self):
        with patch.object(module, "connect"):
            first = self.client.get("/health", headers={"X-Request-ID": "00000000-0000-4000-8000-000000000000"})
            second = self.client.get("/health")
        self.assertEqual(first.json(), {"status": "ok"})
        self.assertNotEqual(first.headers["x-request-id"], second.headers["x-request-id"])
        self.assertNotEqual(first.headers["x-request-id"], "00000000-0000-4000-8000-000000000000")
        self.assertEqual(self.events, [])

    def test_monitoring_denials_and_db_failures_use_existing_private_responses(self):
        with patch.object(monitoring, "authorize_monitoring", side_effect=HTTPException(401, "invalid_access_token")):
            response = self.client.get("/monitoring/api/overview")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["error"], "invalid_access_token")
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.event(response, "expected", 401)
        with patch.object(monitoring, "authorize_monitoring", return_value={}), patch.object(
                monitoring, "connect", side_effect=psycopg.OperationalError("db-secret")):
            response = self.client.get("/monitoring/api/overview")
        self.assertEqual(response.status_code, 503)
        self.assertIsNone(response.json()["data"])
        self.event(response, "failure", 503)

    def test_telemetry_failure_and_observer_failure_do_not_recurse_or_change_response(self):
        with patch.object(monitoring, "authorize_monitoring", side_effect=HTTPException(401, "invalid_access_token")), self.assertLogs(module.__name__, "WARNING") as logs:
            response = self.client.post("/monitoring/api/telemetry", json={"secret": "body-secret"})
        self.assertEqual(response.status_code, 401)
        self.assertEqual(self.events, [])
        self.assertIn("monitoring_telemetry_request_failed", logs.output[0])
        for result in ("dropped", RuntimeError("exception-secret")):
            with patch.object(module, "observe", side_effect=result if isinstance(result, Exception) else None,
                              return_value=result) as observe, self.assertLogs(module.__name__, "WARNING") as logs:
                response = self.client.get("/api/jobs")
            self.assertEqual(response.status_code, 401)
            observe.assert_called_once()
            self.assertNotIn("secret", " ".join(logs.output))


if __name__ == "__main__":
    unittest.main()
