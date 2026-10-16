"""Deterministic real PostgreSQL + HTTP-provider acceptance, smoke ONLY.

Run with source at /app/newsletter, checks at /checks and persistent smoke volumes
at /home/epinews and /data/editorial-memory. Modes: run, verify, tick (crash child),
ownership, handlers-setup, serve, handlers, handlers-verify, endpoints, ingestion.
Require SMOKE_VOLUME_PREFIX=epinews-smoke-... . Keep the general worker held.
Provision the memory volume for app UID 10001; root-owned empty volumes fail.
After run, recreate database/backend/held worker with the SAME mounts, then verify
in both backend and a one-off worker. Evidence and isolated schema are retained.
Only Jev's hard-coded base URL is redirected; SDK HTTP/validation remain real.
Handlers modes use real smoke Ghost/native bridge and HTTP backend Telegram routes;
Telegram transport is not contacted. Their separate artifact/checkpoints preserve run.
"""
import hashlib
import json
import os
import secrets
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from newsletter import assessment as a, editorial_memory as m
from newsletter.db import connect, initialize
from newsletter.feedback import SEMANTICS_VERSION, write_feedback


ROOT = Path('/home/epinews/editorial-memory-real')
STATE = ROOT / 'checkpoint.json'
ARTIFACT = Path('/data/editorial-memory/EditorialMemory.md')
CAPTURES = ROOT / 'requests.jsonl'
HANDLERS_STATE = ROOT / 'handlers.json'
HANDLERS_KEY = ROOT / 'handlers-ghost-key.json'
HANDLERS_OWNER = ROOT / 'handlers-owner.json'
HANDLERS_ARTIFACT = ARTIFACT.parent / 'handlers' / 'EditorialMemory.md'
BOUNDARY = '# تفضيلات التغطية\nArabic عربي 😀 e\u0301\n'
BOUNDARY += 'ع' * (2200 - len(BOUNDARY) - 2) + ' \n'


def emit(message):
    print(message, flush=True)
    with (ROOT / 'results.log').open('a') as file:
        file.write(message + '\n')


def context():
    with connect() as db:
        return m.memory_context(db)


def pending():
    with connect() as db:
        return db.execute("SELECT * FROM newsletter_editorial_memory_runs WHERE status='pending'").fetchone()


def ready():
    # Advance persisted retry deadlines, never reset cursor, attempts or frozen input.
    with connect() as db:
        db.execute("UPDATE newsletter_editorial_memory_runs SET available_at=now() WHERE status='pending'")


def drain():
    for _ in range(20):
        if not m.process_editorial_memory():
            assert pending() is None, 'unexpected backoff/pending run'
            return
    raise AssertionError('memory did not become idle')


def story(db, name, *, old=False):
    source = uuid4()
    db.execute('INSERT INTO newsletter_sources(id,title,url) VALUES (%s,%s,%s)',
               (source, 'SYNTHETIC memory acceptance', f'https://example.invalid/{source}'))
    job = db.execute('''INSERT INTO newsletter_jobs
        (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,status)
        VALUES (%s,%s,'Synthetic source','https://example.invalid/evidence',
        now()-interval '120 days',%s,'complete') RETURNING id''',
        (source, str(uuid4()), 'SYNTHETIC saved source: ' + name)).fetchone()['id']
    return db.execute('''INSERT INTO newsletter_stories(job_id,column_id,headline,body,review_status,created_at)
        SELECT %s,id,%s,%s,'pending',now()-(%s * interval '1 day') FROM newsletter_columns
        ORDER BY id LIMIT 1 RETURNING *''', (job, name, 'Saved immutable body ' + name,
                                              120 if old else 0)).fetchone()


def vote(db, item=None, label='like', *, old=False, name='incremental', telegram=False):
    item = item or story(db, name, old=old)
    if old:
        snapshot = {key: item[key] for key in ('id', 'revision', 'headline', 'body', 'column_id')}
        result = db.execute('''INSERT INTO newsletter_feedback_events
            (story_id,label,snapshot,semantics_version,ghost_staff_id,created_at)
            VALUES (%s,%s,%s,%s,'synthetic-staff',now()-interval '120 days') RETURNING id AS event_id''',
            (item['id'], label, Jsonb(snapshot), SEMANTICS_VERSION)).fetchone()
    else:
        with db.transaction():
            result = write_feedback(db, item['id'], label, semantics_version=SEMANTICS_VERSION,
                **({'telegram_user_id': 42, 'telegram_chat_id': -42,
                    'telegram_message_id': 7, 'telegram_callback_id': str(uuid4())}
                   if telegram else {'ghost_staff_id': 'synthetic-staff'}))
    return item, result['event_id']


class Provider:
    """Rules are intentionally mechanical: transport/provenance, not semantic QA."""
    def __init__(self):
        self.calls = []
        self.mode = 'normal'
        self.entered, self.release = Event(), Event()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                record = {'path': self.path, 'body': body, 'mode': owner.mode}
                owner.calls.append(record)
                with CAPTURES.open('a') as file:
                    file.write(json.dumps(record, ensure_ascii=False) + '\n')
                if owner.mode == 'hold':
                    owner.entered.set()
                    assert owner.release.wait(20), 'provider release timeout'
                code = 503 if owner.mode == 'outage' else 200
                if 'messages' in body:
                    user = json.loads(body['messages'][1]['content'])
                    previous = user['previous_memory']
                    evidence = user['evidence']
                    tokens = previous.split('\n')[1:] if previous else []
                    tokens += [f"{e['event_id']}:{e['label']}:{e['snapshot']['headline']}" for e in evidence]
                    memory = '# تفضيلات\n' + '\n'.join(tokens)
                    if owner.mode in ('oversize', 'condense-failure'):
                        memory = 'ع' * 2201
                    if owner.mode == 'oversize' and user['task'].startswith('condense'):
                        memory = BOUNDARY
                    if owner.mode == 'boundary':
                        memory = BOUNDARY
                    if owner.mode == 'invalid':
                        memory = ' \n'
                    response = {'choices': [{'finish_reason': 'stop',
                        'message': {'content': json.dumps({'memory': memory}, ensure_ascii=False)}}]}
                else:
                    answers = {}
                    for key, question in body['questions'].items():
                        if question['type'] == 'choice':
                            choice = 'draftable' if key == 'fidelity' else 'downrank'
                            answers[key] = {'type': 'choice', 'choice': choice, 'confidence': 1.0,
                                'probabilities': {label: float(label == choice) for label in question['criteria']}}
                        else:
                            answers[key] = {'type': 'score', 'score': 3, 'confidence': 1.0,
                                'legend': dict(enumerate(question['criteria'])),
                                'probabilities': {str(i): float(i == 3) for i in range(5)}}
                    response = {'model': body['model'], 'usage': {}, 'answers': answers}
                data = json.dumps(response, ensure_ascii=False).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                try:
                    self.wfile.write(data)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Expected after SIGKILL of the in-flight crash child.

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def block(self):
        self.entered.clear()
        self.release.clear()
        self.mode = 'hold'

    def memory_calls(self, start=0):
        return [json.loads(call['body']['messages'][1]['content'])
                for call in self.calls[start:] if 'messages' in call['body']]


def run(provider):
    assert not STATE.exists(), 'retained checkpoint exists; use verify or a fresh prefix'
    schema = 'editorial_memory_real_' + uuid4().hex
    with psycopg.connect(os.environ['DATABASE_URL'], autocommit=True) as db:
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    os.environ['PGOPTIONS'] = '-c search_path=' + schema
    initialize()
    historical = []
    with connect() as db:
        for i in range(45):
            name = ('PROCUREMENT' if i < 16 else 'MEANINGFUL-CHANGE' if i == 16 else 'OTHER') + f'-{i}'
            historical.append(vote(db, label='ignore' if i < 16 or i % 2 else 'like', old=True, name=name))
        db.execute("UPDATE newsletter_stories SET body='Changed after frozen feedback'")
    assert m.process_editorial_memory()
    assert pending()['cursor'] == 20 and context() is None and not ARTIFACT.exists()
    drain()
    calls = provider.memory_calls()
    supplied = [e for call in calls for e in call['evidence']]
    ids = [item[1] for item in historical]
    assert len(calls) == 3 and [e['event_id'] for e in supplied] == ids
    assert all(e['snapshot']['body'].startswith('Saved immutable') for e in supplied)
    assert all(call['previous_memory'] for call in calls[1:])
    assert str(ids[0]) + ':ignore:PROCUREMENT-0' in context()['content']
    assert ':like:MEANINGFUL-CHANGE-16' in context()['content']
    assert ARTIFACT.read_text() == context()['content'], 'memory volume must be writable by app UID'
    emit('PASS 45 historical events (120 days), 3 real HTTP batches, both labels, 16 procurement ignores, positive exception, frozen snapshots and old-evidence retention')

    before = context()
    start = len(provider.calls)
    with connect() as db:
        extra, extra_id = vote(db, telegram=True)
    drain()
    call = provider.memory_calls(start)[0]
    assert call['previous_memory'] == before['content']
    assert [e['event_id'] for e in call['evidence']] == [extra_id]
    assert call['evidence'][0]['telegram_user_id'] == 42
    start = len(provider.calls)
    with connect() as db:
        _, corrected = vote(db, historical[0][0], 'like')
        _, cleared = vote(db, extra, 'clear')
    drain()
    calls = provider.memory_calls(start)
    rebuilt = [e['event_id'] for call in calls for e in call['evidence']]
    assert calls[0]['previous_memory'] == '' and corrected in rebuilt
    assert ids[0] not in rebuilt and extra_id not in rebuilt and cleared not in rebuilt
    assert len(rebuilt) == 45 and len(calls) == 3
    emit('PASS incremental Telegram provenance; correction/clear rebuild across 3 batches excludes superseded evidence')

    for mode, expected_calls in [('outage', 1), ('condense-failure', 4), ('invalid', 1)]:
        before = context()
        old_file = ARTIFACT.read_bytes()
        with connect() as db:
            vote(db)
        start = len(provider.calls)
        provider.mode = mode
        assert m.process_editorial_memory()
        assert context() == before and ARTIFACT.read_bytes() == old_file
        assert len(provider.calls) - start == expected_calls
        assert pending()['cursor'] == 0 and pending()['attempts'] == 1
        assert not m.process_editorial_memory()
        ready()
        provider.mode = 'normal'
        drain()
    provider.mode = 'oversize'
    with connect() as db:
        vote(db)
    start = len(provider.calls)
    drain()
    assert context()['content'] == BOUNDARY and len(ARTIFACT.read_text()) == 2200
    calls = provider.memory_calls(start)
    assert len(calls) == 2 and calls[1]['previous_memory'] == 'ع' * 2201
    assert calls[1]['evidence'] == [] and calls[1]['task'].startswith('condense')
    assert ARTIFACT.read_bytes() == BOUNDARY.encode()
    provider.mode = 'normal'
    emit('PASS real HTTP 503, whitespace rejection, 3 failed condensation attempts, backoff and last-valid preservation; exact 2200 code points with Arabic/emoji/combining mark/trailing whitespace, untruncated 2201 condensation input')

    # Publish a compact rebuild after the intentionally full-size boundary artifact.
    with connect() as db:
        m.request_rebuild(db)
    drain()
    provider.block()
    with connect() as db:
        _, frozen_id = vote(db)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(m.process_editorial_memory)
        try:
            assert provider.entered.wait(10)
            assert not m.process_editorial_memory(), 'second processor acquired singleton lock'
            with connect() as db:
                _, later_id = vote(db)
                requested = m.request_rebuild(db)['rebuild_requested']
        finally:
            provider.release.set()
        assert future.result(10)
    assert context()['vote_cutoff'] == frozen_id
    provider.mode = 'normal'
    drain()
    with connect() as db:
        assert context()['vote_cutoff'] == later_id
        assert m.memory_status(db)['completed_rebuild'] == requested

    # A cutoff must wait for a feedback transaction that allocated an uncommitted ID.
    with connect() as writer, ThreadPoolExecutor(max_workers=1) as pool:
        with writer.transaction():
            _, committed_id = vote(writer)
            future = pool.submit(m.process_editorial_memory)
            deadline = time.monotonic() + 10
            with connect() as observer:
                while not observer.execute("SELECT 1 FROM pg_locks WHERE locktype='advisory' AND objid=710301 AND NOT granted").fetchone():
                    assert time.monotonic() < deadline, 'cutoff did not wait for writer'
                    time.sleep(.02)
            assert not future.done()
        assert future.result(10)
    assert context()['vote_cutoff'] == committed_id
    emit('PASS concurrent processors, vote during HTTP call, frozen cutoff, coalesced rebuild request and uncommitted-writer cutoff ordering')

    # Kill an actual process after the request arrived but before any response.
    before = context()
    with connect() as db:
        vote(db)
    provider.block()
    child = subprocess.Popen([sys.executable, __file__, 'tick'])
    try:
        assert provider.entered.wait(10)
        child.kill()
        assert child.wait(10) == -9
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        provider.release.set()
    assert context() == before and pending()['attempts'] == 1 and pending()['cursor'] == 0
    assert not m.process_editorial_memory()
    ready()
    provider.mode = 'normal'
    drain()
    emit('PASS actual SIGKILL during HTTP: durable attempt/backoff, lock released, one safe replay, no partial publication')

    # Real SDK serialization/network, frozen DB provenance and result storage.
    from typesafe_sdk import TypeSafeClient
    original = TypeSafeClient

    def local_sdk(**kwargs):
        return original(**{**kwargs, 'base_url': provider.url})

    with connect() as db:
        target = story(db, 'unlabelled assessment target')
        frozen = a.freeze_assessment(db, target['id'], request_id=uuid4())
    frozen_memory = frozen['context']['preferences']['memory']
    assert frozen_memory == context()
    with connect() as db:
        vote(db)
    drain()
    assert context()['version_id'] != frozen_memory['version_id']
    with patch('typesafe_sdk.TypeSafeClient', side_effect=local_sdk):
        assert a.process_assessment()
    jev_calls = [call['body'] for call in provider.calls if 'questions' in call['body']]
    assert len(jev_calls) == 1
    assert jev_calls[0]['state']['context']['preferences']['memory'] == frozen_memory
    assert 'cumulative coverage evidence' in jev_calls[0]['questions']['preference']['instructions']
    with connect() as db:
        assessed = db.execute('SELECT * FROM newsletter_assessments WHERE id=%s', (frozen['id'],)).fetchone()
        assert assessed['status'] == 'complete', assessed['error']
        assert assessed['result']['preference']['choice'] == 'downrank'
        assert a.assessment_status(db, target['id'])['coverage_withheld']
        assert m.memory_context(db, version_id=frozen_memory['version_id']) == frozen_memory
    emit('PASS real Jev SDK HTTP capture, frozen old memory after new publication, validated/stored assessment and separate coverage withholding')

    saved = ARTIFACT.read_bytes()
    ARTIFACT.write_text('damaged cache')
    with patch.dict(os.environ, {'EDITORIAL_MEMORY_PATH': '/proc/editorial-memory/EditorialMemory.md'}):
        assert not m.process_editorial_memory()
        with connect() as db:
            assert m.memory_status(db)['artifact_error'] == 'Artifact repair pending'
    assert ARTIFACT.read_text() == 'damaged cache'
    assert not m.process_editorial_memory()
    assert ARTIFACT.read_bytes() == saved
    ARTIFACT.unlink()
    assert not m.process_editorial_memory()
    assert ARTIFACT.read_bytes() == saved
    with connect() as db:
        assert m.memory_status(db)['artifact_error'] is None
        assert not list(ARTIFACT.parent.glob('.EditorialMemory-*'))
        checkpoint = {'schema': schema, 'prefix': os.environ['SMOKE_VOLUME_PREFIX'],
            'context': context(), 'assessment': assessed, 'frozen_memory': frozen_memory,
            'artifact_sha256': hashlib.sha256(saved).hexdigest(),
            'events': db.execute('SELECT count(*) AS n FROM newsletter_feedback_events').fetchone()['n'],
            'versions': db.execute('SELECT count(*) AS n FROM newsletter_editorial_memory_versions').fetchone()['n'],
            'http_requests': len(provider.calls)}
    STATE.write_text(json.dumps(checkpoint, ensure_ascii=False, indent=2, default=str))
    emit('PASS missing/corrupt artifact repair, real filesystem failure, DB authority; checkpoint saved for service recreation')


def verify():
    checkpoint = json.loads(STATE.read_text())
    assert checkpoint['prefix'] == os.environ['SMOKE_VOLUME_PREFIX']
    os.environ['PGOPTIONS'] = '-c search_path=' + checkpoint['schema']
    initialize()
    assert context() == checkpoint['context']
    assert hashlib.sha256(ARTIFACT.read_bytes()).hexdigest() == checkpoint['artifact_sha256']
    with connect() as db:
        assert m.memory_context(db, version_id=checkpoint['frozen_memory']['version_id']) == checkpoint['frozen_memory']
        row = db.execute('SELECT * FROM newsletter_assessments WHERE id=%s',
                         (checkpoint['assessment']['id'],)).fetchone()
        assert json.loads(json.dumps(row, default=str)) == checkpoint['assessment']
        assert db.execute('SELECT count(*) AS n FROM newsletter_feedback_events').fetchone()['n'] == checkpoint['events']
        assert db.execute('SELECT count(*) AS n FROM newsletter_editorial_memory_versions').fetchone()['n'] == checkpoint['versions']
    # No provider is listening in this phase: idle verifies no replay/network need.
    assert not m.process_editorial_memory()
    emit(f"PASS persistence: {checkpoint['events']} events, {checkpoint['versions']} versions, exact artifact SHA256, full assessment and historical frozen memory; {checkpoint['http_requests']} retained HTTP requests")


def handler_environment():
    os.environ.update(APP_TOKEN='smoke-token', EPINEWS_TELEGRAM_FEEDBACK_TOKEN='smoke-telegram-voting',
        EPINEWS_TELEGRAM_CHAT_ID='-5042654924', GHOST_API_URL='http://ghost:2368',
        GHOST_PUBLIC_URL='http://localhost:19080', EPINEWS_REQUIRE_AUTH='true',
        EDITORIAL_MEMORY_PATH=str(HANDLERS_ARTIFACT),
        GHOST_ADMIN_API_KEY=json.loads(HANDLERS_KEY.read_text())['key'])


def handlers_setup():
    import httpx
    import check_telegram_feedback_real as h

    assert not HANDLERS_STATE.exists(), 'retain existing handler fixtures; never reset'
    state = {}
    with patch.object(h, 'STATE', ROOT / 'handlers-setup.json'), \
            patch.object(h, 'KEY_FILE', HANDLERS_KEY), httpx.Client(
                base_url=h.BASE, headers={'Origin': h.ORIGIN}, timeout=90) as owner:
        setup = h.native(owner, state, 'GET', '/ghost/api/admin/authentication/setup/')
        if not HANDLERS_OWNER.exists():
            assert not setup['setup'][0]['status'], 'never replace retained owner credentials'
            with HANDLERS_OWNER.open('x') as file:
                os.fchmod(file.fileno(), 0o600)
                file.write(json.dumps({'username': 'owner@example.test', 'password': secrets.token_urlsafe(36)}))
        credentials = json.loads(HANDLERS_OWNER.read_text())
        if not setup['setup'][0]['status']:
            h.native(owner, state, 'POST', '/ghost/api/admin/authentication/setup/', 201,
                json={'setup': [{'name': 'Memory smoke owner', 'email': credentials['username'],
                    'password': credentials['password'], 'blogTitle': 'رادار صحة'}]})
        h.native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
            json=credentials)
        h.integration_key(owner, state)
    emit('PASS smoke Ghost owner/session and protected dedicated integration cache; no retained credentials changed')


def handlers(provider=None):
    import httpx
    import check_draft_actions_real as d
    import check_telegram_feedback_real as h

    assert not os.getenv('PGOPTIONS'), 'handlers use public schema shared with running backend'
    handler_environment()
    state = json.loads(HANDLERS_STATE.read_text()) if HANDLERS_STATE.exists() else {}
    # Existing helper's no_put intercepts ALL HTTP POSTs, assuming TestClient.
    # These are real HTTP clients: native/SQL snapshots below detect mutation.
    with patch.object(h, 'STATE', HANDLERS_STATE), patch.object(d, 'no_put', nullcontext), httpx.Client(
            base_url=h.BASE, headers={'Origin': h.ORIGIN}, timeout=180) as owner, \
            httpx.Client(base_url=h.BASE, headers={'Authorization': 'Bearer smoke-token'}, timeout=180) as staff, \
            httpx.Client(base_url=h.BASE, headers={'Authorization': 'Bearer ' + h.TOKEN}, timeout=180) as bot:
        h.native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
            json=json.loads(HANDLERS_OWNER.read_text()))
        users = h.native(owner, state, 'GET', '/ghost/api/admin/users/?limit=all')['users']
        state['owner_id'] = next(u['id'] for u in users if u['email'] == 'owner@example.test')
        if provider is not None:
            assert not state.get('verified'), 'use handlers-verify; never repeat accepted actions'
            if state.get('results'):
                assert set(state['results']) == set(d.ACTIONS), 'retain partial actions for inspection'
                before_posts, before_sql = d.snapshots(owner, state), d.sql_snapshot(state)
                d.replay(staff, bot, state)
                d.no_recreation(state)
                d.read_contract(staff, bot, state)
                for name in ('unmanaged', 'page'):
                    for label in ('like', 'ignore'):
                        h.checked(staff.post(d.route(state, name), json=d.staff_body(state, label)), 404)
                        h.checked(bot.post(d.route(state, name, 'telegram'), json=h.payload(label)), 404)
                assert d.snapshots(owner, state) == before_posts and d.sql_snapshot(state) == before_sql
                d.page_reconciliation(owner, staff, state, create='page_event_id' not in state)
                state['verified'] = True
                h.save(state)
            else:
                d.verify(owner, staff, bot, state)
            before = d.sql_snapshot(state)
            drain()
            supplied = [e for call in provider.memory_calls() for e in call['evidence']]
            with connect() as db:
                active = db.execute('''SELECT id FROM (SELECT DISTINCT ON (story_id) id,label
                    FROM newsletter_feedback_events ORDER BY story_id,id DESC) latest
                    WHERE label IN ('like','ignore') ORDER BY id''').fetchall()
            assert [e['event_id'] for e in supplied] == [r['id'] for r in active]
            assert len(supplied) == 7, 'six accepted actions plus uncertain Page evidence'
            for name, result in state['results'].items():
                evidence, = [e for e in supplied if e['event_id'] == result['event_id']]
                assert evidence['label'] == d.ACTIONS[name]
                assert evidence['snapshot']['body'] == 'SYNTHETIC immutable backend snapshot.'
                if name.startswith('telegram_'):
                    assert evidence['telegram_user_id'] == state['callbacks'][name]['telegram_user_id']
                    assert evidence['ghost_staff_id'] is None
                else:
                    assert evidence['ghost_staff_id'] == state['owner_id']
                assert f"{result['event_id']}:{d.ACTIONS[name]}:" in context()['content']
            assert d.sql_snapshot(state) == before, 'memory changed delivery/action/evidence snapshots'
            assert HANDLERS_ARTIFACT.read_text() == context()['content']
            from typesafe_sdk import TypeSafeClient
            original = TypeSafeClient
            with connect() as db:
                target = story(db, 'handler-memory assessment target')
                frozen = a.freeze_assessment(db, target['id'], request_id=uuid4())
            with patch('typesafe_sdk.TypeSafeClient',
                       side_effect=lambda **kw: original(**{**kw, 'base_url': provider.url})):
                assert a.process_assessment()
            captured, = [c['body'] for c in provider.calls if 'questions' in c['body']]
            assert captured['state']['context']['preferences']['memory'] == context()
            with connect() as db:
                assessed = db.execute('SELECT * FROM newsletter_assessments WHERE id=%s', (frozen['id'],)).fetchone()
                assert assessed['status'] == 'complete', assessed['error']
                assert a.assessment_status(db, target['id'])['coverage_withheld']
            d.persistence(owner, staff, bot, state, 'persistence-save')
            state['memory_checkpoint'] = {'context': context(), 'assessment': assessed,
                'artifact_sha256': hashlib.sha256(HANDLERS_ARTIFACT.read_bytes()).hexdigest(),
                'http_requests': len(provider.calls)}
            # Normalize DB UUID/datetime types for exact cross-process comparisons.
            state = json.loads(json.dumps(state, default=str))
            h.save(state)
            emit('PASS real HTTP staff + Telegram + native Ghost bridge: six publish/delete actions, edits/mappings/delivery preserved, replay/conflicts/deleted-identity refusal; seven active events captured by memory HTTP and exact memory supplied to real Jev SDK HTTP')
        else:
            checkpoint = state['memory_checkpoint']
            # Ghost caches related membership tiers; recreation refreshes their
            # clocks independently of posts. Preserve the raw checkpoint on disk.
            original_snapshots = d.snapshots

            def without_tier_clocks(posts):
                for post in posts.values():
                    if post is not None:
                        for tier in post.get('tiers', []):
                            tier.pop('updated_at', None)
                return posts

            comparison = json.loads(json.dumps(state))
            without_tier_clocks(comparison['checkpoint']['posts'])
            with patch.object(d, 'snapshots', side_effect=lambda *args:
                              without_tier_clocks(original_snapshots(*args))), \
                    patch.object(h, 'save', lambda _: None):
                d.persistence(owner, staff, bot, comparison, 'persistence-check')
            assert context() == checkpoint['context']
            assert hashlib.sha256(HANDLERS_ARTIFACT.read_bytes()).hexdigest() == checkpoint['artifact_sha256']
            with connect() as db:
                assessed = db.execute('SELECT * FROM newsletter_assessments WHERE id=%s',
                    (checkpoint['assessment']['id'],)).fetchone()
                assert json.loads(json.dumps(assessed, default=str)) == checkpoint['assessment']
            assert not m.process_editorial_memory()
            emit('PASS handler persistence: native posts/deletion (excluding related author/tier clocks), mappings/delivery/actions/replays, memory DB/file and full frozen assessment after recreation')


def endpoints():
    import httpx

    expected = json.loads(HANDLERS_STATE.read_text())['memory_checkpoint']['context']
    path = '/api/preferences/editorial-memory'
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        for base in ('http://backend:8000', 'http://ui:8080'):
            assert client.get(base + '/health').json()['status'] == 'ok'
            for token in ('', 'wrong', 'smoke-telegram-voting'):
                headers = {'Authorization': 'Bearer ' + token} if token else {}
                assert client.get(base + path, headers=headers).status_code == 401
                assert client.post(base + path + '/rebuild', headers=headers).status_code == 401
            response = client.get(base + path, headers={'Authorization': 'Bearer smoke-token'})
            assert response.status_code == 200
            assert response.headers['cache-control'] == 'private, no-store'
            payload = response.json()
            assert payload['memory'] == expected and payload['character_count'] == len(expected['content'])
            assert payload['max_characters'] == 2200 and not payload['pending']
    emit('PASS backend/UI health; operator memory exact provenance/count/no-store; anonymous/wrong/scoped Telegram credentials denied GET and rebuild without mutation')


if __name__ == '__main__':
    assert not sys.flags.optimize, 'assertions must be enabled'
    prefix = os.getenv('SMOKE_VOLUME_PREFIX', '')
    database = urlsplit(os.environ.get('DATABASE_URL', ''))
    assert prefix.startswith('epinews-smoke-') and database.hostname == 'database' and database.path == '/epinews', 'smoke-only check'
    ROOT.mkdir(parents=True, exist_ok=True)
    os.environ['EDITORIAL_MEMORY_PATH'] = str(ARTIFACT)
    if sys.argv[1] == 'tick':
        m.process_editorial_memory()
    elif sys.argv[1] == 'verify':
        verify()
    elif sys.argv[1] == 'ownership':
        assert os.getuid() == 10001 and ARTIFACT.parent.stat().st_uid == 10001
        assert not ARTIFACT.exists(), 'use a fresh probe volume'
        ARTIFACT.write_text('fresh-volume ownership probe')
        assert ARTIFACT.read_text() == 'fresh-volume ownership probe'
        emit('PASS fresh memory volume owned/writable by app UID10001 without chown or root execution')
    elif sys.argv[1] == 'handlers-setup':
        handlers_setup()
    elif sys.argv[1] == 'serve':
        handler_environment()
        os.execvp('uvicorn', ['uvicorn', 'newsletter.app:app', '--host', '0.0.0.0', '--port', '8000'])
    elif sys.argv[1] == 'handlers-verify':
        handlers()
    elif sys.argv[1] == 'endpoints':
        endpoints()
    elif sys.argv[1] == 'ingestion':
        result = subprocess.run([sys.executable, str(Path(__file__).with_name('smoke.py'))],
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        evidence = ROOT / ('ingestion-' + uuid4().hex + '.log')
        evidence.write_text(result.stdout)
        print(result.stdout, end='', flush=True)
        assert result.returncode == 0, f'canonical smoke.py failed; retained {evidence}'
        emit('PASS canonical synthetic ingestion smoke.py; full output retained in ' + evidence.name)
    elif sys.argv[1] in ('run', 'handlers'):
        if sys.argv[1] == 'handlers':
            CAPTURES = ROOT / 'handlers-requests.jsonl'
        provider = Provider()
        os.environ.update(LLM_BASE_URL=provider.url + '/v1', LLM_API_KEY='synthetic-memory-key',
                          LLM_MODEL='synthetic-editorial-memory', TYPESAFE_API_KEY='synthetic-jev-key',
                          ASSESSMENT_ENABLED='true', GHOST_PUBLISHING_ENABLED='false')
        try:
            if sys.argv[1] == 'run':
                run(provider)
            else:
                handlers(provider)
        finally:
            provider.release.set()
            provider.server.shutdown()
    else:
        raise SystemExit('unknown check mode')
