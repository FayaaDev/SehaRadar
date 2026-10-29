"""Standalone Chrome check: mount repository at /repo; no services or data needed."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parents[2]
script = (root / "deployment/smoke-branding/expert-statement.js").read_text()
css = "\n".join((root / file).read_text() for file in (
    "public-web/public/reader/edition.css",
    "public-web/public/reader/newsroom-rtl.css",
    "deployment/smoke-branding/branding.css",
))
statement = '<aside class="epinews-expert-statement" dir="rtl"><p><strong>خبراء رادار صحة:</strong> A &amp; B\n' + 'long-text-' * 50 + '</p></aside>'
body = '<p id="edited">Edited <em>article</em> &amp; citation</p>'
cases = [
    (statement + body, "post-template", True),
    ('<!--kg-card-begin: html-->\n' + statement + body, "post-template", True),
    (statement + statement + body, "post-template", True),
    (body + statement, "post-template", False),
    ('<div>' + statement + '</div>' + body, "post-template", False),
    (body, "post-template", False),
    (statement + body, "post-template tag-weekly-newsletter", False),
    (statement + body, "page-template", False),
]
checks = """
const content = document.querySelector('.single-content');
const original = content.innerHTML;
const node = content.querySelector('aside');
const edited = document.querySelector('#edited');
const editedHTML = edited.outerHTML;
"""
verify = """
const moved = document.querySelector('.single-header > aside');
const assert = (ok, why) => { if (!ok) throw Error(why); };
assert(Boolean(moved) === EXPECTED, 'scope');
assert(document.querySelector('#edited') === edited && edited.outerHTML === editedHTML, 'edited node');
if (EXPECTED) {
  assert(moved === node, 'same node');
  assert(document.querySelector('h1').nextElementSibling === moved, 'headline order');
  assert(moved.nextElementSibling.tagName === 'FIGURE', 'image order');
  assert(getComputedStyle(moved).whiteSpace === 'pre-wrap', 'newlines');
  assert(document.documentElement.scrollWidth <= innerWidth, 'overflow');
} else assert(content.innerHTML === original, 'untouched fallback');
document.body.dataset.result = 'PASS';
"""
with tempfile.TemporaryDirectory() as tmp:
    for width in (1440, 390):
        for index, (content, classes, expected) in enumerate(cases):
            html = f'''<!doctype html><html dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><style>{css}</style>
<body class="{classes}"><main class="site-main"><article class="single"><header class="single-header gh-canvas"><h1 class="single-title">Headline</h1><figure class="single-media">Image</figure></header><div class="single-content gh-content gh-canvas">{content}</div></article></main>
<script>{checks}</script><script>{script}</script><script>{script}</script><script>{verify.replace('EXPECTED', str(expected).lower())}</script></body></html>'''
            file = Path(tmp) / "check.html"
            file.write_text(html)
            result = subprocess.run(["google-chrome", "--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage", f"--window-size={width},1000", "--dump-dom", file.as_uri()], capture_output=True, text=True, timeout=30)
            assert result.returncode == 0 and 'data-result="PASS"' in result.stdout, (width, index, result.stderr, result.stdout)
print("PASS: 16 desktop/mobile origin cases; node identity, order, idempotence, scope, newline CSS and overflow")
