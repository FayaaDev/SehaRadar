"""Offline real Hermes/PTB acceptance; run with UV and a temporary profile.

Set PYTHONPATH to the Hermes snapshot; the script creates a temporary seha-bot profile.
Needs snapshot-compatible PyYAML, dotenv, rich, requests and python-telegram-bot.
No application stores or credentials are needed; socket connections are blocked.
"""
import asyncio
import base64
import hashlib
import json
import os
from pathlib import Path
import socket
import sqlite3
import tempfile
from unittest.mock import AsyncMock, patch

from hermes_cli.plugin_dev import doctor_plugin
from hermes_cli.plugins import PluginManager
from hermes_cli.profiles import get_active_profile_name
from gateway.config import PlatformConfig
from plugins.platforms.telegram.adapter import TelegramAdapter
from telegram import Update
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler
from telegram.request import BaseRequest
from tools.registry import registry


ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / 'deployment/hermes-seha-voting'


class TelegramFixture(BaseRequest):
    """Real PTB serialization/dispatch with an in-memory Telegram transport."""
    def __init__(self):
        self.calls = []

    @property
    def read_timeout(self):
        return 5

    async def initialize(self):
        pass

    async def shutdown(self):
        pass

    async def do_request(self, url, method, request_data=None, **kwargs):
        endpoint = url.rsplit('/', 1)[-1]
        self.calls.append(endpoint)
        if endpoint == 'getMe':
            result = {'id': 123, 'is_bot': True, 'first_name': 'Offline', 'username': 'SmokeBot'}
        elif endpoint == 'getChatMember':
            result = {'status': 'member', 'user': {'id': 456, 'is_bot': False, 'first_name': 'Fixture'}}
        elif endpoint == 'getFile':
            image = request_data.parameters['file_id'] != 'document'
            result = {'file_id': 'image' if image else 'document', 'file_unique_id': 'fixture',
                      'file_size': len(IMAGE if image else DOCUMENT),
                      'file_path': 'photos/image.png' if image else 'documents/report.txt'}
        elif endpoint == 'report.txt':
            return 200, DOCUMENT
        elif endpoint == 'image.png':
            return 200, IMAGE
        elif endpoint == 'sendMessage':
            result = {'message_id': 900, 'date': 1700000000,
                      'chat': {'id': -5042654924, 'type': 'group'}, 'text': request_data.parameters['text']}
        else:
            raise AssertionError('Unexpected Telegram transport method: ' + endpoint)
        return 200, json.dumps({'ok': True, 'result': result}).encode()


def application():
    transport = TelegramFixture()
    app = Application.builder().token('123:synthetic-offline').request(transport).get_updates_request(
        TelegramFixture()).build()
    return app, transport


DOCUMENT = b'Headline: Offline report\nSource: https://example.test/document\nFull article body\nImage: https://example.test/image.png'
IMAGE = b'\x89PNG\r\n\x1a\nsynthetic-offline'


def update(bot, *, text=None, caption=None, edited=False, callback=None, message_id=701, document=False,
           image=None, source_message_id=703):
    message = {'message_id': message_id, 'date': 1700000000,
               'chat': {'id': -5042654924, 'type': 'group', 'title': 'Synthetic'},
               'from': {'id': 456, 'is_bot': False, 'first_name': 'Fixture'}}
    if text is not None:
        message['text'] = text
        if text.startswith('/'):
            message['entities'] = [{'type': 'bot_command', 'offset': 0, 'length': len(text.split()[0])}]
    if caption is not None:
        message.update(caption=caption, photo=[{'file_id': 'offline', 'file_unique_id': 'offline', 'width': 1, 'height': 1}])
    if document:
        message.pop('photo', None)
        message['document'] = {'file_id': 'document', 'file_unique_id': 'document',
                               'file_name': 'report.txt', 'file_size': len(DOCUMENT)}
    if image:
        message['reply_to_message'] = update(bot, caption='#source', document=True,
                                             message_id=source_message_id).message.to_dict()
        if image == 'photo':
            message['photo'] = [{'file_id': 'small', 'file_unique_id': 'small', 'width': 1, 'height': 1, 'file_size': 8},
                                {'file_id': 'largest', 'file_unique_id': 'largest', 'width': 10, 'height': 10,
                                 'file_size': len(IMAGE)}]
        else:
            message['document'] = {'file_id': 'original-image', 'file_unique_id': 'image', 'file_name': 'photo.webp',
                                   'mime_type': 'image/webp', 'file_size': len(IMAGE)}
    if callback is not None:
        payload = {'callback_query': {'id': 'offline-callback', 'from': message['from'],
                                     'chat_instance': 'offline', 'message': message, 'data': callback}}
    else:
        payload = {'edited_message' if edited else 'message': message}
    return Update.de_json({'update_id': message_id, **payload}, bot)


def first(app, event):
    return next(handler for handler in app.handlers[0] if handler.check_update(event))


async def main():
    assert os.environ['HERMES_HOME'].startswith('/tmp/'), 'Temporary profile only'
    assert get_active_profile_name() == 'seha-bot', 'Use real native named-profile inference'
    report = doctor_plugin(str(PLUGIN))
    print(report.format_text())
    assert report.ok
    # Doctor deliberately replaces HERMES_HOME with a non-profile temporary home;
    # verify the profile-only registration separately through the real loader.
    manager = PluginManager()
    manifest = next(m for m in manager._scan_directory(PLUGIN.parent, source='user') if m.name == 'seha-voting')
    manager._load_plugin(manifest)
    loaded = next(value for value in manager._plugins.values() if value.manifest.name == 'seha-voting')
    assert loaded.enabled and not loaded.error
    assert loaded.tools_registered == ['seha_coverage_votes'], loaded.tools_registered
    assert registry.get_entry('seha_coverage_votes', scope=manager.scope_key) is not None
    assert len(manager.get_platform_handler_factories('telegram')) == 1
    assert manager.get_platform_handler_factories('discord') == []
    print('PASS: real Hermes discovery/import/registration, seha-bot profile inference, scoped tool and Telegram factory APIs')

    app, transport = application()
    adapter = TelegramAdapter(PlatformConfig(enabled=True, token='123:synthetic-offline', extra={}))
    callbacks = ('_handle_text_message', '_handle_command', '_handle_location_message',
                 '_handle_media_message', '_handle_callback_query', '_handle_inline_query', '_on_platform_update')
    for name in callbacks:
        setattr(adapter, name, AsyncMock())
    # Exercise the native gateway factory seam and native core registration in
    # exactly the order used by TelegramAdapter.connect, without connecting.
    with patch('hermes_cli.plugins.get_plugin_manager', return_value=manager):
        adapter._wire_plugin_handlers(app)
    adapter._register_handlers(app)
    assert [type(handler) for handler in app.handlers[0]][:5] == [CommandHandler, CommandHandler, CallbackQueryHandler, MessageHandler, MessageHandler]
    statement_handler, image_handler, source = app.handlers[0][3:6]
    voting = source.callback.__self__
    assert app.bot_data['seha_votes'].__self__ is voting
    await app.initialize()
    cases = [
        (update(app.bot, text='#source https://example.test/one'), source),
        (update(app.bot, caption='#source https://example.test/two', message_id=702), source),
        (update(app.bot, caption='#source', document=True, message_id=703), source),
        (update(app.bot, text='ordinary message'), None),
        (update(app.bot, caption='ordinary photo'), None),
        (update(app.bot, text='#sources https://example.test/not-source'), None),
        (update(app.bot, text='#source https://example.test/edit', edited=True), None),
    ]
    for event, expected in cases:
        handler = first(app, event)
        assert (handler is source) == (expected is source)
        await app.process_update(event)
    assert adapter._handle_text_message.await_count == 3
    assert adapter._handle_media_message.await_count == 1
    assert first(app, update(app.bot, text='/votes')) is app.handlers[0][0]
    assert first(app, update(app.bot, text='/help')).callback is adapter._handle_command
    assert first(app, update(app.bot, callback='seha_vote:fixture:like')) is app.handlers[0][2]
    assert first(app, update(app.bot, callback='core:button')).callback is adapter._handle_callback_query
    with sqlite3.connect(voting.database) as db:
        assert db.execute('SELECT message,url FROM source_intake ORDER BY message').fetchall() == [
            (701, 'https://example.test/one'), (702, 'https://example.test/two'), (703, '')]
    assert transport.calls == ['getMe', 'getChatMember', 'getChatMember', 'getChatMember'], transport.calls
    voting.request = AsyncMock(side_effect=ConnectionError('offline backend'))
    await voting.source_tick(app.bot, lambda: True)
    attachment = next(call.args[2] for call in voting.request.call_args_list
                      if call.args[0] == 'POST' and call.args[2]['message_id'] == 703)
    assert attachment['source_text'] == DOCUMENT.decode()
    assert attachment['source_title'] == 'Offline report'
    assert attachment['url'] == 'https://example.test/document'
    assert transport.calls.count('getFile') == transport.calls.count('report.txt') == 1
    print('PASS: native caption document dispatch, getFile/download_to_memory, verbatim source_text and title; Image URL remains metadata')
    print('PASS: real PTB 22.8 first-match dispatch; #source text/caption precede native catch-alls; ordinary text/media/commands/core callbacks preserved; edits excluded; SQLite intake saved')

    for kind, mid in (('photo', 704), ('document', 705)):
        event = update(app.bot, image=kind, message_id=mid)
        assert first(app, event) is image_handler
        await app.process_update(event)
        await app.process_update(event)  # Native delivery replay is inert.
        assert first(app, update(app.bot, image=kind, message_id=mid, edited=True)) is not image_handler
        assert first(app, update(app.bot, image=kind, source_message_id=999)) is not image_handler

    async def receipt(method, path, payload):
        assert path == '/api/telegram/fast-track/image'
        assert payload['source_message_id'] == 703
        assert payload['image_mime'] == 'image/png'  # Real bytes override document metadata.
        assert base64.b64decode(payload['image_base64']) == IMAGE
        return {'job_id': 44, 'message_id': payload['message_id'], 'source_message_id': 703,
                'image_sha256': hashlib.sha256(IMAGE).hexdigest(), 'status': 'accepted'}

    voting.request = AsyncMock(side_effect=receipt)
    await voting.image_tick(app.bot, lambda: True)
    await voting.source_deliver(app.bot, lambda: True)
    assert voting.request.await_count == 2
    assert transport.calls.count('image.png') == 2
    await voting.image_tick(app.bot, lambda: True)
    assert voting.request.await_count == 2
    with sqlite3.connect(voting.database) as db:
        assert db.execute('SELECT message,source_message,state FROM image_intake ORDER BY message').fetchall() == [
            (704, 703, 'done'), (705, 703, 'done')]
    print('PASS: native photo/original image-document reply dispatch before media catchalls; untracked replies/edits ignored; bounded native downloads, signature MIME, durable replay and validated image receipts')

    tasks = [task for task in asyncio.all_tasks() if task.get_name() == 'seha-draft-announcements']
    assert len(tasks) == 1 and isinstance(tasks[0], asyncio.Task)
    task = tasks[0]
    old_tick = voting.source_tick = AsyncMock()
    second, second_transport = application()
    with patch('hermes_cli.plugins.get_plugin_manager', return_value=manager):
        adapter._wire_plugin_handlers(second)
    latest = second.handlers[0][5].callback.__self__
    event = asyncio.Event()
    latest.announcement_tick = AsyncMock()
    latest.source_tick = AsyncMock(side_effect=lambda *_: event.set())
    second._running = True
    adapter._running = True
    await asyncio.wait_for(event.wait(), timeout=3)
    assert latest.announcement_tick.await_count == latest.source_tick.await_count == 1
    old_tick.assert_not_awaited()
    assert [t for t in asyncio.all_tasks() if t.get_name() == task.get_name()] == [task]
    assert not second_transport.calls
    assert any(r.kind == 'background_task' and r.key == task.get_name() for r in manager._registration_order)
    assert manager.unload()
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()
    assert not manager.get_platform_handler_factories('telegram')
    assert registry.get_entry('seha_coverage_votes', scope=manager.scope_key) is None
    second._running = False
    await app.shutdown()
    print('PASS: real ctx.spawn_task supervision/ledger; reconnect reuses one loop and targets current application; both poll APIs called; native unload cancels task and releases scoped registrations')


if __name__ == '__main__':
    def offline(*args, **kwargs):
        raise AssertionError('Native validation attempted a real network connection')
    with tempfile.TemporaryDirectory(prefix='seha-native-', dir='/tmp') as home, \
            patch.dict(os.environ, {'HERMES_HOME': home + '/profiles/seha-bot',
                                    'EPINEWS_TELEGRAM_FEEDBACK_TOKEN': 'synthetic-offline',
                                    'EPINEWS_TELEGRAM_FEEDBACK_URL': 'https://seharadar.com'}), \
            patch.object(socket.socket, 'connect', side_effect=offline), \
            patch.object(socket.socket, 'connect_ex', side_effect=offline), \
            patch.object(socket, 'create_connection', side_effect=offline):
        Path(os.environ['HERMES_HOME']).mkdir(parents=True)
        asyncio.run(main())
