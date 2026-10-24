// Run in pinned Ghost, network disabled: node /checks/check_weekly_print_template.cjs /repo/deployment/weekly-post.hbs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const hbs = require('/var/lib/ghost/current/node_modules/handlebars');
const helpers = '/var/lib/ghost/current/core/frontend/helpers/';
for (const name of ['has', 'foreach', 'match']) hbs.registerHelper(name, require(helpers + name));
hbs.registerHelper('post', function (options) { return options.fn(this); });
hbs.registerHelper('asset', file => '/assets/' + file);
hbs.registerPartial('content', '<div>Editorial content</div>');
const template = hbs.compile(fs.readFileSync(process.argv[2] || '/repo/deployment/weekly-post.hbs', 'utf8'));
const post = {id: 'a'.repeat(24), tags: [{slug: 'weekly-newsletter', name: 'النشرة الوبائية الأسبوعية'}]};
const rendered = template(post);
assert(rendered.includes(`data-weekly-print-id="${post.id}"`), 'Classify weekly by slug with its Arabic display name');
assert.equal((rendered.match(/<script /g) || []).length, 1);
for (const tags of [[], [{slug: 'news', name: 'News'}], [{slug: 'news', name: 'weekly-newsletter'}]]) {
    const ordinary = template({...post, tags});
    assert(!ordinary.includes('data-weekly-print-id='), 'Ordinary news must not receive a weekly download');
    assert(!ordinary.includes('<script '));
}
assert.equal((template({...post, tags: [{slug: 'news', name: 'News'}, ...post.tags]}).match(/<script /g) || []).length, 1);
console.log('PASS native Ghost weekly template: Arabic tag name, slug identity, parent post ID, ordinary news and name collisions');
