import assert from "node:assert/strict";

// Deliberately targets the saved standalone artifact, not the live renderer.
const input = new URL("../prototype.html", import.meta.url);
const output = new URL("./prototype.html", import.meta.url);
const original = await Bun.file(input).text();
const cssPattern = /^    \.knowledge \{[^\n]*\n(?:    \.knowledge-item[^\n]*\n){4}/m;
const sectionPattern = /^    <section class="knowledge sixcol"[^\n]+/m;
const one = (html: string, pattern: RegExp) => {
  const matches = [...html.matchAll(new RegExp(pattern.source, pattern.flags + "g"))];
  assert.equal(matches.length, 1, `Expected one ${pattern.source}`);
  return matches[0][0];
};
const oldCSS = one(original, cssPattern);
const oldSection = one(original, sectionPattern);
const css = `    .knowledge { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); grid-template-rows: 10mm auto auto; column-gap: 5mm; row-gap: 5mm; align-content: start; border-top: .65mm solid var(--sweep); padding-top: 3mm; }
    .knowledge-item { grid-column: span 2; min-width: 0; background: white; border-top: .2mm solid var(--night); padding-top: 3mm; align-self: start; }
    .knowledge-item h3 { color: var(--night); font-size: 14pt; line-height: 1.4; margin-bottom: 3mm; }
    .knowledge-item.seasonal, .knowledge-item.history { grid-column: span 3; }
    .knowledge-item p { text-align: right; text-align-last: right; }
    .knowledge-item .source { display: block; color: var(--night); font-size: 9pt; line-height: 1.5; margin-top: 2mm; text-align: right; }
    .knowledge-item .number-panel { display: block; background: var(--night); color: white; padding: 3mm; margin-bottom: 2mm; print-color-adjust: exact; -webkit-print-color-adjust: exact; }
    .knowledge-item .number-value { display: block; font-size: 30pt; line-height: 1.4; white-space: nowrap; }
`;
const statistic = 'أكثر من <bdi dir="ltr">2.8</bdi> مليون حياة سنوياً';
assert.equal(oldSection.split(statistic).length, 2);
let section = oldSection.replace(statistic,
  '<span class="number-panel">أكثر من <span class="number-value"><bdi dir="ltr">2.8</bdi> مليون</span> حياة سنوياً</span>');
let credits = 0;
section = section.replace(/ المصدر: ([^<]+)<\/p>/g, (_, credit) => {
  credits++;
  return `</p> <small class="source">المصدر: ${credit}</small>`;
});
assert.equal(credits, 3, "Separate the three existing inline source credits");
const generated = original.replace(oldCSS, css).replace(oldSection, section);

function verify(html: string) {
  // Reversing exactly these two changes must restore every original byte,
  // including embedded fonts/images, other sections, page geometry and margins.
  assert.ok(html.includes(css));
  const revised = one(html, sectionPattern);
  assert.equal(html.replace(css, oldCSS).replace(revised, oldSection), original,
    "No changes outside knowledge CSS/markup");
  const modules = (s: string) => [...s.matchAll(/<section class="knowledge-item[^>]*>[\s\S]*?<\/section>/g)].map(m => m[0]);
  const before = modules(oldSection);
  const after = modules(revised);
  assert.equal(before.length, 5);
  assert.equal(after.length, 5);
  const text = (s: string) => s.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  assert.equal(text(revised), text(oldSection), "All knowledge text, in order, without duplication");
  before.forEach((module, i) => {
    assert.equal(text(after[i]), text(module), `Complete text in module ${i + 1}`);
    assert.equal(after[i].match(/^<section[^>]+>/)?.[0], module.match(/^<section[^>]+>/)?.[0],
      "Module order, classes, slots and source URLs preserved");
  });
  assert.equal((revised.match(/class="source"/g) || []).length, 4);
  assert.equal((revised.match(/>2\.8<\/bdi>/g) || []).length, 1);
  assert.ok(revised.includes('class="number-value"><bdi dir="ltr">2.8</bdi> مليون</span>'));
  assert.ok(revised.includes('class="number-panel">أكثر من '));
  assert.ok(revised.includes('</span> حياة سنوياً</span>'));
  assert.ok(css.includes('grid-column: span 2;'));
  assert.ok(css.includes('.knowledge-item.seasonal, .knowledge-item.history { grid-column: span 3; }'));
}

verify(generated);
// Prove the preservation assertions reject lost copy, changed numbers/sources,
// and unrelated document edits, rather than only accepting our own output.
for (const [from, to] of [
  ["الحصبة مرض شديد العدوى،", ""],
  [">2.8</bdi>", ">2.9</bdi>"],
  ["المصدر: منظمة الصحة العالمية واليونيسف", "المصدر: منظمة الصحة العالمية"],
  ['data-slot="B-section-2"', 'data-slot="B-section-9"'],
  ["padding: 14mm;", "padding: 12mm;"],
]) {
  assert.ok(generated.includes(from));
  assert.throws(() => verify(generated.replace(from, to)), `Reject mutation: ${from}`);
}
if (process.argv.includes("--check")) {
  const saved = await Bun.file(output).text();
  assert.equal(saved, generated, "Saved artifact matches reproducible generation");
  verify(saved);
} else {
  await Bun.write(output, generated);
}
assert.equal(await Bun.file(input).text(), original, "Input unchanged");
console.log("PASS: exact document preservation, all five modules/text/sources, 3+2 layout rules, statistic, five negative mutations; " +
  (process.argv.includes("--check") ? "saved artifact reproducible." : "prototype.html generated."));
