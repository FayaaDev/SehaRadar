"""Offline statement validation and exact Ghost card contract."""
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from fastapi import HTTPException
from pydantic import ValidationError
from newsletter import draft_actions
from newsletter.telegram_feedback import VoteInput


class ExpertStatementTests(unittest.TestCase):
    def payload(self, **changes):
        return {"value": "like", "telegram_user_id": 1, "telegram_chat_id": -1,
                "message_id": 2, "callback_id": "click", **changes}

    def test_validation_and_alias(self):
        self.assertEqual(VoteInput(**self.payload(statement="  evidence\nline  ")).statement, "evidence\nline")
        self.assertEqual(len(VoteInput(**self.payload(statement="x" * 500)).statement), 500)
        for changes in ({"statement": " "}, {"statement": "x" * 501}, {"statement": 12},
                        {"statement": "text", "value": "ignore"}, {"statement": "text", "value": "clear"},
                        {"statement_message_id": 3}, {"statement": "text", "statement_message_id": 0}):
            with self.subTest(changes=changes), self.assertRaises(ValidationError):
                VoteInput(**self.payload(**changes))

    def test_exact_card_preserves_body_and_escapes(self):
        body = {"root": {"type": "root", "version": 1, "children": [{"type": "paragraph", "children": []}]}}
        post = {"lexical": json.dumps(body)}
        original = post.copy()
        result = json.loads(draft_actions.statement_document(post, '<b> & "\nline'))
        self.assertEqual(result["root"]["children"][0], {"type": "html", "version": 1,
            "html": '<aside class="epinews-expert-statement" dir="rtl"><p><strong>خبراء رادار صحة:</strong> &lt;b&gt; &amp; &quot;\nline</p></aside>'})
        self.assertEqual(result["root"]["children"][1:], body["root"]["children"])
        self.assertEqual(post, original)
        with self.assertRaises(HTTPException):
            draft_actions.statement_document({"lexical": json.dumps(result)}, "another")
        for lexical in (None, "{}", "null", "[]", "invalid", '{"root":{"children":null}}'):
            with self.subTest(lexical=lexical), self.assertRaises(HTTPException):
                draft_actions.statement_document({"lexical": lexical}, "text")

    def test_uncertain_reconciliation_checks_statement_without_put(self):
        row = {"ghost_post_id": "a" * 24, "action": "publish", "statement": "text",
               "result": {"status": "uncertain"}}
        post = {"id": row["ghost_post_id"], "status": "published", "url": "https://example.test/post/"}
        with patch.object(draft_actions, "read_posts", return_value=[post]), \
                patch.object(draft_actions.publication, "request") as request:
            self.assertEqual(draft_actions.perform(MagicMock(), row)["status"], "uncertain")
            request.assert_not_called()

    def test_fresh_publish_sends_one_revision_fenced_body_and_status_update(self):
        row = {"ghost_post_id": "a" * 24, "action": "publish", "statement": "text",
               "result": {"status": "uncertain"}}
        post = {"id": row["ghost_post_id"], "status": "draft", "updated_at": "revision",
                "lexical": json.dumps({"root": {"children": [{"type": "paragraph", "children": []}]}})}
        def publish(client, method, path, **kwargs):
            self.assertEqual(method, "PUT")
            self.assertEqual(path, row["ghost_post_id"] + "/")
            changes = kwargs["json"]["posts"][0]
            self.assertEqual(set(changes), {"updated_at", "status", "published_at", "lexical"})
            self.assertEqual(changes["updated_at"], "revision")
            self.assertEqual(changes["status"], "published")
            self.assertEqual(kwargs["params"], {"save_revision": "true", "formats": "html,lexical"})
            self.assertTrue(draft_actions.statement_confirmed(changes, "text"))
            return [{**post, **changes, "url": "https://example.test/post/"}]
        with patch.dict(os.environ, {"GHOST_PUBLIC_URL": "https://example.test"}), \
                patch.object(draft_actions.publication, "request", side_effect=publish) as request:
            result = draft_actions.perform(MagicMock(), row, post)
            self.assertEqual(result["status"], "published")
            request.assert_called_once()
