const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');

function install(root = '/var/lib/ghost/current', assets = '/opt') {
    if (JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8')).version !== '6.67.0') {
        throw new Error('Weekly editor requires Ghost 6.67.0; verify conversion, session and editor before upgrade');
    }
    const htmlPath = path.join(root, 'core/built/admin/index.html');
    const appPath = path.join(root, 'core/server/web/parent/app.js');
    const html = fs.readFileSync(htmlPath, 'utf8');
    const app = fs.readFileSync(appPath, 'utf8');
    const anchor = '  parentApp.use(mw.ghostLocals);';
    const marker = "  parentApp.use(require('/opt/weekly-editor-bridge-v1.cjs'));";
    const reference = '<link rel="stylesheet" href="./assets/epinews-weekly-v1.css">\n    <script defer src="./assets/epinews-weekly-v1.js"></script>\n    <script defer src="./assets/weekly-article-order-v1.js"></script>';
    const normalized = html.replace(/((?:epinews-weekly-v1\.(?:css|js)|weekly-article-order-v1\.js))\?v=[a-f0-9]{12}(?=")/g, '$1');
    const version = createHash('sha256').update(fs.readFileSync(path.join(assets, 'epinews-weekly-v1.js')))
        .update(fs.readFileSync(path.join(assets, 'epinews-weekly-v1.css')))
        .update(fs.readFileSync(path.join(assets, 'weekly-article-order-v1.js'))).digest('hex').slice(0, 12);
    const versioned = reference.replace(/epinews-weekly-v1\.(?:css|js)|weekly-article-order-v1\.js/g, `$&?v=${version}`);
    if (app.split(anchor).length !== 2 || html.split('  </head>').length !== 2 || app.split(marker).length > 2 ||
        normalized.split(reference).length > 2 || (html.includes('epinews-weekly-v1') && !normalized.includes(reference))) {
        throw new Error('Unsupported Ghost weekly editor insertion anchor');
    }
    for (const ext of ['js', 'css']) fs.copyFileSync(path.join(assets, `epinews-weekly-v1.${ext}`), path.join(root, `core/built/admin/assets/epinews-weekly-v1.${ext}`));
    fs.copyFileSync(path.join(assets, 'weekly-article-order-v1.js'), path.join(root, 'core/built/admin/assets/weekly-article-order-v1.js'));
    const updated = normalized.includes(reference) ? normalized.replace(reference, versioned) : normalized.replace('  </head>', `    ${versioned}\n  </head>`);
    if (updated !== html) fs.writeFileSync(htmlPath, updated);
    if (!app.includes(marker)) fs.writeFileSync(appPath, app.replace(anchor, `${anchor}\n\n${marker}`));
}
if (require.main === module) install();
module.exports = install;
