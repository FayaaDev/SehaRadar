const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

function node(tag, text = '', className = '') {
  return {
    tag, textContent: text, className, children: [], dataset: {},
    classList: { add() {} },
    append(...children) { this.children.push(...children); },
    replaceChildren(...children) { this.children = children; },
    setAttribute() {}, addEventListener() {},
  };
}
const context = vm.createContext({
  URL, document: { querySelector: () => node('div'), createElement: node },
  window: { addEventListener() {} },
});
const script = fs.readFileSync(`${__dirname}/app.js`, 'utf8');
vm.runInContext(script.replace(/load\(\);\s*$/, ''), context);
const render = (story) => {
  context.story = { id: 1, headline: 'عنوان <script>', body: 'نص الخبر', publication_status: null, ...story };
  return vm.runInContext('storyCard(story)', context);
};
const walk = (node) => [node, ...node.children.flatMap(walk)];
const postId = 'abcdef0123456789abcdef01';
assert.ok(walk(render({ ghost_post_id: postId, publication_status: 'published' }))
  .some((node) => node.href === `/ghost/#/editor/post/${postId}`));
for (const status of [null, undefined, 'pending', 'processing', 'failed', 'blocked', 'published']) {
  const nodes = walk(render({ publication_status: status }));
  assert.equal(nodes.some((node) => ['form', 'input', 'textarea', 'select'].includes(node.tag)), false);
  const link = nodes.find((node) => node.href === '/ghost/#/posts/');
  assert.ok(link);
  assert.equal(link.target, '_blank');
  assert.equal(link.rel, 'noopener noreferrer');
  assert.equal(nodes.filter((node) => node.tag === 'button' && node.textContent === 'إعادة محاولة النشر').length,
    ['failed', 'blocked'].includes(status) ? 1 : 0);
  if (status === 'published') assert.ok(nodes.some((node) => node.textContent.includes('حالة المقال الحالية وتعديلاته في Ghost')));
}
const nodes = walk(render({ ghost_post_id: 'abc/../../?x=#', publication_status: 'published' }));
const link = nodes.find((node) => node.textContent === 'تحرير في Ghost');
assert.equal(link.href, '/ghost/#/editor/post/abc%2F..%2F..%2F%3Fx%3D%23');
assert.ok(nodes.some((node) => node.tag === 'h3' && node.textContent === 'عنوان <script>'));
for (const id of ['', '   ', null, 42]) {
  assert.ok(walk(render({ ghost_post_id: id })).some((node) => node.href === '/ghost/#/posts/'));
}
// Story PATCH exists only in the pending-review editor; delivered stories are edited in Ghost.
const reviewSource = script.slice(script.indexOf('function renderReview('), script.indexOf('function renderSharing('));
assert.equal((script.match(/api\((?:path|`\/stories[^`]*`), 'PATCH'/g) || []).length, 1);
assert.match(reviewSource, /api\(path, 'PATCH'/);
assert.ok(reviewSource.indexOf("'PATCH'") > reviewSource.indexOf("if (status === 'pending')"));
const buttons = (story) => walk(render(story)).filter((node) => node.tag === 'button' && !node.dataset.label && !['تحديث السجل', 'طلب تقييم'].includes(node.textContent)).map((node) => node.textContent);
assert.deepEqual(buttons({ review_status: 'pending' }), ['اعتماد ونشر', 'اعتماد كمسودة', 'تحرير قبل الاعتماد', 'رفض']);
assert.deepEqual(buttons({ review_status: 'rejected' }), ['اعتماد ونشر', 'اعتماد كمسودة']);
assert.deepEqual(buttons({ review_status: 'approved', publication_status: 'published' }), []);
assert.ok(walk(render({ review_status: 'pending' })).some((node) => node.textContent === 'التسليم: بانتظار اعتماد المحرر'));
assert.ok(walk(render({ review_status: 'rejected' })).some((node) => node.textContent === 'التسليم: لن يُنشر — الخبر مرفوض'));
const shared = walk(render({ review_status: 'approved', publication_status: 'published', publication_url: 'https://news.test/a/', image_url: 'https://news.test/content/images/a.png', source_title: 'WHO' }));
const intent = shared.find((node) => node.textContent === 'نشر على X');
assert.ok(intent.href.startsWith('https://x.com/intent/tweet?text='));
assert.ok(decodeURIComponent(intent.href).includes('https://news.test/a/'));
assert.ok(shared.some((node) => node.tag === 'button' && node.textContent === 'نسخ نص إنستغرام'));
assert.ok(shared.some((node) => node.href === 'https://news.test/content/images/a.png'));
for (const unshared of [{ publication_status: 'pending' }, { publication_status: 'published', ghost_status: 'draft' }, { publication_status: 'published', publication_url: 'javascript:alert(1)' }]) {
  assert.equal(walk(render({ publication_url: 'https://news.test/a/', ...unshared })).some((node) => node.textContent === 'نشر على X'), false);
}
console.log('Read-only snapshots, review actions, free sharing links, delivery states/retry, safe Ghost editor/dashboard links passed.');

vm.runInContext('data.status = {assessment: {enabled: true, configured: true}}', context);
for (const status of ['not_assessed', 'pending', 'processing', 'complete', 'unavailable', 'outdated']) {
  const assessment = { status, eligible: false, fidelity_verdict: 'needs_correction', fidelity_confidence: 0.6,
    evidence_score: 0, significance_score: 2, updates_score: 3, overall_score: 36.24999999999999 };
  const nodes = walk(render({ review_status: 'pending', assessment }));
  assert.ok(nodes.some((node) => node.textContent.startsWith('التقييم:')));
  assert.ok(nodes.some((node) => node.textContent.includes('يحتاج إلى تصحيح') && node.textContent.includes('60%')));
  const retry = nodes.find((node) => ['طلب تقييم', 'طلب تقييم جديد', 'إعادة محاولة التقييم'].includes(node.textContent));
  assert.ok(retry && !retry.disabled);
  if (['complete', 'outdated'].includes(status)) {
    assert.ok(nodes.some((node) => node.textContent.includes('الأدلة: 0/4') && node.textContent.includes('36.25/100')));
  }
  assert.ok(nodes.some((node) => node.textContent === 'اعتماد ونشر'));
  for (const review_status of ['approved', 'rejected']) {
    assert.equal(walk(render({ review_status, assessment })).some((node) => node.textContent === retry.textContent), false);
  }
}
vm.runInContext('data.status.assessment.configured = false', context);
assert.ok(walk(render({ review_status: 'pending' })).find((node) => node.textContent === 'طلب تقييم').disabled);
console.log('Assessment states, zero/component/total scores, confidence, configuration and editorial independence passed.');
