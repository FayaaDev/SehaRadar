// ego-browser nodejs -e 'const t=await taskSpace(<existing-space>); const {check}=await import("file://<repo>/tests/newsletter/check_feedback_browser.mjs"); await check(t,{managed:...,other:...,page:...,author:...},"<repo>/.uizze/review");'
import assert from 'node:assert/strict';

// Hold actual bridge responses, rather than fabricated success, while the editor
// receives real focus/typing events. Run before the full browser checks.
export async function checkDelayedFocus(task, id) {
    const page = task.page('p1');
    await page.cdp('Network.enable');
    await page.cdp('Network.setCacheDisabled', {cacheDisabled: true});
    await page.goto(`http://localhost:19080/ghost/#/editor/post/${id}`);
    await page.reload();
    await page.waitForSelector('#epinews-feedback:not([hidden])');
    await page.waitForSelector('#epinews-feedback [data-label=like]:not([disabled])');
    await page.evaluate(() => {
        window.feedbackDelay = {fetch: window.fetch};
        window.fetch = async (url, options) => {
            const response = await window.feedbackDelay.fetch.call(window, url, options);
            if (String(url).includes('/epinews-feedback/') && options?.method === 'POST') {
                return new Promise(resolve => {window.feedbackDelay.release = () => resolve(response);});
            }
            return response;
        };
    });
    const editor = '[data-secondary-instance=false] [contenteditable=true]';
    await page.click('#epinews-feedback [data-label=like]');
    await page.waitForFunction(() => !!window.feedbackDelay.release);
    await page.focus(editor);
    await page.keyboard.insertText(' استمرار الكتابة أثناء حفظ التقييم');
    const typed = await page.evaluate(() => document.activeElement.textContent);
    await page.evaluate(() => window.feedbackDelay.release());
    await page.waitForSelector('#epinews-feedback[aria-busy=false] [data-label=like][aria-pressed=true]');
    assert.equal(await page.evaluate(() => document.activeElement.matches('[contenteditable=true]')), true,
        'Delayed feedback completion stole article focus');
    await page.keyboard.insertText(' وتستمر الكتابة بعد اكتمال الحفظ');
    assert.equal(await page.evaluate(() => document.activeElement.textContent.length), typed.length + ' وتستمر الكتابة بعد اكتمال الحفظ'.length);
    assert.equal(await page.evaluate(() => document.activeElement.textContent.includes(' وتستمر الكتابة بعد اكتمال الحفظ')), true);
    await page.evaluate(() => {window.fetch = window.feedbackDelay.fetch;});
    console.log('PASS: delayed real feedback response preserves article focus and uninterrupted typing');
    for (const mode of ['failure', 'refresh', 'moved-then-blurred']) {
        await page.reload();
        await page.waitForSelector('#epinews-feedback [data-label=like]:not([disabled])');
        await page.focus('#epinews-feedback [data-label=like]');
        await page.waitForSelector('#epinews-feedback [data-label=like]:not([disabled])');
        await page.evaluate(mode => {
            window.feedbackDelay = {fetch: window.fetch};
            window.fetch = async (url, options) => {
                if (String(url).includes('/epinews-feedback/') && !String(url).includes('/eligibility/') &&
                    (mode === 'refresh' ? !options?.method : options?.method === 'POST')) {
                    const response = mode === 'failure' ? new Response('', {status: 503}) :
                        await window.feedbackDelay.fetch.call(window, url, options);
                    return new Promise(resolve => {window.feedbackDelay.release = () => resolve(response);});
                }
                return window.feedbackDelay.fetch.call(window, url, options);
            };
        }, mode);
        if (mode === 'refresh') {
            await page.evaluate(() => window.dispatchEvent(new Event('focus')));
            assert.equal(await page.evaluate(() => document.activeElement.disabled), false,
                'Background refresh disabled the focused voting button');
            await page.focus(editor);
            await page.evaluate(() => window.dispatchEvent(new Event('focus')));
        }
        else await page.click('#epinews-feedback [data-label=like]');
        await page.waitForFunction(() => !!window.feedbackDelay.release);
        await page.focus(editor);
        await page.keyboard.insertText(` كتابة متواصلة ${mode}`);
        const pendingText = await page.evaluate(() => document.activeElement.textContent);
        if (mode === 'moved-then-blurred') await page.evaluate(() => document.activeElement.blur());
        await page.evaluate(() => window.feedbackDelay.release());
        await page.waitForSelector('#epinews-feedback[aria-busy=false]');
        if (mode === 'moved-then-blurred') {
            assert.equal(await page.evaluate(() => document.activeElement === document.body), true,
                'Completion restored focus after a deliberate move followed by blur');
        } else {
            assert.equal(await page.evaluate(() => document.activeElement.matches('[contenteditable=true]')), true, mode);
            assert.equal(await page.evaluate(() => document.activeElement.textContent), pendingText, mode);
            await page.keyboard.insertText(' نص بعد الاستجابة');
            assert.equal(await page.evaluate(() => document.activeElement.textContent.length), pendingText.length + ' نص بعد الاستجابة'.length, mode);
        }
        await page.evaluate(() => {window.fetch = window.feedbackDelay.fetch;});
        console.log('PASS: delayed response cannot reclaim deliberate article focus', mode);
    }
}

export async function checkLoading(task, ids, screenshot) {
    const page = task.page('p1');
    await page.goto('http://localhost:19080/ghost/#/posts/');
    await page.waitForFunction(() => !document.querySelector('.gh-editor'));
    await page.evaluate(id => {
        window.feedbackLoading = {fetch: window.fetch, reads: []};
        window.fetch = async (url, options) => {
            const response = await window.feedbackLoading.fetch.call(window, url, options);
            if (String(url).includes('/epinews-feedback/')) {
                window.feedbackLoading.reads.push({url: String(url), status: response.status});
                if (String(url) === `/ghost/epinews-feedback/${id}/` && !options?.method) {
                    return new Promise(resolve => {window.feedbackLoading.release = () => resolve(response);});
                }
            }
            return response;
        };
        location.hash = '#/editor/post/' + id;
    }, ids.managed);
    await page.waitForFunction(() => !!window.feedbackLoading.release);
    const loading = await page.evaluate(() => {
        const panel = document.querySelector('#epinews-feedback');
        return {visible: !!panel && !panel.hidden, busy: panel?.getAttribute('aria-busy'),
            message: panel?.querySelector('[role=status]').textContent,
            disabled: [...panel.querySelectorAll('[data-label]')].every(button => button.disabled),
            selected: !!panel.querySelector('[aria-pressed=true]')};
    });
    assert.equal(loading.visible, true, 'Eligible draft loading status remained hidden');
    assert.equal(loading.busy, 'true');
    assert.equal(loading.message, 'جارٍ تحميل التقييم…');
    assert.equal(loading.disabled, true); assert.equal(loading.selected, false);
    if (screenshot) await page.screenshot({path: screenshot});
    await page.evaluate(() => window.feedbackLoading.release());
    await page.waitForSelector('#epinews-feedback[aria-busy=false]');
    await page.goto(`http://localhost:19080/ghost/#/editor/post/${ids.other}`);
    await page.waitForFunction(id => window.feedbackLoading.reads.some(read =>
        read.url.includes(id) && read.status === 404), ids.other);
    assert.equal(await page.evaluate(() => !!document.querySelector('#epinews-feedback:not([hidden])')), false);
    await page.goto(`http://localhost:19080/ghost/#/editor/page/${ids.page}`);
    await page.waitForSelector('[data-test-editor-title-input]');
    assert.equal(await page.evaluate(() => !!document.querySelector('#epinews-feedback:not([hidden])')), false);
    await page.evaluate(() => {window.fetch = window.feedbackLoading.fetch;});
    console.log('PASS: real eligibility preflight exposes truthful pending vote loading; unmanaged and Pages stay hidden');
}

export async function check(task, ids, screenshots) {
    const page = task.page('p1');
    const base = 'http://localhost:19080';
    // Retained browser spaces may have immutable Ghost asset responses cached
    // from an earlier smoke build of this not-yet-released overlay version.
    await page.cdp('Network.enable');
    await page.cdp('Network.setCacheDisabled', {cacheDisabled: true});
    const editor = id => `${base}/ghost/#/editor/post/${id}`;
    const selected = label => page.waitForSelector(`#epinews-feedback[aria-busy="false"] [data-label="${label}"][aria-pressed="true"]`);
    await page.cdp('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
    await page.goto(editor(ids.managed));
    await page.reload();
    await page.waitForSelector('#epinews-feedback:not([hidden])');
    await page.waitForSelector('#epinews-feedback [data-label=ignore]:not([disabled])');
    await page.focus('#epinews-feedback [data-label=ignore]');
    await page.waitForSelector('#epinews-feedback [data-label=ignore]:not([disabled])');
    await page.keyboard.press('Enter');
    await selected('ignore');
    assert.equal(await page.evaluate(() => document.activeElement.dataset.label), 'ignore');
    await page.reload();
    await selected('ignore');
    await page.click('#epinews-feedback [data-label=clear]');
    await page.waitForFunction(() => document.querySelector('#epinews-feedback [data-label=clear]').hidden);
    await page.click('#epinews-feedback [data-label=like]');
    await selected('like');
    console.log('PASS: vote/change/clear/reload and Enter keyboard activation');
    // Hold native autosave requests only in this browser check, proving dirty text
    // and the editor's dirty status survive voting. Overlay itself never intercepts.
    await page.evaluate(() => {
        window.feedbackCheck = {fetch: window.fetch, open: XMLHttpRequest.prototype.open, send: XMLHttpRequest.prototype.send, writes: []};
        XMLHttpRequest.prototype.open = function(method, url, ...args) {
            this.feedbackURL = String(url); this.feedbackMethod = method;
            return window.feedbackCheck.open.call(this, method, url, ...args);
        };
        XMLHttpRequest.prototype.send = function(...args) {
            if (/\/ghost\/api\/admin\/posts\//.test(this.feedbackURL) && this.feedbackMethod === 'PUT') {
                window.feedbackCheck.writes.push(this.feedbackURL); return;
            }
            return window.feedbackCheck.send.apply(this, args);
        };
    });
    await page.fill('[data-test-editor-title-input]', 'نص غير محفوظ — يجب أن يبقى بعد التقييم');
    await page.waitForFunction(() => window.feedbackCheck.writes.length > 0 &&
        document.querySelector('[data-test-editor-post-status]').textContent.trim() === 'Saving...');
    const dirty = await page.evaluate(() => ({title: document.querySelector('.gh-editor-title').value,
        body: document.querySelector('[contenteditable=true]').innerHTML,
        status: document.querySelector('[data-test-editor-post-status]').textContent.trim()}));
    await page.click('#epinews-feedback [data-label=ignore]');
    await selected('ignore');
    assert.deepEqual(await page.evaluate(() => ({title: document.querySelector('.gh-editor-title').value,
        body: document.querySelector('[contenteditable=true]').innerHTML,
        status: document.querySelector('[data-test-editor-post-status]').textContent.trim()})), dirty);
    console.log('PASS: voting preserves native dirty state and editor text');
    // Fail one feedback write; no optimistic success, then keyboard retry persists.
    await page.evaluate(() => {
        const original = window.feedbackCheck.fetch;
        let fail = true;
        window.fetch = (...args) => {
            if (fail && String(args[0]).includes('/epinews-feedback/') && args[1]?.method === 'POST') {
                fail = false; return Promise.resolve(new Response('', {status: 503}));
            }
            return original.call(window, ...args);
        };
    });
    await page.click('#epinews-feedback [data-label=like]');
    await page.waitForSelector('#epinews-feedback [data-retry]:not([hidden])');
    assert.equal(await page.evaluate(() => document.querySelector('[data-label=ignore]').getAttribute('aria-pressed')), 'true');
    await page.focus('#epinews-feedback [data-retry]');
    await page.waitForSelector('#epinews-feedback [data-retry]:not([disabled])');
    await page.keyboard.press('Enter');
    await selected('like');
    console.log('PASS: failed write retains saved vote and keyboard retry persists');
    // Native logout expires the session without navigating or losing dirty prose.
    assert.equal((await page.fetch('/ghost/api/admin/session/', {method: 'DELETE'})).status, 204);
    await page.click('#epinews-feedback [data-label=ignore]');
    await page.waitForFunction(() => document.querySelector('#epinews-feedback [role=status]').textContent.includes('انتهت جلسة'));
    assert.equal(await page.evaluate(() => document.querySelector('.gh-editor-title').value), dirty.title);
    assert.equal((await page.fetch('/ghost/api/admin/session/', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({username: 'owner@example.test', password: 'GhostSmoke-LocalOnly-20261012!'})})).status, 201);
    await page.click('#epinews-feedback [data-retry]');
    await selected('ignore');
    console.log('PASS: native session expiry/relogin/retry preserves text');
    assert.equal(await page.evaluate(() => document.querySelector('.gh-editor-title').value), dirty.title);
    await page.evaluate(() => {
        window.fetch = window.feedbackCheck.fetch;
        XMLHttpRequest.prototype.open = window.feedbackCheck.open;
        XMLHttpRequest.prototype.send = window.feedbackCheck.send;
    });
    // Reload discards synthetic unsaved title; later checks leave no editor edits.
    await page.reload();
    await selected('ignore');
    // Delay an A response beyond SPA navigation to B. Intentionally ignore abort
    // in the test double, exercising the generation/identity check as well.
    await page.evaluate(id => {
        window.feedbackCheck = {fetch: window.fetch};
        window.fetch = (url, options) => {
            if (String(url).includes(`/epinews-feedback/${id}/`) && options?.method === 'POST') {
                window.feedbackCheck.signal = options.signal;
                return new Promise(resolve => {window.feedbackCheck.resolve = resolve;});
            }
            return window.feedbackCheck.fetch.call(window, url, options);
        };
    }, ids.managed);
    await page.click('#epinews-feedback [data-label=like]');
    await page.evaluate(id => {location.hash = '#/editor/post/' + id;}, ids.author);
    await page.waitForFunction(id => location.hash.includes(id) && document.querySelector('#epinews-feedback:not([hidden]) [aria-pressed=true]'), ids.author);
    assert.equal(await page.evaluate(() => window.feedbackCheck.signal.aborted), true);
    await page.evaluate(() => {window.feedbackCheck.resolve(new Response(JSON.stringify({label: 'like', event_id: 999999}), {status: 200}));});
    await page.waitForFunction(() => document.querySelector('#epinews-feedback [data-label=ignore]').getAttribute('aria-pressed') === 'true');
    await page.evaluate(() => {window.fetch = window.feedbackCheck.fetch;});
    for (const route of [editor(ids.other), `${base}/ghost/#/editor/page/${ids.page}`, `${base}/ghost/#/editor/post`]) {
        await page.goto(route);
        await page.waitForSelector('[data-test-editor-title-input]');
        await page.waitForFunction(() => !document.querySelector('#epinews-feedback:not([hidden])'));
    }
    await page.goto(editor(ids.managed));
    await selected('ignore');
    // Real publish/schedule mutations from another native-session request must
    // revoke eligibility even when this editor's DOM is stale.
    for (const status of ['scheduled', 'published']) {
        const r = await page.fetch(`/ghost/api/admin/posts/${ids.managed}/`);
        const post = JSON.parse(r.body).posts[0];
        const update = await page.fetch(`/ghost/api/admin/posts/${ids.managed}/`, {method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({posts: [{updated_at: post.updated_at, status, ...(status === 'scheduled' ? {published_at: '2030-01-01T12:00:00.000Z'} : {})}]})});
        assert.equal(update.status, 200);
        await page.evaluate(() => document.querySelector('#epinews-feedback [data-label=like]')?.click());
        await page.waitForFunction(() => !document.querySelector('#epinews-feedback'));
        const latest = JSON.parse((await page.fetch(`/ghost/api/admin/posts/${ids.managed}/`)).body).posts[0];
        assert.equal((await page.fetch(`/ghost/api/admin/posts/${ids.managed}/`, {method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({posts: [{updated_at: latest.updated_at, status: 'draft'}]})})).status, 200);
        await page.reload();
        await selected('ignore');
    }
    if (ids.delete) {
        await page.goto(editor(ids.delete));
        await page.waitForSelector('#epinews-feedback:not([hidden])');
        await page.waitForSelector('#epinews-feedback [data-label=like]:not([disabled])');
        assert.equal((await page.fetch(`/ghost/api/admin/posts/${ids.delete}/`, {method: 'DELETE'})).status, 204);
        await page.evaluate(() => document.querySelector('#epinews-feedback [data-label=like]')?.click());
        await page.waitForFunction(() => !document.querySelector('#epinews-feedback'));
        await page.goto(editor(ids.managed));
        await selected('ignore');
        console.log('PASS: deletion of the open managed draft revokes panel eligibility');
    }
    for (const width of [1440, 390]) {
        await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
        const layout = await page.evaluate(() => ({overflow: document.documentElement.scrollWidth > innerWidth,
            rtl: getComputedStyle(document.querySelector('#epinews-feedback')).direction,
            controls: [...document.querySelectorAll('#epinews-feedback button:not([hidden])')].map(b => b.getBoundingClientRect().height),
            editable: !!document.querySelector('#epinews-feedback').closest('[contenteditable]')}));
        assert.equal(layout.overflow, false); assert.equal(layout.rtl, 'rtl'); assert.equal(layout.editable, false);
        assert(layout.controls.every(h => h >= 44));
        await page.focus('#epinews-feedback [data-label=ignore]');
        if (screenshots) await page.screenshot({path: `${screenshots}/feedback-${width}.png`});
        console.log('PASS: RTL layout, 44px controls, no overflow and keyboard focus', width);
        await checkLoading(task, ids, screenshots && `${screenshots}/feedback-loading-${width}.png`);
        await page.goto(editor(ids.managed));
        await selected('ignore');
    }
    console.log('PASS: native editor vote/reload/change/clear, keyboard, dirty state/prose preservation, failed-save retry, native session expiry/recovery, stale cancellation, Pages/unmanaged/unsaved and real publish/schedule transitions');
}

export async function checkListEligibility(task, ids) {
    const page = task.page('p1');
    await page.cdp('Network.enable');
    await page.cdp('Network.setCacheDisabled', {cacheDisabled: true});
    await page.goto('http://localhost:19080/ghost/#/pages/');
    await page.reload();
    await page.waitForSelector(`li[data-test-post-id="${ids.page}"]`);
    await page.evaluate(ids => {
        window.feedbackEligibilityCheck = {fetch: window.fetch, pending: {}};
        window.fetch = async (url, options) => {
            const response = await window.feedbackEligibilityCheck.fetch.call(window, url, options);
            const id = [ids.managed, ids.other].find(id => String(url) === `/ghost/epinews-feedback/${id}/eligibility/`);
            if (id) return new Promise(resolve => {
                window.feedbackEligibilityCheck.pending[id] = {status: response.status, release: () => resolve(response)};
            });
            return response;
        };
        location.hash = '#/posts/?type=draft';
    }, ids);
    try {
        await page.waitForFunction(ids => [ids.managed, ids.other].every(id => window.feedbackEligibilityCheck.pending[id]), ids);
        const pending = await page.evaluate(ids => [ids.managed, ids.other].map(id => {
            const panel = document.querySelector(`li[data-test-post-id="${id}"] .epinews-feedback-list`);
            return {id, status: window.feedbackEligibilityCheck.pending[id].status,
                hidden: panel?.hidden, display: panel && getComputedStyle(panel).display,
                width: panel?.getBoundingClientRect().width};
        }), ids);
        assert.deepEqual(pending, [
            {id: ids.managed, status: 200, hidden: true, display: 'none', width: 0},
            {id: ids.other, status: 404, hidden: true, display: 'none', width: 0}
        ], 'Vote controls flashed before eligibility completed');
        await page.evaluate(id => window.feedbackEligibilityCheck.pending[id].release(), ids.other);
        await page.waitForFunction(id => !document.querySelector(`li[data-test-post-id="${id}"] .epinews-feedback-list`), ids.other);
        await page.evaluate(id => window.feedbackEligibilityCheck.pending[id].release(), ids.managed);
        await page.waitForSelector(`li[data-test-post-id="${ids.managed}"] .epinews-feedback-list [data-label=like]:not([disabled])`);
        assert.equal(await page.evaluate(id => getComputedStyle(document.querySelector(`li[data-test-post-id="${id}"] .epinews-feedback-list`)).display, ids.managed), 'flex');
        assert.equal(await page.evaluate(id => !!document.querySelector(`li[data-test-post-id="${id}"] .gh-post-list-cta.edit`), ids.other), true);
    } finally {
        await page.evaluate(() => {
            window.fetch = window.feedbackEligibilityCheck.fetch;
            for (const pending of Object.values(window.feedbackEligibilityCheck.pending)) pending.release();
        });
    }
    console.log('PASS: pending eligibility stays visually hidden; only managed drafts reveal vote controls');
}

export async function checkList(task, ids, screenshots) {
    const page = task.page('p1');
    const row = `li[data-test-post-id="${ids.managed}"]`;
    const panel = `${row} .epinews-feedback-list`;
    const button = label => `${panel} [data-label=${label}]`;
    const endpoint = `/ghost/epinews-feedback/${ids.managed}/`;
    const draftSnapshot = async () => {
        const response = await page.fetch(`/ghost/api/admin/posts/${ids.managed}/?formats=lexical`);
        assert.equal(response.status, 200);
        const {title, lexical, status, updated_at} = JSON.parse(response.body).posts[0];
        return {title, lexical, status, updated_at};
    };
    const saved = async label => {
        await page.waitForFunction(({panel, label}) => {
            const el = document.querySelector(panel);
            return el?.getAttribute('aria-busy') === 'false' &&
                [...el.querySelectorAll('[data-label]')].every(b =>
                    b.getAttribute('aria-pressed') === String(b.dataset.label === label));
        }, {panel, label});
        const response = await page.fetch(endpoint);
        assert.equal(response.status, 200, 'Authenticated bridge read failed');
        assert.equal(JSON.parse(response.body).label, label, 'List vote differs from actual saved vote');
    };
    const listOnly = async hash => {
        assert.deepEqual(await page.evaluate(row => ({hash: location.hash,
            editor: !!document.querySelector('.gh-editor, #epinews-feedback:not([hidden])'),
            selected: !!document.querySelector(`${row}[aria-selected=true], ${row}.selected, ${row}.gh-list-row-selected, ${row}.gh-post-list-selected, ${row} input:checked`)
        }), row), {hash, editor: false, selected: false});
    };
    await page.cdp('Network.enable');
    await page.cdp('Network.setCacheDisabled', {cacheDisabled: true});
    await page.cdp('Emulation.setDeviceMetricsOverride', {width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false});
    await page.goto('http://localhost:19080/ghost/#/posts/');
    await page.reload();
    await page.waitForSelector(`${panel}[aria-busy=false] [data-label=like]:not([disabled])`);
    const originalDraft = await draftSnapshot();
    const hash = await page.evaluate(() => location.hash);
    assert.equal(await page.evaluate(row => {
        const el = document.querySelector(`${row} .epinews-feedback-list`);
        return el.nextElementSibling?.matches('a.gh-post-list-button:has(.gh-post-list-cta.edit)') &&
            !!el.querySelector('[role=status]');
    }, row), true, 'Controls must immediately precede native edit action and expose live status');
    // Normalize through the real bridge so repeated runs exercise the same transitions.
    const initial = await page.fetch(endpoint);
    assert.equal(initial.status, 200);
    const previous = JSON.parse(initial.body).label;
    if (previous) { await page.click(button(previous)); await saved(null); }
    for (const label of ['like', 'ignore']) {
        await page.click(button(label));
        await saved(label);
        await listOnly(hash);
    }
    await page.click(button('ignore'));
    await saved(null);
    await page.reload();
    await saved(null);
    console.log('PASS: list mouse vote/change/toggle-clear and reload');
    await page.focus(button('like'));
    await page.waitForSelector(`${button('like')}:not([disabled])`);
    await page.keyboard.press('Enter');
    await saved('like');
    assert.equal(await page.evaluate(() => document.activeElement.dataset.label), 'like');
    await page.focus(button('ignore'));
    await page.waitForSelector(`${button('ignore')}:not([disabled])`);
    await page.keyboard.press('Space');
    await saved('ignore');
    await page.reload();
    await saved('ignore');
    await listOnly(hash);
    console.log('PASS: list Enter/Space voting and persistence');
    // A slow background read must not swallow a vote or overwrite its response.
    await page.evaluate(endpoint => {
        window.feedbackListCheck = {fetch: window.fetch};
        window.fetch = async (url, options) => {
            const response = await window.feedbackListCheck.fetch.call(window, url, options);
            if (String(url) === endpoint && !options?.method) {
                window.feedbackListCheck.signal = options.signal;
                return new Promise(resolve => {window.feedbackListCheck.release = () => resolve(response);});
            }
            return response;
        };
        document.activeElement.blur();
        window.dispatchEvent(new Event('focus'));
    }, endpoint);
    await page.waitForFunction(() => !!window.feedbackListCheck.release);
    await page.click(button('like'));
    await page.waitForSelector(`${button('like')}[aria-pressed=true]`);
    assert.equal(await page.evaluate(() => window.feedbackListCheck.signal.aborted), true);
    await page.evaluate(() => {
        window.fetch = window.feedbackListCheck.fetch;
        window.feedbackListCheck.release();
    });
    await saved('like');
    await page.click(button('ignore'));
    await saved('ignore');
    // Only the failed write is synthetic; retry and persistence use the real bridge.
    await page.evaluate(endpoint => {
        window.feedbackListCheck = {fetch: window.fetch, fail: true};
        window.fetch = (url, options) => {
            if (String(url).includes(endpoint) && options?.method === 'POST' && window.feedbackListCheck.fail) {
                window.feedbackListCheck.fail = false;
                return Promise.resolve(new Response('', {status: 503}));
            }
            return window.feedbackListCheck.fetch.call(window, url, options);
        };
    }, endpoint);
    try {
        await page.click(button('like'));
        await page.waitForSelector(`${panel} [data-retry]:not([hidden]):not([disabled])`);
        await saved('ignore');
        assert(await page.evaluate(panel => document.querySelector(`${panel} [role=status]`).textContent.trim(), panel));
        await page.focus(`${panel} [data-retry]`);
        await page.waitForSelector(`${panel} [data-retry]:not([disabled])`);
        await page.keyboard.press('Enter');
        await saved('like');
        await listOnly(hash);
    } finally {
        await page.evaluate(() => {window.fetch = window.feedbackListCheck.fetch; delete window.feedbackListCheck;});
    }
    await page.waitForSelector(`li[data-test-post-id="${ids.other}"]`);
    assert.equal(await page.evaluate(id => !!document.querySelector(`li[data-test-post-id="${id}"] .epinews-feedback-list`), ids.other), false);
    await page.evaluate(() => {location.hash = '#/pages/';});
    await page.waitForSelector(`li[data-test-post-id="${ids.page}"]`);
    assert.equal(await page.evaluate(() => !!document.querySelector('.epinews-feedback-list')), false, 'Pages received vote controls');
    for (const route of ['#/posts/', '#/posts/?type=draft', '#/posts/']) {
        await page.evaluate(route => {location.hash = route;}, route);
        await saved('like');
        assert.equal(await page.evaluate(panel => document.querySelectorAll(panel).length, panel), 1);
        assert.equal(await page.evaluate(panel => document.querySelectorAll(`${panel} [data-label]`).length, panel), 2);
    }
    for (const width of [1440, 390]) {
        await page.cdp('Emulation.setDeviceMetricsOverride', {width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: width === 390});
        await page.focus(button('like'));
        const layout = await page.evaluate(panel => ({overflow: document.documentElement.scrollWidth > innerWidth,
            controls: [...document.querySelectorAll(`${panel} [data-label]`)].map(b => {
                const r = b.getBoundingClientRect();
                return {width: r.width, height: r.height, left: r.left, right: r.right};
            })}), panel);
        assert.equal(layout.overflow, false, `Horizontal overflow at ${width}px`);
        assert.equal(layout.controls.length, 2);
        assert(layout.controls.every(r => r.width >= 44 && r.height >= 44 && r.left >= 0 && r.right <= width), `Vote targets clipped or below 44px at ${width}px`);
        await page.evaluate(endpoint => {
            window.feedbackListCheck = {fetch: window.fetch};
            window.fetch = (url, options) => String(url).includes(endpoint) && options?.method === 'POST' ?
                Promise.resolve(new Response('', {status: 503})) : window.feedbackListCheck.fetch.call(window, url, options);
        }, endpoint);
        try {
            await page.click(button('ignore'));
            await page.waitForSelector(`${panel} [data-retry]:not([hidden])`);
            const errorBounds = await page.evaluate(panel => {
                const el = document.querySelector(`${panel} .epinews-feedback-list-state`);
                const r = el.getBoundingClientRect();
                const b = el.querySelector('[data-retry]').getBoundingClientRect();
                return {left: r.left, right: r.right, retryVisible: el.contains(document.elementFromPoint(b.x + b.width / 2, b.y + b.height / 2))};
            }, panel);
            assert(errorBounds.left >= 0 && errorBounds.right <= width && errorBounds.retryVisible, `Error recovery clipped at ${width}px`);
        } finally {
            await page.evaluate(() => {window.fetch = window.feedbackListCheck.fetch; delete window.feedbackListCheck;});
        }
        await page.click(`${panel} [data-retry]`);
        await saved('ignore');
        await page.click(button('like'));
        await saved('like');
        if (screenshots) await page.screenshot({path: `${screenshots}/feedback-list-${width}.png`});
        await listOnly(hash);
    }
    assert.deepEqual(await draftSnapshot(), originalDraft, 'List voting changed the native Ghost draft');
    console.log('PASS: list real vote/change/toggle-clear/reload, keyboard, retry, placement, exclusions, SPA deduplication and 1440/390px targets');
}
