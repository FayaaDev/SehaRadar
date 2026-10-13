#!/usr/bin/env python3
"""Read-only rollout evidence. Execute on isolated server through SSH helper."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

root = Path('/opt/seharadar-test')
backup = Path(sys.argv[1])
manifest = json.loads((backup / 'manifest.json').read_text())
for name, digest in manifest['sha256'].items():
    assert hashlib.sha256((backup / name).read_bytes()).hexdigest() == digest, name
for name in ('ghost-content.tar.gz', 'changedetection.tar.gz', 'source-config.tar.gz'):
    with tarfile.open(backup / name) as archive:
        assert archive.getmembers()
with (backup / 'postgres.dump').open('rb') as stream:
    subprocess.run([str(root / 'compose.sh'), 'exec', '-T', 'database', 'pg_restore', '--list'], stdin=stream, stdout=subprocess.DEVNULL, check=True)
ids = subprocess.check_output([str(root / 'compose.sh'), 'ps', '-aq']).decode().split()
rows = json.loads(subprocess.check_output(['docker', 'inspect', *ids]))
services = []
for row in rows:
    service = row['Config']['Labels']['com.docker.compose.service']
    env = dict(value.split('=', 1) for value in row['Config']['Env'])
    if service == 'worker':
        assert not row['State']['Running']
    else:
        assert row['State'].get('Health', {}).get('Status') == 'healthy'
    if service in ('backend', 'worker'):
        assert env['NEWSROOM_GHOST_ONLY'] == 'true'
        assert env['NEWSROOM_REQUIRE_APPROVAL'] == 'true'
        assert not env.get('SOCIAL_WEBHOOK_URLS') and not env.get('EMBEDDING_MODEL')
    services.append({'service': service, 'image': row['Config']['Image'], 'image_id': row['Image'], 'state': row['State']['Status']})
for item in manifest['other_containers']:
    row = json.loads(subprocess.check_output(['docker', 'inspect', item['id']]))[0]
    if row['Name'] == '/buildx_buildkit_seharadar-test-builder0':
        assert not row['State']['Running']
        continue
    assert row['State']['StartedAt'] == item['started']
print(json.dumps({'backup_verified': True, 'other_projects_unchanged': True, 'services': services}, indent=2))
code = '''
import json, os
from urllib.parse import urlsplit
import httpx
from newsletter import publication
from newsletter.db import connect
from newsletter.app import select_stories
from newsletter.migration import inventory
with httpx.Client(timeout=30, follow_redirects=False) as client:
    checks = {}
    for path in ('/health', '/', '/admin/', '/ghost/', '/api/status', '/ghost/api/content/', '/GHOST/API/CONTENT/', '/ghost/api/v3/content/'):
        response = client.get('http://ui:8080' + path, headers={'Host': 'localhost:8090'})
        checks[path] = response.status_code
    assert checks['/api/status'] == 401
    assert all(checks[p] == 200 for p in ('/health', '/', '/admin/', '/ghost/'))
    assert all(checks[p] == 404 for p in ('/ghost/api/content/', '/GHOST/API/CONTENT/', '/ghost/api/v3/content/'))
    status = client.get('http://ui:8080/api/status', headers={'Authorization': 'Bearer ' + os.environ['APP_TOKEN'], 'Host': 'localhost:8090'})
    assert status.status_code == 200
    base, key, origin = publication.configuration()
    posts = publication.request(client, 'GET', '', params={'include': 'tags,authors', 'limit': 'all'})
    checks['authenticated_Ghost_posts_GET'] = 200
    internal = [tag for post in posts for tag in post['tags'] if tag['visibility'] == 'internal']
    routes = {'/', '/rss/'}
    for post in posts:
        if post['status'] == 'published':
            routes.add(urlsplit(post['url']).path)
            routes.update('/tag/' + tag['slug'] + '/' for tag in post['tags'] if tag['visibility'] == 'public')
            routes.update('/author/' + author['slug'] + '/' for author in post['authors'])
    privacy_failures = []
    for route in sorted(routes):
        page = client.get('http://ui:8080' + route, headers={'Host': 'localhost:8090'})
        assert page.status_code == 200, (route, page.status_code)
        leaked = sorted({tag['slug'] for tag in internal if tag['slug'] in page.text or tag['name'] in page.text})
        if leaked or 'jev-original-snapshot-' in page.text:
            privacy_failures.append({'route': route, 'internal_slugs': leaked})
    ghost = [{'id': p['id'], 'title': p['title'], 'status': p['status'], 'internal_tag_count': len([t for t in p['tags'] if t['visibility']=='internal'])} for p in posts]
with connect() as db, db.transaction():
    db.execute('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY')
    report = inventory(db)
    stories = {s['id']: s for s in select_stories(db)}
    items = []
    for item in report['items']:
        story = stories[item['id']]
        items.append({'id': item['id'], 'job_id': item['job_id'], 'title': story['headline'],
                      'source': story['source_title'], 'url': story['source_url'],
                      'source_date': story['source_published_at'], 'generated_at': story['created_at'],
                      'captured_at': story['captured_at'], 'exclusion': item['exclusion'],
                      'assessment': story['assessment'], 'publication_status': item['publication_status'],
                      'ghost_status': item['ghost_status'], 'ghost_id': item['ghost_id']})
    jobs = db.execute('SELECT id,status,source_title,source_url,captured_at,created_at FROM newsletter_jobs WHERE status != %s ORDER BY id', ('complete',)).fetchall()
    digests = db.execute('SELECT id,status,ghost_id,mutation_pending,selection_inputs IS NOT NULL OR html IS NOT NULL AS has_saved_inputs FROM newsletter_digests ORDER BY id').fetchall()
    outbox = db.execute('SELECT story_id,status,ghost_status,ghost_id,delivered_at,mutation_pending,lease_until FROM newsletter_publications ORDER BY story_id').fetchall()
    migrations = db.execute("SELECT to_regclass('newsletter_migration_runs') AS table_name").fetchone()
print(json.dumps({'checks': checks, 'public_routes_privacy_checked': sorted(routes), 'privacy_failures': privacy_failures, 'flags': {'ghost_only': publication.ghost_only(), 'approval_required': os.environ['NEWSROOM_REQUIRE_APPROVAL'], 'origin': os.environ['GHOST_PUBLIC_URL'], 'generation_model': os.environ['LLM_MODEL']}, 'status': status.json(), 'ghost_posts': ghost, 'inventory_cutoff': report['cutoff'], 'eligible_ids': report['eligible_ids'], 'items': items, 'noncomplete_jobs': jobs, 'digests': digests, 'outbox': outbox, 'migration_ledger': migrations}, default=str, ensure_ascii=False, indent=2))
'''
result = subprocess.check_output([str(root / 'compose.sh'), 'exec', '-T', 'backend', 'python', '-'], input=code.encode())
(backup / 'rollout-evidence.json').write_bytes(result)
sys.stdout.buffer.write(result)
