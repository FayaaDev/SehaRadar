"""Real Ghost weekly-editor acceptance; run only in the isolated epinews-smoke backend.

Modes: prepare (fresh public fixture for browser), check (after browser takeover),
snapshot / verify (exact recreation persistence), run (isolated-schema fault cases).
State contains fixture identities/fingerprints, never credentials. Worker stays held.
"""

import hashlib
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from newsletter import digest, publication
from newsletter.db import connect, initialize
from newsletter.services import ServiceError
from check_digest_revision import edit, post, seed, snapshots
from fixture import PNG
from ghost_smoke import STATE as KEY_STATE

STATE = Path('/home/epinews/weekly-editor-real.json')
ISSUED = date(2026, 11, 8)
TABLE = '<table><thead><tr><th>المرض</th><th>المكان</th><th>الحالات</th></tr></thead><tbody><tr><td>مثال اصطناعي</td><td>مدينة الاختبار</td><td>12</td></tr></tbody></table>'
TITLES = ['توسيع الرصد الوبائي في عينة اختبار', 'برنامج تطعيم تجريبي في مدينة الاختبار', 'دراسة اصطناعية لتحسين متابعة العدوى']


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def save(state):
    STATE.write_text(canonical(state))


def fixture(schema):
    initialize()
    with connect() as db:
        assert db.execute('SELECT count(*) AS n FROM newsletter_stories').fetchone()['n'] == 0
        assert db.execute('SELECT count(*) AS n FROM newsletter_digests').fetchone()['n'] == 0
    ids, ghost_ids = seed()
    with connect() as db:
        for index, story_id in enumerate(ids):
            db.execute("UPDATE newsletter_jobs SET source_published_at=%s,image_policy='source-first-v1' WHERE id=(SELECT job_id FROM newsletter_stories WHERE id=%s)",
                       (date(2026, 11, index + 1), story_id))
    with httpx.Client(timeout=30) as client:
        image = publication.upload_image(client, {'generated_image': PNG, 'image_mime': 'image/png', 'integration_id': uuid4()})
    texts = []
    for index, ghost_id in enumerate(ghost_ids):
        paragraphs = [f'هذا نص عربي اصطناعي كامل للخبر رقم {index + 1}، مخصص لاختبار تحرير النشرة ولا يمثل واقعة صحية حقيقية.',
                      f'تتضمن الفقرة الختامية للخبر رقم {index + 1} تفاصيل محفوظة يجب ألا تضيع عند تحويل المحرر.']
        texts.extend(paragraphs)
        edit(ghost_id, status='published', title=TITLES[index],
             html=''.join('<p>' + text + '</p>' for text in paragraphs),
             feature_image=image, feature_image_alt=f'صورة اختبار اصطناعية {index + 1}',
             feature_image_caption='صورة اصطناعية لاختبار النشرة')
    row = digest.build_digest(ISSUED)
    assert row['status'] == 'delivered' and row['story_count'] == 3, row.get('error')
    current = post(row['ghost_id'])
    assert 'الأسبوع الوبائي 44' in current['html']
    # Exercise a real operator-saved table without any provider request.
    document = json.loads(current['lexical'])
    assert len(document['root']['children']) == 1
    document['root']['children'][0]['html'] += '<h2>رصد الأوبئة — بيانات اصطناعية</h2>' + TABLE
    current = edit(row['ghost_id'], lexical=json.dumps(document, ensure_ascii=False))
    state = {'schema': schema, 'issue_id': row['ghost_id'], 'article_ids': ghost_ids,
             'story_ids': ids, 'texts': texts, 'image': image,
             'original_html': current['html'], 'original_snapshots': snapshots(),
             'original_articles': [post(item) for item in ghost_ids]}
    return state


def prepare():
    assert not STATE.exists(), 'Retained weekly-editor evidence exists; do not overwrite it'
    state = fixture('public')
    save(state)
    print('PREPARED: ' + canonical({key: state[key] for key in ('schema', 'issue_id', 'article_ids', 'story_ids')}), flush=True)
    print('State: ' + str(STATE) + '; automatic draft ready for browser takeover; no provider used', flush=True)


def load():
    state = json.loads(STATE.read_text())
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + state['schema'])
    return state


def check_state(state, *, original=True):
    from newsletter import weekly_editor
    current = post(state['issue_id'])
    children = json.loads(current['lexical'])['root']['children']
    assert current['status'] == 'draft'
    assert sum(node['type'] in ('heading', 'extended-heading') and node.get('tag') == 'h3' for node in children) >= 3
    assert sum(node['type'] == 'paragraph' for node in children) >= 7
    assert any(node['type'] == 'html' and TABLE in node['html'] for node in children)
    if original:
        assert weekly_editor.fingerprint(current['html']) == weekly_editor.fingerprint(state['original_html'])
    for text in state['texts'] + TITLES:
        assert text in current['html'], text
    for index in range(3):
        assert f'https://who.test/article-{index}' in current['html']
    assert state['image'] in current['html']
    assert weekly_editor.weekly_editor(state['issue_id'])['mode'] == 'manual'
    before = fingerprint(current)
    with patch.object(digest, 'stories_for', side_effect=AssertionError('Manual issue must not read article inputs')), \
            patch.object(digest, 'request', side_effect=AssertionError('Manual refresh must not read or write Ghost')):
        stable = digest.build_digest(ISSUED)
    assert stable['selection_inputs']['weekly_editor']['state'] == 'converted'
    assert fingerprint(post(state['issue_id'])) == before
    assert canonical(snapshots()) == canonical(state['original_snapshots'])
    assert [post(item) for item in state['article_ids']] == state['original_articles']
    print('PASS: native h3/paragraphs, full Arabic text/links/images/table, manual freeze and unchanged source posts/snapshots', flush=True)


def database_fingerprints(schema):
    with connect() as db:
        tables = db.execute('SELECT tablename FROM pg_tables WHERE schemaname=%s ORDER BY tablename', (schema,)).fetchall()
        return {item['tablename']: fingerprint(sorted(
            (canonical(row) for row in db.execute(sql.SQL('SELECT * FROM {}.{}').format(sql.Identifier(schema), sql.Identifier(item['tablename'])))),
        )) for item in tables}


def snapshot():
    state = load()
    check_state(state, original=False)
    state['persistence'] = {'postgres': database_fingerprints(state['schema']),
                            'ghost': [post(item) for item in [state['issue_id'], *state['article_ids']]]}
    save(state)
    print('SNAPSHOT: edited draft accepted with original content preserved; all schema PostgreSQL rows and full Ghost content/metadata saved', flush=True)


def verify():
    state = load()
    assert database_fingerprints(state['schema']) == state['persistence']['postgres']
    assert [post(item) for item in [state['issue_id'], *state['article_ids']]] == state['persistence']['ghost']
    check_state(state, original=False)
    print('PASS: edited draft accepted with original content preserved; exact PostgreSQL/Ghost recreation persistence', flush=True)


def isolated_fixture():
    schema = 'weekly_editor_' + uuid4().hex
    with connect() as db:
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + schema)
    return fixture(schema)


def run():
    from newsletter import weekly_editor
    state = isolated_fixture()
    issue_id = state['issue_id']
    counts = {'PUT': 0, 'GET': 0}
    real_request = weekly_editor.request
    lost = False

    def lose_response(client, method, path, **kwargs):
        nonlocal lost
        counts[method] += 1
        if method == 'GET' and lost:
            raise ServiceError('Injected unavailable confirmation read')
        response = real_request(client, method, path, **kwargs)
        if method == 'PUT':
            lost = True
            raise publication.GhostError('Injected lost response after real accepted conversion')
        return response

    current = post(issue_id)
    time.sleep(1.2)  # Ghost updated_at and HTTP Date have second precision.
    payload = weekly_editor.TakeoverInput(action='takeover', updated_at=current['updated_at'])
    with patch.object(weekly_editor, 'request', side_effect=lose_response):
        result = weekly_editor.weekly_editor(issue_id, payload)
    assert result['mode'] == 'uncertain' and counts['PUT'] == 1

    def read_only(client, method, path, **kwargs):
        assert method == 'GET', 'Uncertain conversion replay must never resend'
        return real_request(client, method, path, **kwargs)

    with patch.object(weekly_editor, 'request', side_effect=read_only):
        assert weekly_editor.weekly_editor(issue_id, payload)['mode'] == 'manual'
        assert weekly_editor.weekly_editor(issue_id, payload)['mode'] == 'manual'
    check_state(state)
    print('PASS: real accepted conversion with lost response/unavailable confirmation reconciles without resend', flush=True)

    conflict_state = isolated_fixture()
    issue_id = conflict_state['issue_id']
    current = post(issue_id)
    time.sleep(1.2)
    payload = weekly_editor.TakeoverInput(action='takeover', updated_at=current['updated_at'])
    statuses = []
    real_http = httpx.Client.request

    def observe(client, method, url, **kwargs):
        response = real_http(client, method, url, **kwargs)
        if method == 'PUT' and url.endswith('/posts/' + issue_id + '/'):
            statuses.append(response.status_code)
        return response

    def conflict(client, method, path, **kwargs):
        if method == 'PUT':
            changed = edit(issue_id, title='عنوان بشري متزامن محفوظ')
            assert changed['updated_at'] != kwargs['json']['posts'][0]['updated_at']
        return real_request(client, method, path, **kwargs)

    with patch.object(httpx.Client, 'request', observe), patch.object(weekly_editor, 'request', side_effect=conflict):
        result = weekly_editor.weekly_editor(issue_id, payload)
    assert statuses == [200, 409], statuses
    assert result['mode'] == 'uncertain'
    assert post(issue_id)['html'] == current['html']
    assert post(issue_id)['title'] == 'عنوان بشري متزامن محفوظ'
    with patch.object(weekly_editor, 'request', side_effect=read_only):
        assert weekly_editor.weekly_editor(issue_id, payload)['mode'] == 'uncertain'
    with patch.object(digest, 'stories_for', side_effect=AssertionError('Rejected conversion remains frozen')), \
            patch.object(digest, 'request', side_effect=AssertionError('Rejected conversion must not refresh')):
        stable = digest.build_digest(ISSUED)
    assert stable['selection_inputs']['weekly_editor']['state'] == 'rejected'
    assert canonical(snapshots()) == canonical(conflict_state['original_snapshots'])
    assert [post(item) for item in conflict_state['article_ids']] == conflict_state['original_articles']
    print('PASS: actual Ghost HTTP 409 retains human edit, freezes automatic refresh and never retries conversion', flush=True)
    print('Retained isolated fault schemas: ' + state['schema'] + ', ' + conflict_state['schema'], flush=True)


if __name__ == '__main__':
    connection = conninfo_to_dict(os.environ['DATABASE_URL'])
    assert connection['host'] == 'database' and connection['dbname'] == connection['user'] == 'epinews'
    assert os.environ.get('APP_TOKEN') == 'smoke-token'
    assert os.environ['GHOST_API_URL'] == 'http://ghost:2368'
    assert os.environ['GHOST_PUBLIC_URL'] == 'http://localhost:19080'
    os.environ.update(GHOST_PUBLISHING_ENABLED='true', GHOST_ADMIN_API_KEY=json.loads(KEY_STATE.read_text())['key'],
                      EPINEWS_GHOST_ONLY='true', EPINEWS_REQUIRE_APPROVAL='true', NEWSLETTER_EPI_WEEK='mmwr',
                      NEWSLETTER_WEEKDAY='', LLM_API_KEY='', IMAGE_MODEL='', TYPESAFE_ENABLED='false')
    {'prepare': prepare, 'check': lambda: check_state(load()), 'snapshot': snapshot, 'verify': verify, 'run': run}[sys.argv[1]]()
