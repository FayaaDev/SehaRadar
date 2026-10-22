import assert from "node:assert/strict";

// Saved artifact only: no network, dependencies, editorial rewriting or live data.
const input = new URL("../prototype.html", import.meta.url);
const output = new URL("atlas.html", import.meta.url);
const original = await Bun.file(input).text();
const css = await Bun.file(new URL("atlas.css", import.meta.url)).text();

// These known, balanced source elements may contain nested elements of the same tag.
function element(html: string, attribute: string): string {
  const starts = [...html.matchAll(/<[a-z][^>]*>/g)].filter(m => m[0].includes(attribute));
  assert.equal(starts.length, 1, `Unique element: ${attribute}`);
  const start = starts[0].index!;
  const tag = starts[0][0].match(/^<(\w+)/)![1];
  let depth = 0;
  for (const token of html.slice(start).matchAll(new RegExp(`</?${tag}\\b[^>]*>`, "g"))) {
    depth += token[0].startsWith("</") ? -1 : 1;
    if (!depth) return html.slice(start, start + token.index! + token[0].length);
  }
  throw new Error(`Unclosed ${attribute}`);
}
const slot = (id: string) => element(original, `data-slot="${id}"`);
const fonts = original.match(/@font-face\s*\{[^}]+\}/g)!;
assert.equal(fonts.length, 2);
const front = element(original, 'class="sheet front"');
const back = element(original, 'class="sheet back"');
const surveillance = element(original, 'class="surveillance"');
const sectionTitle = (name: string) => element(element(original, `class="${name} sixcol"`), 'class="section-title"');
const generated = `<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>رادار صحة | THE WEEKLY ATLAS | 41</title>
<style>${fonts.join("\n")}\n${css}</style>
</head>
<body>
${element(original, 'class="review-note"')}
<main class="preview">
<section class="sheet front" aria-label="الوجه الأمامي">
${slot("F-masthead")}
<div class="front-spread">
<aside class="summary-rail">${slot("F-summary")}${slot("F-opening")}${surveillance}</aside>
${slot("F-lead")}
</div>
<section class="briefs" aria-label="أبرز أخبار الأسبوع">
${sectionTitle("headlines")}
<div class="brief-grid">${[1, 2, 3, 4, 5].map(n => slot(`F-brief-${n}`)).join("\n")}</div>
</section>
${slot("F-footer")}
</section>
<section class="sheet back" aria-label="الوجه الخلفي">
${slot("B-masthead")}
<div class="back-spread">
<div class="article-stack">${slot("B-main")}${slot("B-support")}</div>
<aside class="knowledge-rail" aria-label="معرفة">${sectionTitle("knowledge")}${[1, 2, 3, 4, 5].map(n => slot(`B-section-${n}`)).join("\n")}</aside>
</div>
${slot("B-footer")}
</section>
</main>
</body>
</html>
`;

const text = (html: string) => html.replace(/<[^>]*>/g, " ").replace(/\s+/g, " ").trim();
const sorted = (html: string, pattern: RegExp) => [...html.matchAll(pattern)].map(m => m[0]).sort();
function verify(html: string) {
  assert.equal((html.match(/class="sheet (?:front|back)"/g) || []).length, 2);
  assert.ok(html.includes(`<style>${fonts.join("\n")}\n${css}</style>`), "Exact embedded fonts and layout rules");
  // Whole original modules remain byte-for-byte identical, including their sources,
  // figures, captions, alt text, bidi spans and complete body paragraphs.
  const ids = [...original.matchAll(/data-slot="([^"]+)"/g)].map(m => m[1]);
  assert.equal(ids.length, 20);
  for (const id of ids) assert.equal(element(html, `data-slot="${id}"`), slot(id), id);
  assert.equal(element(html, 'class="surveillance"'), surveillance);
  for (const [page, before] of [["front", front], ["back", back]]) {
    const after = element(html, `class="sheet ${page}"`);
    // Text-node inventory also catches stray invented or duplicated copy outside slots.
    assert.deepEqual(sorted(after, />[^<>]+</g).map(s => text(s.slice(1, -1))).filter(Boolean).sort(),
      sorted(before, />[^<>]+</g).map(s => text(s.slice(1, -1))).filter(Boolean).sort(), `${page}: all text exactly once`);
    assert.deepEqual(sorted(after, /data-source-url="[^"]*"/g), sorted(before, /data-source-url="[^"]*"/g));
  }
  assert.deepEqual(sorted(html, /data:(?:image|font)\/[^"')\s]+/g), sorted(original, /data:(?:image|font)\/[^"')\s]+/g), "Exact asset bytes and counts");
  assert.ok(element(html, 'class="summary-rail"').includes(surveillance));
  assert.ok(element(html, 'class="front-spread"').includes(slot("F-lead")));
  assert.equal((element(html, 'class="knowledge-rail"').match(/class="knowledge-item/g) || []).length, 5);
  assert.ok(element(html, 'class="article-stack"').includes(slot("B-support")));
  assert.ok(css.includes("size: 279mm 432mm") && css.includes("padding: 14mm"));
  assert.ok(!/overflow\s*:\s*(hidden|clip)|line-clamp|text-overflow|object-fit:\s*cover/.test(css));
  assert.ok(css.includes("font-size: 12.5pt"));
}
verify(generated);
for (const [from, to] of [
  ["الحصبة مرض شديد العدوى،", ""],
  [">2.8</bdi>", ">2.9</bdi>"],
  ["BBC News", "Unknown source"],
  ['data-slot="B-section-2"', 'data-slot="B-section-9"'],
  ["data:image/png;base64,iVBOR", "data:image/png;base64,xVBOR"],
  ["padding: 14mm", "padding: 12mm"],
]) {
  assert.ok(generated.includes(from));
  assert.throws(() => verify(generated.replace(from, to)), `Reject mutation: ${from}`);
}
if (process.argv.includes("--check")) {
  const saved = await Bun.file(output).text();
  verify(saved);
  assert.equal(saved, generated, "Deterministic saved artifact");
} else {
  await Bun.write(output, generated);
}
assert.equal(await Bun.file(input).text(), original, "Original unchanged");
console.log("PASS: two-page structure; 20 intact modules; complete text/sources; exact embedded assets; six negative mutations; " +
  (process.argv.includes("--check") ? "saved output reproducible." : "atlas.html generated."));
console.log("Physical fit is planned, not rendered or verified. No browser, Docker or PDF checks performed.");
