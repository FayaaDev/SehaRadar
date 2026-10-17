"""Isolated real Ghost/MySQL theme check. Leaves fixtures for browser review.

Run after: docker build --target ghost -t seharadar-ghost:check .
Then: python3 tests/newsletter/check_seharadar_theme.py
Remove only these fixtures: python3 tests/newsletter/check_seharadar_theme.py --cleanup
"""
import http.cookiejar
import json
import secrets
import subprocess
import sys
import time
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPCookieProcessor, Request

PREFIX = "newsroom-seharadar-check"
ORIGIN = "http://localhost:19682"
DB = PREFIX + "-db"
GHOST = PREFIX + "-ghost"
CONTENT = PREFIX + "-content"
MYSQL = PREFIX + "-mysql"
client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))


class StoryLinks(HTMLParser):
    """Count article destinations, excluding navigation and unrelated anchors."""

    def __init__(self, html):
        super().__init__()
        self.links = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        href = dict(attrs).get("href", "")
        if tag == "a" and "/theme-story-" in href:
            self.links.append(href)


def docker(*args, optional=False):
    result = subprocess.run(["docker", *args], capture_output=True, text=True)
    # Commands may carry disposable credentials. Never include them in errors.
    if result.returncode and not optional:
        raise AssertionError(f"Docker {args[0]} failed (exit {result.returncode})")
    return result.stdout.strip()


def request(path, method="GET", data=None, expected=200):
    body = json.dumps(data).encode() if data is not None else None
    req = Request(ORIGIN + path, data=body, method=method,
                  headers={"Origin": ORIGIN, "Content-Type": "application/json"})
    try:
        response = client.open(req, timeout=15)
    except HTTPError as error:
        response = error
    with response:
        assert response.status == expected, f"{method} {path}: HTTP {response.status}"
        raw = response.read()
        if "application/json" in response.headers.get("Content-Type", ""):
            return json.loads(raw)
        return raw.decode()


def admin(path, method="GET", data=None, expected=200):
    return request("/ghost/api/admin/" + path, method, data, expected)


def start_ghost():
    docker("run", "-d", "--name", GHOST, "--network", PREFIX,
           "-p", "127.0.0.1:19682:2368", "-v", CONTENT + ":/var/lib/ghost/content",
           "-e", "url=" + ORIGIN, "-e", "database__client=mysql",
           "-e", "database__connection__host=" + DB,
           "-e", "database__connection__user=ghost",
           "-e", "database__connection__password=" + db_password,
           "-e", "database__connection__database=ghost",
           "-e", "security__staffDeviceVerification=false", "-e", "portal__url=false",
           "seharadar-ghost:check")
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        try:
            request("/ghost/api/admin/authentication/setup/")
            return
        except (AssertionError, URLError, TimeoutError, ConnectionError):
            time.sleep(2)
    raise AssertionError("Isolated Ghost did not become ready within 120 seconds")


if "--cleanup" in sys.argv:
    docker("rm", "-f", GHOST, DB, optional=True)
    docker("volume", "rm", CONTENT, MYSQL, optional=True)
    docker("network", "rm", PREFIX, optional=True)
    print("Removed only isolated SehaRadar theme fixtures")
    raise SystemExit

assert not docker("ps", "-aq", "--filter", "name=" + PREFIX), "Existing check containers; clean fixtures first"
assert not docker("volume", "ls", "-q", "--filter", "name=" + PREFIX), "Existing check volumes; clean fixtures first"
db_password = secrets.token_urlsafe(32)
docker("network", "create", PREFIX)
docker("volume", "create", CONTENT)
docker("volume", "create", MYSQL)
docker("run", "-d", "--name", DB, "--network", PREFIX,
       "-v", MYSQL + ":/var/lib/mysql", "-e", "MYSQL_ROOT_PASSWORD=" + secrets.token_urlsafe(32),
       "-e", "MYSQL_DATABASE=ghost", "-e", "MYSQL_USER=ghost",
       "-e", "MYSQL_PASSWORD=" + db_password, "mysql:8.4.8")
for _ in range(60):
    ping = docker("exec", DB, "sh", "-c",
                  'mysqladmin ping -uroot -p"$MYSQL_ROOT_PASSWORD" --silent', optional=True)
    if "alive" in ping:
        break
    time.sleep(2)
else:
    raise AssertionError("Isolated MySQL did not become ready")
start_ghost()
owner_password = secrets.token_urlsafe(32)
admin("authentication/setup/", "POST", {"setup": [{"name": "محرر الاختبار",
      "email": "theme-owner@example.test", "password": owner_password, "blogTitle": "رادار صحة"}]}, 201)
admin("session/", "POST", {"username": "theme-owner@example.test", "password": owner_password}, 201)
admin("settings/", "PUT", {"settings": [
    {"key": "locale", "value": "ar"},
    {"key": "description", "value": "نسخة اختبار مرئية — أخبار الذكاء الاصطناعي والتقنية، مع مصادرها وسياقها"},
    {"key": "members_signup_access", "value": "none"},
    {"key": "navigation", "value": json.dumps([{"label": "الرئيسية", "url": "/"},
                                               {"label": "الذكاء الاصطناعي", "url": "/tag/ai/"},
                                               {"label": "عن رادار صحة", "url": "/about/"}])},
    {"key": "secondary_navigation", "value": json.dumps([{"label": "عن رادار صحة", "url": "/about/"}])}]})
installed = {theme["name"] for theme in admin("themes/")["themes"]}
assert {"seharadar-newsroom", "edition-newsroom-ea97608"} <= installed
archive = subprocess.run(["docker", "exec", GHOST, "node", "-e",
                          'process.stdout.write(require("fs").readFileSync("/opt/seharadar-newsroom.zip"))'],
                         capture_output=True)
assert archive.returncode == 0, "Could not read packaged ZIP from isolated Ghost"
boundary = "SehaRadar" + secrets.token_hex(12)
upload = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="seharadar-newsroom.zip"\r\n'
          'Content-Type: application/zip\r\n\r\n').encode() + archive.stdout + f"\r\n--{boundary}--\r\n".encode()
with client.open(Request(ORIGIN + "/ghost/api/admin/themes/upload/", data=upload,
                        headers={"Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=" + boundary}), timeout=30) as response:
    assert response.status == 200, f"Ghost theme upload: HTTP {response.status}"
    assert json.load(response)["themes"][0]["name"] == "seharadar-newsroom"
admin("themes/seharadar-newsroom/activate/", "PUT")
for post in admin("posts/?limit=all")["posts"]:
    admin("posts/" + post["id"] + "/", "DELETE", expected=204)
for page in admin("pages/?limit=all")["pages"]:
    admin("pages/" + page["id"] + "/", "DELETE", expected=204)
empty = request("/")
assert "ستظهر الأخبار هنا بعد نشرها." in empty
assert 'images/seharadar-logo.png' in empty and "SEHARADAR DESIGN CONTRACT" in empty
assert 'seharadar-wordmark-title">رادار صحة</span>' in empty and 'href="https://x.com/SehaRadar"' in empty
assert 'href="https://www.instagram.com/SehaRadar/"' in empty
assert 'tiktok' not in empty.lower() and 'منفذ' not in empty
assert 'data-members-form' not in empty and 'data-portal' not in empty
admin("settings/", "PUT", {"settings": [{"key": "logo", "value": ORIGIN + "/assets/images/seharadar-logo.png?override=1"}]})
overridden = request("/")
assert "seharadar-logo.png?override=1" in overridden and "seharadar-wordmark-title" not in overridden
admin("settings/", "PUT", {"settings": [{"key": "logo", "value": None}]})
titles = [
    "كيف تغيّر أدوات الذكاء الاصطناعي طريقة العمل مع المعرفة والمصادر اليومية دون أن تفقد الفرق سياقها",
    "نماذج مفتوحة تساعد الباحثين على اختبار الأفكار ومراجعة النتائج",
    "أدوات جديدة لتنظيم المستندات وتحويل البيانات إلى معرفة قابلة للاستخدام",
]
fixture_posts = []
for number in range(12):
    content = ("<p>محتوى تجريبي للتحقق من تصميم الموقع، وليس خبراً منشوراً. "
               "تتيح هذه التجربة مراجعة وضوح النص العربي وتوازن العنوان والمعلومات المصاحبة.</p>" * 5 +
               '<h2>المصدر والسياق</h2><p>المصدر: <a href="https://example.com/research/' + "long-source-" * 16 +
               '">https://example.com/research/' + "long-source-" * 16 + '</a></p>' +
               '<pre><code>const result = await model.generate("Arabic + English");</code></pre>')
    post = {"title": titles[number % len(titles)] + f" — تجربة {number + 1}",
            "slug": f"theme-story-{number + 1}", "html": content,
             "status": "published", "visibility": "public", "featured": number < 3,
             "published_at": f"2026-10-01T{number:02d}:00:00.000Z",
             "tags": [{"name": "الذكاء الاصطناعي", "slug": "ai"}]}
    if number in (2, 11):
        post["feature_image"] = ORIGIN + "/assets/images/seharadar-logo.png"
        post["feature_image_alt"] = "شعار رادار صحة — صورة اختبار"
    created = admin("posts/?source=html", "POST", {"posts": [post]}, 201)
    fixture_posts.append(created["posts"][0])
author_path = "/author/" + created["posts"][0]["authors"][0]["slug"] + "/"
admin("pages/?source=html", "POST", {"pages": [{"title": "عن رادار صحة", "slug": "about",
      "html": "<p>صفحة تجريبية للتحقق من قالب الصفحات الثابتة.</p>", "status": "published"}]}, 201)
for path in ("/", "/page/2/", "/tag/ai/", author_path, "/theme-story-1/", "/about/"):
    page = request(path)
    assert 'dir="rtl"' in page and 'lang="ar"' in page and 'css/seharadar.css' in page, path
    assert 'data-members-form' not in page and 'data-portal' not in page, path
assert "/page/2/" in request("/")
home = request("/")
home_links = StoryLinks(home).links
assert home_links[0].endswith("/theme-story-3/"), "Newest featured story must lead, not latest story"
assert len(home_links) == 10 and len(set(home_links)) == 10, "Lead must not duplicate its first-page row"
assert home.count('class="seharadar-lead gh-inner ') == 1 and 'class="featured-feed"' not in home
assert 'class="seharadar-image"' in home, "Real featured lead image must render"
assert 'seharadar-image-fallback' in home and '/assets/images/seharadar-logo.png' in home
assert 'sizes="(min-width: 768px) 160px, 96px"' in home, "Thumbnail media renders with default inherited Text-only setting"
all_links = home_links + StoryLinks(request("/page/2/")).links
assert {link.rstrip("/").rsplit("/", 1)[-1] for link in all_links} == {f"theme-story-{n}" for n in range(1, 13)}
assert 'class="seharadar-lead gh-inner ' not in request("/page/2/"), "Lead belongs only on the homepage"
for post in fixture_posts[:3]:
    admin("posts/" + post["id"] + "/", "PUT", {"posts": [{"updated_at": post["updated_at"], "featured": False}]})
fallback_home = request("/")
fallback_links = StoryLinks(fallback_home).links
assert fallback_links[0].endswith("/theme-story-12/"), "No featured posts: latest published story must lead"
assert len(fallback_links) == 10 and len(set(fallback_links)) == 10
assert 'class="seharadar-image"' in fallback_home, "Real lead image must render"
assert 'class="single-media kg-width-' in request("/theme-story-12/"), "Real article feature image must render"
assert 'seharadar-legacy-media' in request("/theme-story-1/"), "Legacy article uses neutral brand illustration"
oldest = admin("posts/" + fixture_posts[0]["id"] + "/")["posts"][0]
admin("posts/" + oldest["id"] + "/", "PUT", {"posts": [{"updated_at": oldest["updated_at"], "featured": True}]})
older_home = request("/")
older_links = StoryLinks(older_home).links
assert older_links[0].endswith("/theme-story-1/") and len(older_links) == 11
assert 'seharadar-image-fallback' in older_home.split('seharadar-lead-content')[0], "Legacy lead uses neutral brand illustration"
assert "theme-story-1" in request("/page/2/"), "Old featured lead must retain its chronological page entry"
for post in fixture_posts[:3]:
    current = admin("posts/" + post["id"] + "/")["posts"][0]
    admin("posts/" + post["id"] + "/", "PUT", {"posts": [{"updated_at": current["updated_at"], "featured": True}]})
assert "المصدر والسياق" in request("/theme-story-1/")
article = request("/theme-story-1/")
assert "نشره:" not in article and "محرر الاختبار</a>" not in article
assert "صفحة تجريبية للتحقق من قالب الصفحات الثابتة." in request("/about/")
missing = request("/missing-theme-page/", expected=404)
assert "لم نعثر على هذه الصفحة" in missing
with client.open(ORIGIN + "/assets/images/seharadar-logo.png", timeout=15) as response:
    assert response.status == 200 and response.headers["Content-Type"].startswith("image/png")
with client.open(ORIGIN + "/assets/fonts/noto-naskh-arabic-arabic-400-normal.woff2", timeout=15) as response:
    assert response.status == 200 and len(response.read()) > 10000
admin("pages/?source=html", "POST", {"pages": [{"title": "النشرة الوبائية الاسبوعية",
      "slug": "weekly-newsletter", "custom_template": "custom-newsletter", "status": "published",
      "html": "<p>تُعرض النشرة من المقالات المنشورة.</p>"}]}, 201)
assert "لم تُنشر نشرة بعد" in request("/weekly-newsletter/")
newsletter_posts = []
for week in range(1, 14):
    post = {"title": f"نشرة الاختبار | الأسبوع الوبائي {week} لعام 2026",
            "slug": f"newsletter-week-{week}", "html": f"<p>newsletter-body-{week}</p>",
            "tags": [{"name": "النشرة الأسبوعية", "slug": "weekly-newsletter"}],
            "status": "published" if week <= 11 else "draft" if week == 12 else "scheduled",
            "published_at": f"2026-09-{week:02d}T12:00:00.000Z" if week <= 11 else "2099-01-01T12:00:00.000Z"}
    newsletter_posts.append(admin("posts/?source=html", "POST", {"posts": [post]}, 201)["posts"][0])
for theme in ("edition-newsroom-ea97608", "seharadar-newsroom"):
    admin("themes/" + theme + "/activate/", "PUT")
    latest = request("/weekly-newsletter/")
    assert "newsletter-body-11" in latest and "newsletter-body-10" not in latest, theme
    archive = request("/tag/weekly-newsletter/")
    assert "النشرات الوبائية السابقة" in archive, theme
    assert "/newsletter-week-11/" in archive and "/tag/weekly-newsletter/page/2/" in archive, theme
    assert "/newsletter-week-1/" in request("/tag/weekly-newsletter/page/2/"), theme
    for private_week in (12, 13):
        assert f"newsletter-body-{private_week}" not in latest, theme
        assert f"/newsletter-week-{private_week}/" not in archive, theme
    assert "newsletter-body-1" in request("/newsletter-week-1/"), theme
for post in newsletter_posts:
    admin("posts/" + post["id"] + "/", "DELETE", expected=204)
assert "لم تُنشر نشرة بعد" in request("/weekly-newsletter/")
docker("exec", GHOST, "node", "-e", '''
const fs = require('fs');
const theme = '/var/lib/ghost/content/themes/manfath-newsroom';
fs.cpSync('/opt/edition-newsroom-ea97608', theme, {recursive: true});
const pkg = JSON.parse(fs.readFileSync(theme + '/package.json', 'utf8'));
pkg.name = 'manfath-newsroom';
fs.writeFileSync(theme + '/package.json', JSON.stringify(pkg));
for (const file of ['custom-newsletter.hbs', 'tag-weekly-newsletter.hbs', 'assets/css/newsroom-newsletter.css']) {
    fs.unlinkSync(theme + '/' + file);
}
fs.writeFileSync(theme + '/legacy-editor-marker', 'preserve');
''')
docker("exec", GHOST, "sh", "-c", "touch /var/lib/ghost/content/images/seharadar-persistence-check")
docker("rm", "-f", GHOST)
start_ghost()
admin("session/", "POST", {"username": "theme-owner@example.test", "password": owner_password}, 201)
assert next(theme for theme in admin("themes/")["themes"] if theme["active"])["name"] == "seharadar-newsroom"
assert len(admin("posts/?limit=all")["posts"]) == 12
assert next(item for item in admin("settings/")["settings"] if item["key"] == "locale")["value"] == "ar"
docker("exec", GHOST, "test", "-f", "/var/lib/ghost/content/images/seharadar-persistence-check")
assert "theme-story-1" in request("/page/2/")
assert "لم تُنشر نشرة بعد" in request("/weekly-newsletter/")
docker("exec", GHOST, "node", "-e", '''
const fs = require('fs');
const assert = require('assert/strict');
const theme = '/var/lib/ghost/content/themes/manfath-newsroom';
for (const file of ['custom-newsletter.hbs', 'tag-weekly-newsletter.hbs', 'assets/css/newsroom-newsletter.css']) {
    assert.equal(fs.readFileSync(theme + '/' + file, 'utf8'), fs.readFileSync('/opt/edition-newsroom-ea97608/' + file, 'utf8'));
}
assert.equal(fs.readFileSync(theme + '/legacy-editor-marker', 'utf8'), 'preserve');
''')
print("PASS: real Ghost/MySQL, both installed themes, ZIP upload, SehaRadar activation, empty feed, logo override,")
print("single newest-featured/latest fallback lead, no first-page duplication, complete pagination, legacy/real media,")
print("home/article/tag/static/pagination/404, local logo/fonts, and recreation persistence")
print("newsletter latest/empty states, epiweek archive pagination, individual issues, draft/scheduled exclusion in both themes")
print("legacy Manfath newsletter installation preserves existing theme files and active-theme setting")
print("Browser fixtures: " + ORIGIN + " (12 clearly labeled synthetic articles)")
