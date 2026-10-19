// Pure template checks; run with Ghost's installed Handlebars, no database/API writes.
// docker exec -i -w /var/lib/ghost/current epinews-ghost-1 node < tests/newsletter/check_news_thumbnails.cjs
const assert = require('node:assert/strict');
const fs = require('node:fs');
const hbs = require('handlebars').create();
const source = fs.readFileSync('/opt/weekly-news.hbs', 'utf8');
// Real installed helpers, not stubs: splitting/limiting must match production.
hbs.registerHelper('split', require(process.cwd() + '/core/frontend/helpers/split'));
hbs.registerHelper('foreach', require(process.cwd() + '/core/frontend/helpers/foreach'));
// Pure read fixture; production uses Ghost's member-aware postsPublic read.
hbs.registerHelper('get', function (resource, options) {
    assert.equal(resource, 'posts');
    assert.equal(options.hash.id, this.id);
    assert.equal(options.hash.formats, 'plaintext');
    return options.fn({posts: [this]});
});
hbs.registerPartial('public-post-class', 'post');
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
const toPlaintext = require('@tryghost/html-to-plaintext').excerpt;
const fixtures = [
    ['long Arabic', '<p>' + 'محتوى الصحة العامة '.repeat(30) + '</p>'],
    ['short', '<p>خبر قصير</p>'],
    ['empty', ''],
    ['HTML and literal markup', '<p>أول <strong>خبر</strong> &amp; &lt;img src=x onerror=alert(1)&gt;</p><p>ثان</p>'],
    ['200 boundary', '<p>' + 'س'.repeat(200) + '</p>'],
    ['long no spaces', '<p>' + 'س'.repeat(250) + '</p>'],
    ['entities at boundary', '<p>' + 'س'.repeat(198) + '&amp;&lt;نهاية</p>']
];
for (const [name, body] of fixtures) {
    const plaintext = toPlaintext(body);
    const post = {id: name, title: 'NOT THE BODY', url: '/fixture/', html: body,
        plaintext, custom_excerpt: 'CUSTOM MUST NOT APPEAR', excerpt: 'ALSO CUSTOM'};
    const html = render({posts: [post]});
    const preview = html.match(/<p class="news-excerpt">([\s\S]*?)<\/p>/)?.[1];
    assert.equal(preview, hbs.escapeExpression(plaintext.slice(0, 200)) + '...', name);
    assert(!preview.includes('<'), name + ': no untrusted markup');
    assert(!html.includes('CUSTOM'), name + ': custom excerpt bypassed');
    assert(html.indexOf('class="feed-date"') < html.indexOf('class="news-excerpt"'));
    assert(html.indexOf('class="news-excerpt"') < html.indexOf('class="u-permalink"'));
    assert.deepEqual(post.custom_excerpt, 'CUSTOM MUST NOT APPEAR', 'no context mutation');
}
assert(source.includes('overflow-wrap: anywhere'));
assert.match(source, /\.post-feed\.news-feed \.feed-title \{[^}]*font-size: 24px; font-weight: 700 !important; line-height: 1\.5; white-space: normal; overflow-wrap: anywhere;/);
assert.match(source, /@media \(max-width: 575px\) \{[\s\S]*\.post-feed\.news-feed \.feed-title \{ font-size: 21px; \}/);
assert.match(source, /\.post-feed\.news-feed \.news-excerpt \{[^}]*font-size: 16px; font-weight: 400 !important;/);
assert(source.includes('<h2 class="feed-title">{{title}}</h2>'));
assert(source.includes('<a class="u-permalink" href="{{url}}" aria-label="{{title}}"></a>'));
console.log('PASS: scoped 24/21px bold title hierarchy, normal 16px brief, wrapping heading and labelled native link');
console.log('PASS: four feed settings, saved-image/no-image rows, escaping, dimensions/lazy/responsive attributes, empty state and native pagination');
console.log('PASS: seven native split/foreach body fixtures, custom override, HTML stripping/escaping, exact boundary, literal ... and placement');
