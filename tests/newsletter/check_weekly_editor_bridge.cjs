// Offline: bun tests/newsletter/check_weekly_editor_bridge.cjs (no services or dependencies).
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const vm = require('node:vm');
const {createHash} = require('node:crypto');
const assets = path.resolve(__dirname, '../../deployment');
const read = name => fs.readFileSync(path.join(assets, name), 'utf8');
const clean = value => JSON.parse(JSON.stringify(value));
const installedAssets = ['epinews-weekly-v1.js', 'epinews-weekly-v1.css', 'weekly-article-order-v1.js'];
for (const name of ['weekly-editor-bridge-v1.cjs', 'install-weekly-editor-v1.cjs', 'epinews-weekly-v1.js', 'weekly-article-order-v1.js']) new vm.Script(read(name), {filename: name});
const id = 'a'.repeat(24), staff = 'b'.repeat(24), origin = 'https://seharadar.test';
const original = {eligible: true, ghost_post_id: id, title: 'النشرة الأسبوعية', updated_at: '2026-11-08T12:00:00.000Z', mode: 'automatic', convertible: true};
const jsonOptions = [], timeouts = [];
const express = {
    Router: () => ({layers: [], use(prefix, ...handlers) { assert.equal(prefix, '/ghost/epinews-weekly'); this.layers.push(...handlers); }}),
    json(options) {
        jsonOptions.push(options);
        return (req, res, next) => {
            if (req.method !== 'POST') return next();
            if (Buffer.byteLength(req.raw) > 2048) return next({status: 413});
            if (req.get('content-encoding') && req.get('content-encoding') !== 'identity') return next({status: 415});
            try { req.body = JSON.parse(req.raw); } catch { return next({status: 400}); }
            next();
        };
    }
};
const native = [];
const mod = {exports: {}};
vm.runInNewContext(read('weekly-editor-bridge-v1.cjs'), {module: mod, fetch: async () => { throw new Error('offline transport'); }, URL, Buffer, process,
    AbortSignal: {timeout(ms) { timeouts.push(ms); return AbortSignal.timeout(ms); }},
    require(name) {
        if (name.endsWith('/auth/session')) return {
            authenticate(req, res, next) { native.push('authenticate'); req.user = {id: staff}; next(); },
            sessionService: {isVerifiedSession: async () => { native.push('verified'); return true; }}
        };
        if (name.endsWith('/permissions')) return {canThis({user}) { assert.equal(user, staff); native.push('permission'); return {edit: {post: async post => assert.equal(post, id)}}; }};
        if (name.endsWith('/models')) return {Post: {findOne: async () => ({get: key => ({type: 'post', status: 'draft'})[key]})}};
        if (name.endsWith('/url-utils')) return {default: {getAdminUrl: () => origin, getSiteUrl: () => origin}};
        if (name.endsWith('/express')) return express;
        if (name === 'node:fs') return {readFileSync: file => read(path.basename(file))};
        if (name === 'node:crypto') return require(name);
        throw new Error(name);
    }});
assert.deepEqual(clean(jsonOptions[0]), {limit: '2kb', strict: true, inflate: false});
let loggedIn = true, verified = true, allowed = true, exists = true, type = 'post', status = 'draft';
let authError = false, verificationError = false, permissionError = false, modelError = false;
let token = 'server-only-secret', calls = [], value = original, upstreamStatus = 200, upstreamType = 'application/json', raw = null, throws = false, cancelled = 0;
const bridge = mod.exports.createBridge({
    authenticate(req, res, next) { if (loggedIn) req.user = {id: staff}; next(authError ? new Error('private auth diagnostic') : undefined); },
    verified: async () => { if (verificationError) throw new Error('private session diagnostic'); return verified; },
    origin: () => origin, token: () => token, version: 'fixture-version',
    Post: {findOne: async query => {
        assert.deepEqual(clean(query), {id, status: 'all'});
        if (modelError) throw new Error('private model diagnostic');
        return exists ? {get: key => ({type, status})[key]} : null;
    }},
    canEdit: async (user, post) => { assert.equal(user, staff); assert.equal(post, id); if (!allowed) throw {statusCode: 403}; if (permissionError) throw new Error('private permission diagnostic'); },
    request: async (url, options) => {
        calls.push({url, options});
        if (throws) throw new Error(`private upstream ${token}`);
        return {ok: upstreamStatus >= 200 && upstreamStatus < 300, status: upstreamStatus,
            body: {cancel: async () => { cancelled++; }}, headers: new Headers({'Content-Type': upstreamType}),
            json: async () => raw === null ? value : JSON.parse(raw)};
    }
});
async function check(code, {method = 'GET', body, headers = {}, target = `/${id}/state/`, query = {}} = {}, router = bridge) {
    const h = Object.fromEntries(Object.entries(headers).map(([key, value]) => [key.toLowerCase(), value]));
    const req = {path: target, method, query, raw: body === undefined ? '' : typeof body === 'string' ? body : JSON.stringify(body), get: name => h[name.toLowerCase()]};
    const res = {headers: {}, statusCode: 200, done: false,
        set(key, value) { this.headers[key.toLowerCase()] = value; return this; },
        type(value) { this.headers['content-type'] = value; return this; },
        status(code) { this.statusCode = code; return this; },
        sendStatus(code) { this.statusCode = code; this.body = String(code); this.done = true; return this; },
        json(value) { this.body = clean(value); this.done = true; return this; },
        send(value) { this.body = value; this.done = true; return this; }};
    async function run(index, error) {
        if (res.done || index >= router.layers.length) return;
        const handler = router.layers[index];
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
    assert.equal(res.headers['x-robots-tag'], 'noindex, nofollow');
    assert(!JSON.stringify(res.body).includes(token || 'NO_SECRET'));
    assert(!JSON.stringify(res.body).includes('private '));
    return res;
}
const action = {action: 'takeover', updated_at: original.updated_at};
const post = body => ({target: `/${id}/`, method: 'POST', headers: {Origin: origin, 'Content-Type': 'application/json'}, body});
async function checkBridge() {
    // Exercise the actual default Ghost adapters without ever reaching a real backend.
    const defaultRead = mod.exports.layers.at(-2);
    const req = {path: `/${id}/state`, method: 'GET'};
    let defaultStatus;
    await defaultRead(req, {status(code) { defaultStatus = code; return this; }, json() {} });
    assert.deepEqual(native, ['authenticate', 'verified', 'permission']);
    assert.equal(defaultStatus, 503, 'Default adapter reaches missing-token/transport boundary only after native authorization');
    assert.deepEqual((await check(200)).body, original);
    let call = calls.at(-1);
    assert.equal(call.url, `http://backend:8000/api/ghost/posts/${id}/weekly-editor`);
    assert.equal(call.options.method, 'GET'); assert.equal(call.options.body, undefined);
    assert.equal(call.options.headers.Authorization, `Bearer ${token}`);
    assert.equal(call.options.redirect, 'error'); assert(call.options.signal instanceof AbortSignal); assert.equal(timeouts.at(-1), 10000);
    const html = await check(200, {target: `/${id}/`});
    assert.equal(html.headers['content-type'], 'html');
    assert.match(html.body, /lang="ar" dir="rtl"/);
    assert.match(html.body, /data-takeover disabled/);
    assert.match(html.body, new RegExp(`data-weekly-id="${id}"`));
    assert.match(html.body, /epinews-weekly-v1\.js\?v=fixture-version/);
    assert(calls.every(item => item.options.method === 'GET' && item.options.body === undefined), 'HTML and state reads never write');
    await check(200, post(action));
    call = calls.at(-1); assert.deepEqual(JSON.parse(call.options.body), action);
    assert.equal(call.options.method, 'POST'); assert.equal(call.options.headers['Content-Type'], 'application/json'); assert.equal(timeouts.at(-1), 45000);
    for (const mode of ['automatic', 'manual', 'uncertain']) {
        value = {...original, mode, convertible: false, secret: token};
        assert.deepEqual((await check(200)).body, {...original, mode, convertible: false});
    }
    value = {...original, title: '<img src=x onerror=alert(1)>'};
    assert.equal((await check(200)).body.title, value.title);
    assert(!(await check(200, {target: `/${id}`})).body.includes(value.title), 'Backend title never interpolated into HTML');
    for (const invalid of [null, [], {}, {...original, eligible: false}, {...original, ghost_post_id: staff},
        {...original, title: null}, {...original, title: 'x'.repeat(2001)}, {...original, updated_at: 1},
        {...original, updated_at: 'x'.repeat(101)}, {...original, mode: 'published'}, {...original, convertible: 'true'}]) {
        value = invalid; await check(503); await check(503, {target: `/${id}/`});
    }
    value = original;
    const count = calls.length;
    for (const [options, code] of [
        [{target: '/invalid'}, 404], [{target: `/${id}/other`}, 404], [{target: `/${id}/state/extra`}, 404],
        [{target: `/${id.toUpperCase()}`}, 404], [{query: {token: 'spoof'}}, 404],
        [{method: 'HEAD'}, 405], [{method: 'PUT'}, 405], [{...post(action), target: `/${id}/state/`}, 405],
        [{headers: {'Content-Length': '1'}}, 422], [{headers: {'Transfer-Encoding': 'chunked'}}, 422],
        [{...post(action), headers: {'Content-Type': 'application/json'}}, 403],
        [{...post(action), headers: {Origin: 'https://foreign.test', 'Content-Type': 'application/json'}}, 403],
        [{...post(action), headers: {Origin: origin, 'Content-Type': 'text/plain'}}, 415],
        [{...post(action), headers: {Origin: origin, 'Content-Type': 'application/json; charset=latin1'}}, 415],
        [{...post(action), headers: {...post(action).headers, 'Content-Encoding': 'gzip'}}, 415],
        [post('{'), 400], [post('x'.repeat(2049)), 413]
    ]) await check(code, options);
    for (const body of [{}, [], null, {action: 'takeover'}, {action: 'save', updated_at: original.updated_at},
        {...action, updated_at: ''}, {...action, updated_at: 12}, {...action, updated_at: 'x'.repeat(101)}, {...action, ghost_staff_id: staff}]) await check(422, post(body));
    assert.equal(calls.length, count, 'Rejected request shapes never reach backend');
    for (const flag of ['login', 'verified', 'authError', 'verificationError', 'allowed', 'permissionError', 'modelError', 'exists', 'type', 'status', 'token']) {
        const before = calls.length;
        if (flag === 'login') loggedIn = false;
        if (flag === 'verified') verified = false;
        if (flag === 'authError') authError = true;
        if (flag === 'verificationError') verificationError = true;
        if (flag === 'allowed') allowed = false;
        if (flag === 'permissionError') permissionError = true;
        if (flag === 'modelError') modelError = true;
        if (flag === 'exists') exists = false;
        if (flag === 'type') type = 'page';
        if (flag === 'status') status = 'published';
        if (flag === 'token') token = '';
        const code = ['login', 'verified', 'authError', 'verificationError'].includes(flag) ? 401 : flag === 'allowed' ? 403 : ['exists', 'type', 'status'].includes(flag) ? 404 : 503;
        await check(code); await check(code, post(action)); await check(code, {target: `/${id}/`});
        assert.equal(calls.length, before, `${flag} prevents backend calls`);
        loggedIn = verified = allowed = exists = true; authError = verificationError = permissionError = modelError = false; type = 'post'; status = 'draft'; token = 'server-only-secret';
    }
    status = 'scheduled'; await check(404); status = 'draft';
    for (const [upstream, expected, error] of [[403, 403, 'edit_denied'], [404, 404, 'not_found'], [409, 409, 'version_conflict'], [422, 422, 'invalid_request'], [401, 503, 'unavailable'], [500, 503, 'unavailable']]) {
        upstreamStatus = upstream; raw = `private upstream ${token}`;
        assert.deepEqual((await check(expected, post(action))).body, {error});
    }
    assert.equal(cancelled, 6);
    upstreamStatus = 200; raw = null;
    throws = true; await check(503); throws = false;
    upstreamType = 'text/html'; await check(503); upstreamType = 'application/json';
    raw = '{'; await check(503); raw = null;
    await check(200, {...post(action), headers: {Origin: origin, 'Content-Type': 'Application/JSON; charset=utf-8'}});
    console.log('PASS: weekly bridge native adapters, session/edit boundaries, validation, read-only HTML, exact forwarding, state allowlist and redacted errors');
}
function checkInstaller() {
    const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'epinews-weekly-check-'));
    const install = require(path.join(assets, 'install-weekly-editor-v1.cjs'));
    try {
        const assetDir = path.join(temp, 'core/built/admin/assets');
        fs.mkdirSync(assetDir, {recursive: true}); fs.mkdirSync(path.join(temp, 'core/server/web/parent'), {recursive: true});
        const htmlPath = path.join(temp, 'core/built/admin/index.html'), appPath = path.join(temp, 'core/server/web/parent/app.js'), packagePath = path.join(temp, 'package.json');
        const otherHtml = '<script src="./assets/epinews-feedback-v1.js?v=0123456789ab"></script>\n<link href="./assets/epinews-print-v1.css?v=abcdef012345">';
        const otherApp = "  parentApp.use(require('/opt/feedback-bridge-v1.cjs'));\n  parentApp.use(require('/opt/print-bridge-v1.cjs'));";
        fs.writeFileSync(packagePath, '{"version":"6.67.0"}'); fs.writeFileSync(htmlPath, `<head>\n${otherHtml}\n  </head>`);
        fs.writeFileSync(appPath, `  parentApp.use(mw.ghostLocals);\n${otherApp}`);
        for (const name of ['epinews-feedback-v1.js', 'epinews-print-v1.css', 'vendor.js']) fs.writeFileSync(path.join(assetDir, name), `original ${name}`);
        install(temp, assets);
        const html = fs.readFileSync(htmlPath, 'utf8'), app = fs.readFileSync(appPath, 'utf8');
        const versions = [...html.matchAll(/(?:epinews-weekly-v1\.(?:js|css)|weekly-article-order-v1\.js)\?v=([a-f0-9]{12})/g)].map(match => match[1]);
        const digest = createHash('sha256'); for (const name of installedAssets) digest.update(read(name));
        const hash = digest.digest('hex').slice(0, 12);
        assert.deepEqual(versions, [hash, hash, hash]); assert(html.includes(otherHtml)); assert(app.includes(otherApp));
        assert.equal(app.split("require('/opt/weekly-editor-bridge-v1.cjs')").length, 2);
        install(temp, assets); assert.equal(fs.readFileSync(htmlPath, 'utf8'), html); assert.equal(fs.readFileSync(appPath, 'utf8'), app);
        fs.writeFileSync(htmlPath, html.replace(/((?:epinews-weekly-v1\.(?:js|css)|weekly-article-order-v1\.js))\?v=[a-f0-9]{12}/g, '$1'));
        install(temp, assets); assert.equal(fs.readFileSync(htmlPath, 'utf8'), html, 'Legacy unversioned references refresh');
        const changed = path.join(temp, 'changed'); fs.mkdirSync(changed);
        for (const name of installedAssets) fs.writeFileSync(path.join(changed, name), read(name));
        for (const name of installedAssets) {
            fs.appendFileSync(path.join(changed, name), '\n');
            const before = fs.readFileSync(htmlPath, 'utf8'); install(temp, changed);
            const updated = fs.readFileSync(htmlPath, 'utf8'); assert.notEqual(updated, before, `${name} content refreshes hash`);
            assert(updated.includes(otherHtml)); install(temp, changed); assert.equal(fs.readFileSync(htmlPath, 'utf8'), updated);
        }
        for (const name of ['epinews-feedback-v1.js', 'epinews-print-v1.css', 'vendor.js']) assert.equal(fs.readFileSync(path.join(assetDir, name), 'utf8'), `original ${name}`);
        for (const name of installedAssets) assert.equal(fs.readFileSync(path.join(assetDir, name), 'utf8'), read(name) + '\n');
        fs.writeFileSync(packagePath, '{"version":"6.68.0"}'); assert.throws(() => install(temp, assets), /6.67.0/); fs.writeFileSync(packagePath, '{"version":"6.67.0"}');
        for (const broken of ['<head></head>', html + '\n  </head>', html + html, '<head>epinews-weekly-v1\n  </head>']) {
            fs.writeFileSync(htmlPath, broken); assert.throws(() => install(temp, assets), /anchor/);
        }
        fs.writeFileSync(htmlPath, html);
        for (const broken of [app + '\n  parentApp.use(mw.ghostLocals);', app + "\n  parentApp.use(require('/opt/weekly-editor-bridge-v1.cjs'));", otherApp]) {
            fs.writeFileSync(appPath, broken); assert.throws(() => install(temp, assets), /anchor/);
        }
        console.log('PASS: installer Ghost pin, anchor rejection, hashes for JS/CSS, legacy refresh, idempotence and untouched existing assets');
    } finally { fs.rmSync(temp, {recursive: true}); }
}
function element() { return {handlers: {}, hidden: false, disabled: false, checked: false, setAttribute(key, value) { this[key] = value; }, addEventListener(type, handler) { this.handlers[type] = handler; }}; }
const flush = () => new Promise(setImmediate);
async function checkBrowser() {
    const fields = Object.fromEntries(['status', 'takeover', 'refresh', 'confirm', 'open', 'title'].map(key => [key, element()]));
    const label = element(); fields.confirm.closest = () => label; fields.open.href = `${origin}/ghost/#/editor/post/${id}`;
    const start = {...element(), dataset: {weeklyId: id}, querySelector: selector => fields[selector.slice(6, -1)]};
    const requests = [], assigned = [];
    let result = original, responseStatus = 200;
    const context = {document: {querySelector: () => start}, location: {assign: url => assigned.push(url)}, AbortSignal,
        fetch: async (url, options) => { requests.push({url, options}); return new Response(JSON.stringify(result), {status: responseStatus}); }};
    vm.runInNewContext(read('epinews-weekly-v1.js'), context); await flush();
    assert.equal(requests.length, 1); assert.equal(requests[0].url, `/ghost/epinews-weekly/${id}/state/`); assert.equal(requests[0].options.method, undefined);
    assert.equal(requests[0].options.credentials, 'same-origin'); assert.equal(requests[0].options.cache, 'no-store');
    assert.equal(fields.takeover.disabled, true); fields.takeover.handlers.click(); await flush(); assert.equal(requests.length, 1);
    fields.confirm.checked = true; fields.confirm.handlers.change(); assert.equal(fields.takeover.disabled, false);
    result = {...original, mode: 'manual'}; fields.takeover.handlers.click(); await flush();
    assert.deepEqual(JSON.parse(requests.at(-1).options.body), action); assert.equal(requests.at(-1).options.method, 'POST');
    assert.deepEqual(assigned, [fields.open.href]); assert.equal(fields.open.hidden, false); assert.equal(fields.takeover.hidden, true);
    result = {...original, title: '<img onerror=alert(1)>'}; fields.refresh.handlers.click(); await flush(); assert.equal(fields.title.textContent, result.title);
    responseStatus = 409; fields.takeover.handlers.click(); await flush(); assert.match(fields.status.textContent, /تغيّرت المسودة/); assert.equal(fields.status.role, 'alert'); assert.equal(fields.takeover.disabled, true);
    const count = requests.length; fields.takeover.handlers.click(); await flush(); assert.equal(requests.length, count, 'Failed takeover cannot automatically retry');
    responseStatus = 200; result = {...original, mode: 'uncertain'}; fields.refresh.handlers.click(); await flush(); assert.equal(fields.takeover.disabled, true); assert.equal(assigned.length, 1);
    result = {...original, convertible: false}; fields.refresh.handlers.click(); await flush(); assert.equal(fields.takeover.disabled, true);
    responseStatus = 401; fields.refresh.handlers.click(); await flush(); assert.match(fields.status.textContent, /انتهت جلسة/);
    const rows = [], listRequests = [], listeners = {};
    const row = (postId, draft = true) => ({dataset: {testPostId: postId}, isConnected: true, links: [],
        querySelector(selector) {
            if (selector.includes('gh-post-list-cta')) return {closest: () => ({before: link => this.links.push(link)})};
            if (selector.includes('gh-content-entry-status')) return draft ? {} : null;
            return this.links[0] || null;
        }});
    rows.push(row(id), row(staff, false), row('invalid'));
    let eligible = true, listStatus = 200;
    const listContext = {location: {hash: '#/posts/'}, AbortSignal, queueMicrotask,
        document: {body: {}, querySelector: () => null, querySelectorAll: () => rows, createElement: () => element()},
        window: {addEventListener: (name, handler) => { listeners[name] = handler; }}, MutationObserver: class { observe() {} },
        fetch: async (url, options) => { listRequests.push({url, options}); return new Response(JSON.stringify({...original, eligible}), {status: listStatus}); }};
    vm.runInNewContext(read('epinews-weekly-v1.js'), listContext); await flush();
    assert.equal(listRequests.length, 1); assert.equal(rows[0].links.length, 1); assert.equal(rows[0].links[0].href, `/ghost/epinews-weekly/${id}/`);
    assert.equal(rows[0].links[0].textContent, 'تحرير النشرة'); assert.equal(listRequests[0].options.method, undefined);
    let stopped = false; rows[0].links[0].handlers.click({stopPropagation() { stopped = true; }}); assert(stopped);
    listeners.focus(); await flush(); assert.equal(rows[0].links.length, 1, 'No duplicate link');
    rows.push(row(id)); eligible = false; listeners.focus(); await flush(); assert.equal(rows.at(-1).links.length, 0);
    eligible = true;
    for (const code of [503, 401]) {
        const recovering = row(id); rows.push(recovering); listStatus = code;
        const before = listRequests.length;
        listeners.focus(); await flush();
        assert.equal(listRequests.length, before + 1); assert.equal(recovering.links.length, 0);
        listStatus = 200; listeners.focus(); await flush();
        assert.equal(listRequests.length, before + 2, `${code} permits recovery on focus`);
        assert.equal(recovering.links.length, 1);
        assert.equal(recovering.links[0].href, `/ghost/epinews-weekly/${id}/`);
        listeners.focus(); await flush(); listeners.focus(); await flush();
        assert.equal(listRequests.length, before + 2, 'Recovered rows stay cached');
        assert.equal(recovering.links.length, 1, 'Repeated focus never duplicates recovered links');
    }
    for (const code of [404, 403]) {
        const unavailable = row(id); rows.push(unavailable); listStatus = code;
        const before = listRequests.length;
        listeners.focus(); await flush(); assert.equal(listRequests.length, before + 1);
        listStatus = 200; listeners.focus(); await flush(); listeners.focus(); await flush();
        assert.equal(listRequests.length, before + 1, `${code} stays cached without focus retries`);
        assert.equal(unavailable.links.length, 0);
    }
    listContext.location.hash = `#/editor/post/${id}`; rows.push(row(id)); listeners.hashchange(); await flush(); assert.equal(rows.at(-1).links.length, 0, 'No parallel editor injection');
    assert(!read('epinews-weekly-v1.js').includes('innerHTML')); assert(!read('epinews-weekly-v1.js').includes('APP_TOKEN'));
    assert.match(read('epinews-weekly-v1.css'), /\.epinews-weekly-order\s+\[hidden\]\s*\{\s*display:\s*none\s*!important\s*;/, 'Hidden order controls override Ghost button display');
    console.log('PASS: shipped confirmation/list JS: read-only entry, explicit takeover, recovery states, eligible draft links, 401/503 focus recovery without duplicates, cached 403/404 and hidden-control CSS override');
}
(async () => { await checkBridge(); checkInstaller(); await checkBrowser(); })().catch(error => { console.error(error); process.exitCode = 1; });
