"""Offline native boundaries; run in the smoke CD image with checkout at /workspace."""
import ast
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import sqlite3
import shutil
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.error import HTTPError, URLError

import test_hermes_voting as native
from test_hermes_voting import plugin, telegram_modules, BadRequest, Forbidden, RetryAfter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "deployment"))
if importlib.util.find_spec("bs4") and importlib.util.find_spec("changedetectionio"):
    import epinews_render as renderer
else:
    renderer = None


def validator():
    # Execute the actual pure validator and its dependencies, without importing
    # PostgreSQL/backend packages unavailable in the native/CD runtime.
    tree = ast.parse((ROOT / "backend/newsletter/monitoring_events.py").read_text())
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "initialize_schema":
            break
        if isinstance(node, ast.ImportFrom) and (node.level or node.module.startswith("psycopg")):
            continue
        if isinstance(node, ast.Import) and any(alias.name == "psycopg" for alias in node.names):
            continue
        nodes.append(node)
    namespace = {"__name__": "native_validator"}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "monitoring_events.py", "exec"), namespace)
    return namespace["validate_event"]


VALIDATE = validator()
PRIVATE = "https://private.example/article?token=do-not-log"


@contextmanager
def events(module):
    with patch.object(module.log, "warning") as logger:
        result = []
        yield result
        for call in logger.call_args_list:
            line = call.args[0]
            if line.startswith('{"monitoring_event":'):
                event = json.loads(line)["monitoring_event"]
                VALIDATE(event)
                result.append(event)
                assert PRIVATE not in line and "do-not-log" not in line


@unittest.skipUnless(renderer, "Run renderer checks in the smoke CD image")
class RendererMonitoringTests(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_keeps_browser_failure_and_optional_image_failure(self):
        page = {"text": "saved text", "source_image_url": PRIVATE}
        with events(renderer) as emitted, patch.object(renderer, "browser_render", new=AsyncMock(
                side_effect=renderer.AcquisitionFailure("browser_session"))) as browser, \
                patch.object(renderer, "guarded_http", new=AsyncMock(side_effect=[page, TimeoutError(PRIVATE)])) as http:
            result = await renderer.render(PRIVATE, "article")
        self.assertEqual(result, {"text": "saved text"})
        self.assertEqual(browser.await_count, 2)
        self.assertEqual(http.await_count, 2)
        self.assertEqual([(e["operation"], e["outcome"]) for e in emitted], [
            ("browser", "failure"), ("browser", "failure"), ("http_fallback", "success"), ("source_image", "failure")])
        self.assertEqual(emitted[-1]["code"], "source_image_timeout")
        self.assertEqual(len({e["event_id"] for e in emitted}), 4)
        self.assertEqual(emitted[0]["operation_id"], emitted[1]["operation_id"])

    async def test_restricted_browser_never_falls_back(self):
        with events(renderer) as emitted, patch.object(renderer, "browser_render", new=AsyncMock(
                side_effect=renderer.AcquisitionFailure("access_restricted"))), \
                patch.object(renderer, "guarded_http", new=AsyncMock()) as http:
            with self.assertRaises(renderer.AcquisitionFailure):
                await renderer.render(PRIVATE, "article")
        http.assert_not_awaited()
        self.assertEqual(emitted[0]["code"], "browser_access_restricted")

    async def test_discovery_failure_then_success_is_observed(self):
        with events(renderer) as emitted, patch.object(renderer, "browser_render", new=AsyncMock(
                side_effect=[TimeoutError(PRIVATE), {"links": []}])):
            with self.assertRaises(TimeoutError):
                await renderer.render(PRIVATE, "discover")
            self.assertEqual(await renderer.render(PRIVATE, "discover"), {"links": []})
        self.assertEqual([e["outcome"] for e in emitted], ["failure", "success"])
        self.assertEqual(emitted[0]["scope"], emitted[1]["scope"])

    async def test_http_failure_and_absent_image(self):
        for response, expected in ((renderer.AcquisitionFailure("network"), "failure"), ({"text": "saved"}, "success")):
            with events(renderer) as emitted, patch.object(renderer, "browser_render", new=AsyncMock(side_effect=TimeoutError())), \
                    patch.object(renderer, "guarded_http", new=AsyncMock(side_effect=[response])):
                if expected == "failure":
                    with self.assertRaises(renderer.AcquisitionFailure):
                        await renderer.render(PRIVATE, "article")
                else:
                    self.assertEqual(await renderer.render(PRIVATE, "article"), {"text": "saved"})
            self.assertIn(("http_fallback", expected), [(e["operation"], e["outcome"]) for e in emitted])
            if expected == "success":
                self.assertEqual(emitted[-1]["outcome"], "expected")

    async def test_browser_image_failure_preserves_text_and_closes_resources(self):
        page = NS(goto=AsyncMock(return_value=NS(status=200, headers={})), url=PRIVATE,
                  evaluate=AsyncMock(return_value="<article></article>"))
        context = NS(new_page=AsyncMock(return_value=page), close=AsyncMock())
        browser = NS(new_context=AsyncMock(return_value=context), close=AsyncMock())
        manager = AsyncMock()
        manager.__aenter__.return_value = NS(chromium=NS(connect_over_cdp=AsyncMock(return_value=browser)))
        with events(renderer) as emitted, patch("playwright.async_api.async_playwright", return_value=manager), \
                patch.dict(os.environ, {"PLAYWRIGHT_DRIVER_URL": "ws://synthetic"}), \
                patch.object(renderer, "parse_document", return_value={"text": "saved", "source_image_url": PRIVATE}), \
                patch.object(renderer, "guarded_http", new=AsyncMock(side_effect=[None, None, TimeoutError(PRIVATE)])):
            result = await renderer.browser_render(PRIVATE, "article")
        self.assertEqual(result, {"text": "saved", "acquisition_method": "browser"})
        self.assertEqual([(e["operation"], e["outcome"]) for e in emitted], [("source_image", "failure")])
        context.close.assert_awaited_once()
        browser.close.assert_awaited_once()

    def test_emitter_failure_cannot_change_workflow(self):
        for module, args in ((renderer, ("render", "failure", PRIVATE)), (plugin, ("source_task", "failure"))):
            with patch.object(module.log, "warning", side_effect=OSError(PRIVATE)):
                module.observe(*args)


class NativeMonitoringTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        native.VotingTests.setUp(self)
        self.modules = patch.dict(sys.modules, telegram_modules())
        self.modules.start()
        self.addCleanup(self.modules.stop)

    async def test_membership_technical_failure_rejection_and_recovery(self):
        self.bot.get_chat_member.side_effect = [TimeoutError(PRIVATE), NS(status="left"), NS(status="member")]
        with events(plugin) as emitted:
            self.assertFalse(await self.voting.allowed(self.update, self.context))
            self.assertFalse(await self.voting.allowed(self.update, self.context))
            self.assertTrue(await self.voting.allowed(self.update, self.context))
        membership = [e for e in emitted if e["operation"] == "membership"]
        self.assertEqual([e["outcome"] for e in membership], ["failure", "expected", "success"])
        self.assertEqual(len({e["scope"]["id"] for e in membership}), 1)

    async def test_document_download_failure_retains_original_rejection(self):
        with sqlite3.connect(self.voting.database) as db:
            db.execute("INSERT INTO source_intake(bot,chat,message,url,actor,state,file_id) VALUES(?,?,?,?,?,'downloading',?)",
                       (987, plugin.CHAT_ID, 11, "", 321, "private-file-id"))
        self.bot.get_file = AsyncMock(side_effect=TimeoutError(PRIVATE))
        self.voting.source_deliver = AsyncMock()
        with events(plugin) as emitted:
            await self.voting.source_tick(self.bot, lambda: True)
        self.assertIn(("source_download", "failure"), [(e["operation"], e["outcome"]) for e in emitted])
        with sqlite3.connect(self.voting.database) as db:
            self.assertEqual(db.execute("SELECT state FROM source_intake").fetchone()[0], "rejected")
        self.request.assert_not_awaited()
        self.assertNotIn("private-file-id", json.dumps(emitted))

    async def test_image_download_failure_then_receipt_is_not_association(self):
        data = b"\x89PNG\r\n\x1a\nsynthetic"
        with sqlite3.connect(self.voting.database) as db:
            db.execute("INSERT INTO image_intake(bot,chat,message,source_message,actor,file_id,state) VALUES(?,?,?,?,?,?,'downloading')",
                       (987, plugin.CHAT_ID, 12, 11, 321, "private-image-id"))
        async def download(output, **kwargs):
            output.write(data)
        self.bot.get_file = AsyncMock(side_effect=[TimeoutError(PRIVATE), NS(file_size=len(data), download_to_memory=download)])
        self.request.side_effect = None
        self.request.return_value = {"job_id": 7, "message_id": 12, "source_message_id": 11,
            "image_sha256": plugin.hashlib.sha256(data).hexdigest(), "status": "accepted"}
        with events(plugin) as emitted:
            await self.voting.image_tick(self.bot, lambda: True)
            with sqlite3.connect(self.voting.database) as db:
                db.execute("UPDATE image_intake SET retry_at=0")
            await self.voting.image_tick(self.bot, lambda: True)
        self.assertEqual([(e["operation"], e["outcome"]) for e in emitted if e["kind"] != "heartbeat"], [
            ("image_download", "failure"), ("image_download", "success"), ("image_receipt", "success")])
        self.assertEqual(next(e for e in emitted if e["operation"] == "image_receipt")["references"]["job_id"], "7")
        self.assertNotIn("private-image-id", json.dumps(emitted))
        self.assertNotIn("image_base64", json.dumps(emitted))

    async def test_source_send_definite_failure_success_and_uncertainty_no_resend(self):
        for error, state in ((BadRequest(PRIVATE), "pending"), (TimeoutError(PRIVATE), "uncertain"), (None, "sent")):
            with sqlite3.connect(self.voting.database) as db:
                db.execute("DELETE FROM source_replies")
                db.execute("INSERT INTO source_replies(bot,chat,message,url,phase,text) VALUES(?,?,?,?,?,?)",
                           (987, plugin.CHAT_ID, 11, PRIVATE, "accepted", "private payload"))
            self.bot.send_message = AsyncMock(side_effect=error, return_value=NS(message_id=99))
            with events(plugin) as emitted:
                await self.voting.source_deliver(self.bot, lambda: True)
                if state == "uncertain":
                    await self.voting.source_deliver(self.bot, lambda: True)
            self.bot.send_message.assert_awaited_once()
            with sqlite3.connect(self.voting.database) as db:
                self.assertEqual(db.execute("SELECT state FROM source_replies").fetchone()[0], state)
            self.assertEqual(next(e for e in emitted if e["operation"] == "source_send")["outcome"],
                             {"pending": "failure", "uncertain": "uncertain", "sent": "success"}[state])
            self.assertNotIn("private payload", json.dumps(emitted))

    async def test_ui_send_exceptions_and_cancellation_preserve_semantics(self):
        for error, outcome in ((BadRequest(PRIVATE), "failure"), (Forbidden(PRIVATE), "failure"),
                               (RetryAfter(30), "failure"), (TimeoutError(PRIVATE), "uncertain")):
            call = AsyncMock(side_effect=error)
            with events(plugin) as emitted:
                with self.assertRaises(type(error)) as caught:
                    await plugin.observed_call("reply_send", call())
            self.assertIs(caught.exception, error)
            self.assertEqual(emitted[0]["outcome"], outcome)
            call.assert_awaited_once()
        with events(plugin) as emitted:
            with self.assertRaises(asyncio.CancelledError):
                await plugin.observed_call("reply_send", AsyncMock(side_effect=asyncio.CancelledError())())
        self.assertEqual(emitted, [])

    def test_backend_success_rejection_transport_and_invalid_response(self):
        api = plugin.API("https://backend.example", "do-not-log")
        response = MagicMock(status=200)
        response.__enter__.return_value = response
        response.read.return_value = b'{"items":[]}'
        for error, outcome, raises in ((None, "success", None), (HTTPError(PRIVATE, 403, PRIVATE, {}, None), "expected", plugin.BackendRejected),
                (URLError(PRIVATE), "failure", ConnectionError), (ValueError(PRIVATE), "failure", ValueError)):
            with events(plugin) as emitted, patch.object(plugin, "build_opener") as opener:
                opener.return_value.open.side_effect = error
                opener.return_value.open.return_value = response
                if raises:
                    with self.assertRaises(raises):
                        api.request("GET", "/api/telegram/fast-track?token=do-not-log", None)
                else:
                    self.assertEqual(api.request("GET", "/api/telegram/fast-track?token=do-not-log", None), {"items": []})
            self.assertEqual(emitted[0]["outcome"], outcome)

    def test_task_pass_is_heartbeat_not_business_recovery(self):
        with events(plugin) as emitted:
            plugin.observe("source_task", "failure")
            plugin.observe("source_task", "success")
        self.assertEqual(emitted[0]["outcome"], "failure")
        self.assertEqual((emitted[1]["kind"], emitted[1]["outcome"]), ("heartbeat", None))

    async def test_actual_task_loop_keeps_independent_branches_and_cancellation(self):
        ctx = NS(profile_name="seha-bot", register_platform_handler=MagicMock(), register_tool=MagicMock(),
                 spawn_task=MagicMock(return_value=NS(done=lambda: False)))
        application = NS(bot=self.bot, running=True, add_handler=MagicMock())
        self.request.side_effect = [TimeoutError(PRIVATE), {"posts": []}]
        intake = self.voting.source_intake_tick
        calls = []
        async def source_pass(bot, active):
            calls.append(bot)
            if len(calls) == 2:
                raise TimeoutError(PRIVATE)
            return await intake(bot, active)
        self.voting.source_intake_tick = source_pass
        with events(plugin) as emitted, patch.dict(sys.modules, {"hermes_constants": NS(get_hermes_home=lambda: Path(self.temp.name))}), \
                patch.object(plugin, "profile_setting", side_effect=lambda key, default: "synthetic" if key.endswith("TOKEN") else default), \
                patch.object(plugin, "Voting", return_value=self.voting), \
                patch.object(plugin.asyncio, "sleep", new=AsyncMock(side_effect=[None, asyncio.CancelledError()])):
            plugin.register(ctx)
            ctx.register_platform_handler.call_args.args[1](application, NS(is_connected=True))
            loop = ctx.spawn_task.call_args.args[0]
            with self.assertRaises(asyncio.CancelledError):
                await loop
        self.assertEqual([(e["operation"], e["kind"], e["outcome"]) for e in emitted], [
            ("announcement_task", "outcome", "failure"), ("source_task", "heartbeat", None),
            ("image_task", "heartbeat", None), ("reply_task", "heartbeat", None),
            ("announcement_task", "heartbeat", None), ("source_task", "outcome", "failure")])
        self.assertEqual(len(calls), 2)

    async def test_downstream_task_failure_does_not_erase_source_pass_or_claim_reply_pass(self):
        self.voting.image_tick = AsyncMock(side_effect=OSError(PRIVATE))
        self.voting.source_deliver = AsyncMock()
        with events(plugin) as emitted:
            with self.assertRaises(OSError):
                await self.voting.source_tick(self.bot, lambda: True)
        self.assertEqual([(e["operation"], e["kind"], e["outcome"]) for e in emitted], [
            ("source_task", "heartbeat", None), ("image_task", "outcome", "failure")])
        self.voting.source_deliver.assert_not_awaited()

    async def test_inactive_source_skips_downstream_tasks_and_heartbeats(self):
        self.voting.image_tick = AsyncMock()
        self.voting.source_deliver = AsyncMock()
        with events(plugin) as emitted:
            await self.voting.source_tick(self.bot, lambda: False)
        self.assertEqual(emitted, [])
        self.voting.image_tick.assert_not_awaited()
        self.voting.source_deliver.assert_not_awaited()

    async def test_announcement_send_barrier_receipt_and_no_uncertain_resend(self):
        for error, outcome in ((BadRequest(PRIVATE), "failure"), (TimeoutError(PRIVATE), "uncertain"), (None, "success")):
            with sqlite3.connect(self.voting.database) as db:
                db.execute("DELETE FROM outbound")
                db.execute("INSERT INTO outbound(bot,chat,post,token,state) VALUES(?,?,?,?, 'claiming')",
                           (987, plugin.CHAT_ID, native.POST, "private-send-token"))
            self.request.side_effect = [{"draft": native.ITEM}, {"status": {"failure": "pending", "uncertain": "uncertain", "success": "sent"}[outcome]}]
            self.bot.send_message = AsyncMock(side_effect=error, return_value=NS(message_id=99))
            self.bot.edit_message_reply_markup = AsyncMock()
            with events(plugin) as emitted:
                await self.voting.announcement(self.bot, native.POST, lambda: True)
                if outcome == "uncertain":
                    await self.voting.announcement(self.bot, native.POST, lambda: True)
            self.bot.send_message.assert_awaited_once()
            self.assertIn(("announcement_send", outcome), [(e["operation"], e["outcome"]) for e in emitted])
            self.assertIn(("announcement_receipt", "success"), [(e["operation"], e["outcome"]) for e in emitted])
            self.assertNotIn("private-send-token", json.dumps(emitted))


class NativeFileLoggingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.home = Path(self.directory.name)
        self.path = self.home / "logs" / "native.jsonl"

    def load(self, path=None, *, sibling=True):
        directory = self.home / ("complete" if sibling else "missing")
        directory.mkdir(exist_ok=True)
        source = ROOT / "deployment/hermes-seha-voting"
        shutil.copyfile(source / "__init__.py", directory / "__init__.py")
        if sibling:
            shutil.copyfile(source / "monitoring_logging.py", directory / "monitoring_logging.py")
        name = "native_file_logging_" + plugin.secrets.token_hex(8)
        spec = importlib.util.spec_from_file_location(name, directory / "__init__.py")
        module = importlib.util.module_from_spec(spec)
        with patch.dict(os.environ, {"MONITORING_LOG_PATH": str(path) if path else "", "MONITORING_LOG_GROUP": ""}):
            spec.loader.exec_module(module)
        for handler in module.log.handlers:
            self.addCleanup(handler.close)
            self.addCleanup(module.log.removeHandler, handler)
        return module

    def test_standalone_handler_copy_stays_synchronized(self):
        self.assertEqual((ROOT / "backend/newsletter/monitoring_logging.py").read_bytes(),
                         (ROOT / "deployment/hermes-seha-voting/monitoring_logging.py").read_bytes())

    def test_import_configures_real_sibling_once_and_filters_raw_logs(self):
        module = self.load(self.path)
        self.assertEqual(len(module.log.handlers), 1)
        module.log.warning("raw " + PRIVATE)
        module.observe("membership", "failure", {"bot": 1, "chat": -2, "message": 3, "url": PRIVATE})
        lines = self.path.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        event = VALIDATE(json.loads(lines[0])["monitoring_event"])
        self.assertEqual(event["references"], {"bot_id": "1", "chat_id": "-2", "message_id": "3"})
        self.assertNotIn("do-not-log", lines[0])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        from runpy import run_path
        handler = run_path(str(ROOT / "deployment/hermes-seha-voting/monitoring_logging.py"))[
            "configure_producer_logging"](module.log, path=self.path)
        self.assertIs(handler, module.log.handlers[0])
        self.assertEqual(len(module.log.handlers), 1)

    def test_unconfigured_import_creates_no_log(self):
        module = self.load()
        self.assertEqual(module.log.handlers, [])
        self.assertFalse(self.path.exists())

    def test_missing_sibling_and_invalid_destination_continue_with_bounded_notice(self):
        blocker = self.home / "not-a-directory"
        blocker.write_text("block")
        for sibling, path in ((False, self.path), (True, blocker / "private-secret.jsonl")):
            with patch("os.write") as stderr:
                module = self.load(path, sibling=sibling)
            stderr.assert_called_once_with(2, b'{"monitoring_error":"producer_log_setup_unavailable"}\n')
            self.assertTrue(callable(module.register))
            self.assertEqual(module.log.handlers, [])
        with patch("os.write", side_effect=OSError(PRIVATE)):
            self.assertTrue(callable(self.load(self.path, sibling=False).register))

    @unittest.skipUnless(importlib.util.find_spec("psycopg"), "Run real monitor integration in smoke backend image")
    def test_native_import_handler_file_to_real_monitor_and_repeated_collection(self):
        sys.path.insert(0, str(ROOT / "backend"))
        from newsletter import monitor
        module = self.load(self.path)
        spool = monitor.open_spool(str(self.home / "monitor.sqlite3"))
        self.addCleanup(spool.close)
        monitor._read_log(spool, "native", str(self.path), datetime.now(timezone.utc))
        request = AsyncMock(return_value={"posts": []})
        voting = module.Voting(self.home, "https://synthetic.example", request, native.Button, native.Markup)
        with patch.dict(sys.modules, telegram_modules()):
            asyncio.run(voting.source_tick(NS(id=1), lambda: True))
            asyncio.run(voting.announcement_tick(NS(id=1), lambda: True))
        request.assert_awaited_once_with("GET", "/api/telegram/announcements")
        module.observe("membership", "failure", {"bot": 1, "chat": -2, "message": 3})
        module.log.warning("raw " + PRIVATE)
        for _ in range(2):
            monitor._read_log(spool, "native", str(self.path), datetime.now(timezone.utc))
        rows = spool.execute("SELECT envelope FROM events").fetchall()
        self.assertEqual(len(rows), 5)
        values = [json.loads(row[0]) for row in rows]
        self.assertEqual({e["operation"] for e in values}, {
            "source_task", "image_task", "announcement_task", "reply_task", "membership"})
        self.assertTrue(all(e["kind"] == "heartbeat" and e["outcome"] is None for e in values if e["operation"].endswith("_task")))
        self.assertNotIn("do-not-log", json.dumps(values))


if __name__ == "__main__":
    unittest.main()
