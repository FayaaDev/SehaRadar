// Run in the built Ghost image: node /checks/check_legacy_branding.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const theme = fs.mkdtempSync(path.join(os.tmpdir(), 'epiweeks-branding-'));
try {
    fs.mkdirSync(path.join(theme, 'partials'));
    fs.mkdirSync(path.join(theme, 'assets/images'), {recursive: true});
    const original = 'Keep editor layout\nأحد منتجات منفذ\n                <a class="manfath-foot-tiktok" href="https://www.tiktok.com/@manfathtech" target="_blank" rel="noopener noreferrer" aria-label="تيك توك — منفذ">{{> "icons/tiktok"}}</a>';
    fs.writeFileSync(path.join(theme, 'default.hbs'), original);
    for (const name of ['manfath-image', 'manfath-logo']) {
        fs.writeFileSync(path.join(theme, `partials/${name}.hbs`), '{{asset "images/manfath-logo.png"}}');
    }
    const run = () => spawnSync(process.execPath, ['/opt/legacy-branding-v1.cjs', theme], {encoding: 'utf8'});
    assert.equal(run().status, 0);
    const first = fs.readFileSync(path.join(theme, 'default.hbs'), 'utf8');
    assert(first.includes('Keep editor layout') && first.includes('EpiWeeks ©'));
    assert(!first.includes('manfathtech') && !first.includes('أحد منتجات منفذ'));
    for (const name of ['manfath-image', 'manfath-logo']) {
        assert.equal(fs.readFileSync(path.join(theme, `partials/${name}.hbs`), 'utf8'), '{{asset "images/manfath-logo.png"}}');
    }
    assert(!fs.existsSync(path.join(theme, 'assets/images/epiweeks-logo.png')));
    assert.equal(run().status, 0);
    assert.equal(fs.readFileSync(path.join(theme, 'default.hbs'), 'utf8'), first);
    const conflicting = original.replace('أحد منتجات منفذ', 'Unknown editor modification');
    fs.writeFileSync(path.join(theme, 'default.hbs'), conflicting);
    assert.notEqual(run().status, 0);
    assert.equal(fs.readFileSync(path.join(theme, 'default.hbs'), 'utf8'), conflicting);
    console.log('Legacy branding: replacement, idempotency and conflict protection passed');
} finally {
    fs.rmSync(theme, {recursive: true, force: true});
}
