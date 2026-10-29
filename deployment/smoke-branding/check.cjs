'use strict';

// Run against a disposable copy of the pinned Edition theme; never writes to the input.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const install = require('./install.cjs');

const [theme, kit] = process.argv.slice(2);
assert(theme && kit, 'Usage: node check.cjs THEME_DIR BRAND_ASSETS_DIR');
const temporary = fs.mkdtempSync(path.join(os.tmpdir(), 'smoke-branding-'));
function snapshot(dir, prefix = '') {
    return Object.fromEntries(fs.readdirSync(dir, {withFileTypes: true}).flatMap(entry => {
        const name = path.join(prefix, entry.name);
        return entry.isDirectory() ? Object.entries(snapshot(path.join(dir, entry.name), name)) :
            [[name, fs.readFileSync(path.join(dir, entry.name)).toString('base64')]];
    }));
}
try {
    const copy = path.join(temporary, 'theme');
    fs.cpSync(theme, copy, {recursive: true});
    const before = snapshot(copy);
    assert.throws(() => install(copy, path.join(temporary, 'missing-kit')), /ENOENT/);
    assert.deepEqual(snapshot(copy), before, 'Missing inputs must not write any files');
    const root = path.join(copy, 'default.hbs');
    const original = fs.readFileSync(root, 'utf8');
    const footerAnchor = original.includes('smoke-branding-footer') ? 'smoke-branding-footer' : 'class="gh-copyright"';
    for (const anchor of ['css/newsroom-rtl.css', 'class="gh-head-logo"', footerAnchor]) {
        fs.writeFileSync(root, original.replace(anchor, `changed-${anchor}`));
        const damaged = snapshot(copy);
        assert.throws(() => install(copy, kit), /anchors changed/);
        assert.deepEqual(snapshot(copy), damaged);
    }
    fs.writeFileSync(root, original);
    install(copy, kit);
    const after = snapshot(copy);
    for (const [name, source] of Object.entries({
        'logov2-icon.png': 'Logov2/nobg/logos/logo-128-128x128.png',
        'logov2-favicon-32.png': 'Logov2/icons/favicon-32-32x32.png',
        'logov2-apple-touch-icon.png': 'Logov2/icons/apple-touch-180x180.png',
    })) {
        assert(fs.readFileSync(path.join(copy, 'assets/smoke-branding', name))
            .equals(fs.readFileSync(path.join(kit, source))), `Logov2 bytes: ${name}`);
    }
    fs.writeFileSync(root, fs.readFileSync(root, 'utf8')
        .replaceAll('smoke-branding/logov2-favicon-32.png', 'smoke-branding/seharadar-favicon-32.png')
        .replaceAll('smoke-branding/logov2-apple-touch-icon.png', 'smoke-branding/seharadar-apple-touch-icon.png'));
    install(copy, kit);
    assert.deepEqual(snapshot(copy), after, 'Upgrade from previous favicon links must be byte-identical');
    install(copy, kit);
    assert.deepEqual(snapshot(copy), after, 'Second install must be byte-identical');
    for (const [name, bytes] of Object.entries(before)) {
        if (name !== 'default.hbs' && !name.startsWith('assets/smoke-branding/') &&
            !/^partials\/smoke-branding-(header|footer)\.hbs$/.test(name)) {
            assert.equal(after[name], bytes, `Unrelated theme file changed: ${name}`);
        }
    }
    const valid = fs.readFileSync(root, 'utf8');
    const statementAssets = [...valid.matchAll(/smoke-branding\/(expert-statement\.[a-f0-9]{12}\.js)/g)];
    assert.equal(statementAssets.length, 1, 'Exactly one versioned statement script');
    assert(fs.readFileSync(path.join(copy, 'assets/smoke-branding', statementAssets[0][1]))
        .equals(fs.readFileSync(path.join(__dirname, 'expert-statement.js'))));
    assert(valid.indexOf(statementAssets[0][0]) < valid.indexOf('</body>'));
    for (const anchor of ['css/newsroom-rtl.css', 'smoke-branding-header', 'smoke-branding-footer']) {
        fs.writeFileSync(root, valid.replace(anchor, `changed-${anchor}`));
        const damaged = snapshot(copy);
        assert.throws(() => install(copy, kit), /anchors changed/);
        assert.deepEqual(snapshot(copy), damaged, 'Rejected anchors must not write any files');
    }
    fs.writeFileSync(root, valid);
    for (const name of ['Arsenica-Arabic-Antiqua-Demibold.ttf', 'thmanyahsans-Bold.woff2']) {
        assert(fs.readFileSync(path.join(copy, 'assets/smoke-branding/fonts', name))
            .equals(fs.readFileSync(path.join(__dirname, 'fonts', name))));
    }
    // Exercise inline SVG fallback without removing icons from the input theme.
    for (const icon of ['twitter', 'instagram']) fs.rmSync(path.join(copy, 'partials/icons', `${icon}.hbs`), {force: true});
    install(copy, kit);
    const fallback = fs.readFileSync(path.join(copy, 'partials/smoke-branding-footer.hbs'), 'utf8');
    assert(fallback.includes('data-smoke-icon="twitter"') && fallback.includes('data-smoke-icon="instagram"'));
    const handlebars = require('/var/lib/ghost/current/node_modules/handlebars').create();
    handlebars.registerHelper('asset', name => `/assets/${name}`);
    handlebars.registerHelper('date', () => '2026');
    handlebars.registerHelper('navigation', () => '');
    handlebars.registerPartial('smoke-branding-footer', fallback);
    const weeklyNav = path.join(copy, 'partials/weekly-navigation-v1.hbs');
    if (fs.existsSync(weeklyNav)) handlebars.registerPartial('weekly-navigation-v1', fs.readFileSync(weeklyNav, 'utf8'));
    const renderFooter = handlebars.compile(valid.match(/<footer\b[\s\S]*?<\/footer>/)[0]);
    const renderHeader = handlebars.compile(fs.readFileSync(path.join(copy, 'partials/smoke-branding-header.hbs'), 'utf8'));
    for (const logo of ['', '/content/images/uploaded-badge.png']) {
        const header = renderHeader({}, {data: {site: {logo, title: 'رادار صحة | Seha Radar'}}});
        assert(header.includes('smoke-branding/logov2-icon.png') && header.includes('<span>رادار صحة</span>'), 'Header must show the Logov2 icon and Arabic wordmark regardless of uploaded logo');
        assert(!header.includes('uploaded-badge.png'), 'Uploaded badge must not replace the header wordmark');
        const html = renderFooter({}, {data: {site: {logo, title: 'رادار صحة', url: 'https://example.test', secondary_navigation: []}}});
        assert(html.includes('smoke-branding/logov2-icon.png') && html.includes('<span>رادار صحة</span>'), 'Footer must retain the Logov2 mark and name with an uploaded logo');
        assert(!html.includes('uploaded-badge.png'), 'Uploaded badge must not replace the footer wordmark');
        assert(html.includes('class="gh-foot-menu"') && !html.includes('no-menu'), 'Footer navigation must not depend on secondary navigation settings');
    }
    console.log('PASS: install, byte-identical rerun, unrelated files preserved, anchor rejection, fonts, SVG fallback, footer with uploaded logo and empty secondary navigation');
} finally {
    fs.rmSync(temporary, {recursive: true, force: true});
}
