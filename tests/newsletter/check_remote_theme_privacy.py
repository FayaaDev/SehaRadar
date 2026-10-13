"""Read-only public-boundary evidence, run in configured backend; never prints API keys/tags.

Use inventory mode before rollout; verify mode asserts privacy. Supply a valid
GHOST_CONTENT_API_KEY privately to this process, not persisted configuration.
"""
import hashlib
import html
import json
import os
import re
import sys
from urllib.parse import urlsplit

import httpx
from newsletter import publication

base, key, origin = publication.configuration()
headers = {'Host': origin.netloc}
ui = 'http://ui:8080'
content_key = os.environ['GHOST_CONTENT_API_KEY']
assert content_key
failures = []
styles = {}
checks = {}
with httpx.Client(timeout=30, follow_redirects=False) as client:
    posts = publication.request(client, 'GET', '', params={'include': 'tags,authors', 'formats': 'html', 'limit': 'all'})
    assert posts
    # Authenticate through the public boundary too; tags must remain staff-visible.
    admin = client.get(ui + '/ghost/api/admin/posts/', headers=publication.ghost_headers(key, origin),
        params={'include': 'tags,authors', 'formats': 'html', 'limit': 'all'})
    assert admin.status_code == 200
    assert admin.json()['posts'] == posts
    assert client.get(ui + '/ghost/', headers=headers).status_code == 200
    internal = [t for p in posts for t in p['tags'] if t['visibility'] == 'internal']
    assert internal, 'Actual identity tags must exercise privacy'
    fingerprint = hashlib.sha256(json.dumps(sorted(posts, key=lambda p: p['id']), sort_keys=True).encode()).hexdigest()
    routes = {'/', '/rss/'}
    for post in posts:
        if post['status'] == 'published':
            routes.add(urlsplit(post['url']).path)
            routes.update('/tag/' + t['slug'] + '/' for t in post['tags'] if t['visibility'] == 'public')
            routes.update('/author/' + a['slug'] + '/' for a in post['authors'])
    for route in sorted(routes):
        response = client.get(ui + route, headers=headers)
        assert response.status_code == 200, (route, response.status_code)
        text = html.unescape(response.text)
        if 'jev-original-snapshot-' in text or any(t['slug'] in text or t['name'] in text for t in internal):
            failures.append(route)
        if route != '/rss/':
            assert re.findall(r'<meta\b[^>]*>', text), route
            structured = re.findall(r'<script\b[^>]*application/ld\+json[^>]*>(.*?)</script>', text, re.S)
            assert structured, route
            for value in structured:
                json.loads(value)
            links = re.findall(r'<link\b[^>]*href="([^"]+)"[^>]*>', response.text)
            css_paths = {urlsplit(html.unescape(link)).path for link in links if '.css' in link}
            assert css_paths, route
            for path in css_paths:
                if path not in styles:
                    css = client.get(ui + path, headers=headers)
                    assert css.status_code == 200 and css.content, path
                    assert 'jev-original-snapshot-' not in css.text, path
                    styles[path] = hashlib.sha256(css.content).hexdigest()
        checks[route] = 200
    native = client.get(base + '/ghost/api/content/posts/',
        headers=headers, params={'key': content_key, 'include': 'tags', 'limit': '1'})
    assert native.status_code == 200, 'Content key must be valid on private Ghost network'
    tails = ['posts/?include=tags', 'tags/', 'tags/?filter=visibility:internal']
    tails += ['posts/' + p['id'] + '/?include=tags' for p in posts if p['status'] == 'published']
    tails += ['tags/slug/' + t['slug'] + '/' for t in internal]
    tails += ['posts/?filter=tag:' + t['slug'] for t in internal]
    roots = ['/ghost/api/content', '/ghost/api/content/', '/GHOST/API/CONTENT/',
             '/%67host/%61pi/%63ontent/', '/ghost%2fapi%2fcontent/',
             '//ghost//api//content//', '/ghost/api/admin/%2e%2e/content/',
             '/ghost/api/content%2F', '/ghost/api/content//', '/ghost/api/%2563ontent/']
    roots += ['/ghost/api/' + version + '/content' + suffix
              for version in ('v2', 'v3', 'v4', 'canary') for suffix in ('', '/')]
    roots += ['/ghost/api/%76%32/%63ontent/', '/GHOST/API/V3/CONTENT/', '/ghost/api/v4%2Fcontent/']
    api_requests = 0
    for method in ('GET', 'HEAD', 'POST', 'OPTIONS'):
        for root in roots:
            for path in [root] if not root.endswith('/') else [root + tail for tail in tails]:
                separator = '&' if '?' in path else '?'
                url = httpx.URL(ui).copy_with(raw_path=(path + separator + 'key=' + content_key).encode())
                response = client.request(method, url, headers=headers)
                assert response.status_code == 404, (method, 'Content API variant', response.status_code)
                assert 'jev-original-snapshot-' not in response.text
                api_requests += 1
print(json.dumps({'post_count': len(posts), 'posts_sha256': fingerprint,
    'internal_tag_count': len(internal), 'public_checks': checks,
    'privacy_failures': failures, 'served_css_sha256': styles,
    'content_api_denied_requests': api_requests, 'staff_admin_dashboard': 'passed',
    'private_content_key_valid': True}, indent=2))
if sys.argv[1] != 'inventory':
    assert not failures, 'Internal tags exposed on public routes'
