"""Dedicated epinews-smoke only; workers held, /checks and smoke state mounted.

  python /checks/check_weekly_timeout_real.py run
  python /checks/check_weekly_timeout_real.py verify  # after service recreation

Requires real PostgreSQL/Ghost; only the model endpoint is synthetic/local.
Run takes at least 95 seconds. Verify performs reads only, without initialization.
"""

import hashlib
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import httpx
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from newsletter import digest
from newsletter.db import connect, initialize
from newsletter.services import ServiceError
from check_digest_revision import ISSUED, REAL_REQUEST, edit, issue_row, post, seed
from ghost_smoke import STATE as INTEGRATION_STATE, setup

STATE = Path('/home/epinews/weekly-timeout-smoke.json')


def fingerprints():
    with connect() as db:
        tables = db.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema() ORDER BY tablename").fetchall()
        return {table['tablename']: hashlib.sha256(json.dumps(db.execute(sql.SQL(
            'SELECT to_jsonb(t) AS row FROM {} t ORDER BY to_jsonb(t)::text'
        ).format(sql.Identifier(table['tablename']))).fetchall(), sort_keys=True).encode()).hexdigest()
            for table in tables}


def ghost_content(issue_id):
    current = post(issue_id)
    return {key: current[key] for key in ('id', 'title', 'html', 'lexical', 'slug', 'status',
                                         'url', 'published_at', 'updated_at')}


def unique_issue(row):
    with httpx.Client(timeout=30) as client:
        found = REAL_REQUEST(client, 'GET', '', params={'filter': 'tag:newsroom-' + str(row['integration_id']),
            'formats': 'html', 'include': 'tags', 'limit': 'all'})
    assert len(found) == 1 and found[0]['id'] == row['ghost_id'], 'Duplicate or missing issue'


def run():
    schema = 'weekly_timeout_' + uuid4().hex
    with connect() as db:
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + schema)
    initialize()
    ids, ghost_ids = seed()
    edit(ghost_ids[0], status='published', title='Weekly timeout fixture', html='<p>Saved public-health news.</p>')
    calls = []

    class Model(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Never log model request headers or prompt contents.

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            stories = json.loads(payload['messages'][-1]['content'])['stories']
            calls.append([story['id'] for story in stories])
            assert self.path == '/v1/chat/completions' and calls[-1] == [ids[0]]
            status = 503 if len(calls) == 1 else 200
            if status == 200:
                time.sleep(95)
            content = {'intro': 'Weekly public-health news.', 'top_story_ids': [stories[0]['id']],
                       'outbreaks': [], 'number': None, 'study': None}
            body = json.dumps({'choices': [{'message': {'content': json.dumps(content)}}]}).encode()
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Model)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with patch.dict(os.environ, LLM_BASE_URL=f'http://127.0.0.1:{server.server_port}/v1',
                        LLM_API_KEY='synthetic-local-only', LLM_MODEL='weekly-timeout-fixture'), \
                patch.object(digest.surveillance, 'prepare', return_value={'rows': []}):
            try:
                digest.build_digest(ISSUED)
            except ServiceError:
                pass
            else:
                raise AssertionError('Initial HTTP 503 must fail')
            failed = issue_row()
            assert failed['status'] == 'failed' and failed['attempts'] == 1 and not failed['ghost_id']
            assert 'HTTPStatusError' in failed['error'] and '503' in failed['error']
            assert failed['html'] is None and failed['selection_inputs']['stories'][0]['id'] == ids[0]
            assert calls == [[ids[0]]], 'No automatic provider retry allowed'
            started = time.monotonic()
            with patch.object(digest, 'stories_for', side_effect=AssertionError('Retry must reuse frozen selection')):
                delivered = digest.build_digest(ISSUED)
            elapsed = time.monotonic() - started
            assert elapsed > 90 and delivered['status'] == 'delivered' and delivered['attempts'] == 2
            assert delivered['integration_id'] == failed['integration_id']
            assert delivered['selection_inputs'] == failed['selection_inputs'] and calls == [[ids[0]], [ids[0]]]
            assert post(delivered['ghost_id'])['status'] == 'draft'
            unique_issue(delivered)
            with patch.object(digest, 'generate_digest', side_effect=AssertionError('Replay must not generate')):
                replay = digest.build_digest(ISSUED)
            assert replay['ghost_id'] == delivered['ghost_id'] and replay['attempts'] == 2
            assert replay['integration_id'] == delivered['integration_id']
            assert replay['selection_inputs'] == delivered['selection_inputs'] and len(calls) == 2
            unique_issue(replay)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    state = {'schema': schema, 'issue_id': replay['ghost_id'], 'identity': str(replay['integration_id']),
             'inputs': replay['selection_inputs'], 'tables': fingerprints(), 'ghost': ghost_content(replay['ghost_id'])}
    os.umask(0o077)
    STATE.write_text(json.dumps(state))
    print(f'PASS: HTTP 503 persisted; frozen retry completed in {elapsed:.1f}s; two model requests; one real Ghost draft; replay stable', flush=True)


def verify():
    state = json.loads(STATE.read_text())
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + state['schema'])
    assert fingerprints() == state['tables'], 'PostgreSQL rows changed across recreation'
    row = issue_row()
    assert row['ghost_id'] == state['issue_id'] and str(row['integration_id']) == state['identity']
    assert row['selection_inputs'] == state['inputs'] and row['status'] == 'delivered' and row['attempts'] == 2
    assert ghost_content(state['issue_id']) == state['ghost'], 'Ghost content changed across recreation'
    unique_issue(row)
    print('PASS: read-only recreation verification; all schema rows and Ghost issue content exact; one draft', flush=True)


if __name__ == '__main__':
    mode = sys.argv[1]
    assert mode in ('run', 'verify')
    connection = conninfo_to_dict(os.environ['DATABASE_URL'])
    assert connection['host'] == 'database' and connection['dbname'] == connection['user'] == 'epinews'
    assert os.environ.get('APP_TOKEN') == 'smoke-token'
    assert os.environ['GHOST_PUBLIC_URL'] == 'http://localhost:19080'
    assert os.environ['GHOST_API_URL'] == 'http://ghost:2368'
    if INTEGRATION_STATE.exists():
        integration = json.loads(INTEGRATION_STATE.read_text())
    else:
        assert mode == 'run', 'Retained integration state required for read-only verify'
        integration = setup()
    os.environ.update(GHOST_PUBLISHING_ENABLED='true', GHOST_ADMIN_API_KEY=integration['key'],
        EPINEWS_GHOST_ONLY='true', EPINEWS_REQUIRE_APPROVAL='true', NEWSLETTER_EPI_WEEK='mmwr',
        NEWSLETTER_WEEKDAY='', IMAGE_MODEL='', TYPESAFE_ENABLED='false')
    {'run': run, 'verify': verify}[mode]()
