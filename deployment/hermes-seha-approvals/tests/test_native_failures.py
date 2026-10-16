import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import test_approvals


class NativeFailureTests(test_approvals.NativeHandlerTests):
    test_register_scoping_and_synthetic_end_to_end = None
    test_wrong_group_bot_and_unrelated_callback_do_not_write = None
    test_wrong_profile_registers_no_factory = None

    def request(self):
        self.message = self.Message(10)
        self.context = SimpleNamespace(args=["SR-OPS-002"], bot=SimpleNamespace(id=99))
        return SimpleNamespace(effective_message=self.message,
                               effective_user=SimpleNamespace(id=242367638, is_bot=False))

    def send(self, update):
        asyncio.run(self.handlers[1].args[1](update, self.context))

    def snapshot(self):
        with self.store._db() as db:
            return list(db.iterdump())

    def bound_query(self):
        self.send(self.request())
        data = self.message.markup.rows[0][0].callback_data
        self.query = SimpleNamespace(message=self.message,
            from_user=SimpleNamespace(id=242367638, is_bot=False), id="click", data=data,
            answer=AsyncMock(), edit_message_text=AsyncMock(return_value=self.message))
        return self.query

    def click(self):
        asyncio.run(self.handlers[2].args[0](SimpleNamespace(callback_query=self.query), self.context))

    def assert_ignored(self):
        before = self.snapshot()
        self.click()
        self.assertEqual(before, self.snapshot())

    def test_native_send_failure_has_no_card_or_vote(self):
        update = self.request()
        self.message.reply_text = AsyncMock(side_effect=RuntimeError("send failed"))
        before = self.snapshot()
        self.send(update)
        self.assertEqual(before, self.snapshot())
        self.assertIsNone(self.message.markup)

    def test_unverified_send_result_has_no_card(self):
        update = self.request()
        self.message.reply_text = AsyncMock(return_value=None)
        before = self.snapshot()
        self.send(update)
        self.assertEqual(before, self.snapshot())

    def test_card_binding_failure_never_attaches_buttons(self):
        update = self.request()
        before = self.snapshot()
        with patch.object(self.plugin.ApprovalStore, "issue_card", side_effect=RuntimeError("binding failed")) as binding:
            self.send(update)
        self.assertEqual(1, binding.call_count)
        self.assertEqual(before, self.snapshot())
        self.assertIsNone(self.message.markup)
        self.assertEqual(self.plugin.FAILURE, self.message.sent[-1])

    def test_attach_failure_retains_binding_without_vote_or_success_claim(self):
        update = self.request()
        self.message.edit_reply_markup = AsyncMock(side_effect=RuntimeError("attach failed"))
        self.send(update)
        self.message.edit_reply_markup.assert_awaited_once()
        with self.store._db() as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM cards").fetchone()[0])
            self.assertEqual(0, db.execute("SELECT COUNT(*) FROM votes").fetchone()[0])
        self.assertEqual(self.plugin.FAILURE, self.message.sent[-1])
        self.assertNotIn("لم يتم إجراء أي تغيير", self.message.sent[-1])

    def test_unverified_attach_result_is_not_success(self):
        update = self.request()
        self.message.edit_reply_markup = AsyncMock(return_value=False)
        self.send(update)
        self.assertEqual(self.plugin.FAILURE, self.message.sent[-1])

    def test_render_failure_after_durable_vote_never_retries_write(self):
        self.bound_query()
        original = self.plugin.ApprovalStore.vote
        calls = []
        def counted(store, *args, **kwargs):
            calls.append(args)
            return original(store, *args, **kwargs)
        with patch.object(self.plugin.ApprovalStore, "vote", counted), \
             patch.object(self.plugin, "consent_text", side_effect=RuntimeError("render failed")):
            self.click()
        self.assertEqual(1, len(calls))
        self.assertEqual([242367638], self.store.result("SR-OPS-002", 1)["approvers"])
        self.assertEqual(1, sum(event["event"] == "callback_saved" for event in self.store.audit()))
        self.assertIn("تعذّر تحديث البطاقة", self.message.sent[-1])
        self.query.edit_message_text.assert_not_awaited()

    def test_unverified_edit_result_cannot_claim_card_updated(self):
        self.bound_query()
        self.query.edit_message_text = AsyncMock(return_value=False)
        self.click()
        self.assertIn("تعذّر تحديث البطاقة", self.message.sent[-1])
        self.assertFalse(any(text.startswith("تم حفظ الحالة:") for text in self.message.sent))
        self.assertEqual([242367638], self.store.result("SR-OPS-002", 1)["approvers"])

    def test_missing_actor_is_ignored_without_mutation(self):
        self.bound_query()
        del self.query.from_user
        self.assert_ignored()

    def test_null_actor_is_ignored_without_mutation(self):
        self.bound_query().from_user = None
        self.assert_ignored()

    def test_anonymous_sender_is_ignored_without_mutation(self):
        self.bound_query().message.sender_chat = SimpleNamespace(id=-1)
        self.assert_ignored()

    def test_bot_actor_is_ignored_without_mutation(self):
        self.bound_query().from_user.is_bot = True
        self.assert_ignored()

    def test_wrong_founder_is_ignored_without_mutation(self):
        self.bound_query().from_user.id = 123
        self.assert_ignored()

    def test_wrong_group_is_ignored_without_mutation(self):
        self.bound_query().message.chat.id = -1
        self.assert_ignored()

    def test_wrong_message_is_ignored_without_mutation(self):
        self.bound_query().message.message_id = 11
        self.assert_ignored()

    def test_wrong_origin_bot_is_ignored_without_mutation(self):
        self.bound_query().message.from_user.id = 100
        self.assert_ignored()

    def test_nonbot_origin_is_ignored_without_mutation(self):
        self.bound_query().message.from_user.is_bot = False
        self.assert_ignored()

    def test_wrong_context_bot_is_ignored_without_mutation(self):
        self.bound_query()
        self.context.bot.id = 100
        self.assert_ignored()

    def test_reopen_preserves_card_vote_and_replay_intent(self):
        self.bound_query()
        self.click()
        from approvals import ApprovalStore
        reopened = ApprovalStore(self.home)
        self.assertEqual([242367638], reopened.result("SR-OPS-002", 1)["approvers"])
        self.assertEqual(1, len([e for e in reopened.audit() if e["event"] == "callback_saved"]))
        with reopened._db() as db:
            self.assertEqual(1, db.execute("SELECT COUNT(*) FROM cards").fetchone()[0])
            self.assertEqual("click", db.execute("SELECT callback_id FROM callback_intents").fetchone()[0])
