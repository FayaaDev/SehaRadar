// docker run --rm --entrypoint node -v "$PWD/tests/newsletter:/checks:ro" epinews-smoke-ghost:local /checks/check_feedback_bridge.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const express = require('/var/lib/ghost/current/node_modules/express');
const mod = {exports: {}};
vm.runInNewContext(fs.readFileSync('/opt/feedback-bridge-v1.cjs', 'utf8'), {module: mod, fetch, URL, AbortSignal,
    require(name) {
        if (name.endsWith('/auth/session')) return {sessionService: {}};
        if (name.endsWith('/permissions')) return {};
        if (name.endsWith('/models')) return {};
        if (name.endsWith('/url-utils')) return {default: {}};
        return require(name);
    }});
const id = 'a'.repeat(24), staff = 'b'.repeat(24), origin = 'http://localhost:19080';
let loggedIn = true, verified = true, allowed = true, managed = true, status = 'draft', type = 'post', calls = [], token = 'server-only-secret';
const app = express();
app.use(mod.exports.createBridge({authenticate(req, res, next) {if (loggedIn) req.user = {id: staff}; next();},
    verified: async () => verified, origin: () => origin, token: () => token,
    Post: {findOne: async () => ({get: key => ({status, type})[key]})},
    canEdit: async (user, post) => {assert.equal(user, staff); assert.equal(post, id); if (!allowed) throw {statusCode: 403};},
    request: async (url, options) => {calls.push({url, options}); return {ok: managed, status: managed ? 200 : 404,
        json: async () => ({label: 'like', event_id: 42, secret: 'must-not-forward'})};}}));
(async () => {
    const server = app.listen(0, '127.0.0.1');
    await new Promise(resolve => server.once('listening', resolve));
    const url = `http://127.0.0.1:${server.address().port}/ghost/epinews-feedback/${id}/`;
    const post = {method: 'POST', headers: {Origin: origin, 'Content-Type': 'application/json'}, body: '{"label":"like"}'};
    async function check(code, options = {}, target = url) {
        const r = await fetch(target, options); assert.equal(r.status, code);
        assert.equal(r.headers.get('cache-control'), 'private, no-store'); return r;
    }
    try {
        const r = await check(200, post); assert.deepEqual(await r.json(), {label: 'like', event_id: 42});
        assert.deepEqual(JSON.parse(calls[0].options.body), {label: 'like', ghost_staff_id: staff});
        assert.equal(calls[0].options.headers.Authorization, 'Bearer server-only-secret');
        const eligibility = url + 'eligibility/';
        assert.deepEqual(await (await check(200, {}, eligibility)).json(), {eligible: true});
        assert.equal(calls[1].options.method, 'GET');
        assert.equal(calls[1].options.body, undefined);
        await check(405, post, eligibility);
        await check(404, {}, eligibility + 'extra');
        await check(405, {method: 'PUT'}); await check(405, {method: 'HEAD'});
        const bodyCode = await new Promise((resolve, reject) => {
            const req = require('node:http').request(url, {method: 'GET', headers: {'Content-Length': '3'}}, res => {
                res.resume(); resolve(res.statusCode);
            });
            req.on('error', reject); req.end('abc');
        });
        assert.equal(bodyCode, 400, 'GET payloads rejected');
        await check(403, {...post, headers: {'Content-Type': 'application/json'}});
        await check(403, {...post, headers: {...post.headers, Origin: 'https://foreign.test'}});
        await check(415, {...post, headers: {...post.headers, 'Content-Type': 'text/plain'}});
        for (const body of ['{}', '[]', '{', '{"label":true}', '{"label":"unknown"}', '{"label":"like","ghost_staff_id":"spoof"}']) await check(400, {...post, body});
        await check(413, {...post, body: JSON.stringify({label: 'x'.repeat(200)})});
        await check(404, {}, url + '?story_id=1');
        loggedIn = false; await check(401); await check(401, {}, eligibility); loggedIn = true;
        verified = false; await check(401); await check(401, {}, eligibility); verified = true;
        allowed = false; await check(403); await check(403, {}, eligibility); allowed = true;
        managed = false; await check(404); await check(404, {}, eligibility); managed = true;
        status = 'published'; await check(404); status = 'scheduled'; await check(404); status = 'draft';
        type = 'page'; await check(404); await check(404, {}, eligibility); type = 'post';
        token = ''; await check(503);
        assert.equal(calls.length, 4, 'Only managed-resolution requests forwarded');
        console.log('PASS: feedback bridge methods, origin, JSON limit/exact payload, session, authorization, eligibility, attribution and response minimization');
    } finally {server.close();}
    const root = fs.mkdtempSync('/tmp/feedback-install-');
    try {
        fs.mkdirSync(root + '/core/built/admin/assets', {recursive: true});
        fs.mkdirSync(root + '/core/server/web/parent', {recursive: true});
        fs.writeFileSync(root + '/package.json', '{"version":"6.67.0"}');
        fs.writeFileSync(root + '/core/built/admin/index.html', '<head>\n  </head>');
        fs.writeFileSync(root + '/core/server/web/parent/app.js', '  parentApp.use(mw.ghostLocals);');
        const install = require('/opt/install-feedback-v1.cjs');
        install(root); const html = fs.readFileSync(root + '/core/built/admin/index.html', 'utf8');
        const versions = [...html.matchAll(/epinews-feedback-v1\.(?:css|js)\?v=([a-f0-9]{12})/g)].map(match => match[1]);
        assert.equal(versions.length, 2); assert.equal(new Set(versions).size, 1);
        install(root); assert.equal(fs.readFileSync(root + '/core/built/admin/index.html', 'utf8'), html);
        fs.writeFileSync(root + '/core/built/admin/index.html', html.replace(/\?v=[a-f0-9]{12}/g, ''));
        install(root); assert.equal(fs.readFileSync(root + '/core/built/admin/index.html', 'utf8'), html, 'Legacy references must migrate');
        const assets = root + '/fixture-assets'; fs.mkdirSync(assets);
        for (const ext of ['js', 'css']) fs.copyFileSync(`/opt/epinews-feedback-v1.${ext}`, `${assets}/epinews-feedback-v1.${ext}`);
        fs.appendFileSync(assets + '/epinews-feedback-v1.js', '\n');
        install(root, assets);
        const updated = fs.readFileSync(root + '/core/built/admin/index.html', 'utf8');
        assert.notEqual(updated, html, 'Changed assets must invalidate immutable browser cache');
        install(root, assets); assert.equal(fs.readFileSync(root + '/core/built/admin/index.html', 'utf8'), updated);
        fs.writeFileSync(root + '/package.json', '{"version":"6.68.0"}'); assert.throws(() => install(root), /6.67.0/);
        fs.writeFileSync(root + '/package.json', '{"version":"6.67.0"}');
        fs.writeFileSync(root + '/core/built/admin/index.html', '<head></head>'); assert.throws(() => install(root), /anchor/);
        console.log('PASS: feedback versioned assets, legacy migration, update/idempotence and incompatible version/anchor fail closed');
    } finally {fs.rmSync(root, {recursive: true});}
})().catch(err => {console.error(err); process.exitCode = 1;});
