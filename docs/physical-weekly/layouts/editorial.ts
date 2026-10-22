// bun docs/physical-weekly/weeklyV2/editorial.ts [--check]
// Recompose the immutable standalone edition; no network or dependencies.
import assert from "node:assert/strict";

const source = await Bun.file(new URL("../prototype.html", import.meta.url)).text();
const target = new URL("editorial.html", import.meta.url);
const css = await Bun.file(new URL("editorial.css", import.meta.url)).text();
assert(process.argv.slice(2).every(arg => arg === "--check"), "Use only --check");

// This extractor targets the saved, quoted HTML format, not arbitrary HTML.
function element(html: string, marker: string): string {
  const at = html.indexOf(marker);
  assert(at >= 0, `Missing ${marker}`);
  const start = html.lastIndexOf("<", at);
  const tag = html.slice(start).match(/^<([a-z][\w-]*)\b/i)?.[1];
  assert(tag, `Invalid element: ${marker}`);
  const tags = new RegExp(`<(/?)${tag}\\b[^>]*>`, "g");
  tags.lastIndex = start;
  let depth = 0;
  for (let match; (match = tags.exec(html));) {
    depth += match[1] ? -1 : 1;
    if (depth === 0) return html.slice(start, tags.lastIndex);
  }
  throw new Error(`Unclosed ${marker}`);
}
const slot = (id: string) => element(source, `data-slot="${id}"`);
const fonts = source.match(/@font-face\s*\{[^}]+\}/g)!;
assert.equal(fonts.length, 2);
const masthead = slot("F-masthead");
const logo = masthead.match(/<img\b[^>]*>/)![0];
const frontHeader = `<header class="masthead" data-slot="F-masthead">
  <div class="brand">${logo}${element(masthead, "<h1>")}</div>
  ${element(masthead, 'class="week-banner"')}
  ${element(masthead, 'class="date-range"')}
</header>`;
const briefs = [1, 2, 3].map(n => `<div class="news-column">${slot(`F-brief-${n}`)}${slot(n === 3 ? "F-surveillance" : `F-brief-${n + 3}`)}</div>`).join("\n");
const headlines = element(source, 'class="headlines sixcol"');
const knowledge = element(source, 'class="knowledge sixcol"');
const main = `<main class="preview">
<section class="sheet front" aria-label="الوجه الأمامي">
${frontHeader}
<div class="editorial-opening">${slot("F-summary")}${slot("F-opening")}</div>
${slot("F-lead")}
<section class="headlines" aria-label="أبرز أخبار الأسبوع">
${element(headlines, 'class="section-title"')}<div class="news-columns">${briefs}</div>
</section>
${slot("F-footer")}
</section>
<section class="sheet back" aria-label="الوجه الخلفي">
${slot("B-masthead")}
${slot("B-main")}
<div class="back-desk">
${slot("B-support")}
<section class="knowledge" aria-label="معرفة">
${element(knowledge, 'class="section-title"')}
<div class="knowledge-top">${slot("B-section-1")}${slot("B-section-2")}</div>
${slot("B-section-3")}
<div class="knowledge-bottom">${slot("B-section-4")}${slot("B-section-5")}</div>
</section>
</div>
${slot("B-footer")}
</section>
</main>`;
const output = `<!doctype html>
<html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>رادار صحة | THE EDITORIAL | 41</title>
<style>${fonts.join("\n")}\n${css}</style></head><body>
<!-- Layout A: THE EDITORIAL. Geometry is specified, not browser/PDF certified. -->
${element(source, 'class="review-note"')}
${main}
</body></html>\n`;

const matches = (html: string, pattern: RegExp) => [...html.matchAll(pattern)].map(m => m[0]).sort();
const text = (html: string) => html.replace(/<[^>]+>/g, "\n").split("\n").map(s => s.trim()).filter(Boolean).sort();
function verify(html: string) {
  const originalMain = element(source, 'class="preview"');
  const generatedMain = element(html, 'class="preview"');
  assert.deepEqual(text(generatedMain), text(originalMain), "Every text fragment must survive exactly once");
  assert.deepEqual(matches(html, /data:[^"\s)]+/g), matches(source, /data:[^"\s)]+/g), "Exact embedded font/logo/photo bytes");
  assert.deepEqual(matches(generatedMain, /<img\b[^>]*>/g), matches(originalMain, /<img\b[^>]*>/g), "Images and saved alt/dimensions");
  assert.deepEqual(matches(generatedMain, /data-source-url="[^"]*"/g), matches(originalMain, /data-source-url="[^"]*"/g), "Source URLs, including empty ones");
  const ids = [...originalMain.matchAll(/data-slot="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(matches(generatedMain, /data-slot="[^"]+"/g), matches(originalMain, /data-slot="[^"]+"/g), "All slots exactly once");
  for (const id of ids.filter(id => id !== "F-masthead")) {
    assert.equal(element(generatedMain, `data-slot="${id}"`), slot(id), `Unmodified complete section ${id}`);
  }
  assert.equal(matches(generatedMain, /class="sheet (?:front|back)"/g).length, 2);
  assert.equal(matches(generatedMain, /class="news-column"/g).length, 3);
  assert(html.includes('class="back-desk"') && html.includes('class="editorial-opening"'));
  assert(css.includes("size: 279mm 432mm") && css.includes("padding: 14mm"));
  assert(css.includes("font-size: 12.5pt") && css.includes("object-fit: contain"));
  assert(!/overflow\s*:\s*(hidden|clip)|line-clamp|text-overflow|display\s*:\s*none/i.test(css), "No concealed content");
  assert(!/<(?:script|link)\b/i.test(html), "Standalone, dependency-free edition");
  return ids.length;
}
const count = verify(output);
// Exercise the preservation checks, not just the happy path.
assert.throws(() => verify(output.replace("تصدّرت", "")), /text fragment/);
assert.throws(() => verify(output.replace("data:image/png;base64,", "data:image/png;base64,AAAA")), /embedded/);
assert.throws(() => verify(output.replace('data-source-url="https:', 'data-source-url="http:')), /Source URLs/);
assert.throws(() => verify(output.replace('data-slot="B-section-2"', 'data-slot="missing"')), /slots/);
if (process.argv.includes("--check")) {
  const saved = await Bun.file(target).text();
  verify(saved);
  assert.equal(saved, output, "Stale editorial.html: rerun generator");
} else {
  await Bun.write(target, output);
}
console.log(`PASS: ${count} slots; complete text/sources; 2 fonts + 4 images byte-identical; two sheet containers; 4 negative mutation checks; deterministic output. Physical fit requires separate rendering review.`);
