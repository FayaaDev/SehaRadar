import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from test_consent import item
from approvals import ApprovalError, ApprovalStore, CHAT_ID


class ExpiryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ApprovalStore(Path(self.tmp.name), clock=lambda: 1000)

    def test_invalid_expiry_is_fixed_error_without_writes(self):
        for expiry in (True, False, float("inf"), float("-inf"), float("nan"),
                       1000, 999, "2000", None, 10 ** 1000):
            with self.subTest(expiry=str(expiry)):
                with self.assertRaisesRegex(ApprovalError, "^invalid expiry$"):
                    self.store.import_plan(item(expires_at=expiry))
                self.assertEqual([], self.store.audit())

    def test_expiry_and_all_consent_fields_are_frozen_in_full_digest(self):
        original = self.store.import_plan(item())
        payload = {key: original[key] for key in item()}
        expected = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                            separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        self.assertEqual(expected, original["digest"])
        self.assertEqual(original["digest"], self.store.import_plan(item(expires_at=2000.0))["digest"])
        for changes in ({"expires_at": 2001}, {"body": "different"}, {"scope": "other"},
                        {"metadata": {"changed": True}}):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(ApprovalError, "^immutable version$"):
                    self.store.import_plan(item(**changes))
        other = self.store.import_plan(item(plan_id="OTHER"))
        self.assertNotEqual(original["digest"], other["digest"])
        newer = self.store.import_plan(item(version=2))
        self.assertNotEqual(original["digest"], newer["digest"])

    def test_metadata_requires_strict_json(self):
        for metadata in ({"a": float("nan")}, {"a": [float("inf")]},
                         {"a": float("-inf")}, {1: "non-string key"}, (1, 2)):
            with self.subTest(metadata=metadata):
                with self.assertRaisesRegex(ApprovalError, "^invalid plan$"):
                    self.store.import_plan(item(metadata=metadata))
        self.assertEqual([], self.store.audit())

    def test_malformed_persisted_expiry_fails_closed(self):
        plan = self.store.import_plan(item())
        self.store.issue_card("CONSENT", 1, "abcdef123456", CHAT_ID, 10, 99)
        for expiry in ("bad", float("inf"), float("-inf"), 999):
            with self.subTest(expiry=expiry):
                with self.store._db() as db:
                    db.execute("UPDATE plans SET expires_at=?", (expiry,))
                self.assertIn(self.store.get_plan("CONSENT")["status"], ("expired", "blocked"))
                self.assertIn(self.store.list_plans()[0]["status"], ("expired", "blocked"))
                with self.assertRaises(ApprovalError):
                    self.store.issue_card("CONSENT", 1, "abcdef123457", CHAT_ID, 11, 99)
                before = self.store.audit()
                with self.assertRaises(ApprovalError):
                    self.store.vote("abcdef123456", "approve_abdullah", 242367638, "a", CHAT_ID, 10, 99, plan["digest"][:8])
                self.assertEqual(before, self.store.audit())
