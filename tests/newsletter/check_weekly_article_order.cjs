// Offline: bun tests/newsletter/check_weekly_article_order.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '../../deployment/weekly-article-order-v1.js'), 'utf8');
const pure = {exports: {}};
vm.runInNewContext(source, {module: pure});
const {text, groupArticles, reorder, parseExact} = pure.exports;
const clone = value => JSON.parse(JSON.stringify(value));
const plain = value => clone(value);
const paragraph = body => ({type: 'paragraph', version: 1, children: [{type: 'text', text: body, format: 0}]});
const heading = (tag, title) => ({children: [{children: [{detail: 0, format: 0, mode: 'normal', style: '', text: title,
    type: 'extended-text', version: 1}], direction: null, format: '', indent: 0, type: 'link', version: 1,
    rel: null, target: null, title: null, url: 'https://source.test'}], direction: null, format: '', indent: 0,
    type: 'extended-heading', version: 1, tag});
const fixture = {root: {type: 'root', version: 1, direction: 'rtl', children: [paragraph('افتتاحية غير محفوظة'),
    heading('h2', 'جميع أخبار الأسبوع'), paragraph('مقدمة القسم'), heading('h3', 'خبر أول'),
    {type: 'image', version: 1, src: '/image.jpg', width: null, height: null, title: '', alt: 'وصف',
        caption: '<b>تعليق</b>', cardWidth: 'regular', href: ''}, paragraph('نص أول'),
    heading('h3', 'خبر ثان'), paragraph('نص ثان'),
    {type: 'custom-unknown', version: 8, payload: {preserve: true}},
    heading('h2', 'الخاتمة'), paragraph('خاتمة غير محفوظة')]}};
const before = JSON.stringify(fixture);
assert.equal(text(heading('h3', 'عنوان مرتبط')), 'عنوان مرتبط');
const groups = groupArticles(fixture);
assert.deepEqual(plain(groups.articles.map(article => article.title)), ['خبر أول', 'خبر ثان']);
assert.equal(groups.prefix.length, 3);
assert.equal(groups.suffix.length, 2);
const moved = reorder(fixture, 0, 1);
assert.equal(JSON.stringify(fixture), before, 'Input is never mutated');
assert.deepEqual(plain(groupArticles(moved).articles.map(article => article.title)), ['خبر ثان', 'خبر أول']);
assert.deepEqual(plain(groupArticles(moved).prefix), plain(groups.prefix));
assert.deepEqual(plain(groupArticles(moved).suffix), plain(groups.suffix));
assert.deepEqual(plain(groupArticles(moved).articles[1].nodes), plain(groups.articles[0].nodes), 'Image/link/caption stays with article');
assert.deepEqual(plain(reorder(moved, 1, -1)), fixture, 'Inverse order restores every serialized field');
const baseHeadings = clone(fixture);
for (const node of baseHeadings.root.children) if (node.type === 'extended-heading') node.type = 'heading';
assert.deepEqual(plain(groupArticles(baseHeadings).articles.map(article => article.title)), ['خبر أول', 'خبر ثان'], 'Base and native extended headings both supported');
const mixedHeadings = clone(fixture);
mixedHeadings.root.children[3].type = 'heading';
assert.equal(groupArticles(mixedHeadings).articles.length, 2, 'Mixed native and historical headings retain boundaries');
// Exact observed native shape: H2, image, linked extended-H3, p,p; repeated three times; H2.
const observed = {root: {children: [heading('h2', 'جميع أخبار الأسبوع'), ...[3, 2, 1].flatMap(number => [
    {...clone(fixture.root.children[4]), src: `/article-${number}.png`, alt: `صورة ${number}`},
    heading('h3', `خبر ${number}`), paragraph(`فقرة ${number}`), paragraph(`خاتمة ${number}`)
]), heading('h2', 'معلومة طبية'), paragraph('خارج الأخبار')], direction: null, format: '', indent: 0, type: 'root', version: 1}};
const observedBefore = JSON.stringify(observed);
const observedGroups = groupArticles(observed);
assert.equal(observedGroups.prefix.length, 1, 'Leading article image is not stranded in the section prefix');
for (const [index, number] of [3, 2, 1].entries()) {
    assert.equal(observedGroups.articles[index].nodes[0].src, `/article-${number}.png`);
    assert.equal(observedGroups.articles[index].title, `خبر ${number}`);
    assert.equal(observedGroups.articles[index].nodes.length, 4);
}
const observedMoved = reorder(observed, 0, 1);
assert.deepEqual(plain(groupArticles(observedMoved).articles.map(article => article.nodes[0].src)),
    ['/article-2.png', '/article-3.png', '/article-1.png']);
assert.deepEqual(plain(groupArticles(observedMoved).suffix), plain(observedGroups.suffix));
assert.deepEqual(plain(reorder(observedMoved, 1, -1)), observed);
assert.equal(JSON.stringify(observed), observedBefore);
const mixedImages = clone(observed);
mixedImages.root.children.splice(5, 1);
assert.throws(() => groupArticles(mixedImages), /image-layout/, 'Mixed leading-image conventions require native manual editing');
const ambiguousImages = {root: {children: [heading('h2', 'جميع أخبار الأسبوع'), heading('h3', 'خبر أ'),
    paragraph('نص أ'), clone(fixture.root.children[4]), heading('h3', 'خبر ب'), paragraph('نص ب')]}};
const ambiguousBefore = JSON.stringify(ambiguousImages);
assert.throws(() => groupArticles(ambiguousImages), /image-layout/, 'A later pre-heading image cannot be assigned to the preceding article');
assert.throws(() => reorder(ambiguousImages, 0, 1), /image-layout/);
assert.equal(JSON.stringify(ambiguousImages), ambiguousBefore, 'Rejected image ambiguity never mutates the native document');
const generatedImages = {root: {children: [heading('h2', 'جميع أخبار الأسبوع'), ...['أ', 'ب'].flatMap(title => [
    heading('h3', `خبر ${title}`), {...clone(fixture.root.children[4]), alt: `صورة ${title}`}, paragraph(`نص ${title}`)
]) ]}};
assert.equal(groupArticles(generatedImages).articles.length, 2, 'Generated H3,image,p remains supported');
assert.equal(groupArticles(reorder(generatedImages, 0, 1)).articles[0].nodes[1].alt, 'صورة ب');
assert.deepEqual(plain(parseExact({parseEditorState: value => ({toJSON: () => value})}, moved).toJSON()), plain(moved));
for (const mutate of [value => value.root.children.pop(), value => { delete value.root.children[0].version; },
    value => { value.root.children[3].children[0].children[0].text = 'changed'; }]) {
    assert.throws(() => parseExact({parseEditorState: value => {
        const changed = clone(value); mutate(changed); return {toJSON: () => changed};
    }}, moved), /roundtrip/);
}
assert.throws(() => parseExact({parseEditorState() { throw new Error('unknown node'); }}, moved), /unknown node/);
assert.throws(() => parseExact({parseEditorState(value) {
    value.root.children.pop(); return {toJSON: () => value};
}}, clone(moved)), /roundtrip/, 'Parser-side normalization cannot mutate the intended comparison');
for (const [index, direction] of [[-1, 1], [0, -1], [1, 1], [2, -1], [0.5, 1], [0, 0], ['0', 1]]) {
    assert.throws(() => reorder(fixture, index, direction), /range/);
}
for (const value of [null, {}, {root: {}}, {root: {children: []}},
    {root: {children: [heading('h3', 'orphan')]}},
    {root: {children: [heading('h2', 'عنوان مختلف'), heading('h3', 'خبر')]}},
    {root: {children: [heading('h2', 'جميع أخبار الأسبوع'), heading('h2', 'جميع أخبار الأسبوع'), heading('h3', 'خبر')]}},
    {root: {children: [heading('h2', 'جميع أخبار الأسبوع'), paragraph('لا أخبار')]}},
    {root: {children: [heading('h2', 'جميع أخبار الأسبوع'), heading('h3', ' ')]}},
    {root: {children: [heading('h2', 'جميع أخبار الأسبوع'), heading('h2', 'قسم آخر'), heading('h3', 'خارج القسم')]}}]) {
    assert.throws(() => groupArticles(value));
}
const noSuffix = clone(fixture);
noSuffix.root.children.splice(-2);
assert.equal(groupArticles(noSuffix).suffix.length, 0);
assert.equal(groupArticles(noSuffix).articles.length, 2);

const linkedHeading = (tag, title, number) => {
    const node = heading(tag, title);
    node.children[0].url = `https://source.test/article-${number}`;
    // Native heading links may be nested inside inline formatting nodes.
    node.children = [{type: 'inline-wrapper', children: node.children}];
    return node;
};
const highlightItem = number => ({type: 'listitem', version: 1, value: number, format: '',
    children: [linkedHeading('h3', `عنوان محرّر ${number}`, number).children[0],
        paragraph(`تفاصيل يدوية غير محفوظة ${number}`)]});
const numberedHighlights = (numbers, start = 1) => numbers.map((number, position) => ({...highlightItem(number), value: start + position}));
function normalizeListValues(value) {
    const parsed = clone(value);
    const visit = node => {
        if (node.type === 'list' && node.tag === 'ol') {
            node.children.forEach((item, position) => { item.value = node.start + position; });
        }
        node.children?.forEach(visit);
    };
    visit(parsed.root);
    return parsed;
}
const highlightList = {type: 'list', tag: 'ol', listType: 'number', start: 1, version: 1,
    children: numberedHighlights([3, 2, 1])};
const withHighlights = {root: {type: 'root', version: 1, children: [paragraph('افتتاحية غير محفوظة'),
    heading('h2', 'أبرز أخبار الأسبوع'), paragraph('مقدمة أبرز الأخبار'), highlightList,
    paragraph('خاتمة أبرز الأخبار'), heading('h2', 'جميع أخبار الأسبوع'),
    ...[1, 2, 3].flatMap(number => [linkedHeading('h3', 'عنوان مكرر', number),
        {...clone(fixture.root.children[4]), src: `/article-${number}.jpg`}, paragraph(`النص الكامل ${number}`)]),
    heading('h2', 'خارج القسم'), clone(highlightList), paragraph('خاتمة غير محفوظة') ]}};
const synced = reorder(withHighlights, 0, 1);
assert.deepEqual(plain(parseExact({parseEditorState: value => ({toJSON: () => normalizeListValues(value)})}, synced).toJSON()), plain(synced),
    'Native list ordinal normalization must leave the intended reordered state exact');
assert.deepEqual(plain(synced.root.children[3].children), numberedHighlights([2, 1, 3]),
    'Existing highlights must follow full-article source-URL order without rewriting manually edited text');
const exactSynced = clone(withHighlights);
exactSynced.root.children[3].children = numberedHighlights([2, 1, 3]);
exactSynced.root.children.splice(6, 6, ...withHighlights.root.children.slice(9, 12), ...withHighlights.root.children.slice(6, 9));
assert.deepEqual(plain(synced), exactSynced, 'Only full article blocks and existing highlight children move; all other fields stay exact');
assert.deepEqual(plain(withHighlights.root.children[3]), highlightList, 'Highlight input is never mutated');
for (const start of [1, 5]) {
    const numbered = clone(withHighlights);
    numbered.root.children[3].start = start;
    numbered.root.children[3].children = numberedHighlights([3, 2, 1], start);
    const original = JSON.stringify(numbered);
    const intended = reorder(numbered, 0, 1);
    assert.deepEqual(plain(intended.root.children[3].children), numberedHighlights([2, 1, 3], start));
    assert.deepEqual(plain(parseExact({parseEditorState: value => ({toJSON: () => normalizeListValues(value)})}, intended).toJSON()),
        plain(intended), `List starting at ${start} survives native ordinal normalization exactly`);
    const editorialItems = list => plain(list.children).map(({value, ...item}) => JSON.stringify(item)).sort();
    assert.deepEqual(editorialItems(intended.root.children[3]), editorialItems(numbered.root.children[3]),
        'Only derived ordinals and item order change; text, links, membership and every other item field stay exact');
    const expected = clone(exactSynced);
    expected.root.children[3].start = start;
    expected.root.children[3].children = numberedHighlights([2, 1, 3], start);
    assert.deepEqual(plain(intended), expected, 'Every field outside moved blocks and derived ordinals stays exact');
    assert.equal(JSON.stringify(numbered), original, 'List numbering never mutates unsaved input');
}
const intervening = [heading('h2', 'رصد الأوبئة'),
    {type: 'html', version: 1, html: '<table><tbody><tr><td>بيانات محرّرة &amp; محفوظة</td></tr></tbody></table>'},
    heading('h2', 'رقم الأسبوع'), paragraph('رقم محرّر غير محفوظ: ١٢٣'),
    heading('h2', 'دراسة الأسبوع مبسّطة'), paragraph('نص الدراسة المحرّر دون تغيير')];
const separated = clone(withHighlights);
separated.root.children.splice(5, 0, ...clone(intervening));
const separatedBefore = JSON.stringify(separated);
const separatedExpected = clone(exactSynced);
separatedExpected.root.children.splice(5, 0, ...clone(intervening));
const separatedMoved = reorder(separated, 0, 1);
assert.deepEqual(plain(separatedMoved), separatedExpected, 'Optional digest sections between highlights and full articles stay exact');
assert.equal(JSON.stringify(separatedMoved.root.children.slice(5, 11)), JSON.stringify(intervening),
    'Every intermediate heading, HTML table and paragraph retains its serialized bytes');
assert.equal(JSON.stringify(separated), separatedBefore, 'Intervening sections are never mutated');
const subset = clone(withHighlights);
subset.root.children[3].children = numberedHighlights([8, 6, 5, 3, 1]);
subset.root.children.splice(6, 9, ...[1, 2, 3, 4, 5, 6, 7, 8].flatMap(number => [
    {...clone(fixture.root.children[4]), src: `/leading-${number}.png`},
    linkedHeading('h3', 'عنوان مكرر', number), paragraph(`نص غير محفوظ ${number}`)]));
const subsetBefore = JSON.stringify(subset);
const subsetMoved = reorder(subset, 5, 1);
assert.deepEqual(plain(subsetMoved.root.children[3].children), numberedHighlights([1, 3, 5, 6, 8]),
    'Five highlights remain five when eight full articles move, including an unhighlighted article');
assert.equal(groupArticles(subsetMoved).articles[6].nodes[0].src, '/leading-6.png');
assert.equal(JSON.stringify(subset), subsetBefore);
const subsetSwapped = reorder(subset, 4, 1);
assert.deepEqual(plain(subsetSwapped.root.children[3].children), numberedHighlights([1, 3, 6, 5, 8]),
    'Highlighted subset follows relative full-article order');
const baseHighlights = clone(withHighlights);
for (const node of baseHighlights.root.children) if (node.type === 'extended-heading') node.type = 'heading';
assert.deepEqual(plain(reorder(baseHighlights, 0, 1).root.children[3].children), numberedHighlights([2, 1, 3]));
const invalidHighlights = [
    value => value.root.children.splice(1, 0, heading('h2', 'أبرز أخبار الأسبوع')),
    value => value.root.children.push(heading('h2', 'أبرز أخبار الأسبوع')),
    value => value.root.children.splice(3, 0, clone(highlightList)),
    value => value.root.children.splice(3, 1),
    value => { value.root.children[3].tag = 'ul'; },
    value => { value.root.children[3].children[0] = paragraph('بلا رابط'); },
    value => { value.root.children[3].children[0].children = [paragraph('بلا رابط')]; },
    value => { value.root.children[3].children[0] = highlightItem(99); },
    value => { value.root.children[3].children[0] = highlightItem(2); },
    value => value.root.children[3].children[0].children.push(linkedHeading('h3', 'مصدر آخر', 2)),
    value => { value.root.children[6] = linkedHeading('h3', 'مصدر مكرر', 2); },
    value => { value.root.children[6] = {type: 'heading', tag: 'h3', children: [paragraph('خبر بلا رابط')]}; },
    value => value.root.children[6].children.push(linkedHeading('h3', 'مصدر آخر', 2)),
    value => { value.root.children[3].children[0].children[0].children[0].url = ''; },
    value => value.root.children[3].children[0].children.push(clone(highlightList)),
    value => {
        value.root.children.splice(1, 1);
        value.root.children.push(heading('h2', 'أبرز أخبار الأسبوع'), clone(highlightList), heading('h2', 'قسم لاحق'));
    }
];
for (const mutate of invalidHighlights) {
    const invalid = clone(withHighlights); mutate(invalid);
    const original = JSON.stringify(invalid);
    assert.throws(() => reorder(invalid, 0, 1), /highlights/, 'Reject unclear highlights before returning an editor state');
    assert.equal(JSON.stringify(invalid), original, 'Rejected association keeps all unsaved text exact');
}

// Minimal native-like DOM; exercise the shipped IIFE, not a separate UI implementation.
class Element {
    constructor(tag = 'div') {
        this.tagName = tag.toUpperCase(); this.children = []; this.dataset = {}; this.attrs = {};
        this.listeners = {}; this.isConnected = true; this.nodeType = 1; this.parentElement = null;
    }
    append(...nodes) { for (const node of nodes) { node.parentElement = this; this.children.push(node); } }
    before(node) { this.parentElement.append(node); }
    remove() {
        this.isConnected = false;
        if (this.parentElement) this.parentElement.children.splice(this.parentElement.children.indexOf(this), 1);
    }
    get lastElementChild() { return this.children.at(-1); }
    setAttribute(key, value) { this.attrs[key] = value; }
    addEventListener(type, handler) { this.listeners[type] = handler; }
    closest(selector) {
        if (selector === '.gh-koenig-editor') return this.container || null;
        if (selector === '[data-kg-card]' || selector === '[contenteditable="true"]') return this.nested ? this : null;
        if (selector === '.epinews-weekly-order') return this.className === selector.slice(1) ? this : this.parentElement?.closest(selector);
        if (selector === 'button') return this.tagName === 'BUTTON' ? this : null;
        return null;
    }
    querySelector() { return this.transient ? {} : null; }
}
const id = 'a'.repeat(24);
const flush = async () => { for (let i = 0; i < 15; i++) await Promise.resolve(); };
function browser({mode = 'manual', status = 200, normalize = false} = {}) {
    const body = new Element('body'), anchor = new Element(), editorRoot = new Element(), container = new Element();
    body.append(anchor); editorRoot.parentElement = new Element(); editorRoot.container = container;
    const state = {value: clone(fixture), updates: [], calls: [], subscriptions: 0, unsubscribed: 0, composing: false,
        mode, status, normalize, draft: 'Draft', roots: [editorRoot]};
    let listener;
    const editor = editorRoot.__lexicalEditor = {
        getRootElement: () => editorRoot, isEditable: () => true, isComposing: () => state.composing,
        getEditorState: () => ({toJSON: () => clone(state.value)}),
        parseEditorState: value => ({toJSON: () => {
            const parsed = normalizeListValues(value); if (state.normalize) parsed.root.children.pop(); return parsed;
        }}),
        setEditorState(next, options) { state.value = next.toJSON(); state.updates.push(options); listener?.(); },
        registerUpdateListener(fn) {
            state.subscriptions++; listener = fn; state.notify = fn;
            return () => { state.unsubscribed++; listener = null; };
        }
    };
    const location = {hash: `#/editor/post/${id}/`};
    const events = {};
    const document = {body, activeElement: body, createElement: tag => new Element(tag),
        querySelector: selector => selector.includes('post-status') ? {textContent: state.draft} : anchor,
        querySelectorAll: () => state.roots};
    vm.runInNewContext(source, {document, location, AbortController, queueMicrotask, setTimeout, clearTimeout,
        window: {addEventListener: (type, fn) => { events[type] = fn; }},
        MutationObserver: class { constructor(fn) { state.observer = fn; } observe() {} },
        fetch: async (url, options) => {
            state.calls.push({url, options});
            if (state.delay) await state.delay;
            if (state.fail) throw new Error('network');
            return {status: state.status, ok: state.status === 200, json: async () => ({eligible: true, ghost_post_id: id, mode: state.mode})};
        }});
    const panel = () => body.children.find(node => node.tagName === 'DETAILS');
    const click = control => panel().listeners.click({target: control, stopPropagation() {}});
    return {state, panel, click, editor, editorRoot, container, events, location, document};
}
async function checkBrowser() {
    const b = browser(); await flush();
    const p = b.panel(), list = p.children[3];
    assert.equal(p.hidden, false);
    assert.equal(p.parentElement, b.document.body, 'Mounted outside the native title container');
    assert.equal(list.children.length, 2);
    assert.equal(list.children[0].children[1].disabled, true);
    assert.equal(list.children[1].children[2].disabled, true);
    const down = list.children[0].children[2];
    b.document.activeElement = down;
    b.click(down); await flush();
    assert.equal(b.state.updates.length, 1);
    assert.deepEqual(plain(b.state.updates[0]), {tag: 'history-push'});
    assert.equal(p.children[4].textContent, 'تغيّر ترتيب الأخبار الكاملة وأبرز الأخبار إن وُجدت في المحرر. احفظ من Ghost باستخدام ⌘S أو Ctrl+S قبل المغادرة.');
    assert.match(p.children[1].textContent, /الأخبار الكاملة وعناصر أبرز الأخبار/);
    assert.match(p.children[1].textContent, /بعد الترتيب أو التراجع، احفظ من Ghost باستخدام ⌘S أو Ctrl\+S قبل المغادرة/);
    assert.equal(b.document.activeElement, down);
    assert.equal(list.children[0].children[2], down, 'Update reuses controls without focus calls');
    assert.deepEqual(plain(groupArticles(b.state.value).prefix), plain(groupArticles(fixture).prefix));
    assert.equal(b.state.calls.length, 2, 'Fresh backend mode read before activation');
    for (const call of b.state.calls) {
        assert.equal(call.url, `/ghost/epinews-weekly/${id}/state/`);
        assert.equal(call.options.method, undefined); assert.equal(call.options.body, undefined);
        assert.equal(call.options.cache, 'no-store'); assert.equal(call.options.credentials, 'same-origin');
    }
    b.state.value.root.children[3].children[0].children[0].text = '<img onerror=attack()> جديد';
    b.state.notify(); await flush();
    assert.equal(list.children[0].children[0].textContent, '<img onerror=attack()> جديد', 'Titles are plain text');
    assert.equal(b.state.calls.length, 2, 'Native updates refresh from current editor state without fetching or saving');
    b.state.composing = true; b.events.focus(); await flush();
    assert.equal(list.children[0].children[2].disabled, true);
    b.state.composing = false; b.container.transient = true; b.events.focus(); await flush();
    assert.equal(list.children[0].children[2].disabled, true);
    b.container.transient = false;
    b.location.hash = '#/posts/'; b.events.hashchange(); await flush();
    assert.equal(p.isConnected, false); assert.equal(b.state.unsubscribed, 1);

    for (const mode of ['automatic', 'uncertain']) {
        const x = browser({mode}); await flush();
        assert.equal(x.panel().hidden, true); assert.equal(x.state.updates.length, 0);
    }
    const malformed = browser({mode: 'other'}); await flush();
    assert.equal(malformed.panel().children[5].hidden, false); assert.equal(malformed.state.updates.length, 0);
    for (const status of [401, 500]) {
        const x = browser({status}); await flush();
        assert.equal(x.panel().children[5].hidden, false);
        if (status === 401) assert.match(x.panel().children[4].textContent, /جلسة Ghost/);
        x.state.status = 200; x.click(x.panel().children[5]); await flush();
        assert.equal(x.panel().children[3].children[0].children[2].disabled, false);
    }
    for (const status of [403, 404]) {
        const x = browser({status}); await flush(); assert.equal(x.panel(), undefined);
    }
    const normalized = browser({normalize: true}); await flush();
    normalized.click(normalized.panel().children[3].children[0].children[2]); await flush();
    assert.equal(normalized.state.updates.length, 0);
    assert.match(normalized.panel().children[4].textContent, /دون تغيير محتواها/);
    const changed = browser(); await flush();
    let release;
    changed.state.delay = new Promise(resolve => { release = resolve; });
    changed.click(changed.panel().children[3].children[0].children[2]);
    changed.state.value.root.children[0] = paragraph('تعديل أثناء التحقق'); release(); await flush();
    assert.equal(changed.state.updates.length, 0); assert.match(changed.panel().children[4].textContent, /تغيّر المحتوى/);
    const switched = browser(); await flush(); switched.state.mode = 'automatic';
    switched.click(switched.panel().children[3].children[0].children[2]); await flush();
    assert.equal(switched.state.updates.length, 0); assert.equal(switched.panel().hidden, true);
    const cancelled = browser(); await flush();
    cancelled.state.delay = new Promise(resolve => { release = resolve; });
    cancelled.click(cancelled.panel().children[3].children[0].children[2]);
    cancelled.location.hash = '#/posts/'; cancelled.events.hashchange(); release(); await flush();
    assert.equal(cancelled.state.updates.length, 0); assert.equal(cancelled.state.calls.at(-1).options.signal.aborted, true);
    const nested = browser(); await flush(); nested.editorRoot.nested = true;
    nested.events.focus(); await flush(); assert.equal(nested.panel().children[3].children.length, 0);
    const ambiguous = browser(); await flush(); ambiguous.state.roots.push(ambiguous.editorRoot);
    ambiguous.events.focus(); await flush(); assert.equal(ambiguous.panel().children[3].children.length, 0);
    const empty = browser(); await flush(); empty.state.value = {root: {children: [paragraph('نص يدوي')]}};
    empty.events.focus(); await flush();
    assert.equal(empty.panel().children[3].children.length, 0); assert.match(empty.panel().children[2].textContent, /H2/);
    const ambiguousNative = browser(); await flush();
    ambiguousNative.state.value = clone(ambiguousImages);
    ambiguousNative.state.notify(); await flush();
    assert.equal(ambiguousNative.panel().children[3].children.length, 0);
    assert.match(ambiguousNative.panel().children[2].textContent, /مواضع الصور/);
    assert.equal(ambiguousNative.state.updates.length, 0);
    assert.equal(JSON.stringify(ambiguousNative.state.value), ambiguousBefore);
    const linkedNative = browser(); await flush();
    linkedNative.state.value = clone(withHighlights); linkedNative.state.notify(); await flush();
    linkedNative.click(linkedNative.panel().children[3].children[0].children[2]); await flush();
    assert.equal(linkedNative.state.updates.length, 1);
    assert.deepEqual(plain(linkedNative.state.value), exactSynced, 'Single native commit synchronizes both sections');
    for (const mutate of invalidHighlights) {
        const invalidNative = browser(); await flush();
        invalidNative.state.value = clone(withHighlights); mutate(invalidNative.state.value);
        const original = JSON.stringify(invalidNative.state.value);
        invalidNative.state.notify(); await flush();
        invalidNative.click(invalidNative.panel().children[3].children[0].children[2]); await flush();
        assert.equal(invalidNative.state.updates.length, 0, 'Ambiguous highlights never commit to the native editor');
        assert.match(invalidNative.panel().children[4].textContent, /تعذّر ربط أبرز الأخبار.*لم يتغيّر المحتوى/);
        assert.equal(JSON.stringify(invalidNative.state.value), original);
    }
}
checkBrowser().then(() => console.log('weekly article ordering: pure and fake-DOM checks passed')).catch(error => {
    console.error(error); process.exitCode = 1;
});
