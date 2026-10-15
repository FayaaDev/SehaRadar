// Run with ego-browser: await check(task), using an isolated smoke page.
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

export async function check(task) {
    const script = (await readFile(new URL('../../deployment/weekly-citation-date-v1.hbs', import.meta.url), 'utf8'))
        .replace('<script>', '').replace('</script>', '');
    const page = task.page('p1');
    await page.goto('http://localhost:19080/news/');
    const result = await page.evaluate(script => {
        const fixture = document.createElement('section');
        fixture.className = 'gh-content';
        fixture.innerHTML = '<p><a href="https://example.org/">Source</a> · وقت الالتقاط: <time datetime="2026-10-15T12:03:40.361304+00:00">2026-10-15T12:03:40.361304+00:00</time></p>'
            + '<p>Source · تاريخ النشر في المصدر: <time datetime="2024-02-29">2024-02-29</time></p>'
            + '<p>Unrelated: <time datetime="2026-10-15">2026-10-15</time></p>'
            + '<p>وقت الالتقاط: <time datetime="invalid">unchanged</time></p>';
        document.body.append(fixture);
        const run = new Function(script);
        run();
        const first = fixture.innerHTML;
        run();
        const result = {
            text: [...fixture.querySelectorAll('p')].map(p => p.textContent),
            datetime: fixture.querySelector('time').getAttribute('datetime'),
            link: fixture.querySelector('a').href,
            dir: fixture.querySelector('time').dir,
            idempotent: first === fixture.innerHTML
        };
        fixture.remove();
        return result;
    }, script);
    assert.deepEqual(result, {
        text: ['Source · 15-10-2026', 'Source · 29-02-2024', 'Unrelated: 2026-10-15', 'وقت الالتقاط: unchanged'],
        datetime: '2026-10-15T12:03:40.361304+00:00', link: 'https://example.org/', dir: 'ltr', idempotent: true
    });
    console.log('Citation dates: capture/source dates, leap day, attribution, original timestamp, unrelated content and idempotency passed');
}
