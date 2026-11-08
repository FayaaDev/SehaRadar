/* Ghost 6.67.0 only: reorder native Lexical blocks, never saved backend content. */
(() => {
    'use strict';
    const sectionTitle = 'جميع أخبار الأسبوع';
    const highlightsTitle = 'أبرز أخبار الأسبوع';
    const highlightsError = 'تعذّر ربط أبرز الأخبار بالأخبار الكاملة دون التباس. تحقّق من وجود قسم واحد وقائمة مرقّمة واحدة، ومن رابط مصدر فريد لكل خبر وعنصر؛ لم يتغيّر المحتوى.';
    const text = node => typeof node?.text === 'string' ? node.text :
        Array.isArray(node?.children) ? node.children.map(text).join('') : '';
    const isHeading = (node, tag) => ['heading', 'extended-heading'].includes(node?.type) && node.tag === tag;
    const descendants = node => [node, ...(Array.isArray(node?.children) ? node.children.flatMap(descendants) : [])];
    function sourceUrl(node) {
        const links = descendants(node).filter(child => child?.type === 'link');
        const urls = new Set(links.map(link => link.url));
        if (urls.size !== 1 || links.some(link => typeof link.url !== 'string' || !link.url.trim())) {
            throw new Error('highlights');
        }
        return links[0].url;
    }
    function groupArticles(value) {
        const nodes = value?.root?.children;
        if (!Array.isArray(nodes)) throw new Error('structure');
        const headings = nodes.map((node, index) => isHeading(node, 'h2') &&
            text(node).trim() === sectionTitle ? index : -1).filter(index => index >= 0);
        if (headings.length !== 1) throw new Error('section');
        const start = headings[0];
        let end = nodes.findIndex((node, index) => index > start && isHeading(node, 'h2'));
        if (end < 0) end = nodes.length;
        const starts = [];
        for (let index = start + 1; index < end; index++) {
            if (isHeading(nodes[index], 'h3')) starts.push(index);
        }
        if (!starts.length || starts.some(index => !text(nodes[index]).trim())) throw new Error('articles');
        // shortcut: each top-level H3 is an article; inner H3s need manual native editing.
        const imageFirst = nodes[starts[0] - 1]?.type === 'image';
        if (imageFirst && starts.some(index => nodes[index - 1]?.type !== 'image')) throw new Error('image-layout');
        if (!imageFirst && starts.slice(1).some(index => nodes[index - 1]?.type === 'image')) throw new Error('image-layout');
        const boundaries = starts.map(index => {
            if (imageFirst) while (index > start + 1 && nodes[index - 1]?.type === 'image') index--;
            return index;
        });
        return {prefix: nodes.slice(0, boundaries[0]), suffix: nodes.slice(end),
            articles: starts.map((index, position) => ({title: text(nodes[index]).trim(),
                nodes: nodes.slice(boundaries[position], boundaries[position + 1] ?? end)}))};
    }
    function reorder(value, index, direction) {
        const {prefix, suffix, articles} = groupArticles(value);
        const target = index + direction;
        if (!Number.isInteger(index) || ![-1, 1].includes(direction) || index < 0 || index >= articles.length ||
            target < 0 || target >= articles.length) throw new Error('range');
        [articles[index], articles[target]] = [articles[target], articles[index]];
        const nodes = value.root.children;
        const sections = nodes.map((node, position) => isHeading(node, 'h2') &&
            text(node).trim() === highlightsTitle ? position : -1).filter(position => position >= 0);
        if (sections.length) {
            const start = sections[0];
            const end = nodes.findIndex((node, position) => position > start && isHeading(node, 'h2'));
            if (sections.length !== 1 || end < 0 || start >= prefix.length) throw new Error('highlights');
            const lists = nodes.slice(start + 1, end).flatMap(descendants).filter(node => node?.type === 'list');
            const list = lists[0];
            if (lists.length !== 1 || list.tag !== 'ol' || !Array.isArray(list.children) ||
                list.children.some(item => item?.type !== 'listitem')) throw new Error('highlights');
            const order = articles.map(article => sourceUrl(article.nodes.find(node => isHeading(node, 'h3'))));
            if (new Set(order).size !== order.length) throw new Error('highlights');
            const items = new Map();
            for (const item of list.children) {
                const url = sourceUrl(item);
                if (!order.includes(url) || items.has(url)) throw new Error('highlights');
                items.set(url, item);
            }
            // Lexical derives displayed ordinals from list.start when parsing.
            const sorted = {...list, children: order.filter(url => items.has(url))
                .map((url, position) => ({...items.get(url), value: list.start + position}))};
            const replace = node => {
                if (node === list) return sorted;
                if (!Array.isArray(node?.children)) return node;
                const children = node.children.map(replace);
                return children.some((child, position) => child !== node.children[position]) ? {...node, children} : node;
            };
            for (let position = 0; position < prefix.length; position++) prefix[position] = replace(prefix[position]);
        }
        return {...value, root: {...value.root, children: [...prefix, ...articles.flatMap(article => article.nodes), ...suffix]}};
    }
    function parseExact(editor, intended) {
        const serialized = JSON.stringify(intended);
        const next = editor.parseEditorState(intended);
        if (JSON.stringify(next.toJSON()) !== serialized) throw new Error('roundtrip');
        return next;
    }
    if (typeof document === 'undefined') {
        if (typeof module !== 'undefined') module.exports = {text, groupArticles, reorder, parseExact};
        return;
    }
    let current = null;
    let scheduled = false;
    const routeId = () => /^#\/editor\/post\/([a-f0-9]{24})\/?(?:\?.*)?$/.exec(location.hash)?.[1];
    const active = state => current === state && routeId() === state.id && state.panel.isConnected;
    function detach() {
        if (!current) return;
        current.abort?.abort();
        current.unsubscribe?.();
        current.panel.remove();
        current = null;
    }
    function nativeEditor() {
        const roots = [...document.querySelectorAll('.gh-koenig-editor [data-secondary-instance="false"] [contenteditable="true"]')]
            .filter(root => root.isConnected && !root.closest('[data-kg-card]') &&
                !root.parentElement.closest('[contenteditable="true"]') && root.__lexicalEditor?.getRootElement() === root);
        return roots.length === 1 ? roots[0].__lexicalEditor : null;
    }
    function blocked(editor) {
        const root = editor?.getRootElement();
        const container = root?.closest('.gh-koenig-editor');
        return !root?.isConnected || !editor.isEditable() || editor.isComposing() ||
            !!container?.querySelector('[data-kg-card-editing="true"], [data-testid="progress-bar"], [data-testid="upload-progress"], [data-testid="video-progress"]');
    }
    function button(label) {
        const control = document.createElement('button');
        control.type = 'button';
        control.className = 'gh-btn';
        control.textContent = label;
        return control;
    }
    function render(state) {
        if (!active(state)) return;
        const editor = nativeEditor();
        if (editor !== state.editor) {
            state.unsubscribe?.();
            state.editor = editor;
            state.unsubscribe = editor?.registerUpdateListener(() => schedule());
        }
        let articles = [];
        let help = '';
        let disabled = state.busy || !state.manual || state.failed;
        try {
            if (!editor) throw new Error('editor');
            const value = editor.getEditorState().toJSON();
            state.snapshot = JSON.stringify(value);
            articles = groupArticles(value).articles;
            if (blocked(editor)) {
                disabled = true;
                help = 'أكمل تحرير البطاقة أو رفع الملف وانتظر انتهاء الكتابة قبل تغيير الترتيب.';
            }
        } catch (error) {
            state.snapshot = null;
            help = error.message === 'image-layout' ? 'مواضع الصور قبل العناوين غير موحّدة؛ رتّب هذه الأخبار داخل محرر Ghost.' :
                'تعذّر تحديد الأخبار. يلزم عنوان H2 واحد «جميع أخبار الأسبوع» وتحته عناوين H3 للأخبار. يمكنك الترتيب داخل محرر Ghost.';
        }
        state.help.textContent = help;
        state.panel.setAttribute('aria-busy', String(state.busy));
        state.status.textContent = state.message || '';
        state.retry.hidden = !state.failed;
        state.retry.disabled = state.busy;
        // Reuse rows/buttons so native editor updates never replace the focused control.
        while (state.list.children.length < articles.length) {
            const row = document.createElement('li');
            row.append(document.createElement('span'), button('↑'), button('↓'));
            state.list.append(row);
        }
        while (state.list.children.length > articles.length) state.list.lastElementChild.remove();
        [...state.list.children].forEach((row, index) => {
            const [label, up, down] = row.children;
            label.textContent = articles[index].title;
            for (const [control, direction] of [[up, -1], [down, 1]]) {
                control.dataset.index = String(index);
                control.dataset.direction = String(direction);
                control.setAttribute('aria-label', `${direction === -1 ? 'تقديم' : 'تأخير'}: ${articles[index].title}`);
                control.disabled = disabled || (direction === -1 ? index === 0 : index === articles.length - 1);
            }
        });
        state.list.hidden = !state.manual;
    }
    async function request(state, index, direction) {
        if (!active(state) || state.busy) return;
        const snapshot = state.snapshot;
        const originalEditor = state.editor;
        state.busy = true;
        state.failed = false;
        state.message = 'جارٍ التحقق من وضع النشرة…';
        render(state);
        const abort = state.abort = new AbortController();
        const timeout = setTimeout(() => abort.abort(), 10000);
        try {
            const response = await fetch(`/ghost/epinews-weekly/${state.id}/state/`, {
                credentials: 'same-origin', cache: 'no-store', signal: abort.signal
            });
            if (!active(state)) return;
            if ([403, 404].includes(response.status)) { detach(); return; }
            if (response.status === 401) throw new Error('session');
            if (!response.ok) throw new Error('retry');
            const value = await response.json();
            if (!active(state)) return;
            if (value.eligible === true && (value.ghost_post_id !== state.id ||
                !['manual', 'automatic', 'uncertain'].includes(value.mode))) throw new Error('retry');
            if (value.eligible !== true || value.mode !== 'manual') {
                state.manual = false;
                state.panel.hidden = true;
                state.message = '';
                return;
            }
            state.manual = true;
            state.panel.hidden = false;
            state.message = '';
            if (index !== undefined) {
                const editor = nativeEditor();
                if (!editor || editor !== originalEditor || blocked(editor)) throw new Error('transient');
                const fresh = editor.getEditorState().toJSON();
                if (JSON.stringify(fresh) !== snapshot) throw new Error('changed');
                const intended = reorder(fresh, index, direction);
                const next = parseExact(editor, intended);
                if (!active(state) || blocked(editor) || nativeEditor() !== editor ||
                    JSON.stringify(editor.getEditorState().toJSON()) !== JSON.stringify(fresh)) throw new Error('changed');
                editor.setEditorState(next, {tag: 'history-push'});
                state.message = 'تغيّر ترتيب الأخبار الكاملة وأبرز الأخبار إن وُجدت في المحرر. احفظ من Ghost باستخدام ⌘S أو Ctrl+S قبل المغادرة.';
            }
        } catch (error) {
            if (!active(state)) return;
            state.failed = true;
            // Errors expose only status/retry, never unverified ordering controls.
            state.panel.hidden = false;
            state.message = error.message === 'session' ? 'انتهت جلسة Ghost؛ سجّل الدخول ثم أعد المحاولة.' :
                error.message === 'highlights' ? highlightsError :
                error.message === 'roundtrip' ? 'لا يمكن نقل هذه البطاقات دون تغيير محتواها؛ استخدم محرر Ghost.' :
                error.message === 'changed' ? 'تغيّر المحتوى؛ راجع القائمة الجديدة ثم حاول مجددًا.' :
                error.message === 'transient' ? 'أكمل تحرير البطاقة أو رفع الملف ثم أعد المحاولة.' :
                'تعذّر التحقق أو تغيير الترتيب؛ أعد المحاولة.';
        } finally {
            clearTimeout(timeout);
            if (active(state)) { state.busy = false; render(state); }
        }
    }
    function mount(id, anchor) {
        const panel = document.createElement('details');
        panel.className = 'epinews-weekly-order';
        panel.hidden = true;
        panel.lang = 'ar';
        panel.dir = 'rtl';
        const summary = document.createElement('summary');
        summary.textContent = 'ترتيب أخبار النشرة';
        const instructions = document.createElement('p');
        instructions.textContent = 'تحرّك الأسهم الأخبار الكاملة وعناصر أبرز الأخبار المرتبطة بها معًا، دون تغيير النص أو اختيار الأخبار البارزة. حرّر النص والصور في محرر Ghost أسفل القائمة. بعد الترتيب أو التراجع، احفظ من Ghost باستخدام ⌘S أو Ctrl+S قبل المغادرة.';
        const limitation = document.createElement('details');
        const limitationTitle = document.createElement('summary');
        limitationTitle.textContent = 'ملاحظة عن الصور والعناوين';
        const limitationText = document.createElement('p');
        limitationText.textContent = 'كل عنوان H3 يبدأ خبرًا؛ لا يمكن تمييز العناوين الفرعية H3 داخل الخبر. إذا سبقت صورة أول عنوان، تنتقل الصور الملاصقة قبل كل عنوان معه. للتركيبات المختلفة استخدم محرر Ghost.';
        limitation.append(limitationTitle, limitationText);
        const help = document.createElement('p');
        const list = document.createElement('ol');
        const status = document.createElement('p');
        status.setAttribute('role', 'status');
        status.setAttribute('aria-live', 'polite');
        const retry = button('إعادة المحاولة');
        retry.hidden = true;
        panel.append(summary, instructions, help, list, status, retry, limitation);
        anchor.before(panel);
        const state = current = {id, panel, list, help, status, retry, busy: false, failed: false, manual: false};
        for (const type of ['keydown', 'keypress', 'keyup']) panel.addEventListener(type, event => {
            if (event.target.closest('button,summary') && ['Enter', ' '].includes(event.key)) event.stopPropagation();
        });
        panel.addEventListener('click', event => {
            event.stopPropagation();
            const control = event.target.closest('button');
            if (!control || control.disabled) return;
            if (control === retry) request(state);
            else if (state.manual) request(state, Number(control.dataset.index), Number(control.dataset.direction));
        });
        request(state);
    }
    function sync() {
        scheduled = false;
        const id = routeId();
        const anchor = document.querySelector('.gh-editor .gh-editor-title-container');
        const status = document.querySelector('[data-test-editor-post-status]');
        const draft = /^\s*Draft\b/.test(status?.textContent || '') ||
            (current?.id === id && /^\s*Saving\.\.\.\s*$/.test(status?.textContent || ''));
        if (!id || !anchor || !draft) { detach(); return; }
        if (current && (current.id !== id || !current.panel.isConnected)) detach();
        if (!current) mount(id, anchor);
        else render(current);
    }
    function schedule() {
        if (!scheduled) { scheduled = true; queueMicrotask(sync); }
    }
    new MutationObserver(records => {
        if (records.some(record => {
            const target = record.target.nodeType === 1 ? record.target : record.target.parentElement;
            return !target?.closest('.epinews-weekly-order');
        })) schedule();
    }).observe(document.body, {childList: true, subtree: true, characterData: true, attributes: true,
        attributeFilter: ['contenteditable', 'data-kg-card-editing']});
    window.addEventListener('hashchange', () => { detach(); schedule(); });
    window.addEventListener('focus', () => { if (current) request(current); else schedule(); });
    sync();
})();
