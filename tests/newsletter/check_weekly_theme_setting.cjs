// Run in the Ghost image with a preserved theme as argv[2], optional target name as argv[3].
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const gscan = require(require.resolve('gscan', {paths: ['/var/lib/ghost/current']}));
const yaml = require('/var/lib/ghost/current/node_modules/js-yaml');
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'epinews-theme-setting-'));
const name = process.argv[3] || 'manfath-newsroom';
const theme = path.join(root, 'content/themes', name);
const manifest = path.join(theme, 'package.json');
const app = path.join(root, 'app.js');
const source = fs.readFileSync('/work/deployment/install-weekly-access-v1.cjs', 'utf8');
function mapped(file) {
    if (file === '/var/lib/ghost/current/core/server/web/parent/app.js') return app;
    if (file.startsWith('/var/lib/ghost/content/')) return path.join(root, file.slice('/var/lib/ghost/'.length));
    if (file.startsWith('/opt/weekly-')) return '/work/deployment/' + file.slice('/opt/'.length);
    return file;
}
function install() {
    vm.runInNewContext(source, {require(name) {
        if (name !== 'node:fs') return require(name);
        return Object.fromEntries(['existsSync', 'readFileSync', 'writeFileSync', 'copyFileSync', 'mkdirSync', 'rmSync'].map(method =>
            [method, (...args) => fs[method](...args.map((arg, index) => index === 0 || (method === 'copyFileSync' && index === 1) ? mapped(arg) : arg))]));
    }});
}
(async () => {
    fs.cpSync(process.argv[2], theme, {recursive: true});
    fs.writeFileSync(app, '  parentApp.use(mw.ghostLocals);');
    const expected = JSON.parse(fs.readFileSync(manifest, 'utf8'));
    expected.config.custom.feed_title = {type: 'text', default: 'Latest'};
    if (name === 'edition-epinews-ea97608') {
        expected.config.custom.publication_cover_style = {type: 'select', options: ['Fullscreen', 'Half screen'], default: 'Fullscreen'};
        fs.writeFileSync(path.join(theme, 'partials/cover.hbs'), '{{@custom.publication_cover_style}}');
    }
    fs.writeFileSync(manifest, JSON.stringify(expected));
    delete expected.config.custom.feed_title;
    if (name === 'edition-epinews-ea97608') delete expected.config.custom.publication_cover_style;
    install();
    assert.deepEqual(JSON.parse(fs.readFileSync(manifest, 'utf8')), expected);
    const routes = yaml.load(fs.readFileSync(path.join(root, 'content/settings/routes.yaml'), 'utf8'));
    assert.equal(routes.collections['/news/'].order, 'published_at desc, updated_at desc');
    if (name === 'edition-epinews-ea97608') assert.equal(fs.existsSync(path.join(theme, 'partials/cover.hbs')), false);
    const first = fs.readFileSync(manifest, 'utf8');
    const layout = fs.readFileSync(path.join(theme, 'default.hbs'), 'utf8');
    assert.equal(layout.split('{{> "weekly-citation-date-v1"}}').length, 2);
    assert.equal(fs.readFileSync(path.join(theme, 'partials/weekly-citation-date-v1.hbs'), 'utf8'),
        fs.readFileSync('/work/deployment/weekly-citation-date-v1.hbs', 'utf8'));
    install();
    assert.equal(fs.readFileSync(path.join(theme, 'default.hbs'), 'utf8'), layout, 'citation installation is idempotent');
    assert.equal(fs.readFileSync(manifest, 'utf8'), first, 'manifest update is idempotent');
    const result = await gscan.check(theme, {checkVersion: 'v6'});
    assert.deepEqual(result.results.fail, {}, 'Ghost theme validation must pass');
    console.log(`${name}: unused settings removed, other manifest values preserved, repeated install and Ghost 6 gscan passed`);
})().catch(err => {console.error(err); process.exitCode = 1;}).finally(() => fs.rmSync(root, {recursive: true, force: true}));
