const fs = require('node:fs');
const path = require('node:path');
const {createHash} = require('node:crypto');
function install(root = '/var/lib/ghost/current', assets = '/opt') {
    if (JSON.parse(fs.readFileSync(path.join(root, 'package.json'), 'utf8')).version !== '6.67.0') {
        throw new Error('Feedback overlay requires Ghost 6.67.0; verify session, permissions and editor selectors before upgrade');
    }
    const htmlPath = path.join(root, 'core/built/admin/index.html');
    const appPath = path.join(root, 'core/server/web/parent/app.js');
    const html = fs.readFileSync(htmlPath, 'utf8');
    const app = fs.readFileSync(appPath, 'utf8');
    const anchor = '  parentApp.use(mw.ghostLocals);';
    const marker = "  parentApp.use(require('/opt/feedback-bridge-v1.cjs'));";
    const reference = '<link rel="stylesheet" href="./assets/epinews-feedback-v1.css">\n    <script defer src="./assets/epinews-feedback-v1.js"></script>';
    const normalizedHtml = html.replace(/(epinews-feedback-v1\.(?:css|js))\?v=[a-f0-9]{12}(?=")/g, '$1');
    const version = createHash('sha256').update(fs.readFileSync(path.join(assets, 'epinews-feedback-v1.js')))
        .update(fs.readFileSync(path.join(assets, 'epinews-feedback-v1.css'))).digest('hex').slice(0, 12);
    const versionedReference = reference.replace(/epinews-feedback-v1\.(?:css|js)/g, `$&?v=${version}`);
    if (app.split(anchor).length !== 2 || html.split('  </head>').length !== 2 ||
        app.split(marker).length > 2 || normalizedHtml.split(reference).length > 2 ||
        (html.includes('epinews-feedback') && !normalizedHtml.includes(reference))) throw new Error('Unsupported Ghost feedback insertion anchor');
    for (const ext of ['js', 'css']) fs.copyFileSync(path.join(assets, `epinews-feedback-v1.${ext}`), path.join(root, `core/built/admin/assets/epinews-feedback-v1.${ext}`));
    const updatedHtml = normalizedHtml.includes(reference) ? normalizedHtml.replace(reference, versionedReference) :
        normalizedHtml.replace('  </head>', `    ${versionedReference}\n  </head>`);
    if (updatedHtml !== html) fs.writeFileSync(htmlPath, updatedHtml);
    if (!app.includes(marker)) fs.writeFileSync(appPath, app.replace(anchor, `${anchor}\n\n${marker}`));
}
if (require.main === module) install();
module.exports = install;
