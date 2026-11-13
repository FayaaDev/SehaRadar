"""Real Ghost-only regression; run in retained epinews-smoke with worker stopped.

After existing run_smoke.sh, use run_ghost_only_smoke.sh run, eligibility,
verify --restart, and privacy. Retains its own PostgreSQL schema and checkpoints;
only eligibility deletes its newly created lifecycle fixture post, never volumes.
"""
import json
import os
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from newsletter import assessment, digest, publication, worker
from newsletter.app import app
from newsletter.db import connect, initialize
from newsletter.services import ServiceError
from assessment_fixture import FixtureClient, classifier_request
from ghost_smoke import STATE as INTEGRATION_STATE, posts, row
from smoke import FIXTURE, request

STATE = Path('/home/epinews/ghost-only-smoke.json')
ISSUED = date(2026, 10, 12)


def edit(story_id, **changes):
    post = posts(story_id)[0]
    with httpx.Client(timeout=30) as client:
        return publication.request(client, 'PUT', post['id'] + '/',
            params={'source': 'html', 'formats': 'html', 'include': 'tags'},
            json={'posts': [{'updated_at': post['updated_at'], **changes}]})[0]


class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        supplied = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        inputs = json.loads(supplied['messages'][1]['content'])
        assert inputs['stories'][0]['body'] == 'رُصدت 37 حالة.\n\nتصحيح تحريري محفوظ في Ghost.'
        assert inputs['stories'][0]['headline'] == 'عنوان تحريري مصحح'
        story_id = inputs['stories'][0]['id']
        output = {'intro': 'متابعة أخبار الصحة العامة.', 'top_story_ids': [story_id],
                  'number': {'story_id': story_id, 'figure': '37', 'caption': 'عدد الحالات المعلن.'}}
        body = json.dumps({'choices': [{'message': {'content': json.dumps(output)}}]}).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def run(state):
    assert not STATE.exists(), 'Retained state exists; use verify/privacy instead'
    with connect() as db:
        saved = db.execute("SELECT * FROM newsletter_jobs WHERE status='complete' ORDER BY id LIMIT 1").fetchone()
        assert saved, 'Run ingestion smoke first'
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(state['schema'])))
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + state['schema'])
    initialize()
    ids = []
    with connect() as db:
        source = uuid4()
        db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'Ghost-only fixture',%s)", (source, saved['source_url']))
    for completed in (False, True):
        with connect() as db:
            job_id = db.execute('''INSERT INTO newsletter_jobs
                (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,source_published_at)
                VALUES (%s,%s,%s,%s,%s,%s,'2026-10-06') RETURNING id''',
                (source, str(uuid4()), saved['source_title'], saved['source_url'], saved['captured_at'], saved['raw_content'])).fetchone()['id']
        assert worker.process_one()
        with connect() as db:
            story = db.execute('SELECT * FROM newsletter_stories WHERE job_id=%s', (job_id,)).fetchone()
            assert story and story['review_status'] == 'pending' and story['reviewed_at'] is None
            story_id = story['id']
            ids.append(story_id)
            intent = row(story_id)
            assert intent['ghost_only'] and intent['ghost_status'] == 'draft'
            atomic = db.execute("SELECT xmin::text AS tx FROM newsletter_events WHERE job_id=%s AND event IN ('generation_completed','publication_queued')", (job_id,)).fetchall()
            assert len(atomic) == 2 and atomic[0]['tx'] == atomic[1]['tx']
        if not completed:
            with patch.dict(os.environ, {'ASSESSMENT_ENABLED': 'false'}):
                assert publication.process_publication(story_id)
            assert posts(story_id) == [] and not row(story_id)['mutation_pending']
            request(FIXTURE + '/assessment/control', 'POST', {'mode': 'non_draftable'})
            with connect() as db:
                assessment.freeze_assessment(db, story_id)
            with patch('typesafe_sdk.TypeSafeClient', FixtureClient):
                assert assessment.process_assessment()
            with connect() as db:
                db.execute('UPDATE newsletter_publications SET available_at=now() WHERE story_id=%s', (story_id,))
            assert publication.process_publication(story_id)
            assert posts(story_id) == [] and row(story_id)['status'] == 'blocked'
        request(FIXTURE + '/assessment/control', 'POST', {'mode': 'supported'})
        with connect() as db:
            assessment.freeze_assessment(db, story_id, request_id=uuid4())
        with patch('typesafe_sdk.TypeSafeClient', FixtureClient):
            assert assessment.process_assessment()
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET status='pending',available_at=now() WHERE story_id=%s", (story_id,))
        assert publication.process_publication(story_id)
        post = posts(story_id)[0]
        assert post['status'] == 'draft' and post['feature_image'] is None
        tags = {tag['slug'] for tag in post['tags'] if tag['visibility'] == 'internal'}
        expected = row(story_id)['assessment_tags']
        assert set(expected) <= tags
        assert 'jev-original-snapshot-verdict-draftable' in tags
        with TestClient(app) as api:
            for path, method, payload in ((f'/api/stories/{story_id}', 'PATCH', {'headline': 'forbidden', 'body': story['body'], 'column_id': story['column_id']}),
                    (f'/api/stories/{story_id}/approve', 'POST', {'mode': 'draft'}),
                    (f'/api/stories/{story_id}/reject', 'POST', None)):
                response = api.request(method, path, json=payload, headers={'Authorization': 'Bearer smoke-token'})
                assert response.status_code == 410, (path, response.status_code)
        with connect() as db:
            assert db.execute('SELECT * FROM newsletter_stories WHERE id=%s', (story_id,)).fetchone() == story
    print('PASS: disabled/rejected Jev holds real drafts; positive reassessment delivers once; immutable snapshots and private draftability tags', flush=True)
    start, end = digest.reporting_week(ISSUED)[2:]
    with connect() as db:
        assert digest.stories_for(db, start, end) == [], 'Draft handoff is not public eligibility'
    edited = edit(ids[1], title='عنوان تحريري مصحح', status='published',
                  html='<p>رُصدت 37 حالة.</p><p>تصحيح تحريري محفوظ في Ghost.</p>')
    with connect() as db:
        candidates = digest.stories_for(db, start, end)
    assert [s['id'] for s in candidates] == [ids[1]]
    assert candidates[0]['publication_url'] == edited['url']
    assert candidates[0]['news_date'] == '2026-10-06'
    assert candidates[0]['prediction']['validates_current_ghost_content'] is False
    # Fail at the actual HTTP generation boundary after inputs have been frozen.
    with patch.dict(os.environ, {'LLM_BASE_URL': 'http://127.0.0.1:1/v1'}), \
            patch.object(digest.surveillance, 'prepare', return_value={'rows': []}):
        try:
            digest.build_digest(ISSUED)
        except ServiceError:
            pass
        else:
            raise AssertionError('Unavailable generation must fail')
    with connect() as db:
        frozen = db.execute('SELECT selection_inputs FROM newsletter_digests').fetchone()['selection_inputs']
    assert frozen['stories'] == candidates
    edit(ids[1], title='عنوان أحدث بعد التجميد', html='<p>رُصدت 88 حالة بعد التجميد.</p>')
    server = ThreadingHTTPServer(('127.0.0.1', 0), Model)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with patch.dict(os.environ, {'LLM_BASE_URL': f'http://127.0.0.1:{server.server_port}/v1'}):
            issue = digest.build_digest(ISSUED)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    assert issue['status'] == 'delivered' and issue['selection_inputs'] == frozen
    assert '37' in issue['html'] and '88' not in issue['html']
    with httpx.Client(timeout=30) as client:
        draft = publication.request(client, 'GET', issue['ghost_id'] + '/', params={'formats': 'html'})[0]
    assert draft['status'] == 'draft' and '37' in draft['html']
    refreshed = digest.build_digest(ISSUED)
    assert refreshed['status'] == 'delivered' and refreshed['ghost_id'] == issue['ghost_id']
    assert refreshed['revision'] == issue['revision'] + 1
    assert '88' in refreshed['managed_html'] and '37' not in refreshed['managed_html']
    with httpx.Client(timeout=30) as client:
        current = publication.lookup(client, refreshed)
        publication.request(client, 'PUT', current['id'] + '/', params={'formats': 'html'},
            json={'posts': [{'updated_at': current['updated_at'], 'status': 'published'}]})
    edit(ids[0], status='published', title='خبر اعتُمد لاحقًا', html='<p>النص المحرر الكامل.</p><p>الفقرة الثانية.</p>')
    late = digest.build_digest(ISSUED)
    assert late['status'] == 'delivered' and late['ghost_id'] == issue['ghost_id']
    assert late['revision'] == refreshed['revision'] + 1 and late['story_count'] == 2
    assert 'خبر اعتُمد لاحقًا' in late['managed_html'] and 'الفقرة الثانية.' in late['managed_html']
    with httpx.Client(timeout=30) as client:
        assert publication.lookup(client, late)['status'] == 'published'
    state.update(ids=ids, ghost_ids=[posts(i)[0]['id'] for i in ids], digest_id=issue['ghost_id'],
                 frozen=late['selection_inputs'], digest_revision=late['revision'], digest_status='published')
    with connect() as db:
        state['snapshots'] = [dict(r) for r in db.execute('SELECT id,headline,body,revision,review_status FROM newsletter_stories ORDER BY id')]
    os.umask(0o077)
    STATE.write_text(json.dumps(state))
    print('PASS: frozen initial retry; next revision includes newer edits; late approval updates same published weekly issue with complete text', flush=True)


def verify(state):
    initialize()
    for story_id, ghost_id in zip(state['ids'], state['ghost_ids']):
        assert not publication.process_publication(story_id)
        found = posts(story_id)
        assert len(found) == 1 and found[0]['id'] == ghost_id
    if 'deleted_story' in state:
        assert not publication.process_publication(state['deleted_story'])
        assert posts(state['deleted_story']) == [], 'Deleted editor-owned post must not be recreated'
    issue = digest.build_digest(ISSUED)
    assert issue['ghost_id'] == state['digest_id'] and issue['selection_inputs'] == state['frozen']
    assert issue['revision'] == state['digest_revision']
    with connect() as db:
        assert db.execute('SELECT id,headline,body,revision,review_status FROM newsletter_stories WHERE id=ANY(%s) ORDER BY id',
                          (state['ids'],)).fetchall() == state['snapshots']
    with httpx.Client(timeout=30) as client:
        found = publication.lookup(client, issue)
    assert found['id'] == state['digest_id'] and found['status'] == state['digest_status']
    assert digest.managed_section(found['html']) == issue['managed_html']
    print('PASS: retained PostgreSQL/MySQL/Ghost content; same article/issue IDs and published status; stable frozen revision and immutable snapshots', flush=True)


def eligibility(state):
    assert 'deleted_story' not in state, 'Lifecycle fixture already completed; use verify'
    with connect() as db:
        saved = db.execute('SELECT * FROM newsletter_jobs ORDER BY id LIMIT 1').fetchone()
        job_id = db.execute('''INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,source_published_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id''',
            (saved['source_id'], str(uuid4()), saved['source_title'], saved['source_url'],
             saved['captured_at'], saved['raw_content'], saved['source_published_at'])).fetchone()['id']
    assert worker.process_one()
    with connect() as db:
        story_id = db.execute('SELECT id FROM newsletter_stories WHERE job_id=%s', (job_id,)).fetchone()['id']
        assessment.freeze_assessment(db, story_id)
    with patch('typesafe_sdk.TypeSafeClient', FixtureClient):
        assert assessment.process_assessment()
    with patch.dict(os.environ, {'IMAGE_MODEL': 'synthetic-smoke-image',
                                'IMAGE_API_KEY': 'unusable-smoke-image-key'}):
        assert publication.process_publication(story_id)
    post = posts(story_id)[0]
    assert post['feature_image'] is None and row(story_id)['status'] == 'published'
    start, end = digest.reporting_week(ISSUED)[2:]
    def selected():
        with connect() as db:
            return [s['id'] for s in digest.stories_for(db, start, end)]
    baseline = selected()
    assert set(baseline) == set(state['ids'])
    edit(story_id, status='scheduled', published_at=(datetime.now(timezone.utc) + timedelta(days=2)).isoformat())
    assert selected() == baseline
    with patch.object(digest, 'MAX_HIGHLIGHTS', 1):
        assert selected() == baseline, 'Highlight bounds must never limit published article inclusion'
    edit(story_id, status='draft')
    edit(story_id, status='published', published_at=datetime.now(timezone.utc).isoformat())
    assert set(selected()) == {story_id, *baseline}
    edit(story_id, status='draft')
    assert selected() == baseline
    with httpx.Client(timeout=30) as client:
        base, key, origin = publication.configuration()
        deleted = client.delete(base + '/ghost/api/admin/posts/' + post['id'] + '/',
                                headers=publication.ghost_headers(key, origin))
        assert deleted.status_code == 204
    assert selected() == baseline
    with patch.dict(os.environ, {'GHOST_API_URL': 'http://127.0.0.1:1'}):
        try:
            selected()
        except ServiceError:
            pass
        else:
            raise AssertionError('Real failed Ghost read must fail closed')
    state['deleted_story'] = story_id
    STATE.write_text(json.dumps(state))
    print('PASS: real image-provider 401 delivers image-free; scheduled/published/unpublished/deleted eligibility; highlight bounds do not limit inclusion; HTTP read outage fails closed', flush=True)


def privacy(state):
    from check_public_ghost_privacy import check
    check()


if __name__ == '__main__':
    import sys
    assert os.environ.get('APP_TOKEN') == 'smoke-token'
    assert os.environ['DATABASE_URL'].endswith('@database:5432/epinews')
    mode = sys.argv[1]
    state = {'schema': 'ghost_only_' + uuid4().hex} if mode == 'run' else json.loads(STATE.read_text())
    os.environ.update(GHOST_PUBLISHING_ENABLED='true', EPINEWS_GHOST_ONLY='true',
                       EPINEWS_REQUIRE_APPROVAL='true', IMAGE_MODEL='',
                      GHOST_ADMIN_API_KEY=json.loads(INTEGRATION_STATE.read_text())['key'])
    if mode not in ('run', 'privacy'):
        os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + state['schema'])
    with patch('newsletter.screening.bounded_json', classifier_request):
        {'run': run, 'verify': verify, 'eligibility': eligibility, 'privacy': privacy}[mode](state)
