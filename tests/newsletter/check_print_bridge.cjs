// Offline: bun tests/newsletter/check_print_bridge.cjs (no Ghost, services or dependencies).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const vm = require('node:vm');
const root = path.resolve(__dirname, '../..');
const assets = path.join(root, 'deployment');
const read = name => fs.readFileSync(path.join(assets, name), 'utf8');
for (const name of ['print-bridge-v1.cjs', 'install-print-v1.cjs', 'epinews-print-v1.js']) new vm.Script(read(name), {filename: name});

// Exercise the actual bridge's middleware with injected Ghost/Express boundaries.
// JSON library parsing is emulated here; native Express/Ghost acceptance remains separate.
const jsonOptions = [];
const express = {
    Router: () => ({layers: [], use(prefix, ...handlers) { this.layers.push(...handlers); }}),
    json(options) {
        jsonOptions.push(options);
        return (req, res, next) => {
            if (req.method !== 'POST') return next();
            if (Buffer.byteLength(req.raw) > 512 * 1024) return next({status: 413});
            if (req.get('content-encoding') && req.get('content-encoding') !== 'identity') return next({status: 415});
            try { req.body = JSON.parse(req.raw); } catch { return next({status: 400}); }
            next();
        };
    }
};
const mod = {exports: {}};
const timeouts = [];
vm.runInNewContext(read('print-bridge-v1.cjs'), {module: mod, fetch, URL, Buffer, process,
    AbortSignal: {timeout(ms) { timeouts.push(ms); return AbortSignal.timeout(ms); }},
    require(name) {
        if (name.endsWith('/auth/session')) return {sessionService: {}};
        if (name.endsWith('/permissions') || name.endsWith('/models')) return {};
        if (name.endsWith('/url-utils')) return {default: {}};
        if (name.endsWith('/express')) return express;
        throw new Error(name);
    }});
assert.equal(jsonOptions[0].limit, '512kb');
assert.equal(jsonOptions[0].strict, true);
assert.equal(jsonOptions[0].inflate, false);
const id = 'a'.repeat(24), staff = 'b'.repeat(24), origin = 'https://seharadar.test';
const composition = {title: 'النشرة الأسبوعية', year: 2026, week: 42, date_label: 'أكتوبر 2026', opening: 'افتتاحية العدد',
    layout: 'classic-newspaper', articles: [{id: 12, slot: 'front-lead', headline: 'عنوان', body: 'موجز', source: 'مصدر',
        image_url: 'https://seharadar.test/image.png', image_alt: 'وصف', caption: 'تعليق'}],
    highlights: [{headline: 'عنوان مساند', body: 'نص', source: 'مصدر'}], surveillance: [{disease: 'مرض', place: 'مكان', figure: '12'}],
    knowledge: Object.fromEntries(['number', 'study', 'medical', 'seasonal', 'history'].map(key => [key, {body: '', source: ''}]))};
const original = {version: 1, approved_version: null, composition, candidates: [{id: 12, headline: 'عنوان', body: 'موجز', source: 'مصدر',
    images: [{url: 'https://seharadar.test/image.png', alt: 'وصف', caption: 'تعليق'}]}],
    export: {status: 'idle', error: null, artifact_version: null}, published: false, layout: 'classic-newspaper'};
let loggedIn = true, verified = true, allowed = true, postExists = true, status = 'draft', type = 'post', token = 'server-only-secret';
let calls = [], upstreamStatus = 200, upstreamType = 'application/json', value = original, raw = null, throws = false;
let previewHeaders = {};
const bridge = mod.exports.createBridge({
    authenticate(req, res, next) { if (loggedIn) req.user = {id: staff}; next(); },
    verified: async () => verified, origin: () => origin, token: () => token,
    Post: {findOne: async query => { assert.equal(query.id, id); assert.equal(query.status, 'all'); return postExists ? {get: key => ({status, type})[key]} : null; }},
    canEdit: async (user, post) => { assert.equal(user, staff); assert.equal(post, id); if (!allowed) throw {statusCode: 403}; },
    request: async (url, options) => {
        calls.push({url, options});
        if (throws) throw new Error('private upstream diagnostic');
        return new Response(raw ?? JSON.stringify(value), {status: upstreamStatus, headers: {'Content-Type': upstreamType, ...previewHeaders}});
    }
});
async function check(code, {method = 'GET', body, headers = {}, target = `/${id}`, query = {}} = {}) {
    const h = Object.fromEntries(Object.entries(headers).map(([key, value]) => [key.toLowerCase(), value]));
    const req = {path: target, method, query, raw: body === undefined ? '' : typeof body === 'string' ? body : JSON.stringify(body), get: name => h[name.toLowerCase()]};
    const res = {headers: {}, statusCode: 200, done: false,
        set(key, value) { this.headers[key.toLowerCase()] = value; return this; },
        status(code) { this.statusCode = code; return this; },
        json(value) { this.body = JSON.parse(JSON.stringify(value)); this.done = true; return this; },
        send(value) { this.body = value; this.done = true; return this; }};
    async function run(index, error) {
        if (res.done || index >= bridge.layers.length) return;
        const handler = bridge.layers[index];
        if ((handler.length === 4) !== !!error) return run(index + 1, error);
        let continuation;
        const next = err => { continuation = run(index + 1, err); };
        await (error ? handler(error, req, res, next) : handler(req, res, next));
        await continuation;
    }
    await run(0);
    assert.equal(res.done, true);
    assert.equal(res.statusCode, code, JSON.stringify(res.body));
    assert.equal(res.headers['cache-control'], 'private, no-store');
    assert.equal(res.headers['x-content-type-options'], 'nosniff');
    assert(!JSON.stringify(res.body).includes(token || 'NO_SECRET'), 'No credentials in response');
    return res;
}
const post = body => ({method: 'POST', headers: {Origin: origin, 'Content-Type': 'application/json'}, body});
async function checkBridge() {
    assert.deepEqual((await check(200)).body, original);
    assert.equal(calls.at(-1).url, `http://backend:8000/api/ghost/posts/${id}/print`);
    assert.equal(calls.at(-1).options.body, undefined);
    assert.equal(calls.at(-1).options.headers.Authorization, `Bearer ${token}`);
    assert.equal(calls.at(-1).options.redirect, 'error');
    assert(calls.at(-1).options.signal instanceof AbortSignal);
    assert.equal(timeouts.at(-1), 8000);
    const bodies = [{action: 'prepare', version: 0}, {action: 'prepare', version: 1}, {action: 'save', version: 1, composition},
        {action: 'suggest', version: 1, article_id: 0}, {action: 'suggest', version: 1, article_id: 12},
        {action: 'approve', version: 1}, {action: 'export', version: 1, replace: false}, {action: 'export', version: 1, replace: true}];
    for (const body of bodies) {
        assert.deepEqual((await check(200, post(body))).body, original);
        assert.deepEqual(JSON.parse(calls.at(-1).options.body), body, 'Exact backend contract, no invented staff fields');
        assert.equal(timeouts.at(-1), body.action === 'suggest' ? 180000 : 30000);
    }
    for (const postStatus of ['draft', 'scheduled', 'published']) { status = postStatus; await check(200); await check(200, post({action: 'prepare', version: 1})); }
    status = 'draft';
    value = {...original, secret: token, composition: {...composition, secret: token},
        candidates: original.candidates.map(item => ({...item, secret: token, images: item.images.map(image => ({...image, secret: token}))})),
        export: {...original.export, secret: token}};
    assert.deepEqual((await check(200)).body, original, 'Response fields are allowlisted');
    value = {...original, opening_suggestion: 'افتتاحية مختصرة'};
    assert.deepEqual((await check(200, post({action: 'suggest', version: 1, article_id: 0}))).body, value);
    assert.equal(timeouts.at(-1), 180000, 'Opening suggestions retain the long generation timeout');
    const extended = structuredClone(original);
    extended.study_article_ids = [822];
    Object.assign(extended.composition.highlights[0], {article_id: 12, image_url: '/brief.jpg', image_alt: 'بديل', caption: 'تعليق'});
    Object.assign(extended.composition.knowledge.study, {article_id: 792, image_url: '', image_alt: '', caption: ''});
    value = extended;
    assert.deepEqual((await check(200)).body, extended, 'Extended highlight/study and legacy study IDs survive GET exactly');
    const extendedSave = {action: 'save', version: 1, composition: extended.composition};
    assert.deepEqual((await check(200, post(extendedSave))).body, extended);
    assert.deepEqual(JSON.parse(calls.at(-1).options.body), extendedSave);
    const cumulative = structuredClone(extended);
    Object.assign(cumulative.composition, {surveillance_format: 'cumulative',
        surveillance_note: 'Saved report. '.repeat(1500) + '\nhttps://who.test/report',
        surveillance: Array.from({length: 23}, (_, index) => ({place: `Country ${index}`, disease: 'Disease', figure: '37 suspected\n2 deaths'}))});
    value = cumulative;
    assert.deepEqual((await check(200)).body, cumulative, 'Coverage/source notes, cumulative format and all rows survive GET');
    const cumulativeSave = {action: 'save', version: 1, composition: cumulative.composition};
    assert.deepEqual((await check(200, post(cumulativeSave))).body, cumulative);
    assert.deepEqual(JSON.parse(calls.at(-1).options.body), cumulativeSave);
    for (const [key, invalid] of [['surveillance_note', null], ['surveillance_note', 'x'.repeat(100001)], ['surveillance_format', 'unknown']]) {
        value = structuredClone(cumulative); value.composition[key] = invalid; await check(503);
    }
    value = structuredClone(extended);
    value.composition.highlights[0].article_id = null;
    delete value.composition.highlights[0].caption;
    assert.deepEqual((await check(200)).body, value, 'Nullable association and individually missing image fields stay missing');
    for (const bad of [0, -1, 1.5, '12', true]) {
        value = structuredClone(extended); value.composition.highlights[0].article_id = bad; await check(503);
        value = structuredClone(extended); value.composition.knowledge.study.article_id = bad; await check(503);
    }
    for (const key of ['image_url', 'image_alt', 'caption']) {
        value = structuredClone(extended); value.composition.highlights[0][key] = null; await check(503);
        value = structuredClone(extended); value.composition.knowledge.study[key] = 42; await check(503);
    }
    for (const bad of [null, '822', [0], ['822'], [true]]) {
        value = {...extended, study_article_ids: bad}; await check(503);
    }
    value = structuredClone(original);
    Object.assign(value.composition.articles[0], {article_id: 99});
    for (const key of ['number', 'medical', 'seasonal', 'history']) Object.assign(value.composition.knowledge[key], extended.composition.highlights[0]);
    const stripped = structuredClone(original);
    for (const key of ['number', 'medical', 'seasonal', 'history']) {
        stripped.composition.knowledge[key] = {body: 'نص', source: 'مصدر'};
    }
    assert.deepEqual((await check(200)).body, stripped, 'Main keeps id/slot; other knowledge keeps only body/source');
    for (const exportStatus of ['idle', 'queued', 'rendering', 'failed', 'ready']) {
        value = {...original, export: {status: exportStatus, error: exportStatus === 'failed' ? '<b>fit error</b>' : null, artifact_version: exportStatus === 'ready' ? 1 : null}};
        assert.equal((await check(200)).body.export.status, exportStatus);
    }
    value = {...original, composition: null, candidates: []}; await check(200);
    for (const invalid of [{...original, version: '1'}, {...original, layout: 'other'}, {...original, export: {}}, {...original, composition: {}},
        {...original, candidates: [{...original.candidates[0], images: null}]}, {...original, opening_suggestion: null},
        {...original, opening_suggestion: 'x'.repeat(20001)}]) { value = invalid; await check(503); }
    value = original;
    const count = calls.length;
    for (const [options, code] of [
        [{method: 'HEAD'}, 405], [{method: 'PUT'}, 405], [{target: `/${id}/preview`}, 405],
        [{target: `/${id}/extra`}, 404], [{target: '/invalid'}, 404], [{query: {key: 'x'}}, 404],
        [{headers: {'Content-Length': '1'}}, 400], [{headers: {'Transfer-Encoding': 'chunked'}}, 400],
        [{...post({action: 'prepare', version: 1}), headers: {'Content-Type': 'application/json'}}, 403],
        [{...post({action: 'prepare', version: 1}), headers: {Origin: 'https://foreign.test', 'Content-Type': 'application/json'}}, 403],
        [{...post({action: 'prepare', version: 1}), headers: {Origin: origin, 'Content-Type': 'text/plain'}}, 415],
        [post('{'), 400], [post('x'.repeat(512 * 1024 + 1)), 413],
        [{...post({action: 'prepare', version: 1}), headers: {Origin: origin, 'Content-Type': 'application/json', 'Content-Encoding': 'gzip'}}, 415]
    ]) await check(code, options);
    for (const body of [{}, [], null, {action: 'bad'}, {action: 'prepare'}, {action: 'prepare', version: -1}, {action: 'prepare', version: '0'},
        {action: 'prepare', version: 1.5}, {action: 'save', version: 1, composition: []}, {action: 'save', version: 0, composition},
        {action: 'approve', version: '1'}, {action: 'approve', version: -1}, {action: 'approve', version: 0}, {action: 'approve', version: 1.1},
        {action: 'suggest', version: 1, article_id: '12'}, {action: 'export', version: 1, replace: 'true'},
        {action: 'prepare', version: 1, ghost_staff_id: staff}]) await check(422, post(body));
    assert.equal(calls.length, count, 'Malformed requests never reach the backend');
    loggedIn = false; await check(401); await check(401, post({action: 'prepare', version: 1})); loggedIn = true;
    verified = false; await check(401); verified = true;
    allowed = false; await check(403); await check(403, post({action: 'prepare', version: 1})); allowed = true;
    postExists = false; await check(404); postExists = true;
    type = 'page'; await check(404); type = 'post';
    status = 'deleted'; await check(404); status = 'draft';
    token = ''; await check(503); token = 'server-only-secret';
    for (const [upstream, expected] of [[404, 404], [403, 403], [409, 409], [422, 422], [500, 503], [401, 503]]) {
        upstreamStatus = upstream; raw = `<script>${token}</script>`;
        const result = await check(expected, post({action: 'approve', version: 1}));
        assert.equal(typeof result.body.error, 'string');
    }
    upstreamStatus = 422;
    for (const detail of ['Opening overflows its block', 'Selected article needs an image', '<img src=x onerror=alert(1)>', 'نص'.repeat(300), '']) {
        raw = JSON.stringify({detail, secret: token});
        assert.deepEqual((await check(422, post({action: 'approve', version: 1}))).body,
            {error: 'invalid_composition', detail: detail.slice(0, 500)});
        assert.deepEqual((await check(422, {...post({version: 1}), target: `/${id}/preview`})).body,
            {error: 'invalid_composition', detail: detail.slice(0, 500)}, 'Preview preserves the same bounded diagnostic contract');
    }
    for (const detail of [null, 42, {message: 'not a string'}, [{msg: 'validation list'}], token]) {
        raw = JSON.stringify({detail});
        assert.deepEqual((await check(422, post({action: 'approve', version: 1}))).body, {error: 'invalid_composition'});
    }
    raw = JSON.stringify({detail: 'x'.repeat(9000)});
    assert.deepEqual((await check(422, post({action: 'approve', version: 1}))).body, {error: 'invalid_composition'});
    raw = JSON.stringify({detail: 'must not forward on other statuses'});
    for (const code of [403, 404, 409, 500]) {
        upstreamStatus = code;
        assert.equal((await check(code === 500 ? 503 : code, post({action: 'approve', version: 1}))).body.detail, undefined);
    }
    upstreamStatus = 200; raw = null;
    throws = true; await check(503); throws = false;
    upstreamType = 'text/html'; await check(503); upstreamType = 'application/json';
    raw = 'x'.repeat(2 * 1024 * 1024 + 1); await check(503); raw = null;
    const preview = {...post({version: 1}), target: `/${id}/preview/`};
    await check(503, preview);
    upstreamType = 'application/pdf'; raw = '%PDF-1.7\nfixture';
    const pdf = await check(200, preview);
    assert.equal(pdf.body.toString(), raw);
    assert.equal(pdf.headers['content-type'], 'application/pdf');
    assert.equal(pdf.headers['x-epinews-print-fits'], 'false');
    previewHeaders = {'X-EpiNews-Print-Fits': 'true'};
    assert.equal((await check(200, preview)).headers['x-epinews-print-fits'], 'true');
    previewHeaders = {'X-EpiNews-Print-Fits': 'false', 'X-EpiNews-Print-Warning': 'Overflow '.repeat(100)};
    const overflow = await check(200, preview);
    assert.equal(overflow.headers['x-epinews-print-fits'], 'false');
    assert.equal(overflow.headers['x-epinews-print-warning'].length, 500);
    previewHeaders['X-EpiNews-Print-Warning'] = token;
    assert.equal((await check(200, preview)).headers['x-epinews-print-warning'], undefined);
    previewHeaders = {};
    assert.equal(calls.at(-1).url, `http://backend:8000/api/ghost/posts/${id}/print/preview`);
    assert.equal(timeouts.at(-1), 180000);
    raw = '<html>not a PDF</html>'; await check(503, preview);
    raw = '%PDF-' + 'x'.repeat(32 * 1024 * 1024); await check(503, preview);
    await check(422, {...preview, body: {version: 1, replace: true}});
    await check(422, {...preview, body: {version: 0}});
    upstreamStatus = 422; await check(422, preview);
    console.log('PASS: injected print bridge auth/proxy/PDF checks; exact legacy/extended highlight/study round trips, optional study IDs and field allowlists');
}
function checkInstaller() {
    const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'epinews-print-check-'));
    const install = require(path.join(assets, 'install-print-v1.cjs'));
    try {
        fs.mkdirSync(path.join(temp, 'core/built/admin/assets'), {recursive: true});
        fs.mkdirSync(path.join(temp, 'core/server/web/parent'), {recursive: true});
        const htmlPath = path.join(temp, 'core/built/admin/index.html');
        const appPath = path.join(temp, 'core/server/web/parent/app.js');
        const packagePath = path.join(temp, 'package.json');
        fs.writeFileSync(packagePath, '{"version":"6.67.0"}');
        fs.writeFileSync(htmlPath, '<head>\n  </head>');
        fs.writeFileSync(appPath, "  parentApp.use(mw.ghostLocals);\n  parentApp.use(require('/opt/feedback-bridge-v1.cjs'));");
        install(temp, assets);
        const html = fs.readFileSync(htmlPath, 'utf8');
        const app = fs.readFileSync(appPath, 'utf8');
        const versions = [...html.matchAll(/epinews-print-v1\.(?:js|css)\?v=([a-f0-9]{12})/g)].map(match => match[1]);
        assert.equal(versions.length, 2); assert.equal(new Set(versions).size, 1);
        assert(app.includes("require('/opt/feedback-bridge-v1.cjs')"));
        assert.equal(app.split("require('/opt/print-bridge-v1.cjs')").length, 2);
        install(temp, assets);
        assert.equal(fs.readFileSync(htmlPath, 'utf8'), html); assert.equal(fs.readFileSync(appPath, 'utf8'), app);
        fs.writeFileSync(htmlPath, html.replace(/\?v=[a-f0-9]{12}/g, ''));
        install(temp, assets); assert.equal(fs.readFileSync(htmlPath, 'utf8'), html);
        const changed = path.join(temp, 'changed'); fs.mkdirSync(changed);
        for (const ext of ['js', 'css']) fs.writeFileSync(path.join(changed, `epinews-print-v1.${ext}`), read(`epinews-print-v1.${ext}`) + '\n');
        install(temp, changed); const updated = fs.readFileSync(htmlPath, 'utf8'); assert.notEqual(updated, html);
        install(temp, changed); assert.equal(fs.readFileSync(htmlPath, 'utf8'), updated);
        fs.writeFileSync(packagePath, '{"version":"6.68.0"}'); assert.throws(() => install(temp, assets), /6.67.0/);
        fs.writeFileSync(packagePath, '{"version":"6.67.0"}');
        for (const broken of ['<head></head>', html + '\n  </head>', html + '\n' + html, '<head>epinews-print\n  </head>']) {
            fs.writeFileSync(htmlPath, broken); assert.throws(() => install(temp, assets), /anchor/);
        }
        fs.writeFileSync(htmlPath, html);
        fs.writeFileSync(appPath, app + '\n  parentApp.use(mw.ghostLocals);'); assert.throws(() => install(temp, assets), /anchor/);
        for (const ext of ['js', 'css']) assert.equal(fs.readFileSync(path.join(temp, `core/built/admin/assets/epinews-print-v1.${ext}`), 'utf8'), read(`epinews-print-v1.${ext}`) + '\n');
        console.log('PASS: real installer fixtures: Ghost pin, exact anchors, coexistence, content hashes, legacy references and idempotence');
    } finally { fs.rmSync(temp, {recursive: true}); }
}
async function checkEditor() {
    // Inject only browser boundaries; run the shipped request/control logic unchanged.
    class Element {
        constructor(tag) { this.tag = tag; this.children = []; this.dataset = {}; this.handlers = {}; this.isConnected = true; }
        append(...children) { this.children.push(...children); }
        replaceChildren(...children) { this.children = children; }
        setAttribute(key, value) { this[key] = value; }
        removeAttribute(key) { delete this[key]; }
        addEventListener(type, handler) { this.handlers[type] = handler; }
        focus() {}
        contains(element) { return descendants(this).includes(element); }
        querySelectorAll(selector) {
            return descendants(this).filter(element => selector === '[data-study-candidate]' ?
                element.dataset.studyCandidate !== undefined : element.tag === 'button');
        }
        querySelector(selector) {
            if (selector === '[data-action=prepare]') return descendants(this).find(element => element.dataset.action === 'prepare');
            const key = /"([^"]+)"/.exec(selector)?.[1];
            return descendants(this).find(element => element.dataset.focus === key || element.dataset.action === key);
        }
    }
    function descendants(element) { return [element, ...element.children.flatMap(descendants)]; }
    const controls = ['prepare', 'reload', 'save', 'preview', 'approve', 'export', 'replace'].map(action => ({dataset: {action}, disabled: false, focus() {}}));
    const timers = [];
    const revoked = [];
    const context = {URL: class extends URL { static createObjectURL() { return 'blob:fixture'; } static revokeObjectURL(url) { revoked.push(url); } },
        AbortController, console, location: {hash: `#/editor/post/${id}`, origin},
        document: {body: {}, activeElement: null, addEventListener() {}, removeEventListener() {}, createElement: tag => new Element(tag)},
        window: {addEventListener() {}}, MutationObserver: class { observe() {} },
        setTimeout(callback, delay) { timers.push({callback, delay}); return timers.length; }, clearTimeout() {},
        fetch: async () => new Response('{"error":"version_conflict"}', {status: 409})};
    vm.runInNewContext(read('epinews-print-v1.js').replace(/    sync\(\);\n\}\)\(\);\s*$/, `    globalThis.api = {request, controls, safeImage, revokePreview, mount, get current() {return current;}, activate(state) {current = state;}};\n})();`), context);
    const state = {id, panel: {isConnected: true, setAttribute() {}, contains() { return false; },
        querySelectorAll() { return [...controls, ...descendants(state.editor).filter(element => element.tag === 'button')]; }, querySelector() { return controls[0]; }},
        editor: new Element('fieldset'), message: new Element('p'), saved: {}, exportStatus: {}, removed: new Map(),
        previewLink: {removeAttribute() {}, focus() {}}, previewFrame: new Element('iframe'),
        data: structuredClone(original), draft: structuredClone(composition), baseVersion: 1, dirty: true, conflict: false, busy: false};
    context.api.activate(state);
    state.draft.opening = 'تعديلات غير محفوظة <img onerror=alert(1)>';
    const before = JSON.stringify(state.draft);
    await context.api.request(state, {action: 'save', version: 1, composition: state.draft});
    assert.equal(state.conflict, true); assert.equal(JSON.stringify(state.draft), before);
    assert.equal(controls.find(item => item.dataset.action === 'save').disabled, true);
    assert.match(state.message.textContent, /تعارض/);
    state.conflict = false;
    context.fetch = async () => new Response(JSON.stringify({error: 'invalid_composition', detail: 'Opening overflows <img onerror=alert(1)>'}), {status: 422});
    await context.api.request(state, {version: 1}, true);
    assert.match(state.message.textContent, /Opening overflows <img onerror=alert\(1\)>/);
    assert.equal(JSON.stringify(state.draft), before, 'Detailed preview failures preserve copy');
    context.fetch = async () => new Response(JSON.stringify({...original, version: 2, export: {status: 'rendering', error: null, artifact_version: null}}));
    await context.api.request(state);
    assert.equal(state.conflict, true); assert.equal(JSON.stringify(state.draft), before); assert.equal(state.baseVersion, 1);
    assert(timers.some(item => item.delay === 3000), 'Queued/rendering truth schedules polling');
    assert.match(state.exportStatus.textContent, /جارٍ إعداد ملف PDF/);
    state.data = {...original, published: true, approved_version: 1, export: {status: 'ready', artifact_version: 1, error: null}};
    state.dirty = false; state.conflict = false;
    context.api.controls(state);
    assert.equal(controls.find(item => item.dataset.action === 'export').hidden, true);
    assert.equal(controls.find(item => item.dataset.action === 'replace').hidden, false);
    assert.equal(controls.find(item => item.dataset.action === 'replace').disabled, false);
    assert.equal(controls.find(item => item.dataset.action === 'approve').disabled, true, 'Approval requires a successful preview in this editor');
    state.data.published = false; context.api.controls(state);
    assert.equal(controls.find(item => item.dataset.action === 'replace').disabled, true);
    state.data.export = {status: 'failed', error: '<script>renderer failed</script>', artifact_version: 1}; context.api.controls(state);
    assert.match(state.exportStatus.textContent, /<script>renderer failed<\/script>/, 'Backend diagnostic is text, never HTML');
    context.fetch = async () => new Response('%PDF-1.7\npreview', {headers: {'Content-Type': 'application/pdf', 'X-EpiNews-Print-Fits': 'true'}});
    await context.api.request(state, {version: 1}, true);
    assert.equal(state.previewLink.href, 'blob:fixture'); assert.equal(state.previewLink.hidden, false);
    assert.equal(state.previewFrame.src, 'blob:fixture'); assert.equal(state.previewFrame.hidden, false);
    assert.equal(state.previewedVersion, 1);
    assert.equal(controls.find(item => item.dataset.action === 'approve').disabled, false);
    assert(timers.some(item => item.delay === 600000), 'Preview URLs expire');
    context.api.revokePreview(state); assert.deepEqual(revoked, ['blob:fixture']);
    assert.equal(state.previewFrame.hidden, true); assert.equal(state.previewFrame.src, undefined);
    assert.equal(state.previewedVersion, null);
    context.fetch = async () => new Response('%PDF-1.7\noverflow', {headers: {'Content-Type': 'application/pdf',
        'X-EpiNews-Print-Fits': 'false', 'X-EpiNews-Print-Warning': 'Text overflow <img onerror=alert(1)>'}});
    await context.api.request(state, {version: 1}, true);
    assert.equal(state.previewFrame.src, 'blob:fixture'); assert.equal(state.previewFrame.hidden, false);
    assert.equal(state.previewedVersion, null);
    assert.equal(controls.find(item => item.dataset.action === 'approve').disabled, true);
    assert.match(state.message.textContent, /Text overflow <img onerror=alert\(1\)>/);
    assert.equal(state.message.role, 'alert');
    state.data = null; state.draft = null; state.dirty = false;
    const unselected = {...original, composition: {...composition, articles: []}, candidates: [
        {...original.candidates[0], images: [{url: 'javascript:alert(1)'}, ...original.candidates[0].images]},
        {...original.candidates[0], id: 13, images: []}
    ]};
    context.fetch = async () => new Response(JSON.stringify(unselected));
    await context.api.request(state, null, false, true);
    assert.equal(state.draft.articles.length, 0, 'No article selection on prepare/load');
    const allImages = () => descendants(state.editor).find(element => element.name === 'select-all-images');
    assert.equal(allImages().disabled, true, 'Bulk images disabled without included articles');
    let checkbox = descendants(state.editor).find(element => element.name === 'include-12');
    assert.equal(checkbox.checked, false);
    checkbox.checked = true; checkbox.handlers.change();
    assert.equal(state.draft.articles.length, 1); assert.equal(state.draft.articles[0].image_url, original.candidates[0].images[0].url);
    assert.equal(allImages().disabled, false);
    assert.equal(allImages().checked, true);
    assert.equal(state.draft.articles[0].slot, '', 'Default image does not imply placement');
    let noImage = descendants(state.editor).find(element => element.name === 'include-13');
    noImage.checked = true; noImage.handlers.change();
    assert.equal(state.draft.articles[1].image_url, '', 'New articles without offered images remain text-only');
    noImage = descendants(state.editor).find(element => element.name === 'include-13');
    noImage.checked = false; noImage.handlers.change();
    const placement = descendants(state.editor).find(element => element.name === 'slot-12');
    placement.value = 'back-main'; placement.handlers.change();
    const images = descendants(state.editor).find(element => element.name === 'image-12');
    images.value = ''; images.handlers.change();
    assert.equal(state.draft.articles[0].image_url, '');
    assert.equal(state.draft.articles[0].image_alt, '');
    assert.equal(state.draft.articles[0].caption, '');
    checkbox = descendants(state.editor).find(element => element.name === 'include-12');
    checkbox.checked = false; checkbox.handlers.change();
    checkbox = descendants(state.editor).find(element => element.name === 'include-12');
    checkbox.checked = true; checkbox.handlers.change();
    assert.equal(state.draft.articles[0].image_url, '', 'Remove/reinclude preserves deliberate image omission');
    const restoredWithoutImage = {...original, composition: structuredClone(state.draft)};
    context.fetch = async () => new Response(JSON.stringify(restoredWithoutImage));
    await context.api.request(state, null, false, true);
    assert.equal(state.draft.articles[0].image_url, '', 'Reload never reselects a manually omitted image');
    const restoredImages = descendants(state.editor).find(element => element.name === 'image-12');
    restoredImages.value = original.candidates[0].images[0].url; restoredImages.handlers.change();
    images.value = restoredImages.value;
    assert.equal(state.draft.articles[0].image_url, restoredImages.value);
    assert.equal(allImages().checked, true, 'Individual selection updates bulk checkbox');
    const headline = descendants(state.editor).find(element => element.name === 'headline' && element.value === 'عنوان');
    headline.value = 'عنوان محرّر'; headline.handlers.input();
    const note = descendants(state.editor).find(element => element.name === 'surveillance_note');
    assert.equal(note.tag, 'textarea');
    assert.equal(note.value, '', 'Old saved compositions omit the optional note without losing other copy');
    note.value = 'ملاحظة محرّرة.\nhttps://who.test/source'; note.handlers.input();
    let sent;
    context.fetch = async (url, options) => {
        sent = JSON.parse(options.body);
        return new Response(JSON.stringify({...original, version: 2, composition: sent.composition}));
    };
    await context.api.request(state, {action: 'save', version: 1, composition: state.draft});
    assert.equal(sent.action, 'save'); assert.equal(sent.composition.articles[0].headline, 'عنوان محرّر');
    assert.equal(sent.composition.surveillance_note, note.value);
    assert.equal(descendants(state.editor).find(element => element.name === 'surveillance_note').value, note.value);
    assert.equal(state.baseVersion, 2); assert.equal(state.dirty, false);
    assert.equal(controls.find(item => item.dataset.action === 'approve').disabled, true, 'A new saved version needs its own preview');
    assert.equal(descendants(state.editor).find(element => element.name === 'include-12').checked, true, 'Saved selection restores');
    assert.equal(descendants(state.editor).find(element => element.name === 'slot-12').value, 'back-main');
    assert.equal(descendants(state.editor).find(element => element.name === 'image-12').value, images.value);
    const saved = structuredClone(state.draft);
    const serverState = {...original, version: 2, composition: saved};
    let suggestionBody;
    context.fetch = async (url, options) => {
        suggestionBody = JSON.parse(options.body);
        return new Response(JSON.stringify({...serverState, opening_suggestion: 'افتتاحية مقترحة <b>نص</b>'}));
    };
    const openingBefore = state.draft.opening;
    await context.api.request(state, {action: 'suggest', version: 2, article_id: 0});
    assert.deepEqual(suggestionBody, {action: 'suggest', version: 2, article_id: 0});
    assert.equal(state.draft.opening, openingBefore); assert.equal(state.dirty, false, 'Opening suggestions never auto-apply');
    assert(descendants(state.editor).some(element => element.textContent === 'افتتاحية مقترحة <b>نص</b>'));
    assert(timers.some(item => item.delay === 190000), 'Browser accommodates the bridge 180-second suggestion timeout');
    descendants(state.editor).find(element => element.dataset.action === 'apply-opening').handlers.click();
    assert.equal(state.draft.opening, 'افتتاحية مقترحة <b>نص</b>'); assert.equal(state.dirty, true);
    assert.equal(state.data.composition.opening, openingBefore, 'Applying a suggestion edits only the local draft');
    assert.equal(descendants(state.editor).find(element => element.dataset.action === 'suggest-opening').disabled, true);
    context.fetch = async () => new Response(JSON.stringify(serverState));
    await context.api.request(state, null, false, true);
    context.fetch = async () => new Response(JSON.stringify({...serverState,
        candidates: [{...original.candidates[0], headline: 'عنوان مقترح', body: 'موجز مقترح'}]}));
    await context.api.request(state, {action: 'suggest', version: 2, article_id: 12});
    assert.equal(state.draft.articles[0].headline, saved.articles[0].headline, 'Candidate suggestions still require explicit application');
    descendants(state.editor).find(element => element.dataset.action === 'apply-12').handlers.click();
    assert.equal(state.draft.articles[0].headline, 'عنوان مقترح'); assert.equal(state.dirty, true);
    for (const [key, max] of [['highlights', 5]]) {
        const find = action => descendants(state.editor).find(element => element.dataset.action === action);
        while (state.draft[key].length < max) find(`add-${key}`).handlers.click();
        const add = find(`add-${key}`);
        assert.equal(add.disabled, true, `Native add button stops at ${max} ${key}`);
        add.handlers.click(); assert.equal(state.draft[key].length, max);
        context.api.controls(state); assert.equal(add.disabled, true, 'Other input/control refreshes retain the list limit');
        find(`remove-${key}-0`).handlers.click(); assert.equal(find(`add-${key}`).disabled, false);
    }
    const addRow = () => descendants(state.editor).find(element => element.dataset.action === 'add-surveillance');
    while (state.draft.surveillance.length < 23) addRow().handlers.click();
    assert.equal(addRow().disabled, false, 'All countries remain editable beyond six rows');
    assert.equal(state.draft.surveillance.length, 23);
    const surveillanceInputs = descendants(state.editor).filter(element => ['place', 'disease', 'figure'].includes(element.name));
    assert.deepEqual(surveillanceInputs.slice(0, 3).map(element => element.name), ['place', 'disease', 'figure']);
    assert.equal(surveillanceInputs[2].tag, 'textarea', 'Qualified counts and report dates keep separate lines');
    const cumulativeState = {...original, composition: {...structuredClone(state.draft), surveillance_format: 'cumulative'}};
    context.fetch = async () => new Response(JSON.stringify(cumulativeState));
    await context.api.request(state, null, false, true);
    const labels = descendants(state.editor).filter(element => element.tag === 'label' &&
        element.children.some(child => ['place', 'disease', 'figure'].includes(child.name)));
    assert.deepEqual(labels.slice(0, 3).map(element => element.children[0].textContent), ['الدولة', 'المرض', 'العدد المجمع']);
    assert.equal(JSON.stringify(state.draft.surveillance), JSON.stringify(cumulativeState.composition.surveillance),
        'Changing presentation never clears manual rows');
    const bulkComposition = structuredClone(composition);
    bulkComposition.articles = [12, 13, 14, 15].map(articleId => ({...composition.articles[0], id: articleId,
        image_url: articleId === 12 ? '/custom.jpg' : '', image_alt: articleId === 12 ? 'وصف محرّر' : '', caption: articleId === 12 ? 'تعليق محرّر' : ''}));
    const bulkCandidates = [12, 13, 14, 16].map(articleId => ({...original.candidates[0], id: articleId,
        images: articleId === 14 ? [] : [{url: 'javascript:alert(1)'},
            {url: `/first-${articleId}.jpg`, alt: 'وصف أول', caption: 'تعليق أول'}, {url: '/second.jpg', alt: 'ثانٍ', caption: 'ثانٍ'}]}));
    const bulkState = {...original, composition: bulkComposition, candidates: bulkCandidates};
    context.fetch = async () => new Response(JSON.stringify(bulkState));
    await context.api.request(state, null, false, true);
    assert.equal(allImages().indeterminate, true);
    state.previewUrl = 'blob:bulk-preview';
    allImages().checked = true; allImages().handlers.change();
    assert.equal(state.dirty, true);
    assert(revoked.includes('blob:bulk-preview'), 'Bulk changes invalidate the previous preview');
    assert.equal(allImages().checked, true); assert.equal(allImages().indeterminate, false);
    assert.equal(state.draft.articles[0].image_url, '/custom.jpg');
    assert.equal(state.draft.articles[0].image_alt, 'وصف محرّر');
    assert.equal(state.draft.articles[0].caption, 'تعليق محرّر');
    assert.equal(state.draft.articles[1].image_url, '/first-13.jpg', 'First safe available image selected');
    assert.equal(state.draft.articles[1].image_alt, 'وصف أول');
    assert.equal(state.draft.articles[1].caption, 'تعليق أول');
    assert.equal(state.draft.articles[2].image_url, '', 'No-image candidates skipped');
    assert.equal(state.draft.articles[3].image_url, '', 'Missing candidates skipped');
    assert.equal(state.draft.articles.length, 4, 'Excluded articles stay excluded');
    const bulkBefore = JSON.stringify(state.draft);
    allImages().handlers.change();
    assert.equal(JSON.stringify(state.draft), bulkBefore, 'Repeated bulk selection preserves choices');
    context.fetch = async (url, options) => new Response(JSON.stringify({...bulkState, version: 2, composition: JSON.parse(options.body).composition}));
    await context.api.request(state, {action: 'save', version: 1, composition: state.draft});
    assert.equal(state.dirty, false); assert.equal(allImages().checked, true);
    assert.equal(JSON.stringify(state.draft), bulkBefore, 'Bulk selection survives save and response reload');
    const bulkIndividual = descendants(state.editor).find(element => element.name === 'image-13');
    bulkIndividual.value = ''; bulkIndividual.handlers.change();
    assert.equal(allImages().checked, false); assert.equal(allImages().indeterminate, true);
    allImages().checked = false; allImages().handlers.change();
    assert(state.draft.articles.every(article => !article.image_url && !article.image_alt && !article.caption), 'Unchecking clears included image fields');
    assert.equal(allImages().checked, false); assert.equal(allImages().indeterminate, false);
    // Legacy GET/render must not infer associations from source text or add optional fields.
    const legacy = structuredClone(original);
    legacy.study_article_ids = [822];
    legacy.composition.knowledge.study = {body: 'دراسة محررة', source: 'https://source.test/792'};
    legacy.composition.highlights[0].source = 'https://source.test/792';
    const safeImages = [{url: 'javascript:alert(1)', alt: 'unsafe', caption: 'unsafe'},
        {url: '/safe.jpg', alt: 'وصف أول', caption: 'تعليق أول'}, {url: '/alternate.jpg', alt: 'بديل', caption: 'تعليق بديل'}];
    legacy.candidates = [12, 13, 14, 15, 792, 822, 900].map(articleId => ({id: articleId,
        headline: `خبر ${articleId}`, body: 'نص مرشح لا يستبدل التحرير', source: `https://source.test/${articleId}`,
        images: articleId === 900 ? [] : safeImages}));
    const load = async data => {
        context.fetch = async () => new Response(JSON.stringify(data));
        await context.api.request(state, null, false, true);
    };
    const named = name => descendants(state.editor).find(element => element.name === name);
    const change = (name, value) => { const control = named(name); control.value = value; control.handlers.change(); };
    await load(legacy);
    assert.equal(JSON.stringify(state.draft), JSON.stringify(legacy.composition), 'Rendering legacy controls adds no fields or guessed associations');
    assert.equal(named('association-study').value, '');
    assert.equal(named('include-822').disabled, true, 'Legacy study IDs apply until an explicit study selection');
    const briefText = {...state.draft.highlights[0]};
    const studyText = {...state.draft.knowledge.study};
    change('association-study', '792');
    assert.equal(state.draft.knowledge.study.article_id, 792, 'Study accepts any saved candidate, not just legacy study 822');
    assert.equal(named('include-822').disabled, false, 'Explicit study overrides legacy exclusivity');
    assert.equal(named('include-792').disabled, true);
    assert.equal(named('association-highlight-0').children.find(option => option.value === '792').disabled, true);
    const studyBodyControl = () => {
        const label = descendants(state.editor).find(element => element.children.includes(named('association-study')));
        const section = descendants(state.editor).find(element => element.children.includes(label));
        return descendants(section).find(element => element.name === 'body');
    };
    const studyBody = studyBodyControl();
    const study792 = () => named('association-highlight-0').children.find(option => option.value === '792');
    studyBody.value = '  '; studyBody.handlers.input();
    assert.equal(named('include-792').disabled, false, 'Clearing study text immediately releases main inclusion');
    assert.equal(study792().disabled, false, 'Clearing study text immediately releases brief associations');
    assert(descendants(state.editor).includes(studyBody), 'Typing does not rebuild the editor or replace the focused textarea');
    change('association-highlight-0', '792');
    const selectedStudyBody = studyBodyControl();
    const selectedBrief = named('association-highlight-0');
    const copyBeforeTyping = JSON.stringify(state.draft.highlights[0]);
    selectedStudyBody.value = studyText.body; selectedStudyBody.handlers.input();
    assert.equal(named('include-792').disabled, true, 'Retyping study text immediately reapplies main restriction');
    assert.equal(study792().disabled, true, 'Retyping study text immediately reapplies brief restriction');
    assert.equal(selectedBrief.value, '792', 'An existing selected association remains selected even when restricted');
    assert.equal(JSON.stringify(state.draft.highlights[0]), copyBeforeTyping, 'Eligibility refresh never rewrites selected copy/images');
    assert.equal(named('association-highlight-0'), selectedBrief);
    assert(descendants(state.editor).includes(selectedStudyBody));
    selectedStudyBody.value = ''; selectedStudyBody.handlers.input();
    const studyInclude = named('include-792'); studyInclude.checked = true; studyInclude.handlers.change();
    const includedStudyBody = studyBodyControl();
    includedStudyBody.value = studyText.body; includedStudyBody.handlers.input();
    assert.equal(named('include-792').checked, true, 'Existing main selection is preserved on retyping');
    assert.equal(named('include-792').disabled, false, 'Existing main selection remains removable');
    const removeStudy = named('include-792'); removeStudy.checked = false; removeStudy.handlers.change();
    change('association-highlight-0', '13');
    for (const [item, before] of [[state.draft.highlights[0], briefText], [state.draft.knowledge.study, studyText]]) {
        assert.equal(item.body, before.body); assert.equal(item.source, before.source);
        assert.equal(item.image_url, '/safe.jpg'); assert.equal(item.image_alt, 'وصف أول'); assert.equal(item.caption, 'تعليق أول');
    }
    assert.equal(state.draft.highlights[0].headline, briefText.headline);
    assert.equal(named('image-highlight-0').children.find(option => option.value === 'javascript:alert(1)').disabled, true);
    assert.equal(named('image-highlight-0').children[0].textContent, 'بدون صورة');
    assert.equal(named('image-study').children[0].textContent, 'بدون صورة');
    assert(descendants(state.editor).some(element => element.tag === 'img' && element.src === origin + '/safe.jpg' && element.alt === 'وصف أول'), 'Shipped controls show a safe thumbnail');
    change('image-highlight-0', '/alternate.jpg');
    // Metadata inputs are native fields in the same labeled group as the image selector.
    const imageLabel = descendants(state.editor).find(element => element.children.includes(named('image-highlight-0')));
    const row = descendants(state.editor).find(element => element.children.includes(imageLabel));
    const alt = descendants(row).find(element => element.name === 'image_alt');
    const caption = descendants(row).find(element => element.name === 'caption');
    alt.value = 'وصف محرر'; alt.handlers.input(); caption.value = 'تعليق محرر'; caption.handlers.input();
    change('image-study', '');
    assert.equal(state.draft.knowledge.study.image_alt, ''); assert.equal(state.draft.knowledge.study.caption, '');
    const extendedSaved = structuredClone(state.draft);
    let savedPayload;
    context.fetch = async (url, options) => {
        savedPayload = JSON.parse(options.body);
        return new Response(JSON.stringify({...legacy, version: 2, composition: savedPayload.composition}));
    };
    await context.api.request(state, {action: 'save', version: state.baseVersion, composition: state.draft});
    assert.equal(JSON.stringify(savedPayload.composition), JSON.stringify(extendedSaved));
    await load({...legacy, version: 2, composition: extendedSaved});
    assert.equal(named('image-highlight-0').value, '/alternate.jpg');
    assert.equal(state.draft.highlights[0].image_alt, 'وصف محرر');
    assert.equal(named('image-study').value, '', 'Explicit study omission survives save and GET');
    assert.equal(state.draft.knowledge.study.article_id, 792);
    change('association-highlight-0', '');
    assert.equal(state.draft.highlights[0].article_id, null);
    for (const key of ['image_url', 'image_alt', 'caption']) assert.equal(state.draft.highlights[0][key], '');
    assert.equal(state.draft.highlights[0].source, briefText.source);
    change('association-highlight-0', '900');
    assert.equal(state.draft.highlights[0].image_url, '', 'Imageless association stays text-only');
    change('association-study', '');
    for (const key of ['image_url', 'image_alt', 'caption']) assert.equal(state.draft.knowledge.study[key], '');
    assert.equal(state.draft.knowledge.study.body, studyText.body);
    assert.equal(state.draft.knowledge.study.source, studyText.source);
    // One explicit bulk action covers exactly three main, five briefs and one study.
    const nine = structuredClone(legacy);
    nine.composition.articles = [12, 13, 14].map((articleId, index) => ({...composition.articles[0], id: articleId,
        slot: ['front-lead', 'back-main', 'back-support'][index], image_url: '', image_alt: '', caption: ''}));
    nine.composition.highlights = [15, 12, 13, 14, 822].map(articleId => ({headline: 'موجز محرر', body: 'نص محفوظ', source: 'مصدر محفوظ',
        article_id: articleId, image_url: '', image_alt: '', caption: ''}));
    Object.assign(nine.composition.highlights[0], {image_url: '/alternate.jpg', image_alt: 'بديل محرر', caption: 'تعليق محرر'});
    nine.composition.knowledge.study = {...studyText, article_id: 792, image_url: '', image_alt: '', caption: ''};
    await load(nine);
    assert.equal(named('include-15').disabled, true, 'Manual main inclusion stops at three');
    const includeFourth = named('include-15'); includeFourth.checked = true; includeFourth.handlers.change();
    assert.equal(state.draft.articles.length, 3, 'Even a dispatched disabled inclusion cannot exceed three');
    const textBeforeBulk = JSON.stringify(state.draft, (key, value) => ['image_url', 'image_alt', 'caption'].includes(key) ? undefined : value);
    allImages().checked = true; allImages().handlers.change();
    const imageBlocks = () => [...state.draft.articles, ...state.draft.highlights, state.draft.knowledge.study];
    assert.equal(imageBlocks().length, 9); assert(imageBlocks().every(item => item.image_url));
    assert.equal(state.draft.highlights[0].image_url, '/alternate.jpg');
    assert.equal(state.draft.highlights[0].image_alt, 'بديل محرر');
    assert.equal(state.draft.highlights[0].caption, 'تعليق محرر');
    assert.equal(JSON.stringify(state.draft, (key, value) => ['image_url', 'image_alt', 'caption'].includes(key) ? undefined : value), textBeforeBulk);
    change('image-highlight-1', ''); change('image-study', '');
    assert.equal(allImages().indeterminate, true);
    const omitted = structuredClone(state.draft);
    await load({...nine, composition: omitted});
    assert.equal(state.draft.highlights[1].image_url, ''); assert.equal(state.draft.knowledge.study.image_url, '');
    allImages().checked = true; allImages().handlers.change();
    assert.equal(state.draft.highlights[1].image_url, '/safe.jpg', 'Only explicit bulk select restores omitted images');
    assert.equal(state.draft.knowledge.study.image_url, '/safe.jpg');
    allImages().checked = false; allImages().handlers.change();
    assert(imageBlocks().every(item => !item.image_url && !item.image_alt && !item.caption), 'Bulk clear clears all nine image/metadata sets');
    const cleared = structuredClone(state.draft);
    await load({...nine, composition: cleared});
    assert.equal(JSON.stringify(state.draft), JSON.stringify(cleared), 'Bulk omission also survives reload');
    // Exercise the actual prepare button, including initial version zero and destructive refresh confirmation.
    let prepareCalls = [], confirmations = 0, confirm = true;
    context.window.confirm = () => { confirmations++; return confirm; };
    context.fetch = async (url, options) => {
        if (!options.method) return new Response(JSON.stringify({...original, version: 0, composition: null, candidates: []}));
        const body = JSON.parse(options.body); prepareCalls.push(body);
        return new Response(JSON.stringify({...unselected, version: body.version + 1}));
    };
    const anchor = {before() {}};
    context.api.mount(id, anchor);
    await new Promise(setImmediate);
    let mounted = context.api.current;
    mounted.panel.querySelector('[data-action=prepare]').handlers.click();
    await new Promise(setImmediate);
    assert.equal(confirmations, 0);
    assert.deepEqual(prepareCalls, [{action: 'prepare', version: 0}]);
    assert.equal(mounted.data.version, 1);
    confirm = false;
    mounted.panel.querySelector('[data-action=prepare]').handlers.click();
    await new Promise(setImmediate);
    assert.equal(confirmations, 1); assert.equal(prepareCalls.length, 1, 'Cancel does not replace the composition');
    confirm = true;
    mounted.panel.querySelector('[data-action=prepare]').handlers.click();
    await new Promise(setImmediate);
    assert.equal(confirmations, 2); assert.deepEqual(prepareCalls[1], {action: 'prepare', version: 1});
    assert.equal(mounted.baseVersion, 2); assert.equal(mounted.draft.articles.length, 0);
    assert.equal(mounted.panel.querySelectorAll().find(element => element.dataset.action === 'approve').disabled, true);
    for (const url of ['javascript:alert(1)', 'data:text/html,x', 'https://user:pass@host/image', '//host/a\\b']) assert.equal(context.api.safeImage(url), null);
    assert.equal(context.api.safeImage('/content/images/a.jpg'), origin + '/content/images/a.jpg');
    assert(!read('epinews-print-v1.js').includes('innerHTML'));
    assert(!read('epinews-print-v1.js').includes('APP_TOKEN'));
    console.log('PASS: shipped native-DOM associations, first-safe defaults, thumbnails, metadata/text preservation, omissions/save/reload, study override, max-three main and nine-block bulk; existing PDF/conflict/suggestion/list controls');
}
(async () => { await checkBridge(); checkInstaller(); await checkEditor(); })().catch(error => { console.error(error); process.exitCode = 1; });
