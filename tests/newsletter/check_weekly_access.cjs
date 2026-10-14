// Run in the built Ghost image: node /checks/check_weekly_access.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const moduleMock = {exports: {}};
const source = fs.readFileSync('/opt/weekly-access-v1.cjs', 'utf8');
vm.runInNewContext(source, {module: moduleMock, require(name) {
    if (name.endsWith('server/models')) return {Post: {}};
    if (name.endsWith('auth/session')) return {sessionService: {}};
    if (name.endsWith('on-headers')) return (res, callback) => {res.onHeaders = callback;};
    if (name === 'node:fs') return {readFileSync: () => '<html>workspace</html>'};
    return require(name);
}});
const {createAccess} = moduleMock.exports;
let post = null;
let active = false;
let verified = false;
let fail = false;
let queries = 0;
const Post = {
    async findOne(criteria) {queries++; if (fail) throw new Error(); return post && post.status === criteria.status ? {
        get: key => post[key], related: () => ({models: post.tags.map(tag => ({get: key => tag[key]}))})
    } : null;},
    async findPage(options) {
        assert.equal(options.filter, 'status:published+type:post+tag:-weekly-newsletter');
        assert.equal(options.limit, 50);
        return {data: [{id: 'id', get: key => ({slug: 'article', title: 'Actual title'})[key]}], meta: {pagination: {next: 2}}};
    }
};
const access = createAccess({Post, authenticate(req, res, next) {if (active) req.user = {}; next();},
    verified: async () => verified, workspace: 'workspace'});
async function request(route, method = 'GET', query = {}) {
    const req = {path: route, url: route, method, query};
    const res = {code: 200, headers: {}, set(k, v) {this.headers[k] = v; return this;},
        setHeader(k, v) {this.headers[k] = v;}, status(code) {this.code = code; return this;},
        sendStatus(code) {this.code = code;}, send(body) {this.body = body;},
        type() {return this;}, json(body) {this.body = body;}, redirect(code, target) {this.code = code; this.target = target;}};
    await access(req, res, () => {res.next = true;});
    if (res.onHeaders) {res.set('Cache-Control', 'public'); res.onHeaders.call(res); assert.equal(res.headers['Cache-Control'], 'private, no-store');}
    return {req, res};
}
(async () => {
    for (const route of ['/rss/', '/sitemap.xml', '/sitemap-posts.xml', '/llms.txt', '/llms-full.txt', '/p/token/', '/article/amp/', '/tag/health/', '/author/editor/', '/page/2/', '/members/api/site/', '/r/short/', '/article/edit/', '/article/?preview=1', '/%2e%2e/article/', '/article%252f/', '/%zz/']) {
        assert.equal((await request(route)).res.code, 404, route);
    }
    for (const route of ['/ghost/api/content/posts/', '/GHOST/API/v5/CONTENT/posts/', '/ghost/api/canary/content/posts/']) assert.equal((await request(route)).res.code, 404);
    for (const route of ['/ghost/', '/ghost/api/admin/posts/', '/assets/built/screen.css', '/content/images/logo.png', '/content/media/video.mp4']) assert((await request(route)).res.next, route);
    for (const route of ['/ghost/staff-weekly/', '/ghost/staff-data/', '/ghost/staff-preview/article/']) {
        assert.equal((await request(route)).res.code, 401);
        active = true; verified = false;
        assert.equal((await request(route)).res.code, 401, 'unverified session');
        active = false; verified = true;
        assert.equal((await request(route)).res.code, 401, 'inactive/missing user');
        verified = false;
    }
    post = {status: 'published', tags: []};
    assert((await request('/article/')).res.next, 'published news is public');
    post.tags = [{slug: 'weekly-newsletter', visibility: 'internal'}];
    assert((await request('/article/')).res.next, 'internal tags do not control publication');
    post.tags[0].visibility = 'public';
    assert((await request('/article/')).res.next);
    assert.equal((await request('/rss/')).res.code, 404, 'native feeds stay blocked even with a same-slug tagged record');
    post.status = 'draft';
    assert.equal((await request('/article/')).res.code, 404, 'unpublish revokes access immediately');
    post.status = 'scheduled';
    assert.equal((await request('/weekly-newsletter-2026-40/')).res.code, 404, 'path is not authority');
    post.status = 'published'; post.tags = [];
    assert((await request('/article/')).res.next, 'public news does not require a weekly tag');
    fail = true;
    assert.equal((await request('/article/')).res.code, 503, 'classification fails closed');
    fail = false; active = true; verified = true;
    assert.equal((await request('/ghost/staff-weekly/')).res.body, 'workspace');
    assert.equal((await request('/ghost/staff-data/', 'GET', {page: '0'})).res.code, 400);
    assert.equal((await request('/ghost/staff-data/')).res.body.pagination.next, 2);
    assert.equal((await request('/ghost/staff-preview/article/')).req.url, '/article/');
    assert.equal((await request('/ghost/staff-weekly/', 'POST')).res.code, 405);
    assert((await request('/')).res.next);
    assert((await request('/news/')).res.next);
    assert((await request('/news/page/2/')).res.next);
    for (const route of ['/news/page/0/', '/news/page/-1/', '/news/page/1.5/', '/news/rss/']) assert.equal((await request(route)).res.code, 404, route);
    assert((await request('/tag/weekly-newsletter/page/2/')).res.next);
    assert.equal((await request('/weekly-newsletter/')).res.target, '/');
    assert(queries > 5);
    console.log('Weekly route boundary: public classification, revocation, native session gating, bypass routes, pagination and final no-store passed');
})().catch(err => {console.error(err); process.exitCode = 1;});
