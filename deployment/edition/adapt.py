"""Apply the EpiNews overlay to the checksum-pinned, compiled Edition source."""
import json
from pathlib import Path
import re
import shutil
import sys

theme = Path(sys.argv[1])
overlay = Path(__file__).parent


def replace(path, old, new):
    file = theme / path
    text = file.read_text()
    assert old in text, f"Upstream Edition changed: {path}"
    file.write_text(text.replace(old, new))


replace("default.hbs", '<html lang="{{@site.locale}}">', '<html lang="{{@site.locale}}" dir="rtl">')
replace("default.hbs", '{{meta_title}}', '{{meta_title page=" (صفحة %)"}}')
replace("default.hbs", '{{body_class}}', '{{> "public-body-class"}}')
replace("default.hbs", '{{ghost_head}}', '{{ghost_head}}\n    <link rel="stylesheet" href="{{asset "css/newsroom-rtl.css"}}">')
replace("default.hbs", '<div class="site">', '''<!--
THESIS: Edition's quiet chronological publication, adapted for Arabic readers.
OWN-WORLD: Upstream white canvas, fine rules, generous reading column, system typography.
STORY: Browse dated news, read attributed articles, follow topics and adjacent posts.
FIRST VIEWPORT: Edition masthead, publication description, featured stories and dated feed.
FORM: User-pinned Edition; preserve upstream composition and responsive breakpoints.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, and DESIGN.md
-->
<a class="newsroom-skip" href="#newsroom-content">انتقل إلى المحتوى</a>
<div class="site">''')
replace("default.hbs", '<div class="site-content">', '<div class="site-content" id="newsroom-content" tabindex="-1">')

# Retain Edition's navigation/search layout, removing the membership branch entirely.
file = theme / "default.hbs"
text = file.read_text()
start = text.index('                {{#unless @site.members_enabled}}', text.index('<div class="gh-head-actions">'))
end = text.index('\n            </div>', start)
text = text[:start] + '''                {{^match @custom.navigation_layout "Stacked"}}
                    <button class="gh-search gh-icon-btn" aria-label="ابحث في الموقع" data-ghost-search>{{> "icons/search"}}</button>
                {{/match}}''' + text[end:]
text = text.replace('{{#unless @site.members_enabled}}', '').replace('                {{/unless}}', '')
file.write_text(text)

file = theme / "partials/cover.hbs"
text = file.read_text()
start = text.index('        {{#if @site.members_enabled}}')
end = text.index('    </div>', start)
text = text[:start] + text[end:]
start = text.index('                {{#unless @member}}')
end = text.index('                {{/unless}}', start) + len('                {{/unless}}')
text = text[:start] + '                {{@site.description}}' + text[end:]
text = text.replace('<button class="button-icon cover-arrow">', '<button class="button-icon cover-arrow" aria-label="تصفّح الأخبار">')
file.write_text(text)

(theme / "partials/comments.hbs").write_text('{{! Member discussions are outside EpiNews scope. }}\n')
(theme / "partials/content-cta.hbs").write_text('{{{html}}}\n<p>هذا المقال غير متاح للقراءة العامة.</p>\n')
replace("partials/loop.hbs", '''            {{#if @site.comments_enabled}}
                {{comment_count autowrap="div" class="feed-comments"}}
            {{/if}}''', '')
replace("partials/content.hbs", '''            {{#if @custom.show_author}}
            <div class="single-footer-top">
                <h3 class="single-footer-title">Published by:</h3>
                <div class="author-list">
                    {{#foreach authors}}
                        <div class="author-image-placeholder u-placeholder square">
                            <a href="{{url}}" title="{{name}}">
                                {{#if profile_image}}
                                    <img class="author-image u-object-fit" src="{{img_url profile_image size="xs"}}" alt="{{name}}" loading="lazy">
                                {{else}}
                                    <span class="u-object-fit">{{> "icons/avatar"}}</span>
                                {{/if}}
                            </a>
                        </div>
                    {{/foreach}}
                </div>
            </div>
            {{/if}}''', '')

labels = {
    "Search this site": "ابحث في الموقع", "Toggle menu": "القائمة",
    "Previous post": "المقال السابق",
    "Next post": "المقال التالي", "Published by:": "نشره:",
    "You might also like...": "اقرأ أيضًا", "Close (Esc)": "إغلاق (Esc)",
    "Toggle fullscreen": "عرض بملء الشاشة", "Zoom in/out": "تكبير أو تصغير",
    "Previous (arrow left)": "الصورة السابقة", "Next (arrow right)": "الصورة التالية",
    'title="Share"': 'title="مشاركة"',
}
file = theme / "default.hbs"
text, removed = re.subn(
    r'\s*<div class="gh-powered-by">\s*<a href="https://ghost\.org/" target="_blank" rel="noopener">Powered by Ghost</a>\s*</div>',
    '', file.read_text())
assert removed == 1, "Upstream Edition attribution changed"
file.write_text(text)
for file in theme.rglob("*.hbs"):
    text = file.read_text()
    text = text.replace('{{post_class}}', '{{> "public-post-class"}}')
    for old, new in labels.items():
        text = text.replace(old, new)
    text = text.replace('{{reading_time}}', '{{reading_time minute="وقت القراءة: دقيقة واحدة" minutes="وقت القراءة (بالدقائق): %"}}')
    file.write_text(text)

for name in ("index.hbs", "tag.hbs", "author.hbs"):
    replace(name, '{{> "loop"}}\n        {{/foreach}}', '{{> "loop"}}\n        {{else}}\n            <p class="newsroom-empty">ستظهر الأخبار هنا بعد نشرها.</p>\n        {{/foreach}}')
replace("index.hbs", '{{#if @site.cover_image}} with-full-cover is-head-transparent{{/if}}',
        '{{#is "home"}}{{#if @site.cover_image}} with-full-cover is-head-transparent{{/if}}{{/is}}')

# Native links preserve pagination with keyboard access and without JavaScript.
shutil.copyfile(overlay / "pagination.hbs", theme / "partials/pagination.hbs")
shutil.copyfile(overlay / "public-post-class.hbs", theme / "partials/public-post-class.hbs")
# Keep Ghost's home/paged/private/font classes in a tag-free context; add public route classes.
shutil.copyfile(overlay / "public-body-class.hbs", theme / "partials/public-body-class.hbs")
shutil.copyfile(overlay / "error-404.hbs", theme / "error-404.hbs")
for name in ("custom-newsletter.hbs", "tag-weekly-newsletter.hbs"):
    shutil.copyfile(overlay / name, theme / name)
shutil.copyfile(overlay / "newsroom-rtl.css", theme / "assets/css/newsroom-rtl.css")
shutil.copyfile(overlay / "newsroom-newsletter.css", theme / "assets/css/newsroom-newsletter.css")
(theme / "assets/js").mkdir(exist_ok=True)
shutil.copyfile(overlay / "PROVENANCE.md", theme / "NEWSROOM-PROVENANCE.md")
package = json.loads((theme / "package.json").read_text())
package["name"] = "edition-epinews-ea97608"
custom = package["config"]["custom"]
custom["feed_title"]["default"] = "آخر الأخبار"
custom["featured_title"]["default"] = "أخبار مختارة"
custom["feed_layout"]["default"] = "Text-only"
del custom["email_signup_text"]
del custom["show_author"]
(theme / "package.json").write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n")

# Build-time regression checks: missing upstream anchors, provenance or member UI fail the image.
assert (theme / "LICENSE").is_file()
assert (theme / "assets/built/screen.css").stat().st_size > 10000
assert (theme / "assets/built/main.min.js").stat().st_size > 10000
assert "thmanyahsans" not in (theme / "assets/css/newsroom-rtl.css").read_text()
for file in theme.rglob("*.hbs"):
    assert '{{post_class' not in file.read_text(), file
    assert '{{body_class' not in file.read_text() or file.name == 'public-body-class.hbs', file
    assert 'data-portal' not in file.read_text(), file
    assert 'data-members-form' not in file.read_text(), file
