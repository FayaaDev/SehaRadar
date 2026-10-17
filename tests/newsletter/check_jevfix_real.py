"""Scoped JevFix acceptance in isolated smoke, worker held; synthetic Jev only.

Run verify, persistence-save, then persistence-check after the parent recreates
PostgreSQL/backend/held worker. Mount /checks and persistent /home/epinews.
Requires an initialized fresh epinews-smoke-jevfix-* stack and Ghost smoke setup.
No discovery, unscoped assessment/publication processing, or live model calls.
"""
import json
import os
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4

import httpx

import ghost_smoke
from newsletter import assessment as a, publication as p, worker
from newsletter.db import activate_assessments, connect, initialize
from newsletter.digest import local_today
from test_assessment_adapter import response


STATE = Path('/home/epinews/jevfix-smoke.json')
TITLE = 'SYNTHETIC Jev uncertainty acceptance — ليس خبراً حقيقياً'
EVIDENCE = 'SYNTHETIC saved evidence; no actual health news or medical claims.'
REAL_REQUEST = p.request


def native_posts():
    with httpx.Client(timeout=30) as client:
        return p.request(client, 'GET', '', params={'limit': 'all', 'formats': 'html,lexical', 'include': 'tags'})


def readonly(client, method, *args, **kwargs):
    assert method == 'GET', 'Held uncertainty attempted a Ghost mutation'
    return REAL_REQUEST(client, method, *args, **kwargs)


def fixture():
    with connect() as db, db.transaction():
        activate_assessments(db)
        source = uuid4()
        db.execute('INSERT INTO newsletter_sources(id,title,url) VALUES (%s,%s,%s)',
                   (source, TITLE, f'https://example.invalid/jevfix/{source}'))
        job = db.execute('''INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,status,
             source_published_at,relevance,relevance_version)
            VALUES (%s,'jevfix',%s,%s,now(),%s,'complete',%s,0.99,%s) RETURNING id''',
            (source, TITLE, f'https://example.invalid/jevfix/{source}', EVIDENCE,
             local_today(), worker.RELEVANCE_VERSION)).fetchone()['id']
        story = db.execute('''INSERT INTO newsletter_stories(job_id,column_id,headline,body,review_status)
            SELECT %s,id,%s,%s,'pending' FROM newsletter_columns ORDER BY id LIMIT 1 RETURNING id''',
            (job, TITLE, EVIDENCE)).fetchone()['id']
        db.execute('''INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
            VALUES (%s,%s,'draft',true)''', (story, uuid4()))
        row = a.freeze_assessment(db, story, request_id=uuid4())
        return {'story': story, 'assessment': row['id'], 'request': str(row['request_id'])}


def evaluate(item, choice, confidence):
    # Claim this synthetic request directly so unrelated pending work cannot run.
    # Completion still uses the real token/lease/attempt fence and append-only history.
    with connect() as db:
        claim = db.execute('''UPDATE newsletter_assessments SET status='processing',attempts=attempts+1,
            claim_token=%s,lease_until=now()+interval '5 minutes',reason_code=NULL
            WHERE id=%s AND status IN ('pending','inconclusive') AND inconclusive_attempts<2 RETURNING *''',
            (uuid4(), item['assessment'])).fetchone()
        assert claim is not None
        result = a.validate_assessment(response(choice, confidence), a.DEFAULT_MODEL)
        assert a.finish_assessment(db, claim, result)


def snapshot(state):
    stories = [item['story'] for item in state['fixtures']]
    with connect() as db:
        saved = {}
        for table, condition, order in (
                ('newsletter_stories', 'id=ANY(%s)', 'id'),
                ('newsletter_publications', 'story_id=ANY(%s)', 'story_id'),
                ('newsletter_assessments', 'story_id=ANY(%s)', 'id'),
                ('newsletter_assessment_evaluations',
                 'assessment_id IN (SELECT id FROM newsletter_assessments WHERE story_id=ANY(%s))',
                 'assessment_id,attempt'),
                ('newsletter_events',
                 'job_id IN (SELECT job_id FROM newsletter_stories WHERE id=ANY(%s))', 'id')):
            saved[table] = [r['data'] for r in db.execute(
                f'SELECT to_jsonb(t) AS data FROM {table} t WHERE {condition} ORDER BY {order}',
                (stories,)).fetchall()]
    saved['ghost'] = sorted(native_posts(), key=lambda post: post['id'])
    return saved


def verify(state):
    before = sorted(native_posts(), key=lambda post: post['id'])
    for _ in range(2):
        item = fixture()
        state['fixtures'].append(item)
        STATE.write_text(json.dumps(state))
        for choice in ('draftable', 'non_draftable'):
            evaluate(item, choice, 0.32)
        with patch.object(p, 'request', side_effect=readonly):
            assert p.process_publication(story_id=item['story'])
            for _ in range(3):
                assert not p.process_publication(story_id=item['story'])
        with connect() as db:
            held = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s', (item['story'],)).fetchone()
            assert held['assessment_hold_id'] == item['assessment']
            assert held['assessment_hold_reason'] == 'assessment_inconclusive'
            assert held['status'] == 'blocked' and not held['mutation_pending']
            original = a.freeze_assessment(db, item['story'], request_id=item['request'])
            assert original['inconclusive_attempts'] == 2
            assert a.retry_assessment(db, item['assessment']) is None
            assert len(a.evaluation_history(db, item['assessment'])) == 2
    assert sorted(native_posts(), key=lambda post: post['id']) == before
    # A fresh explicit request can release only its own uncertainty hold and create one draft.
    item = fixture()
    state['fixtures'].append(item)
    STATE.write_text(json.dumps(state))
    for choice in ('draftable', 'non_draftable'):
        evaluate(item, choice, 0.32)
    with patch.object(p, 'request', side_effect=readonly):
        assert p.process_publication(story_id=item['story'])
    with connect() as db:
        old = dict(item)
        new = a.freeze_assessment(db, item['story'], request_id=uuid4())
        item.update(assessment=new['id'], request=str(new['request_id']))
    evaluate(item, 'draftable', 0.9)
    assert p.process_publication(story_id=item['story'])
    with connect() as db:
        delivered = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s', (item['story'],)).fetchone()
        assert delivered['status'] == 'published' and delivered['ghost_id']
        assert delivered['assessment_hold_id'] is None and delivered['assessment_hold_reason'] is None
        assert len(a.evaluation_history(db, old['assessment'])) == 2
        assert a.freeze_assessment(db, item['story'], request_id=old['request'])['inconclusive_attempts'] == 2
        assert a.freeze_assessment(db, item['story'], request_id=uuid4()) is None
    after = sorted(native_posts(), key=lambda post: post['id'])
    added = [post for post in after if post['id'] not in {post['id'] for post in before}]
    assert len(added) == 1 and added[0]['id'] == delivered['ghost_id'] and added[0]['status'] == 'draft'
    assert [post for post in after if post['id'] != delivered['ghost_id']] == before
    state['released_story'] = item['story']
    state['checkpoint'] = snapshot(state)
    state['verified'] = True
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    print('PASS: two durable uncertainty holds, explicit reassessment creates exactly one real Ghost draft; other posts unchanged')


def main():
    mode = sys.argv[1] if len(sys.argv) == 2 else ''
    assert mode in ('verify', 'persistence-save', 'persistence-check')
    assert os.getenv('SMOKE_VOLUME_PREFIX', '').startswith('epinews-smoke-jevfix-')
    os.umask(0o077)
    credentials = json.loads(ghost_smoke.STATE.read_text())
    with patch.dict(os.environ, {
            'GHOST_API_URL': 'http://ghost:2368', 'GHOST_PUBLIC_URL': 'http://localhost:19080',
            'GHOST_ADMIN_API_KEY': credentials['key'], 'GHOST_PUBLISHING_ENABLED': 'true',
            'EPINEWS_GHOST_ONLY': 'true', 'ASSESSMENT_ENABLED': 'true',
            'TYPESAFE_MODEL': a.DEFAULT_MODEL, 'IMAGE_API_KEY': '', 'LLM_API_KEY': ''}):
        assert not p.configuration_error()
        if mode == 'verify':
            assert not STATE.exists(), 'Preserve existing evidence; use a fresh smoke prefix'
            verify({'fixtures': [], 'verified': False})
        else:
            state = json.loads(STATE.read_text())
            assert state['verified']
            initialize()
            assert snapshot(state) == state['checkpoint']
            if mode == 'persistence-check':
                with connect() as db:
                    for item in state['fixtures']:
                        before = a.assessment_status(db, item['story'])
                        replay = a.freeze_assessment(db, item['story'], request_id=item['request'])
                        assert replay['id'] == item['assessment']
                        if item['story'] != state['released_story']:
                            assert before['terminal_hold'] and not before['retry_pending']
                        assert a.retry_assessment(db, replay['id']) is None
                with patch.object(p, 'request', side_effect=readonly):
                    for item in state['fixtures']:
                        assert not p.process_publication(story_id=item['story'])
                assert snapshot(state) == state['checkpoint']
            print('PASS: ' + mode + ' — exact SQL/history/deadlines/holds and Ghost posts preserved')


if __name__ == '__main__':
    main()
