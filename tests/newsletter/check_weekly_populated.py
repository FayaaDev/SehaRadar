"""Populated real-Ghost acceptance; exclusively the retained epinews-smoke stack."""
import html
import json
import os
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from fixture import PNG
from newsletter import publication
from newsletter.digest import GhostText


def text(markup):
    parser = GhostText()
    parser.feed(markup)
    return ' '.join(''.join(parser.parts).split())


class Links(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.links = []
        self.link = None
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        if tag == 'a':
            attrs = dict(attrs)
            self.link = [urlsplit(attrs.get('href', '')).path, '']
            self.label = attrs.get('aria-label', '')

    def handle_data(self, data):
        if self.link is not None:
            self.link[1] += data

    def handle_endtag(self, tag):
        if tag == 'a' and self.link is not None:
            self.links.append((self.link[0], ' '.join((self.label or self.link[1]).split())))
            self.link = None


def main(markup):
    found = re.search(r'<main\b[^>]*>(.*?)</main>', markup, re.S)
    assert found, 'Public page must contain main content'
    return found[1]


def navigation(markup):
    expected = [('/news/', 'اخبار'), ('/weekly-newsletter/', 'النشرة الوبائية الاسبوعية'),
                ('/tag/weekly-newsletter/', 'النشرات السابقة')]
    menus = [Links(nav).links for nav in re.findall(r'<nav\b[^>]*>(.*?)</nav>', markup, re.S)]
    menus = [links for links in menus if expected[0] in links]
    assert menus and all(links == expected for links in menus), ('Three-tab navigation order', menus)


def privacy(markup, posts):
    decoded = html.unescape(markup)
    assert 'data-key=' not in decoded and 'jev-original-snapshot-' not in decoded
    for post in posts:
        for tag in post['tags']:
            if tag['visibility'] == 'internal':
                assert tag['slug'] not in decoded and tag['name'] not in decoded, 'Internal tag exposed'


def news(admin, anon, base):
    # Called only after run's smoke guards and native disposable-owner login.
    inventory = publication.request(admin, 'GET', '', params={'filter': 'status:[published,draft,scheduled]',
        'formats': 'html', 'include': 'tags,authors', 'limit': 'all', 'order': 'published_at desc'})
    original = {p['id']: (p['status'], p['updated_at']) for p in inventory}
    created = []
    try:
        def create(status, index=0):
            payload = {'title': f'Public news acceptance {status} {uuid4().hex}',
                       'html': '<p>Disposable guarded public news fixture.</p>', 'status': status}
            if status in ('published', 'scheduled'):
                offset = timedelta(days=7) if status == 'scheduled' else -timedelta(days=30, minutes=index)
                payload['published_at'] = (datetime.now(timezone.utc) + offset).isoformat()
            post = publication.request(admin, 'POST', '', params={'source': 'html', 'include': 'tags,authors'},
                                       json={'posts': [payload]})[0]
            created.append(post['id'])
            return post

        for status in ('draft', 'scheduled'):
            if not any(p['status'] == status for p in inventory):
                inventory.append(create(status))
        themes = admin.get(base + '/ghost/api/admin/themes/')
        assert themes.status_code == 200, ('Read active theme', themes.status_code)
        active = next(t for t in themes.json()['themes'] if t['active'])
        page_size = active['package']['config']['posts_per_page']
        assert isinstance(page_size, int) and 0 < page_size <= 50, 'Bound disposable pagination fixtures'
        articles = [p for p in inventory if p['status'] == 'published' and
                    not any(t['slug'] == 'weekly-newsletter' for t in p['tags'])]
        for index in range(max(0, page_size + 1 - len(articles))):
            inventory.append(create('published', index))
        same_day = (datetime.now(timezone.utc) - timedelta(days=30)).replace(hour=0, minute=0, second=0, microsecond=0)

        def publish_same_day():
            draft = create('draft')
            return publication.request(admin, 'PUT', draft['id'] + '/', params={'source': 'html', 'include': 'tags,authors'},
                                       json={'posts': [{'updated_at': draft['updated_at'], 'status': 'published',
                                                       'published_at': same_day.isoformat()}]})[0]

        earlier_same_day = publish_same_day()
        later_same_day = publish_same_day()
        # Re-read authoritative publication dates, including any disposable fixtures.
        inventory = publication.request(admin, 'GET', '', params={'filter': 'status:[published,draft,scheduled]',
            'formats': 'html', 'include': 'tags,authors', 'limit': 'all', 'order': 'published_at desc, updated_at desc'})
        articles = [p for p in inventory if p['status'] == 'published' and
                    not any(t['slug'] == 'weekly-newsletter' for t in p['tags'])]
        expected = [urlsplit(p['url']).path for p in articles]
        assert expected.index(urlsplit(later_same_day['url']).path) < expected.index(urlsplit(earlier_same_day['url']).path)
        published_at = {urlsplit(p['url']).path: p['published_at'] for p in articles}
        excluded = [p for p in inventory if p not in articles]
        visited, seen, path = set(), [], '/news/'
        while path:
            assert path not in visited and len(visited) < len(articles), 'News pagination loop'
            visited.add(path)
            response = anon.get(base + path)
            assert response.status_code == 200, (path, response.status_code)
            assert 'private, no-store' in response.headers['cache-control']
            navigation(response.text)
            privacy(response.text, inventory)
            content = main(response.text)
            links = Links(content).links
            paths = [href for href, _ in links]
            page_posts = list(dict.fromkeys(href for href in paths if href in expected))
            assert page_posts, ('Populated news page', path)
            dates = [published_at[href] for href in seen + page_posts]
            assert dates == sorted(dates, reverse=True), 'News must follow published_at desc'
            for post in articles:
                if urlsplit(post['url']).path in page_posts:
                    assert (urlsplit(post['url']).path, ' '.join(post['title'].split())) in links, ('News title/link missing', post['title'], links)
            for post in excluded:
                assert urlsplit(post['url']).path not in paths and text(post['title']) not in text(content), 'Private/weekly post in news main'
            seen.extend(page_posts)
            next_page = '/news/page/' + str(len(visited) + 1) + '/'
            path = next_page if next_page in paths else None
        assert len(seen) == len(expected) and set(seen) == set(expected) and len(visited) >= 2, 'News pagination must include every published nonweekly post once'
        for post in inventory:
            path = urlsplit(post['url']).path
            if post['status'] in ('draft', 'scheduled'):
                assert anon.get(base + path).status_code == 404, ('Private unpublished URL', post['status'], path)
            elif post in articles:
                response = anon.get(base + path)
                assert response.status_code == 200 and text(post['title']) in text(main(response.text))
                assert text(post['html']) in text(main(response.text)), 'Public article body truncated'
                privacy(response.text, inventory)
                navigation(response.text)
        print(f'PASS: {len(articles)} anonymous full news articles; {len(visited)} chronological news pages; weekly/draft/scheduled exclusion; unpublished URLs private; internal tags hidden', flush=True)
    finally:
        ghost_base, key, origin = publication.configuration()
        failures = []
        for post_id in created:
            try:
                response = admin.delete(ghost_base + '/ghost/api/admin/posts/' + post_id + '/',
                                        headers=publication.ghost_headers(key, origin))
                if response.status_code != 204:
                    failures.append(post_id)
            except httpx.HTTPError:
                failures.append(post_id)
        assert not failures, 'Disposable news fixture cleanup failed'
        remaining = publication.request(admin, 'GET', '', params={'filter': 'status:[published,draft,scheduled]',
            'limit': 'all'})
        assert {p['id']: (p['status'], p['updated_at']) for p in remaining} == original, 'Existing posts must remain unchanged; disposable posts must be removed'


def run():
    assert os.environ.get('APP_TOKEN') == 'smoke-token'
    assert os.environ['GHOST_PUBLIC_URL'] == 'http://localhost:19080'
    assert os.environ['GHOST_API_URL'] == 'http://ghost:2368'
    state = json.loads(Path('/home/epinews/ghost-smoke.json').read_text())
    os.environ.update(GHOST_PUBLISHING_ENABLED='true', GHOST_ADMIN_API_KEY=state['key'])
    origin = os.environ['GHOST_PUBLIC_URL']
    base = 'http://ui:8080'
    headers = {'Origin': origin, 'Host': 'localhost:19080'}
    with httpx.Client(timeout=60, headers=headers) as admin, httpx.Client(timeout=60) as anon:
        posts = publication.request(admin, 'GET', '', params={'filter': 'status:published',
            'formats': 'html,lexical', 'include': 'tags,authors', 'limit': 'all', 'order': 'published_at desc'})
        issues = [p for p in posts if any(t['slug'] == 'weekly-newsletter' for t in p['tags'])]
        articles = [p for p in posts if p not in issues]
        assert len(issues) >= 2 and articles, 'Populated issues and articles required'
        root = anon.get(base + '/')
        assert root.status_code == 301 and root.headers['location'] == '/news/'
        weekly = anon.get(base + '/weekly-newsletter/')
        archive = anon.get(base + '/tag/weekly-newsletter/')
        assert weekly.status_code == archive.status_code == 200
        assert issues[0]['title'] in weekly.text
        assert issues[0]['html'] in weekly.text, 'Latest weekly page must include the complete issue'
        assert not re.search(r'<div\b[^>]*class="[^"]*\bcover\b', weekly.text), 'Home cover must not overlay the weekly issue'
        assert 'private, no-store' in weekly.headers['cache-control']
        for response in [weekly, archive]:
            assert 'النشرة الوبائية الاسبوعية' in response.text and 'النشرات السابقة' in response.text
            assert 'مسودة الاسبوع' not in response.text and 'الرئيسية' not in response.text
            assert 'data-key=' not in response.text
            navigation(response.text)
            privacy(response.text, posts)
        for issue in issues:
            path = urlsplit(issue['url']).path
            assert path in archive.text, ('Archive missing issue', path)
            page = anon.get(base + path)
            assert page.status_code == 200 and issue['title'] in page.text
            assert text(issue['html']) in text(page.text), 'Public issue truncated Ghost content'
            navigation(page.text)
            privacy(page.text, posts)
            for tag in issue['tags']:
                if tag['visibility'] == 'internal':
                    assert tag['slug'] not in page.text, 'Internal identity tag exposed'
            # Every full edited article body in the retained revision must reach the public issue.
            retained = json.loads(Path('/home/epinews/digest-revision-smoke.json').read_text())
            if issue['id'] == retained['issue_id']:
                for story in retained['inputs']['stories']:
                    assert story['headline'] in page.text
                    assert story['source_url'] in page.text, 'Original source link missing'
                    for paragraph in story['body'].split('\n\n'):
                        assert paragraph in page.text, 'Full source article missing from public issue'
        print(f'PASS: permanent root redirect to news; newest published weekly page; archive and {len(issues)} issue URLs; full retained article inclusion; three public navigation tabs', flush=True)

        denied = ['/rss/', '/sitemap.xml', '/sitemap-posts.xml', '/sitemap-pages.xml',
                  '/sitemap-tags.xml', '/sitemap-authors.xml', '/robots.txt', '/llms.txt', '/llms-full.txt',
                  '/tag/health/', '/page/2/', '/members/api/site/', '/ghost/api/content/posts/',
                  '/ghost/api/v2/content/posts/', '/ghost/api/v3/content/posts/',
                  '/ghost/api/v4/content/posts/', '/ghost/api/canary/content/posts/',
                  '/GHOST/API/v3/CONTENT/posts/', '/ghost/api/content/posts/?key=smoke&include=tags,authors']
        for post in articles:
            denied += ['/p/' + post['uuid'] + '/',
                       '/' + post['slug'] + '/amp/', '/r/' + post['id'] + '/']
            denied += ['/tag/' + t['slug'] + '/' for t in post['tags']]
            denied += ['/author/' + a['slug'] + '/' for a in post['authors']]
        for route in set(denied):
            response = anon.get(base + route)
            assert response.status_code == 404, (route, response.status_code)
        for route in ['/ghost/api/admin/db/', '/ghost/api/admin/posts/?formats=html',
                      '/ghost/api/admin/users/', '/ghost/api/admin/tags/']:
            assert anon.get(base + route).status_code in (401, 403), route
        private = ['/ghost/staff-weekly/', '/ghost/staff-data/', '/ghost/staff-weekly/data?page=1',
                   '/api/staff/weekly', '/ghost/staff-preview/' + articles[0]['slug'] + '/']
        for route in private:
            for cookie in ['', 'ghost-admin-api-session=forged; ghost-admin-toolbar=forged']:
                assert anon.get(base + route, headers={'Cookie': cookie}).status_code == 410, route
        print(f'PASS: anonymous privacy with {len(articles)} published articles; token/AMP/short URLs, tags/authors, feeds/sitemaps, Content APIs and exports denied; staff workspace retired', flush=True)

        # Known disposable credentials belong only to the guarded existing smoke-owner fixture.
        password = re.search(r"password.hash\('([^']+)'\)", Path('/checks/ghost_owner_fixture.cjs').read_text())[1]
        response = admin.post(base + '/ghost/api/admin/session/', json={
            'username': 'owner@example.test', 'password': password})
        assert response.status_code == 201, ('Native smoke staff login', response.status_code)
        news(admin, anon, base)
        for route in private[:3]:
            response = admin.get(base + route)
            assert response.status_code == 410, (route, response.status_code)
            assert 'private, no-store' in response.headers['cache-control']
        preview = admin.get(base + '/ghost/staff-preview/' + articles[0]['slug'] + '/')
        assert preview.status_code == 410
        assert 'noindex' in preview.headers['x-robots-tag']
        editor = admin.get(base + '/ghost/api/admin/posts/' + articles[0]['id'] + '/?formats=lexical')
        assert editor.status_code == 200 and editor.json()['posts'][0]['lexical']
        print('PASS: native staff login, retired workspace/data/preview and authenticated editor read', flush=True)

        uploaded = admin.post(base + '/ghost/api/admin/images/upload/', files={
            'file': ('weekly-acceptance.png', PNG + b'\0' * 150000, 'image/png')})
        assert uploaded.status_code == 201, ('Actual native image upload', uploaded.status_code)
        image_url = uploaded.json()['images'][0]['url']
        assert image_url.startswith(origin + '/content/images/'), 'Upload origin mismatch'
        image = anon.get(base + urlsplit(image_url).path)
        assert image.status_code == 200 and image.content.startswith(b'\x89PNG\r\n\x1a\n')
        oversized = admin.post(base + '/ghost/api/admin/images/upload/', files={
            'file': ('oversized.png', PNG + b'\0' * (50 * 1024 * 1024), 'image/png')})
        assert oversized.status_code == 413, ('50 MiB upload boundary', oversized.status_code)
        admin.delete(base + '/ghost/api/admin/session/')
        print('PASS: actual native image upload larger than 128 KiB; canonical smoke origin; anonymous uploaded asset; 50 MiB boundary rejects oversize', flush=True)


if __name__ == '__main__':
    run()
