import json
import tempfile
import unittest
from pathlib import Path

import test_approvals
from approvals import ApprovalError, ApprovalStore


def item(**changes):
    return dict(dict(plan_id="CONSENT", version=1, body="Full body 😀", scope="Exact scope",
                     metadata={"z": ["😀", 3], "a": {"yes": True}}, expires_at=2000), **changes)


class ConsentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = ApprovalStore(Path(self.tmp.name), clock=lambda: 1000)

    def test_full_canonical_consent(self):
        import approvals
        plan = self.store.import_plan(item())
        text = approvals.consent_text(plan)
        payload = json.loads(text.split("\n", 1)[1])
        for key in item():
            self.assertEqual(item()[key], payload[key])
        self.assertEqual(plan["digest"], payload["digest"])
        self.assertEqual(64, len(payload["digest"]))
        self.assertIn("UTC", text)
        self.assertIn("Unix", text)
        self.assertIn('"a":{"yes":true},"z":["😀",3]', text)

    def test_oversize_full_body_is_rejected_without_writes(self):
        for changes in ({"body": "x" * 4000}, {"body": "😀" * 2000},
                        {"scope": "s" * 3900}, {"metadata": {"large": "m" * 3900}}):
            with self.subTest(changes=list(changes)):
                with self.assertRaisesRegex(ApprovalError, "^consent too large$"):
                    self.store.import_plan(item(**changes))
                self.assertEqual([], self.store.list_plans())
                self.assertEqual([], self.store.audit())

    def test_utf16_boundary_includes_dynamic_reserve(self):
        import approvals
        base = item(body="x")
        preview = dict(base, expires_at=2000.0, digest="0" * 64)
        size = len(approvals.consent_text(preview).encode("utf-16-le")) // 2
        spare = 4096 - approvals.STATUS_RESERVE - size
        accepted = self.store.import_plan(item(body="x" + "😀" * (spare // 2) + "y" * (spare % 2)))
        self.assertEqual(4096 - approvals.STATUS_RESERVE,
                         len(approvals.consent_text(accepted).encode("utf-16-le")) // 2)
        with self.assertRaisesRegex(ApprovalError, "^consent too large$"):
            self.store.import_plan(item(plan_id="CONSENT2", body=accepted["body"] + "z"))


class NativeConsentTests(test_approvals.NativeHandlerTests):
    # Reuse the synthetic native fixture without re-running inherited tests.
    test_register_scoping_and_synthetic_end_to_end = None
    test_wrong_group_bot_and_unrelated_callback_do_not_write = None
    test_wrong_profile_registers_no_factory = None

    def test_card_shows_full_frozen_consent_before_buttons(self):
        import asyncio
        from types import SimpleNamespace
        message = self.Message(10)
        context = SimpleNamespace(args=["SR-OPS-002"], bot=SimpleNamespace(id=99))
        update = SimpleNamespace(effective_message=message,
                                 effective_user=SimpleNamespace(id=242367638, is_bot=False))
        asyncio.run(self.handlers[1].args[1](update, context))
        self.assertIsNotNone(message.markup)
        text = message.sent[0]
        for value in ("scope", "metadata", "expires_at", self.store.get_plan("SR-OPS-002")["digest"]):
            self.assertIn(value, text)
        self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4096)
