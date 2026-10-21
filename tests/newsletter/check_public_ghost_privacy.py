"""Read-only public-news boundaries and Content API checks on retained smoke.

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
        self.links = set()
        self.headings = []
        self.heading = None

    def handle_starttag(self, tag, attrs):
        if tag == 'article':
            self.articles.append(set(dict(attrs).get('class', '').split()))
        if tag == 'body':
            self.body = set(dict(attrs).get('class', '').split())
        if tag == 'a' and dict(attrs).get('href'):
            self.links.add(urlsplit(dict(attrs)['href']).path)
        if tag == 'h1':
            self.heading = []

    def handle_data(self, data):
        if self.heading is not None:
            self.heading.append(data)

    def handle_endtag(self, tag):
        if tag == 'h1' and self.heading is not None:
            self.headings.append(''.join(self.heading).strip())
            self.heading = None


def check():
    assert os.environ.get('APP_TOKEN') == 'smoke-token'
    assert os.environ['DATABASE_URL'].endswith('@database:5432/epinews')
    state = json.loads(STATE.read_text())
    os.environ['DATABASE_URL'] = make_conninfo(os.environ['DATABASE_URL'],
        options='-csearch_path=' + state['schema'])
    os.environ['GHOST_ADMIN_API_KEY'] = json.loads(INTEGRATION_STATE.read_text())['key']
    post = posts(state['ids'][1])[0]
    assert post['status'] == 'published'
    key = os.environ['GHOST_CONTENT_API_KEY']
    assert key
    with httpx.Client(timeout=30, follow_redirects=False) as client:
        issues = publication.request(client, 'GET', '', params={'filter': 'status:published+type:post+tag:weekly-newsletter',
            'order': 'published_at DESC', 'limit': 'all', 'formats': 'html', 'include': 'tags,authors'})
        individuals = publication.request(client, 'GET', '', params={'filter': 'status:published+type:post+tag:-weekly-newsletter',
            'limit': 'all', 'formats': 'html', 'include': 'tags,authors'})
        assert any(p['id'] == post['id'] for p in individuals), 'Retained fixture must exercise a public published article'
        internal = {t['slug']: t for p in [*individuals, *issues] for t in p['tags'] if t['visibility'] == 'internal'}
        internal = list(internal.values())
        assert any(t['slug'].startswith('jev-original-snapshot-') for t in internal)
        assert any(t['visibility'] == 'public' for p in individuals for t in p['tags']), 'Fixture must exercise topic archives'

        private = {'/rss/', '/feed/', '/sitemap.xml', '/sitemap-posts.xml', '/sitemap-pages.xml',
            '/sitemap-tags.xml', '/sitemap-authors.xml', '/llms.txt', '/llms-full.txt', '/robots.txt',
            '/page/2/', '/search/', '/p/preview-token/', '/tag/weekly-newsletter/rss/'}
        for individual in individuals:
            path = urlsplit(individual['url']).path
            private.update((path + 'amp/', '/r/' + individual['id'] + '/', '/p/' + individual['uuid'] + '/'))
            for tag in individual['tags']:
                private.update(('/tag/' + tag['slug'] + '/', '/tag/' + tag['slug'] + '/rss/'))
        for item in [*individuals, *issues]:
            for author in item['authors']:
                private.update(('/author/' + author['slug'] + '/', '/author/' + author['slug'] + '/rss/'))
        for method in ('GET', 'HEAD', 'POST', 'OPTIONS'):
            for index, path in enumerate(sorted(private)):
                response = client.request(method, httpx.URL(UI).copy_with(raw_path=path.encode()))
                assert response.status_code == 404, ('private surface', method, index, response.status_code)
                assert 'jev-original-snapshot-' not in response.text
                assert all(t['slug'] not in response.text and t['name'] not in response.text for t in internal)
        print(f'PASS: {len(private) * 4} private preview/AMP/short-link/topic/author/feed/sitemap/discovery requests denied; GET/HEAD/POST/OPTIONS', flush=True)

        def public_page(path, route_class):
            response = client.get(UI + path)
            assert response.status_code == 200, (path, response.status_code)
            text = html.unescape(response.text)
            assert 'jev-original-snapshot-' not in text, path
            # Uploaded image filenames historically contain the delivery identity;
            # public media is allowed; this theme omits tag labels/classes/metadata.
            tag_text = re.sub(r'/content/images/[^\s"\'<>]+', '', text)
            assert all(t['slug'] not in tag_text and t['name'] not in tag_text for t in internal), path
            metadata = re.findall(r'<meta\b[^>]*>', response.text)
            structured = re.findall(r'<script\b[^>]*application/ld\+json[^>]*>(.*?)</script>', response.text, re.S)
            assert metadata and structured, path
            for data in structured:
                json.loads(data)
            parsed = Classes()
            parsed.feed(response.text)
            if route_class:
                assert route_class in parsed.body, (path, parsed.body)
            styles = re.findall(r'<link\b[^>]*href="([^"]+)"[^>]*>', response.text)
            styles = [s for s in styles if '.css' in s]
            assert styles, path
            for style in styles:
                css = client.get(UI + urlsplit(html.unescape(style)).path)
                assert css.status_code == 200 and css.content, 'Shared theme CSS must remain public'
                assert 'jev-original-snapshot-' not in css.text
            return parsed, text

        for individual in individuals:
            public_page(urlsplit(individual['url']).path, 'post-template')
        print(f'PASS: {len(individuals)} human-published articles expose no internal Jev or identity tags', flush=True)
        redirect = client.get(UI + '/')
        assert redirect.status_code == 301 and redirect.headers['location'] == '/news/'
        weekly, text = public_page('/weekly-newsletter/', None)
        assert 'النشرة الوبائية الاسبوعية' in text and 'النشرات السابقة' in text
        assert '/weekly-newsletter/' in weekly.links
        if issues:
            newest = max(p['published_at'] for p in issues)
            assert any(p['title'] in weekly.headings for p in issues if p['published_at'] == newest), 'Weekly page must display latest published issue'
            assert any('single' in classes for classes in weekly.articles), 'Weekly page must display a complete issue'
            pending, visited, links = ['/tag/weekly-newsletter/'], set(), set()
            while pending:
                path = pending.pop()
                if path in visited:
                    continue
                visited.add(path)
                assert len(visited) <= len(issues) + 1, 'Archive pagination must be bounded by actual issues'
                parsed, _ = public_page(path, 'tag-template')
                assert 'tag-weekly-newsletter' in parsed.body
                links.update(parsed.links)
                pending.extend(link for link in parsed.links if link not in visited and
                    re.fullmatch(r'/tag/weekly-newsletter/(?:page/[1-9]\d*/)?', link))
            assert {urlsplit(p['url']).path for p in issues} <= links, 'Archive must link every published weekly issue'
            for issue in issues:
                parsed, _ = public_page(urlsplit(issue['url']).path, 'post-template')
                assert issue['title'] in parsed.headings
                assert any('single' in classes for classes in parsed.articles)
            print(f'PASS: latest published issue at /weekly-newsletter/; {len(issues)} public weekly issues across {len(visited)} archive pages; HTML/classes/metadata/JSON-LD/shared CSS omit internal tags', flush=True)
        else:
            assert 'لم تُنشر نشرة بعد' in text, 'Weekly page must show the genuine empty state'
            assert client.get(UI + '/tag/weekly-newsletter/').status_code == 404
            print('PASS: genuine empty latest weekly page and legitimate HTTP 404 weekly archive; metadata/JSON-LD/shared CSS omit internal tags', flush=True)

        # Internal tags may be returned by native Ghost; they are not private.
        roots = ['/ghost/api/content/'] + ['/ghost/api/' + version + '/content/'
                 for version in ('v2', 'v3', 'v4', 'canary')]
        nonpublic = publication.request(client, 'GET', '', params={'filter': 'status:[draft,scheduled]+type:post',
            'limit': 'all'})
        checked = 0
        for root in roots:
            for hidden in nonpublic:
                response = client.get(UI + root + 'posts/slug/' + hidden['slug'] + '/', params={'key': key})
                assert response.status_code == 404, ('Nonpublic Content API lookup', hidden['status'], response.status_code)
            response = client.get(UI + root + 'posts/slug/epinews-missing-content-api-fixture/', params={'key': key})
            assert response.status_code == 404, 'Missing/deleted identities are not fabricated'
            for tail in ['posts/' + post['id'] + '/', 'posts/slug/' + post['slug'] + '/']:
                response = client.get(UI + root + tail, params={'key': key, 'include': 'tags,authors'})
                assert response.status_code == 200, ('Content API lookup', root, response.status_code)
                assert response.json()['posts'][0]['id'] == post['id']
                checked += 1
            for tag_filter, expected in [('tag:weekly-newsletter', issues), ('tag:-weekly-newsletter', individuals)]:
                page, found = 1, set()
                while page:
                    response = client.get(UI + root + 'posts/', params={'key': key, 'include': 'tags',
                        'filter': tag_filter, 'limit': 2, 'page': page, 'order': 'published_at desc'})
                    assert response.status_code == 200, ('Content API listing', root, response.status_code)
                    data = response.json()
                    ids = {p['id'] for p in data['posts']}
                    assert not found & ids, 'Pagination repeats identities'
                    found.update(ids)
                    page = data['meta']['pagination']['next']
                    checked += 1
                    assert checked < 10000, 'Pagination must terminate'
                assert found == {p['id'] for p in expected}, 'Only currently published posts match the weekly filter'
            assert client.get(UI + root + 'posts/').status_code in (401, 403)
            assert client.post(UI + root + 'posts/', params={'key': key}, json={'posts': []}).status_code >= 400
        print(f'PASS: {checked} native Content API published lookups, weekly filters and pagination; missing keys and mutations rejected', flush=True)

        _, admin_key, origin = publication.configuration()
        response = client.get(UI + '/ghost/api/admin/posts/' + post['id'] + '/',
            headers=publication.ghost_headers(admin_key, origin), params={'include': 'tags'})
        assert response.status_code == 200, ('staff Admin API', response.status_code)
        expected = next(p for p in individuals if p['id'] == post['id'])
        assert response.json()['posts'][0]['tags'] == expected['tags']
        for issue in issues:
            response = client.get(UI + '/ghost/api/admin/posts/' + issue['id'] + '/',
                headers=publication.ghost_headers(admin_key, origin), params={'include': 'tags'})
            assert response.status_code == 200, ('newsletter Admin API', response.status_code)
            assert response.json()['posts'][0]['tags'] == issue['tags']
        assert client.get(UI + '/ghost/').status_code == 200
        print('PASS: staff dashboard and authenticated public-boundary Admin API retain internal tags', flush=True)


if __name__ == '__main__':
    check()
