import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import test_approvals
from approvals import ApprovalStore, STATUS_RESERVE, consent_text


class FounderCardTests(test_approvals.NativeHandlerTests):
    test_register_scoping_and_synthetic_end_to_end = None
    test_wrong_group_bot_and_unrelated_callback_do_not_write = None
    test_wrong_profile_registers_no_factory = None

    def show(self):
        self.message = self.Message(10)
        self.context = SimpleNamespace(args=["SR-OPS-002"], bot=SimpleNamespace(id=99))
        update = SimpleNamespace(effective_message=self.message,
                                 effective_user=SimpleNamespace(id=242367638, is_bot=False))
        asyncio.run(self.handlers[1].args[1](update, self.context))
        if self.message.markup:
            self.actions = {button.callback_data.split(":")[2]: button.callback_data
                            for row in self.message.markup.rows for button in row}
        return self.message.sent[0]

    def click(self, actor, action, callback_id):
        query = SimpleNamespace(message=self.message,
                                from_user=SimpleNamespace(id=actor, is_bot=False),
                                id=callback_id, data=self.actions[action],
                                answer=lambda: asyncio.sleep(0),
                                edit_message_text=self.message.edit_message_text)
        start = len(self.message.sent)
        asyncio.run(self.handlers[2].args[0](SimpleNamespace(callback_query=query), self.context))
        return self.message.sent[start]

    def assert_card(self, text, abdullah, ahmad, status):
        plan = ApprovalStore(self.home).get_plan("SR-OPS-002")
        frozen = consent_text(plan)
        self.assertTrue(text.startswith(frozen))
        dynamic = text[len(frozen):]
        self.assertIn("Dab: " + abdullah, dynamic)
        self.assertIn("Fayaa: " + ahmad, dynamic)
        self.assertIn("Missing approval: " + (
            ", ".join(name for name, state in (("Dab", abdullah), ("Fayaa", ahmad))
                      if state != "approved") or "none"), dynamic)
        self.assertIn("الحالة: " + status, dynamic)
        self.assertEqual({"abdullah": abdullah, "ahmad": ahmad}, plan["decisions"])
        self.assertLessEqual(len(dynamic.encode("utf-16-le")) // 2, STATUS_RESERVE)
        self.assertLessEqual(len(text.encode("utf-16-le")) // 2, 4096)

    def test_initial_card_names_both_pending(self):
        self.assert_card(self.show(), "pending", "pending", "pending")

    def test_first_approval_names_missing_founder_and_persists_on_new_card(self):
        self.show()
        self.assert_card(self.click(242367638, "approve_abdullah", "first"),
                         "approved", "pending", "pending")
        self.assert_card(self.show(), "approved", "pending", "pending")

    def test_ahmad_first_names_abdullah_as_missing(self):
        self.show()
        self.assert_card(self.click(7123797904, "approve_ahmad", "first"),
                         "pending", "approved", "pending")
        self.assert_card(self.show(), "pending", "approved", "pending")

    def test_second_approval_names_both_approved(self):
        self.show()
        self.click(242367638, "approve_abdullah", "first")
        self.assert_card(self.click(7123797904, "approve_ahmad", "second"),
                         "approved", "approved", "approved")
        self.assert_card(self.show(), "approved", "approved", "approved")

    def test_reject_and_change_show_persisted_decision_and_global_block(self):
        for action, state in (("reject", "rejected"), ("change", "changes-requested")):
            with self.subTest(action=action):
                self.show()
                self.click(242367638, "approve_abdullah", "first-" + action)
                self.assert_card(self.click(7123797904, action, action),
                                 "pending", state, "blocked")
                self.assert_card(self.show(), "pending", state, "blocked")
                self.assertIsNone(self.message.markup)

    def test_expiry_remains_global_even_with_both_persisted_approvals(self):
        self.show()
        self.click(242367638, "approve_abdullah", "first")
        with patch.object(self.plugin.ApprovalStore, "_status", return_value="expired"):
            text = self.click(7123797904, "approve_ahmad", "second")
        self.assertIn("الحالة: expired", text)
        self.assertIn("Dab: approved", text)
        self.assertIn("Fayaa: approved", text)
        with patch.object(self.plugin.ApprovalStore, "_status", return_value="expired"):
            self.assert_card(self.show(), "approved", "approved", "expired")
        self.assertIsNone(self.message.markup)

    def test_max_utf16_consent_all_card_states_keep_reserve(self):
        base = self.store.get_plan("SR-OPS-002")
        spare = 4096 - STATUS_RESERVE - len(consent_text(base).encode("utf-16-le")) // 2
        base["body"] += "\U0001f600" * (spare // 2) + "x" * (spare % 2)
        # Re-import a fresh test database; frozen consent is never mutated.
        with self.store._db() as db:
            db.execute("DELETE FROM plans")
        plan = self.store.import_plan({key: base[key] for key in
                                      ("plan_id", "version", "body", "scope", "metadata", "expires_at")})
        self.assertEqual(3840, len(consent_text(plan).encode("utf-16-le")) // 2)
        self.assert_card(self.show(), "pending", "pending", "pending")
        self.assert_card(self.click(242367638, "approve_abdullah", "a"), "approved", "pending", "pending")
        self.assert_card(self.click(7123797904, "approve_ahmad", "b"), "approved", "approved", "approved")
        self.assert_card(self.click(242367638, "reject", "r"), "rejected", "pending", "blocked")
        self.assert_card(self.click(7123797904, "change", "c"), "pending", "changes-requested", "blocked")
        self.assert_card(self.click(242367638, "change", "d"), "changes-requested", "pending", "blocked")
        with patch.object(self.plugin.ApprovalStore, "_status", return_value="expired"):
            self.assert_card(self.show(), "changes-requested", "pending", "expired")
