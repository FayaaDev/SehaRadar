const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const context = vm.createContext({
  URL,
  document: { querySelector: () => ({ addEventListener() {} }) },
  window: { addEventListener() {} },
});
const script = fs.readFileSync(`${__dirname}/../../frontend/app.js`, 'utf8');
vm.runInContext(script.replace(/load\(\);\s*$/, ''), context);
assert.equal(vm.runInContext('date(null)', context), 'لم يحدث بعد');
assert.equal(vm.runInContext('date("invalid")', context), 'وقت غير معروف');
const formattedDate = vm.runInContext('date("2026-10-04T12:00:00Z")', context);
assert.match(formattedDate, /2026|٢٠٢٦/);
assert.match(formattedDate, /،/);
assert.match(vm.runInContext('serviceMessage("Job is currently processing")', context), /قيد المعالجة/);
assert.match(vm.runInContext('serviceMessage("Unknown detail")', context), /تفاصيل من الخادم: Unknown detail/);
assert.equal(vm.runInContext('safeURL("javascript:alert(1)")', context), null);
assert.equal(vm.runInContext('safeURL("https://example.com")', context), 'https://example.com/');

// A topic's persisted stories must still prevent deletion after moving settings off the feed.
vm.runInContext(`
  const rendered = [];
  function testNode(tag, text, className) {
    return { tag, text, className, children: [], append(...nodes) { this.children.push(...nodes); }, setAttribute() {}, addEventListener() {} };
  }
  element = testNode;
  button = (text) => testNode('button', text);
  empty = (text) => testNode('empty', text);
  editor = () => {};
  storyCard = (story) => testNode('article', story.headline);
  view.append = (...nodes) => rendered.push(...nodes);
  document.querySelector = () => testNode('div');
  data = {
    columns: [{ id: 1, name: 'Topic A' }, { id: 2, name: 'Empty topic' }],
    stories: [
      { id: 3, column_id: 1, headline: 'Published', publication_status: 'published', review_status: 'approved' },
      { id: 2, column_id: 1, headline: 'Failed', publication_status: 'failed', review_status: 'approved' },
      { id: 1, column_id: 99, headline: 'Pending', publication_status: 'pending', review_status: 'approved' },
      { id: 4, column_id: 1, headline: 'Awaiting', publication_status: null, review_status: 'pending' },
      { id: 5, column_id: 1, headline: 'Declined', publication_status: null, review_status: 'rejected' },
    ],
  };
  renderNewsroom();
`, context);
assert.equal(vm.runInContext('rendered[0].className', context), 'stories');
assert.equal(vm.runInContext('rendered[0].children.map(node => node.text).join(",")', context), 'Published,Failed,Pending,Awaiting,Declined');
for (const [filter, expected] of [['pending', 'Awaiting'], ['rejected', 'Declined'], ['approved', 'Published,Failed,Pending']]) {
  vm.runInContext(`rendered.length = 0; reviewFilter = '${filter}'; renderStories();`, context);
  assert.equal(vm.runInContext('rendered[0].children.map(node => node.text).join(",")', context), expected);
}
vm.runInContext("rendered.length = 0; data.stories = data.stories.slice(0, 3); reviewFilter = 'pending'; renderStories();", context);
assert.equal(vm.runInContext('rendered[0].tag', context), 'empty');
vm.runInContext("reviewFilter = 'all'; data.stories = [{ id: 3, column_id: 1, headline: 'Published' }, { id: 2, column_id: 1, headline: 'Failed' }, { id: 1, column_id: 99, headline: 'Pending' }];", context);
vm.runInContext('rendered.length = 0; renderTopics();', context);
assert.equal(vm.runInContext('rendered[1].children[0].children[1].children.length', context), 1);
assert.equal(vm.runInContext('rendered[1].children[1].children[1].children.length', context), 2);
vm.runInContext('data.stories = []; rendered.length = 0; renderNewsroom();', context);
assert.equal(vm.runInContext('rendered[0].tag', context), 'empty');
// Social webhook panel: hosts and states only (never URLs); a resend needs the uncertain/delivered warning.
assert.match(vm.runInContext('webhookError("Webhook rejected the request (HTTP 401); check the applet or scenario")', context), /HTTP 401/);
vm.runInContext(`
  data.status = { social: { configured: true } };
  var socialHost = testNode('div');
  renderSocial(socialHost, { id: 7, headline: 'H', ghost_status: 'published',
    social: [{ host: 'maker.ifttt.com', status: 'uncertain', error: 'Webhook outcome unknown; check X and Instagram before resending' }] });
  var draftHost = testNode('div');
  renderSharing(draftHost, { id: 8, headline: 'D', ghost_status: 'draft', publication_status: 'published',
    publication_url: 'https://news.test/p/x/', social: [] });
  data.status = { social: { configured: false } };
  var offHost = testNode('div');
  renderSharing(offHost, { id: 9, headline: 'O', ghost_status: 'draft', publication_status: 'published',
    publication_url: 'https://news.test/p/y/', social: [] });
`, context);
const social = vm.runInContext('socialHost.children[0]', context);
assert.equal(social.className, 'social');
assert.equal(social.children[1].children[0].children[0].text, 'maker.ifttt.com');
assert.match(social.children[1].children[0].children[1], /غير مؤكد/);
assert.equal(social.children[2].text, 'إعادة الإرسال إلى المنصات');
assert.equal(vm.runInContext('draftHost.children.map(node => node.text || node.className).join(",")', context), 'المشاركة,social');
assert.equal(vm.runInContext('offHost.children.length', context), 0);
// A possible duplicate is a visible note on stories awaiting review, never on approved ones.
vm.runInContext(`
  var plainNode = testNode;
  element = (...args) => Object.assign(plainNode(...args), { classList: { add() {} } });
  button = (text) => element('button', text);
  var duplicateHost = testNode('div');
  renderReview(duplicateHost, { id: 11, headline: 'B', review_status: 'pending', duplicate_story_id: 4, duplicate_headline: 'A', duplicate_score: 0.913 });
  var approvedHost = testNode('div');
  renderReview(approvedHost, { id: 12, headline: 'C', review_status: 'approved', duplicate_story_id: 4, duplicate_headline: 'A', duplicate_score: 0.9 });
`, context);
const note = vm.runInContext('duplicateHost.children[1]', context);
assert.equal(note.className, 'duplicate');
assert.match(note.text, /تشابه 91%/);
assert.equal(note.children[0].text, '«A»');
assert.equal(vm.runInContext('approvedHost.children.length', context), 1);
console.log('Arabic dates, URL safety, flat article feed, review filter, empty state, topic deletion, social webhook and duplicate checks passed.');
