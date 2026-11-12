"""Real Ghost freshness acceptance; ONLY isolated epinews-smoke, worker held.

Run in the backend with PYTHONPATH=/app:/checks and tests mounted at /checks.
Modes: verify (once on fresh fixtures), persistence-save, persistence-check.
The main operator recreates PostgreSQL/MySQL/Ghost between persistence modes.
No initialize/lifespan, discovery, unscoped publication, or external model calls.
"""

import json
import os
import sys
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import psycopg
from psycopg.types.json import Jsonb

import ghost_smoke
from newsletter import assessment, publication, worker
from newsletter.db import connect, enqueue_assessment
from newsletter.digest import local_today
from newsletter.services import StoryInput


STATE = Path('/home/epinews/freshness-smoke.json')
TITLE = 'SYNTHETIC freshness acceptance — ليس خبراً حقيقياً'
EVIDENCE = 'SYNTHETIC saved capture. No actual health news or medical claims.'


def save(state):
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))


def row(story_id):
    with connect() as db:
        return db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s',
                          (story_id,)).fetchone()


def native(method, path='', **kwargs):
    with httpx.Client(timeout=30) as client:
        return publication.request(client, method, path, **kwargs)


def posts(story_id):
    return native('GET', params={'filter': 'tag:' + publication.identity_tag(row(story_id)),
                                'limit': 'all', 'formats': 'html,lexical', 'include': 'tags'})


def fixture(state, name, day, *, queued=False):
    """Persist synthetic evidence first; never reset a completed job for generation."""
    source = uuid4()
    url = f'https://example.invalid/freshness/{source}/{name}'
    with connect() as db, db.transaction():
        db.execute('INSERT INTO newsletter_sources(id,title,url,article_mode) VALUES (%s,%s,%s,true)',
                   (source, TITLE, url))
        db.execute('''INSERT INTO newsletter_captures(source_id,snapshot_id,captured_at,raw_content)
            VALUES (%s,%s,now(),%s)''', (source, name, EVIDENCE))
        job = db.execute('''INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,
             article_url,article_captured_at,source_published_at,status,relevance,relevance_version)
            VALUES (%s,%s,%s,%s,now(),%s,%s,now(),%s,%s,%s,%s) RETURNING id''',
            (source, name, TITLE, url, EVIDENCE, url, day, 'complete' if queued else 'pending',
             0.99 if queued else None, worker.RELEVANCE_VERSION if queued else None)).fetchone()
        item = {'source_id': str(source), 'job_id': job['id']}
        if queued:
            story = db.execute('''INSERT INTO newsletter_stories(job_id,column_id,headline,body,review_status)
                SELECT %s,id,%s,%s,'pending' FROM newsletter_columns ORDER BY id LIMIT 1 RETURNING id''',
                (job['id'], TITLE, EVIDENCE)).fetchone()
            item['story_id'] = story['id']
            db.execute('''INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
                VALUES (%s,%s,'draft',true)''', (story['id'], uuid4()))
    state['fixtures'][name] = item
    save(state)
    return item


def qualify(story_id):
    # Synthetic Jev result only; real persisted/current assessment and tag gates run.
    with connect() as db, db.transaction():
        story = db.execute('SELECT * FROM newsletter_stories WHERE id=%s', (story_id,)).fetchone()
        current = enqueue_assessment(db, story_id, story['revision'],
            model=assessment.configured_model(), rubric_version=assessment.RUBRIC_VERSION,
            source={'text': EVIDENCE}, brief={'headline': story['headline'], 'body': story['body']},
            context={'preferences': {'semantics_version': assessment.COVERAGE_VERSION, 'examples': []}})
        assert current is not None
        db.execute('''UPDATE newsletter_assessments SET status='complete',eligible=true,
            fidelity_verdict='draftable',fidelity_confidence=0.9,significance_score=3,updates_score=3,
            result=%s,completed_at=clock_timestamp() WHERE id=%s''',
            (Jsonb({'coverage_version': assessment.COVERAGE_VERSION, 'preference': assessment.NEUTRAL}),
             current['id']))
        assert assessment.assessment_status(db, story_id)['eligible']


def deliver(story_id):
    assert publication.process_publication(story_id=story_id)
    current = row(story_id)
    assert current['status'] == 'published' and current['delivered_at'] is not None
    assert not current['mutation_pending'] and current['claim_token'] is None
    values = posts(story_id)
    assert len(values) == 1 and values[0]['status'] == 'draft'
    assert values[0]['id'] == current['ghost_id']
    assert publication.acknowledged(values[0], current)
    return values[0]


def readonly_request(client, method, path, **kwargs):
    assert method == 'GET', 'Retry attempted a Ghost mutation'
    return REAL_REQUEST(client, method, path, **kwargs)


REAL_REQUEST = publication.request


def retry_delivered(story_id, *, deleted=False):
    # Challenge real retry SQL without rewriting retained completed history.
    # Only the synthetic row's retry eligibility is changed, then rolled back.
    before = row(story_id)
    remote = posts(story_id)
    with connect() as db, db.transaction(force_rollback=True):
        db.execute("UPDATE newsletter_publications SET status='pending',available_at=now() WHERE story_id=%s",
                   (story_id,))
        with patch.object(publication, 'connect', return_value=nullcontext(db)), \
                patch.object(publication, 'request', side_effect=readonly_request):
            assert publication.process_publication(story_id=story_id)
        after = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s', (story_id,)).fetchone()
        assert after['status'] == ('failed' if deleted else 'published')
        assert after['ghost_id'] == before['ghost_id']
        assert after['delivered_at'] == before['delivered_at']
        if deleted:
            assert 'missing' in after['error']
    assert row(story_id) == before and posts(story_id) == remote


def snapshot(state):
    jobs = [item['job_id'] for item in state['fixtures'].values()]
    sources = [item['source_id'] for item in state['fixtures'].values()]
    with connect() as db:
        result = {}
        for table, where, args, order in (
                ('newsletter_sources', 'id=ANY(%s::uuid[])', sources, 'id'),
                ('newsletter_captures', 'source_id=ANY(%s::uuid[])', sources, 'id'),
                ('newsletter_jobs', 'id=ANY(%s)', jobs, 'id'),
                ('newsletter_events', 'job_id=ANY(%s)', jobs, 'id'),
                ('newsletter_stories', 'job_id=ANY(%s)', jobs, 'id'),
                ('newsletter_publications', 'story_id IN (SELECT id FROM newsletter_stories WHERE job_id=ANY(%s))', jobs, 'story_id'),
                ('newsletter_assessments', 'story_id IN (SELECT id FROM newsletter_stories WHERE job_id=ANY(%s))', jobs, 'id')):
            result[table] = [r['data'] for r in db.execute(
                f'SELECT to_jsonb(t) AS data FROM {table} t WHERE {where} ORDER BY {order}', (args,)).fetchall()]
    result['ghost'] = {name: posts(item['story_id']) for name, item in state['fixtures'].items()
                       if 'story_id' in item}
    return result


def verify(state):
    today = local_today()
    dates = {'boundary': today - timedelta(days=7), 'old': today - timedelta(days=8),
             'missing': None, 'future': today + timedelta(days=1)}
    # Same first-enable barrier as startup; never backfill or reset activation.
    with connect() as db, db.transaction():
        db.execute('SELECT pg_advisory_xact_lock(710301)')
        db.execute('''UPDATE newsletter_state SET publication_activated_at=clock_timestamp()
            WHERE id=1 AND publication_activated_at IS NULL''')
        assert not db.execute("SELECT id FROM newsletter_jobs WHERE status='processing'").fetchone(), 'Worker must be held'
    for name, day in dates.items():
        item = fixture(state, name, day)
        def generate(job, columns):
            assert job['id'] == item['job_id'] and job['raw_content'] == EVIDENCE
            assert job['article_captured_at'] is not None
            return StoryInput(headline=TITLE, body=EVIDENCE, column_id=columns[0]['id'])
        with patch.object(worker, 'llm_configured', return_value=True), \
                patch.object(worker, 'generate_story', side_effect=generate) as generation, \
                patch.object(worker, 'check_relevance', return_value=(False, 0.99)) as classifier, \
                patch.object(worker, 'render_page', side_effect=AssertionError('Saved capture refetched')):
            assert worker.process_one(job_id=item['job_id'])
        with connect() as db:
            job = db.execute('SELECT * FROM newsletter_jobs WHERE id=%s', (item['job_id'],)).fetchone()
            story = db.execute('SELECT id FROM newsletter_stories WHERE job_id=%s', (item['job_id'],)).fetchone()
            events = db.execute('SELECT event,detail FROM newsletter_events WHERE job_id=%s', (item['job_id'],)).fetchall()
        assert job['attempts'] == 1 and job['raw_content'] == EVIDENCE
        assert job['claim_token'] is None and job['lease_until'] is None
        if name in ('boundary', 'missing'):
            generation.assert_called_once()
            classifier.assert_called_once()
            assert job['status'] == 'complete' and story is not None
            if name == 'missing':
                assert job['source_published_at'] == today
                continue
            item['story_id'] = story['id']
            save(state)
            assert row(story['id'])['ghost_status'] == 'draft'
            qualify(story['id'])
            deliver(story['id'])
        else:
            generation.assert_not_called()
            classifier.assert_not_called()
            assert story is None and job['status'] == ('skipped' if name == 'old' else 'failed')
            assert not any(e['event'] == 'llm_started' for e in events)
            assert any(e['detail'] == 'source_freshness' for e in events)

    for name in ('old', 'future'):
        item = fixture(state, 'queued_' + name, dates[name], queued=True)
        with patch.object(publication, 'request', side_effect=readonly_request), \
                patch.object(publication, 'check_relevance', side_effect=AssertionError('Freshness must precede classifier')):
            assert publication.process_publication(story_id=item['story_id'])
        current = row(item['story_id'])
        assert current['status'] == 'blocked' and 'Source freshness' in current['error']
        assert current['ghost_id'] is None and not current['mutation_pending']
        assert current['sent_revision'] is None and current['delivered_at'] is None
        assert not posts(item['story_id'])

    missing = fixture(state, 'queued_missing', None, queued=True)
    qualify(missing['story_id'])
    delivered = deliver(missing['story_id'])
    assert delivered['published_at'].startswith(today.isoformat())
    with connect() as db:
        assert db.execute('SELECT source_published_at FROM newsletter_jobs WHERE id=%s',
                          (missing['job_id'],)).fetchone()['source_published_at'] == today

    lost = fixture(state, 'lost_ack', today, queued=True)
    qualify(lost['story_id'])
    def lose_ack(db, current, token, post):
        assert post['status'] == 'draft' and post['id'] == posts(lost['story_id'])[0]['id']
        raise psycopg.OperationalError('SYNTHETIC lost database acknowledgement')
    with patch.object(publication, 'finish', side_effect=lose_ack) as finish:
        try:
            publication.process_publication(story_id=lost['story_id'])
        except psycopg.OperationalError:
            pass
        else:
            raise AssertionError('Lost acknowledgement was not exercised')
        finish.assert_called_once()
    uncertain = row(lost['story_id'])
    assert uncertain['mutation_pending'] and uncertain['ghost_id'] is None
    assert uncertain['delivered_at'] is None and uncertain['sent_revision'] == 1
    accepted = posts(lost['story_id'])
    assert len(accepted) == 1
    with connect() as db:
        db.execute('UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s', (dates['old'], lost['job_id']))
        # Simulate lease expiry after the failed DB ack; real recovery keeps barriers.
        db.execute("UPDATE newsletter_publications SET lease_until=now()-interval '1 second' WHERE story_id=%s",
                   (lost['story_id'],))
    with patch.object(publication, 'request', side_effect=readonly_request):
        deliver(lost['story_id'])
    assert posts(lost['story_id']) == accepted

    current = posts(state['fixtures']['boundary']['story_id'])[0]
    native('PUT', current['id'] + '/', params={'source': 'html'}, json={'posts': [{
        'updated_at': current['updated_at'], 'title': TITLE + ' — edited',
        'html': '<p>SYNTHETIC human-edited content: نص محرر محفوظ.</p>',
        'custom_excerpt': 'SYNTHETIC saved editorial excerpt'}]})
    with connect() as db:
        db.execute('UPDATE newsletter_jobs SET source_published_at=%s WHERE id=%s',
                   (dates['old'], state['fixtures']['boundary']['job_id']))
    edited = posts(state['fixtures']['boundary']['story_id'])
    assert edited[0]['title'].endswith(' — edited') and 'نص محرر محفوظ' in edited[0]['html']
    retry_delivered(state['fixtures']['boundary']['story_id'])
    assert posts(state['fixtures']['boundary']['story_id']) == edited

    # Native deletion of a delivered managed identity must not permit recreation.
    native('DELETE', accepted[0]['id'] + '/')
    assert not posts(lost['story_id'])
    retry_delivered(lost['story_id'], deleted=True)
    state['verified'] = True
    state['checkpoint'] = snapshot(state)
    save(state)
    print('PASS: saved-capture generation freshness, blocked outbox, real draft delivery, lost ack reconciliation, editor/deleted identity preservation')


def main():
    mode = sys.argv[1] if len(sys.argv) == 2 else ''
    assert mode in ('verify', 'persistence-save', 'persistence-check'), 'Specify verify, persistence-save, or persistence-check'
    assert os.getenv('SMOKE_VOLUME_PREFIX') == 'epinews-smoke-freshness-20261016', 'Use the designated isolated smoke volumes'
    os.umask(0o077)
    if mode == 'verify':
        assert not STATE.exists(), 'Fixtures already started; never reset histories. Use persistence modes after success.'
        credentials = json.loads(ghost_smoke.STATE.read_text()) if ghost_smoke.STATE.exists() else ghost_smoke.setup()
        state = {'fixtures': {}, 'verified': False}
        save(state)
    else:
        state = json.loads(STATE.read_text())
        assert state['verified'], 'Initial acceptance must succeed first'
        credentials = json.loads(ghost_smoke.STATE.read_text())
    with patch.dict(os.environ, {
            'GHOST_API_URL': 'http://ghost:2368', 'GHOST_PUBLIC_URL': 'http://localhost:19080',
            'GHOST_ADMIN_API_KEY': credentials['key'], 'GHOST_PUBLISHING_ENABLED': 'true',
            'EPINEWS_GHOST_ONLY': 'true', 'EPINEWS_REQUIRE_APPROVAL': 'true',
            'SOURCE_MAX_AGE_DAYS': '7', 'EPINEWS_TIMEZONE': 'Asia/Riyadh',
            'RELEVANCE_FILTER_URL': 'https://classifier.fixture', 'EMBEDDING_MODEL': '',
            'ASSESSMENT_ENABLED': 'true', 'TYPESAFE_MODEL': assessment.DEFAULT_MODEL,
            'IMAGE_API_KEY': '', 'LLM_API_KEY': ''}):
        assert not publication.configuration_error()
        if mode == 'verify':
            verify(state)
        else:
            assert snapshot(state) == state['checkpoint'], 'Persisted SQL/outbox/status or native Ghost content changed'
            if mode == 'persistence-check':
                retry_delivered(state['fixtures']['boundary']['story_id'])
                retry_delivered(state['fixtures']['lost_ack']['story_id'], deleted=True)
                assert snapshot(state) == state['checkpoint'], 'Retry changed retained state'
            print('PASS: ' + mode + ' — exact fixture SQL/outbox/blocked statuses and native Ghost snapshots preserved')


if __name__ == '__main__':
    main()
