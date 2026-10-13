"""Read-only checks on retained Ghost-only smoke; run once per active managed theme.

Run in the smoke backend with /checks mounted, existing smoke_state, and the
isolated GHOST_CONTENT_API_KEY in environment. Never prints either API key.
"""
import html
import json
import os
import re
from html.parser import HTMLParser
from urllib.parse import urlsplit

import httpx
from psycopg.conninfo import make_conninfo

from ghost_only_smoke import STATE, INTEGRATION_STATE, posts
from newsletter import publication
from smoke import UI


class Classes(HTMLParser):
    def __init__(self):
        super().__init__()
        self.articles = []
        self.body = set()

    def handle_starttag(self, tag, attrs):
        if tag == 'article':
            self.articles.append(set(dict(attrs).get('class', '').split()))
        if tag == 'body':
            self.body = set(dict(attrs).get('class', '').split())


def check():
    assert os.environ.get('APP_TOKEN') == 'smoke-token'
    assert os.environ['DATABASE_URL'].endswith('@database:5432/newsroom')
    state = json.loads(STATE.read_text())
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'],
        options='-csearch_path=' + state['schema'])
    os.environ['GHOST_ADMIN_API_KEY'] = json.loads(INTEGRATION_STATE.read_text())['key']
    post = posts(state['ids'][1])[0]
    assert post['status'] == 'published'
    internal = [t for story_id in state['ids'] for t in posts(story_id)[0]['tags']
                if t['visibility'] == 'internal']
    assert any(t['slug'].startswith('jev-original-snapshot-') for t in internal)
    public = [t for t in post['tags'] if t['visibility'] == 'public']
    assert public, 'Retained fixture must exercise public tags'
    key = os.environ['GHOST_CONTENT_API_KEY']
    assert key
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        post = publication.request(client, 'GET', post['id'] + '/', params={'include': 'tags,authors'})[0]
        paths = ['/', urlsplit(post['url']).path, '/rss/']
        paths += ['/tag/' + t['slug'] + '/' for t in public]
        paths += ['/author/' + a['slug'] + '/' for a in post['authors']]
        for path in paths:
            response = client.get(UI + path)
            assert response.status_code == 200, (path, response.status_code)
            text = html.unescape(response.text)
            assert 'jev-original-snapshot-' not in text, path
            assert all(t['slug'] not in text and t['name'] not in text for t in internal), path
            if path != '/rss/':
                metadata = re.findall(r'<meta\b[^>]*>', text)
                structured = re.findall(r'<script\b[^>]*application/ld\+json[^>]*>(.*?)</script>', text, re.S)
                assert metadata and structured, path
                for data in structured:
                    json.loads(data)
                parsed = Classes()
                parsed.feed(text)
                assert any('post' in classes for classes in parsed.articles), path
                if path == '/':
                    route_class = 'home-template'
                elif path == paths[1]:
                    route_class = 'post-template'
                elif path.startswith('/author/'):
                    route_class = 'author-template'
                    assert 'author-' + path.split('/')[2] in parsed.body
                else:
                    route_class = 'tag-template'
                    assert 'tag-' + path.split('/')[2] in parsed.body
                assert route_class in parsed.body, (path, parsed.body)
                if path == paths[1]:
                    article = next(c for c in parsed.articles if 'single' in c)
                    expected = {'post', 'single', *('tag-' + t['slug'] for t in public)}
                    if not post['feature_image']:
                        expected.add('no-image')
                    if post['featured']:
                        expected.add('featured')
                    assert article == expected, (article, expected)
                    assert {'tag-' + t['slug'] for t in public} <= parsed.body
                styles = re.findall(r'<link\b[^>]*href="([^"]+)"[^>]*>', response.text)
                styles = [s for s in styles if '.css' in s]
                assert styles, path
                for style in styles:
                    css = client.get(UI + urlsplit(html.unescape(style)).path)
                    assert css.status_code == 200 and css.content, style
                    assert 'jev-original-snapshot-' not in css.text, style
            print('PASS: public HTML/classes, metadata, JSON-LD/CSS or RSS ' + path, flush=True)

        routes = ['posts/' + post['id'] + '/?include=tags', 'posts/?include=tags',
                  'tags/', 'tags/?filter=visibility:internal']
        routes += ['tags/slug/' + t['slug'] + '/' for t in internal]
        routes += ['posts/?filter=tag:' + t['slug'] for t in internal]
        roots = ['/ghost/api/content', '/ghost/api/content/', '/GHOST/API/CONTENT/',
                 '/%67host/%61pi/%63ontent/', '/ghost%2fapi%2fcontent/',
                 '/ghost/api/content%2F', '/ghost/api/content//',
                 '//ghost//api//content//', '/ghost/api/./content/',
                 '/ghost/api/admin/../content/', '/ghost/api/%2e/content/',
                 '/ghost/api/admin/%2e%2e/content/', '/ghost/api/%2563ontent/']
        roots += ['/ghost/api/' + version + '/content' + suffix
                  for version in ('v2', 'v3', 'v4', 'canary') for suffix in ('', '/')]
        roots += ['/ghost/api/%76%32/%63ontent/', '/GHOST/API/V3/CONTENT/',
                  '/ghost/api/v4%2Fcontent/', '/ghost/api/canary/admin/%2e%2e/content/']
        checked = 0
        for method in ('GET', 'HEAD', 'POST', 'OPTIONS'):
            for root in roots:
                variants = [root] if not root.endswith('/') else [root + r for r in routes]
                for path in variants:
                    separator = '&' if '?' in path else '?'
                    # raw_path preserves dot segments and percent escapes on the wire.
                    url = httpx.URL(UI).copy_with(raw_path=(path + separator + 'key=' + key).encode())
                    response = client.request(method, url)
                    assert response.status_code == 404, (method, path, response.status_code)
                    assert 'jev-original-snapshot-' not in response.text, path
                    checked += 1
        print(f'PASS: {checked} Content API includes/listings/slug/filter, encoded/case/slash/dot requests; GET/HEAD/POST/OPTIONS denied', flush=True)

        _, admin_key, origin = publication.configuration()
        response = client.get(UI + '/ghost/api/admin/posts/' + post['id'] + '/',
            headers=publication.ghost_headers(admin_key, origin), params={'include': 'tags'})
        assert response.status_code == 200, ('staff Admin API', response.status_code)
        assert response.json()['posts'][0]['tags'] == post['tags']
        assert client.get(UI + '/ghost/').status_code == 200
        print('PASS: staff dashboard and authenticated public-boundary Admin API retain internal tags', flush=True)


if __name__ == '__main__':
    check()
