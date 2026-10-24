"""Disposable-SQL recovery checks; all Ghost and Telegram transport is synthetic."""

import json
import time
from unittest.mock import patch
from uuid import uuid4

import httpx
from psycopg.types.json import Jsonb

from newsletter import db, digest, monitor, publication
import test_monitoring_publication as fixture


class RecoveryMonitoringTests(fixture.PublicationMonitoringTests):
    def respond(self, request):
        try:
            response = super().respond(request)
        finally:
            if self.remote and self.remote.get("lexical"):
                self.remote["html"] = json.loads(self.remote["lexical"])["root"]["children"][0]["html"]
        if request.method != "GET" and response.status_code == 200:
            return httpx.Response(200, json={"posts": [self.remote]})
        return response

    def followup(self):
        before = self.conn.execute("SELECT to_jsonb(p) AS row FROM newsletter_publications p").fetchall()
        weekly = self.conn.execute("SELECT to_jsonb(d) AS row FROM newsletter_digests d").fetchall()
        work = monitor._recovery_check(self.spool, db.connect)
        try:
            call = next(work)
        except StopIteration:
            return
        try:
            work.send(call())
        except StopIteration:
            pass
        self.assertEqual(self.conn.execute("SELECT to_jsonb(p) AS row FROM newsletter_publications p").fetchall(), before)
        self.assertEqual(self.conn.execute("SELECT to_jsonb(d) AS row FROM newsletter_digests d").fetchall(), weekly)

    def reconciled_publication(self):
        publication.process_publication(self.story)
        self.collect()
        self.mode = "ok"
        self.due()
        publication.process_publication(self.story)
        self.collect()
        return next(i for i in self.records("incidents") if i["code"] == "ghost_write_unconfirmed")

    def test_followup_rejects_changed_revision_and_remote_identity(self):
        incident = self.reconciled_publication()
        before = list(self.calls)
        self.conn.execute("UPDATE newsletter_publications SET sent_revision=2 WHERE story_id=%s", (self.story,))
        self.followup()
        self.assertEqual(self.calls, before)
        self.conn.execute("UPDATE newsletter_publications SET sent_revision=1 WHERE story_id=%s", (self.story,))
        self.remote["tags"] = [t for t in self.remote["tags"] if not t["slug"].endswith("-r1")]
        self.followup()
        self.assertEqual(self.calls, before + ["GET"])
        self.assertEqual(next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])["lifecycle"], "active")

    def test_followup_unavailable_read_cannot_recover(self):
        incident = self.reconciled_publication()
        self.mode = "lookup-rejected"
        with self.assertRaises(publication.GhostError):
            self.followup()
        self.assertEqual(next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])["lifecycle"], "active")
        self.assertFalse(any(a["transition"] == "recovered" for a in self.records("alerts")))

    def test_scheduler_runs_followup_independently_of_workflow_candidates(self):
        incident = self.reconciled_publication()
        deadline = time.monotonic() + 5
        def finished():
            current = next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])
            return current["lifecycle"] == "recovered" or time.monotonic() > deadline
        with patch.object(monitor, "_canonical_check", return_value=iter(())), \
                patch.object(monitor, "_replay", return_value=iter(())):
            monitor._scheduler(self.spool, probes={}, canonical_reader=None, connect=db.connect,
                               send=lambda *_: {"outcome": "sent", "message_id": 1}, stop=finished)
        current = next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])
        self.assertEqual(current["lifecycle"], "recovered")
        self.assertEqual(self.calls, ["GET", "POST", "GET", "GET"])

    def test_followup_survives_spool_reopen_and_disabled_telegram(self):
        incident = self.reconciled_publication()
        path = self.spool.execute("PRAGMA database_list").fetchone()[2]
        self.spool.close()
        self.spool = monitor.open_spool(path)
        self.addCleanup(self.spool.close)
        with patch.dict("os.environ", {"MONITORING_TELEGRAM_ENABLED": "false"}):
            self.followup()
        recovered = next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])
        self.assertEqual(recovered["lifecycle"], "recovered")
        self.assertFalse(any(a["transition"] == "recovered" for a in self.records("alerts")))

    def test_pre_upgrade_single_reconciliation_uses_retained_exact_evidence(self):
        incident = self.reconciled_publication()
        del incident["recovery_operation"]
        with self.spool:
            self.spool.execute("UPDATE projections SET payload=? WHERE kind='incidents' AND id=?",
                               (json.dumps(incident), incident["incident_id"]))
        self.followup()
        current = next(i for i in self.records("incidents") if i["incident_id"] == incident["incident_id"])
        self.assertEqual(current["lifecycle"], "recovered")

    def prepare_weekly(self):
        self.mode = "timeout-after"
        section = digest.article_section([], 1)
        self.digest_id = self.conn.execute("""INSERT INTO newsletter_digests
            (week_start,integration_id,title,html,managed_html,selection_inputs,story_count)
            VALUES ('2026-10-11',%s,'Weekly',%s,%s,%s,0) RETURNING id""",
            (uuid4(), section, section, Jsonb({"policy_version": digest.SELECTION_POLICY, "stories": []}))).fetchone()["id"]
        return self.digest_row()

    def digest_row(self):
        return self.conn.execute("SELECT * FROM newsletter_digests WHERE id=%s", (self.digest_id,)).fetchone()

    def test_weekly_create_identity_readback_and_followup_emit_recovery(self):
        digest.create_draft(self.conn, self.prepare_weekly())
        uncertain = next(e for e in self.collect() if e["component"] == "weekly" and e["outcome"] == "uncertain")
        self.mode = "ok"
        digest.create_draft(self.conn, self.digest_row())
        reconciled = next(e for e in self.collect() if e["code"] == "operation_reconciled")
        self.assertEqual(uncertain["operation_id"], reconciled["operation_id"])
        self.assertEqual(uncertain["references"]["revision"], "1")
        incident = next(i for i in self.records("incidents") if i["component"] == "weekly")
        self.assertFalse(incident["uncertain"])
        self.assertEqual(incident["success_streak"], 1)
        self.recover(incident)
        self.assertEqual(self.calls.count("POST"), 1)

    def test_weekly_refresh_matches_pending_revision_and_emits_recovery(self):
        row = self.prepare_weekly()
        self.mode = "ok"
        digest.create_draft(self.conn, row)
        self.collect()
        pending = {"inputs": row["selection_inputs"], "revision": 2, "section": digest.article_section([], 2)}
        self.conn.execute("UPDATE newsletter_digests SET pending_update=%s WHERE id=%s", (Jsonb(pending), self.digest_id))
        self.mode = "timeout-after"
        digest.refresh_digest(self.conn, self.digest_row())
        uncertain = next(e for e in self.collect() if e["component"] == "weekly" and e["outcome"] == "uncertain")
        self.assertEqual(uncertain["references"]["revision"], "2")
        self.mode = "ok"
        digest.refresh_digest(self.conn, self.digest_row())
        reconciled = next(e for e in self.collect() if e["code"] == "operation_reconciled")
        self.assertEqual(reconciled["operation_id"], uncertain["operation_id"])
        self.assertEqual(reconciled["references"]["revision"], "2")
        incident = next(i for i in self.records("incidents") if i["component"] == "weekly")
        self.assertFalse(incident["uncertain"])
        self.recover(incident)
        self.assertEqual(self.calls.count("PUT"), 1)
        self.assertFalse(self.digest_row()["mutation_pending"])

    def test_followup_requires_completed_weekly_exact_section(self):
        digest.create_draft(self.conn, self.prepare_weekly())
        self.collect()
        self.mode = "ok"
        before = list(self.calls)
        self.followup()
        self.assertEqual(self.calls, before)  # A monitor cannot finish the business write.
        digest.create_draft(self.conn, self.digest_row())
        self.collect()
        self.remote["html"] = digest.article_section([], 3)
        self.followup()
        self.assertEqual(next(i for i in self.records("incidents") if i["component"] == "weekly")["lifecycle"], "active")

    def test_weekly_followup_rejects_changed_saved_ghost_id(self):
        digest.create_draft(self.conn, self.prepare_weekly())
        self.collect()
        self.mode = "ok"
        digest.create_draft(self.conn, self.digest_row())
        self.collect()
        self.conn.execute("UPDATE newsletter_digests SET ghost_id=%s WHERE id=%s", ("d" * 24, self.digest_id))
        before = list(self.calls)
        self.followup()
        self.assertEqual(self.calls, before)
        self.assertEqual(next(i for i in self.records("incidents") if i["component"] == "weekly")["lifecycle"], "active")

    def test_followup_rejects_image_metadata_mismatch(self):
        self.prepare_image_put()
        self.mode = "timeout-after"
        publication.process_published_image(self.story)
        self.collect()
        self.mode = "ok"
        publication.process_published_image(self.story)
        self.collect()
        self.remote["feature_image_caption"] = "Editor changed caption"
        self.followup()
        incident = next(i for i in self.records("incidents") if i["component"] == "image")
        self.assertEqual(incident["lifecycle"], "active")
        self.assertEqual(incident["success_streak"], 1)
        self.assertEqual(self.calls.count("PUT"), 1)
