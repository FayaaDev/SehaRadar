"""Real renderer/browser, PostgreSQL, Ghost uploads and synthetic image-provider HTTP.

Run in the coordinator's fresh epinews-smoke-article-images-20261018 backend
with /checks mounted and persistent /home/epinews; worker must remain held.
Modes: run, browser-prepare (publish synthetic issue), persistence-save,
persistence-check (after coordinator recreation).
Only generation and classifier/Jev answers are synthetic; capture, claim fences,
assessment persistence, publication, image generation helper and digest are real.
No services are started/stopped and no unscoped queues are processed.
"""
import hashlib
import json
import os
from datetime import timedelta
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

import ghost_smoke
from fixture import PNG
from newsletter import assessment, digest, draft_actions, publication as p, worker
from newsletter.db import connect, initialize
from newsletter.feedback import write_feedback
from test_assessment_adapter import response


STATE = Path('/home/epinews/article-images-smoke.json')
PREFIX = 'epinews-smoke-article-images-20261018'
SOURCE = 'http://11.203.0.2:8090'
FIXTURE = 'http://fixture:8090'
PARAMS = {'formats': 'html,lexical', 'include': 'tags'}
EDITORIAL = ('id', 'title', 'html', 'lexical', 'tags', 'status', 'slug',
             'published_at', 'visibility', 'custom_excerpt', 'featured')


def sql(query, args=()):
    with connect() as db:
        return db.execute(query, args).fetchall()


def counter():
    result = httpx.get(FIXTURE + '/health', timeout=10)
    result.raise_for_status()
    return result.json()['image_requests']


def row(story):
    return sql('SELECT * FROM newsletter_publications WHERE story_id=%s', (story,))[0]


def posts(story):
    with httpx.Client(timeout=30) as client:
        return p.request(client, 'GET', '', params={**PARAMS, 'limit': 'all',
                         'filter': 'tag:' + p.identity_tag(row(story))})


def native(story, **fields):
    current = posts(story)
    assert len(current) == 1
    with httpx.Client(timeout=30) as client:
        return p.request(client, 'PUT', current[0]['id'] + '/', params=PARAMS,
                         json={'posts': [{'updated_at': current[0]['updated_at'], **fields}]})[0]


def image_bytes(url):
    parsed = urlsplit(p.validate_image_url(url))
    assert (parsed.scheme, parsed.netloc) == ('http', 'localhost:19080')
    result = httpx.get('http://ui:8080' + parsed.path, timeout=30)
    assert result.status_code == 200 and result.headers['content-type'].startswith('image/png')
    return result.content


def approve_synthetic(story):
    # Same fenced synthetic evaluation used by check_jevfix_real; no Jev HTTP.
    with connect() as db:
        saved = assessment.freeze_assessment(db, story, request_id=uuid4())
        assert saved is not None
        claim = db.execute('''UPDATE newsletter_assessments SET status='processing',
            attempts=attempts+1,claim_token=%s,lease_until=now()+interval '5 minutes'
            WHERE id=%s AND status='pending' RETURNING *''', (uuid4(), saved['id'])).fetchone()
        assert claim is not None
        result = assessment.validate_assessment(response('draftable', 0.95), assessment.DEFAULT_MODEL)
        assert assessment.finish_assessment(db, claim, result)
        assert assessment.assessment_status(db, story)['eligible']


def capture(kind):
    source = uuid4()
    url = SOURCE + '/source/article-1?image=' + kind
    with connect() as db:
        db.execute('''INSERT INTO newsletter_sources(id,title,url,article_mode)
            VALUES (%s,'SYNTHETIC SMOKE SOURCE',%s,true)''', (source, url))
        job = db.execute('''INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,article_url,raw_content)
            VALUES (%s,%s,'SYNTHETIC SMOKE SOURCE',%s,%s,'') RETURNING id''',
            (source, str(uuid4()), url, url)).fetchone()['id']

    def generate(saved, columns):
        persisted = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (job,))[0]
        assert persisted['article_captured_at'] and persisted['raw_content'] == saved['raw_content']
        assert 'SYNTHETIC SMOKE SOURCE' in saved['raw_content']
        assert persisted['image_policy'] == 'source-first-v1'
        return SimpleNamespace(headline='خبر اصطناعي لاختبار صور المقالات',
            body='هذا نص عربي اصطناعي للاختبار فقط، وليس خبراً حقيقياً. SYNTHETIC SMOKE STORY\n\n'
                 'تتحقق التجربة من حفظ النص والصور ونقلها إلى المسودة دون ادعاءات طبية.',
            column_id=columns[0]['id'])

    with patch.object(worker, 'llm_configured', return_value=True), \
            patch.object(worker, 'generate_story', side_effect=generate), \
            patch.object(worker, 'relevance_configuration', return_value=('synthetic',)), \
            patch.object(worker, 'check_relevance', return_value=(False, 0.99)), \
            patch.object(worker, 'embedding_configuration', return_value=None):
        assert worker.process_one(job_id=job)
    saved = sql('SELECT * FROM newsletter_jobs WHERE id=%s', (job,))[0]
    assert saved['status'] == 'complete' and saved['attempts'] == 1
    story = sql('SELECT id FROM newsletter_stories WHERE job_id=%s', (job,))[0]['id']
    if kind in ('source', 'broken'):
        expected = PNG if kind == 'source' else b'\x89PNG\r\n\x1a\ncorrupt smoke image'
        assert bytes(saved['source_image']) == expected
        assert saved['source_image_mime'] == 'image/png'
        assert saved['source_image_url'] == SOURCE + '/' + kind + '-image.png'
    else:
        assert saved['source_image'] is None
    approve_synthetic(story)
    # Real screen saved a versioned positive answer; only its configuration is synthetic.
    with patch.object(p, 'relevance_configuration', return_value=('synthetic',)):
        assert p.process_publication(story_id=story)
    delivered = row(story)
    assert delivered['status'] == 'published' and delivered['delivered_at']
    assert delivered['ghost_status'] == 'draft' and not delivered['image_attempted']
    post = posts(story)[0]
    assert post['status'] == 'draft'
    if kind == 'source':
        assert post['feature_image'] == delivered['image_url']
        assert image_bytes(post['feature_image']) == PNG == bytes(delivered['generated_image'])
    else:
        assert not post['feature_image'] and delivered['generated_image'] is None
        if kind == 'broken':
            assert delivered['source_image_rejected'], 'Actual Ghost must reject the corrupt source PNG'
    return story


def finish_image(story):
    # Ghost updated_at is second precision. Poll without modifying its clock/barriers.
    for _ in range(15):
        p.process_published_image(story_id=story)
        if row(story)['image_completed']:
            return
        time.sleep(1)
    raise AssertionError('Image-only update did not finish within 15 polls')


def snapshot(state):
    ids = list(state['stories'].values())
    result = {}
    for table, condition, order in (
            ('newsletter_jobs', 'id IN (SELECT job_id FROM newsletter_stories WHERE id=ANY(%s))', 'id'),
            ('newsletter_stories', 'id=ANY(%s)', 'id'),
            ('newsletter_publications', 'story_id=ANY(%s)', 'story_id'),
            ('newsletter_events', 'job_id IN (SELECT job_id FROM newsletter_stories WHERE id=ANY(%s))', 'id'),
            ('newsletter_assessments', 'story_id=ANY(%s)', 'id'),
            ('newsletter_assessment_evaluations',
             'assessment_id IN (SELECT id FROM newsletter_assessments WHERE story_id=ANY(%s))', 'assessment_id,attempt'),
            ('newsletter_feedback_events', 'story_id=ANY(%s)', 'id'),
            ('newsletter_draft_actions',
             'ghost_post_id IN (SELECT ghost_id FROM newsletter_publications WHERE story_id=ANY(%s))', 'ghost_post_id')):
        result[table] = sql(f'SELECT to_jsonb(t) AS data FROM {table} t WHERE {condition} ORDER BY {order}', (ids,))
    result['digest'] = sql('SELECT to_jsonb(t) AS data FROM newsletter_digests t WHERE id=%s', (state['digest'],))
    result['ghost'] = {kind: posts(story) for kind, story in state['stories'].items()}
    issue = result['digest'][0]['data']
    with httpx.Client(timeout=30) as client:
        result['ghost_digest'] = p.request(client, 'GET', issue['ghost_id'] + '/', params=PARAMS)
    result['image_hashes'] = {kind: hashlib.sha256(image_bytes(post[0]['feature_image'])).hexdigest()
                              for kind, post in result['ghost'].items() if post and post[0]['feature_image']}
    return result


def run():
    state = {'stories': {}, 'verified': False}
    STATE.write_text(json.dumps(state))
    before = counter()
    for kind in ('source', 'missing', 'broken', 'ignored'):
        state['stories'][kind] = capture(kind)
        STATE.write_text(json.dumps(state))
        assert counter() == before, 'Draft delivery must never call the AI image provider'
    for story in state['stories'].values():
        p.process_published_image(story_id=story)
    assert counter() == before, 'Draft polling must never call the AI image provider'

    ignored = state['stories']['ignored']
    post = posts(ignored)[0]
    # Synthetic staff provenance, real ignore intent, native DELETE and durable result.
    with connect() as db:
        with db.transaction():
            event = write_feedback(db, ignored, 'ignore', ghost_staff_id='a' * 24)
            intent = draft_actions.persist_intent(db, post['id'], event['event_id'], 'delete')
        assert draft_actions.perform(db, intent, post)['status'] == 'deleted'
    assert not posts(ignored)
    assert not p.process_published_image(story_id=ignored)
    assert counter() == before

    for kind in ('source', 'missing', 'broken'):
        story = state['stories'][kind]
        edited = native(story, title='تعديل تحريري محفوظ — ' + kind,
                        custom_excerpt='SYNTHETIC SMOKE STORY — editorial excerpt', featured=True,
                        status='published')
        expected = {key: edited[key] for key in EDITORIAL}
        calls = counter()
        finish_image(story)
        current = posts(story)[0]
        assert {key: current[key] for key in EDITORIAL} == expected
        assert image_bytes(current['feature_image']) == PNG
        assert current['feature_image'] == row(story)['image_url']
        assert counter() == calls + (kind != 'source'), 'One provider request only for missing/rejected images'
        if kind != 'source':
            assert current['feature_image_caption'] == p.ILLUSTRATION_LABEL
            assert row(story)['image_attempted']
        finish_image(story)
        assert counter() == calls + (kind != 'source')
    assert counter() == before + 2

    issued = digest.epi_week(digest.local_today(), 'mmwr')[2] + timedelta(days=7)
    with patch.object(digest, 'llm_configured', return_value=False):
        issue = digest.build_digest(issued, system='mmwr')
    assert issue['status'] == 'delivered' and issue['story_count'] == 3
    selected = {item['id']: item for item in issue['selection_inputs']['stories']}
    assert set(selected) == set(state['stories'].values()) - {ignored}
    with httpx.Client(timeout=30) as client:
        weekly = p.request(client, 'GET', issue['ghost_id'] + '/', params=PARAMS)[0]
    assert weekly['status'] == 'draft'
    for kind in ('source', 'missing', 'broken'):
        story = state['stories'][kind]
        url = posts(story)[0]['feature_image']
        assert selected[story]['feature_image'] == url
        assert url in issue['managed_html'] and url in weekly['html']
    assert counter() == before + 2, 'Weekly issue must reuse individual images'
    state.update(digest=issue['id'], verified=True)
    state['checkpoint'] = snapshot(state)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    print('PASS: four real captures/drafts; source upload, corrupt rejection, ignore deletion; '
          'two post-publication AI images; editorial preservation and weekly URL reuse')


def main():
    mode = sys.argv[1] if len(sys.argv) == 2 else 'run'
    assert mode in ('run', 'browser-prepare', 'persistence-save', 'persistence-check')
    assert os.getenv('SMOKE_VOLUME_PREFIX') == PREFIX
    assert os.getenv('APP_TOKEN') == 'smoke-token'
    assert os.getenv('DATABASE_URL', '').endswith('@database:5432/epinews')
    os.umask(0o077)
    if mode == 'run':
        assert not STATE.exists(), 'Preserve existing evidence; fresh smoke state required'
        credentials = ghost_smoke.setup()
    else:
        credentials = json.loads(ghost_smoke.STATE.read_text())
    with patch.dict(os.environ, {
            'GHOST_API_URL': 'http://ghost:2368', 'GHOST_PUBLIC_URL': 'http://localhost:19080',
            'GHOST_ADMIN_API_KEY': credentials['key'], 'GHOST_PUBLISHING_ENABLED': 'true',
            'EPINEWS_GHOST_ONLY': 'true', 'EPINEWS_REQUIRE_APPROVAL': 'true',
            'ASSESSMENT_ENABLED': 'true', 'TYPESAFE_MODEL': assessment.DEFAULT_MODEL,
            'IMAGE_BASE_URL': FIXTURE + '/v1', 'IMAGE_API_KEY': 'smoke-image-key',
            'IMAGE_MODEL': 'synthetic-smoke-image', 'IMAGE_OUTPUT_FORMAT': '',
            'CHANGEDETECTION_URL': 'http://changedetection:5000',
            'CHANGEDETECTION_API_KEY': 'smoke-cd-key', 'LLM_API_KEY': ''}):
        assert not p.configuration_error()
        initialize()
        if mode == 'run':
            run()
        else:
            state = json.loads(STATE.read_text())
            assert state['verified']
            if mode == 'browser-prepare':
                issue = sql('SELECT ghost_id FROM newsletter_digests WHERE id=%s', (state['digest'],))[0]
                with httpx.Client(timeout=30) as client:
                    post = p.request(client, 'GET', issue['ghost_id'] + '/', params=PARAMS)[0]
                    assert post['status'] == 'draft'
                    p.request(client, 'PUT', post['id'] + '/', json={'posts': [{
                        'updated_at': post['updated_at'], 'status': 'published'}]})
                state['checkpoint'] = snapshot(state)
                STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
                print(json.dumps({'articles': [posts(state['stories'][kind])[0]['url']
                    for kind in ('source', 'missing', 'broken')],
                    'weekly': state['checkpoint']['ghost_digest'][0]['url']}, ensure_ascii=False))
                return
            before = counter()
            assert snapshot(state) == state['checkpoint'], 'SQL, Ghost, digest inputs or image bytes changed'
            if mode == 'persistence-check':
                for story in state['stories'].values():
                    assert not worker.process_one(job_id=sql(
                        'SELECT job_id FROM newsletter_stories WHERE id=%s', (story,))[0]['job_id'])
                    assert not p.process_publication(story_id=story)
                    assert not p.process_published_image(story_id=story)
                assert snapshot(state) == state['checkpoint']
            assert counter() == before, 'Persistence/replay must not generate images'
            print('PASS: ' + mode + ' — exact SQL, Ghost, PNG hashes and weekly inputs preserved')


if __name__ == '__main__':
    main()
