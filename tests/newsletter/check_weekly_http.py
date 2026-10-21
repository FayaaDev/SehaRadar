"""Read-only route checks against isolated smoke; no content or session writes."""
import os
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


origin = os.getenv("EPINEWS_TEST_ORIGIN", "http://localhost:19080")
client = build_opener(NoRedirect)


def read(route, cookie=None):
    request = Request(origin + route, headers={"Cookie": cookie} if cookie else {})
    try:
        response = client.open(request, timeout=20)
    except HTTPError as error:
        response = error
    return response.code, response.headers, response.read().decode("utf-8", errors="replace")


status, headers, body = read("/")
assert status == 301 and headers["Location"] == "/news/"
status, headers, body = read("/weekly-newsletter/")
assert status == 200, status
assert "private, no-store" in headers["Cache-Control"]
assert "النشرة الوبائية الاسبوعية" in body and "النشرات السابقة" in body
assert "الرئيسية" not in body and "مسودة الاسبوع" not in body
assert "data-key=" not in body
assert body.index('/news/\">اخبار') < body.index('/weekly-newsletter/\">النشرة الوبائية الاسبوعية') < body.index('/tag/weekly-newsletter/\">النشرات السابقة')
status, headers, body = read('/news/')
assert status == 200, status
assert '<h1 class="single-title">اخبار</h1>' in body
assert 'private, no-store' in headers['Cache-Control']
for route in ["/rss/", "/sitemap.xml", "/sitemap-posts.xml", "/llms.txt", "/llms-full.txt",
              "/p/preview-token/", "/tag/health/", "/author/editor/", "/page/2/",
              "/not-a-published-issue/", "/members/api/site/"]:
    assert read(route)[0] == 404, route
for root in ["/ghost/api/content/", "/ghost/api/v2/content/", "/ghost/api/v3/content/",
             "/ghost/api/v4/content/", "/ghost/api/canary/content/"]:
    assert read(root + "posts/")[0] in (401, 403), 'Native Content API requires a reader key'
for route in ["/ghost/staff-weekly/", "/ghost/staff-data/", "/ghost/staff-preview/article/",
              "/ghost/staff-weekly/data?page=1", "/api/staff/weekly"]:
    for cookie in [None, "ghost-admin-api-session=forged; ghost-admin-toolbar=forged"]:
        assert read(route, cookie)[0] == 410, route
for route in ["/admin", "/admin/", "/admin/deep/link", "/admin/assets/main.js"]:
    status, headers, _ = read(route)
    assert status == 308 and headers["Location"] == "/ghost/", route
assert read("/ghost/")[0] == 200
assert read("/health")[0] == 200
assert read("/assets/built/screen.css")[0] == 200
print("Live anonymous routing: permanent root redirect to news, three public tabs, news feed, latest-only weekly page, retired staff/preview, blocked discovery, native Content API key validation, admin redirects, shared assets and health passed")
