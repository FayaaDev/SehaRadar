#!/usr/bin/env node
'use strict';

const fs = require('node:fs');
const path = require('node:path');

function install(theme, brandAssets) {
    const read = file => fs.readFileSync(file, 'utf8');
    if (JSON.parse(read(path.join(theme, 'package.json'))).name !== 'edition-epinews-ea97608') {
        throw new Error('Expected edition-epinews-ea97608');
    }
    const root = path.join(theme, 'default.hbs');
    let text = read(root).replaceAll('smoke-branding/seharadar-favicon-32.png', 'smoke-branding/logov2-favicon-32.png')
        .replaceAll('smoke-branding/seharadar-apple-touch-icon.png', 'smoke-branding/logov2-apple-touch-icon.png');
    const css = '    <link rel="stylesheet" href="{{asset "css/newsroom-rtl.css"}}">';
    const brandedCss = css + '\n    <link rel="stylesheet" href="{{asset "smoke-branding/branding.css"}}">' +
        '\n    <link rel="icon" type="image/png" sizes="32x32" href="{{asset "smoke-branding/logov2-favicon-32.png"}}">' +
        '\n    <link rel="apple-touch-icon" href="{{asset "smoke-branding/logov2-apple-touch-icon.png"}}">';
    const header = `                    <a class="gh-head-logo" href="{{@site.url}}">
                        {{#if @site.logo}}
                            <img src="{{@site.logo}}" alt="{{@site.title}}">
                        {{else}}
                            {{@site.title}}
                        {{/if}}
                    </a>`;
    const brandedHeader = '                    <a class="gh-head-logo" href="{{@site.url}}">\n                        {{> "smoke-branding-header"}}\n                    </a>';
    const footer = `            <div class="gh-copyright">
                {{@site.title}} © {{date format="YYYY"}}
            </div>`;
    const brandedFooter = '            {{> "smoke-branding-footer"}}';
    const count = value => text.split(value).length - 1;
    const installed = count(brandedCss) === 1;
    if (count(css) !== 1 || count('smoke-branding/branding.css') !== (installed ? 1 : 0) ||
        count(header) !== (installed ? 0 : 1) || count(brandedHeader) !== (installed ? 1 : 0) ||
        count(footer) !== (installed ? 0 : 1) || count(brandedFooter) !== (installed ? 1 : 0)) {
        throw new Error('Edition branding anchors changed; no files written');
    }
    if (!installed) text = text.replace(css, brandedCss).replace(header, brandedHeader).replace(footer, brandedFooter);
    text = text.replace('{{#unless @site.secondary_navigation}} no-menu{{/unless}}', '')
        .replace(/{{#if @site.secondary_navigation}}\s*(<nav class="gh-foot-menu">[\s\S]*?<\/nav>)\s*{{\/if}}/, '$1');

    // Read every input before creating directories or changing the theme.
    const files = new Map();
    const statementScript = fs.readFileSync(path.join(__dirname, 'expert-statement.js'));
    const statementAsset = `expert-statement.${require('node:crypto').createHash('sha256').update(statementScript).digest('hex').slice(0, 12)}.js`;
    text = text.replace(/\n    <script src="{{asset "smoke-branding\/expert-statement\.[a-f0-9]+\.js"}}"><\/script>/g, '');
    text = text.replace('</body>', `    <script src="{{asset "smoke-branding/${statementAsset}"}}"></script>\n</body>`);
    files.set(`assets/smoke-branding/${statementAsset}`, statementScript);
    for (const [name, source] of Object.entries({
        'logov2-icon.png': 'Logov2/nobg/logos/logo-128-128x128.png',
        'logov2-favicon-32.png': 'Logov2/icons/favicon-32-32x32.png',
        'logov2-apple-touch-icon.png': 'Logov2/icons/apple-touch-180x180.png',
        'palette.css': 'palette.css',
    })) {
        files.set(`assets/smoke-branding/${name}`, fs.readFileSync(path.join(brandAssets, source)));
    }
    for (const name of ['branding.css', 'fonts/Arsenica-Arabic-Antiqua-Demibold.ttf', 'fonts/thmanyahsans-Bold.woff2']) {
        files.set(`assets/smoke-branding/${name}`, fs.readFileSync(path.join(__dirname, name)));
    }
    for (const name of ['header', 'footer']) {
        let partial = read(path.join(__dirname, `smoke-branding-${name}.hbs`));
        for (const icon of ['twitter', 'instagram']) {
            if (fs.existsSync(path.join(theme, 'partials/icons', `${icon}.hbs`))) {
                partial = partial.replace(new RegExp(`<svg data-smoke-icon="${icon}"[\\s\\S]*?</svg>`), `{{> "icons/${icon}"}}`);
            }
        }
        files.set(`partials/smoke-branding-${name}.hbs`, partial);
    }
    files.set('default.hbs', text);
    for (const [name, data] of files) {
        const destination = path.join(theme, name);
        if (fs.existsSync(destination) && fs.readFileSync(destination).equals(Buffer.from(data))) continue;
        fs.mkdirSync(path.dirname(destination), {recursive: true});
        fs.writeFileSync(destination, data);
    }
}

if (require.main === module) {
    if (process.argv.length !== 4) {
        console.error('Usage: node install.cjs THEME_DIR BRAND_ASSETS_DIR');
        process.exit(1);
    }
    try {
        install(path.resolve(process.argv[2]), path.resolve(process.argv[3]));
    } catch (error) {
        console.error(error.message);
        process.exit(1);
    }
}

module.exports = install;
