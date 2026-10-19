// Read-only live Chrome checks; no credentials, fixtures or publication.
// node tests/newsletter/check_news_previews_browser.mjs /existing/evidence/directory
import {spawn, spawnSync} from 'node:child_process';
import {writeFile} from 'node:fs/promises';
import assert from 'node:assert/strict';
const output = process.argv[2];
assert(output, 'Supply an existing evidence directory');
const origin = process.env.EPINEWS_TEST_ORIGIN || 'https://seharadar.com';
const chrome = spawn('/usr/bin/google-chrome', ['--headless', '--no-sandbox', '--disable-dev-shm-usage', '--remote-debugging-port=0', '--remote-debugging-address=127.0.0.1', '--user-data-dir=/tmp/opencode/news-preview-chrome', 'about:blank']);
let socket;
try {
    const endpoint = await new Promise((resolve, reject) => {
        let output = '';
        const timer = setTimeout(() => reject(Error('Chrome startup timeout')), 20000);
        chrome.stderr.on('data', b => {output += b; const match = output.match(/DevTools listening on (ws:\/\/\S+)/); if (match) {clearTimeout(timer); resolve(match[1]);}});
        chrome.on('exit', code => reject(Error('Chrome exited ' + code)));
    });
    socket = new WebSocket(endpoint);
    await new Promise(resolve => socket.addEventListener('open', resolve, {once: true}));
    let id = 0;
    const pending = new Map();
    socket.addEventListener('message', e => {const m = JSON.parse(e.data); if (pending.has(m.id)) {const p = pending.get(m.id); pending.delete(m.id); m.error ? p.reject(Error(JSON.stringify(m.error))) : p.resolve(m.result);}});
    const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {const n = ++id; pending.set(n, {resolve, reject}); socket.send(JSON.stringify({id: n, method, params, sessionId}));});
    const {targetId} = await send('Target.createTarget', {url: 'about:blank'});
    const {sessionId} = await send('Target.attachToTarget', {targetId, flatten: true});
    const call = (m, p) => send(m, p, sessionId);
    await call('Page.enable');
    const evaluate = async expression => {const r = await call('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true}); if (r.exceptionDetails) throw Error(JSON.stringify(r.exceptionDetails)); return r.result.value;};
    const results = [];
    for (const width of [1440, 390, 320]) {
        await call('Emulation.setDeviceMetricsOverride', {width, height: width === 1440 ? 1000 : 844, deviceScaleFactor: 1, mobile: width !== 1440});
        for (const route of ['/news/', '/news/page/2/', '/weekly-newsletter/', '/tag/weekly-newsletter/']) {
            await call('Page.navigate', {url: origin + route});
            await new Promise(r => setTimeout(r, 3500));
            await evaluate('document.fonts.ready.then(()=>true)');
            const result = await evaluate(`(async()=>{
                const rows=[...document.querySelectorAll('.news-feed .feed')];
                for(const img of document.querySelectorAll('.news-thumbnail')) {img.scrollIntoView(); await new Promise(r=>setTimeout(r,100)); await img.decode().catch(()=>{});}
                scrollTo(0,0);
                return {route:location.pathname,width:innerWidth,overflow:document.documentElement.scrollWidth>innerWidth,rtl:getComputedStyle(document.body).direction,
                    rows: rows.map(r=>{const p=r.querySelector('.news-excerpt'), a=r.querySelector('.u-permalink'), d=r.querySelector('.feed-date'), t=r.querySelector('.feed-title'), ts=getComputedStyle(t), ps=getComputedStyle(p);return {url:a.href,label:a.getAttribute('aria-label'),title:t.textContent,titleSize:ts.fontSize,titleWeight:ts.fontWeight,titleLineHeight:ts.lineHeight,titleWrap:ts.whiteSpace,titleOverflowWrap:ts.overflowWrap,titleClamped:ts.webkitLineClamp,titleClipped:t.scrollHeight>t.clientHeight+1,titleTag:t.tagName,briefSize:ps.fontSize,briefWeight:ps.fontWeight,preview:p?.textContent,plain:p?.children.length===0,belowDate:p?.getBoundingClientRect().top>=d.getBoundingClientRect().bottom};}),
                    images:[...document.querySelectorAll('.news-thumbnail')].map(i=>({decoded:i.complete&&i.naturalWidth>0,width:i.getBoundingClientRect().width})),
                    nav:[...document.querySelectorAll('.gh-head-menu .nav a')].map(a=>new URL(a.href).pathname)};
            })()`);
            assert.equal(result.overflow, false, JSON.stringify(result));
            assert.equal(result.rtl, 'rtl');
            if (route.startsWith('/news/')) {
                assert(result.rows.length > 0);
                for (const row of result.rows) {assert(row.belowDate); assert(row.plain); assert(row.label); assert(row.preview.endsWith('...')); assert(row.preview.length <= 203);}
                for (const row of result.rows) {
                    assert.equal(row.titleSize, width > 575 ? '24px' : '21px');
                    assert.equal(row.titleWeight, '700');
                    assert.equal(row.titleLineHeight, width > 575 ? '36px' : '31.5px');
                    assert.equal(row.briefSize, '16px'); assert.equal(row.briefWeight, '400');
                    assert.equal(row.titleWrap, 'normal'); assert.equal(row.titleOverflowWrap, 'anywhere');
                    assert.equal(row.titleClipped, false); assert.equal(row.titleClamped, 'none');
                    assert.equal(row.titleTag, 'H2'); assert.equal(row.label, row.title);
                }
                for (const image of result.images) {assert(image.decoded); assert.equal(image.width, width > 575 ? 160 : 96);}
                assert.deepEqual(result.nav, ['/news/', '/weekly-newsletter/', '/tag/weekly-newsletter/']);
                if (width === 1440) {
                    const bodies = await evaluate(`Promise.all(${JSON.stringify(result.rows)}.map(async r=>{const response=await fetch(r.url);if(!response.ok)throw Error(response.status);const doc=new DOMParser().parseFromString(await response.text(),'text/html');return {...r,html:doc.querySelector('.gh-content').innerHTML.trim()};}))`);
                    // Saved plaintext is authoritative: rendered HTML can normalize whitespace.
                    // Read ONLY already-public rows, with credentials consumed inside MySQL's container.
                    const slugs = bodies.map(r => decodeURIComponent(new URL(r.url).pathname.split('/')[1]));
                    assert(slugs.every(s => /^[\p{L}\p{N}_-]+$/u.test(s)));
                    const sql = `SELECT JSON_OBJECT('slug',slug,'plaintext',plaintext,'html',html) FROM posts WHERE status='published' AND type='post' AND slug IN (${slugs.map(s=>"'"+s+"'").join(',')});`;
                    const read = spawnSync('docker', ['exec', '-i', 'epinews-ghost-db-1', 'sh', '-c', 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql --default-character-set=utf8mb4 -u root -N --batch --raw ghost'], {input: sql, encoding: 'utf8'});
                    assert.equal(read.status, 0, read.stderr);
                    const saved = read.stdout.trim().split('\n').map(s=>JSON.parse(s));
                    assert.equal(saved.length, bodies.length);
                    for (const row of bodies) {
                        const post = saved.find(p=>p.slug===decodeURIComponent(new URL(row.url).pathname.split('/')[1]));
                        assert.equal(row.preview, post.plaintext.slice(0,200)+'...', row.url);
                        // Independently compare the visible public body prefix, ignoring HTML whitespace normalization.
                        const prefix = post.plaintext.trim().replace(/\s+/g,' ').slice(0,100);
                        const visible = await evaluate(`new DOMParser().parseFromString(${JSON.stringify(row.html)},'text/html').body.textContent.replace(/\\s+/g,' ').trim()`);
                        assert(visible.includes(prefix), row.url + ': public body prefix');
                    }
                    result.bodyComparison = `PASS: ${bodies.length} exact saved-body 200-character prefixes and public article bodies`;
                }
                if (route === '/news/') {
                    const screenshot = await call('Page.captureScreenshot', {format: 'png', captureBeyondViewport: false});
                    await writeFile(`${output}/news-preview-${width}.png`, Buffer.from(screenshot.data, 'base64'));
                }
            } else assert.equal(result.rows.length, 0);
            results.push(result);
        }
    }
    await writeFile(`${output}/browser-results.json`, JSON.stringify(results, null, 2));
    console.log(JSON.stringify(results.map(r=>({route:r.route,width:r.width,rows:r.rows.length,overflow:r.overflow,bodyComparison:r.bodyComparison})), null, 2));
} finally {socket?.close(); chrome.kill('SIGTERM');}
