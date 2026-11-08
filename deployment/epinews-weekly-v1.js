/* Operate contract: hand off a saved weekly draft to native Ghost editing.
 * Ghost controls and typography, RTL, one explicit action; no parallel editor.
 * Enter from the post list, close other editors, freeze this issue, then edit.
 * Loading, session failure, conflict and uncertain outcomes remain recoverable.
 * Mobile actions wrap; conversion never publishes or changes individual news.
 */
(() => {
    'use strict';
    const start = document.querySelector('[data-weekly-id]');
    if (start) {
        const id = start.dataset.weeklyId;
        const status = start.querySelector('[data-status]');
        const takeover = start.querySelector('[data-takeover]');
        const refresh = start.querySelector('[data-refresh]');
        const confirm = start.querySelector('[data-confirm]');
        const open = start.querySelector('[data-open]');
        let saved = null;
        let busy = false;
        function controls() {
            takeover.disabled = busy || !confirm.checked || saved?.mode !== 'automatic' || !saved.convertible;
            refresh.disabled = busy;
            confirm.disabled = busy;
            start.setAttribute('aria-busy', String(busy));
        }
        async function load(convert = false) {
            if (busy) return;
            busy = true;
            status.setAttribute('role', 'status');
            status.textContent = convert ? 'جارٍ تفعيل التحرير اليدوي…' : 'جارٍ تحميل الحالة المحفوظة…';
            controls();
            try {
                const response = await fetch(`/ghost/epinews-weekly/${id}/${convert ? '' : 'state/'}`, {
                    credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(convert ? 50000 : 15000),
                    ...(convert ? {method: 'POST', headers: {'Content-Type': 'application/json'},
                        body: JSON.stringify({action: 'takeover', updated_at: saved.updated_at})} : {})
                });
                if (!response.ok) throw new Error(String(response.status));
                const value = await response.json();
                if (value.ghost_post_id !== id || !['automatic', 'manual', 'uncertain'].includes(value.mode) ||
                    typeof value.convertible !== 'boolean' || typeof value.title !== 'string' || typeof value.updated_at !== 'string') throw new Error('state');
                saved = value;
                start.querySelector('[data-title]').textContent = value.title;
                takeover.hidden = confirm.closest('label').hidden = value.mode !== 'automatic';
                open.hidden = value.mode !== 'manual';
                status.textContent = value.mode === 'manual' ? 'التحرير اليدوي مفعّل. افتح محرر Ghost لتعديل المحتوى؛ الحفظ لا ينشر المسودة.' :
                    value.mode === 'uncertain' ? 'توقف التحديث التلقائي، لكن تحويل المحتوى لم يتأكد. حدّث الحالة للتحقق؛ لا يُعاد التحويل تلقائيًا.' :
                    !value.convertible ? 'تحتوي المسودة على تعديلات أو عملية معلّقة لا تسمح بالتحويل الآمن. افتحها في Ghost للمراجعة.' :
                    'المسودة جاهزة للتحويل. يتوقف التحديث التلقائي لهذا العدد عند تفعيل التحرير اليدوي.';
                if (convert && value.mode === 'manual') location.assign(open.href);
            } catch (error) {
                status.setAttribute('role', 'alert');
                status.textContent = error.message === '401' ? 'انتهت جلسة الدخول. سجّل الدخول في Ghost ثم حدّث الحالة.' :
                    error.message === '409' ? 'تغيّرت المسودة أو تُحدّث الآن. حدّث الحالة وراجع آخر نسخة قبل المتابعة.' :
                    'تعذّر تأكيد الحالة. حدّث الحالة قبل أي إجراء آخر؛ لا يُعاد التحويل تلقائيًا.';
                if (convert) saved = null;
            } finally { busy = false; controls(); }
        }
        confirm.addEventListener('change', controls);
        takeover.addEventListener('click', () => { if (!takeover.disabled) load(true); });
        refresh.addEventListener('click', () => load());
        load();
        return;
    }

    let seen = new WeakSet();
    let scheduled = false;
    function sync() {
        scheduled = false;
        if (!/^#\/posts(?:\/|\?|$)/.test(location.hash)) return;
        for (const row of document.querySelectorAll('li[data-testid="posts-list-item"][data-test-post-id]')) {
            const id = row.dataset.testPostId;
            const anchor = row.querySelector('a.gh-post-list-button .gh-post-list-cta.edit')?.closest('a.gh-post-list-button');
            if (!/^[a-f0-9]{24}$/.test(id) || !anchor || !row.querySelector('.gh-content-entry-status > .draft') || seen.has(row)) continue;
            seen.add(row);
            const hash = location.hash;
            fetch(`/ghost/epinews-weekly/${id}/state/`, {credentials: 'same-origin', cache: 'no-store', signal: AbortSignal.timeout(10000)})
                .then(response => {
                    if (response.status === 404 || response.status === 403) return null;
                    if (!response.ok) throw new Error('retry');
                    return response.json();
                }).then(value => {
                    if (!value?.eligible || value.ghost_post_id !== id || !row.isConnected || location.hash !== hash || row.querySelector('.epinews-weekly-link')) return;
                    const link = document.createElement('a');
                    link.className = 'gh-btn epinews-weekly-link';
                    link.lang = 'ar'; link.dir = 'rtl';
                    link.href = `/ghost/epinews-weekly/${id}/`;
                    link.textContent = 'تحرير النشرة';
                    link.setAttribute('data-ignore-select', '');
                    link.addEventListener('click', event => event.stopPropagation());
                    anchor.before(link);
                }).catch(() => { seen.delete(row); });
        }
    }
    new MutationObserver(records => {
        if (!scheduled && records.some(record => [...record.addedNodes].some(node => node.nodeType === 1 &&
            (node.matches('[data-test-post-id]') || node.querySelector('[data-test-post-id]'))))) {
            scheduled = true; queueMicrotask(sync);
        }
    }).observe(document.body, {childList: true, subtree: true});
    window.addEventListener('hashchange', () => { seen = new WeakSet(); sync(); });
    window.addEventListener('focus', sync);
    sync();
})();
