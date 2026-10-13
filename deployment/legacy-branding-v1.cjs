// Preserve the installed layout while replacing legacy public branding.
const fs = require('node:fs');
const path = require('node:path');
const theme = process.argv[2];
const edits = [
    ['default.hbs', 'أحد منتجات منفذ', 'EpiWeeks © {{date format="YYYY"}}'],
    ['default.hbs', '                <a class="manfath-foot-tiktok" href="https://www.tiktok.com/@manfathtech" target="_blank" rel="noopener noreferrer" aria-label="تيك توك — منفذ">{{> "icons/tiktok"}}</a>', '                {{! Legacy social link removed during EpiWeeks branding restoration. }}'],
    ['partials/manfath-image.hbs', 'images/manfath-logo.png', 'images/epiweeks-logo.png'],
    ['partials/manfath-logo.hbs', 'images/manfath-logo.png', 'images/epiweeks-logo.png']
];
// Validate every anchor before modifying persisted templates.
const files = new Map();
for (const [name, old, replacement] of edits) {
    const text = files.get(name) ?? fs.readFileSync(path.join(theme, name), 'utf8');
    if (!text.includes(old) && !text.includes(replacement)) throw new Error(`Unsupported legacy branding: ${name}`);
    files.set(name, text.replace(old, replacement));
}
fs.copyFileSync('/opt/epiweeks-logo.png', path.join(theme, 'assets/images/epiweeks-logo.png'));
for (const [name, text] of files) fs.writeFileSync(path.join(theme, name), text);
