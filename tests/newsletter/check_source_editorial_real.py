"""SoloeJev real worker/PostgreSQL/Ghost acceptance, isolated smoke ONLY.

Use fresh SMOKE_VOLUME_PREFIX=epinews-smoke-source-editorial-<unique> volumes.
Keep the general worker held. Build the current backend; retain the Ghost image.
Mount checks at /checks in backend and one-off commands; use the built backend
without a source mount. All evidence belongs to this fresh smoke_state.

Sequence (every Compose invocation: -p epinews-smoke -f docker-compose.yml
-f tests/newsletter/compose.smoke.yml, plus the SAME explicit runtime override):
  build backend
  up -d --no-build --wait database ghost-db backend ghost ui
  run --rm --no-deps backend python /checks/check_source_editorial_real.py setup
  # Runtime override: backend command [python, /checks/check_source_editorial_real.py, serve].
  up -d --no-deps --no-build --force-recreate --wait backend
  up --no-start --no-deps --no-build --force-recreate worker
  run --rm --no-deps backend python /checks/check_source_editorial_real.py run
  stop backend ui ghost
  up -d --no-deps --no-build --force-recreate --wait database ghost-db ghost backend ui
  up --no-start --no-deps --no-build --force-recreate worker
  run --rm --no-deps backend python /checks/check_source_editorial_real.py verify
  run --rm --no-deps worker python /checks/check_source_editorial_real.py verify
  run --rm --no-deps backend python /checks/check_source_editorial_real.py privacy
  stop

Capture and generation use real local synthetic HTTP endpoints (not real CD or
live providers); worker/render validation/generation parsing are unpatched.
Only Jev's injectable transport is synthetic; Ghost is NEVER mocked. Existing
draft-action regression helpers cover native staff/bridge/Telegram publish,
permanent delete, first-action replay, deleted identities and uncertain Pages.
No Telegram network or actual human clicks are claimed. run refuses replay;
verify is read/reconcile-only. Retain failed evidence; use fresh volumes to rerun.
"""

import hashlib
import json
import os
import secrets
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sys
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import httpx
import httpx2
from fastapi.testclient import TestClient

import check_draft_actions_real as actions
import check_telegram_feedback_real as helper
from newsletter import source_assessment as assessment, publication, worker
from newsletter.db import connect, initialize
from newsletter.digest import local_today
from newsletter.feedback import write_feedback
from test_source_assessment import payload


ROOT = Path('/home/epinews/source-editorial-real')
STATE = ROOT / 'checkpoint.json'
KEY = ROOT / 'ghost-key.json'
SETUP = ROOT / 'setup.json'
OWNER = ROOT / 'owner.json'
ACTIONS = ROOT / 'actions.json'
TITLE = 'SYNTHETIC SoloeJev — ليس خبراً حقيقياً'
SOURCE = ('SYNTHETIC saved original public-health surveillance evidence. '
          'This is an isolated transport and persistence fixture, not actual news. ') * 4
BODY = 'نص اصطناعي لا يمثل خبراً حقيقياً.\n\nفقرة اصطناعية ثانية للتحقق من مسار التحرير.'


def normalized(value):
    return json.loads(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str))


def save(path, value):
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(normalized(value), ensure_ascii=False, indent=2))
    temporary.replace(path)


def emit(message):
    print('PASS ' + message, flush=True)
    with (ROOT / 'results.log').open('a') as stream:
        stream.write('PASS ' + message + '\n')


def environment():
    os.environ.update(GHOST_ADMIN_API_KEY=json.loads(KEY.read_text())['key'],
        GHOST_API_URL='http://ghost:2368', GHOST_PUBLIC_URL=helper.ORIGIN,
        GHOST_PUBLISHING_ENABLED='true', EPINEWS_GHOST_ONLY='true',
        EPINEWS_REQUIRE_APPROVAL='true', ASSESSMENT_ENABLED='true',
        TYPESAFE_MODEL='jev-1.13.0', TYPESAFE_API_KEY='synthetic-source-jev-key',
        EPINEWS_TELEGRAM_FEEDBACK_TOKEN=helper.TOKEN,
        EPINEWS_TELEGRAM_CHAT_ID=str(helper.CHAT), IMAGE_API_KEY='',
        SOURCE_MAX_AGE_DAYS='7', EPINEWS_REQUIRE_AUTH='true')


def setup():
    assert not KEY.exists(), 'retain prior setup; use fresh volumes'
    state = json.loads(SETUP.read_text()) if SETUP.exists() else {}
    with patch.object(helper, 'STATE', SETUP), patch.object(helper, 'KEY_FILE', KEY), \
            httpx.Client(base_url=helper.BASE, headers={'Origin': helper.ORIGIN}, timeout=90) as owner:
        status = helper.native(owner, state, 'GET', '/ghost/api/admin/authentication/setup/')
        assert not status['setup'][0]['status'], 'fresh Ghost required; never change retained owner'
        if not OWNER.exists():
            with OWNER.open('x') as stream:
                json.dump({'username': 'owner@example.test', 'password': secrets.token_urlsafe(40)}, stream)
        credentials = json.loads(OWNER.read_text())
        helper.native(owner, state, 'POST', '/ghost/api/admin/authentication/setup/', 201,
            json={'setup': [{'name': 'Source editorial smoke', 'email': credentials['username'],
                'password': credentials['password'], 'blogTitle': 'رادار صحة'}]})
        helper.native(owner, state, 'POST', '/ghost/api/admin/session/', 201, json=credentials)
        helper.integration_key(owner, state)
    emit('fresh native Ghost owner, session and protected dedicated integration setup')


class Provider:
    """Synthetic renderer/generator HTTP boundary; retain every synthetic request."""
    def __init__(self):
        self.calls = []
        provider = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                provider.calls.append({'path': self.path, 'body': body})
                if self.path == '/api/v1/epinews/render':
                    assert body['mode'] == 'article'
                    value = {'title': TITLE, 'url': body['url'], 'text': SOURCE,
                        'links': [], 'source_published_at': local_today().isoformat()}
                else:
                    assert self.path == '/v1/chat/completions'
                    assert json.loads(body['messages'][1]['content'])['source_content'] == SOURCE
                    with connect() as db:
                        column = db.execute('SELECT id FROM newsletter_columns ORDER BY id LIMIT 1').fetchone()['id']
                    value = {'choices': [{'message': {'content': json.dumps(
                        {'headline': TITLE, 'body': BODY, 'column_id': column})}}]}
                data = json.dumps(value).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def count(self, path):
        return sum(call['path'] == path for call in self.calls)


def job():
    with connect() as db:
        source = uuid4()
        url = 'https://example.invalid/source-editorial/' + source.hex
        db.execute('INSERT INTO newsletter_sources(id,title,url,article_mode) VALUES (%s,%s,%s,true)',
                   (source, TITLE, url))
        row = db.execute('''INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,article_url,raw_content)
            VALUES (%s,%s,%s,%s,%s,'uncaptured listing, never assess this') RETURNING *''',
            (source, str(uuid4()), TITLE, url, url)).fetchone()
        assert row['assessment_policy'] == assessment.POLICY
        return row


def ready(job_id):
    with connect() as db:
        db.execute('UPDATE newsletter_jobs SET available_at=clock_timestamp() WHERE id=%s', (job_id,))


def evaluate(item, response):
    real_assess = assessment.assess

    def assess(row):
        assert row['job_id'] == item['job'], 'unrelated assessment became due; retain fixtures for inspection'
        return real_assess(row, transport=httpx2.MockTransport(transport))

    def transport(request):
        sent = json.loads(request.content)
        assert set(sent['questions']) == {'health', 'preference'}
        assert set(sent['state']) == {'source', 'preferences'}
        assert sent['state']['source']['text'] == SOURCE
        assert sent['state']['preferences']['examples'], 'use actual frozen vote evidence'
        with (ROOT / 'jev-requests.jsonl').open('a') as stream:
            stream.write(json.dumps({'job_id': item['job'], 'request': sent}, ensure_ascii=False) + '\n')
        return httpx2.Response(200, json=response,
            headers={'content-type': 'application/json', 'x-request-id': f'synthetic-{item["job"]}'})

    with patch.object(assessment, 'assess', side_effect=assess):
        assert assessment.process_assessment()
    with connect() as db:
        row = db.execute('SELECT * FROM newsletter_source_assessments WHERE job_id=%s', (item['job'],)).fetchone()
        assert row['id'] == item['assessment']
        return row


def native_posts():
    with httpx.Client(timeout=30) as client:
        return publication.request(client, 'GET', '', params={'limit': 'all', 'formats': 'html,lexical'})


def action_clients(stack, state):
    stack.enter_context(patch.object(helper, 'STATE', ACTIONS))
    stack.enter_context(patch.object(actions, 'TITLE', TITLE))
    owner = stack.enter_context(httpx.Client(base_url=helper.BASE,
        headers={'Origin': helper.ORIGIN}, timeout=90))
    helper.native(owner, state, 'POST', '/ghost/api/admin/session/', 201,
        json=json.loads(OWNER.read_text()))
    users = helper.native(owner, state, 'GET', '/ghost/api/admin/users/?limit=all')['users']
    state['owner_id'] = next(u['id'] for u in users if u['email'] == 'owner@example.test')
    staff = stack.enter_context(TestClient(helper.app_module.app,
        headers={'Authorization': 'Bearer smoke-token'}))
    bot = stack.enter_context(TestClient(helper.app_module.app,
        headers={'Authorization': 'Bearer ' + helper.TOKEN}))
    return owner, staff, bot


def snapshot(state):
    ids = [item['job'] for item in state['cases'].values()]
    with connect() as db:
        result = {}
        for table, where, order in (
                ('newsletter_jobs', 'id=ANY(%s)', 'id'),
                ('newsletter_source_assessments', 'job_id=ANY(%s)', 'id'),
                ('newsletter_source_assessment_attempts',
                 'assessment_id IN (SELECT id FROM newsletter_source_assessments WHERE job_id=ANY(%s))',
                 'assessment_id,attempt'),
                ('newsletter_stories', 'job_id=ANY(%s)', 'id'),
                ('newsletter_publications', 'story_id IN (SELECT id FROM newsletter_stories WHERE job_id=ANY(%s))', 'story_id'),
                ('newsletter_events', 'job_id=ANY(%s)', 'id')):
            result[table] = [row['data'] for row in db.execute(
                f'SELECT to_jsonb(t) AS data FROM {table} t WHERE {where} ORDER BY {order}', (ids,)).fetchall()]
    action_state = json.loads(ACTIONS.read_text())
    with ExitStack() as stack:
        owner, _, _ = action_clients(stack, action_state)
        result['action_sql'] = actions.sql_snapshot(action_state)
        result['ghost'] = actions.snapshots(owner, action_state)
    # Native login and Ghost's related-tier cache refresh clocks independently of posts.
    for post in result['ghost'].values():
        if post is not None:
            for author in [*post['authors'], post['primary_author']]:
                author.pop('last_seen', None)
                author.pop('updated_at', None)
            for tier in post.get('tiers', []):
                tier.pop('updated_at', None)
    return normalized(result)


def vote_provenance(state, action_state):
    with connect() as db:
        for name in actions.ACTIONS:
            item = state['cases'][name]
            bound = db.execute('SELECT * FROM newsletter_source_assessments WHERE id=%s',
                               (item['assessment'],)).fetchone()
            expected = {'model': bound['model'], 'rubric_version': assessment.POLICY,
                'policy': assessment.POLICY, 'source_assessment_id': item['assessment'],
                'input_hash': bound['input_hash'], 'preference_version': bound['preference_version'],
                'preference_input_version': bound['preference_input_version'],
                'completed_at': bound['completed_at'].isoformat(), 'preference': bound['result']['preference']}
            events = db.execute('SELECT * FROM newsletter_feedback_events WHERE story_id=%s ORDER BY id',
                                (item['story'],)).fetchall()
            assert len(events) == 2, 'initial clear plus final human action must retain frozen prediction'
            assert events[-1]['id'] == action_state['results'][name]['event_id']
            assert events[-1]['label'] == actions.ACTIONS[name]
            for event in events:
                assert event['prelabel_assessment_id'] is None, 'source prediction must not reference legacy assessment'
                assert event['prelabel_prediction'] == expected, (name, 'wrong bound pre-vote source prediction')
    emit('six final staff/Telegram/bridge human votes plus initial clears preserve exact bound '
         'source_assessment_id, policy, input hash, preference and provenance; legacy assessment ID NULL')


def run():
    assert not STATE.exists() and not ACTIONS.exists(), 'retain evidence; use verify or fresh volumes'
    initialize()
    state = {'prefix': os.environ['SMOKE_VOLUME_PREFIX'], 'cases': {}, 'verified': False}
    save(STATE, state)
    with connect() as db:
        assert db.execute('SELECT count(*) AS n FROM newsletter_jobs').fetchone()['n'] == 0, 'fresh fixtures only'
        seed = helper.AssessmentSchemaTests.story(None, db)
        write_feedback(db, seed['id'], 'like', ghost_staff_id='synthetic-preference-seed')
        assessment.activate(db)
        db.execute('UPDATE newsletter_state SET publication_activated_at=clock_timestamp() WHERE id=1')
    before_posts = native_posts()
    provider = Provider()
    try:
        os.environ.update(CHANGEDETECTION_URL=provider.url, LLM_BASE_URL=provider.url + '/v1',
                          LLM_API_KEY='synthetic-generation-key', LLM_MODEL='synthetic-source-editorial')
        cases = [(name, {'preference': 'favour' if i % 2 else 'neutral'}, 'eligible')
                 for i, name in enumerate(actions.ACTIONS)] + [
            ('exclude', {'health': 'not_public_health', 'confidence': .9}, 'excluded'),
            ('downrank', {'preference': 'downrank'}, 'withheld'),
            ('uncertain', {'confidence': .4}, 'inconclusive'),
            ('null', {'confidence': None}, 'failed')]
        for name, response, outcome in cases:
            original = job()
            item = state['cases'][name] = {'job': original['id']}
            save(STATE, state)
            generated = provider.count('/v1/chat/completions')
            with patch.object(worker, 'screen', side_effect=AssertionError('legacy classifier used')):
                assert worker.process_one(item['job'])
                assert not worker.process_one(item['job'])
            with connect() as db:
                captured = db.execute('SELECT * FROM newsletter_jobs WHERE id=%s', (item['job'],)).fetchone()
                frozen = db.execute('SELECT * FROM newsletter_source_assessments WHERE job_id=%s', (item['job'],)).fetchone()
                item['assessment'] = frozen['id']
                assert captured['raw_content'] == frozen['source']['text'] == SOURCE
                assert captured['captured_at'] and captured['article_captured_at'] and captured['attempts'] == 0
                assert frozen['source']['captured_at'] == captured['captured_at'].isoformat()
                assert not db.execute('SELECT 1 FROM newsletter_stories WHERE job_id=%s', (item['job'],)).fetchone()
            assert provider.count('/v1/chat/completions') == generated
            row = evaluate(item, payload(**response))
            assert row['status'] == ('complete' if outcome in ('eligible', 'excluded', 'withheld') else outcome)
            if outcome == 'failed':
                assert row['reason_code'] == 'missing_confidence' and row['provider_failures'] == 1
                with connect() as db:
                    attempt = db.execute('SELECT * FROM newsletter_source_assessment_attempts WHERE assessment_id=%s',
                                         (row['id'],)).fetchone()
                assert attempt['reason_code'] == 'missing_confidence'
                diagnostics = attempt['diagnostics']
                assert diagnostics['http_status'] == 200
                assert (diagnostics['assessment_id'], diagnostics['job_id'], diagnostics['attempt']) == (row['id'], item['job'], 1)
                assert diagnostics['timestamp'] and diagnostics['duration_ms'] >= 0
                assert diagnostics['configured_model'] == diagnostics['returned_model'] == 'jev-1.13.0'
                assert diagnostics['reason_code'] == 'missing_confidence'
                assert diagnostics['body_bytes'] > 0 and not diagnostics['truncated']
                assert json.loads(diagnostics['body'])['answers']['health']['confidence'] is None
            elif outcome == 'inconclusive':
                assert row['inconclusive_attempts'] == 1
                assert not assessment.process_assessment(), 'uncertainty retry must respect persisted backoff'
                with connect() as db:
                    remaining = db.execute('SELECT extract(epoch FROM available_at-clock_timestamp()) AS n '
                        'FROM newsletter_source_assessments WHERE id=%s', (row['id'],)).fetchone()['n']
                    assert 20 < remaining <= 30
                import time
                time.sleep(float(remaining) + .15)
                row = evaluate(item, payload(**response))
                assert row['inconclusive_attempts'] == row['attempts'] == 2
                assert not assessment.process_assessment()
                with connect() as db:
                    assert assessment.status(db, item['job'])['terminal_hold']
                    assert assessment.retry(db, row['id']) is None
            else:
                assert row['result']['outcome'] == outcome
                assert row['result']['preference']['choice'] == response.get('preference', 'neutral')
            ready(item['job'])
            with patch.object(worker, 'screen', side_effect=AssertionError('legacy classifier used')):
                assert worker.process_one(item['job'])
                assert not worker.process_one(item['job'])
            with connect() as db:
                stories = db.execute('SELECT * FROM newsletter_stories WHERE job_id=%s', (item['job'],)).fetchall()
                saved = db.execute('SELECT * FROM newsletter_jobs WHERE id=%s', (item['job'],)).fetchone()
                if outcome == 'eligible':
                    story, = stories
                    assert story['source_assessment_id'] == frozen['id']
                    assert saved['attempts'] == 1 and saved['status'] == 'complete'
                    assert (story['headline'], story['body']) == (TITLE, BODY)
                    item['story'] = story['id']
                else:
                    assert not stories and saved['attempts'] == 0
            assert provider.count('/v1/chat/completions') == generated + int(outcome == 'eligible')
            if outcome == 'eligible':
                assert publication.process_publication(story_id=item['story'])
                assert not publication.process_publication(story_id=item['story'])
                with connect() as db:
                    delivered = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s', (item['story'],)).fetchone()
                    assert delivered['status'] == 'published' and delivered['delivered_at'] and delivered['ghost_id']
                    assert delivered['ghost_status'] == 'draft' and not delivered['mutation_pending']
                    item['ghost'] = delivered['ghost_id']
                post, = [post for post in native_posts() if post['id'] == item['ghost']]
                assert post['status'] == 'draft' and post['title'] == TITLE
            save(STATE, state)
            emit(f'{name}: saved capture → exact two-question SDK assessment → {outcome}; '
                 + ('one parsed brief / one actual Ghost draft / exact source_assessment_id' if outcome == 'eligible'
                    else 'zero generation attempts / zero stories / zero drafts'))
        after_posts = native_posts()
        added = {p['id'] for p in after_posts} - {p['id'] for p in before_posts}
        assert added == {item['ghost'] for item in state['cases'].values() if 'ghost' in item}
        assert len(added) == provider.count('/v1/chat/completions') == 6
        save(ROOT / 'provider-requests.json', provider.calls)
    finally:
        provider.server.shutdown()
        provider.server.server_close()
        provider.thread.join()
    action_state = {'fixtures': {name: {'id': state['cases'][name]['ghost'],
        'story_id': state['cases'][name]['story']} for name in actions.ACTIONS}}
    with ExitStack() as stack:
        owner, staff, bot = action_clients(stack, action_state)
        actions.verify(owner, staff, bot, action_state)
    vote_provenance(state, action_state)
    state['snapshot'] = snapshot(state)
    state['fingerprint'] = hashlib.sha256(json.dumps(state['snapshot'], sort_keys=True).encode()).hexdigest()
    state['verified'] = True
    save(STATE, state)
    emit('six actual worker-delivered drafts exercised existing staff/Telegram/native bridge edited '
         'publish/permanent-delete/replay/first-action/deleted-identity/uncertain-Page regression suite')
    emit('checkpoint saved: full source assessments, attempts, diagnostics, job holds, exact story bindings, '
         'votes/actions/delivery identities and native Ghost content; SHA256 ' + state['fingerprint'])


def verify():
    state = json.loads(STATE.read_text())
    assert state['verified'] and state['prefix'] == os.environ['SMOKE_VOLUME_PREFIX']
    initialize()
    before = snapshot(state)
    assert before == state['snapshot'], 'durable SQL or native Ghost fingerprint changed'
    action_state = json.loads(ACTIONS.read_text())
    vote_provenance(state, action_state)
    with ExitStack() as stack:
        owner, staff, bot = action_clients(stack, action_state)
        actions.replay(staff, bot, action_state)
        actions.no_recreation(action_state)
        actions.read_contract(staff, bot, action_state)
        actions.page_reconciliation(owner, staff, action_state)
    with connect() as db:
        for item in state['cases'].values():
            if 'story' in item:
                assert db.execute('SELECT source_assessment_id FROM newsletter_stories WHERE id=%s',
                    (item['story'],)).fetchone()['source_assessment_id'] == item['assessment']
            else:
                assert db.execute('SELECT attempts FROM newsletter_jobs WHERE id=%s', (item['job'],)).fetchone()['attempts'] == 0
        assert assessment.status(db, state['cases']['uncertain']['job'])['terminal_hold']
    assert snapshot(state) == before
    emit('recreation persistence and replay: exact SQL/source bindings/attempts/holds/votes/delivery IDs/'
         'native Ghost posts and absent deletions; SHA256 ' + state['fingerprint'])


def privacy():
    state = json.loads(STATE.read_text())
    assert state['verified'] and state['prefix'] == os.environ['SMOKE_VOLUME_PREFIX']
    records = []
    with httpx.Client(base_url=helper.BASE, timeout=60, follow_redirects=False) as client:
        for path, expected in (('/health', 200), ('/', 301), ('/news/', 200),
                               ('/weekly-newsletter/', 200), ('/ghost/', 200)):
            response = client.get(path)
            assert response.status_code == expected, (path, response.status_code)
            records.append({'path': path, 'status': response.status_code})
        for name in ('null', 'uncertain', 'staff_like'):
            item = state['cases'][name]
            path = f'/api/jobs/{item["job"]}/assessment'
            for token in ('', 'wrong', helper.TOKEN):
                response = client.get(path, headers={'Authorization': 'Bearer ' + token} if token else {})
                assert response.status_code == 401, (path, 'inspection credential isolation', response.status_code)
            response = client.get(path, headers={'Authorization': 'Bearer smoke-token'})
            assert response.status_code == 200
            inspected = response.json()
            assert inspected['id'] == item['assessment']
            assert SOURCE not in response.text
            for attempt in inspected['history']:
                assert 'body' not in attempt['diagnostics']
                assert set(attempt['diagnostics']) <= {'assessment_id', 'job_id', 'attempt',
                    'configured_model', 'returned_model', 'http_status', 'content_type', 'request_id',
                    'timestamp', 'duration_ms', 'body_bytes', 'truncated', 'reason_code', 'provider_reason_code'}
            if name == 'null':
                assert inspected['history'][0]['diagnostics']['reason_code'] == 'missing_confidence'
                assert inspected['history'][0]['diagnostics']['body_bytes'] > 0
            records.append({'path': path, 'status': 200, 'response_body_excluded': True})
        for path in ('/api/jobs', '/api/status', '/api/stories'):
            assert client.get(path).status_code == 401
            response = client.get(path, headers={'Authorization': 'Bearer smoke-token'})
            assert response.status_code == 200 and SOURCE not in response.text
        assert client.get('/ghost/api/admin/posts/').status_code == 403
        for path in ('/ghost/staff-weekly/', '/ghost/staff-data/', '/ghost/staff-preview/'):
            assert client.get(path).status_code == 410
    save(ROOT / 'privacy.json', records)
    emit('independent real HTTP health/root/news/weekly/Ghost; anonymous/wrong/Telegram inspection '
         'denied; operator inspection returns bounded metadata without provider response bodies or saved source; '
         'private Ghost posts and retired staff routes protected')


def main():
    helper.guard()
    assert os.getenv('SMOKE_VOLUME_PREFIX', '').startswith('epinews-smoke-source-editorial-')
    os.umask(0o077)
    ROOT.mkdir(exist_ok=True)
    mode = sys.argv[1] if len(sys.argv) == 2 else ''
    assert mode in ('setup', 'serve', 'run', 'verify', 'privacy')
    if mode == 'setup':
        setup()
        return
    environment()
    if mode == 'serve':
        os.execvp('uvicorn', ['uvicorn', 'newsletter.app:app', '--host', '0.0.0.0', '--port', '8000'])
    elif mode == 'run':
        run()
    elif mode == 'privacy':
        privacy()
    else:
        verify()


if __name__ == '__main__':
    main()
