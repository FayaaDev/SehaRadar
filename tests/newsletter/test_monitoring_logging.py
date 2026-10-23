"""Offline producer/reader checks; all writes use disposable temporary directories."""

import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from newsletter.monitoring_logging import BUDGET, MAX_LINE, SHARED_BUDGET, SPOOL_BUDGET, configure_producer_logging, producer_log_files


def event():
    identity = uuid4().hex
    return {"schema_version": 1, "event_id": identity,
            "occurred_at": datetime.now(timezone.utc).isoformat(),
            "component": "synthetic_producer", "operation": "probe", "operation_id": identity,
            "attempt_id": identity, "kind": "outcome", "outcome": "failure", "severity": "error",
            "code": "synthetic_failure", "summary": "Synthetic producer check",
            "scope": {"kind": "task", "id": "probe"}, "instance_id": "smoke", "version": None,
            "references": {}, "retry": {"state": "unknown", "attempt": None, "next_at": None},
            "detail": {}}


class ProducerLoggingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "producer" / "events.jsonl"
        self.logger = logging.getLogger("producer-check-" + uuid4().hex)
        self.logger.propagate = False
        self.handler = configure_producer_logging(self.logger, path=str(self.path))
        self.addCleanup(self.logger.removeHandler, self.handler)
        self.addCleanup(self.handler.close)

    def emit(self, value=None):
        self.logger.warning(json.dumps({"monitoring_event": value or event()}))

    def test_exact_json_private_permissions_and_idempotent_setup(self):
        value = event()
        self.emit(value)
        self.assertIs(configure_producer_logging(self.logger, path=str(self.path)), self.handler)
        self.assertEqual(json.loads(self.path.read_text()), {"monitoring_event": value})
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.path.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(len(self.path.read_text().splitlines()), 1)

    def test_arbitrary_logs_and_oversized_lines_are_not_persisted(self):
        self.logger.error("raw credential exception", exc_info=True)
        self.logger.warning(json.dumps({"monitoring_event": "not an envelope"}))
        value = event()
        value["summary"] = "x" * MAX_LINE
        self.emit(value)
        self.assertEqual(self.path.read_text(), "")

    def test_rotation_budget_and_restart_persistence(self):
        self.handler.maxBytes = 2048
        for _ in range(25):
            self.emit()
        self.assertTrue(Path(str(self.path) + ".1").exists())
        segments = producer_log_files(self.path)
        self.assertEqual(segments[-1], str(self.path))
        self.assertEqual(segments[-2], str(self.path) + ".1")
        self.assertTrue(all(Path(path).stat().st_size <= self.handler.maxBytes for path in segments))
        # Oldest numbered segments lose the size-budget competition.
        with patch("newsletter.monitoring_logging.BUDGET", 4096):
            self.handler._maintain()
        self.assertLessEqual(sum(p.stat().st_size for p in self.path.parent.iterdir()), 4096)
        before = self.path.read_text()
        self.handler.close()
        self.logger.removeHandler(self.handler)
        self.handler = configure_producer_logging(self.logger, path=str(self.path))
        self.addCleanup(self.handler.close)
        self.addCleanup(self.logger.removeHandler, self.handler)
        self.emit()
        self.assertTrue(self.path.read_text().startswith(before))
        self.assertLessEqual(sum(p.stat().st_size for p in self.path.parent.iterdir()), BUDGET)

    def test_old_segments_survive_idle_restart_and_writes_within_budget(self):
        self.emit()
        self.handler.doRollover()
        self.emit()
        old = time.time() - 400 * 86400
        before = {path: Path(path).read_bytes() for path in producer_log_files(self.path)}
        for path in before:
            os.utime(path, (old, old))
        # Advance far past both the former age cutoff and daily rollover boundary.
        with patch("time.time", return_value=time.time() + 400 * 86400):
            self.handler._maintain()
            self.assertEqual({path: Path(path).read_bytes() for path in producer_log_files(self.path)}, before)
            self.handler.close()
            self.logger.removeHandler(self.handler)
            self.handler = configure_producer_logging(self.logger, path=str(self.path))
            self.addCleanup(self.handler.close)
            self.addCleanup(self.logger.removeHandler, self.handler)
            self.assertEqual({path: Path(path).read_bytes() for path in producer_log_files(self.path)}, before)
            self.emit()
        self.assertEqual(producer_log_files(self.path), list(before))
        self.assertEqual(Path(str(self.path) + ".1").read_bytes(), before[str(self.path) + ".1"])
        self.assertTrue(self.path.read_bytes().startswith(before[str(self.path)]))
        self.assertLessEqual(sum(Path(path).stat().st_size for path in before), BUDGET)

    def test_unicode_size_pressure_stays_bounded_and_retains_newest_events(self):
        self.handler.maxBytes = 2048
        values = []
        with patch("newsletter.monitoring_logging.BUDGET", 4096):
            for _ in range(25):
                value = event()
                value["summary"] = "صحة🩺" * 60
                values.append(value)
                self.emit(value)
                segments = [Path(path) for path in producer_log_files(self.path)]
                self.assertLessEqual(sum(path.stat().st_size for path in segments), 4096)
                self.assertTrue(all(path.stat().st_size <= self.handler.maxBytes for path in segments))
        retained = [json.loads(line)["monitoring_event"] for path in producer_log_files(self.path)
                    for line in Path(path).read_text().splitlines()]
        self.assertEqual(retained[-1], values[-1])
        self.assertNotIn(values[0], retained)

    def test_write_failure_propagates_without_recursive_logging(self):
        self.handler.close()
        with patch.object(self.handler, "_open", side_effect=OSError("private failure")):
            with self.assertRaisesRegex(OSError, "Monitoring producer log write unavailable"):
                self.emit()
        self.assertEqual(self.path.read_text(), "")

    def test_monitor_reads_actual_producer_envelope(self):
        from newsletter import monitor
        spool = monitor.open_spool(str(Path(self.directory.name) / "monitor.sqlite3"))
        self.addCleanup(spool.close)
        # Reader activation intentionally skips preactivation history.
        self.emit()
        now = datetime.now(timezone.utc)
        monitor._read_log(spool, "producer", str(self.path), now)
        value = event()
        self.emit(value)
        monitor._read_log(spool, "producer", str(self.path), now)
        row = spool.execute("SELECT envelope FROM events WHERE event_id=?", (value["event_id"],)).fetchone()
        self.assertEqual(json.loads(row[0])["event_id"], value["event_id"])

    def test_database_fallback_survives_in_real_file(self):
        from newsletter import monitoring_events
        with patch.object(monitoring_events, "LOGGER", self.logger), \
                patch.object(monitoring_events, "connect", side_effect=OSError("unavailable")):
            value = event()
            self.assertEqual(monitoring_events.record_event(value), "logged")
            self.assertEqual(json.loads(self.path.read_text())["monitoring_event"], monitoring_events.validate_event(value))
            with patch.object(self.handler, "_open", side_effect=OSError("unavailable")):
                self.handler.close()
                self.assertEqual(monitoring_events.record_event(event()), "dropped")

    def test_runtime_wrapper_installs_handler_before_module_start(self):
        value = event()
        code = ("import logging; from newsletter.monitoring_logging import configure_producer_logging; "
                "configure_producer_logging(); logging.getLogger('newsletter.monitoring_events').warning("
                + repr(json.dumps({"monitoring_event": value})) + ")")
        subprocess.run([sys.executable, "-m", "newsletter.monitoring_logging", "timeit", "-n", "1", "-r", "1", code],
                       env={**os.environ, "MONITORING_LOG_PATH": str(self.path)}, check=True, capture_output=True)
        self.assertEqual(json.loads(self.path.read_text())["monitoring_event"], value)

    def test_unavailable_path_does_not_block_real_runtime_wrapper(self):
        # An existing file cannot be used as a directory, even when tests run as root.
        blocker = Path(self.directory.name) / "not-a-directory"
        blocker.write_text("private path and contents must never appear in diagnostic")
        result = subprocess.run([sys.executable, "-m", "newsletter.monitoring_logging", "timeit",
            "-n", "1", "-r", "1", "print('application-started')"],
            env={**os.environ, "MONITORING_LOG_PATH": str(blocker / "events.jsonl")},
            capture_output=True, text=True, check=True)
        self.assertIn("application-started", result.stdout)
        self.assertEqual(result.stderr, '{"monitoring_error":"producer_log_setup_unavailable"}\n')

    def test_setup_failure_and_unavailable_stderr_do_not_escape(self):
        logger = logging.getLogger("unavailable-" + uuid4().hex)
        with patch("newsletter.monitoring_logging.ProducerLogHandler", side_effect=OSError("private")), \
                patch("newsletter.monitoring_logging.os.write", side_effect=OSError("stderr unavailable")):
            self.assertIsNone(configure_producer_logging(logger, path=str(self.path)))
        self.assertEqual(logger.handlers, [])

    def test_external_producer_shared_group_permissions_and_total_allocation(self):
        logger = logging.getLogger("group-check-" + uuid4().hex)
        path = Path(self.directory.name) / "group" / "events.jsonl"
        with patch.dict(os.environ, {"MONITORING_LOG_GROUP": str(os.getgid())}):
            handler = configure_producer_logging(logger, path=str(path))
        self.assertIsNotNone(handler)
        self.addCleanup(logger.removeHandler, handler)
        self.addCleanup(handler.close)
        self.assertEqual(path.stat().st_gid, os.getgid())
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        self.assertEqual(path.parent.stat().st_mode & 0o777, 0o750)
        self.assertLessEqual(4 * BUDGET + SPOOL_BUDGET, SHARED_BUDGET)

    @unittest.skipUnless(os.environ.get("MONITORING_CD_LOG_CHECK") == "true",
                         "Run in the dedicated smoke CD image with /datastore tmpfs")
    def test_changedetection_bootstrap_attaches_actual_renderer_producer(self):
        import runpy
        import epinews_render

        actual_run = runpy.run_path
        # Run real datastore/bootstrap/logger setup; intercept only server launch.
        with patch.dict(os.environ, {"CHANGEDETECTION_API_KEY": "synthetic-only",
                "EPINEWS_ALLOW_PRIVATE_SOURCES": "true"}), patch("runpy.run_path") as launch:
            actual_run("/app/epinews-bootstrap.py", run_name="__main__")
        launch.assert_called_once_with("./changedetection.py", run_name="__main__")
        path = Path(os.environ["MONITORING_LOG_PATH"])
        epinews_render.observe("render", "failure", "https://example.test/private?token=never-log", "timeout")
        raw = path.read_text()
        value = json.loads(raw.splitlines()[-1])["monitoring_event"]
        self.assertEqual(value["component"], "renderer")
        self.assertEqual(value["code"], "render_timeout")
        self.assertNotIn("example.test", raw)
        self.assertNotIn("never-log", raw)
        self.assertEqual(path.stat().st_mode & 0o777, 0o640)
        # The shared bootstrap must still launch in legacy/root-Dockerfile images
        # where the optional standalone helper was not installed.
        with patch.dict(os.environ, {"CHANGEDETECTION_API_KEY": "synthetic-only",
                "EPINEWS_ALLOW_PRIVATE_SOURCES": "true"}), \
                patch.dict(sys.modules, {"monitoring_logging": None}), \
                patch("runpy.run_path") as launch, patch("os.write") as diagnostic:
            actual_run("/app/epinews-bootstrap.py", run_name="__main__")
        launch.assert_called_once_with("./changedetection.py", run_name="__main__")
        diagnostic.assert_called_once_with(2, b'{"monitoring_error":"producer_log_setup_unavailable"}\n')

    @unittest.skipUnless(os.environ.get("MONITORING_NATIVE_PLUGIN_FILE"), "Native plugin fixture path not supplied")
    def test_native_producer_with_standalone_sibling_handler_reaches_monitor(self):
        import importlib.util
        import runpy
        import shutil
        from newsletter import monitor, monitoring_logging

        directory = Path(self.directory.name) / "native-plugin"
        directory.mkdir()
        plugin_path = directory / "__init__.py"
        shutil.copyfile(os.environ["MONITORING_NATIVE_PLUGIN_FILE"], plugin_path)
        sibling = directory / "monitoring_logging.py"
        shutil.copyfile(monitoring_logging.__file__, sibling)
        spec = importlib.util.spec_from_file_location("native_log_check", plugin_path)
        native = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(native)
        path = directory / "logs" / "events.jsonl"
        # Exercise the sibling-file loader handed to the plugin owner, not a
        # newsletter-package import unavailable to the actual native runtime.
        with patch.dict(os.environ, {"MONITORING_LOG_PATH": str(path)}):
            handler = runpy.run_path(str(sibling))["configure_producer_logging"](native.log)
        self.assertIsNotNone(handler)
        self.addCleanup(native.log.removeHandler, handler)
        self.addCleanup(handler.close)
        spool = monitor.open_spool(str(directory / "monitor.sqlite3"))
        self.addCleanup(spool.close)
        now = datetime.now(timezone.utc)
        monitor._read_log(spool, "native", str(path), now)
        native.observe("membership", "failure", {"bot": 1, "chat": -2, "message": 3})
        monitor._read_log(spool, "native", str(path), now)
        rows = spool.execute("SELECT envelope FROM events").fetchall()
        self.assertEqual(len(rows), 1)
        value = json.loads(rows[0][0])
        self.assertEqual(value["component"], "telegram_native")
        self.assertEqual(value["references"], {"bot_id": "1", "chat_id": "-2", "message_id": "3"})


if __name__ == "__main__":
    result = unittest.main(exit=False)
    # Optional Compose fixture emits only a synthetic event into its isolated volume.
    if result.result.wasSuccessful() and os.environ.get("MONITORING_LOG_TEST_DIR"):
        handler = configure_producer_logging(path=os.path.join(os.environ["MONITORING_LOG_TEST_DIR"], "events.jsonl"))
        logging.getLogger("newsletter.monitoring_events").warning(json.dumps({"monitoring_event": event()}))
        handler.close()
    raise SystemExit(not result.result.wasSuccessful())
