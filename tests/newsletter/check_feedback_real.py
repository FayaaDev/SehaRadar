"""Real native Ghost sessions + backend SQL; run only on retained epinews-smoke."""
import json
import os
import sys
import hashlib
from pathlib import Path
from uuid import uuid4
from unittest.mock import patch

import httpx
from newsletter.db import connect, initialize
from test_assessment_schema import AssessmentSchemaTests
from test_assessment_adapter import response as assessment_response
from newsletter import assessment, publication


def future_delivery(owner, fixtures):
    """A native-session vote supplies frozen examples; a synthetic provider vetoes
    a scoped future article, then clear + explicit reassessment delivers to Ghost.
    No worker or global outbox drain; all unrelated assessment claims are locked.
    """
    key = json.loads(Path('/home/epinews/ghost-smoke.json').read_text())['key']
    with patch.dict(os.environ, {'GHOST_PUBLISHING_ENABLED': 'true', 'GHOST_ADMIN_API_KEY': key,
            'EPINEWS_GHOST_ONLY': 'true', 'EPINEWS_REQUIRE_APPROVAL': 'true', 'ASSESSMENT_ENABLED': 'true',
            'TYPESAFE_MODEL': 'jev-1.13.0', 'IMAGE_MODEL': ''}):
        initialize()
        path = f'/ghost/epinews-feedback/{fixtures["managed"]}/'
        vote = owner.post(path, json={'label': 'ignore'}).json()
        with connect() as db:
            story = AssessmentSchemaTests.story(None, db)
            db.execute("UPDATE newsletter_jobs SET relevance=.99,relevance_version='positive-health-v1',source_published_at='2026-10-06' WHERE id=%s", (story['job_id'],))
            db.execute("UPDATE newsletter_stories SET headline='SYNTHETIC future feedback story — ليس خبراً حقيقياً' WHERE id=%s", (story['id'],))
            db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
                VALUES (%s,%s,'draft',true)""", (story['id'], uuid4()))
            example = db.execute('SELECT story_id FROM newsletter_publications WHERE ghost_id=%s', (fixtures['managed'],)).fetchone()['story_id']

        class Provider:
            def __init__(self, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def system_one(self, *, state, questions):
                assert 'writing quality' in questions['preference'].instructions
                selected = next((e for e in state['context']['preferences']['examples'] if e['story_id'] == example), None)
                result = assessment_response('draftable', .99)
                choice = 'downrank' if selected and selected['label'] == 'ignore' else 'neutral'
                if selected:
                    assert selected['event_id'] == vote['event_id']
                result.answers['preference'].choice = choice
                result.answers['preference'].confidence = .99
                result.answers['preference'].probabilities = {key: float(key == choice) for key in assessment.PREFERENCE}
                return result

        def assess():
            with connect() as db:
                frozen = assessment.freeze_assessment(db, story['id'], request_id=uuid4())
            with connect() as fence, fence.transaction(), patch('typesafe_sdk.TypeSafeClient', Provider):
                fence.execute("SELECT id FROM newsletter_assessments WHERE id<>%s AND status IN ('pending','failed') FOR UPDATE", (frozen['id'],)).fetchall()
                assert assessment.process_assessment()
            with connect() as db:
                return assessment.assessment_status(db, story['id'])

        assert assess()['coverage_withheld']
        assert publication.process_publication(story['id'])
        with connect() as db:
            blocked = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s', (story['id'],)).fetchone()
            assert blocked['status'] == 'blocked' and 'coverage_withheld' in blocked['error']
            assert blocked['ghost_id'] is None and not blocked['mutation_pending']
        assert owner.get(f'/ghost/api/admin/posts/?filter=tag:newsroom-{blocked["integration_id"]}').json()['posts'] == []
        assert owner.post(path, json={'label': 'clear'}).status_code == 200
        assert not assess()['coverage_withheld']
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET status='pending',available_at=now() WHERE story_id=%s", (story['id'],))
        assert publication.process_publication(story['id'])
        with connect() as db:
            delivered = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s', (story['id'],)).fetchone()
            assert delivered['status'] == 'published' and delivered['ghost_id']
            assert db.execute('SELECT source_published_at::date AS d FROM newsletter_jobs WHERE id=%s', (story['job_id'],)).fetchone()['d'].isoformat() == '2026-10-06'
        post = owner.get(f'/ghost/api/admin/posts/{delivered["ghost_id"]}/').json()['posts'][0]
        assert post['status'] == 'draft'
        print('PASS: real staff ignore vote -> frozen assessment -> coverage_withheld with no Ghost post; clear + new assessment -> one real Ghost draft; mandatory positive-health/draftability and source date retained (synthetic assessment provider)')

BASE = 'http://ui:8080'
ORIGIN = 'http://localhost:19080'
STATE = Path('/home/epinews/feedback-smoke.json')


def persistence(mode):
    assert os.environ['DATABASE_URL'] == 'postgresql://epinews:smoke-postgres@database:5432/epinews'
    fixtures = json.loads(STATE.read_text())
    with connect() as db:
        events = db.execute('SELECT to_jsonb(e) AS data FROM newsletter_feedback_events e ORDER BY id').fetchall()
    digest = hashlib.sha256(json.dumps(events, sort_keys=True, default=str).encode()).hexdigest()
    with httpx.Client(base_url=BASE, headers={'Origin': ORIGIN}) as owner:
        assert owner.post('/ghost/api/admin/session/', json={'username': 'owner@example.test',
            'password': 'GhostSmoke-LocalOnly-20261012!'}).status_code == 201
        state = owner.get(f'/ghost/epinews-feedback/{fixtures["managed"]}/').json()
    value = {'events_sha256': digest, 'feedback': state}
    checkpoint = STATE.with_name('feedback-persistence.json')
    if mode == 'persistence-save':
        checkpoint.write_text(json.dumps(value))
    else:
        assert value == json.loads(checkpoint.read_text())
    print('PASS: feedback history and authoritative bridge state persistence', mode)


def main():
    assert os.environ['DATABASE_URL'] == 'postgresql://epinews:smoke-postgres@database:5432/epinews'
    assert os.environ['APP_TOKEN'] == 'smoke-token'
    initialize()
    with httpx.Client(base_url=BASE, headers={'Origin': ORIGIN}, timeout=20) as owner:
        r = owner.post('/ghost/api/admin/session/', json={'username': 'owner@example.test', 'password': 'GhostSmoke-LocalOnly-20261012!'})
        assert r.status_code == 201, ('native login', r.status_code)
        users = owner.get('/ghost/api/admin/users/?limit=all').json()['users']
        identities = {u['email']: u['id'] for u in users}
        if STATE.exists():
            fixtures = json.loads(STATE.read_text())
        else:
            fixtures = {}
            for name, kind, authors in [('managed', 'posts', None), ('other', 'posts', None),
                    ('page', 'pages', None), ('author', 'posts', [identities['feedback-author@example.test']]),
                    ('contributor', 'posts', [identities['feedback-contributor@example.test']])]:
                payload = {'title': f'SYNTHETIC feedback smoke {name} — ليس خبراً حقيقياً',
                           'html': '<p>نص اصطناعي للتحقق من التقييم دون تغيير المسودة.</p>', 'status': 'draft'}
                if authors:
                    payload['authors'] = [{'id': author} for author in authors]
                r = owner.post(f'/ghost/api/admin/{kind}/?source=html', json={kind: [payload]})
                assert r.status_code == 201, (name, r.status_code)
                fixtures[name] = r.json()[kind][0]['id']
            with connect() as db:
                for name in ('managed', 'author', 'contributor'):
                    story = AssessmentSchemaTests.story(None, db)
                    db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_id,ghost_status)
                        VALUES (%s,%s,%s,'draft')""", (story['id'], uuid4(), fixtures[name]))
            STATE.write_text(json.dumps(fixtures))
        for role in ('author', 'contributor'):
            post = owner.get(f'/ghost/api/admin/posts/{fixtures[role]}/').json()['posts'][0]
            r = owner.put(f'/ghost/api/admin/posts/{post["id"]}/', json={'posts': [{'updated_at': post['updated_at'],
                'authors': [{'id': identities[f'feedback-{role}@example.test']}]}]})
            assert r.status_code == 200
            assert r.json()['posts'][0]['authors'][0]['id'] == identities[f'feedback-{role}@example.test']
        if 'delete' not in fixtures or owner.get(f'/ghost/api/admin/posts/{fixtures["delete"]}/').status_code == 404:
            r = owner.post('/ghost/api/admin/posts/?source=html', json={'posts': [{'title': 'SYNTHETIC feedback deletion fixture',
                'html': '<p>بيانات اصطناعية.</p>', 'status': 'draft'}]})
            assert r.status_code == 201
            fixtures['delete'] = r.json()['posts'][0]['id']
            with connect() as db:
                story = AssessmentSchemaTests.story(None, db)
                db.execute("INSERT INTO newsletter_publications(story_id,integration_id,ghost_id,ghost_status) VALUES (%s,%s,%s,'draft')",
                    (story['id'], uuid4(), fixtures['delete']))
            STATE.write_text(json.dumps(fixtures))
        path = f'/ghost/epinews-feedback/{fixtures["managed"]}/'
        with httpx.Client(base_url=BASE) as anon:
            for headers in ({}, {'Cookie': 'ghost-admin-api-session=forged'}, {'Authorization': 'Bearer smoke-token'}):
                for route in (path, path + 'eligibility/'):
                    assert anon.get(route, headers=headers).status_code == 401
        assert owner.get(path + 'eligibility/').json() == {'eligible': True}
        assert owner.post(path + 'eligibility/', json={'label': 'like'}).status_code == 405
        before = owner.get(f'/ghost/api/admin/posts/{fixtures["managed"]}/?formats=lexical,html').json()
        for label in ('like', 'ignore', 'clear', 'like'):
            r = owner.post(path, json={'label': label})
            assert r.status_code == 200, ('vote', r.status_code)
            assert r.json()['label'] == (None if label == 'clear' else label)
            assert set(r.json()) == {'label', 'event_id'}
        assert owner.get(f'/ghost/api/admin/posts/{fixtures["managed"]}/?formats=lexical,html').json() == before
        with connect() as db:
            events = db.execute("""SELECT ghost_staff_id,label,semantics_version FROM newsletter_feedback_events
                WHERE story_id=(SELECT story_id FROM newsletter_publications WHERE ghost_id=%s) ORDER BY id""", (fixtures['managed'],)).fetchall()
            assert [e['label'] for e in events[-4:]] == ['like', 'ignore', 'clear', 'like']
            assert all(e['ghost_staff_id'] == identities['owner@example.test'] and e['semantics_version'] == 'coverage-feedback-v1' for e in events[-4:])
        for name in ('other', 'page'):
            assert owner.get(f'/ghost/epinews-feedback/{fixtures[name]}/').status_code == 404
            assert owner.get(f'/ghost/epinews-feedback/{fixtures[name]}/eligibility/').status_code == 404
        for method in ('PUT', 'DELETE', 'OPTIONS', 'HEAD'):
            assert owner.request(method, path).status_code == 405
        for origin in (None, 'null', 'https://foreign.test'):
            headers = {'Content-Type': 'application/json'}
            if origin is not None:
                headers['Origin'] = origin
            with httpx.Client(base_url=BASE, cookies=owner.cookies) as csrf:
                assert csrf.post(path, content='{"label":"like"}', headers=headers).status_code == 403
        for content, content_type, code in [('{', 'application/json', 400), ('{"label":"like"}', 'text/plain', 415),
                ('{"label":"like","ghost_staff_id":"spoof"}', 'application/json', 400),
                (json.dumps({'label': 'x' * 256}), 'application/json', 413)]:
            assert owner.post(path, content=content, headers={'Content-Type': content_type}).status_code == code
        for role in ('administrator', 'editor', 'author', 'contributor'):
            with httpx.Client(base_url=BASE, headers={'Origin': ORIGIN}) as staff:
                assert staff.post('/ghost/api/admin/session/', json={'username': f'feedback-{role}@example.test',
                    'password': 'GhostFeedback-SmokeOnly-20261015!'}).status_code == 201
                expected = 200 if role in ('administrator', 'editor') else 403
                assert staff.get(path).status_code == expected, role
                assert staff.get(path + 'eligibility/').status_code == expected, role
                assert staff.post(path, json={'label': 'like'}).status_code == expected, role
                if role in ('author', 'contributor'):
                    own = f'/ghost/epinews-feedback/{fixtures[role]}/'
                    assert staff.get(own).status_code == 200, role
                    assert staff.get(own + 'eligibility/').json() == {'eligible': True}, role
                    assert staff.post(own, json={'label': 'ignore'}).status_code == 200, role
                assert staff.delete('/ghost/api/admin/session/').status_code == 204
                assert staff.get(path).status_code == 401
        for route in ('/ghost/staff-weekly/', '/ghost/staff-weekly/data', '/ghost/staff-data/', '/ghost/staff-preview/example/', '/api/staff/weekly'):
            assert owner.get(route).status_code == 410, route
        for status in ('scheduled', 'published', 'draft'):
            post = owner.get(f'/ghost/api/admin/posts/{fixtures["managed"]}/').json()['posts'][0]
            payload = {'updated_at': post['updated_at'], 'status': status}
            if status == 'scheduled':
                payload['published_at'] = '2030-01-01T12:00:00.000Z'
            r = owner.put(f'/ghost/api/admin/posts/{post["id"]}/', json={'posts': [payload]})
            assert r.status_code == 200, (status, r.status_code)
            assert owner.get(path).status_code == (200 if status == 'draft' else 404), status
            assert owner.get(path + 'eligibility/').status_code == (200 if status == 'draft' else 404), status
        print('PASS: real Ghost login, owner/admin/editor and author/contributor ownership, logout, forged cookies, CSRF, methods/JSON limits, unmanaged/Pages, change/clear SQL provenance, no post mutation, schedule/publish eligibility and retired workspace')
        future_delivery(owner, fixtures)
        print('Browser fixture IDs:', json.dumps(fixtures))


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] in ('persistence-save', 'persistence-check'):
        persistence(sys.argv[1])
    else:
        main()
