"""Apply SehaRadar's public-health publication identity to a COPY of the adapted Edition theme."""
import json
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile, ZIP_DEFLATED

theme = Path(sys.argv[1])
overlay = Path(__file__).parent
package = json.loads((theme / "package.json").read_text())
assert package["name"] == "edition-newsroom-ea97608", "Expected adapted, pinned Edition"


def replace(path, old, new):
    file = theme / path
    text = file.read_text()
    assert text.count(old) == 1, f"Edition overlay changed: {path}: {old}"
    file.write_text(text.replace(old, new))


file = theme / "default.hbs"
text = file.read_text()
start = text.index('<body class=')
end = text.index('<!--', start)
text = text[:start] + '<body class="{{> "public-body-class"}} is-head-left-logo">\n' + text[end:]
start = text.index('<!--\nTHESIS:')
end = text.index('-->', start) + 3
text = text[:start] + '''<!--
SEHARADAR DESIGN CONTRACT — Read: browse real news, follow topics, read attributed articles.
THESIS: SehaRadar's quiet public-health news publication, not a marketing landing page or dashboard.
OWN-WORLD: light #e9eff4 blue-grey canvas, #0b1a27 ink, #0d5075/#135f87 radar blue, #445b6e muted, #c3d0dc rules;
dark #03121c canvas, #e6eef4 ink, #45d2e7/#6fd6ef radar cyan, #a9bfd0 muted, #1b2d3d rules;
radar-cyan accents; automatic light/dark tokens; bundled Noto Naskh Arabic; logo-mark wordmark until a Ghost logo is set.
STORY: Browse dated news, follow real topics, read attributed articles with native pagination.
FIRST VIEWPORT: Sticky 72px brand/navigation, introduction, one horizontal image-led story, compact dated rows.
FORM: SehaRadar identity; 1240px max, 40/20px gutters, 116/96px logo, narrow prose.
States: newest featured or latest published lead; branded legacy image fallback; empty/tag/author/page/404.
LAYOUT: Native RTL grid; 16:9 lead image, headline/excerpt/date; stacked mobile, thumbnail rows.
PAGINATION: Skip the lead only in its current homepage feed; preserve Ghost page boundaries and every story.
ACCESS: Visible focus, natural DOM order, mixed-script wrapping; no slider or member UI.
FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, and DESIGN.md
-->''' + text[end:]
file.write_text(text)

replace("default.hbs", '    <link rel="stylesheet" href="{{asset "css/newsroom-rtl.css"}}">',
        '    <link rel="stylesheet" href="{{asset "css/newsroom-rtl.css"}}">\n    <link rel="stylesheet" href="{{asset "css/seharadar.css"}}">')
replace("default.hbs", '''                        {{#if @site.logo}}
                            <img src="{{@site.logo}}" alt="{{@site.title}}">
                        {{else}}
                            {{@site.title}}
                        {{/if}}''', '                        {{> "seharadar-logo"}}')
replace("default.hbs", '''                    {{#match @custom.navigation_layout "Stacked"}}
                        <button class="gh-search gh-icon-btn" aria-label="ابحث في الموقع" data-ghost-search>{{> "icons/search"}}</button>
                    {{/match}}''', '')
replace("default.hbs", '                {{^match @custom.navigation_layout "Stacked"}}\n', '')
replace("default.hbs", '                {{/match}}\n', '')
replace("default.hbs", '<nav class="gh-head-menu">', '<nav class="gh-head-menu" aria-label="التنقل الرئيسي">')
replace("default.hbs", 'class="gh-head-menu" aria-label="التنقل الرئيسي"',
        'class="gh-head-menu" id="seharadar-navigation" aria-label="التنقل الرئيسي"')
replace("default.hbs", '<button class="gh-burger" aria-label="القائمة"></button>',
        '<button class="gh-burger" aria-label="القائمة" aria-controls="seharadar-navigation" aria-expanded="false"></button>')
replace("default.hbs", '<script src="{{asset "built/main.min.js"}}"></script>',
        '<script src="{{asset "built/main.min.js"}}"></script>\n<script defer src="{{asset "js/seharadar.js"}}"></script>')
replace("default.hbs", '''    {{#is "home"}}
        {{> "cover"}}
        {{#if @custom.show_featured_posts}}
            {{> "featured-posts"}}
        {{/if}}
    {{/is}}
''', '')
replace("default.hbs", '''            <div class="gh-copyright">
                {{@site.title}} © {{date format="YYYY"}}
            </div>''', '''            <div class="seharadar-foot-brand">
                <a class="seharadar-foot-logo" href="{{@site.url}}">{{> "seharadar-logo"}}</a>
                <div class="gh-copyright">{{#if @site.logo}}{{@site.title}} {{/if}}© {{date format="YYYY"}}</div>
                <div class="seharadar-foot-social">
                    <a class="seharadar-foot-x" href="https://x.com/SehaRadar" target="_blank" rel="noopener noreferrer" aria-label="رادار صحة على X">{{> "icons/twitter"}}</a>
                    <a class="seharadar-foot-instagram" href="https://www.instagram.com/SehaRadar/" target="_blank" rel="noopener noreferrer" aria-label="رادار صحة على إنستغرام">{{> "icons/instagram"}}</a>
                </div>
            </div>''')
replace("default.hbs", 'يعمل بواسطة Ghost', 'Powered by Ghost')
replace("default.hbs", '<nav class="gh-foot-menu">', '<nav class="gh-foot-menu" aria-label="روابط إضافية">')

# SehaRadar owns its native lead/feed; Edition's pagination and other routes stay intact.
shutil.copyfile(overlay / "index.hbs", theme / "index.hbs")
for name in ("seharadar-lead", "seharadar-feed", "seharadar-image", "loop"):
    shutil.copyfile(overlay / f"{name}.hbs", theme / f"partials/{name}.hbs")
replace("partials/content.hbs", '''            {{/unless}}
            {{/if}}''', '''            {{/unless}}
            {{else}}
                {{#is "post"}}
                {{#unless no_image}}
                    <figure class="single-media seharadar-legacy-media">
                        {{> "seharadar-image" size="l" sizes="(min-width: 1320px) 920px, calc(100vw - 40px)" loading="eager"}}
                    </figure>
                {{/unless}}
                {{/is}}
            {{/if}}''')
replace("partials/content.hbs", '<h3 class="single-footer-title">نشره:</h3>',
        '<h3 class="single-footer-title">نشره:</h3>\n                <div class="seharadar-author-names">{{authors}}</div>')

shutil.copyfile(overlay / "seharadar-logo.hbs", theme / "partials/seharadar-logo.hbs")
shutil.copyfile(overlay / "seharadar.css", theme / "assets/css/seharadar.css")
shutil.copyfile(overlay / "seharadar.js", theme / "assets/js/seharadar.js")
shutil.copyfile(overlay / "seharadar-logo.png", theme / "assets/images/seharadar-logo.png")
for font in sorted((overlay / "fonts").iterdir()):
    shutil.copyfile(font, theme / "assets/fonts" / font.name)
shutil.copyfile(overlay / "PROVENANCE.md", theme / "SEHARADAR-PROVENANCE.md")
package["name"] = "seharadar-newsroom"
package["description"] = "SehaRadar public-health news publication, based on checksum-pinned Edition with Arabic RTL support."
for setting in ("navigation_layout", "title_font", "body_font", "publication_cover_style",
                "feed_layout", "show_featured_posts", "featured_title"):
    package["config"]["custom"].pop(setting)
(theme / "partials/cover.hbs").unlink()
(theme / "partials/featured-posts.hbs").unlink()
(theme / "package.json").write_text(json.dumps(package, ensure_ascii=False, indent=2) + "\n")

# Fail the build when inherited behavior or theme packaging is lost.
for name in ("LICENSE", "NEWSROOM-PROVENANCE.md", "SEHARADAR-PROVENANCE.md",
             "assets/fonts/noto-naskh-arabic-arabic-400-normal.woff2", "assets/fonts/noto-naskh-arabic-arabic-700-normal.woff2",
             "assets/fonts/noto-naskh-arabic-latin-400-normal.woff2", "assets/fonts/noto-naskh-arabic-latin-700-normal.woff2",
             "assets/fonts/OFL.txt",
             "assets/built/main.min.js", "assets/built/screen.css", "assets/images/seharadar-logo.png",
             "tag.hbs", "author.hbs", "page.hbs", "post.hbs", "error-404.hbs", "partials/pswp.hbs"):
    assert (theme / name).is_file(), name
for name in ("index.hbs", "tag.hbs", "author.hbs"):
    assert "{{pagination}}" in (theme / name).read_text(), name
root = (theme / "default.hbs").read_text()
assert 'dir="rtl"' in root and 'data-ghost-search' in root and 'class="gh-burger"' in root
assert '{{navigation type="secondary"}}' in root and '{{navigation}}' in root
assert '{{> "cover"}}' not in root and 'is-head-transparent' not in root
for file in theme.rglob("*.hbs"):
    text = file.read_text()
    assert '{{post_class' not in text, file
    assert '{{body_class' not in text or file.name == 'public-body-class.hbs', file
    assert 'data-portal' not in text and 'data-members-form' not in text, file

# Upload-ready archive: root-level theme files, no build adapters or upstream tooling.
with ZipFile(sys.argv[2], "w", ZIP_DEFLATED) as archive:
    for file in sorted(theme.rglob("*")):
        path = file.relative_to(theme)
        if file.is_file() and (path.parts[0] in ("assets", "partials") or
                               file.suffix == ".hbs" or
                               str(path) in ("package.json", "LICENSE", "NEWSROOM-PROVENANCE.md", "SEHARADAR-PROVENANCE.md")):
            archive.write(file, str(path))
with ZipFile(sys.argv[2]) as archive:
    assert archive.testzip() is None
    assert {"package.json", "default.hbs", "index.hbs", "LICENSE"} <= set(archive.namelist())
    assert not any(name.endswith((".py", ".cjs")) for name in archive.namelist())
