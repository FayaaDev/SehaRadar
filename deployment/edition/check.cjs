// Compile every installed template with the pinned Ghost runtime's Handlebars.
const fs = require('node:fs');
const handlebars = require('/var/lib/ghost/current/node_modules/handlebars');
function check(path) {
    for (const entry of fs.readdirSync(path, {withFileTypes: true})) {
        const file = `${path}/${entry.name}`;
        if (entry.isDirectory()) check(file);
        else if (file.endsWith('.hbs')) handlebars.precompile(fs.readFileSync(file, 'utf8'));
    }
}
async function validate(path) {
    check(path);
    console.log(`${path} templates compile successfully`);
    const {results} = await require('/var/lib/ghost/current/node_modules/gscan')
        .check(path, {checkVersion: 'v6'});
    const failures = Object.keys(results.fail);
    if (failures.length) throw new Error(`${path} Ghost theme validation failed: ${failures.join(', ')}`);
    console.log(`${path} Ghost theme validation passed (${results.pass.length} rules)`);
}
Promise.all(['/opt/edition-newsroom-ea97608', '/opt/seharadar-newsroom'].map(validate))
    .catch(error => { console.error(error.message); process.exitCode = 1; });
