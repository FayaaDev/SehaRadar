// Pure template checks; run with Ghost's installed Handlebars, no database/API writes.
// docker exec -i -w /var/lib/ghost/current epinews-ghost-1 node < tests/newsletter/check_news_thumbnails.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const hbs = require('handlebars').create();
const source = fs.readFileSync('/opt/weekly-news.hbs', 'utf8');
hbs.registerPartial('public-post-class', 'post');
hbs.registerHelper('foreach', function (rows, options) {
    return rows.length ? rows.map(row => options.fn(row)).join('') : options.inverse(this);
});
hbs.registerHelper('img_url', (url, options) => `${url}/size/${options.hash.size}`);
hbs.registerHelper('date', () => '2026-10-19');
hbs.registerHelper('reading_time', () => '2');
hbs.registerHelper('pagination', () => 'PAGINATION');
const render = hbs.compile(source.replace('{{!< default}}', ''));
for (const feed_layout of ['Text-only', 'Minimal', 'Left thumbnail', 'Right thumbnail']) {
    const html = render({posts: [
        {title: 'خبر "صحي" <test>', url: '/saved/', feature_image: '/content/images/saved.png', feature_image_alt: 'صورة "محفوظة"'},
        {title: 'بلا صورة', url: '/no-image/'}
    ]}, {data: {custom: {feed_layout}}});
    assert.equal((html.match(/<img /g) || []).length, 1, feed_layout);
    assert(html.includes('width="160" height="120"'));
    assert(html.includes('loading="lazy" decoding="async"'));
    assert(html.includes('sizes="(max-width: 575px) 96px, 160px"'));
    assert(html.includes('400w, /content/images/saved.png/size/m 750w'));
    assert(html.includes('alt="صورة &quot;محفوظة&quot;"'));
    assert(html.includes('خبر &quot;صحي&quot; &lt;test&gt;'));
    assert(html.includes('/no-image/'));
    assert(html.includes('PAGINATION'));
    const noImage = html.split('<article')[2];
    assert(!noImage.includes('<img'));
}
assert(render({posts: []}).includes('لم تُنشر أخبار بعد.'));
assert(!source.includes('@custom.feed_layout'));
assert(!source.includes('{{> "loop"}}'));
console.log('PASS: four feed settings, saved-image/no-image rows, escaping, dimensions/lazy/responsive attributes, empty state and native pagination');
