"""Operator/worker integration checks; no database or provider calls required."""
import os
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

from newsletter import app, editorial_memory, operator, worker


class EditorialMemoryOperatorTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"APP_TOKEN": "operator-secret"})
        env.start()
        self.addCleanup(env.stop)
        self.client = TestClient(app.app)
        self.headers = {"Authorization": "Bearer operator-secret"}

    def test_routes_require_operator_credentials_even_in_optional_auth_mode(self):
        with patch.object(app, "connect") as connect:
            for method, path in (("GET", "/api/preferences/editorial-memory"),
                                 ("POST", "/api/preferences/editorial-memory/rebuild")):
                for headers in ({}, {"Authorization": "Bearer telegram-secret"}):
                    self.assertEqual(self.client.request(method, path, headers=headers).status_code, 401)
                with patch.dict(os.environ, {"APP_TOKEN": ""}):
                    self.assertEqual(self.client.request(method, path).status_code, 503)
            connect.assert_not_called()

    def test_inspection_reports_exact_version_unicode_count_pending_and_safe_errors(self):
        memory = {"version_id": 4, "content": "# تفضيلات\n😀 e\u0301\n", "vote_cutoff": 20,
                  "run_id": 3, "provider": "https://model.invalid/v1", "model": "test-model",
                  "prompt_version": "editorial-memory-v1", "created_at": "2026-10-16T00:00:00+00:00"}
        state = {"version_id": 4, "vote_cutoff": 20, "latest_vote": 22, "pending": True,
                 "artifact_error": "Artifact repair pending", "provider_configured": True,
                 "run": {"error": "Editorial memory update unavailable; retry scheduled"}}
        with patch.object(app, "connect") as connect, \
                patch.object(editorial_memory, "memory_status", return_value=state), \
                patch.object(editorial_memory, "memory_context", return_value=memory) as context:
            response = self.client.get("/api/preferences/editorial-memory", headers=self.headers)
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["memory"], memory)
            self.assertEqual(result["character_count"], len(memory["content"]))
            self.assertEqual(result["max_characters"], 2200)
            self.assertEqual(result["rebuild_days"], 7)
            self.assertTrue(result["pending"])
            self.assertEqual(result["run"], state["run"])
            self.assertEqual(result["artifact_error"], state["artifact_error"])
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")
            context.assert_called_once_with(connect.return_value.__enter__.return_value, version_id=4)
            self.assertNotIn("operator-secret", response.text)

    def test_unpublished_memory_is_pending_without_reading_a_racing_latest_version(self):
        with patch.object(app, "connect"), \
                patch.object(editorial_memory, "memory_status", return_value={"version_id": None, "pending": True}), \
                patch.object(editorial_memory, "memory_context") as context:
            result = self.client.get("/api/preferences/editorial-memory", headers=self.headers).json()
            self.assertIsNone(result["memory"])
            self.assertEqual(result["character_count"], 0)
            self.assertTrue(result["pending"])
            context.assert_not_called()

    def test_rebuild_only_queues_inside_transaction(self):
        with patch.object(app, "connect") as connect, \
                patch.object(editorial_memory, "request_rebuild", return_value={"rebuild_requested": 2}) as rebuild, \
                patch.object(editorial_memory, "process_editorial_memory") as process:
            response = self.client.post("/api/preferences/editorial-memory/rebuild", headers=self.headers)
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.json(), {"rebuild_requested": 2, "pending": True})
            self.assertEqual(response.headers["Cache-Control"], "private, no-store")
            db = connect.return_value.__enter__.return_value
            db.transaction.return_value.__enter__.assert_called_once()
            rebuild.assert_called_once_with(db)
            process.assert_not_called()

    def test_database_failure_does_not_echo_credentials(self):
        with patch.object(app, "connect", side_effect=psycopg.OperationalError("private-provider-key")):
            for method, path in (("GET", "/api/preferences/editorial-memory"),
                                 ("POST", "/api/preferences/editorial-memory/rebuild")):
                response = self.client.request(method, path, headers=self.headers)
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json(), {"detail": "Database unavailable"})

    def test_cli_inspect_and_rebuild_use_existing_authenticated_transport(self):
        for command, method, path in (
                ("editorial-memory", "GET", "preferences/editorial-memory"),
                ("editorial-memory-rebuild", "POST", "preferences/editorial-memory/rebuild")):
            with self.subTest(command=command), patch.object(operator, "request", return_value={"pending": True}) as request:
                args = operator.parser().parse_args(["--base-url", "http://localhost:19080", command])
                self.assertEqual(operator.execute(args), {"pending": True})
                request.assert_called_once_with("http://localhost:19080", method, path, None)

    def test_worker_attempts_one_batch_each_tick_and_isolates_safe_failure(self):
        for error in (None, ValueError("private-provider-key")):
            with self.subTest(error=type(error).__name__), ExitStack() as stack:
                for name in ("discovery_interval_hours", "scheduled_weekday", "epi_system", "newsroom_timezone",
                             "source_max_age_days", "output_format", "initialize", "Thread", "connect"):
                    stack.enter_context(patch.object(worker, name))
                activated = stack.enter_context(patch.object(worker.source_assessment, "activate"))
                stack.enter_context(patch.object(worker, "sync_sources", side_effect=psycopg.OperationalError()))
                stack.enter_context(patch.object(worker, "process_one", return_value=False))
                process = stack.enter_context(patch.object(worker, "process_editorial_memory", side_effect=error))
                digest = stack.enter_context(patch.object(worker, "scheduled_digest"))
                warning = stack.enter_context(patch.object(worker.logging, "warning"))
                stack.enter_context(patch.object(worker.time, "sleep", side_effect=InterruptedError("end tick")))
                with self.assertRaises(InterruptedError):
                    worker.main()
                process.assert_called_once_with()
                activated.assert_called_once_with(worker.connect.return_value.__enter__.return_value)
                digest.assert_called_once_with()
                self.assertNotIn("private-provider-key", str(warning.call_args_list))


if __name__ == "__main__":
    unittest.main()
