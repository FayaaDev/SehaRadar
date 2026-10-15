/* Operate contract: shared coverage vote outside Ghost's editable document.
 * Inherit native Ghost buttons, typography and light/dark surfaces; no dashboard.
 * Arabic RTL question, two votes, clear and live persistence/retry status.
 * Wrap controls on mobile; retain focus and unsaved prose. Only saved managed
 * drafts with native edit permission qualify. SPA changes cancel stale requests.
 */
(() => {
    'use strict';
    let current = null;
    let scheduled = false;
    let observedStatus = null;
    const statusObserver = new MutationObserver(() => schedule());
    const routeId = () => /^#\/editor\/post\/([a-f0-9]{24})\/?(?:\?.*)?$/.exec(location.hash)?.[1];
    function detach() {
        if (current) { current.abort?.abort(); current.panel.remove(); current = null; }
    }
    function mount(id, anchor) {
        const panel = document.createElement('section');
        panel.id = 'epinews-feedback';
        panel.hidden = true;
        panel.lang = 'ar';
        panel.dir = 'rtl';
        panel.setAttribute('aria-labelledby', 'epinews-feedback-heading');
        panel.innerHTML = '<h2 id="epinews-feedback-heading">هل يستحق هذا الخبر التغطية؟</h2>' +
            '<div class="epinews-feedback-actions"><button type="button" class="gh-btn" data-label="like" aria-pressed="false"><span>👍 يستحق</span></button>' +
            '<button type="button" class="gh-btn" data-label="ignore" aria-pressed="false"><span>👎 لا يستحق</span></button>' +
            '<button type="button" class="gh-btn" data-label="clear" hidden><span>إزالة التقييم</span></button></div>' +
            '<p>يؤثر تقييمك على اختيار الأخبار القادمة، ولا يغيّر هذه المسودة.</p>' +
            '<div class="epinews-feedback-state"><span role="status" aria-live="polite"></span>' +
            '<button type="button" class="gh-btn" data-retry hidden><span>إعادة المحاولة</span></button></div>';
        anchor.before(panel);
        const state = current = {id, panel, label: null, busy: false, eligible: false, loaded: false, retry: null, failed: false};
        // Ghost's editor-level Enter shortcut must not consume native button activation.
        for (const type of ['keydown', 'keypress', 'keyup']) panel.addEventListener(type, event => {
            if (event.target.closest('button') && ['Enter', ' '].includes(event.key)) event.stopPropagation();
        });
        panel.addEventListener('click', event => {
            const button = event.target.closest('button');
            if (!button || state.busy) return;
            if (button.hasAttribute('data-retry')) request(state, state.retry);
            else if (button.dataset.label) request(state, button.dataset.label);
        });
        request(state, null);
    }
    function render(state, message, failed = false) {
        state.panel.setAttribute('aria-busy', String(state.busy));
        state.panel.querySelector('[role=status]').textContent = message;
        for (const button of state.panel.querySelectorAll('[data-label]')) {
            button.disabled = state.busy || !state.loaded;
            if (button.dataset.label !== 'clear') button.setAttribute('aria-pressed', String(button.dataset.label === state.label));
            if (button.dataset.label === 'clear') button.hidden = !state.label;
        }
        state.panel.querySelector('[data-retry]').hidden = !failed;
        state.panel.querySelector('[data-retry]').disabled = state.busy;
    }
    async function request(state, label, quiet = false) {
        if (current !== state || state.busy) return;
        state.busy = true;
        state.abort = new AbortController();
        const timeout = setTimeout(() => state.abort.abort(), 10000);
        const focused = state.panel.contains(document.activeElement) ? document.activeElement.closest('button') : null;
        let focusMoved = false;
        const trackFocus = event => {
            if (event.target !== focused) focusMoved = true;
        };
        const trackPointer = event => {
            if (event.target.closest('button') !== focused) focusMoved = true;
        };
        document.addEventListener('focusin', trackFocus);
        document.addEventListener('pointerdown', trackPointer, true);
        const canRecoverFocus = () => focused && !focusMoved &&
            (document.activeElement === document.body || (document.activeElement === focused && focused.disabled));
        render(state, quiet ? state.panel.querySelector('[role=status]').textContent :
            label ? 'جارٍ حفظ التقييم…' : 'جارٍ تحميل التقييم…');
        async function read(eligibility = false) {
            const response = await fetch(`/ghost/epinews-feedback/${state.id}/${eligibility ? 'eligibility/' : ''}`, {
                credentials: 'same-origin', cache: 'no-store', signal: state.abort.signal,
                ...(label && !eligibility ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({label})} : {})
            });
            if (current !== state || routeId() !== state.id) throw new Error('stale');
            if ([403, 404].includes(response.status)) { detach(); throw new Error('stale'); }
            if (response.status === 401) throw new Error('session');
            if (!response.ok) throw new Error('retry');
            const value = await response.json();
            if (current !== state || routeId() !== state.id) throw new Error('stale');
            return value;
        }
        try {
            if (!state.eligible) {
                const eligibility = await read(true);
                if (eligibility.eligible !== true) throw new Error('retry');
                state.eligible = true;
                state.panel.hidden = false;
                render(state, 'جارٍ تحميل التقييم…');
            }
            const value = await read();
            if (![null, 'like', 'ignore'].includes(value.label)) throw new Error('retry');
            const recoverFocus = canRecoverFocus();
            state.label = value.label;
            state.panel.hidden = false;
            state.loaded = true;
            state.busy = false;
            state.retry = null;
            state.failed = false;
            render(state, label ? 'تم حفظ التقييم.' : value.label ? 'التقييم المحفوظ.' : 'لم يُسجّل تقييم بعد.');
            if (recoverFocus) state.panel.querySelector(`[data-label="${focused.dataset.label === 'clear' ? 'like' : focused.dataset.label || state.label || 'like'}"]`)?.focus({preventScroll: true});
        } catch (err) {
            if (current !== state || routeId() !== state.id) return;
            const recoverFocus = canRecoverFocus();
            state.busy = false;
            state.retry = label;
            state.failed = true;
            state.panel.hidden = !state.eligible;
            if (err.message === 'session') state.loaded = false;
            render(state, err.message === 'session' ? 'انتهت جلسة الدخول. سجّل الدخول في Ghost ثم أعد المحاولة.' :
                'تعذّر تحميل أو حفظ التقييم. أعد المحاولة.', true);
            if (recoverFocus) state.panel.querySelector('[data-retry]').focus({preventScroll: true});
        } finally {
            clearTimeout(timeout);
            document.removeEventListener('focusin', trackFocus);
            document.removeEventListener('pointerdown', trackPointer, true);
        }
    }
    function sync() {
        scheduled = false;
        const id = routeId();
        const anchor = document.querySelector('.gh-editor .gh-editor-title-container');
        const status = document.querySelector('[data-test-editor-post-status]');
        if (status !== observedStatus) {
            statusObserver.disconnect();
            observedStatus = status;
            if (status) statusObserver.observe(status, {childList: true, subtree: true, characterData: true});
        }
        const draft = status && /^\s*Draft\b/.test(status.textContent);
        if (!id || !anchor || !draft) { detach(); return; }
        if (current && (current.id !== id || !current.panel.isConnected)) detach();
        if (!current) mount(id, anchor);
    }
    function schedule() {
        if (!scheduled) { scheduled = true; queueMicrotask(sync); }
    }
    // Observe attachment and native status only; ignore all editable-document and
    // overlay mutations. Never read article text, Ember models or editor internals.
    new MutationObserver(records => {
        if (records.some(record => {
            const target = record.target.nodeType === 1 ? record.target : record.target.parentElement;
            return !target?.closest('#epinews-feedback,[contenteditable],.gh-editor-title') &&
            (target?.closest('[data-test-editor-post-status]') || [...record.addedNodes, ...record.removedNodes].some(node =>
                node.nodeType === 1 && (node.matches('.gh-editor,.gh-editor-title-container,[data-test-editor-post-status]') ||
                node.querySelector('.gh-editor,.gh-editor-title-container,[data-test-editor-post-status]'))));
        })) schedule();
    }).observe(document.body, {childList: true, subtree: true});
    window.addEventListener('hashchange', () => { detach(); schedule(); });
    window.addEventListener('focus', () => { sync(); if (current && (!current.failed || !current.eligible)) request(current, null, true); });
    // External status changes/session expiry are revalidated without touching editor state.
    setInterval(() => { sync(); if (current && (!current.failed || !current.eligible)) request(current, null, true); }, 15000);
    sync();
})();
