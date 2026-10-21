// Run with ego-browser nodejs; optionally set globalThis.EPINEWS_TEST_ORIGIN before importing.
// Fixtures exist only in the browser DOM of the isolated smoke site.
const assert = (await import('node:assert/strict')).default;
const origin = globalThis.EPINEWS_TEST_ORIGIN || 'http://localhost:19080';
assert.match(origin, /^http:\/\/localhost:1908[01]$/);
const task = await taskSpace('news-image-fill');
const page = task.page('p1');
await page.goto(origin + '/news/');
await page.waitForSelector('.news-feed .feed');
const results = [];
for (const width of [1440, 390, 320]) {
    await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: 1000, deviceScaleFactor: 1, mobile: width < 576});
    const rows = await page.evaluate(async () => {
        const feed = document.querySelector('.news-feed');
        const sample = feed.querySelector('.feed');
        const fixtures = [[800, 400, false], [400, 800, true], [400, 400, true], [0, 0, false]];
        feed.replaceChildren(...fixtures.map(([w, h, long]) => {
            const row = sample.cloneNode(true);
            let image = row.querySelector('img');
            if (w) {
                if (!image) { image = document.createElement('img'); image.className = 'news-thumbnail'; row.prepend(image); }
                image.removeAttribute('srcset');
                image.loading = 'eager';
                image.src = 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><rect width="100%" height="100%" fill="teal"/></svg>`);
            } else image?.remove();
            row.querySelector('.feed-title').textContent = 'خبر عن الصحة العامة';
            row.querySelector('.news-excerpt').textContent = long ? 'معلومات عن الصحة العامة والوقاية. '.repeat(6) : 'خبر قصير.';
            return row;
        }));
        await Promise.all([...feed.querySelectorAll('img')].map(i => i.decode()));
        await document.fonts.ready;
        return [...feed.children].map(row => {
            const image = row.querySelector('img'), text = row.querySelector('.feed-wrapper');
            const r = row.getBoundingClientRect(), t = text.getBoundingClientRect(), i = image?.getBoundingClientRect();
            const style = getComputedStyle(row);
            return {image: i?.toJSON(), text: t.toJSON(), contentHeight: r.height - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom) - parseFloat(style.borderTopWidth) - parseFloat(style.borderBottomWidth), fit: image && getComputedStyle(image).objectFit, overflow: document.documentElement.scrollWidth > innerWidth};
        });
    });
    for (const row of rows) {
        assert.equal(row.overflow, false);
        if (!row.image) continue;
        assert.equal(row.image.width, width > 575 ? 160 : 96);
        assert(Math.abs(row.image.height - row.contentHeight) <= 1, `Unused image space at ${width}px: ${JSON.stringify(row)}`);
        assert(Math.abs(row.image.top - row.text.top) <= 1);
        assert.equal(row.fit, 'cover');
    }
    results.push({width, rows});
}
console.log(JSON.stringify(results));
await task.finish({keep: []});
