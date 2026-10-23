"""Generate three standalone choices from the approved standalone baseline.

Run: uv run --no-project python deployment/print-weekly/layout_variants.py
Only docs/physical-weekly/layouts is written. No packages or application imports.
"""

from hashlib import sha256
from pathlib import Path
import json
import re

ROOT = Path(__file__).resolve().parents[2] / "docs/physical-weekly/layouts"
BASELINE = ROOT.parent / "prototype.html"

COMMON = """
/* Physical geometry is invariant; CSS below changes only composition. */
html { print-color-adjust: exact; -webkit-print-color-adjust: exact; }
.sheet { overflow: visible; }
.photo { object-fit: contain; }
.brief, .knowledge-item { min-width: 0; }
.source { display: block; }
@media screen {
  .preview { zoom: 1; }
  body { padding: 0; }
  .review-note { margin: 4mm auto; }
}
@media screen and (max-width: 1100px) { .preview { zoom: .7; } }
@media screen and (max-width: 780px) { .preview { zoom: .5; } }
@media screen and (max-width: 560px) { .preview { zoom: .32; } }
@media screen and (max-width: 360px) { .preview { zoom: .27; } }
@media screen {
  html:has(body.preview-only) .preview { zoom: 1; }
  html:has(body.preview-only) { overflow: hidden; }
  body.preview-only { background: white; }
  .preview-only .review-note { display: none; }
  .preview-only .sheet { margin: 0; }
  .preview-only.back-only .front { display: none; }
}
"""

STYLES = {
    "classic-newspaper": (
        "Classic Newspaper", "الصحيفة الكلاسيكية",
        "خبر رئيسي عريض، أعمدة تفصلها خطوط رفيعة، وصفحة معرفة بهدوء الصحيفة التقليدية.",
        """
.masthead { border-bottom: 2mm solid var(--radar); }
.front { grid-template-rows: 44mm 9mm 19mm 96mm 213mm 8mm; }
.lead { grid-template-columns: repeat(6, minmax(0, 1fr)); }
.lead figure { grid-column: 1 / span 2; align-self: start; }
.lead .copy { grid-column: 3 / span 4; column-count: 2; column-gap: 5mm; column-rule: .2mm solid var(--sweep); }
.lead h2 { font-size: 28pt; }
.headlines { column-gap: 6mm; }
.brief, .surveillance { border-inline-start: .2mm solid var(--sweep); padding-inline-start: 3mm; }
.brief h3 { font-size: 15.5pt; }
.back-main { border-inline-end: .2mm solid var(--sweep); padding-inline-end: 4mm; }
.back-main h2 { font-size: 24pt; }
.knowledge { grid-template-columns: repeat(3,minmax(0,1fr)); grid-template-rows: 10mm auto 1fr; }
.knowledge-item, .knowledge-item.seasonal, .knowledge-item.history { grid-column: auto; background: none; padding: 0; }
.knowledge-item.number { background: none; padding: 0; border-bottom: .4mm solid var(--radar); }
.knowledge-item.seasonal { grid-column: 1 / 3; column-count: 2; column-gap: 6mm; }
.knowledge-item.seasonal h3 { column-span: all; }
.knowledge-item.history { grid-column: 3; }
""",
    ),
    "editorial-magazine": (
        "Editorial Magazine", "المجلة التحريرية",
        "خبر رئيسي طولي إلى جانب موجز الأخبار؛ صور أكبر ومساحات معرفة متفاوتة الاتساع.",
        """
.front { grid-template-columns: 37% minmax(0,1fr); grid-template-rows: 44mm 9mm 19mm 312mm 8mm; }
.lead { grid-column: 1; grid-row: 4; display: flex; flex-direction: column; gap: 6mm; padding-top: 5mm; }
.lead h2 { font-size: 28pt; line-height: 1.4; }
.lead figure { order: -1; }
.lead .copy p { font-size: 14pt; line-height: 1.65; }
.lead .copy .source { font-size: 9pt; }
.headlines { grid-column: 2; grid-row: 4; grid-template-columns: repeat(2,minmax(0,1fr)); grid-template-rows: 12mm 93mm 95mm 1fr; border-top: none; border-inline-start: .2mm solid var(--sweep); padding-inline-start: 5mm; column-gap: 5mm; row-gap: 4mm; }
.brief, .surveillance { grid-column: auto; }
.brief h3 { font-size: 15pt; }
.front .footer { grid-row: 5; }
.back { grid-template-rows: 18mm 222mm 138mm 8mm; }
.back-head { background: var(--night); color: white; padding: 2mm 4mm; border-bottom: 1mm solid var(--radar); }
.back-main figure, .back-support figure { float: none; width: 100%; margin: 0 0 4mm; }
.back-main h2 { font-size: 25pt; }
.back-support h2 { font-size: 22pt; }
.knowledge { grid-template-rows: 10mm auto 1fr; row-gap: 3mm; }
.knowledge-item h3 { font-size: 17pt; }
.knowledge-item.seasonal, .knowledge-item.history { background: none; padding: 0; }
.knowledge-item.number { background: var(--pulse); }
""",
    ),
    "compact-bulletin": (
        "Compact Bulletin", "النشرة المركزة",
        "صفوف أخبار واضحة بعناوين جانبية؛ تقريران أفقيان في الخلف وشبكة معرفة سريعة التصفح.",
        """
.front { grid-template-rows: 44mm 9mm 19mm 76mm 238mm 8mm; row-gap: 2mm; }
.masthead { border-top: 1.5mm solid var(--radar); }
.lead { grid-template-columns: repeat(3,minmax(0,1fr)); grid-template-rows: auto 1fr; gap: 3mm 6mm; }
.lead h2 { grid-column: 2 / -1; grid-row: 1; font-size: 24pt; }
.lead figure { grid-column: 1; grid-row: 1 / 3; align-self: center; }
.lead .copy { grid-column: 2 / -1; grid-row: 2; }
.headlines { grid-template-columns: 1fr; grid-template-rows: 10mm repeat(5,auto) 1fr; gap: 2mm; }
.brief { grid-column: 1; display: grid; grid-template-columns: 31% minmax(0,1fr); gap: 0 5mm; border-bottom: .2mm solid var(--sweep); padding-bottom: 2mm; }
.brief h3 { grid-column: 1; grid-row: 1 / 3; font-size: 15pt; margin: 0; }
.brief p { grid-column: 2; font-size: 13pt; line-height: 1.5; }
.brief .source { grid-column: 2; margin-top: 1mm; }
.surveillance { grid-column: 1; display: grid; grid-template-columns: 31% minmax(0,1fr); gap: 5mm; align-content: start; }
.surveillance h3 { font-size: 17pt; margin: 0; }
.surveillance table { font-size: 10pt; min-width: 0; }
.back { grid-template-rows: 18mm 117mm 96mm 147mm 8mm; row-gap: 4.5mm; }
.back-main, .back-support { grid-column: 1 / -1; display: grid; grid-template-columns: 31% 1fr; gap: 3mm 6mm; align-content: start; border-bottom: .3mm solid var(--sweep); }
.back-main { grid-row: 2; }
.back-support { grid-row: 3; }
.back-main h2, .back-support h2 { grid-column: 1; font-size: 21pt; line-height: 1.4; margin: 0; }
.back-main figure, .back-support figure { grid-column: 1; grid-row: 2; width: 100%; float: none; margin: 0; }
.back-main .copy, .back-support .copy { grid-column: 2; grid-row: 1 / 3; }
.knowledge { grid-row: 4; grid-template-rows: 10mm auto 1fr; gap: 3mm 5mm; border-top: 0; padding-top: 0; }
.knowledge-item h3 { font-size: 17pt; margin-bottom: 1mm; }
.knowledge-item.seasonal, .knowledge-item.history, .knowledge-item.number { background: none; padding: 0; }
.knowledge-item.seasonal, .knowledge-item.history { border-top: .2mm solid var(--sweep); padding-top: 2mm; }
.back .footer { grid-row: 5; }
""",
    ),
}


def main():
    baseline = BASELINE.read_text()
    body = baseline.split("<body>", 1)[1]
    fonts = "\n".join(re.findall(r"@font-face\s*\{[^}]+\}", baseline))
    assert len(re.findall(r"@font-face", fonts)) == 2
    assert body.count('class="sheet ') == 2
    assert 'class="knowledge-item study"' in body
    records = {}
    choices = []
    for slug, (name, arabic, summary, css) in STYLES.items():
        # Never parse/re-serialize editorial markup: every body byte is inherited.
        head, original_body = baseline.split("<body>", 1)
        script = """<script>
const params = new URLSearchParams(location.search);
if (params.has('preview')) document.body.classList.add('preview-only');
if (params.get('side') === 'back') document.body.classList.add('back-only');
</script>"""
        output = head.replace("</title>", f" — {name}</title>")
        output = output.replace("</head>", f"<!-- {name}: scoped layout contract in layouts/DESIGN.md supersedes inherited baseline composition notes. -->\n<style>\n{COMMON}\n{css}</style>\n</head>")
        output += "<body>" + original_body.replace("</body>", script + "\n</body>")
        assert output.split("<body>", 1)[1].replace(script + "\n", "") == body
        (ROOT / f"{slug}.html").write_text(output)
        records[slug] = {"sha256": sha256(output.encode()).hexdigest(),
                         "body_and_embedded_assets": "identical to baseline"}
        previews = "".join(
            f'<div class="paper"><iframe src="{slug}.html?preview=1&side={side}" '
            f'title="{arabic} — {label}" tabindex="-1"></iframe></div>'
            for side, label in (("front", "الوجه الأمامي"), ("back", "الوجه الخلفي"))
        )
        choices.append(f'''<section class="choice"><header><h2>{arabic}</h2>
<p lang="en" dir="ltr">{name}</p></header><p>{summary}</p>
<a href="{slug}.html">افتح تخطيط {arabic}</a> · <a href="{slug}.pdf">PDF</a>
<div class="pair" aria-label="الأمامي ثم الخلفي">{previews}</div></section>''')
    index = f'''<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>رادار صحة — اختر تخطيط النشرة الورقية</title><style>
{fonts}
* {{ box-sizing: border-box; }}
body {{ margin: 0; color: #03121c; background: #fff; font-family: "Print Digits", "Print Text"; font-weight: 600; font-synthesis: none; }}
main {{ max-width: 1500px; padding: 36px 28px; margin: auto; }}
h1 {{ font-size: 36px; line-height: 1.5; margin: 0 0 12px; font-weight: 600; }}
h2 {{ font-size: 25px; margin: 0; font-weight: 600; }}
p {{ font-size: 18px; line-height: 1.7; margin: 8px 0; }}
.intro {{ max-width: 900px; margin-bottom: 28px; }}
.choices {{ display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 28px; }}
.choice {{ min-width: 0; border-top: 4px solid #0d5075; padding-top: 16px; }}
.choice header p {{ text-align: right; color: #0d5075; font-size: 16px; }}
.choice > p {{ min-height: 100px; }}
a {{ color: #0d5075; text-underline-offset: 5px; display: inline-block; padding: 12px 0; min-height: 44px; font-size: 18px; }}
a:hover {{ color: #03121c; text-decoration-thickness: 2px; }}
a:focus-visible {{ outline: 3px solid #0d5075; outline-offset: 5px; }}
::selection {{ background: #a6e7f7; }}
.pair {{ display: grid; gap: 16px; background: #e6eef4; padding: 12px; margin-top: 12px; }}
.paper {{ position: relative; width: 100%; aspect-ratio: 279 / 432; overflow: hidden; background: white; container-type: inline-size; }}
iframe {{ position: absolute; top: 0; left: 0; width: 1054.49px; height: 1632.76px; border: 0; transform-origin: top left; transform: scale(.3); pointer-events: none; }}
@supports (width: 1cqw) {{ iframe {{ transform: scale(calc(100cqw / 1054.49px)); }} }}
footer {{ margin-top: 32px; border-top: 1px solid #0d5075; padding-top: 16px; }}
@media(max-width: 1000px) {{ .choices {{ grid-template-columns: 1fr; }} .pair {{ grid-template-columns: 1fr 1fr; }} .choice > p {{ min-height: 0; }} }}
@media(max-width: 500px) {{ main {{ padding: 24px 18px; }} h1 {{ font-size: 28px; }} .pair {{ grid-template-columns: 1fr; }} }}
</style></head><body><main>
<div class="intro"><h1>ثلاثة تخطيطات للنشرة الورقية</h1>
<p>رادار صحة · الأسبوع <bdi>41</bdi> / <bdi>2026</bdi> — المحتوى والصور والخطوط نفسها، بثلاث طرق للقراءة.</p>
<p>وجهان، <bdi>279 × 432 mm</bdi>، وهوامش <bdi>14 mm</bdi>. المعاينات مصغّرة؛ افتح التخطيط لقراءة النص والطباعة بالحجم الفعلي.</p></div>
<div class="choices">{''.join(choices)}</div>
<footer><p>للطباعة: حجم مخصص <bdi>279 × 432 mm</bdi>، مقياس <bdi>100%</bdi>، بدون رؤوس وتذييلات المتصفح، مع طباعة الخلفيات. استخدم الطباعة على الوجهين على الحافة الطويلة.</p>
<p>تعمل ملفات HTML دون اتصال بالإنترنت. تبقى موافقة النسخة المطبوعة بالحجم الفعلي مطلوبة.</p></footer>
</main></body></html>'''
    (ROOT / "index.html").write_text(index)
    (ROOT / "generation.json").write_text(json.dumps({
        "baseline_sha256": sha256(baseline.encode()).hexdigest(),
        "checks": "Exact body equality; fonts, logo, images, text, sources and study inherited unchanged",
        "variants": records,
    }, indent=2) + "\n")
    print("Generated 3 standalone layouts + offline chooser; exact body/assets preserved.")


if __name__ == "__main__":
    main()
