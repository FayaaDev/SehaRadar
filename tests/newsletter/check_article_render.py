"""Standalone CD checks; run with /app/epinews_render.py or deployment on PYTHONPATH."""
import asyncio
import base64
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from flask import Flask
from flask_restful import Api

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "deployment"))
import epinews_render as renderer


TEXT = ("Researchers describe a new model with reproducible experiments, detailed results "
        "and practical applications for developers. The release includes evaluation data "
        "and explains the limitations of the approach. ") * 4


def rejects(call, *args):
    try:
        call(*args)
    except ValueError:
        return
    raise AssertionError("Expected rejection")


def check_parser():
    html = '''<title>Research updates</title><nav><a href="/news/navigation">Menu</a></nav>
    <main><a href="/news/model?utm_source=email&amp;gclid=x&amp;version=2#details"><h2>New model</h2></a>
    <a href="/news/model?version=2&amp;fbclid=x">Duplicate</a>
    <a href="/news/category/models">Category</a><a href="/news/tag/ai">Tag</a>
    <a href="/news/author/alex">Author</a><a href="/news?page=2">Next</a>
    <a href="/news/second?page=2">Pagination</a><a href="/news/search?s=ai">Search</a>
    <a href="https://elsewhere.example/news/model"><h2>External</h2></a>
    <a href="http://127.0.0.1/news/model"><h2>Private</h2></a>
    <a href="https://user:password@source.example/news/model">Credentials</a>
    <a href="javascript:alert(1)">Script</a><a href="/other">Unrelated</a>
    <a href="/research/model"><h3>Research article</h3></a></main>'''
    page = renderer.parse_document(html, "https://source.example/news", "discover")
    assert page["url"] == "https://source.example/news" and page["title"] == "Research updates"
    assert "New model" in page["text"] and "Menu" not in page["text"]
    assert page["links"] == [{"url": "https://source.example/news/model?version=2", "title": "New model"},
                             {"url": "https://source.example/research/model", "title": "Research article"}]
    for landing, target in [
        ("/blog", "/blog/en/new-model"), ("/discover/blog", "/discover/blog/model"),
        ("/blogs/machine-learning", "/blogs/machine-learning/new-model"),
        ("/blog/category/generative-ai", "/blog/new-model"),
    ]:
        page = renderer.parse_document(f'<main><a href="{target}"><h2>New model</h2></a></main>',
                                       "https://source.example" + landing, "discover")
        assert page["links"][0]["url"] == "https://source.example" + target
    many = "".join(f'<a href="/news/story-{i}">Story {i}</a>' for i in range(120))
    assert len(renderer.parse_document(many, "https://source.example/news", "discover")["links"]) == 100
    for container in ("article", "main", 'div class="post-content"'):
        close = container.split()[0]
        html = f'<nav>{TEXT}</nav><{container}><header><h1>Model release</h1></header><p>{TEXT}</p></{close}><footer>{TEXT}</footer>'
        result = renderer.parse_document(html, "https://source.example/news/model", "article")
        assert result["title"] == "Model release" and result["text"] == TEXT.strip() and result["links"] == []
    result = renderer.parse_document(f'<main><h1>Model release</h1><div>{TEXT}</div></main>',
                                     "https://source.example/blog/model", "article")
    assert result["text"] == TEXT.strip()
    structured = {"@context": "https://schema.org", "@graph": [{"@type": "NewsArticle",
                  "headline": "Structured release", "articleBody": TEXT}]}
    html = '<script type="application/ld+json">' + json.dumps(structured) + '</script><body>Shell</body>'
    assert renderer.parse_document(html, "https://source.example/blog/model", "article")["text"] == TEXT.strip()
    for metadata in (
        '<script type="application/ld+json">' + json.dumps({"@type": "NewsArticle", "datePublished": "2026-08-24T23:30:00-07:00", "dateModified": "2026-10-04"}) + '</script>',
        '<meta property="article:published_time" content="2026-08-24T00:30:00+03:00">',
        '<meta itemprop="datePublished" content="2026-08-24">',
        '<time itemprop="datePublished" datetime="2026-08-24">August 24</time>',
        '<meta property="article:published_time" content="invalid"><meta name="datePublished" content="2026-08-24">',
    ):
        result = renderer.parse_document(metadata + f'<article><h1>Release</h1><p>{TEXT}</p></article>',
                                         "https://source.example/news/model", "article")
        assert result["source_published_at"] == "2026-08-24", result
    # Guardian stores UTC metadata but publishes its dateline in UK local time.
    for timestamp, expected in (
        ('2026-10-17T23:00:43.000Z', '2026-10-18'),
        ('2026-12-17T23:00:43.000Z', '2026-12-17'),
        ('2026-03-29T23:30:00Z', '2026-03-30'),
        ('2026-10-25T23:30:00Z', '2026-10-25'),
        ('2026-10-18T00:00:43+01:00', '2026-10-18'),
        ('2026-10-18T00:00:43', '2026-10-18'),
        ('2026-10-18', '2026-10-18'),
    ):
        for metadata in (
            '<script type="application/ld+json">' + json.dumps({
                '@type': 'NewsArticle', 'datePublished': timestamp}) + '</script>',
            f'<meta property="article:published_time" content="{timestamp}">',
        ):
            article = metadata + f'<article><h1>Urgent care</h1><p>{TEXT}</p></article>'
            result = renderer.parse_document(article, 'https://www.theguardian.com/society/story', 'article')
            assert result['source_published_at'] == expected, result
            result = renderer.parse_document(article, 'https://source.example/news/story', 'article')
            assert result['source_published_at'] == timestamp[:10], result
    for metadata in ('', '<meta property="article:modified_time" content="2026-10-04">',
                     '<meta property="article:published_time" content="2026-02-30">',
                     '<time datetime="2026-10-04">Updated</time>'):
        result = renderer.parse_document(metadata + f'<article><h1>Release</h1><p>{TEXT}</p></article>',
                                         "https://source.example/news/model", "article")
        assert result["source_published_at"] is None
    published_header = '<span class="whitespace-nowrap text-sm sm:text-base">Published\n September 23, 2026</span>'
    article = f'<main><h1>FLUX.3 Action</h1>{published_header}<p>{TEXT}</p></main>'
    result = renderer.parse_document(article + '<aside><time datetime="2026-10-05">Comment</time></aside>',
                                     'https://huggingface.co/blog/black-forest-labs/flux-3-action', 'article')
    assert result['source_published_at'] == '2026-09-23', result
    for label in ('Published on Sep 23, 2026', 'Published 23 September 2026', 'Published 2026-09-23'):
        result = renderer.parse_document(f'<main><h1>Release</h1><span>{label}</span><p>{TEXT}</p></main>',
                                         'https://source.example/blog/model', 'article')
        assert result['source_published_at'] == '2026-09-23', result
    for header in ('<span>Updated September 23, 2026</span>',
                   '<span>Published February 30, 2026</span>',
                   '<aside><span>Published September 23, 2026</span></aside>',
                   '<span>Published September 23, 2026</span><span>Published September 24, 2026</span>'):
        result = renderer.parse_document(f'<main><h1>Release</h1>{header}<p>{TEXT}</p></main>',
                                         'https://source.example/blog/model', 'article')
        assert result['source_published_at'] is None, result
    mistral_header = '<section><div><h1>Release</h1><div><p>September 16, 2026</p><p>By Mistral and Mozilla</p></div></div></section>'
    result = renderer.parse_document('<script type="application/ld+json">' + json.dumps({
        '@type': 'NewsArticle', 'datePublished': 'YYYY-MM-DD'}) + '</script>'
        + f'<article>{mistral_header}<p>{TEXT}</p></article>', 'https://mistral.ai/news/mistral-x-mozilla/', 'article')
    assert result['source_published_at'] == '2026-09-16', result
    result = renderer.parse_document(f'<article><h1>Release</h1><p>{TEXT}</p><div><p>September 16, 2026</p></div></article>',
                                     'https://source.example/blog/model', 'article')
    assert result['source_published_at'] is None, result
    # CIDRAP's primary byline is separate from related-story publication times.
    for day in ('2026-07-02', '2026-08-03', '2026-10-07'):
        article = f'''<main><div class="node--view-mode-full"><div class="group-left">
        <div><h1>Vaccine study</h1></div><div class="date-wrapper"><div>
        <time class="cidrap-publish-time" datetime="{day}T14:44:00-05:00">&nbsp;</time>
        </div></div><p>{TEXT}</p></div></div>
        <div><time class="cidrap-publish-time" datetime="2026-10-12T15:35:00-05:00">October 12</time></div></main>'''
        result = renderer.parse_document(article, 'https://www.cidrap.umn.edu/vaccines/study', 'article')
        assert result['source_published_at'] == day, result
        result = renderer.parse_document(article.replace('date-wrapper', 'related-stories'),
                                         'https://www.cidrap.umn.edu/vaccines/study', 'article')
        assert result['source_published_at'] is None, result
        conflicting = article.replace('</div></div><p>',
            '<time class="cidrap-publish-time" datetime="2026-10-13T12:00:00-05:00"></time></div></div><p>')
        result = renderer.parse_document(conflicting, 'https://www.cidrap.umn.edu/vaccines/study', 'article')
        assert result['source_published_at'] is None, result
        result = renderer.parse_document('<meta property="article:published_time" content="2026-06-01">' + article,
                                         'https://www.cidrap.umn.edu/vaccines/study', 'article')
        assert result['source_published_at'] == '2026-06-01', result
        result = renderer.parse_document(article, 'https://source.example/vaccines/study', 'article')
        assert result['source_published_at'] is None, result
    for day in (13, 14):
        article = f'''<main><div class="com-content-article"><div><h1>Health update</h1></div>
        <div itemprop="articleBody"><p><img src="photo.jpg"><span>Photo caption</span></p>
        <p><strong>{day} October 2026, Aden/Cairo, Yemen/Egypt</strong> – {TEXT}</p>
        <p>12 October 2026, Cairo, Egypt – An earlier event.</p></div></div></main>'''
        result = renderer.parse_document(article, 'https://www.emro.who.int/media/news/update.html', 'article')
        assert result['source_published_at'] == f'2026-10-{day}', result
        for replacement in ('30 February 2026, Cairo – ', 'An event on 14 October 2026, Cairo – ',
                            '14 October 2026 saw an event. '):
            result = renderer.parse_document(article.replace(
                f'<strong>{day} October 2026, Aden/Cairo, Yemen/Egypt</strong> – ', replacement),
                'https://www.emro.who.int/media/news/update.html', 'article')
            assert result['source_published_at'] is None, result
    for html in (f'<body><h1>Release</h1>{TEXT}</body>',
                 f'<main><h1>Sign in to continue</h1><p>{TEXT}</p></main>',
                 f'<main><h1>Access denied</h1><p>{TEXT}</p></main>',
                 f'<main><h1>Blog</h1><p>{TEXT}</p></main>',
                 '<main><h1>Release</h1><p>Short teaser</p></main>',
                 f'<main><h1>Release</h1><p>Please log in to continue. {TEXT}</p></main>',
                 f'<main><h1>Release</h1><p>Subscribe to read the full article. {TEXT}</p></main>',
                 f'<main><h1>Release</h1><nav>{TEXT}</nav></main>'):
        rejects(renderer.parse_document, html, "https://source.example/blog/model", "article")
    rejects(renderer.parse_document, f'<main><h1>AI</h1><p>{TEXT}</p></main>',
            "https://source.example/blog/category/ai", "article")
    for landing in ("/news", "/blog", "/blog/en", "/discover/blog", "/blogs/machine-learning"):
        rejects(renderer.parse_document, f'<main><h1>Latest releases</h1><p>{TEXT}</p></main>',
                "https://source.example" + landing, "article")
    structured["@graph"][0]["isAccessibleForFree"] = False
    rejects(renderer.parse_document, '<script type="application/ld+json">' + json.dumps(structured) + '</script>',
            "https://source.example/blog/model", "article")
    assert len(renderer.parse_document('<main><h1>Release</h1><p>' + TEXT * 200 + '</p></main>',
                                       "https://source.example/blog/model", "article")["text"]) == 80000
    rejects(renderer.parse_document, "x" * (renderer.MAX_DOCUMENT + 1), "https://source.example", "discover")
    stat = '<script type="application/ld+json">' + json.dumps({
        '@type': 'NewsArticle', 'isAccessibleForFree': 'False'}) + '</script>'
    stat += f'<body><main><h1>Public health report</h1><div class="the-content"><p>{TEXT}</p></div>'
    stat += '<article><h2>Related story</h2><p>Short unrelated teaser</p></article></main></body>'
    result = renderer.parse_document(stat, 'https://www.statnews.com/2026/10/13/public-report/', 'article')
    assert result['text'] == TEXT.strip()
    for restriction in ('restricted-content-breaker', 'restricted-message-breaker'):
        restricted = stat.replace('<body>', f'<body><div class="{restriction}">STAT+ Exclusive Story</div>')
        rejects(renderer.parse_document, restricted, 'https://www.statnews.com/2026/10/13/paywalled/', 'article')
    rejects(renderer.parse_document, stat.replace('<body>', '<body class="restricted">'),
            'https://www.statnews.com/2026/10/13/paywalled/', 'article')
    for kind in ('ct-landing-page', 'ct-news'):
        ecdc = '<meta property="article:published_time" content="2026-09-28T13:56:33+0200">'
        ecdc += f'<article class="{kind} full"><h1>Cholera worldwide overview</h1><p>{TEXT}</p>'
        ecdc += '<article class="media"><p>Image caption</p></article>'
        ecdc += '<div class="paragraph--type--pt-system-component"><p>Related resources</p></div>'
        ecdc += '<div class="paragraph--type--pt-static-list"><article><p>Related story</p></article></div></article>'
        result = renderer.parse_document(ecdc, 'https://www.ecdc.europa.eu/en/cholera-monthly', 'article')
        assert result['text'] == TEXT.strip() and result['source_published_at'] == '2026-09-28'
    listing = f'<main><h1>Updates</h1><article><p>{TEXT}</p></article><article><p>{TEXT}</p></article></main>'
    rejects(renderer.parse_document, listing, 'https://www.ecdc.europa.eu/en/latest', 'article')


def check_urls():
    for url in ("http://127.0.0.1", "http://127.1", "http://2130706433", "http://0x7f000001",
                "http://[::1]", "http://[::ffff:127.0.0.1]", "http://169.254.169.254", "http://10.0.0.1",
                "http://localhost", "http://host.local", "http://database", "ftp://source.example",
                "https://user:secret@source.example", "https://source.example:wrong", "https://source.example:0",
                "https://source.example/\nnews", "https://source.example/%0anews", "https://source.example\\@localhost"):
        rejects(renderer.public_url, url)
    with patch.object(renderer.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.2", 443))]):
        rejects(renderer.validate_dns, "https://source.example/news")
    with patch.object(renderer.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]):
        renderer.validate_dns("https://source.example/news")


def check_source_images():
    article = f'<article><h1>Release</h1><div itemprop="articleBody"><p>{TEXT}</p><img src="/body.jpg"></div></article>'
    structured = '<script type="application/ld+json">' + json.dumps({
        "@type": "NewsArticle", "image": [{"@type": "ImageObject", "contentUrl": "/structured.webp"}]}) + '</script>'
    og = '<meta property="og:image" content="https://cdn.example/og.png">'
    for html, expected in ((og + structured + article, "https://cdn.example/og.png"),
                           (structured + article, "https://source.example/structured.webp"),
                           (article, "https://source.example/body.jpg"),
                           (og.replace("https://cdn.example/og.png", "http://127.0.0.1/a") + structured + article,
                            "https://source.example/structured.webp"),
                           (article.replace('src="/body.jpg"', 'src="data:image/png;base64,eA=="'), None)):
        assert renderer.parse_document(html, "https://source.example/news/story", "article")["source_image_url"] == expected

    import requests
    for data, mime in ((b"\x89PNG\r\n\x1a\nphoto", "image/png"), (b"\xff\xd8\xffphoto", "image/jpeg"),
                       (b"RIFF1234WEBPphoto", "image/webp")):
        response = MagicMock(status_code=200, headers={"Content-Type": "text/plain"})
        response.__enter__.return_value = response
        response.iter_content.return_value = iter([data])
        with patch.object(requests, "Session") as factory:
            session = factory.return_value.__enter__.return_value
            session.get.return_value = response
            result = renderer.fetch_source_image("https://cdn.example/photo")
            assert base64.b64decode(result["source_image"]) == data
            assert result["source_image_mime"] == mime
            assert result["source_image_url"] == "https://cdn.example/photo"
            assert session.trust_env is False
            kwargs = session.get.call_args.kwargs
            assert kwargs["allow_redirects"] is False and kwargs["stream"] is True
            assert set(kwargs["headers"]) == {"Accept", "User-Agent"}

    def response(status=200, headers=None, chunks=()):
        value = MagicMock(status_code=status, headers=headers or {})
        value.__enter__.return_value = value
        value.iter_content.return_value = iter(chunks)
        return value

    for replies in (
            [response(chunks=[b"<svg/>"])], [response(status=404)],
            [response(headers={"Content-Length": str(renderer.MAX_IMAGE_BYTES + 1)})],
            [response(chunks=[b"\x89PNG\r\n\x1a\n", b"x" * renderer.MAX_IMAGE_BYTES])],
            [response(status=302, headers={"Location": "http://127.0.0.1/secret"})],
            [response(status=302, headers={"Location": "https://user:secret@cdn.example/a"})],
            [response(status=302, headers={"Location": "/loop"}) for _ in range(4)]):
        with patch.object(requests, "Session") as factory:
            session = factory.return_value.__enter__.return_value
            session.get.side_effect = replies
            rejects(renderer.fetch_source_image, "https://cdn.example/photo")
            assert session.get.call_count <= 4
    with patch.object(requests, "Session") as factory:
        session = factory.return_value.__enter__.return_value
        session.get.side_effect = [response(status=302, headers={"Location": "https://images.example/final"}),
                                   response(chunks=[b"\xff\xd8\xffphoto"])]
        assert renderer.fetch_source_image("https://cdn.example/photo")["source_image_url"] == "https://images.example/final"
        assert session.cookies.clear.call_count == 2
    with patch.object(renderer.time, "monotonic", side_effect=[0, 0, 9]), \
            patch.object(requests, "Session") as factory:
        factory.return_value.__enter__.return_value.get.return_value = response(chunks=[b"\xff\xd8\xffphoto"])
        rejects(renderer.fetch_source_image, "https://cdn.example/photo")
    # A syntactically public hostname resolving privately must fail at the actual
    # requests connection boundary, including DNS changes after extraction.
    from urllib3.util import connection
    import fetch_guard
    with patch.object(connection, "create_connection", connection.create_connection):
        fetch_guard.install()
        with patch.object(renderer.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.2", 80))]):
            try:
                renderer.fetch_source_image("http://cdn.example/photo")
            except requests.exceptions.RequestException:
                pass
            else:
                raise AssertionError("Private DNS image destination accepted")


RSS = b"""<?xml version="1.0" encoding="UTF-8"?>
<?xml-stylesheet type="text/xsl" href="/feed.xsl"?>
<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel><title>Outbreak news</title>
<atom:link href="https://tools.source.example/feed.rss" rel="self"/>
<item><title>Cholera &amp; floods</title><link>https://www.source.example/news/cholera?utm_source=rss#top</link></item>
<item><title>Relative</title><link>/news/relative</link></item>
<item><title>Duplicate</title><link>https://www.source.example/news/cholera</link></item>
<item><title>Guid only</title><guid>https://www.source.example/news/guid</guid></item>
<item><title>Opaque guid</title><guid isPermaLink="false">https://www.source.example/news/opaque</guid></item>
<item><title>Report PDF</title><link>https://www.source.example/report.pdf</link></item>
<item><title>Private</title><link>http://127.0.0.1/news/private</link></item>
<item><title>Script</title><link>javascript:alert(1)</link></item>
<item><title></title><link>https://www.source.example/news/untitled</link></item>
</channel></rss>"""

ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Agency updates</title>
<entry><title type="html">Heat <b>advisory</b></title><id>tag:agency,2026:1</id>
<link rel="enclosure" href="https://agency.example/image.jpg"/><link href="https://agency.example/updates/heat"/></entry>
<entry><title>Self only</title><link rel="self" href="https://agency.example/feed/entry"/><link/></entry>
</feed>"""

RDF = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns="http://purl.org/rss/1.0/">
<channel><title>Journal</title></channel><item><title>Trial</title><link>https://journal.example/trial</link></item></rdf:RDF>"""


def check_feeds():
    feed = renderer.parse_feed(RSS, "https://tools.source.example/feed.rss")
    assert feed["title"] == "Outbreak news" and feed["text"] == ""
    assert feed["links"] == [
        {"url": "https://www.source.example/news/cholera", "title": "Cholera & floods"},
        {"url": "https://tools.source.example/news/relative", "title": "Relative"},
        {"url": "https://www.source.example/news/guid", "title": "Guid only"},
        {"url": "https://www.source.example/news/untitled", "title": "https://www.source.example/news/untitled"},
    ], feed["links"]
    atom = renderer.parse_feed(ATOM, "https://agency.example/feed")
    assert atom["title"] == "Agency updates"
    assert atom["links"] == [{"url": "https://agency.example/updates/heat", "title": "Heat advisory"}], atom["links"]
    assert renderer.parse_feed(RDF, "https://journal.example/rss")["links"] == [
        {"url": "https://journal.example/trial", "title": "Trial"}]
    many = b"<rss><channel>" + b"".join(b"<item><link>https://a.example/%d</link></item>" % i
                                         for i in range(150)) + b"</channel></rss>"
    assert len(renderer.parse_feed(many, "https://a.example/rss")["links"]) == 100
    for html in (b"<!doctype html><html><a href='/news/a'>A</a></html>", b"{\"items\": []}", b""):
        assert renderer.parse_feed(html, "https://source.example/feed") is None
    for hostile in (b'<rss><!DOCTYPE x [<!ENTITY a "aaaa">]><channel/></rss>',
                    b'<?xml version="1.0"?>\n<feed><!ENTITY a SYSTEM "file:///etc/passwd"></feed>',
                    b"<rss>" + b"x" * renderer.MAX_DOCUMENT + b"</rss>"):
        rejects(renderer.parse_feed, hostile, "https://source.example/feed")
    try:
        renderer.parse_feed(b"<rss><channel><item>", "https://source.example/feed")
    except renderer.ElementTree.ParseError:
        pass
    else:
        raise AssertionError("Malformed feed accepted")
    with patch.object(renderer, "fetch_feed") as fetch:
        assert renderer.discover_feed("https://source.example/news") is None
        fetch.assert_not_called()
        fetch.return_value = ("https://source.example/newsfeed", b"<html><a href='/news/a'>A</a></html>")
        assert renderer.discover_feed("https://source.example/newsfeed") is None
        fetch.return_value = ("https://tools.source.example/feed.rss", RSS)
        for url in ("https://source.example/feed/", "https://source.example/news.xml",
                    "https://source.example/?format=RSS", "https://source.example/atom"):
            assert renderer.discover_feed(url)["links"][0]["title"] == "Cholera & floods"


def check_feed_fetch():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = RSS if self.path == "/feed.rss" else b"<rss>" + b"x" * (renderer.MAX_DOCUMENT + 1)
            self.send_response(404 if self.path == "/missing.rss" else 200)
            self.send_header("Content-Type", "application/rss+xml")
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                pass  # The client stops reading once the size bound is exceeded.

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        # The resolved private destination is rejected even without CD's connection guard.
        rejects(renderer.fetch_feed, base + "/feed.rss")
        with patch.object(renderer, "public_url", side_effect=lambda value: value):
            assert renderer.fetch_feed(base + "/feed.rss") == (base + "/feed.rss", RSS)
            rejects(renderer.fetch_feed, base + "/large.rss")
            rejects(renderer.fetch_feed, base + "/missing.rss")
    finally:
        server.shutdown()


def check_endpoint():
    app = Flask(__name__)
    datastore = SimpleNamespace(data={"settings": {"application": {
        "api_access_token": "fixture-token", "api_access_token_enabled": True}}})
    Api(app).add_resource(renderer.EpiNewsRender, "/api/v1/epinews/render",
                          resource_class_kwargs={"datastore": datastore})
    client = app.test_client()
    endpoint = "/api/v1/epinews/render"
    payload = {"url": "https://source.example/news", "mode": "discover"}
    headers = {"x-api-key": "fixture-token"}
    with patch.object(renderer, "render", new_callable=AsyncMock) as render:
        assert client.post(endpoint, json=payload).status_code == 403
        datastore.data["settings"]["application"]["api_access_token_enabled"] = False
        assert client.post(endpoint, json=payload).status_code == 403
        for invalid in ({}, {**payload, "mode": []}, {**payload, "mode": "other"},
                        {**payload, "headers": {}}, {**payload, "url": "http://127.0.0.1"},
                        {**payload, "url": None}, []):
            assert client.post(endpoint, json=invalid, headers=headers).status_code == 400
        assert client.post(endpoint, data="broken", content_type="application/json", headers=headers).status_code == 400
        assert client.post(endpoint, json={**payload, "url": "x" * 9000}, headers=headers).status_code == 400
        render.assert_not_called()
        result = {"url": payload["url"], "title": "News", "text": "", "links": []}
        render.return_value = result
        assert client.post(endpoint, json=payload, headers=headers).json == result
        renderer.RENDER_SLOT.acquire()
        try:
            busy = client.post(endpoint, json=payload, headers=headers)
            assert busy.status_code == 503 and busy.headers["Retry-After"] == "5"
        finally:
            renderer.RENDER_SLOT.release()
        for error in (RuntimeError("secret browser credentials"), TimeoutError("secret timeout")):
            render.side_effect = error
            failed = client.post(endpoint, json=payload, headers=headers)
            assert failed.status_code == 502 and "secret" not in failed.get_data(as_text=True)
            assert failed.json["failure_code"] in {"network", "timeout"} and failed.json["retryable"] is True
        for code, retryable in renderer.FAILURE_RETRYABLE.items():
            render.side_effect = renderer.AcquisitionFailure(code)
            failed = client.post(endpoint, json={**payload, "mode": "article"}, headers=headers)
            assert failed.status_code == 502
            assert failed.json["failure_code"] == code and failed.json["retryable"] is retryable
        render.side_effect = None
        assert client.post(endpoint, json=payload, headers=headers).status_code == 200
        render.reset_mock()
        feed_payload = {"url": "https://tools.source.example/feed.rss", "mode": "discover"}
        with patch.object(renderer, "fetch_feed", return_value=(feed_payload["url"], RSS)) as fetch:
            response = client.post(endpoint, json=feed_payload, headers=headers)
            assert response.status_code == 200 and response.json["links"][0]["title"] == "Cholera & floods"
            render.assert_not_called()
            # Articles never take the feed path, even with a feed-looking URL.
            assert client.post(endpoint, json={**feed_payload, "mode": "article"}, headers=headers).status_code == 200
            assert fetch.call_count == 1 and render.await_count == 1
            fetch.side_effect = RuntimeError("secret feed failure")
            failed = client.post(endpoint, json=feed_payload, headers=headers)
            assert failed.status_code == 502 and "secret" not in failed.get_data(as_text=True)
            assert render.await_count == 1


async def check_cleanup():
    page = SimpleNamespace(goto=AsyncMock(return_value=SimpleNamespace(status=200)),
                           url="https://source.example/news/model", evaluate=AsyncMock(
                               return_value=f'<main><h1>Release</h1><p>{TEXT}</p></main>'))
    context = SimpleNamespace(new_page=AsyncMock(return_value=page), close=AsyncMock())
    browser = SimpleNamespace(new_context=AsyncMock(return_value=context), close=AsyncMock())
    playwright = SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=AsyncMock(return_value=browser)))
    manager = AsyncMock()
    manager.__aenter__.return_value = playwright
    with patch("playwright.async_api.async_playwright", return_value=manager), \
            patch.object(renderer, "guarded_http", return_value=None), \
            patch.object(renderer, "ARTICLE_READY_SECONDS", 0), \
            patch.dict(renderer.os.environ, {"PLAYWRIGHT_DRIVER_URL": "ws://browser:3000"}):
        result = await renderer.browser_render(page.url, "article")
        assert result["url"] == page.url
        original_html = page.evaluate.return_value
        page.evaluate.return_value = '<meta property="og:image" content="https://cdn.example/photo">' + original_html
        image_error = False
        async def guard(url, operation="article", timeout=8):
            if operation == "image":
                if image_error:
                    raise TimeoutError("optional image timeout")
                return {"source_image": "cGhvdG8=", "source_image_mime": "image/png",
                        "source_image_url": "https://cdn.example/photo"}
        with patch.object(renderer, "guarded_http", side_effect=guard) as fetch:
            assert (await renderer.browser_render(page.url, "article"))["source_image"] == "cGhvdG8="
            assert [call.args[:2] for call in fetch.call_args_list if call.args[1] == "image"] == [
                ("https://cdn.example/photo", "image")]
            image_error = True
            assert (await renderer.browser_render(page.url, "article"))["text"] == TEXT.strip()
            page.evaluate.return_value = page.evaluate.return_value.replace(TEXT, "Short")
            fetch.reset_mock()
            try:
                await renderer.browser_render(page.url, "article")
            except ValueError:
                pass
            else:
                raise AssertionError("Short text accepted")
            assert all(call.args[1] == "dns" for call in fetch.call_args_list)
        page.evaluate.return_value = original_html
        page.goto.assert_awaited_with(page.url, wait_until="domcontentloaded", timeout=12000)
        playwright.chromium.connect_over_cdp.assert_awaited_with("ws://browser:3000", timeout=10000)
        for error in (RuntimeError("navigation failed"), asyncio.CancelledError()):
            context.close.reset_mock()
            browser.close.reset_mock()
            page.goto.side_effect = error
            try:
                await renderer.browser_render(page.url, "article")
            except (RuntimeError, asyncio.CancelledError):
                pass
            else:
                raise AssertionError("Expected render failure")
            context.close.assert_awaited_once()
            browser.close.assert_awaited_once()
        page.goto.side_effect = None
        context.close.side_effect = RuntimeError("context close failed")
        browser.close.reset_mock()
        await renderer.browser_render(page.url, "article")
        browser.close.assert_awaited_once()
        context.close.side_effect = asyncio.CancelledError()
        browser.close.reset_mock()
        try:
            await renderer.browser_render(page.url, "article")
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Expected cancellation")
        browser.close.assert_awaited_once()
        context.close.side_effect = None
        for original, final in (
                ('https://www.bbc.co.uk/news/articles/story', 'https://www.bbc.com/news/articles/story'),
                ('https://tools.cdc.gov/download.asp?id=1', 'https://www.cdc.gov/mmwr/report.htm')):
            page.url = final
            result = await renderer.browser_render(original, 'article')
            assert result['url'] == final
        for original, final in (
                ('https://source.example/news/model', 'https://elsewhere.example/news/model'),
                ('https://tools.cdc.gov/download.asp?id=1', 'https://attacker.example/report'),
                ('https://www.bbc.co.uk/news/articles/story', 'https://www.bbc.com.attacker.example/story')):
            page.url = final
            try:
                await renderer.browser_render(original, 'article')
            except ValueError:
                pass
            else:
                raise AssertionError('Unapproved cross-host redirect accepted')
        page.url = "http://127.0.0.1/model"
        try:
            await renderer.browser_render("https://source.example/news/model", "article")
        except ValueError:
            pass
        else:
            raise AssertionError("Private redirect accepted")


if __name__ == "__main__":
    check_parser()
    check_urls()
    check_source_images()
    check_feeds()
    check_feed_fetch()
    check_endpoint()
    asyncio.run(check_cleanup())
    print("Article renderer parser, source image priority/fetch bounds/connection guard, RSS/Atom feeds, authentication and cleanup passed")
