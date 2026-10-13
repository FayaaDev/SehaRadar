#!/usr/bin/env python3
"""Read-only evidence around the explicitly authorized test-server migration."""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path('/opt/seharadar-test')
BACKUP = ROOT / 'backup/ghost-only-20261012T1835Z'
IDS = [210, 211, 212, 213, 214, 215, 216, 217, 218, 219, 221]
os.umask(0o077)
phase = sys.argv[1]
assert phase in ('before', 'after', 'repeat1', 'repeat2')
ids = subprocess.check_output([str(ROOT / 'compose.sh'), 'ps', '-aq']).decode().split()
for row in json.loads(subprocess.check_output(['docker', 'inspect', *ids])):
    service = row['Config']['Labels']['com.docker.compose.service']
    if service == 'worker':
        assert not row['State']['Running'], 'Worker must remain held'
    else:
        assert row['State'].get('Health', {}).get('Status') == 'healthy', service

code = '''
import hashlib, html, json, os
from html.parser import HTMLParser
from urllib.parse import urlsplit
import httpx
from psycopg import sql
from newsletter import publication
from newsletter.app import select_stories
from newsletter.db import connect
from newsletter.migration import inventory
from newsletter.operator import execute, parser

class Markup(HTMLParser):
    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.depth = 0
        self.feed(value)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.parts.append(('start', tag, sorted(attrs)))
        if tag != 'br':
            self.depth += 1

    def handle_endtag(self, tag):
        self.parts.append(('end', tag))
        self.depth -= 1

    def handle_data(self, value):
        if self.depth or value.strip():
            self.parts.append(('text', value))

IDS = [210, 211, 212, 213, 214, 215, 216, 217, 218, 219, 221]
PHASE = __PHASE__
assert publication.ghost_only() and publication.enabled() and not publication.configuration_error()
with connect() as db, db.transaction():
    db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    tables = [r['tablename'] for r in db.execute("SELECT tablename FROM pg_tables WHERE schemaname=current_schema() AND tablename LIKE 'newsletter_%' ORDER BY tablename")]
    invariant = {}
    for table in tables:
        if table not in ('newsletter_publications', 'newsletter_events', 'newsletter_migration_runs'):
            values = sorted(r['digest'] for r in db.execute(sql.SQL('SELECT md5(to_jsonb(t)::text) AS digest FROM {} t').format(sql.Identifier(table))))
            invariant[table] = {'count': len(values), 'hash': hashlib.sha256(json.dumps(values).encode()).hexdigest()}
    events = {str(r['id']): r for r in db.execute('SELECT id,job_id,event,md5(to_jsonb(t)::text) AS digest FROM newsletter_events t ORDER BY id')}
    outbox_hashes = {str(r['story_id']): r['digest'] for r in db.execute('SELECT story_id,md5(to_jsonb(t)::text) AS digest FROM newsletter_publications t ORDER BY story_id')}
    outbox = db.execute('SELECT story_id,status,ghost_status,ghost_id,integration_id,assessment_tags,mutation_pending,delivered_at,attempts FROM newsletter_publications ORDER BY story_id').fetchall()
    report = inventory(db)
    stories = db.execute('SELECT s.*,j.source_title,j.source_url,j.source_published_at,j.captured_at,c.name AS topic FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id JOIN newsletter_columns c ON c.id=s.column_id ORDER BY s.id').fetchall()
    by_id = {s['id']: s for s in stories}
    assessments = {s['id']: s['assessment'] for s in select_stories(db)}
    if PHASE == 'before':
        assert report['eligible_ids'] == IDS, 'Approved set no longer matches'
        assert len(outbox) == 1 and outbox[0]['story_id'] == 220 and outbox[0]['status'] == 'published'
        assert not outbox[0]['mutation_pending']
        assert all(assessments[i]['status'] == 'complete' for i in IDS)
    else:
        assert {r['story_id'] for r in outbox} == {*IDS, 220}
        assert all(r['status'] == 'published' and not r['mutation_pending'] for r in outbox)

with httpx.Client(timeout=30, follow_redirects=False) as client:
    posts = publication.request(client, 'GET', '', params={'include': 'tags,authors', 'formats': 'html,lexical', 'limit': 'all'})
    ghost_hashes = {p['id']: hashlib.sha256(json.dumps(p,sort_keys=True).encode()).hexdigest() for p in posts}
    checks = []
    migrated = []
    if PHASE != 'before':
        assert len(posts) == 12
        for story_id in IDS:
            row = next(r for r in outbox if r['story_id'] == story_id)
            identity = publication.identity_tag(row)
            matches = [p for p in posts if publication.has_tag(p, identity)]
            assert len(matches) == 1, (story_id, 'identity count', len(matches))
            post = matches[0]
            assert post['id'] == row['ghost_id'] and post['status'] == 'draft', story_id
            story = by_id[story_id]
            assert post['title'] == story['headline'], (story_id, 'title')
            assert Markup(publication.render(story)).parts == Markup(post['html']).parts, (story_id, 'text/citation markup')
            a = assessments[story_id]
            expected = publication.compact_assessment_tags(a, enabled=True, expired=False)
            assert row['assessment_tags'] == expected
            assert all(publication.has_tag(post, slug) for slug in expected)
            assert len([t for t in post['tags'] if t['slug'].startswith('jev-original-snapshot-')]) == 3
            assert any(t['visibility'] == 'public' and t['name'] == story['topic'].lstrip('#').strip() for t in post['tags'])
            if story['source_published_at']:
                assert post['published_at'].startswith(story['source_published_at'].isoformat())
            response = client.get('http://ui:8080/' + post['slug'] + '/', headers={'Host': 'localhost:8090'})
            assert response.status_code == 404, (story_id, 'draft leak')
            assert story['headline'] not in html.unescape(response.text)
            migrated.append({'id': story_id, 'ghost_id': post['id'], 'status': post['status'], 'integration_id': str(row['integration_id']), 'assessment_tags': expected, 'attempts': row['attempts'], 'exact_text_citation_topic_date': True, 'public_draft_route': 404})
    internal = [tag for p in posts for tag in p['tags'] if tag['visibility'] == 'internal']
    routes = {'/', '/rss/'}
    for p in posts:
        if p['status'] == 'published':
            routes.add(urlsplit(p['url']).path)
            routes.update('/tag/' + t['slug'] + '/' for t in p['tags'] if t['visibility'] == 'public')
            routes.update('/author/' + a['slug'] + '/' for a in p['authors'])
    for route in sorted(routes):
        response = client.get('http://ui:8080' + route, headers={'Host': 'localhost:8090'})
        assert response.status_code == 200, route
        text = html.unescape(response.text)
        assert 'jev-original-snapshot-' not in text
        assert all(t['slug'] not in text and t['name'] not in text for t in internal), route
        assert all(by_id[i]['headline'] not in text for i in IDS), (route, 'draft title leak')
        checks.append({'route': route, 'status': 200, 'private_tags_and_drafts_absent': True})
    variants = ['/ghost/api/content', '/ghost/api/content/', '/GHOST/API/CONTENT/', '/%67host/%61pi/%63ontent/', '/ghost%2fapi%2fcontent/', '/ghost/api/content%2F', '/ghost/api/content//', '//ghost//api//content//', '/ghost/api/./content/', '/ghost/api/admin/../content/', '/ghost/api/%2e/content/', '/ghost/api/admin/%2e%2e/content/', '/ghost/api/%2563ontent/']
    variants += ['/ghost/api/' + v + '/content' + suffix for v in ('v2','v3','v4','canary') for suffix in ('','/')]
    for tag in internal:
        variants += ['/ghost/api/content/tags/slug/' + tag['slug'] + '/', '/ghost/api/content/posts/?filter=tag:' + tag['slug']]
    for method in ('GET','HEAD'):
        for path in variants:
            separator = '&' if '?' in path else '?'
            url = httpx.URL('http://ui:8080').copy_with(raw_path=(path + separator + 'key=read-only-denial-probe').encode())
            response = client.request(method, url, headers={'Host': 'localhost:8090'})
            assert response.status_code == 404, (method,path,response.status_code)
    assert client.get('http://ui:8080/api/status').status_code == 401
    _, key, origin = publication.configuration()
    response = client.get('http://ui:8080/ghost/api/admin/posts/', headers=publication.ghost_headers(key, origin), params={'include':'tags'})
    assert response.status_code == 200
    assert all(client.get('http://ui:8080' + p).status_code == 200 for p in ('/health','/admin/','/ghost/'))
    checks.append({'Content_API_denied_GET_HEAD_requests': 2*len(variants), 'staff_Admin_API': 200, 'unauthenticated_EpiNews': 401})

operator = {}
for name in ('status', 'sources', 'topics', 'stories', 'jobs', 'calibration', 'digests', 'story 215', 'assessment 215', 'events 265'):
    result = execute(parser().parse_args(['--base-url','http://localhost:8000', *name.split()]))
    operator[name] = {'ok': True, 'count': len(result) if isinstance(result,list) else None}

print(json.dumps({'phase': PHASE, 'invariant_tables': invariant, 'events': events, 'outbox_hashes': outbox_hashes, 'ghost_hashes': ghost_hashes, 'outbox': outbox, 'eligible_ids': report['eligible_ids'], 'job_ids': {str(i):by_id[i]['job_id'] for i in IDS}, 'migrated': migrated, 'checks': checks, 'operator': operator}, default=str, ensure_ascii=False, indent=2))
'''.replace('__PHASE__', repr(phase))
output = subprocess.check_output([str(ROOT / 'compose.sh'), 'exec', '-T', 'backend', 'python', '-'], input=code.encode())
evidence = json.loads(output)
if phase != 'before':
    before = json.loads((BACKUP / 'migration-before.json').read_text())
    assert evidence['invariant_tables'] == before['invariant_tables'], 'Unrelated data changed'
    assert evidence['outbox_hashes']['220'] == before['outbox_hashes']['220'], 'Story 220 outbox changed'
    for key, value in before['events'].items():
        assert evidence['events'].get(key) == value, 'Existing event changed'
    for key, value in evidence['events'].items():
        if key not in before['events']:
            assert value['job_id'] in before['job_ids'].values() and value['event'] in ('publication_queued','publication_started','publication_write_started','publication_published'), 'Unrelated event added'
    for key, value in before['ghost_hashes'].items():
        assert evidence['ghost_hashes'].get(key) == value, 'Existing Ghost post changed'
    if phase != 'after':
        previous = json.loads((BACKUP / ('migration-after.json' if phase == 'repeat1' else 'migration-repeat1.json')).read_text())
        assert evidence['ghost_hashes'] == previous['ghost_hashes'], 'Repeat resume modified Ghost'
        assert evidence['outbox_hashes'] == previous['outbox_hashes'], 'Repeat resume modified outbox'
        assert evidence['events'] == previous['events'], 'Repeat resume added events'
path = BACKUP / ('migration-' + phase + '.json')
with path.open('x') as out:
    json.dump(evidence, out, ensure_ascii=False, indent=2)
print(json.dumps({'phase': phase, 'evidence': str(path), 'migrated': evidence['migrated'], 'checks': evidence['checks'], 'operator': evidence['operator'], 'invariant_table_counts': {k:v['count'] for k,v in evidence['invariant_tables'].items()}, 'unchanged_baseline_and_repeat_checks': phase != 'before'}, ensure_ascii=False, indent=2))
