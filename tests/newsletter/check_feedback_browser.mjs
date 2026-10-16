// ego-browser nodejs -e 'const t=await taskSpace(<space>); const {check,checkList}=await import("file://<repo>/tests/newsletter/check_feedback_browser.mjs"); await check(t,ids); await checkList(t,ids);'
import assert from 'node:assert/strict';

// Native Ghost DOM/session and real eligibility; action/state responses are fixtures.
// No fixture POST reaches the backend: running these checks cannot publish/delete.
async function fixture(page, ids, {list = false, label = 'like', status = 'published', code = 200, delay = false, malformed = false, priorAction = null} = {}) {
    await page.goto('http://localhost:19080/ghost/#/pages/');
    await page.reload();
    await page.waitForSelector(`li[data-test-post-id="${ids.page}"]`);
    await page.evaluate(({ids, list, label, status, code, delay, malformed, priorAction}) => {
        window.feedbackFixture = {fetch: window.fetch, reads: 0, writes: [], label, status};
        window.fetch = async (url, options) => {
            const f = window.feedbackFixture;
            if (String(url) !== `/ghost/epinews-feedback/${ids.managed}/`) return f.fetch.call(window, url, options);
            if (options?.method === 'POST') {
                f.signal = options.signal;
                f.writes.push({body: JSON.parse(options.body), credentials: options.credentials,
                    contentType: options.headers['Content-Type']});
                const response = () => new Response(JSON.stringify({label: f.label, event_id: 42,
                    action: malformed ? null : {ghost_post_id: ids.managed, status: f.status,
                        ...(f.status === 'published' ? {url: location.origin + '/fixture-published/'} : {})}}), {status: code});
                if (delay) return new Promise(resolve => {f.release = () => resolve(response());});
                return response();
            }
            f.reads++;
            return new Response(JSON.stringify({label, event_id: 41, action: priorAction}), {status: 200});
        };
        location.hash = list ? '#/posts/?type=draft' : '#/editor/post/' + ids.managed;
    }, {ids, list, label, status, code, delay, malformed, priorAction});
    const panel = list ? `li[data-test-post-id="${ids.managed}"] .epinews-feedback-list` : '#epinews-feedback';
    await page.waitForSelector(`${panel}[aria-busy=false] [data-label=${label}]${priorAction ? '[disabled]' : ':not([disabled])'}`);
    assert.equal(await page.evaluate(panel => document.querySelectorAll(`${panel} [data-label]`).length, panel), 2);
    assert.equal(await page.evaluate(panel => !!document.querySelector(`${panel} [data-label=clear]`), panel), false);
    assert.equal(await page.evaluate(({panel, label}) => document.querySelector(`${panel} [data-label=${label}]`).getAttribute('aria-pressed'), {panel, label}), 'true');
    return panel;
}

async function terminal(page, panel, label, expected, priorAction = false) {
    await page.waitForSelector(`${panel}[aria-busy=false] [data-label=${label}][disabled]`);
    const result = await page.evaluate(panel => {
        const el = document.querySelector(panel);
        return {message: el.querySelector('[role=status]').textContent,
            disabled: [...el.querySelectorAll('[data-label]')].every(b => b.disabled),
            retry: el.querySelector('[data-retry]').hidden,
            reads: window.feedbackFixture.reads, writes: window.feedbackFixture.writes};
    }, panel);
    assert(result.message.includes(expected), result.message);
    assert.equal(result.disabled, true); assert.equal(result.retry, true);
    assert.deepEqual(result.writes, priorAction ? [] : [{body: {label}, credentials: 'same-origin', contentType: 'application/json'}],
        'Historical same-label click must initiate a new action, never clear');
    await page.evaluate(panel => {
        document.activeElement.blur();
        window.dispatchEvent(new Event('focus'));
        document.querySelector(`${panel} [data-label=like]`).click();
        document.querySelector(`${panel} [data-label=ignore]`).click();
    }, panel);
    assert.deepEqual(await page.evaluate(panel => ({message: document.querySelector(`${panel} [role=status]`).textContent,
        reads: window.feedbackFixture.reads, writes: window.feedbackFixture.writes.length}), panel),
    {message: result.message, reads: result.reads, writes: priorAction ? 0 : 1}, 'Refresh or another vote erased/replayed terminal action');
}

async function checkPriorActions(page, ids, list = false) {
    for (const [label, status, expected] of [['like', 'published', 'تم نشر'], ['ignore', 'deleted', 'تم حذف'],
        ['like', 'uncertain', 'غير مؤكدة'], ['ignore', 'failed', 'فشل الإجراء']]) {
        // Each fixture setup reloads native Ghost before installing the stored GET
        // result, proving a fresh panel cannot mistake a saved vote for a new action.
        for (let load = 0; load < 2; load++) {
            const priorAction = {ghost_post_id: ids.managed, status,
                ...(status === 'published' ? {url: 'http://localhost:19080/fixture-published/'} : {})};
            const panel = await fixture(page, ids, {list, label, priorAction});
            await terminal(page, panel, label, expected, true);
            assert.equal(await page.evaluate(() => window.feedbackFixture.reads), 1,
                'Stored terminal action should load once without background revalidation');
        }
    }
    console.log('PASS: stored GET actions stay terminal on initial load/reload with no POST', list ? 'list' : 'editor');
}

export async function check(task, ids, screenshots) {
    const page = task.page('p1');
    await page.cdp('Network.enable');
    await page.cdp('Network.setCacheDisabled', {cacheDisabled: true});
    for (const [label, status, expected, code, malformed] of [
        ['like', 'published', 'تم نشر النسخة المحفوظة', 200],
        ['ignore', 'deleted', 'تم حذف المسودة نهائيًا', 200],
        ['like', 'uncertain', 'غير مؤكدة', 200],
        ['ignore', 'failed', 'فشل الإجراء', 200],
        ['like', 'published', 'تعذّر تأكيد الإجراء', 503],
        ['ignore', 'deleted', 'تعذّر تأكيد الإجراء', 200, true]
    ]) {
        const panel = await fixture(page, ids, {label, status, code, malformed});
        assert.equal(await page.evaluate(panel => !!document.querySelector(panel).closest('[contenteditable]'), panel), false);
        assert(await page.evaluate(panel => document.querySelector(`${panel} p`).textContent.includes('غير المحفوظة'), panel));
        await page.focus(`${panel} [data-label=${label}]`);
        await page.keyboard.press('Enter');
        await terminal(page, panel, label, expected);
    }
    await checkDelayedFocus(task, ids.managed, ids);
    await checkStaleAndRefresh(page, ids);
    await checkPriorActions(page, ids);
    for (const width of [1440, 390]) {
        await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
        const panel = await fixture(page, ids);
        const layout = await page.evaluate(panel => ({overflow: document.documentElement.scrollWidth > innerWidth,
            rtl: getComputedStyle(document.querySelector(panel)).direction,
            controls: [...document.querySelectorAll(`${panel} [data-label]`)].map(b => b.getBoundingClientRect().height)}), panel);
        assert.equal(layout.overflow, false); assert.equal(layout.rtl, 'rtl');
        assert(layout.controls.every(h => h >= 44));
        if (screenshots) await page.screenshot({path: `${screenshots}/feedback-${width}.png`});
    }
    await checkLoading(task, ids);
    console.log('PASS: editor saved-draft action copy, historical labels, keyboard, terminal results/failures, no replay/poll erasure and 1440/390px layout');
}

async function checkStaleAndRefresh(page, ids) {
    const panel = await fixture(page, ids);
    await page.evaluate(id => {
        const f = window.feedbackFixture, fetch = window.fetch;
        window.fetch = (url, options) => {
            if (String(url) === `/ghost/epinews-feedback/${id}/` && !options?.method) {
                f.readSignal = options.signal;
                return new Promise(resolve => {f.releaseRead = () => resolve(new Response(JSON.stringify({label: 'ignore', event_id: 1, action: null})));});
            }
            return fetch(url, options);
        };
        document.activeElement.blur();
        window.dispatchEvent(new Event('focus'));
    }, ids.managed);
    await page.waitForFunction(() => !!window.feedbackFixture.releaseRead);
    await page.click(`${panel} [data-label=like]`);
    await terminal(page, panel, 'like', 'تم نشر');
    assert.equal(await page.evaluate(() => window.feedbackFixture.readSignal.aborted), true);
    await page.evaluate(() => window.feedbackFixture.releaseRead());
    await page.waitForFunction(() => document.querySelector('#epinews-feedback [data-label=like]').getAttribute('aria-pressed') === 'true');
    await terminal(page, panel, 'like', 'تم نشر');

    await fixture(page, ids, {delay: true});
    await page.click('#epinews-feedback [data-label=like]');
    await page.waitForFunction(() => !!window.feedbackFixture.release);
    await page.evaluate(id => {location.hash = '#/editor/post/' + id;}, ids.other);
    await page.waitForFunction(() => window.feedbackFixture.signal.aborted);
    await page.evaluate(() => window.feedbackFixture.release());
    await page.waitForSelector('[data-test-editor-title-input]');
    assert.equal(await page.evaluate(() => !!document.querySelector('#epinews-feedback:not([hidden])')), false,
        'Late action response leaked into another unmanaged editor');
    console.log('PASS: action supersedes background GET; stale GET/POST responses cannot overwrite terminal state or another editor');
}

// Hold autosave only in the fixture: the overlay must leave the dirty editor alone.
export async function checkDelayedFocus(task, id, ids) {
    assert(ids?.page, 'Pass fixture IDs as third argument; this check never performs a real action');
    const page = task.page('p1');
    for (const [label, status, code, blur] of [['like', 'published', 200, false], ['ignore', 'deleted', 200, true], ['like', 'failed', 200, false], ['like', 'uncertain', 503, false]]) {
        const panel = await fixture(page, {...ids, managed: id}, {label, status, code, delay: true});
        await page.evaluate(() => {
            const f = window.feedbackFixture;
            f.open = XMLHttpRequest.prototype.open; f.send = XMLHttpRequest.prototype.send;
            f.autosaves = 0;
            XMLHttpRequest.prototype.open = function(method, url, ...args) {
                this.feedbackWrite = method === 'PUT' && /\/ghost\/api\/admin\/posts\//.test(String(url));
                return f.open.call(this, method, url, ...args);
            };
            XMLHttpRequest.prototype.send = function(...args) {
                if (this.feedbackWrite) {f.autosaves++; return;}
                return f.send.apply(this, args);
            };
        });
        try {
            await page.fill('[data-test-editor-title-input]', 'عنوان غير محفوظ يبقى في المحرر');
            await page.waitForFunction(() => window.feedbackFixture.autosaves > 0 &&
                document.querySelector('[data-test-editor-post-status]').textContent.trim() === 'Saving...');
            await page.click(`${panel} [data-label=${label}]`);
            await page.waitForFunction(() => !!window.feedbackFixture.release);
            await page.focus('[data-secondary-instance=false] [contenteditable=true]');
            await page.keyboard.insertText(' نص غير محفوظ أثناء الإجراء');
            const before = await page.evaluate(() => ({title: document.querySelector('.gh-editor-title').value,
                body: document.activeElement.innerHTML, hash: location.hash,
                status: document.querySelector('[data-test-editor-post-status]').textContent}));
            if (blur) await page.evaluate(() => document.activeElement.blur());
            await page.evaluate(() => window.feedbackFixture.release());
            await page.waitForSelector(`${panel}[aria-busy=false] [data-label=like][disabled]`);
            assert.deepEqual(await page.evaluate(() => ({title: document.querySelector('.gh-editor-title').value,
                body: document.querySelector('[data-secondary-instance=false] [contenteditable=true]').innerHTML,
                hash: location.hash, status: document.querySelector('[data-test-editor-post-status]').textContent})), before);
            assert.equal(await page.evaluate(blur => blur ? document.activeElement === document.body : document.activeElement.matches('[contenteditable=true]'), blur), true,
                'Completion stole deliberate editor focus');
            // Native status changes after the action must not remove its result either.
            await page.evaluate(() => {document.querySelector('[data-test-editor-post-status]').textContent = 'Published';});
            await terminal(page, panel, label, code === 503 ? 'تعذّر تأكيد الإجراء' : status === 'failed' ? 'فشل الإجراء' : label === 'like' ? 'تم نشر' : 'تم حذف');
        } finally {
            await page.evaluate(() => {
                const f = window.feedbackFixture;
                XMLHttpRequest.prototype.open = f.open; XMLHttpRequest.prototype.send = f.send;
                window.fetch = f.fetch;
            });
        }
    }
    console.log('PASS: delayed action success/failure preserves dirty title/body, route, native status and deliberate focus');
}

export async function checkLoading(task, ids, screenshot) {
    const page = task.page('p1');
    await page.goto('http://localhost:19080/ghost/#/pages/');
    await page.reload();
    await page.waitForSelector(`li[data-test-post-id="${ids.page}"]`);
    await page.evaluate(id => {
        window.feedbackLoading = {fetch: window.fetch};
        window.fetch = async (url, options) => {
            const response = await window.feedbackLoading.fetch.call(window, url, options);
            if (String(url) === `/ghost/epinews-feedback/${id}/` && !options?.method)
                return new Promise(resolve => {window.feedbackLoading.release = () => resolve(response);});
            return response;
        };
        location.hash = '#/editor/post/' + id;
    }, ids.managed);
    await page.waitForFunction(() => !!window.feedbackLoading.release);
    assert.deepEqual(await page.evaluate(() => {
        const p = document.querySelector('#epinews-feedback');
        return {visible: !p.hidden, busy: p.getAttribute('aria-busy'), message: p.querySelector('[role=status]').textContent,
            disabled: [...p.querySelectorAll('[data-label]')].every(b => b.disabled), selected: !!p.querySelector('[aria-pressed=true]')};
    }), {visible: true, busy: 'true', message: 'جارٍ تحميل التقييم…', disabled: true, selected: false});
    if (screenshot) await page.screenshot({path: screenshot});
    await page.evaluate(() => {window.feedbackLoading.release(); window.fetch = window.feedbackLoading.fetch;});
    await page.waitForSelector('#epinews-feedback[aria-busy=false]');
    for (const route of [`#/editor/post/${ids.other}`, `#/editor/page/${ids.page}`]) {
        await page.evaluate(route => {location.hash = route;}, route);
        await page.waitForSelector('[data-test-editor-title-input]');
        await page.waitForFunction(() => !document.querySelector('#epinews-feedback:not([hidden])'));
    }
    console.log('PASS: real GET eligibility/loading; unmanaged drafts and Pages stay hidden');
}

export async function checkListEligibility(task, ids) {
    const page = task.page('p1');
    await page.goto('http://localhost:19080/ghost/#/pages/');
    await page.reload();
    await page.waitForSelector(`li[data-test-post-id="${ids.page}"]`);
    await page.evaluate(ids => {
        window.feedbackEligibilityCheck = {fetch: window.fetch, pending: {}};
        window.fetch = async (url, options) => {
            const response = await window.feedbackEligibilityCheck.fetch.call(window, url, options);
            const id = [ids.managed, ids.other].find(id => String(url) === `/ghost/epinews-feedback/${id}/eligibility/`);
            if (id) return new Promise(resolve => {window.feedbackEligibilityCheck.pending[id] = {status: response.status, release: () => resolve(response)};});
            return response;
        };
        location.hash = '#/posts/?type=draft';
    }, ids);
    try {
        await page.waitForFunction(ids => [ids.managed, ids.other].every(id => window.feedbackEligibilityCheck.pending[id]), ids);
        assert.deepEqual(await page.evaluate(ids => [ids.managed, ids.other].map(id => {
            const p = document.querySelector(`li[data-test-post-id="${id}"] .epinews-feedback-list`);
            return {status: window.feedbackEligibilityCheck.pending[id].status, hidden: p?.hidden, width: p?.getBoundingClientRect().width};
        }), ids), [{status: 200, hidden: true, width: 0}, {status: 404, hidden: true, width: 0}]);
        await page.evaluate(() => {for (const p of Object.values(window.feedbackEligibilityCheck.pending)) p.release();});
        await page.waitForSelector(`li[data-test-post-id="${ids.managed}"] .epinews-feedback-list [data-label=like]:not([disabled])`);
        await page.waitForFunction(id => !document.querySelector(`li[data-test-post-id="${id}"] .epinews-feedback-list`), ids.other);
    } finally {
        await page.evaluate(() => {window.fetch = window.feedbackEligibilityCheck.fetch; for (const p of Object.values(window.feedbackEligibilityCheck.pending)) p.release();});
    }
    console.log('PASS: list actions hidden until real native/managed eligibility');
}

export async function checkList(task, ids, screenshots) {
    const page = task.page('p1');
    await checkListEligibility(task, ids);
    await checkPriorActions(page, ids, true);
    for (const width of [1440, 390]) {
        await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
        for (const [label, status, expected, code] of [['like', 'published', 'تم نشر', 200], ['ignore', 'deleted', 'تم حذف', 200],
            ['like', 'uncertain', 'غير مؤكدة', 200], ['ignore', 'failed', 'فشل الإجراء', 200], ['like', 'published', 'تعذّر تأكيد الإجراء', 503]]) {
            const panel = await fixture(page, ids, {list: true, label, status, code});
            const before = await page.fetch(`/ghost/api/admin/posts/${ids.managed}/?formats=lexical`);
            assert.equal(before.status, 200);
            assert.equal(await page.evaluate(panel => document.querySelector(panel).nextElementSibling.matches('a.gh-post-list-button:has(.gh-post-list-cta.edit)'), panel), true);
            const layout = await page.evaluate(panel => ({overflow: document.documentElement.scrollWidth > innerWidth,
                controls: [...document.querySelectorAll(`${panel} [data-label]`)].map(b => {
                    const r = b.getBoundingClientRect(); return {width: r.width, height: r.height};
                }), copy: [...document.querySelectorAll(`${panel} [data-label]`)].map(b => b.title)}), panel);
            assert.equal(layout.overflow, false); assert(layout.controls.every(r => r.width >= 44 && r.height >= 44));
            assert(layout.copy[0].includes('نشر النسخة المحفوظة')); assert(layout.copy[1].includes('حذف المسودة نهائيًا'));
            await page.focus(`${panel} [data-label=${label}]`);
            await page.keyboard.press(label === 'like' ? 'Enter' : 'Space');
            await terminal(page, panel, label, expected);
            await page.evaluate(id => {document.querySelector(`li[data-test-post-id="${id}"] .gh-content-entry-status > .draft`).className = 'published';}, ids.managed);
            await terminal(page, panel, label, expected);
            assert.deepEqual(await page.evaluate(id => ({hash: location.hash, editor: !!document.querySelector('.gh-editor'),
                selected: !!document.querySelector(`li[data-test-post-id="${id}"][aria-selected=true]`)}), ids.managed),
            {hash: '#/posts?type=draft', editor: false, selected: false});
            const after = await page.fetch(`/ghost/api/admin/posts/${ids.managed}/?formats=lexical`);
            assert.deepEqual(JSON.parse(after.body).posts[0], JSON.parse(before.body).posts[0], 'Fixture action touched real draft');
            if (screenshots && status === 'failed') await page.screenshot({path: `${screenshots}/feedback-list-${width}.png`});
        }
    }
    console.log('PASS: list historical same-label actions, Enter/Space, terminal success/failure persistence, unchanged draft and mobile targets');
}
