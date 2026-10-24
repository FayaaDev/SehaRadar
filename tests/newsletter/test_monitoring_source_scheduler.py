"""Real-clock scheduler/source-probe regression; disposable Docker, no external I/O."""

import os
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

import httpx

from newsletter import monitor, monitoring, monitoring_verification as verification


class SourceScheduler(unittest.TestCase):
    def run_sources(self, *, duration, delay=0, fail_after=None, seed=False):
        started = time.monotonic()
        initial = datetime.now(timezone.utc)
        rows = [dict(id=UUID(int=i + 1), present=True, article_mode=True,
                     discovery_failed=False, discovery_checked_at=initial, last_discovery=initial)
                for i in range(21)]
        saved, observed, samples, control_starts = {}, {}, [], []
        if seed:
            for row in rows:
                key = "verification:source:" + str(row["id"])
                saved[key] = dict(status="verified", verified_at=verification._stamp(initial))
                observed[key] = initial

        def select_rows(connect, statement, limit):
            return sorted(rows, key=lambda row: observed.get(
                "verification:source:" + str(row["id"]), initial - timedelta(days=1)))[:limit]

        def save(conn, collector, payload, now):
            saved[collector], observed[collector] = dict(payload), now

        # Keep the actual _store last-good/failure preservation logic. Only SQL
        # and HTTP boundaries are synthetic; scheduler, threads and clocks are real.
        conn = MagicMock()
        conn.__enter__.return_value = conn
        cursor = conn.cursor.return_value.__enter__.return_value
        cursor.execute.side_effect = lambda query, params: SimpleNamespace(
            fetchone=lambda: {"payload": saved[params[0]]} if params[0] in saved else None)

        def transport(request):
            self.assertEqual(request.method, "GET")
            time.sleep(delay)
            failed = fail_after is not None and time.monotonic() - started >= fail_after
            return httpx.Response(503 if failed else 200, json={"paused": False})

        def control():
            control_starts.append(time.monotonic())
            return {"execution_state": "idle"}

        def stop():
            elapsed = time.monotonic() - started
            if not seed and 25 <= elapsed < (fail_after or duration):
                now = datetime.now(timezone.utc)
                fresh = sum(monitoring._verification(p, now)["freshness"] == "fresh"
                            for p in saved.copy().values())
                self.assertEqual(fresh, 21, f"{fresh}/21 fresh after {elapsed:.1f}s")
                samples.append(fresh)
            return elapsed >= duration

        client = httpx.Client
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {"CHANGEDETECTION_URL": "http://synthetic.test",
                                       "CHANGEDETECTION_API_KEY": "synthetic"}), \
                patch.object(verification, "_rows", side_effect=select_rows), \
                patch.object(verification, "save_verification", side_effect=save), \
                patch.object(verification.httpx, "Client", side_effect=lambda **kwargs:
                             client(transport=httpx.MockTransport(transport), **kwargs)), \
                patch.dict(monitor._running, {}, clear=True), \
                patch.object(monitor, "_canonical_check", side_effect=lambda *args: iter(())), \
                patch.object(monitor, "_replay", side_effect=lambda *args, **kwargs: iter(())), \
                patch.object(monitor, "_recovery_check", side_effect=lambda *args: iter(())), \
                patch.object(monitor, "_send_alert", side_effect=lambda *args, **kwargs: iter(())), \
                patch.object(monitor, "cleanup_once"):
            spool = monitor.open_spool(directory + "/monitor.sqlite3")
            configured, _ = monitor._configured_probes(
                [{"component": "changedetection", "kind": "source"}], directory, connect=lambda: conn)
            probes = {key: probe for key, probe in configured.items()
                      if getattr(probe, "task", None) == "watch_verification"}
            self.assertEqual(len(probes), 1)
            probes["control"] = control
            try:
                monitor._scheduler(spool, probes=probes, canonical_reader=None,
                                   connect=lambda: conn, send=None, stop=stop)
            finally:
                # Do not let a final network worker outlive patched boundaries.
                for thread, _ in list(monitor._running.values()):
                    thread.join(timeout=5)
                spool.close()
        self.assertEqual(len(saved), 21)
        self.assertEqual(len(control_starts), int(duration // 30) + 1)
        self.assertTrue(all(b - a >= 29.9 for a, b in zip(control_starts, control_starts[1:])))
        return saved, samples

    def test_21_sources_remain_fresh_then_fail_and_expire_on_stop(self):
        saved, samples = self.run_sources(duration=94, fail_after=70)
        self.assertTrue(samples)
        now = datetime.now(timezone.utc)
        self.assertTrue(all(p.get("read_status") == "unavailable" for p in saved.values()))
        self.assertTrue(all(monitoring._verification(p, now)["freshness"] == "stale"
                            for p in saved.values()))
        # Stop expiry uses the actual API clock argument, without a 66s test sleep.
        good = [{k: v for k, v in p.items() if k != "read_status"} for p in saved.values()]
        self.assertTrue(any(monitoring._verification(p, now)["freshness"] == "fresh" for p in good))
        self.assertTrue(all(monitoring._verification(p, now + timedelta(seconds=66))["freshness"] == "stale"
                            for p in good))

    def test_serial_slow_reads_exceeding_ttl_remain_stale(self):
        saved, _ = self.run_sources(duration=70, delay=4, seed=True)
        now = datetime.now(timezone.utc)
        states = [monitoring._verification(p, now)["freshness"] for p in saved.values()]
        self.assertIn("fresh", states)
        self.assertIn("stale", states)


if __name__ == "__main__":
    unittest.main()
