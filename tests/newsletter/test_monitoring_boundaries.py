"""Synthetic boundary checks; run only in disposable epinews-smoke Docker containers."""

import base64
import json
import os
import tempfile
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from threading import Event, Thread
from unittest.mock import MagicMock, patch
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from newsletter import articles, buffer_x, digest, editorial_memory, monitoring_events, monitoring_observations as observations
from newsletter import physical, publication, services, worker, monitor, db as database


class BoundaryTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        def record(event, **kwargs):
            self.events.append(monitoring_events.validate_event(event))
            return "persisted"
        self.writer = patch.object(observations, "record_event", side_effect=record)
        self.writer.start()
        self.addCleanup(self.writer.stop)
        registry = patch.dict(observations.WORKER_THREADS, clear=True)
        registry.start()
        self.addCleanup(registry.stop)

    def outcomes(self, component, operation):
        return [e["outcome"] for e in self.events if (e["component"], e["operation"]) == (component, operation)]

    def test_prejob_discovery_failure_then_success_and_not_due(self):
        db = MagicMock()
        db.execute.return_value.__iter__.return_value = iter([])
        watch = {"url": "https://source.test", "fetch_backend": "html_requests"}
        history = MagicMock()
        history.json.return_value = {}
        with patch.object(articles, "cd_request", return_value=history), patch.object(articles, "render_page") as render:
            render.side_effect = services.ServiceError("https://private.test?token=SECRET")
            self.assertIsNotNone(articles.sync_articles(db, None, "source-1", watch, None))
            render.side_effect = None
            render.return_value = {"url": watch["url"], "links": []}
            self.assertIsNone(articles.sync_articles(db, None, "source-1", watch, None))
            db.execute.return_value.fetchone.return_value = {"discovery_failed": False}
            articles.sync_articles(db, None, "source-1", watch, None, discover=False)
        self.assertEqual(self.outcomes("discovery", "discover"), ["failure", "success", "expected"])
        self.assertNotIn("SECRET", json.dumps(self.events))
        for event in self.events:
            self.assertEqual(event["references"]["source_id"], "source-1")
            self.assertNotIn("job_id", event["references"])

    def test_renderer_distinguishes_missing_rejected_decoded_without_losing_text(self):
        page = {"url": "https://source.test/a", "title": "Title", "text": "body " * 50, "links": []}
        with httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=page))) as client:
            for image, expected in ((None, "not_supplied"), ("SECRET-invalid", "rejected"),
                                    (base64.b64encode(b"\x89PNG\r\n\x1a\nimage").decode(), "decoded")):
                page.update(source_image=image, source_image_mime="image/png", source_image_url="https://source.test/image")
                result = articles.render_page(client, page["url"], "article")
                self.assertEqual(result["image_observation"], expected)
                self.assertEqual(result["text"], page["text"])

    def test_optional_generation_failure_then_success_does_not_block_text(self):
        row = {"story_id": 4, "generated_image": None, "image_url": "already-uploaded"}
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = {"generated_image": b"bytes", "image_mime": "image/png"}
        with patch.object(publication, "generate_image", side_effect=services.ServiceError("SECRET")):
            self.assertTrue(publication.prepare_image(db, None, dict(row), "claim"))
        with patch.object(publication, "generate_image", return_value=(b"bytes", "image/png")), \
                patch.object(publication, "validate_image_url", return_value="already-uploaded"):
            self.assertTrue(publication.prepare_image(db, None, dict(row), "claim"))
        self.assertEqual(self.outcomes("image", "generate"), ["failure", "success"])
        self.assertNotIn("SECRET", json.dumps(self.events))

    def test_memory_artifact_failure_and_confirmed_read_recovery(self):
        db = MagicMock()
        with patch.object(editorial_memory, "memory_context", return_value={"content": "memory"}), \
                patch.object(editorial_memory, "validate_memory", return_value="memory"), \
                patch.object(editorial_memory, "Path") as path:
            path.return_value.exists.side_effect = OSError("SECRET")
            editorial_memory._repair_artifact(db)
            path.return_value.exists.side_effect = None
            path.return_value.exists.return_value = True
            path.return_value.read_bytes.return_value = b"memory"
            editorial_memory._repair_artifact(db)
        self.assertEqual(self.outcomes("memory", "artifact"), ["failure", "success"])

    def test_buffer_fenced_outcomes_do_not_confuse_submission_with_send(self):
        db = MagicMock()
        row = {"story_id": 3, "mutation_pending": False}
        for status in ("failed", "submitted", "sent"):
            buffer_x.finish(db, row, "attempt-" + status, status)
        buffer_x.finish(db, {**row, "mutation_pending": True}, "uncertain", "held")
        db.execute.return_value.fetchone.return_value = None
        buffer_x.finish(db, row, "stale", "sent")
        self.assertEqual(self.outcomes("buffer", "delivery"), ["failure", "success", "uncertain"])
        self.assertEqual(self.outcomes("buffer", "submission"), ["success"])
        self.assertEqual([bool(e["detail"]) for e in self.events], [False, True, True, False])

    def test_weekly_read_failure_then_create_reconciliation(self):
        db = MagicMock()
        row = {"id": 2, "ghost_id": "ghost-2", "mutation_pending": False}
        with patch.object(digest, "lookup", side_effect=services.ServiceError("SECRET")):
            digest.create_draft(db, row)
        with patch.object(digest, "lookup", return_value={"id": "ghost-2", "url": "https://public.test/a"}), \
                patch.object(digest, "publication_frozen", return_value=False):
            digest.create_draft(db, row)
        self.assertEqual(self.outcomes("weekly", "create"), ["failure", "success"])
        self.assertNotIn("public.test", json.dumps(self.events))

    def test_weekly_uncertain_create_never_reports_success(self):
        row = {"id": 2, "ghost_id": None, "mutation_pending": True}
        with patch.object(digest, "lookup", return_value=None), patch.object(digest, "publication_frozen", return_value=False), \
                patch.object(digest, "request") as request:
            digest.create_draft(MagicMock(), row)
        request.assert_not_called()
        self.assertEqual(self.outcomes("weekly", "create"), ["uncertain"])

    def test_loops_heartbeat_without_fabricating_progress_from_true(self):
        for module, loop, processor, component in (
                (worker, worker.fast_track_loop, "process_one", "fast_track"),
                (buffer_x, buffer_x.buffer_loop, "process_buffer_x", "buffer")):
            with self.subTest(component=component), patch.object(observations, "queue_sample", return_value={}), \
                    patch.object(module, processor, side_effect=[True, False]), \
                    patch.object(module.time, "sleep", side_effect=InterruptedError):
                with self.assertRaises(InterruptedError):
                    loop(30)
            events = [e for e in self.events if e["component"] == component]
            self.assertEqual([e["kind"] for e in events], ["heartbeat", "outcome"])
            self.assertEqual(events[-1]["outcome"], "expected")
            self.assertTrue(all("last_progress_at" not in e["detail"] for e in events))
            self.assertIn("heartbeat_at", events[0]["detail"])
            self.assertIn("last_pass_at", events[-1]["detail"])
            self.assertIn("last_success_at", events[-1]["detail"])
            if component == "fast_track":
                self.assertEqual(events[0]["operation_id"], events[-1]["operation_id"])

    def test_adapter_failure_cannot_escape_or_copy_exceptions(self):
        with patch.object(observations, "record_event", side_effect=RuntimeError("SECRET")):
            self.assertEqual(observations.observe("memory", "batch", "failure"), "dropped")

    def test_explicit_identity_detail_and_unknown_detail_rejected_before_writer(self):
        stamp = "2026-10-22T12:00:00Z"
        detail = {"execution_state": "enabled", "eligible_count": 2, "next_due_at": stamp,
                  "lease_expires_at": stamp, "completed_deadline": stamp}
        self.assertEqual(observations.observe("image", "association", "success", operation_id="image:42",
                         attempt_id="upload:1", detail=detail), "persisted")
        self.assertEqual(self.events[-1]["operation_id"], "image:42")
        self.assertEqual(self.events[-1]["attempt_id"], "upload:1")
        self.assertEqual(self.events[-1]["detail"], detail)
        self.assertEqual(observations.observe("image", "association", "success", detail={"body": "SECRET"}), "dropped")
        self.assertEqual(len(self.events), 1)

    def test_generic_progress_never_reconciles_uncertain_work(self):
        observations.observe("image", "association", "uncertain", operation_id="image:42",
                             references={"story_id": 42})
        for _ in range(2):
            observations.observe("image", "association", "success", operation_id="image:42",
                                 references={"story_id": 42}, progress=True)
        with tempfile.TemporaryDirectory() as directory:
            spool = monitor.open_spool(directory + "/monitor.sqlite3")
            try:
                for event in self.events:
                    monitor.accept_event(spool, event)
                monitor.collect_once(spool, now=datetime.now(timezone.utc), probes={}, canonical_reader=None)
                incident = json.loads(spool.execute("SELECT payload FROM projections WHERE kind='incidents'").fetchone()[0])
                self.assertTrue(incident["uncertain"])
                self.assertEqual(incident["lifecycle"], "active")
            finally:
                spool.close()

    def test_failed_progress_and_queue_read_failure_do_not_claim_completion(self):
        observations.observe("memory", "batch", "failure", progress=True)
        self.assertNotIn("last_progress_at", self.events[-1]["detail"])
        with patch.object(observations.psycopg, "connect", side_effect=RuntimeError("SECRET")), \
                patch.object(services, "llm_configured", return_value=True):
            self.assertEqual(observations.queue_sample("generation"), {"execution_state": "unknown"})
            observations.heartbeat("generation", operation_id="pass:1")
        self.assertEqual(self.events[-1]["detail"]["execution_state"], "unknown")
        self.assertNotIn("SECRET", json.dumps(self.events))
        with patch.object(observations, "queue_sample", side_effect=RuntimeError("SECRET")):
            self.assertEqual(observations.heartbeat("generation"), "dropped")

    def test_legacy_marker_never_calls_legacy_assessment(self):
        with patch("newsletter.assessment.process_assessment") as legacy:
            observations.heartbeat("legacy_assessment")
        legacy.assert_not_called()
        self.assertEqual(self.events[-1]["detail"]["execution_state"], "disabled")

    def test_supervision_shared_thread_waits_without_faking_execution_or_progress(self):
        thread = MagicMock()
        thread.is_alive.return_value = True
        observations.register_worker_thread(thread, ("synchronization", "generation", "memory", "weekly"))
        clock = [0.0]
        sample = {"execution_state": "enabled", "eligible_count": 2,
                  "next_due_at": "2026-10-22T12:00:00Z"}
        with patch.object(observations, "current_thread", return_value=thread), \
                patch.object(observations.time, "monotonic", side_effect=lambda: clock[0]), \
                patch.object(observations, "queue_sample", return_value=sample):
            observations.heartbeat("synchronization", operation_id="sync:1")
            self.events.clear()
            clock[0] = 120.0
            observations.supervise_once(thread, clock=lambda: clock[0])
            samples = {e["component"]: e for e in self.events}
            executing = samples["synchronization"]
            self.assertEqual(executing["code"], "execution_deadline_unknown")
            self.assertEqual(executing["detail"]["execution_state"], "unknown")
            self.assertEqual(executing["operation_id"], "sync:1")
            for task in ("generation", "memory", "weekly"):
                detail = samples[task]["detail"]
                self.assertEqual(detail["execution_state"], "waiting")
                self.assertEqual(detail["active_task"], "synchronization")
                self.assertEqual(detail["eligible_count"], 2)
            for event in self.events:
                self.assertEqual(event["detail"]["thread_state"], "alive")
                self.assertIn("heartbeat_at", event["detail"])
                self.assertIn("execution_started_at", event["detail"])
                self.assertIsNone(event["outcome"])
                for field in ("last_pass_at", "last_success_at", "last_progress_at", "completed_deadline"):
                    self.assertNotIn(field, event["detail"])
            observations.observe("synchronization", "loop", "expected", code="loop_pass_completed")
            self.assertIsNone(observations.WORKER_THREADS[thread]["active"])

    def test_supervision_dead_thread_and_expired_lease_do_not_get_fake_health(self):
        thread = MagicMock()
        thread.is_alive.return_value = True
        observations.register_worker_thread(thread, ("fast_track",))
        observations.WORKER_THREADS[thread]["active"] = ("fast_track", "claim:1", "2026-10-22T12:00:00Z", 0)
        sample = {"execution_state": "running", "eligible_count": 1,
                  "lease_expires_at": "2026-10-22T12:05:00Z",
                  "last_progress_at": "2026-10-22T12:06:00Z", "completed_deadline": "2026-10-22T12:05:00Z"}
        with patch.object(observations, "queue_sample", return_value=sample):
            observations.supervise_once(thread, clock=lambda: 900)
            alive = self.events[-1]
            self.assertEqual(alive["detail"]["execution_state"], "running")
            self.assertEqual(alive["detail"]["lease_expires_at"], sample["lease_expires_at"])
            # The observer preserves the expired lease for the independent overdue check.
            self.assertNotIn("completed_deadline", alive["detail"])
            thread.is_alive.return_value = False
            observations.supervise_once(thread, clock=lambda: 930)
        dead = self.events[-1]
        self.assertEqual(dead["code"], "loop_thread_dead")
        self.assertEqual(dead["detail"]["thread_state"], "dead")
        self.assertEqual(dead["detail"]["execution_state"], "failed")
        self.assertNotIn("heartbeat_at", dead["detail"])
        self.assertNotIn("last_progress_at", dead["detail"])

    def test_supervision_cadence_compensates_sampling_time_and_contains_errors(self):
        thread = MagicMock()
        thread.is_alive.return_value = True
        observations.register_worker_thread(thread, ("generation",))
        clock, starts, waits = [0.0], [], []
        stop = Event()
        def sample(task):
            starts.append(clock[0])
            clock[0] += 4
            raise RuntimeError("SECRET")
        def wait(delay):
            waits.append(delay)
            clock[0] += delay
            if len(waits) == 3:
                stop.set()
            return stop.is_set()
        with patch.object(observations, "queue_sample", side_effect=sample), \
                patch.object(stop, "wait", side_effect=wait):
            observations.supervise_worker_thread(thread, stop, clock=lambda: clock[0])
        self.assertEqual(starts, [0, 30, 60])
        self.assertEqual(waits, [26, 26, 26])
        self.assertEqual(len(self.events), 3)
        self.assertTrue(all(e["detail"]["execution_state"] == "unknown" for e in self.events))
        self.assertTrue(all(e["detail"]["thread_state"] == "alive" for e in self.events))
        self.assertNotIn("SECRET", json.dumps(self.events))

    def test_supervision_detail_categories_reject_raw_or_unknown_values(self):
        for detail in ({"thread_state": "secret"}, {"active_task": "raw-provider-url"},
                       {"execution_started_at": "yesterday"}):
            self.assertEqual(observations.observe("generation", "loop", None, detail=detail), "dropped")
        self.assertEqual(self.events, [])

    def test_main_wires_actual_threads_and_supervisor_start_failure_is_non_business(self):
        threads = []
        def make_thread(*, target, args, daemon):
            thread = MagicMock()
            if target == observations.supervise_worker_thread:
                thread.start.side_effect = RuntimeError("Synthetic observer startup failure")
            threads.append((thread, target, args, daemon))
            return thread
        with ExitStack() as stack:
            for name in ("initialize", "sync_sources", "process_editorial_memory", "scheduled_digest"):
                stack.enter_context(patch.object(worker, name))
            stack.enter_context(patch.object(worker, "connect"))
            stack.enter_context(patch.object(worker.source_assessment, "activate"))
            stack.enter_context(patch.object(worker, "process_one", return_value=False))
            stack.enter_context(patch.object(worker, "Thread", side_effect=make_thread))
            stack.enter_context(patch.object(worker.time, "sleep", side_effect=InterruptedError))
            stack.enter_context(patch.object(observations, "queue_sample", return_value={}))
            with self.assertRaises(InterruptedError):
                worker.main()
        business = [(thread, target, args) for thread, target, args, _ in threads
                    if target != observations.supervise_worker_thread]
        self.assertEqual([target for _, target, _ in business],
                         [worker.publication_loop, worker.assessment_loop, worker.source_assessment_loop,
                           worker.fast_track_loop, worker.buffer_loop, physical.export_loop])
        expected = (("publication", "image"), (), ("source_assessment",), ("fast_track",), ("buffer",), ())
        for (thread, _, _), tasks in zip(business, expected):
            thread.start.assert_called_once()
            if tasks:
                self.assertEqual(observations.WORKER_THREADS[thread]["tasks"], tasks)
            else:
                self.assertNotIn(thread, observations.WORKER_THREADS)
        supervised = [args[0] for _, target, args, _ in threads if target == observations.supervise_worker_thread]
        self.assertEqual(supervised[:-1], [thread for thread, target, _ in business
                                          if target not in (worker.assessment_loop, physical.export_loop)])
        self.assertEqual(observations.WORKER_THREADS[supervised[-1]]["tasks"],
                         ("synchronization", "generation", "memory", "weekly"))
        self.assertTrue(all(daemon for _, _, _, daemon in threads))

    def test_actual_worker_long_task_keeps_independent_thirty_second_liveness(self):
        started, release, stop = Event(), Event(), Event()
        errors = []
        def process(**kwargs):
            started.set()
            if not release.wait(80):
                raise AssertionError("Synthetic long task was not released")
            return False
        def run():
            try:
                worker.fast_track_loop(30)
            except InterruptedError:
                pass
            except BaseException as exc:
                errors.append(type(exc).__name__)
        sample = {"execution_state": "running", "eligible_count": 1,
                  "lease_expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()}
        with patch.object(observations, "queue_sample", return_value=sample), \
                patch.object(worker, "process_one", side_effect=process), \
                patch.object(worker.time, "sleep", side_effect=InterruptedError):
            thread = Thread(target=run, daemon=True)
            observations.register_worker_thread(thread, ("fast_track",))
            thread.start()
            observer = Thread(target=observations.supervise_worker_thread, args=(thread, stop), daemon=True)
            try:
                self.assertTrue(started.wait(5))
                observer.start()
                # Real wall-clock duration exceeds the monitor's 65-second stale threshold.
                self.assertFalse(release.wait(66))
                supervised = [e for e in self.events if e["code"] == "loop_supervised"]
                self.assertGreaterEqual(len(supervised), 3)
                stamps = [datetime.fromisoformat(e["detail"]["heartbeat_at"].replace("Z", "+00:00")) for e in supervised]
                self.assertLess((datetime.now(timezone.utc) - stamps[-1]).total_seconds(), 35)
                self.assertTrue(all(e["detail"]["thread_state"] == "alive" for e in supervised))
                self.assertTrue(all("last_progress_at" not in e["detail"] for e in self.events))
                self.assertFalse(any(e["code"] == "loop_pass_completed" for e in self.events))
            finally:
                stop.set()
                release.set()
                observer.join(5)
                thread.join(5)
            self.assertFalse(thread.is_alive())
            self.assertFalse(observer.is_alive())
            observations.supervise_once(thread)
        self.assertEqual(errors, [])
        self.assertEqual(self.events[-1]["detail"]["thread_state"], "dead")
        self.assertNotIn("heartbeat_at", self.events[-1]["detail"])

    def test_handled_generation_validation_failure_survives_success(self):
        replies = iter([{"choices": []}, {"choices": [{"message": {"content": json.dumps({
            "headline": "Headline", "body": "Body", "column_id": 1})}}]}])
        client = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=next(replies))))
        with patch.dict(os.environ, {"LLM_BASE_URL": "https://model.test", "LLM_API_KEY": "fake-key", "LLM_MODEL": "fake"}), \
                patch.object(services.httpx, "Client", return_value=client):
            story = services.generate_story({"id": 3, "source_title": "Title", "source_url": "https://source.test",
                                             "raw_content": "SECRET"}, [{"id": 1}])
        self.assertEqual(story.headline, "Headline")
        self.assertEqual(self.outcomes("generation", "validate_response"), ["failure", "success"])
        self.assertNotIn("SECRET", json.dumps(self.events))
        self.assertEqual(len({e["attempt_id"] for e in self.events}), 2)

    def test_image_loop_failure_is_not_attributed_to_publication(self):
        with patch.object(publication, "process_publication", return_value=False), \
                patch.object(publication, "process_published_image", side_effect=services.ServiceError("SECRET")), \
                patch.object(publication.time, "sleep", side_effect=InterruptedError):
            with self.assertRaises(InterruptedError):
                publication.publication_loop(30)
        self.assertEqual(self.outcomes("publication", "loop"), [None, "expected"])
        self.assertEqual(self.outcomes("image", "loop"), [None, "failure"])

    def test_image_readback_checks_url_caption_and_credit_without_resending(self):
        row = {"story_id": 3, "job_id": 7, "ghost_id": "ghost-3", "image_policy": "telegram-upload-v1",
               "image_mutation_pending": True, "image_url": "https://public.test/image.png",
               "image_sha256": "a" * 64, "caption": "Caption", "credit": "Credit"}
        post = {"title": "Title", "feature_image": row["image_url"], "feature_image_alt": "Title",
                "feature_image_caption": "Caption<br>Credit"}
        db = MagicMock()
        db.execute.return_value.fetchall.return_value = [row]
        with patch.object(publication, "enabled", return_value=True), \
                patch.object(publication, "configuration_error", return_value=None), \
                patch.object(publication, "connect") as connect, patch.object(publication, "lookup", return_value=post), \
                patch.object(publication, "request") as request:
            connect.return_value.__enter__.return_value = db
            publication.process_published_image()
            post["feature_image_caption"] = "Caption<br>Different credit"
            publication.process_published_image()
        request.assert_not_called()
        self.assertEqual(self.outcomes("image", "association"), ["success", "uncertain"])
        self.assertEqual(self.events[1]["code"], "operation_reconciled")
        self.assertEqual(self.events[1]["references"]["job_id"], "7")
        self.assertNotIn("Credit", json.dumps(self.events))

    def test_memory_batch_failure_then_success_retains_run_evidence(self):
        db = MagicMock()
        run = {"id": 12, "provider": "fake", "model": "fake", "prompt_version": editorial_memory.PROMPT_VERSION,
               "attempts": 0, "summary": "", "cursor": 0, "input_event_ids": [1, 2]}
        def execute(query, params=None):
            result = MagicMock()
            result.fetchone.return_value = run if "SELECT * FROM newsletter_editorial_memory_runs" in query else {"locked": True, "ready": True}
            return result
        db.execute.side_effect = execute
        with patch.object(editorial_memory, "connect") as connect, \
                patch.object(editorial_memory, "_repair_artifact"), \
                patch.object(editorial_memory, "_configuration", return_value={"provider": "fake", "model": "fake"}), \
                patch.object(editorial_memory, "_batch", return_value=[1]), \
                patch.object(editorial_memory, "_summarize", side_effect=[ValueError("SECRET"), "summary"]):
            connect.return_value.__enter__.return_value = db
            self.assertTrue(editorial_memory.process_editorial_memory())
            self.assertTrue(editorial_memory.process_editorial_memory())
        self.assertEqual(self.outcomes("memory", "batch"), ["failure", "success"])
        self.assertTrue(all(e["references"]["evidence"]["key"] == {"id": "12"} for e in self.events))


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Disposable smoke PostgreSQL required")
class TransactionTests(unittest.TestCase):
    def setUp(self):
        self.schema = "boundary_" + uuid4().hex
        self.admin = psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True)
        self.admin.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.cleanup)
        self.db = psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True, row_factory=dict_row,
                                 options="-c search_path=" + self.schema)
        self.addCleanup(self.db.close)
        monitoring_events.initialize_schema(self.db)
        self.db.execute("CREATE TABLE business(value integer)")

    def cleanup(self):
        self.admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))
        self.admin.close()

    def test_idle_connection_commits_and_outer_rollback_removes_success(self):
        self.assertEqual(observations.observe("memory", "batch", "success", conn=self.db), "persisted")
        self.assertEqual(self.db.info.transaction_status, TransactionStatus.IDLE)
        with self.assertRaises(RuntimeError), self.db.transaction():
            self.db.execute("INSERT INTO business VALUES (1)")
            observations.observe("memory", "batch", "success", conn=self.db)
            raise RuntimeError("roll back business")
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM newsletter_monitoring_events").fetchone()["n"], 1)
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM business").fetchone()["n"], 0)

    def test_savepoint_failure_preserves_business_and_never_logs_success(self):
        self.db.execute("DROP TABLE newsletter_monitoring_events")
        with self.db.transaction(), patch.object(monitoring_events.LOGGER, "warning") as log:
            self.db.execute("INSERT INTO business VALUES (1)")
            self.assertEqual(observations.observe("memory", "batch", "success", conn=self.db), "dropped")
            log.assert_not_called()
            self.assertEqual(observations.observe("memory", "batch", "failure", conn=self.db), "logged")
            self.assertNotIn("UndefinedTable", log.call_args.args[0])
            self.db.execute("INSERT INTO business VALUES (2)")
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM business").fetchone()["n"], 2)

    def test_prejob_failure_history_persists_after_recovery(self):
        self.db.execute("""CREATE TABLE newsletter_sources(id text PRIMARY KEY, capture_cursor text,
            last_capture timestamptz, discovery_checked_at timestamptz, last_discovery timestamptz, discovery_failed boolean);
            CREATE TABLE newsletter_captures(source_id text, snapshot_id text);
            CREATE TABLE newsletter_jobs(source_id text, article_url text);
            CREATE TABLE newsletter_baseline_articles(source_id text, article_url text);
            INSERT INTO newsletter_sources(id) VALUES ('source-1')""")
        def connection():
            return psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True, row_factory=dict_row,
                                   options="-c search_path=" + self.schema)
        history = MagicMock()
        history.json.return_value = {}
        with patch.object(monitoring_events, "connect", side_effect=connection), \
                patch.object(articles, "cd_request", return_value=history), patch.object(articles, "render_page") as render:
            watch = {"url": "https://source.test", "fetch_backend": "html_requests"}
            render.side_effect = services.ServiceError("SECRET")
            articles.sync_articles(self.db, None, "source-1", watch, None)
            render.side_effect = None
            render.return_value = {"url": watch["url"], "links": []}
            articles.sync_articles(self.db, None, "source-1", watch, None)
        rows = self.db.execute("SELECT envelope FROM newsletter_monitoring_events WHERE envelope->>'operation'='discover' ORDER BY occurred_at").fetchall()
        self.assertEqual([r["envelope"]["outcome"] for r in rows], ["failure", "success"])
        self.assertFalse(self.db.execute("SELECT discovery_failed FROM newsletter_sources").fetchone()["discovery_failed"])
        self.assertEqual(self.db.execute("SELECT count(*) AS n FROM newsletter_jobs").fetchone()["n"], 0)
        self.assertNotIn("SECRET", json.dumps(rows))


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "Disposable smoke PostgreSQL required")
class QueueSampleSQLTests(unittest.TestCase):
    def setUp(self):
        self.schema = "boundary_queue_" + uuid4().hex
        self.env = patch.dict(os.environ, {"DATABASE_URL": os.environ["TEST_DATABASE_URL"],
                                          "PGOPTIONS": "-c search_path=" + self.schema})
        self.env.start()
        self.addCleanup(self.env.stop)
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(self.schema)))
        self.addCleanup(self.drop_schema)
        database.initialize()
        self.db = database.connect()
        self.addCleanup(self.db.close)
        for target, name, value in ((publication, "enabled", True), (publication, "configuration_error", None),
                                    (buffer_x, "enabled", True), (buffer_x, "configuration", ("fake", "fake")),
                                    (services, "llm_configured", True),
                                    (worker.source_assessment, "enabled", True),
                                    (worker.source_assessment, "configured_model", "jev-1.13.0")):
            mocked = patch.object(target, name, return_value=value)
            mocked.start()
            self.addCleanup(mocked.stop)

    def drop_schema(self):
        with psycopg.connect(os.environ["TEST_DATABASE_URL"], autocommit=True) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(self.schema)))

    def job(self, *, enabled=True, status="pending", attempts=0):
        source = uuid4()
        self.db.execute("""INSERT INTO newsletter_sources(id,title,url,enabled,article_mode)
            VALUES (%s,'Source','https://example.test',%s,true)""", (source, enabled))
        return self.db.execute("""INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,raw_content,article_url,captured_at,
             source_published_at,status,attempts,available_at,lease_until)
            VALUES (%s,%s,'Saved','https://example.test/a','Saved text','https://example.test/a',now(),
                current_date,%s,%s,now()-interval '10 minutes',
                CASE WHEN %s='processing' THEN now()-interval '6 minutes' END) RETURNING *""",
            (source, str(uuid4()), status, attempts, status)).fetchone()

    def test_every_queue_sql_executes_without_business_mutations(self):
        self.job()
        before = self.db.execute("SELECT to_jsonb(j) AS data FROM newsletter_jobs j ORDER BY id").fetchall()
        for task in ("generation", "fast_track", "source_assessment", "publication", "image", "buffer", "memory", "weekly", "synchronization"):
            with self.subTest(task=task):
                sample = observations.queue_sample(task)
                self.assertNotEqual(sample["execution_state"], "unknown", sample)
                self.assertIn("eligible_count", sample)
                self.assertNotIn("completed_deadline", sample)
        self.assertEqual(before, self.db.execute("SELECT to_jsonb(j) AS data FROM newsletter_jobs j ORDER BY id").fetchall())

    def test_generation_due_future_and_final_attempt_lease_excludes_paused(self):
        self.job(enabled=False)
        job = self.job()
        due = observations.queue_sample("generation")
        self.assertEqual(due["eligible_count"], 1)
        self.assertEqual(due["next_due_at"], job["available_at"].isoformat())
        self.assertEqual(due["execution_state"], "enabled")
        self.db.execute("UPDATE newsletter_jobs SET available_at=now()+interval '1 hour' WHERE id=%s", (job["id"],))
        future = observations.queue_sample("generation")
        self.assertEqual(future["eligible_count"], 0)
        self.assertEqual(future["execution_state"], "not_due")
        claimed = self.job(status="processing", attempts=database.MAX_GENERATION_ATTEMPTS)
        active = observations.queue_sample("generation")
        self.assertEqual(active["execution_state"], "running")
        self.assertEqual(active["lease_expires_at"], claimed["lease_until"].isoformat())
        self.assertEqual(active["eligible_count"], 1)

    def test_published_images_have_no_invented_deadline_or_inferred_completion(self):
        job = self.job(status="complete")
        self.db.execute("UPDATE newsletter_jobs SET image_policy='source-first-v1' WHERE id=%s", (job["id"],))
        story = self.db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body)
            SELECT %s,min(id),'Headline','Body' FROM newsletter_columns RETURNING id""", (job["id"],)).fetchone()["id"]
        self.db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,status,delivered_at,ghost_id)
            VALUES (%s,%s,'published',now(),'aaaaaaaaaaaaaaaaaaaaaaaa')""", (story, uuid4()))
        sample = observations.queue_sample("image")
        self.assertEqual(sample, {"eligible_count": 1, "execution_state": "enabled"})
        self.db.execute("UPDATE newsletter_publications SET image_completed=true WHERE story_id=%s", (story,))
        self.assertEqual(observations.queue_sample("image"), {"eligible_count": 0, "execution_state": "idle"})
        self.assertNotIn("completed_deadline", observations.queue_sample("image"))

    def test_assessment_candidates_and_fast_track_are_separate_from_automatic_jobs(self):
        worker.source_assessment.activate(self.db)
        job = self.job()
        job = self.db.execute("UPDATE newsletter_jobs SET article_captured_at=now() WHERE id=%s RETURNING *", (job["id"],)).fetchone()
        row = worker.source_assessment.ensure_assessment(self.db, job)
        self.assertIsNotNone(row)
        sample = observations.queue_sample("source_assessment")
        self.assertEqual(sample["eligible_count"], 1)
        self.assertEqual(sample["next_due_at"], row["available_at"].isoformat())
        self.assertEqual(observations.queue_sample("fast_track")["eligible_count"], 0)
        fast = self.db.execute("""INSERT INTO newsletter_jobs(snapshot_id,source_title,source_url,raw_content)
            VALUES ('fast','Fast','https://example.test/a','Saved') RETURNING id""").fetchone()["id"]
        self.db.execute("""INSERT INTO newsletter_fast_track
            (bot_id,telegram_user_id,telegram_chat_id,message_id,original_url,normalized_url,job_id)
            VALUES (1,1,-1,1,'https://example.test/a','https://example.test/a',%s)""", (fast,))
        self.assertEqual(observations.queue_sample("fast_track")["eligible_count"], 1)
        self.db.execute("UPDATE newsletter_source_assessments SET available_at=now()+interval '1 hour' WHERE id=%s", (row["id"],))
        self.assertEqual(observations.queue_sample("source_assessment")["execution_state"], "not_due")

    def test_memory_and_weekly_use_recorded_retry_and_hourly_refresh_only(self):
        self.db.execute("""INSERT INTO newsletter_editorial_memory_runs
            (vote_cutoff,rebuild,rebuild_requested,covered_event_ids,active_event_ids,input_event_ids,
             provider,model,prompt_version,available_at)
            VALUES (0,false,0,'{}','{}','{}','fake','fake','fake',now()-interval '10 minutes')""")
        self.db.execute("""INSERT INTO newsletter_digests(week_start,integration_id,managed_html,ghost_id,updated_at)
            VALUES ('2026-10-11',%s,'Managed','ghost',now()-interval '2 hours')""", (uuid4(),))
        for task in ("memory", "weekly"):
            with self.subTest(task=task):
                sample = observations.queue_sample(task)
                self.assertEqual(sample["eligible_count"], 1)
                self.assertEqual(sample["execution_state"], "enabled")
                self.assertIn("next_due_at", sample)
                self.assertNotIn("lease_expires_at", sample)
                self.assertNotIn("completed_deadline", sample)


if __name__ == "__main__":
    unittest.main()
