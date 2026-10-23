"""Synthetic producer subattempts; no workflow or external service writes."""
import json
import os
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import httpx

from newsletter import buffer_x, digest, editorial_memory, monitoring_events, monitoring_observations, services


REAL_CLIENT = httpx.Client


class ProducerTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        writer = patch.object(monitoring_observations, "record_event",
                              side_effect=lambda event, **kw: self.events.append(monitoring_events.validate_event(event)))
        self.writer = writer.start()
        self.addCleanup(writer.stop)

    def generate(self, transport):
        client = httpx.Client(transport=httpx.MockTransport(transport))
        with patch.dict(os.environ, {"LLM_BASE_URL": "https://private.test?token=SECRET",
                                    "LLM_API_KEY": "SECRET", "LLM_MODEL": "synthetic"}), \
                patch.object(services.httpx, "Client", return_value=client):
            return services.generate_story({"id": 7, "source_title": "Title", "source_url": "https://source.test/a",
                                            "raw_content": "SECRET"}, [{"id": 1}])

    def test_provider_and_validation_share_actual_subattempt_without_false_recovery(self):
        responses = iter([{"choices": []}, {"choices": [{"message": {"content": json.dumps(
            {"headline": "Headline", "body": "Body", "column_id": 1})}}]}])
        self.generate(lambda request: httpx.Response(200, json=next(responses)))
        providers = [e for e in self.events if e["operation"] == "provider_request"]
        validations = [e for e in self.events if e["operation"] == "validate_response"]
        self.assertEqual([e["outcome"] for e in providers], ["success", "success"])
        self.assertEqual([e["outcome"] for e in validations], ["failure", "success"])
        self.assertEqual([e["attempt_id"] for e in providers], [e["attempt_id"] for e in validations])
        self.assertEqual(len({e["attempt_id"] for e in providers}), 2)
        self.assertEqual(len({e["operation_id"] for e in self.events}), 1)
        for event in providers:
            self.assertEqual(event["detail"]["http_status"], 200)
            self.assertGreaterEqual(event["detail"]["duration_ms"], 0)
            self.assertEqual(event["references"], {"job_id": "7"})
            self.assertEqual(event["scope"], {"kind": "dependency", "id": "generation_provider"})
        self.assertNotIn("SECRET", json.dumps(self.events))

    def test_provider_timeout_and_http_rejection_leave_safe_subattempt_detail(self):
        def timeout(request):
            raise httpx.ReadTimeout("SECRET", request=request)
        for transport, status in ((timeout, None), (lambda request: httpx.Response(503, text="SECRET"), 503)):
            with self.subTest(status=status):
                self.events.clear()
                with self.assertRaises(services.ServiceError):
                    self.generate(transport)
                self.assertEqual(len(self.events), 1)
                event = self.events[0]
                self.assertEqual((event["operation"], event["outcome"]), ("provider_request", "failure"))
                self.assertEqual(event["detail"].get("http_status"), status)
                self.assertGreaterEqual(event["detail"]["duration_ms"], 0)
                self.assertNotIn("SECRET", json.dumps(self.events))

    def test_artifact_cleanup_failure_is_recorded_without_escaping(self):
        with patch.object(editorial_memory, "memory_context", return_value={"content": "Memory"}), \
                patch.object(editorial_memory, "Path") as path, \
                patch.object(editorial_memory.tempfile, "NamedTemporaryFile") as temporary, \
                patch.object(editorial_memory.os, "fsync"), \
                patch.object(editorial_memory.os, "replace", side_effect=OSError("SECRET")), \
                patch.object(editorial_memory.os, "unlink", side_effect=OSError("SECRET")):
            path.return_value.exists.return_value = False
            temporary.return_value.__enter__.return_value.name = "SECRET"
            editorial_memory._repair_artifact(MagicMock())
        self.assertEqual([(e["operation"], e["outcome"]) for e in self.events],
                         [("artifact", "failure"), ("artifact_cleanup", "failure")])
        self.assertNotIn("SECRET", json.dumps(self.events))

    def test_expired_buffer_claims_keep_attempts_and_uncertainty_without_sending(self):
        db = MagicMock()
        expired = [{"story_id": 7, "claim_token": "claim-7", "mutation_pending": False, "buffer_post_id": "post-7"},
                   {"story_id": 8, "claim_token": "claim-8", "mutation_pending": True, "buffer_post_id": None}]
        def execute(query, params=None):
            result = MagicMock()
            result.fetchone.return_value = {"locked": True} if "pg_try_advisory_lock" in query else None
            result.fetchall.return_value = expired if "RETURNING" in query and "expired" in query else []
            return result
        db.execute.side_effect = execute
        with patch.object(buffer_x, "enabled", return_value=True), \
                patch.object(buffer_x, "configuration"), patch.object(buffer_x, "activate"), \
                patch.object(buffer_x, "connect") as connect, patch.object(buffer_x, "graphql") as send:
            connect.return_value.__enter__.return_value = db
            self.assertFalse(buffer_x.process_buffer_x())
            expired.clear()
            self.assertFalse(buffer_x.process_buffer_x())
        send.assert_not_called()
        failures = [e for e in self.events if e["code"] == "claim_expired"]
        self.assertEqual([e["outcome"] for e in failures], ["failure", "failure"])
        self.assertEqual([e["attempt_id"] for e in failures], ["claim-7", "claim-8"])
        self.assertEqual([e["references"]["story_id"] for e in failures], ["7", "8"])
        self.assertEqual(failures[0]["references"]["buffer_id"], "post-7")
        uncertain = [e for e in self.events if e["code"] == "buffer_held"]
        self.assertEqual([e["outcome"] for e in uncertain], ["uncertain"])
        self.assertEqual(uncertain[0]["attempt_id"], "claim-8")
        self.assertTrue(all(e["operation"] == "delivery" for e in failures + uncertain))
        self.assertTrue(all("last_progress_at" not in e["detail"] for e in failures + uncertain))
        for call in self.writer.call_args_list:
            if call.args[0]["operation"] == "delivery":
                self.assertIs(call.kwargs["conn"], db)

    def test_weekly_early_returns_explain_disabled_unconfigured_and_scheduling(self):
        today = date(2026, 10, 18)
        now = datetime.now(timezone.utc)
        cases = [
            (False, None, today.weekday(), None, "weekly_disabled", "disabled"),
            (True, "SECRET", today.weekday(), None, "weekly_unconfigured", "unknown"),
            (True, None, None, None, "weekly_creation_disabled", "disabled"),
            (True, None, (today.weekday() + 1) % 7, None, "weekly_creation_not_due", "not_due"),
            (True, None, today.weekday(), {"status": "delivered", "updated_at": None},
             "weekly_already_delivered", "not_applicable"),
            (True, None, today.weekday(), {"status": "blocked", "updated_at": None},
             "weekly_creation_blocked", "waiting"),
            (True, None, today.weekday(), {"status": "failed", "updated_at": now},
             "weekly_retry_not_due", "not_due"),
        ]
        for enabled, error, weekday, row, code, state in cases:
            with self.subTest(code=code):
                self.events.clear()
                db = MagicMock()
                db.execute.return_value.fetchall.return_value = []
                db.execute.return_value.fetchone.return_value = row
                with patch.object(digest, "enabled", return_value=enabled), \
                        patch.object(digest, "configuration_error", return_value=error), \
                        patch.object(digest, "scheduled_weekday", return_value=weekday), \
                        patch.object(digest, "local_today", return_value=today), \
                        patch.object(digest, "connect") as connect, patch.object(digest, "build_digest") as build:
                    connect.return_value.__enter__.return_value = db
                    digest.scheduled_digest()
                build.assert_not_called()
                self.assertEqual(len(self.events), 1)
                event = self.events[0]
                self.assertEqual((event["outcome"], event["code"]), ("expected", code))
                self.assertEqual(event["detail"]["execution_state"], state)
                self.assertNotIn("last_success_at", event["detail"])
                if code == "weekly_retry_not_due":
                    self.assertEqual(datetime.fromisoformat(event["detail"]["next_due_at"].replace("Z", "+00:00")),
                                     now + timedelta(hours=1))
                if not enabled or error:
                    connect.assert_not_called()
                self.assertNotIn("SECRET", json.dumps(self.events))

    def test_disabled_weekly_creation_still_refreshes_existing_issues(self):
        week = date(2026, 10, 11)
        db = MagicMock()
        db.execute.return_value.fetchall.return_value = [{"week_start": week, "epi_system": "mmwr"}]
        db.execute.return_value.fetchone.return_value = None
        with patch.object(digest, "enabled", return_value=True), \
                patch.object(digest, "configuration_error", return_value=None), \
                patch.object(digest, "scheduled_weekday", return_value=None), \
                patch.object(digest, "local_today", return_value=date(2026, 10, 18)), \
                patch.object(digest, "connect") as connect, \
                patch.object(digest, "build_digest", return_value={"status": "delivered"}) as build:
            connect.return_value.__enter__.return_value = db
            digest.scheduled_digest()
        build.assert_called_once_with(week + timedelta(days=7), system="mmwr")
        self.assertEqual([(e["operation"], e["outcome"]) for e in self.events],
                         [("scheduled_refresh", "success"), ("scheduled_create", "expected")])

    def test_weekly_due_creation_still_runs_after_cooldown(self):
        today = date(2026, 10, 18)
        for row in (None, {"status": "failed", "updated_at": datetime.now(timezone.utc) - timedelta(hours=2)}):
            with self.subTest(row=row):
                self.events.clear()
                db = MagicMock()
                db.execute.return_value.fetchall.return_value = []
                db.execute.return_value.fetchone.return_value = row
                with patch.object(digest, "enabled", return_value=True), \
                        patch.object(digest, "configuration_error", return_value=None), \
                        patch.object(digest, "scheduled_weekday", return_value=today.weekday()), \
                        patch.object(digest, "local_today", return_value=today), \
                        patch.object(digest, "connect") as connect, \
                        patch.object(digest, "build_digest", return_value={"status": "delivered"}) as build:
                    connect.return_value.__enter__.return_value = db
                    digest.scheduled_digest()
                build.assert_called_once_with(today)
                self.assertEqual([(e["operation"], e["outcome"]) for e in self.events], [("scheduled_create", "success")])

    def test_memory_update_and_condensation_have_distinct_timed_subattempts(self):
        replies = iter(["x" * 2201, "Memory"])
        calls = []
        def respond(request):
            calls.append(json.loads(request.content))
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"memory": next(replies)})}}]})
        with patch.object(editorial_memory.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(
                transport=httpx.MockTransport(respond), **kw)), \
                patch.dict(os.environ, {"LLM_API_KEY": "SECRET"}):
            result = editorial_memory._summarize({"provider": "https://private.test", "model": "synthetic",
                                                  "_monitoring_run_id": 12}, "SECRET", [{"body": "SECRET"}])
        self.assertEqual(result, "Memory")
        self.assertEqual([e["operation"] for e in self.events], ["provider_request", "condense_request"])
        self.assertTrue(all(e["outcome"] == "success" for e in self.events))
        self.assertEqual(len({e["operation_id"] for e in self.events}), 1)
        self.assertEqual(len({e["attempt_id"] for e in self.events}), 2)
        for event in self.events:
            self.assertEqual(event["detail"]["http_status"], 200)
            self.assertGreaterEqual(event["detail"]["duration_ms"], 0)
            self.assertEqual(event["scope"], {"kind": "dependency", "id": "memory_provider"})
            self.assertEqual(event["references"]["evidence"]["key"], {"id": "12"})
        self.assertNotIn("_monitoring", json.dumps(calls))
        self.assertNotIn("SECRET", json.dumps(self.events))

    def test_memory_provider_failures_are_observed_without_retry_or_masking(self):
        def timeout(request):
            raise httpx.ReadTimeout("SECRET", request=request)
        cases = [(timeout, httpx.ReadTimeout, None),
                 (lambda request: httpx.Response(503, text="SECRET"), httpx.HTTPStatusError, 503),
                 (lambda request: httpx.Response(200, json={"choices": []}), IndexError, 200),
                 (lambda request: httpx.Response(200, json={"choices": [{"finish_reason": "length"}]}), ValueError, 200)]
        for respond, error, status in cases:
            for condense in (False, True):
                with self.subTest(status=status, condense=condense):
                    self.events.clear()
                    transport = MagicMock(side_effect=respond)
                    client = httpx.Client(transport=httpx.MockTransport(transport))
                    with patch.object(editorial_memory.httpx, "Client", return_value=client), \
                            patch.dict(os.environ, {"LLM_API_KEY": "SECRET"}), self.assertRaises(error):
                        editorial_memory._complete({"provider": "https://private.test", "model": "synthetic"},
                                                   "SECRET", [], condense=condense)
                    self.assertEqual(transport.call_count, 1)
                    self.assertEqual(len(self.events), 1)
                    event = self.events[0]
                    self.assertEqual(event["outcome"], "failure")
                    self.assertEqual(event["operation"], "condense_request" if condense else "provider_request")
                    self.assertEqual(event["detail"].get("http_status"), status)
                    self.assertNotIn("SECRET", json.dumps(self.events))

    def test_memory_batch_attaches_run_identity_to_real_provider_subcall(self):
        config = {"provider": "https://private.test", "model": "synthetic"}
        run = {"id": 12, **config, "prompt_version": editorial_memory.PROMPT_VERSION,
               "attempts": 0, "summary": "", "cursor": 0, "input_event_ids": [1, 2]}
        db = MagicMock()
        def execute(query, params=None):
            result = MagicMock()
            result.fetchone.return_value = run if "SELECT * FROM newsletter_editorial_memory_runs" in query else {"locked": True, "ready": True}
            return result
        db.execute.side_effect = execute
        client = REAL_CLIENT(transport=httpx.MockTransport(lambda request: httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps({"memory": "Memory"})}}]})))
        with patch.object(editorial_memory, "connect") as connect, \
                patch.object(editorial_memory, "_repair_artifact"), \
                patch.object(editorial_memory, "_configuration", return_value=config), \
                patch.object(editorial_memory, "_batch", return_value=[{"event_id": 1}]), \
                patch.object(editorial_memory.httpx, "Client", return_value=client), \
                patch.dict(os.environ, {"LLM_API_KEY": "SECRET"}):
            connect.return_value.__enter__.return_value = db
            self.assertTrue(editorial_memory.process_editorial_memory())
        self.assertEqual([e["operation"] for e in self.events], ["provider_request", "batch"])
        self.assertTrue(all(e["references"]["evidence"]["key"] == {"id": "12"} for e in self.events))
        self.assertEqual(config, {"provider": "https://private.test", "model": "synthetic"})

    def test_memory_condensation_limit_still_stops_after_three_attempts(self):
        calls = []
        def respond(request):
            calls.append(request)
            return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps({"memory": "x" * 2201})}}]})
        with patch.object(editorial_memory.httpx, "Client", side_effect=lambda **kw: REAL_CLIENT(
                transport=httpx.MockTransport(respond), **kw)), \
                patch.dict(os.environ, {"LLM_API_KEY": "SECRET"}), self.assertRaises(ValueError):
            editorial_memory._summarize({"provider": "https://private.test", "model": "synthetic"}, "", [])
        self.assertEqual(len(calls), 4)
        self.assertEqual([e["operation"] for e in self.events], ["provider_request"] + ["condense_request"] * 3)
        self.assertEqual(len({e["attempt_id"] for e in self.events}), 4)
        self.assertEqual(len({e["operation_id"] for e in self.events}), 1)
