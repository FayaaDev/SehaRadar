// Privacy-only compatibility for the persisted Manfath Edition derivative.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const handlebars = require('/var/lib/ghost/current/node_modules/handlebars');
const theme = process.argv[2];
const bundled = '/opt/edition-newsroom-ea97608/partials';
assert.equal(JSON.parse(fs.readFileSync(path.join(theme, 'package.json'))).name, 'manfath-newsroom');
const changes = [];
function inspect(directory) {
    for (const entry of fs.readdirSync(directory, {withFileTypes: true})) {
        const file = path.join(directory, entry.name);
        if (entry.isDirectory()) inspect(file);
        else if (entry.name.endsWith('.hbs')) {
            assert(entry.isFile(), `Expected regular template: ${file}`);
            if (/^newsroom-privacy-v1-(body|post)-class\.hbs$/.test(entry.name)) continue;
            const original = fs.readFileSync(file, 'utf8');
            const updated = original.replace(/{{\s*(post_class|body_class)\s*}}/g,
                (_, helper) => `{{> "newsroom-privacy-v1-${helper === 'post_class' ? 'post' : 'body'}-class"}}`);
            assert(!/{{\s*(post_class|body_class)\b/.test(updated), `Unsupported class helper: ${file}`);
            handlebars.precompile(updated);
            if (updated !== original) changes.push([file, updated]);
        }
    }
}
inspect(theme);
for (const kind of ['post', 'body']) {
    const file = path.join(theme, 'partials', `newsroom-privacy-v1-${kind}-class.hbs`);
    const content = fs.readFileSync(path.join(bundled, `public-${kind}-class.hbs`), 'utf8');
    handlebars.precompile(content);
    if (fs.existsSync(file)) assert.equal(fs.readFileSync(file, 'utf8'), content, `Privacy partial collision: ${file}`);
    else changes.unshift([file, content]);
}
for (const [file, content] of changes) {
    fs.writeFileSync(file + '.privacy-v1.tmp', content);
    fs.renameSync(file + '.privacy-v1.tmp', file);
}
console.log(`Manfath privacy v1: ${changes.length} template files updated`);
