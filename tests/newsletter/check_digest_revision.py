"""Real Ghost digest revision check, exclusively in the isolated epinews-smoke stack.

Run with current backend/checks mounted, smoke PostgreSQL/Ghost healthy and workers stopped:
  python /checks/check_digest_revision.py run
After recreating smoke database/ghost-db/ghost against their retained volumes:
  python /checks/check_digest_revision.py verify

Uses its own retained PostgreSQL schema and smoke-only posts. Injects response loss only
after a real accepted PUT; concurrency rejection is Ghost's actual updated_at guard.
Each run uses a fresh schema; verify checks the last successful run's retained state.
"""

import json
import os
import sys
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
from ghost_smoke import STATE as INTEGRATION_STATE, setup

STATE = Path('/home/epinews/digest-revision-smoke.json')
ISSUED = date(2026, 10, 12)
REAL_REQUEST = publication.request


def post(post_id):
    with httpx.Client(timeout=30) as client:
        found = REAL_REQUEST(client, 'GET', post_id + '/', params={'formats': 'html,lexical', 'include': 'tags'})
    assert len(found) == 1
    return found[0]


def edit(post_id, **changes):
    current = post(post_id)
    params = {'formats': 'html,lexical', 'include': 'tags'}
    if 'html' in changes:
        params['source'] = 'html'
        changes['html'] = '<!--kg-card-begin: html-->' + changes['html'] + '<!--kg-card-end: html-->'
    with httpx.Client(timeout=30) as client:
        return REAL_REQUEST(client, 'PUT', post_id + '/', params=params,
                            json={'posts': [{'updated_at': current['updated_at'], **changes}]})[0]


def note(post_id, text):
    document = json.loads(post(post_id)['lexical'])
    document['root']['children'].append({'type': 'paragraph', 'version': 1, 'direction': None,
        'format': '', 'indent': 0, 'children': [{'type': 'text', 'version': 1, 'text': text,
            'format': 1, 'mode': 'normal', 'style': '', 'detail': 0}]})
    return edit(post_id, lexical=json.dumps(document, ensure_ascii=False))


def external_nodes(current):
    children = json.loads(current['lexical'])['root']['children']
    return [node for node in children if not (node['type'] == 'html' and digest.SECTION_BEGIN in node['html'])]


def issue_row():
    with connect() as db:
        return db.execute('SELECT * FROM newsletter_digests').fetchone()


def snapshots():
    with connect() as db:
        return db.execute('SELECT id,headline,body,revision,review_status,reviewed_at FROM newsletter_stories ORDER BY id').fetchall()


def seed():
    ids = []
    with connect() as db:
        source = uuid4()
        column = db.execute('SELECT min(id) AS id FROM newsletter_columns').fetchone()['id']
        db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'WHO fixture','https://who.test/feed')", (source,))
        for index in range(3):
            job = db.execute('''INSERT INTO newsletter_jobs(source_id,snapshot_id,source_title,source_url,
                raw_content,status,source_published_at) VALUES (%s,%s,'WHO fixture',%s,'saved source','complete',
                '2026-10-06') RETURNING id''', (source, uuid4().hex, f'https://who.test/article-{index}')).fetchone()['id']
            story = db.execute('''INSERT INTO newsletter_stories(job_id,column_id,headline,body)
                VALUES (%s,%s,%s,'Immutable generated text.') RETURNING id''',
                (job, column, f'Immutable title {index}')).fetchone()['id']
            db.execute('''INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
                VALUES (%s,%s,'draft',true)''', (story, uuid4()))
            ids.append(story)
    ghost_ids = []
    for story in ids:
        # Fixed historical news week: run initial delivery against the same fixture clock.
        with patch.object(digest, 'local_today', return_value=date(2026, 10, 7)):
            assert publication.process_publication(story)
        with connect() as db:
            delivery = db.execute('SELECT * FROM newsletter_publications WHERE story_id=%s', (story,)).fetchone()
        assert delivery['status'] == 'published' and delivery['delivered_at']
        assert post(delivery['ghost_id'])['status'] == 'draft'
        ghost_ids.append(delivery['ghost_id'])
    return ids, ghost_ids


def check_issue(row, issue_id, identity, expected_nodes, status='published'):
    assert row['status'] == 'delivered', row['error']
    assert row['ghost_id'] == issue_id and row['integration_id'] == identity
    current = post(issue_id)
    assert current['status'] == status
    assert digest.managed_section(current['html']) == row['managed_html']
    assert current['html'].count(digest.SECTION_BEGIN) == 1
    assert external_nodes(current) == expected_nodes, 'Native editorial nodes changed'
    with httpx.Client(timeout=30) as client:
        found = REAL_REQUEST(client, 'GET', '', params={'filter': 'tag:newsroom-' + str(identity),
            'formats': 'html', 'include': 'tags', 'limit': 2})
    assert len(found) == 1 and found[0]['id'] == issue_id, 'Duplicate issue identity'
    return current


def run():
    schema = 'digest_revision_' + uuid4().hex
    with connect() as db:
        db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + schema)
    initialize()
    ids, ghost_ids = seed()
    before = snapshots()
    edit(ghost_ids[0], status='published', title='Current first title',
         html='<p>First current paragraph.</p><p>Complete final paragraph.</p>')
    initial = digest.build_digest(ISSUED)
    assert initial['status'] == 'delivered', initial['error']
    issue_id, identity = initial['ghost_id'], initial['integration_id']
    current = post(issue_id)
    assert digest.managed_section(current['html']) == initial['managed_html']
    assert any(node['type'] == 'html' for node in json.loads(current['lexical'])['root']['children'])
    edit(issue_id, status='published', title='Human issue title', slug='revision-check-' + uuid4().hex)
    external = external_nodes(note(issue_id, 'Human native editorial note'))
    original_url = post(issue_id)['url']
    counts = {'POST': 0, 'PUT': 0}

    def tracked(client, method, path, **kwargs):
        if method in counts:
            counts[method] += 1
        if method == 'PUT':
            frozen = issue_row()
            assert frozen['mutation_pending'] and frozen['pending_update']['payload'] == kwargs['json']['posts'][0]
            try:
                digest.build_digest(ISSUED)
            except ServiceError:
                pass
            else:
                raise AssertionError('Concurrent builder bypassed database advisory lock')
        return REAL_REQUEST(client, method, path, **kwargs)

    edit(ghost_ids[1], status='published', title='Late approved edited title',
         html='<p>Late full first paragraph.</p><p>Late full final paragraph.</p>')
    with patch.object(digest, 'request', side_effect=tracked):
        late = digest.build_digest(ISSUED)
    current = check_issue(late, issue_id, identity, external)
    assert late['revision'] == 2 and late['story_count'] == 2 and counts == {'POST': 0, 'PUT': 1}
    assert 'Late approved edited title' in late['managed_html'] and 'Late full final paragraph.' in late['managed_html']
    assert current['url'] == original_url and current['title'] == 'Human issue title'
    print('PASS: real native Lexical HTML-card roundtrip; late approval updates same published issue; native edits/title/URL preserved; builder lock', flush=True)

    edit(ghost_ids[2], status='published', title='Frozen third title', html='<p>Third frozen complete text.</p>')

    def lost_response(client, method, path, **kwargs):
        response = tracked(client, method, path, **kwargs)
        if method == 'PUT':
            raise publication.GhostError('Injected response loss after real accepted PUT')
        return response

    with patch.object(digest, 'request', side_effect=lost_response):
        failed = digest.build_digest(ISSUED)
    assert failed['status'] == 'failed' and failed['mutation_pending'] and failed['pending_update']
    frozen = failed['pending_update']['inputs']
    edit(ghost_ids[2], title='Newer third edit', html='<p>Newer third complete text.</p>')
    external = external_nodes(note(issue_id, 'Native note after uncertain PUT'))
    with patch.object(digest, 'stories_for', side_effect=AssertionError('Must reconcile before reading new inputs')), \
            patch.object(digest, 'request', side_effect=tracked):
        reconciled = digest.build_digest(ISSUED)
    check_issue(reconciled, issue_id, identity, external)
    assert reconciled['revision'] == 3 and reconciled['selection_inputs'] == frozen
    assert not reconciled['mutation_pending'] and reconciled['pending_update'] is None
    assert counts == {'POST': 0, 'PUT': 2}
    print('PASS: real successful PUT with lost response reconciles frozen revision, without resend or recreation; later native edits preserved', flush=True)

    def conflict(client, method, path, **kwargs):
        if method == 'PUT':
            concurrent = note(issue_id, 'Concurrent native editor note')
            assert concurrent['updated_at'] != kwargs['json']['posts'][0]['updated_at']
        return tracked(client, method, path, **kwargs)

    statuses = []
    real_http = httpx.Client.request

    def observe(client, method, url, **kwargs):
        response = real_http(client, method, url, **kwargs)
        if method == 'PUT' and url.endswith('/posts/' + issue_id + '/'):
            statuses.append(response.status_code)
        return response

    with patch.object(httpx.Client, 'request', observe), patch.object(digest, 'request', side_effect=conflict):
        rejected = digest.build_digest(ISSUED)
    assert rejected['status'] == 'failed' and not rejected['mutation_pending'], (
        rejected['status'], rejected['mutation_pending'], rejected['error'], statuses)
    assert rejected['pending_update'] and statuses[-1] == 409, 'Real Ghost must reject stale updated_at'
    frozen = rejected['pending_update']['inputs']
    assert digest.managed_section(post(issue_id)['html']) == reconciled['managed_html']
    edit(ghost_ids[2], title='Newest third edit', html='<p>Newest third complete text.</p>')
    external = external_nodes(post(issue_id))
    with patch.object(digest, 'request', side_effect=tracked):
        retried = digest.build_digest(ISSUED)
    check_issue(retried, issue_id, identity, external)
    assert retried['revision'] == 4 and retried['selection_inputs'] == frozen
    assert 'Newer third complete text.' in retried['managed_html'] and 'Newest third complete text.' not in retried['managed_html']
    print('PASS: actual Ghost HTTP 409 concurrency guard; definitive rejection rebases native edits while retaining frozen revision inputs', flush=True)
    with patch.object(digest, 'request', side_effect=tracked):
        latest = digest.build_digest(ISSUED)
        stable = digest.build_digest(ISSUED)
    current = check_issue(stable, issue_id, identity, external)
    assert latest['revision'] == stable['revision'] == 5 and 'Newest third complete text.' in stable['managed_html']
    assert counts == {'POST': 0, 'PUT': 5} and snapshots() == before
    assert current['url'] == original_url and current['title'] == 'Human issue title'
    state = {'schema': schema, 'ids': ids, 'ghost_ids': ghost_ids, 'issue_id': issue_id, 'identity': str(identity),
             'revision': stable['revision'], 'inputs': stable['selection_inputs'], 'external': external,
             'url': original_url, 'snapshots': before}
    os.umask(0o077)
    STATE.write_text(json.dumps(state))
    print('PASS: next revision picks up subsequent edits; stable repeat creates no writes; immutable snapshots preserved', flush=True)


def verify():
    state = json.loads(STATE.read_text())
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'], options='-csearch_path=' + state['schema'])
    initialize()
    original = issue_row()
    assert original['revision'] == state['revision'] and original['selection_inputs'] == state['inputs']

    def read_only(client, method, path, **kwargs):
        assert method == 'GET', 'Stable retained issue must not mutate Ghost'
        return REAL_REQUEST(client, method, path, **kwargs)

    with patch.object(digest, 'request', side_effect=read_only):
        current = digest.build_digest(ISSUED)
    assert current['revision'] == state['revision'] and snapshots() == state['snapshots']
    found = check_issue(current, state['issue_id'], original['integration_id'], state['external'])
    assert found['url'] == state['url'] and str(original['integration_id']) == state['identity']
    print('PASS: recreated smoke PostgreSQL/MySQL/Ghost retain same published issue, native nodes, frozen revision and immutable snapshots; repeat is read-only', flush=True)


if __name__ == '__main__':
    connection = conninfo_to_dict(os.environ['DATABASE_URL'])
    assert connection['host'] == 'database' and connection['dbname'] == connection['user'] == 'epinews'
    assert os.environ.get('APP_TOKEN') == 'smoke-token' and os.environ['GHOST_PUBLIC_URL'] == 'http://localhost:19080'
    assert os.environ['GHOST_API_URL'] == 'http://ghost:2368'
    integration = json.loads(INTEGRATION_STATE.read_text()) if INTEGRATION_STATE.exists() else setup()
    os.environ.update(GHOST_PUBLISHING_ENABLED='true', GHOST_ADMIN_API_KEY=integration['key'],
        EPINEWS_GHOST_ONLY='true', EPINEWS_REQUIRE_APPROVAL='true', NEWSLETTER_EPI_WEEK='mmwr',
        NEWSLETTER_WEEKDAY='', LLM_API_KEY='', IMAGE_MODEL='', TYPESAFE_ENABLED='false')
    {'run': run, 'verify': verify}[sys.argv[1]]()
