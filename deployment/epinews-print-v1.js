/* Ghost 6.67.0: native DOM controls, outside the editable document. */
(() => {
    'use strict';
    let current = null;
    let scheduled = false;
    const drafts = new Map();
    const routeId = () => /^#\/editor\/post\/([a-f0-9]{24})\/?(?:\?.*)?$/.exec(location.hash)?.[1];
    const active = state => current === state && routeId() === state.id && state.panel.isConnected;
    const clone = value => JSON.parse(JSON.stringify(value));
    const slots = [['', 'اختر الموضع…'], ['front-lead', 'الوجه الأمامي — الخبر الرئيس'],
        ['back-main', 'الوجه الخلفي — الخبر الرئيس'], ['back-support', 'الوجه الخلفي — خبر مساند']];
    const knowledge = {number: 'رقم الأسبوع', study: 'دراسة الأسبوع', medical: 'معلومة طبية', seasonal: 'معلومة موسمية', history: 'من التاريخ'};
    function node(tag, text, className) {
        const element = document.createElement(tag);
        if (text !== undefined) element.textContent = text;
        if (className) element.className = className;
        return element;
    }
    function button(text, action) {
        const element = node('button', text, 'gh-btn');
        element.type = 'button';
        element.dataset.action = action;
        return element;
    }
    function safeImage(value) {
        try {
            if (!value || /[\\\s\x00-\x1f\x7f]/.test(value)) return null;
            const url = new URL(value, location.origin);
            return ['https:', 'http:'].includes(url.protocol) && !url.username && !url.password ? url.href : null;
        } catch { return null; }
    }
    function revokePreview(state) {
        clearTimeout(state.previewTimer);
        state.previewFrame.hidden = true;
        state.previewFrame.removeAttribute('src');
        if (state.previewUrl) URL.revokeObjectURL(state.previewUrl);
        state.previewUrl = null;
        state.previewedVersion = null;
        state.previewLink.hidden = true;
        state.previewLink.removeAttribute('href');
    }
    function detach() {
        if (!current) return;
        if (current.dirty) drafts.set(current.id, {draft: clone(current.draft), baseVersion: current.baseVersion});
        current.abort?.abort();
        clearTimeout(current.poll);
        revokePreview(current);
        current.panel.remove();
        current = null;
    }
    function markDirty(state) {
        state.dirty = true;
        drafts.set(state.id, {draft: clone(state.draft), baseVersion: state.baseVersion});
        revokePreview(state);
        controls(state);
    }
    function field(state, parent, label, object, key, multiline = false, numeric = false) {
        const wrapper = node('label', undefined, 'epinews-print-field');
        wrapper.append(node('span', label));
        const input = node(multiline ? 'textarea' : 'input', undefined, 'gh-input');
        if (!multiline) input.type = numeric ? 'number' : 'text';
        if (numeric) { input.step = '1'; input.min = '1'; }
        input.name = key;
        input.autocomplete = 'off';
        input.dir = 'auto';
        if (multiline) input.rows = 3;
        input.value = object[key] ?? '';
        input.addEventListener('input', () => {
            object[key] = numeric ? (input.value === '' ? null : Number(input.value)) : input.value;
            markDirty(state);
        });
        wrapper.append(input);
        parent.append(wrapper);
        return input;
    }
    function group(parent, title) {
        const element = node('fieldset');
        element.append(node('legend', title));
        parent.append(element);
        return element;
    }
    function updateList(state, parent, title, key, labels) {
        const section = group(parent, title);
        const items = state.draft[key];
        items.forEach((item, index) => {
            const row = group(section, `${title} — ${index + 1}`);
            for (const [name, label] of Object.entries(labels)) field(state, row, label, item, name, name === 'body' || name === 'figure');
            if (key === 'highlights') association(state, row, item, `highlight-${index}`);
            const remove = button('حذف هذا البند', `remove-${key}-${index}`);
            remove.addEventListener('click', () => { items.splice(index, 1); markDirty(state); editor(state, `add-${key}`); });
            row.append(remove);
        });
        const add = button('إضافة بند', `add-${key}`);
        const limit = key === 'highlights' ? 5 : Infinity;
        add.dataset.unavailable = String(items.length >= limit);
        add.title = key === 'highlights' ? `الحد الأقصى: ${limit}` : 'تُضاف صفحات تتمة للجداول الطويلة.';
        add.addEventListener('click', () => {
            if (items.length >= limit) return;
            items.push(Object.fromEntries(Object.keys(labels).map(name => [name, ''])));
            markDirty(state);
            editor(state, `add-${key}`);
        });
        section.append(add);
    }
    function setImage(item, image) {
        if (!image?.url) image = null;
        Object.assign(item, {image_url: image?.url || '', image_alt: image?.alt || '', caption: image?.caption || ''});
    }
    function imageControls(state, parent, item, candidate, key) {
        const thumb = node('img');
        thumb.width = 160; thumb.height = 100; thumb.loading = 'lazy'; thumb.referrerPolicy = 'no-referrer';
        const safe = safeImage(item.image_url);
        thumb.hidden = !safe;
        if (safe) thumb.src = safe;
        thumb.alt = item.image_alt || '';
        thumb.addEventListener('error', () => { thumb.hidden = true; });
        parent.append(thumb);
        const label = node('label', undefined, 'epinews-print-field');
        label.append(node('span', 'الصورة الموجودة'));
        const select = node('select', undefined, 'gh-select');
        select.name = `image-${key}`; select.dataset.focus = select.name;
        const options = [{url: '', caption: 'بدون صورة', alt: ''}, ...(candidate?.images || [])];
        if (item.image_url && !options.some(image => image.url === item.image_url)) {
            options.push({url: item.image_url, alt: item.image_alt || '', caption: item.caption || 'الصورة المحفوظة'});
        }
        options.forEach((image, index) => {
            const option = node('option', image.caption || image.alt || `صورة ${index}`);
            option.value = image.url || '';
            option.disabled = !!image.url && !safeImage(image.url);
            select.append(option);
        });
        select.value = item.image_url || '';
        select.addEventListener('change', () => {
            const chosen = options.find(image => image.url === select.value);
            if (!chosen || (chosen.url && !safeImage(chosen.url))) return;
            setImage(item, chosen); markDirty(state); editor(state, select.name);
        });
        label.append(select); parent.append(label);
        field(state, parent, 'وصف الصورة البديل', item, 'image_alt');
        field(state, parent, 'التعليق المصاحب للصورة', item, 'caption');
        if (!item.image_url) parent.append(node('p', 'سيظهر هذا البند من دون صورة.'));
    }
    function studyIds(state) {
        const study = state.draft.knowledge.study;
        if (!study.body.trim()) return [];
        return study.article_id != null ? [study.article_id] : (state.data.study_article_ids || []);
    }
    function association(state, parent, item, key) {
        const label = node('label', undefined, 'epinews-print-field');
        label.append(node('span', 'ربط بخبر محفوظ — دون تغيير النص أو المصدر'));
        const select = node('select', undefined, 'gh-select');
        select.name = `association-${key}`; select.dataset.focus = select.name;
        const none = node('option', 'بدون ربط'); none.value = ''; select.append(none);
        const candidates = [...state.data.candidates];
        if (item.article_id && !candidates.some(candidate => candidate.id === item.article_id)) {
            candidates.push({id: item.article_id, headline: `خبر محفوظ ${item.article_id}`, images: []});
        }
        for (const candidate of candidates) {
            const option = node('option', `${candidate.id} — ${candidate.headline}`);
            option.value = String(candidate.id);
            if (key !== 'study') option.dataset.studyCandidate = String(candidate.id);
            select.append(option);
        }
        select.value = item.article_id == null ? '' : String(item.article_id);
        select.addEventListener('change', () => {
            const id = select.value ? Number(select.value) : null;
            if (id === (item.article_id ?? null)) return;
            const candidate = state.data.candidates.find(candidate => candidate.id === id);
            if (id !== null && (!candidate || (key !== 'study' && studyIds(state).includes(id)))) return;
            item.article_id = id;
            setImage(item, candidate?.images.find(image => safeImage(image.url)));
            markDirty(state); editor(state, select.name);
        });
        label.append(select); parent.append(label);
        imageControls(state, parent, item, candidates.find(candidate => candidate.id === item.article_id), key);
    }
    function candidateCard(state, parent, candidate) {
        const article = state.draft.articles.find(item => item.id === candidate.id);
        const card = node('fieldset', undefined, 'epinews-print-candidate');
        const legend = node('legend');
        const label = node('label', undefined, 'epinews-print-choice');
        const include = node('input');
        include.type = 'checkbox';
        include.name = `include-${candidate.id}`;
        include.checked = !!article;
        include.dataset.studyCandidate = String(candidate.id);
        include.dataset.focus = `include-${candidate.id}`;
        label.append(include, node('span', candidate.headline || `خبر ${candidate.id}`));
        legend.append(label);
        card.append(legend);
        const thumb = node('img');
        thumb.width = 160; thumb.height = 100; thumb.loading = 'lazy'; thumb.referrerPolicy = 'no-referrer';
        function image(url, alt) {
            const safe = safeImage(url);
            thumb.hidden = !safe;
            if (safe) thumb.src = safe;
            else thumb.removeAttribute('src');
            thumb.alt = alt || '';
        }
        image(article ? article.image_url : candidate.images[0]?.url, article ? article.image_alt : candidate.images[0]?.alt);
        thumb.addEventListener('error', () => { thumb.hidden = true; });
        if (!article) card.append(thumb);
        card.append(node('p', candidate.source));
        include.addEventListener('change', () => {
            if (include.checked) {
                if (state.draft.articles.length >= 3 || studyIds(state).includes(candidate.id)) { include.checked = false; return; }
                const saved = state.removed.get(candidate.id);
                const first = candidate.images.find(item => safeImage(item.url));
                state.draft.articles.push(saved || {id: candidate.id, slot: '', headline: candidate.headline, body: candidate.body,
                    source: candidate.source, image_url: first?.url || '', image_alt: first?.alt || '', caption: first?.caption || ''});
            } else {
                state.removed.set(candidate.id, article);
                state.draft.articles = state.draft.articles.filter(item => item.id !== candidate.id);
            }
            markDirty(state);
            editor(state, `include-${candidate.id}`);
        });
        if (article) {
            const placement = node('label', undefined, 'epinews-print-field');
            placement.append(node('span', 'الموضع'));
            const select = node('select', undefined, 'gh-select');
            select.name = `slot-${candidate.id}`;
            for (const [value, text] of slots) { const option = node('option', text); option.value = value; select.append(option); }
            select.value = article.slot;
            select.addEventListener('change', () => { article.slot = select.value; markDirty(state); });
            placement.append(select);
            card.append(placement);
            const order = node('div', undefined, 'epinews-print-actions');
            const index = state.draft.articles.indexOf(article);
            order.append(node('span', `الترتيب: ${index + 1}`));
            for (const [offset, title] of [[-1, 'تقديم الخبر'], [1, 'تأخير الخبر']]) {
                const move = button(title, `move-${candidate.id}-${offset}`);
                move.dataset.unavailable = String(index + offset < 0 || index + offset >= state.draft.articles.length);
                move.addEventListener('click', () => {
                    const items = state.draft.articles;
                    [items[index], items[index + offset]] = [items[index + offset], items[index]];
                    markDirty(state); editor(state, `include-${candidate.id}`);
                });
                order.append(move);
            }
            card.append(order);
            field(state, card, 'عنوان الطباعة', article, 'headline');
            field(state, card, 'الموجز', article, 'body', true);
            field(state, card, 'المصدر — نص مطبوع', article, 'source');
            imageControls(state, card, article, candidate, candidate.id);
            const suggest = button('اقتراح صياغة من المحتوى المحفوظ', `suggest-${candidate.id}`);
            suggest.dataset.requiresSaved = 'true';
            suggest.addEventListener('click', () => request(state, {action: 'suggest', version: state.baseVersion, article_id: candidate.id}));
            card.append(suggest);
            if (state.suggestionId === candidate.id) {
                card.append(node('p', `العنوان المقترح: ${candidate.headline}`), node('p', candidate.body));
                const apply = button('استخدام الاقتراح في نسخة الطباعة', `apply-${candidate.id}`);
                apply.addEventListener('click', () => {
                    article.headline = candidate.headline; article.body = candidate.body;
                    state.suggestionId = null;
                    markDirty(state); editor(state, `include-${candidate.id}`);
                });
                card.append(apply);
            }
        }
        parent.append(card);
    }
    function editor(state, focus) {
        state.editor.replaceChildren();
        if (!state.draft) { controls(state); return; }
        const draft = state.draft;
        const opening = group(state.editor, 'العنوان والافتتاحية');
        field(state, opening, 'عنوان العدد', draft, 'title');
        field(state, opening, 'السنة', draft, 'year', false, true);
        field(state, opening, 'الأسبوع', draft, 'week', false, true);
        field(state, opening, 'التاريخ المطبوع', draft, 'date_label');
        field(state, opening, 'الافتتاحية', draft, 'opening', true).dataset.focus = 'opening';
        const suggestOpening = button('اقتراح اختصار الافتتاحية المحفوظة', 'suggest-opening');
        suggestOpening.dataset.requiresSaved = 'true';
        suggestOpening.addEventListener('click', () => request(state, {action: 'suggest', version: state.baseVersion, article_id: 0}));
        opening.append(suggestOpening);
        if (state.openingSuggestion !== undefined) {
            opening.append(node('p', 'الافتتاحية المقترحة:'), node('p', state.openingSuggestion));
            const apply = button('استخدام الافتتاحية المقترحة في نسخة الطباعة', 'apply-opening');
            apply.addEventListener('click', () => {
                draft.opening = state.openingSuggestion;
                state.openingSuggestion = undefined;
                markDirty(state); editor(state, 'opening');
            });
            opening.append(apply);
        }
        updateList(state, state.editor, 'أبرز الأخبار', 'highlights', {headline: 'العنوان', body: 'الموجز', source: 'المصدر'});
        const articles = group(state.editor, 'اختيار الأخبار وصورها ومواضعها');
        articles.append(node('p', 'اختر الأخبار ومواضعها. تُختار أول صورة متاحة عند إضافة خبر؛ يمكنك اختيار «بدون صورة». تبقى اختياراتك المحفوظة كما هي.'));
        const byId = new Map(state.data.candidates.map(item => [item.id, item]));
        for (const item of draft.articles) if (!byId.has(item.id)) byId.set(item.id, {...item, images: []});
        const imageArticles = [...draft.articles, ...draft.highlights, draft.knowledge.study].map(article => ({article,
            first: byId.get(article.id ?? article.article_id)?.images.find(item => safeImage(item.url))
        })).filter(item => item.article.image_url || item.first);
        const imageLabel = node('label', undefined, 'epinews-print-choice');
        const allImages = node('input');
        allImages.type = 'checkbox';
        allImages.name = 'select-all-images';
        allImages.dataset.focus = 'select-all-images';
        const selectedImages = imageArticles.filter(item => item.article.image_url).length;
        allImages.disabled = !imageArticles.length;
        allImages.checked = imageArticles.length > 0 && selectedImages === imageArticles.length;
        allImages.indeterminate = selectedImages > 0 && selectedImages < imageArticles.length;
        allImages.addEventListener('change', () => {
            for (const {article, first} of imageArticles) {
                if (!allImages.checked) Object.assign(article, {image_url: '', image_alt: '', caption: ''});
                else if (!article.image_url && first) setImage(article, first);
            }
            markDirty(state);
            editor(state, 'select-all-images');
        });
        imageLabel.append(allImages, node('span', 'تحديد جميع الصور'));
        articles.append(imageLabel);
        const ordered = [...draft.articles.map(item => byId.get(item.id)), ...state.data.candidates.filter(item => !draft.articles.some(article => article.id === item.id))];
        if (!ordered.length) articles.append(node('p', 'لا توجد أخبار مرشحة في هذا العدد. يمكنك تحرير الافتتاحية والأقسام المساندة.'));
        ordered.forEach(candidate => candidateCard(state, articles, candidate));
        const cumulative = draft.surveillance_format === 'cumulative';
        updateList(state, state.editor, 'الرصد الوبائي', 'surveillance',
            {place: cumulative ? 'الدولة' : 'المكان', disease: 'المرض', figure: cumulative ? 'العدد المجمع' : 'العدد أو المعدل'});
        field(state, state.editor, 'فترة الرصد والملاحظات والمصادر', draft, 'surveillance_note', true);
        const facts = group(state.editor, 'المعرفة والمعلومات المساندة');
        for (const [key, title] of Object.entries(knowledge)) {
            const section = group(facts, title);
            field(state, section, 'النص', draft.knowledge[key], 'body', true);
            field(state, section, 'المصدر', draft.knowledge[key], 'source');
            if (key === 'study') association(state, section, draft.knowledge[key], 'study');
        }
        controls(state);
        if (focus) state.panel.querySelector(`[data-focus="${focus}"], [data-action="${focus}"]`)?.focus({preventScroll: true});
    }
    function controls(state) {
        state.panel.setAttribute('aria-busy', String(state.busy));
        state.editor.disabled = state.busy;
        if (state.draft) {
            const restricted = studyIds(state);
            for (const element of state.editor.querySelectorAll('[data-study-candidate]')) {
                const study = restricted.includes(Number(element.dataset.studyCandidate));
                element.disabled = element.type === 'checkbox' ? !element.checked && (study || state.draft.articles.length >= 3) : study;
            }
        }
        const data = state.data;
        const processing = data?.export.status === 'rendering' || (data?.export.status === 'queued' && data?.published);
        const saved = !!data?.composition && !state.dirty && !state.conflict;
        for (const element of state.panel.querySelectorAll('button')) {
            const action = element.dataset.action;
            element.disabled = state.busy || element.dataset.unavailable === 'true';
            if (element.dataset.requiresSaved) element.disabled ||= !saved || processing;
            if (action === 'prepare') element.disabled ||= state.dirty || state.conflict || processing || !data;
            if (action === 'save') element.disabled ||= !state.dirty || state.conflict || !state.draft || processing;
            if (['approve', 'preview', 'export', 'replace'].includes(action)) element.disabled ||= !saved || processing;
            if (action === 'approve') element.disabled ||= state.previewedVersion !== data?.version;
            if (['export', 'replace'].includes(action)) element.disabled ||= !data?.published || data.approved_version !== data.version;
            if (action === 'export') element.hidden = data?.export.artifact_version != null;
            if (action === 'replace') element.hidden = data?.export.artifact_version == null;
        }
        state.panel.querySelector('[data-action=prepare]').textContent = data?.composition ? 'إعادة الإعداد من النشرة الرقمية' : 'إعداد النسخة المطبوعة';
        state.editor.hidden = !state.draft;
        state.saved.textContent = data ? `النسخة المحفوظة: ${data.version} — ${data.approved_version === data.version ? 'معتمدة' : 'غير معتمدة'}${state.dirty ? ' — توجد تعديلات غير محفوظة' : ''}` : '';
        const labels = {idle: 'لم يُطلب تصدير بعد.', queued: 'التصدير في الانتظار.', rendering: 'جارٍ إعداد ملف PDF.', failed: 'فشل التصدير.', ready: 'ملف PDF جاهز.'};
        state.exportStatus.textContent = data ? `${labels[data.export.status]}${data.export.artifact_version !== null ? ` إصدار الملف المحفوظ: ${data.export.artifact_version}.` : ''}${data.export.error ? ` ${data.export.error}` : ''}${!data.published ? ' التصدير متاح بعد نشر العدد الرقمي واعتماد نسخة الطباعة.' : ''}` : '';
    }
    function message(state, text, failed = false) {
        state.message.textContent = text;
        state.message.setAttribute('role', failed ? 'alert' : 'status');
    }
    function poll(state) {
        clearTimeout(state.poll);
        if (active(state) && !state.panel.hidden && ['queued', 'rendering'].includes(state.data?.export.status)) {
            state.poll = setTimeout(() => request(state), 3000);
        }
    }
    async function request(state, payload = null, preview = false, reload = false) {
        if (!active(state) || state.busy) return;
        clearTimeout(state.poll);
        state.busy = true;
        const focused = state.panel.contains(document.activeElement) ? document.activeElement : null;
        let focusMoved = false;
        const trackFocus = event => { if (event.target !== focused) focusMoved = true; };
        const trackPointer = event => { if (event.target !== focused && !focused?.contains(event.target)) focusMoved = true; };
        document.addEventListener('focusin', trackFocus);
        document.addEventListener('pointerdown', trackPointer, true);
        const abort = state.abort = new AbortController();
        let diagnostic = '';
        const timeout = setTimeout(() => abort.abort(), preview || payload?.action === 'suggest' ? 190000 : payload ? 40000 : 10000);
        if (payload) message(state, preview ? 'جارٍ إعداد المعاينة…' : 'جارٍ تنفيذ الطلب…');
        controls(state);
        try {
            const response = await fetch(`/ghost/epinews-print/${state.id}${preview ? '/preview' : ''}`, {
                credentials: 'same-origin', cache: 'no-store', signal: abort.signal,
                ...(payload ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)} : {})
            });
            if (!active(state)) return;
            if ([403, 404].includes(response.status)) { state.panel.hidden = true; drafts.delete(state.id); return; }
            state.panel.hidden = false;
            if (response.status === 409) { state.conflict = true; throw new Error('conflict'); }
            if (response.status === 422) {
                try {
                    const error = await response.json();
                    if (typeof error.detail === 'string') diagnostic = error.detail.slice(0, 500);
                } catch { /* Keep the generic validation message when no diagnostic is available. */ }
                throw new Error('validation');
            }
            if (!response.ok) throw new Error(response.status === 401 ? 'session' : 'request');
            if (preview) {
                if (!/^application\/pdf(?:;|$)/i.test(response.headers.get('content-type') || '')) throw new Error('pdf');
                const blob = await response.blob();
                if (!blob.size || blob.size > 32 * 1024 * 1024 || await blob.slice(0, 5).text() !== '%PDF-') throw new Error('pdf');
                if (!active(state)) return;
                revokePreview(state);
                state.previewUrl = URL.createObjectURL(blob);
                const fits = response.headers.get('X-EpiNews-Print-Fits') === 'true';
                state.previewedVersion = fits ? payload.version : null;
                state.previewLink.href = state.previewUrl;
                state.previewLink.hidden = false;
                state.previewFrame.src = state.previewUrl;
                state.previewFrame.hidden = false;
                state.previewTimer = setTimeout(() => revokePreview(state), 10 * 60 * 1000);
                const warning = (response.headers.get('X-EpiNews-Print-Warning') || '').slice(0, 500);
                message(state, fits ? 'المعاينة جاهزة ومحفوظة لهذه النسخة. راجع جميع الصفحات ثم اعتمد النسخة. لتغيير محتواها، حرّر نسخة الطباعة واحفظ نسخة جديدة؛ تعديلات المصادر لا تغيّر المعاينة المحفوظة.' :
                    `هذه معاينة PDF فعلية، لكن المحتوى يتجاوز مساحة القالب أو يتداخل. اختصر النص أو أعد ترتيبه ثم احفظ وعاين مجددًا؛ هذه المعاينة لا تتيح الاعتماد.${warning ? ` ${warning}` : ''}`, !fits);
            } else {
                const data = await response.json();
                if (!active(state)) return;
                if (!Number.isSafeInteger(data.version) || data.layout !== 'classic-newspaper' || !Array.isArray(data.candidates) || !data.export) throw new Error('state');
                const cached = !state.data && drafts.get(state.id);
                const adopt = reload || payload?.action === 'prepare' || payload?.action === 'save' || (!state.data && !cached);
                state.data = data;
                if (adopt) {
                    state.draft = clone(data.composition);
                    state.baseVersion = data.version;
                    state.dirty = false; state.conflict = false; state.suggestionId = null;
                    state.openingSuggestion = undefined;
                    state.removed.clear(); drafts.delete(state.id); revokePreview(state);
                    editor(state);
                } else if (cached) {
                    state.draft = cached.draft; state.baseVersion = cached.baseVersion; state.dirty = true;
                    state.conflict = data.version !== state.baseVersion;
                    editor(state);
                } else if (payload?.action === 'suggest') {
                    state.baseVersion = data.version;
                    if (payload.article_id === 0) {
                        if (typeof data.opening_suggestion !== 'string' || data.opening_suggestion.length > 20000) throw new Error('state');
                        state.openingSuggestion = data.opening_suggestion;
                    } else state.suggestionId = payload.article_id;
                    state.dirty = JSON.stringify(state.draft) !== JSON.stringify(data.composition);
                    if (state.dirty) drafts.set(state.id, {draft: clone(state.draft), baseVersion: state.baseVersion});
                    editor(state, !focusMoved && focused ? (payload.article_id === 0 ? 'suggest-opening' : `include-${payload.article_id}`) : null);
                } else if (data.version !== state.baseVersion) {
                    state.conflict = true;
                }
                const messages = {prepare: 'أُعدّت نسخة الطباعة. اختر الأخبار والصور وحرّر النص، ثم احفظه وعاين جميع الصفحات قبل الاعتماد.',
                    save: 'حُفظت نسخة الطباعة. راجع المعاينة ثم اعتمد هذه النسخة.', suggest: 'الاقتراح متاح للمراجعة؛ لا يُستخدم حتى تختاره صراحةً.',
                    approve: 'سُجّل الاعتماد. حالة التصدير الفعلية موضحة أدناه.', export: 'سُجّل طلب التصدير. تابع حالته أدناه.'};
                message(state, state.conflict ? 'توجد نسخة أحدث على الخادم. تعديلاتك باقية هنا؛ انسخ ما تحتاج إليه ثم أعد تحميل الحالة المحفوظة.' :
                    payload ? messages[payload.action] : !data.composition ? 'لم تُعدّ نسخة مطبوعة لهذا العدد بعد.' : state.dirty ? 'استُعيدت تعديلاتك غير المحفوظة في هذه النافذة.' : 'استُعيدت الحالة المحفوظة.', state.conflict);
            }
        } catch (error) {
            if (!active(state)) return;
            state.panel.hidden = false;
            const messages = {conflict: 'تعارض في النسخة. بقيت مدخلاتك كما هي؛ انسخ ما تحتاج إليه ثم أعد تحميل الحالة المحفوظة.',
                session: 'انتهت جلسة الدخول. سجّل الدخول في Ghost ثم أعد تحميل الحالة. مدخلاتك باقية هنا.',
                validation: 'تعذّر قبول الطلب. راجع النص والمواضع والصور وملاءمتها للقالب، ثم احفظ مجددًا. مدخلاتك باقية.',
                pdf: 'تعذّر التحقق من ملف PDF. أعد طلب المعاينة.'};
            const explanation = messages[error.message] || 'تعذّر تأكيد الطلب. أعد تحميل الحالة المحفوظة للتحقق من النتيجة؛ مدخلاتك باقية هنا.';
            message(state, diagnostic ? `${explanation} ${diagnostic}` : explanation, true);
        } finally {
            clearTimeout(timeout);
            document.removeEventListener('focusin', trackFocus);
            document.removeEventListener('pointerdown', trackPointer, true);
            if (active(state)) {
                state.busy = false; controls(state); poll(state);
                if (preview && state.previewUrl && !focusMoved) state.previewLink.focus();
                else if (focused?.isConnected && !focused.disabled && !focusMoved &&
                    (document.activeElement === document.body || document.activeElement === focused)) focused.focus({preventScroll: true});
            }
        }
    }
    function mount(id, anchor) {
        const panel = node('section');
        panel.id = 'epinews-print'; panel.lang = 'ar'; panel.dir = 'rtl'; panel.hidden = true;
        panel.setAttribute('aria-label', 'النسخة المطبوعة للنشرة الأسبوعية');
        const details = node('details');
        details.append(node('summary', 'النسخة المطبوعة'));
        details.append(node('p', 'القالب الثابت: الصحيفة الكلاسيكية (Classic Newspaper) — ورقة تابلويد بوجهين، تليها صفحات تتمة للجداول الطويلة وملاحظاتها. هذه التعديلات مستقلة عن المحتوى الرقمي.'));
        const status = node('p', 'جارٍ تحميل الحالة…'); status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
        const saved = node('p');
        const exportStatus = node('p'); exportStatus.setAttribute('role', 'status'); exportStatus.setAttribute('aria-live', 'polite');
        const actions = node('div', undefined, 'epinews-print-actions');
        const editorFields = node('fieldset', undefined, 'epinews-print-editor');
        editorFields.setAttribute('aria-label', 'محتوى نسخة الطباعة');
        const previewLink = node('a', 'فتح معاينة PDF في نافذة جديدة', 'gh-btn');
        previewLink.hidden = true; previewLink.target = '_blank'; previewLink.rel = 'noopener noreferrer';
        const previewFrame = node('iframe', undefined, 'epinews-print-preview');
        previewFrame.title = 'معاينة PDF الفعلية لجميع الصفحات'; previewFrame.hidden = true;
        const state = current = {id, panel, details, editor: editorFields, message: status, saved, exportStatus, previewLink, previewFrame,
            data: null, draft: null, baseVersion: null, dirty: false, conflict: false, busy: false, removed: new Map()};
        for (const [action, title] of [['prepare', 'إعداد النسخة المطبوعة'], ['reload', 'إعادة تحميل الحالة المحفوظة']]) {
            const control = button(title, action);
            control.addEventListener('click', () => {
                if (action === 'reload') {
                    if ((state.dirty || state.conflict) && !window.confirm('إعادة التحميل تستبدل مدخلات نسخة الطباعة بالحالة المحفوظة. هل تريد المتابعة؟')) return;
                    request(state, null, false, true);
                } else {
                    if (state.data.composition && !window.confirm('إعادة الإعداد تستبدل تكوين الطباعة الحالي ببيانات جديدة من النشرة الرقمية، وتنشئ نسخة جديدة تحتاج إلى المعاينة والاعتماد. هل تريد المتابعة؟')) return;
                    request(state, {action: 'prepare', version: state.data.version});
                }
            });
            actions.append(control);
        }
        const finalActions = node('div', undefined, 'epinews-print-actions');
        for (const [action, title] of [['save', 'حفظ التعديلات'], ['preview', 'معاينة جميع الصفحات PDF'], ['approve', 'اعتماد النسخة المحفوظة'],
            ['export', 'طلب التصدير النهائي'], ['replace', 'طلب استبدال ملف PDF المحفوظ']]) {
            const control = button(title, action);
            control.addEventListener('click', () => {
                const payload = action === 'preview' ? {version: state.baseVersion} : {action: action === 'replace' ? 'export' : action, version: state.baseVersion};
                if (action === 'save') payload.composition = clone(state.draft);
                if (['export', 'replace'].includes(action)) payload.replace = action === 'replace';
                request(state, payload, action === 'preview');
            });
            finalActions.append(control);
        }
        details.append(status, previewLink, previewFrame, saved, actions, editorFields,
            node('p', 'الحفظ لا يعني الاعتماد. يجب أن تنجح معاينة جميع الصفحات قبل اعتماد هذه النسخة. تُثبّت أول معاينة ناجحة محتواها؛ تعديلات المصادر لا تغيّرها. لتحديث المحتوى، حرّر نسخة الطباعة واحفظ نسخة جديدة ثم عاينها واعتمدها. يبقى الملف السابق محفوظًا إذا فشل الاستبدال.'),
            finalActions, exportStatus);
        panel.append(details);
        for (const type of ['keydown', 'keypress', 'keyup', 'click']) panel.addEventListener(type, event => event.stopPropagation());
        details.addEventListener('toggle', () => { if (details.open && state.data && !state.busy) request(state); });
        anchor.before(panel);
        request(state);
    }
    function sync() {
        scheduled = false;
        const id = routeId();
        const anchor = document.querySelector('.gh-editor .gh-editor-title-container');
        if (!id || !anchor || (current && (current.id !== id || !current.panel.isConnected))) detach();
        if (id && anchor && !current) mount(id, anchor);
    }
    new MutationObserver(records => {
        if (!scheduled && records.some(record => !record.target.closest?.('#epinews-print,[contenteditable],.gh-editor-title') &&
            [...record.addedNodes, ...record.removedNodes].some(item => item.nodeType === 1 &&
                (item.matches('.gh-editor,.gh-editor-title-container') || item.querySelector('.gh-editor,.gh-editor-title-container'))))) {
            scheduled = true; queueMicrotask(sync);
        }
    }).observe(document.body, {childList: true, subtree: true});
    window.addEventListener('hashchange', () => { detach(); sync(); });
    window.addEventListener('focus', () => { if (current && !current.busy) request(current); });
    window.addEventListener('beforeunload', event => {
        if (current?.dirty || drafts.size) { event.preventDefault(); event.returnValue = ''; }
    });
    sync();
})();
