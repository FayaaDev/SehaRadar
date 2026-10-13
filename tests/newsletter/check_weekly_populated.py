"""Populated real-Ghost acceptance; exclusively the retained epinews-smoke stack."""
import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from fixture import PNG
from newsletter import publication
from newsletter.digest import GhostText


def text(markup):
    parser = GhostText()
    parser.feed(markup)
    return ' '.join(''.join(parser.parts).split())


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
        archive = anon.get(base + '/tag/weekly-newsletter/')
        assert root.status_code == archive.status_code == 200
        assert issues[0]['title'] in root.text
        assert issues[0]['html'] in root.text, 'Latest root must include the complete issue'
        assert not re.search(r'<div\b[^>]*class="[^"]*\bcover\b', root.text), 'Home cover must not overlay the weekly issue'
        assert 'private, no-store' in root.headers['cache-control']
        for response in [root, archive]:
            assert 'النشرة الوبائية الاسبوعية' in response.text and 'النشرات السابقة' in response.text
            assert 'مسودة الاسبوع' not in response.text and 'الرئيسية' not in response.text
            assert 'data-key=' not in response.text
        for issue in issues:
            path = urlsplit(issue['url']).path
            assert path in archive.text, ('Archive missing issue', path)
            page = anon.get(base + path)
            assert page.status_code == 200 and issue['title'] in page.text
            assert text(issue['html']) in text(page.text), 'Public issue truncated Ghost content'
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
        print(f'PASS: newest published root; archive and {len(issues)} issue URLs; full retained article inclusion; two public navigation tabs', flush=True)

        denied = ['/rss/', '/sitemap.xml', '/sitemap-posts.xml', '/sitemap-pages.xml',
                  '/sitemap-tags.xml', '/sitemap-authors.xml', '/robots.txt', '/llms.txt', '/llms-full.txt',
                  '/tag/health/', '/page/2/', '/members/api/site/', '/ghost/api/content/posts/',
                  '/ghost/api/v2/content/posts/', '/ghost/api/v3/content/posts/',
                  '/ghost/api/v4/content/posts/', '/ghost/api/canary/content/posts/',
                  '/GHOST/API/v3/CONTENT/posts/', '/ghost/api/content/posts/?key=smoke&include=tags,authors']
        for post in articles:
            denied += [urlsplit(post['url']).path, '/p/' + post['uuid'] + '/',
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
                assert anon.get(base + route, headers={'Cookie': cookie}).status_code == 401, route
        print(f'PASS: anonymous privacy with {len(articles)} published articles; direct/token/AMP/short URLs, tags/authors, feeds/sitemaps, Content APIs and exports denied; forged staff cookies denied', flush=True)

        # Known disposable credentials belong only to the guarded existing smoke-owner fixture.
        password = re.search(r"password.hash\('([^']+)'\)", Path('/checks/ghost_owner_fixture.cjs').read_text())[1]
        response = admin.post(base + '/ghost/api/admin/session/', json={
            'username': 'owner@example.test', 'password': password})
        assert response.status_code == 201, ('Native smoke staff login', response.status_code)
        for route in private[:3]:
            response = admin.get(base + route)
            assert response.status_code == 200, (route, response.status_code)
            assert 'private, no-store' in response.headers['cache-control']
        data = admin.get(base + '/ghost/staff-weekly/data?page=1').json()
        assert data['posts'] and all(p['id'] not in {i['id'] for i in issues} for p in data['posts'])
        retained = json.loads(Path('/home/epinews/ghost-only-smoke.json').read_text())
        if retained['schema'] in os.environ['DATABASE_URL']:
            managed = [p for p in data['posts'] if p['id'] in retained['ghost_ids']]
            assert len(managed) == len(retained['ghost_ids'])
            for post in managed:
                assert post['news_date'] == '2026-10-06' and post['week']['week'] == 40
                assert post['inclusion']['state'] == 'included'
                assert post['inclusion']['confirmed_revision'] == retained['digest_revision']
            print('PASS: source-date week grouping and confirmed inclusion match retained managed revision', flush=True)
        preview = admin.get(base + '/ghost/staff-preview/' + articles[0]['slug'] + '/')
        assert preview.status_code == 200 and articles[0]['title'] in preview.text
        assert 'noindex' in preview.headers['x-robots-tag']
        editor = admin.get(base + '/ghost/api/admin/posts/' + articles[0]['id'] + '/?formats=lexical')
        assert editor.status_code == 200 and editor.json()['posts'][0]['lexical']
        print('PASS: native staff login, workspace, both data endpoints, populated private preview and authenticated editor read', flush=True)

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
