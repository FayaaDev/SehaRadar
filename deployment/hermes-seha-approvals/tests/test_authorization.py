import tempfile
import unittest
from pathlib import Path

from test_consent import item
from approvals import ApprovalStore, CHAT_ID


class AuthorizationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.now = 1000
        self.store = ApprovalStore(Path(self.tmp.name), clock=lambda: self.now)
        self.plan = self.store.import_plan(item())
        self.store.issue_card("CONSENT", 1, "abcdef123456", CHAT_ID, 10, 99)
        self.vote("approve_abdullah", 242367638, "a")
        self.vote("approve_ahmad", 7123797904, "b")
        self.assertEqual(1, self.store.handoff_count())

    def vote(self, action, actor, callback):
        return self.store.vote("abcdef123456", action, actor, callback, CHAT_ID, 10, 99, self.plan["digest"][:8])

    def authorized(self):
        return self.store.authorize_handoff("CONSENT", 1, self.plan["digest"])

    def assert_revoked(self, reason):
        self.assertIsNone(self.authorized())
        self.assertEqual(1, self.store.handoff_count())
        with self.store._db() as db:
            row = db.execute("SELECT * FROM handoffs").fetchone()
            self.assertEqual(reason, row["revocation_reason"])
            self.assertEqual(self.now, row["revoked_at"])
        self.assertEqual(2, sum(event["event"] == "callback_saved" and event["detail"].startswith("approve_")
                                for event in self.store.audit()))

    def test_approved_then_reject_revokes_atomically(self):
        self.assertIsNotNone(self.authorized())
        self.vote("reject", 242367638, "reject")
        # Inspect the mutation before the consumer query can annotate anything.
        with self.store._db() as db:
            self.assertEqual("reject", db.execute("SELECT revocation_reason FROM handoffs").fetchone()[0])
        self.assert_revoked("reject")

    def test_approved_then_change_revokes_atomically(self):
        self.assertIsNotNone(self.authorized())
        self.vote("change", 7123797904, "change")
        with self.store._db() as db:
            self.assertEqual("change", db.execute("SELECT revocation_reason FROM handoffs").fetchone()[0])
        self.assert_revoked("change")

    def test_approved_then_supersede_revokes_atomically(self):
        self.assertIsNotNone(self.authorized())
        self.store.import_plan(item(version=2))
        with self.store._db() as db:
            self.assertEqual("superseded", db.execute("SELECT revocation_reason FROM handoffs").fetchone()[0])
        self.assert_revoked("superseded")

    def test_approved_then_expired_denies_and_annotates(self):
        self.assertIsNotNone(self.authorized())
        self.now = 2000
        self.assert_revoked("expired")

    def test_approved_then_malformed_time_denies(self):
        self.assertIsNotNone(self.authorized())
        with self.store._db() as db:
            db.execute("UPDATE plans SET expires_at='malformed'")
        self.assertIsNone(self.authorized())

    def test_consumer_requires_exact_full_identity(self):
        result = self.authorized()
        self.assertEqual(self.plan["digest"], result["digest"])
        self.assertEqual(2000, result["expires_at"])
        for args in (("OTHER", 1, self.plan["digest"]), ("CONSENT", 2, self.plan["digest"]),
                     ("CONSENT", 1, self.plan["digest"][:8]), ("CONSENT", 1, "0" * 64)):
            self.assertIsNone(self.store.authorize_handoff(*args))
        self.assertIsNotNone(self.authorized())

    def test_consumer_rechecks_valid_founder_action_pairing(self):
        self.assertIsNotNone(self.authorized())
        with self.store._db() as db:
            db.execute("UPDATE votes SET action='approve_ahmad' WHERE founder_id=242367638")
        self.assertIsNone(self.authorized())

    def test_consumer_rechecks_full_frozen_content_digest(self):
        self.assertIsNotNone(self.authorized())
        with self.store._db() as db:
            db.execute("UPDATE plans SET scope='tampered'")
        self.assertIsNone(self.authorized())

    def test_reopen_and_duplicate_approval_preserve_single_handoff(self):
        self.store = ApprovalStore(Path(self.tmp.name), clock=lambda: self.now)
        self.assertIsNotNone(self.authorized())
        self.vote("approve_ahmad", 7123797904, "b")
        self.vote("approve_ahmad", 7123797904, "different-callback")
        self.assertEqual(1, self.store.handoff_count())
        self.assertIsNotNone(self.authorized())
