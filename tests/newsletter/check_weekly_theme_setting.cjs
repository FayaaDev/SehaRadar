// Run in the Ghost image with a read-only preserved theme supplied as argv[2].
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const vm = require('node:vm');
const gscan = require(require.resolve('gscan', {paths: ['/var/lib/ghost/current']}));
const root = fs.mkdtempSync(path.join(os.tmpdir(), 'epinews-theme-setting-'));
const theme = path.join(root, 'content/themes/manfath-newsroom');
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
        return Object.fromEntries(['existsSync', 'readFileSync', 'writeFileSync', 'copyFileSync', 'mkdirSync'].map(method =>
            [method, (...args) => fs[method](...args.map((arg, index) => index === 0 || (method === 'copyFileSync' && index === 1) ? mapped(arg) : arg))]));
    }});
}
(async () => {
    fs.cpSync(process.argv[2], theme, {recursive: true});
    fs.writeFileSync(app, '  parentApp.use(mw.ghostLocals);');
    const expected = JSON.parse(fs.readFileSync(manifest, 'utf8'));
    delete expected.config.custom.feed_title;
    install();
    assert.deepEqual(JSON.parse(fs.readFileSync(manifest, 'utf8')), expected);
    const first = fs.readFileSync(manifest, 'utf8');
    install();
    assert.equal(fs.readFileSync(manifest, 'utf8'), first, 'manifest update is idempotent');
    const result = await gscan.check(theme, {checkVersion: 'v6'});
    assert.deepEqual(result.results.fail, {}, 'Ghost theme validation must pass');
    console.log('Weekly theme setting: obsolete feed_title removed, other manifest values preserved, repeated install and Ghost 6 gscan passed');
})().catch(err => {console.error(err); process.exitCode = 1;}).finally(() => fs.rmSync(root, {recursive: true, force: true}));
