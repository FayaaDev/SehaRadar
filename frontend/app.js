'use strict';

const $ = (selector) => document.querySelector(selector);
const view = $('#view');
let token = '';
try { token = sessionStorage.getItem('newsroom-token') || ''; } catch { /* Session storage may be disabled. */ }
let generation = 0;
let data = {};
let fieldNumber = 0;
let displayedRoute = 'newsroom';
let reviewFilter = 'all';
let storyOrder = 'newest';

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function button(text, action, className = 'quiet') {
  const node = element('button', text, className);
  node.type = 'button';
  node.addEventListener('click', action);
  return node;
}

function safeURL(value) {
  try {
    const url = new URL(value);
    return ['https:', 'http:'].includes(url.protocol) ? url.href : null;
  } catch { return null; }
}

function sourceLink(title, url) {
  const href = safeURL(url);
  if (!href) {
    const unavailable = element('span', title || 'المصدر غير متاح');
    unavailable.dir = 'auto';
    return unavailable;
  }
  const link = element('a', title || url);
  link.dir = title && title !== url ? 'auto' : 'ltr';
  link.href = href;
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.setAttribute('aria-label', `${title || url} (يفتح في علامة تبويب جديدة)`);
  return link;
}

function date(value) {
  if (!value) return 'لم يحدث بعد';
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? 'وقت غير معروف' : parsed.toLocaleString('ar', { calendar: 'gregory', dateStyle: 'medium', timeStyle: 'short' });
}

function storyDate(story) {
  return story.source_published_at
    ? `تاريخ النشر في المصدر: ${new Date(story.source_published_at).toLocaleDateString('ar', { calendar: 'gregory', dateStyle: 'medium', timeZone: 'UTC' })}`
    : `وقت الالتقاط: ${date(story.captured_at)}`;
}

// Translate service messages only when presenting them; persisted content stays unchanged.
function serviceMessage(message) {
  const messages = {
    'Bearer token required': 'أدخل رمز الوصول للمتابعة.',
    'Conflicting name or referenced record': 'الاسم مستخدم أو السجل مرتبط ببيانات أخرى. غيّر الاسم أو راجع البيانات المرتبطة.',
    'Database unavailable': 'قاعدة البيانات غير متاحة. اطلب من المسؤول فحصها، ثم أعد المحاولة.',
    'Invalid request payload or identifier': 'البيانات أو المعرّف غير صالح. راجع الحقول وحدّث الصفحة، ثم أعد المحاولة.',
    'Record not found': 'السجل غير موجود. حدّث الصفحة لعرض البيانات الحالية.',
    'At least one column is required': 'يجب إبقاء قسم واحد على الأقل. أضف قسمًا قبل الحذف.',
    'Move stories before deleting this column': 'انقل الأخبار إلى قسم آخر قبل حذف هذا القسم.',
    'Completed stories cannot be regenerated': 'لا يمكن إعادة توليد الأخبار المكتملة. حرّر المقال في Ghost بعد تسليمه.',
    'Article editing belongs to Ghost. EpiNews retains the generation snapshot.': 'يُحرَّر الخبر هنا قبل مراجعته فقط. بعد الاعتماد حرّره في Ghost.',
    'Article handed off to Ghost; edit it in Ghost': 'سُلّم المقال إلى Ghost. حرّره هناك.',
    'Job is currently processing': 'المهمة قيد المعالجة. انتظر، ثم حدّث الصفحة.',
    'Use a publicly resolvable HTTP or HTTPS URL without credentials': 'أدخل رابط HTTP أو HTTPS متاحًا للعامة، دون بيانات وصول ضمن الرابط.',
    'Invalid ChangeDetection create response; synchronize to import the watch': 'استجابة إنشاء المصدر من ChangeDetection غير صالحة. زامن المصادر لاستيراده.',
    'ChangeDetection request failed; check service URL, credentials and availability': 'تعذر الاتصال بخدمة ChangeDetection. اطلب من المسؤول فحص عنوانها وبيانات الوصول وتوفر الخدمة.',
    'Watch details unavailable; check ChangeDetection': 'تفاصيل مراقبة المصدر غير متاحة. افحص المصدر في ChangeDetection، ثم أعد المزامنة.',
    'ChangeDetection watch failed; inspect the watch in ChangeDetection': 'تعذرت مراقبة المصدر. افحص إعداداته في ChangeDetection، ثم أعد المزامنة.',
    'Snapshot history unavailable; check ChangeDetection': 'سجل اللقطات غير متاح. افحص ChangeDetection، ثم أعد المزامنة.',
    'Snapshot capture failed; unavailable snapshots will be retried': 'تعذر جلب بعض اللقطات. ستُعاد محاولة جلب اللقطات غير المتاحة تلقائيًا.',
    'Some sources could not be synchronized': 'تعذرت مزامنة بعض المصادر. راجع أخطاء المصادر، ثم أعد المزامنة.',
    'Some sources could not be synchronized; inspect source errors': 'تعذرت مزامنة بعض المصادر. راجع أخطاء المصادر، ثم أعد المزامنة.',
    'ChangeDetection synchronization failed; check source errors and service configuration': 'تعذرت مزامنة ChangeDetection. راجع أخطاء المصادر وإعدادات الخدمة، ثم أعد المزامنة.',
    'Invalid ChangeDetection response': 'استجابة ChangeDetection غير صالحة. اطلب من المسؤول فحص الخدمة، ثم أعد المزامنة.',
    'Configure LLM_BASE_URL, LLM_API_KEY and LLM_MODEL': 'اطلب من المسؤول إعداد LLM_BASE_URL وLLM_API_KEY وLLM_MODEL، ثم حدّث الصفحة.',
    'Model request failed; check endpoint, credentials, model and availability': 'تعذر الاتصال بالنموذج. اطلب من المسؤول فحص عنوان الخدمة وبيانات الوصول واسم النموذج وتوفره.',
    'Model returned invalid story JSON or an unknown column': 'أعاد النموذج بيانات أخبار غير صالحة بصيغة JSON أو قسمًا غير معروف. راجع إعدادات النموذج والأقسام، ثم أعد المحاولة.',
    'Worker lease expired; queued again': 'انتهت مهلة المعالجة. أُعيدت المهمة إلى قائمة الانتظار تلقائيًا.',
    'Could not save story; column may have changed': 'تعذر حفظ الخبر؛ ربما تغيّر القسم. راجع الأقسام، ثم أعد المحاولة.',
    'Synchronization already running': 'المزامنة جارية بالفعل. حدّث الصفحة لاحقًا للاطلاع على النتيجة.',
    'Sources synchronized': 'تمت مزامنة المصادر.',
    'Column deleted': 'تم حذف القسم.',
    'Job queued for retry': 'أُضيفت المهمة إلى قائمة الانتظار لإعادة المحاولة.',
    'Story approved': 'اعتُمد الخبر للنشر.',
    'Only stories awaiting review can be assessed': 'يمكن تقييم الأخبار التي تنتظر المراجعة فقط. حدّث الصفحة لعرض حالتها الحالية.',
    'Assessment is disabled or its model is not configured': 'التقييم معطّل أو إعداد نموذجه غير مكتمل. اطلب من المسؤول إكمال الإعداد.',
    'Assessment request identity already used': 'طلب التقييم مرتبط بنسخة أخرى. حدّث الصفحة قبل طلب تقييم جديد.',
    'Retry requires a failed current assessment; use a new request_id to reassess': 'تغيّرت حالة التقييم. حدّث الصفحة، ثم اطلب تقييمًا جديدًا عند الحاجة.',
    'TypeSafe assessment unavailable; retry scheduled': 'تعذر التقييم؛ جُدولت إعادة المحاولة. يمكنك إعادة محاولة التقييم الآن.',
    'Ghost publishing must be enabled and configured to create the newsletter draft': 'فعّل النشر إلى Ghost وأكمل إعداده قبل إعداد النشرة.',
    'Newsletter preparation already running': 'إعداد النشرة جارٍ بالفعل. حدّث الصفحة بعد قليل.',
    'No delivered stories in the epidemiological week; nothing to summarize': 'لا توجد أخبار منشورة في الأسبوع الوبائي الماضي لتلخيصها.',
    'NEWSLETTER_EPI_WEEK must be iso or mmwr': 'قيمة NEWSLETTER_EPI_WEEK غير صالحة (iso أو mmwr). اطلب من المسؤول تصحيحها.',
    'Model returned an invalid newsletter; retry or prepare it manually': 'أعاد النموذج نشرة غير صالحة أو غير مستندة إلى الأخبار. أعد المحاولة أو أعدّها يدويًا في Ghost.',
    'Uncertain Ghost write: draft not found. Inspect Ghost; retry only rechecks identity.': 'نتيجة إنشاء المسودة في Ghost غير مؤكدة ولم يُعثر عليها. افحص Ghost؛ إعادة المحاولة تتحقق فقط ولا تنشئ نسخة جديدة.',
    'NEWSLETTER_WEEKDAY must be a weekday name in English or empty': 'قيمة NEWSLETTER_WEEKDAY غير صالحة. اطلب من المسؤول تصحيحها.',
    'RELEVANCE_FILTER_URL must be an HTTPS address without credentials or query': 'عنوان RELEVANCE_FILTER_URL غير صالح. اطلب من المسؤول تصحيحه.',
    'EMBEDDING_BASE_URL must be an HTTP(S) address without credentials or query': 'عنوان EMBEDDING_BASE_URL غير صالح. اطلب من المسؤول تصحيحه.',
    'NEWSROOM_TIMEZONE must be an IANA time zone such as Asia/Riyadh': 'قيمة NEWSROOM_TIMEZONE غير صالحة. اطلب من المسؤول تصحيحها.',
    'SOCIAL_WEBHOOK_URLS must list HTTPS webhook addresses separated by spaces or commas': 'عناوين SOCIAL_WEBHOOK_URLS غير صالحة؛ يجب أن تبدأ بـ https وتُفصل بمسافات أو فواصل. اطلب من المسؤول تصحيحها.',
    'IMAGE_OUTPUT_FORMAT must be png, jpeg, webp or empty': 'قيمة IMAGE_OUTPUT_FORMAT غير صالحة. اطلب من المسؤول تصحيحها.',
    'Configure SOCIAL_WEBHOOK_URLS to send stories to social media': 'لم يُضبط أي Webhook للنشر. أضف العناوين في SOCIAL_WEBHOOK_URLS.',
    'Send to social media after the story reaches Ghost': 'يُرسل الخبر إلى المنصات بعد وصوله إلى Ghost.',
    'Social media delivery in progress': 'الإرسال إلى المنصات جارٍ الآن. حدّث الصفحة بعد قليل.',
    'Already sent, or the outcome is unknown; check X and Instagram, then confirm the resend': 'أُرسل الخبر من قبل أو نتيجة الإرسال غير معروفة. تحقّق من X وإنستغرام ثم أكّد إعادة الإرسال.',
    'Webhook unreachable; nothing was sent': 'تعذر الوصول إلى الـWebhook ولم يُرسل شيء. ستُعاد المحاولة تلقائيًا.',
    'Webhook outcome unknown; check X and Instagram before resending': 'نتيجة الإرسال غير معروفة. تحقّق من X وإنستغرام قبل إعادة الإرسال.',
    'Delivery was interrupted; check X and Instagram before resending': 'انقطع الإرسال. تحقّق من X وإنستغرام قبل إعادة الإرسال.',
    'Ghost unavailable; nothing was sent, will retry': 'Ghost غير متاح ولم يُرسل شيء. ستُعاد المحاولة تلقائيًا.',
    'Ghost post is not published; publish it in Ghost, then send again': 'المقال غير منشور في Ghost. انشره أولًا ثم أرسله مجددًا.',
    'Story rejected': 'رُفض الخبر ولن يُنشر.',
    'Story already approved': 'الخبر معتمد بالفعل. حدّث الصفحة لعرض حالته الحالية.',
    'Only stories awaiting review can be rejected': 'يمكن رفض الأخبار التي تنتظر المراجعة فقط. حدّث الصفحة لعرض حالتها الحالية.',
    'DISCOVERY_INTERVAL_HOURS must be between 0 and 720': 'إعداد DISCOVERY_INTERVAL_HOURS غير صالح؛ يجب أن يكون بين 0 و720 ساعة. اطلب من المسؤول تصحيحه.',
  };
  return Object.hasOwn(messages, message) ? messages[message] : `تفاصيل من الخادم: ${message}. راجع الإعدادات أو اطلب مساعدة المسؤول.`;
}

function rememberToken(value) {
  token = value;
  try {
    if (value) sessionStorage.setItem('newsroom-token', value);
    else sessionStorage.removeItem('newsroom-token');
  } catch { /* In-memory authentication still works for this page. */ }
  $('#logout').hidden = !value;
}

function requireAuth() {
  generation++;
  const wasVisible = !$('#auth').hidden;
  $('#auth').hidden = false;
  $('#workspace').hidden = true;
  if (token) $('#auth-error').textContent = 'رمز الوصول غير مقبول. تحقّق منه وأعد المحاولة.';
  else if (!wasVisible) $('#auth-error').textContent = '';
  rememberToken('');
  $('#token').focus();
}

async function api(path, method = 'GET', body, timeout = 30000) {
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}) },
      ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
      cache: 'no-store',
      signal: AbortSignal.timeout(timeout),
    });
  } catch {
    throw new Error(method === 'GET' ? 'تعذر الاتصال بالخادم. تحقّق من اتصالك وأعد المحاولة.' : 'لم يستجب الخادم. ربما وصل التغيير إليه. حدّث الصفحة للتحقّق قبل إعادة المحاولة.');
  }
  if (response.status === 401) {
    requireAuth();
    const error = new Error('سجّل الدخول للمتابعة.');
    error.auth = true;
    throw error;
  }
  const text = await response.text();
  let payload;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = null; }
  if (!response.ok) {
    const detail = payload?.detail || payload?.error || payload?.message;
    throw new Error(typeof detail === 'string' ? serviceMessage(detail) : `تعذر تنفيذ الطلب (${response.status}). راجع البيانات وأعد المحاولة.`);
  }
  if (method === 'GET' && !payload) throw new Error('تعذرت قراءة استجابة الخادم. اطلب من المسؤول فحص الخدمة، ثم أعد المحاولة.');
  return payload;
}

function route() {
  return ['sources', 'processing', 'topics', 'newsletter'].includes(location.hash.slice(1)) ? location.hash.slice(1) : 'newsroom';
}

function announce(message) { $('#announcement').textContent = message; }

function resolveDraft() {
  const form = view.querySelector('form.editor');
  if (!form) return true;
  if (!confirm('هل تريد تجاهل التغييرات غير المحفوظة؟ اختر إلغاء لمواصلة التحرير.')) {
    form.querySelector('input, textarea')?.focus();
    return false;
  }
  form.dispatchEvent(new Event('reset'));
  return true;
}

function empty(title, description, destination, label) {
  const node = element('div', undefined, 'empty');
  node.append(element('h2', title), element('p', description));
  if (destination) {
    const link = element('a', label, 'button');
    link.href = destination;
    node.append(link);
  }
  return node;
}

function field(form, labelText, name, value = '', kind = 'text', required = true) {
  const id = `field-${++fieldNumber}`;
  const label = element('label', labelText);
  label.htmlFor = id;
  const input = element(kind === 'textarea' ? 'textarea' : 'input');
  input.id = id;
  input.name = name;
  input.dir = kind === 'url' ? 'ltr' : 'auto';
  if (input.tagName === 'INPUT') input.type = kind;
  input.required = required;
  input.value = value;
  form.append(label, input);
  return input;
}

// A single inline form pattern keeps drafts and server errors together.
function editor(host, trigger, title, build, save, success) {
  const existing = view.querySelector('form.editor');
  if (existing) {
    announce('احفظ التعديلات المفتوحة أو ألغها قبل تحرير عنصر آخر.');
    existing.querySelector('input, textarea')?.focus();
    return;
  }
  trigger.hidden = true;
  const form = element('form', undefined, 'editor');
  form.addEventListener('reset', () => { form.remove(); trigger.hidden = false; });
  const fields = element('fieldset');
  const error = element('p', '', 'error');
  error.setAttribute('role', 'alert');
  const submit = element('button', 'حفظ', 'primary');
  submit.type = 'submit';
  const cancel = button('إلغاء', () => { form.remove(); trigger.hidden = false; trigger.focus(); });
  const actions = element('div', undefined, 'actions');
  actions.append(submit, cancel);
  form.append(element('h3', title));
  build(fields);
  fields.append(actions);
  form.append(fields, error);
  host.append(form);
  fields.querySelector('input, textarea')?.focus();
  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form));
    for (const key in values) values[key] = values[key].trim();
    if ([...fields.querySelectorAll('[required]')].some((input) => !values[input.name])) {
      error.textContent = 'أكمل الحقول المطلوبة. المسافات وحدها لا تكفي.';
      return;
    }
    fields.disabled = true;
    form.setAttribute('aria-busy', 'true');
    submit.textContent = 'جارٍ الحفظ…';
    error.textContent = '';
    try {
      await save(values);
      form.remove();
      announce(success);
      await load();
      $('#page-title').focus();
    } catch (failure) {
      if (!failure.auth) error.textContent = failure.message;
    } finally {
      fields.disabled = false;
      form.setAttribute('aria-busy', 'false');
      submit.textContent = 'حفظ';
    }
  });
}

async function mutate(control, host, path, method, body, success) {
  if (!resolveDraft()) return;
  const original = control.textContent;
  control.disabled = true;
  control.textContent = 'جارٍ التنفيذ…';
  const error = host.querySelector(':scope > .mutation-error') || element('p', '', 'error mutation-error');
  error.setAttribute('role', 'alert');
  error.textContent = '';
  host.append(error);
  try {
    await api(path, method, body);
    announce(success);
    await load();
    $('#page-title').focus();
  } catch (failure) {
    if (!failure.auth) error.textContent = failure.message;
  } finally {
    control.disabled = false;
    control.textContent = original;
  }
}

function columnFields(fields, column = {}) {
  field(fields, 'اسم القسم', 'name', column.name || '');
  field(fields, 'الوصف أو إرشادات التحرير (اختياري)', 'description', column.description || '', 'textarea', false);
}

const publicationLabels = {
  pending: 'بانتظار التسليم', processing: 'جارٍ التسليم', published: 'سُلّم إلى Ghost',
  failed: 'تعذر التسليم', blocked: 'التسليم متوقف ويحتاج إلى مراجعة',
};

function renderPublicationSummary() {
  const host = $('#publication-status');
  const publication = data.status.publication;
  host.replaceChildren();
  host.hidden = false;
  const title = element('h2', 'التسليم الأولي إلى Ghost');
  title.id = 'publication-title';
  host.append(title);
  if (!publication) {
    host.append(element('p', 'حالة خدمة النشر غير متاحة. حدّث الصفحة للتحقّق.'));
    return;
  }
  let message = 'إعداد خدمة النشر غير معروف. حدّث الصفحة للتحقّق.';
  if (publication.enabled === false) message = 'النشر التلقائي معطّل. قد تبقى الأخبار المنشورة سابقًا متاحة للعامة.';
  else if (publication.configured === false) message = 'إعداد النشر غير مكتمل. اطلب من المسؤول إكماله؛ تبقى الأخبار المؤهلة في الانتظار.';
  else if (publication.enabled === true && publication.configured === true) message = 'النشر التلقائي مفعّل وإعداد الاتصال مكتمل.';
  host.append(element('p', message));
  if (publication.activated_at) host.append(element('p', `بداية تفعيل النشر: ${date(publication.activated_at)}`));
  const counts = Object.entries(publicationLabels)
    .filter(([key]) => Number.isInteger(publication.counts?.[key]) && publication.counts[key] >= 0)
    .map(([key, label]) => `${label}: ${publication.counts[key]}`);
  if (counts.length) host.append(element('p', counts.join(' · ')));
  if (publication.error) host.append(element('p', serviceMessage(publication.error), 'error'));
}

function renderPublication(host, story) {
  host.replaceChildren();
  const status = story.publication_status;
  const known = Object.hasOwn(publicationLabels, status);
  let label = known ? publicationLabels[status] : 'الحالة غير متاحة';
  const review = story.review_status;
  if (status === null) label = review === 'pending' ? 'بانتظار اعتماد المحرر' : review === 'rejected' ? 'لن يُنشر — الخبر مرفوض' : 'خاص — خبر سابق غير مشمول بالنشر';
  const badge = element('span', `التسليم: ${label}`, 'state');
  if (status === 'published' && story.ghost_status === 'draft') badge.textContent = 'التسليم: سُلّم إلى Ghost كمسودة';
  if (status === 'published') badge.classList.add('complete');
  else if (['failed', 'blocked', 'processing'].includes(status)) badge.classList.add(status);
  host.append(badge);
  if (status === null) {
    if (review === 'pending') host.append(element('p', 'لن يُرسل الخبر إلى Ghost قبل اعتماده.'));
    else if (review !== 'rejected') host.append(element('p', 'هذه النسخة غير مشمولة بالتسليم التلقائي إلى Ghost.'));
    return;
  }
  if (!known) return;
  if (status === 'published') host.append(element('p', story.ghost_status === 'draft'
    ? 'سُلّم الخبر إلى Ghost مسودةً. افتحه في Ghost لمراجعته ونشره؛ حالته الحالية وتعديلاته في Ghost.'
    : 'تم تأكيد التسليم الأولي؛ حالة المقال الحالية وتعديلاته في Ghost.'));
  if (status === 'pending') host.append(element('p', 'في قائمة النشر التلقائي. حدّث الصفحة لمتابعة الحالة.'));
  if (status === 'blocked') host.append(element('p', 'راجع سبب التوقف مع المسؤول قبل إعادة محاولة النشر.'));
  if (story.publication_error) host.append(element('p', serviceMessage(story.publication_error), 'error'));
  const actions = element('div', undefined, 'actions');
  if (safeURL(story.publication_url)) actions.append(sourceLink(story.ghost_status === 'draft' ? 'معاينة المسودة' : 'عرض الخبر على الموقع', story.publication_url));
  if (['failed', 'blocked'].includes(status)) {
    const retry = button('إعادة محاولة النشر', async () => {
      const current = generation;
      const hadFocus = document.activeElement === retry;
      retry.disabled = true;
      retry.textContent = 'جارٍ طلب إعادة النشر…';
      host.setAttribute('aria-busy', 'true');
      error.textContent = '';
      try {
        await api(`/stories/${encodeURIComponent(story.id)}/publication/retry`, 'POST');
        announce('تم طلب إعادة محاولة التسليم. حدّث الصفحة لمتابعة الحالة.');
        const [stories, statusData] = await Promise.all([api('/stories'), api('/status')]);
        if (current !== generation || !host.isConnected) return;
        const updated = Array.isArray(stories) && stories.find((item) => item.id === story.id);
        if (!updated) throw new Error('تعذر تحديث حالة نشر الخبر. حدّث الصفحة للتحقّق قبل إعادة المحاولة.');
        for (const key of ['publication_status', 'publication_url', 'publication_error']) story[key] = updated[key];
        data.status = statusData;
        const restoreFocus = hadFocus && [retry, document.body].includes(document.activeElement);
        renderPublicationSummary();
        renderPublication(host, story);
        if (restoreFocus) (host.querySelector('button, a') || host).focus();
      } catch (failure) {
        if (!failure.auth) error.textContent = failure.message;
      } finally {
        retry.disabled = false;
        retry.textContent = 'إعادة محاولة النشر';
        host.setAttribute('aria-busy', 'false');
        if (hadFocus && retry.isConnected && document.activeElement === document.body && !$('#workspace').hidden) retry.focus();
      }
    });
    retry.setAttribute('aria-label', `إعادة محاولة نشر الخبر: ${story.headline}`);
    actions.append(retry);
  }
  const error = element('p', '', 'error');
  error.setAttribute('role', 'alert');
  host.append(actions, error);
}

// Keep the persisted generation and delivery trail available beside each snapshot.
function activityLog(jobId) {
  const host = element('details', undefined, 'activity-log');
  host.append(element('summary', 'سجل الخبر'));
  const content = element('div');
  const error = element('p', '', 'error');
  error.setAttribute('role', 'alert');
  const labels = {
    capture_saved: 'حُفظ محتوى المصدر قبل طلب النموذج',
    generation_started: 'بدأت معالجة المهمة',
    llm_started: 'بدأ طلب توليد الخبر من النموذج',
    generation_completed: 'اكتمل التوليد وحُفظ الخبر',
    generation_failed: 'تعذر توليد الخبر أو حفظه؛ جُدولت إعادة المحاولة',
    generation_recovered: 'انتهت مهلة المعالجة وأُعيدت المهمة إلى الانتظار',
    generation_retry_requested: 'طُلبت إعادة محاولة التوليد',
    publication_queued: 'أُضيف الخبر إلى قائمة النشر',
    publication_started: 'بدأت محاولة النشر والتحقق من حالة الخبر في Ghost',
    publication_write_started: 'بدأ إرسال نسخة الخبر إلى Ghost',
    publication_published: 'تأكد التسليم الأولي إلى Ghost',
    publication_failed: 'تعذر تأكيد النشر؛ جُدولت إعادة المحاولة',
    publication_blocked: 'توقف النشر لعدم تأكيد النسخة؛ يحتاج إلى مراجعة',
    publication_recovered: 'انتهت مهلة النشر وأُعيدت المهمة إلى الانتظار',
    publication_retry_requested: 'طُلبت إعادة محاولة النشر',
    story_edited: 'حُفظت تعديلات سابقة في EpiNews قبل انتقال التحرير إلى Ghost',
    story_approved: 'اعتمد المحرر الخبر للنشر',
    story_rejected: 'رفض المحرر الخبر؛ لن يُنشر ما لم يُعتمد لاحقًا',
  };
  const details = {
    story_retained: 'احتُفظ بالخبر الموجود لحماية التعديلات التحريرية.',
    generation_error: 'تعذر جلب المحتوى أو طلب النموذج أو التحقق من مخرجاته. راجع حالة المهمة وإعدادات المصدر والنموذج.',
    story_save_error: 'تعذر حفظ الخبر. راجع قاعدة البيانات والأقسام.',
    ghost_error: 'تعذر الاتصال بـ Ghost أو التحقق من استجابته. راجع حالة النشر.',
    ghost_revision_unconfirmed: 'لم تُثبت النسخة المرسلة. إعادة المحاولة تتحقق منها قبل أي إرسال جديد.',
    ghost_reconciled: 'تأكد التسليم بمراجعة المقال الموجود في Ghost دون إرسال جديد؛ حالة المقال الحالية في Ghost.',
  };
  let loaded = false;
  const refresh = button('تحديث السجل', async () => {
    const current = generation;
    refresh.disabled = true;
    content.setAttribute('aria-busy', 'true');
    error.textContent = '';
    if (!loaded) content.replaceChildren(element('p', 'جارٍ تحميل السجل…'));
    try {
      const events = await api(`/jobs/${encodeURIComponent(jobId)}/events`);
      if (current !== generation || !host.isConnected) return;
      if (!Array.isArray(events)) throw new Error('تعذرت قراءة السجل. أعد المحاولة.');
      const list = element('ol');
      for (const event of events) {
        const item = element('li');
        const time = element('time', date(event.created_at));
        const parsed = new Date(event.created_at);
        if (!Number.isNaN(parsed.getTime())) {
          time.dateTime = parsed.toISOString();
          time.textContent = parsed.toLocaleString('ar', { calendar: 'gregory', dateStyle: 'medium', timeStyle: 'medium' });
        }
        const label = event.detail === 'story_retained' ? 'اكتملت المعالجة مع الاحتفاظ بالخبر الموجود' : (labels[event.event] || 'حدث غير معروف؛ حدّث الصفحة');
        item.append(time, element('p', label));
        const metadata = [];
        if (Number.isInteger(event.attempt)) metadata.push(`المحاولة: ${event.attempt}`);
        if (Number.isInteger(event.revision)) metadata.push(`نسخة النشر: ${event.revision}`);
        if (metadata.length) item.append(element('p', metadata.join(' · ')));
        if (Object.hasOwn(details, event.detail)) item.append(element('p', details[event.detail]));
        list.append(item);
      }
      content.replaceChildren(element('p', 'يعرض السجل الأحداث المسجلة منذ تفعيل هذه الميزة. قد تكون المراحل السابقة غير مسجلة.'), events.length ? list : element('p', 'لا توجد أحداث مسجلة لهذه المهمة بعد.'));
      loaded = true;
    } catch (failure) {
      if (!loaded) content.replaceChildren();
      if (!failure.auth) error.textContent = failure.message;
    } finally {
      refresh.disabled = false;
      content.setAttribute('aria-busy', 'false');
    }
  });
  host.append(content, refresh, error);
  host.addEventListener('toggle', () => { if (host.open && !loaded && !refresh.disabled) refresh.click(); });
  return host;
}

const reviewLabels = { pending: 'بانتظار المراجعة', approved: 'معتمد', rejected: 'مرفوض' };

const assessmentLabels = {
  not_assessed: 'لم يُقيّم', pending: 'بانتظار التقييم', processing: 'جارٍ التقييم',
  complete: 'مكتمل', unavailable: 'غير متاح', outdated: 'قديم — لا يخص النسخة أو إعداد التقييم الحالي',
};
const fidelityLabels = { supported: 'مدعوم بالمصدر', needs_correction: 'يحتاج إلى تصحيح', insufficient_evidence: 'الأدلة غير كافية' };
const preferenceLabels = { favour: 'أقرب إلى تفضيلاتك', neutral: 'لا تفضيل واضح', downrank: 'أقل ملاءمة لتفضيلاتك' };

function renderFeedback(host, story) {
  host.replaceChildren();
  host.append(element('p', 'تفضيلات النشرة', 'feedback-title'));
  const actions = element('div', undefined, 'actions');
  const error = element('p', '', 'error');
  error.setAttribute('role', 'alert');
  for (const [label, text] of [['like', 'أريد أخبارًا كهذا'], ['ignore', 'قلّل أخبارًا كهذا'], ['clear', 'إزالة التفضيل']]) {
    const control = button(text, async () => {
      const current = generation;
      const hadFocus = document.activeElement === control;
      actions.querySelectorAll('button').forEach((node) => { node.disabled = true; });
      host.setAttribute('aria-busy', 'true');
      control.textContent = 'جارٍ الحفظ…';
      error.textContent = '';
      try {
        const updated = await api(`/stories/${encodeURIComponent(story.id)}/feedback`, 'POST', { label });
        if (current !== generation || !host.isConnected) return;
        if (updated?.id !== story.id || !Object.hasOwn(updated, 'feedback')) throw new Error('تعذر التحقق من حفظ التفضيل. حدّث الصفحة ثم أعد المحاولة.');
        story.feedback = updated.feedback;
        renderFeedback(host, story);
        announce(label === 'clear' ? 'أُزيل التفضيل من أمثلة التقييم القادمة.' : 'حُفظ تفضيلك لتوجيه التقييمات والنشرات القادمة.');
        if (hadFocus && [control, document.body].includes(document.activeElement)) (host.querySelector(`[data-label="${label}"]:not([hidden])`) || host.querySelector('button:not([hidden])') || host).focus();
      } catch (failure) {
        if (!failure.auth) error.textContent = failure.message;
      } finally {
        host.setAttribute('aria-busy', 'false');
        if (control.isConnected) {
          actions.querySelectorAll('button').forEach((node) => { node.disabled = false; });
          control.textContent = text;
          if (hadFocus && document.activeElement === document.body && !$('#workspace').hidden) control.focus();
        }
      }
    });
    control.dataset.label = label;
    control.setAttribute('aria-label', `${text}: ${story.headline}`);
    if (label === 'clear') control.hidden = !['like', 'ignore'].includes(story.feedback?.label);
    else control.setAttribute('aria-pressed', String(story.feedback?.label === label));
    actions.append(control);
  }
  host.append(actions, element('p', 'يخص النسخة المحفوظة. يوجّه الأخبار القادمة دون رفض الخبر أو إخفائه؛ يمكنك تغييره أو إزالته.'), error);
}

function calibrationPanel() {
  const host = element('details', undefined, 'activity-log');
  host.append(element('summary', 'متابعة توافق التقييم مع تفضيلاتك'));
  const content = element('div');
  const loadStats = async () => {
    const hadFocus = document.activeElement === content.querySelector('button');
    content.replaceChildren(element('p', 'جارٍ تحميل نتائج المعايرة…'));
    content.setAttribute('aria-busy', 'true');
    try {
      const stats = await api('/preferences/calibration');
      if (!host.isConnected) return;
      content.replaceChildren(element('p', `أخبار صنّفتها: ${stats.labelled} · لها توقع سابق: ${stats.predicted} · توقعات اتجاهية واثقة: ${stats.confident}`));
      content.append(element('p', stats.agreement_rate == null ? 'سيظهر التوافق بعد تصنيف أخبار لها توقعات اتجاهية سابقة.' : `التوافق: ${Math.round(stats.agreement_rate * 100)}% · تفضيل غير مطابق: ${stats.false_favour} · خفض أولوية غير مطابق: ${stats.false_downrank}`));
      content.append(element('p', 'نقارن أول تصنيف بتوقع محفوظ قبله فقط. التوقعات المحايدة لا تدخل في نسبة التوافق؛ تغيير التصنيف لا يعيد كتابة النتيجة السابقة.'));
      for (const group of stats.breakdown || []) {
        const line = element('p');
        line.append(element('bdi', `${group.model} / ${group.rubric_version}`), ` · متوافق: ${group.agreement}/${group.confident} · محايد: ${group.neutral}`);
        content.append(line);
      }
      for (const week of stats.weekly || []) content.append(element('p', `أسبوع ${week.week_start}: توقعات سابقة ${week.predicted} · متوافق ${week.agreement}/${week.confident}`));
    } catch (failure) {
      if (!failure.auth) {
        content.replaceChildren(element('p', failure.message, 'error'));
        content.querySelector('p').setAttribute('role', 'alert');
      }
    } finally {
      content.setAttribute('aria-busy', 'false');
      if (host.isConnected) {
        const refresh = button('تحديث نتائج المعايرة', loadStats);
        content.append(refresh);
        if (hadFocus && document.activeElement === document.body && !$('#workspace').hidden) refresh.focus();
      }
    }
  };
  host.append(content);
  host.addEventListener('toggle', () => { if (host.open && !content.children.length) loadStats(); });
  return host;
}

function renderAssessmentSummary() {
  const host = $('#assessment-status');
  host.replaceChildren(element('h2', 'التقييم الاستشاري'));
  const assessment = data.status?.assessment;
  let message = 'حالة التقييم غير متاحة. حدّث الصفحة للتحقّق.';
  if (assessment?.enabled === false) message = 'التقييم معطّل. مراجعة الأخبار واعتمادها متاحان.';
  else if (assessment?.configured === false) message = 'إعداد التقييم غير مكتمل. اطلب من المسؤول إكماله؛ مراجعة الأخبار واعتمادها متاحان.';
  else if (assessment?.enabled && assessment.configured) message = 'التقييم مفعّل. النتائج استشارية؛ قرار النشر للمحرر.';
  host.append(element('p', message));
  const counts = Object.entries(assessmentLabels)
    .filter(([key]) => Number.isInteger(assessment?.counts?.[key]))
    .map(([key, label]) => `${label}: ${assessment.counts[key]}`);
  if (counts.length) host.append(element('p', counts.join(' · ')));
}

function renderAssessment(host, story) {
  host.replaceChildren();
  const assessment = story.assessment || { status: 'not_assessed' };
  const status = assessment.status;
  const badge = element('span', `التقييم: ${assessmentLabels[status] || 'حالة غير معروفة'}`, 'state');
  if (status === 'unavailable') badge.classList.add('failed');
  if (['pending', 'processing'].includes(status)) badge.classList.add('processing');
  if (status === 'outdated' || (status === 'complete' && !assessment.eligible)) badge.classList.add('blocked');
  host.append(badge);
  if (assessment.fidelity_verdict) {
    const confidence = Number.isFinite(assessment.fidelity_confidence) ? `${Math.round(assessment.fidelity_confidence * 100)}%` : 'غير متاحة';
    host.append(element('p', `مطابقة المصدر: ${fidelityLabels[assessment.fidelity_verdict] || 'غير معروفة'} · الثقة: ${confidence}`));
  }
  if (['complete', 'outdated'].includes(status)) {
    const score = (value) => Number.isFinite(value) ? String(Number(value.toFixed(2))) : 'غير متاح';
    host.append(element('p', `الأدلة: ${score(assessment.evidence_score)}/4 · الأهمية الصحية: ${score(assessment.significance_score)}/4 · المستجدات: ${score(assessment.updates_score)}/4 · الإجمالي: ${score(assessment.overall_score)}/100`));
    host.append(element('p', status === 'outdated' ? 'نتيجة سابقة؛ لا تُستخدم في الترتيب المقترح.'
      : assessment.eligible ? 'مؤهل للترتيب المقترح؛ الاعتماد قرار المحرر.' : 'غير مؤهل للترتيب المقترح؛ يبقى الخبر متاحًا للمراجعة والاعتماد.'));
  }
  if (assessment.completed_at) host.append(element('p', `وقت التقييم: ${date(assessment.completed_at)}`));
  if (assessment.preference && ['complete', 'outdated'].includes(status)) {
    const preference = assessment.preference;
    const uncertain = preference.confidence < 0.7 ? ' · ثقة منخفضة — محايد في الترتيب' : '';
    host.append(element('p', `ملاءمة التفضيلات: ${preferenceLabels[preference.choice] || 'غير معروفة'} · الثقة: ${Math.round(preference.confidence * 100)}%${uncertain}`));
  }
  if (assessment.id != null) {
    const details = element('details');
    details.append(element('summary', 'تفاصيل التقييم'));
    const provenance = element('p');
    provenance.append(`نسخة الخبر: ${story.revision} · النسخة المقيّمة: ${assessment.story_revision} · النموذج: `,
      element('bdi', assessment.model || 'غير معروف'), ' · معيار التقييم: ', element('bdi', assessment.rubric_version || 'غير معروف'));
    details.append(provenance, element('p', `طُلب: ${date(assessment.created_at)} · المحاولات: ${assessment.attempts ?? 0}`));
    if (['pending', 'unavailable'].includes(status)) details.append(element('p', `موعد المحاولة: ${date(assessment.available_at)}`));
    host.append(details);
  }
  if (assessment.error) host.append(element('p', serviceMessage(assessment.error), 'error'));
  if (story.review_status !== 'pending' || !Object.hasOwn(assessmentLabels, status)) return;
  const frozenRetry = status === 'unavailable';
  const label = frozenRetry ? 'إعادة محاولة التقييم' : status === 'not_assessed' ? 'طلب تقييم' : 'طلب تقييم جديد';
  let requestId;
  const error = element('p', '', 'error');
  error.setAttribute('role', 'alert');
  const retry = button(label, async () => {
    const current = generation;
    const hadFocus = document.activeElement === retry;
    retry.disabled = true;
    retry.textContent = 'جارٍ طلب التقييم…';
    host.setAttribute('aria-busy', 'true');
    error.textContent = '';
    try {
      if (!frozenRetry) requestId ||= crypto.randomUUID();
      const updated = await api(`/stories/${encodeURIComponent(story.id)}/assessment/retry`, 'POST', frozenRetry ? undefined : { request_id: requestId });
      if (current !== generation || !host.isConnected) return;
      if (updated?.id !== story.id || !updated.assessment) throw new Error('تعذر تحديث التقييم. حدّث الصفحة للتحقّق قبل إعادة المحاولة.');
      story.assessment = updated.assessment;
      story.revision = updated.revision;
      renderAssessment(host, story);
      announce('طُلب التقييم فقط؛ لم يتغيّر قرار المراجعة أو النشر. حدّث الصفحة لمتابعة النتيجة.');
      if (hadFocus && [retry, document.body].includes(document.activeElement)) (host.querySelector('button') || host).focus();
    } catch (failure) {
      if (!failure.auth) error.textContent = failure.message;
    } finally {
      host.setAttribute('aria-busy', 'false');
      if (retry.isConnected) {
        retry.disabled = false;
        retry.textContent = label;
        if (hadFocus && document.activeElement === document.body && !$('#workspace').hidden) retry.focus();
      }
    }
  });
  retry.disabled = data.status?.assessment?.enabled !== true || data.status?.assessment?.configured !== true;
  retry.setAttribute('aria-label', `${label}: ${story.headline}`);
  host.append(retry, error);
  host.append(element('p', frozenRetry ? 'يعيد المحاولة بالمدخلات المحفوظة نفسها، دون إعادة توليد الخبر.'
    : 'ينشئ تقييمًا للنسخة المحفوظة، دون إعادة توليد الخبر. التعديلات غير المحفوظة لا تدخل في التقييم.'));
  if (retry.disabled) host.append(element('p', 'فعّل التقييم وأكمل إعداد النموذج لطلب تقييم.'));
}

// Approval decides whether a generated story may be delivered; Ghost still owns edits afterwards.
function renderReview(host, story) {
  const status = story.review_status;
  if (!Object.hasOwn(reviewLabels, status)) return;
  const badge = element('span', `المراجعة: ${reviewLabels[status]}`, 'state');
  badge.classList.add({ pending: 'processing', approved: 'complete', rejected: 'failed' }[status]);
  host.append(badge);
  if (story.duplicate_story_id != null && status !== 'approved') {
    const percent = Number.isFinite(Number(story.duplicate_score)) ? ` (تشابه ${Math.round(Number(story.duplicate_score) * 100)}%)` : '';
    const note = element('p', `قد يكون مكررًا: يشبه خبرًا سابقًا${percent}: `, 'duplicate');
    const earlier = element('bdi', `«${story.duplicate_headline || `الخبر رقم ${story.duplicate_story_id}`}»`);
    note.append(earlier, '. قارن بينهما قبل الاعتماد، وارفض هذا الخبر إن كان الحدث نفسه.');
    host.append(note);
  }
  if (status === 'approved') return;
  host.append(element('p', status === 'pending'
    ? 'راجع العنوان والنص والمصدر وحرّرها عند الحاجة. «اعتماد ونشر» ينشر الخبر مباشرة؛ «اعتماد كمسودة» يرسله إلى Ghost مسودةً لتنشرها بنفسك. الرفض يبقيه خاصًا ويمكن التراجع عنه.'
    : 'لن يُنشر هذا الخبر. يمكنك اعتماده لاحقًا إن تغيّر قرارك.'));
  const actions = element('div', undefined, 'actions');
  const path = `/stories/${encodeURIComponent(story.id)}`;
  const publish = button('اعتماد ونشر', () => mutate(publish, host, `${path}/approve`, 'POST', { mode: 'publish' }, 'اعتُمد الخبر وأُضيف إلى قائمة النشر.'), 'primary');
  publish.setAttribute('aria-label', `اعتماد الخبر ونشره مباشرة: ${story.headline}`);
  const draft = button('اعتماد كمسودة', () => mutate(draft, host, `${path}/approve`, 'POST', { mode: 'draft' }, 'اعتُمد الخبر وسيُرسل إلى Ghost مسودةً.'));
  draft.setAttribute('aria-label', `اعتماد الخبر وإرساله إلى Ghost مسودةً: ${story.headline}`);
  actions.append(publish, draft);
  if (status === 'pending') {
    const edit = button('تحرير قبل الاعتماد', () => editor(host, edit, 'تحرير الخبر قبل الاعتماد', (fields) => {
      field(fields, 'العنوان (يُفضَّل ألا يتجاوز 90 حرفًا)', 'headline', story.headline).maxLength = 255;
      const body = field(fields, 'النص (افصل الفقرتين بسطر فارغ)', 'body', story.body, 'textarea');
      body.rows = 8;
      const id = `field-${++fieldNumber}`;
      const label = element('label', 'القسم');
      label.htmlFor = id;
      const topic = element('select');
      topic.id = id;
      topic.name = 'column_id';
      for (const column of data.columns || []) {
        const option = element('option', column.name);
        option.value = String(column.id);
        option.selected = column.id === story.column_id;
        topic.append(option);
      }
      fields.append(label, topic);
    }, (values) => api(path, 'PATCH', { headline: values.headline, body: values.body, column_id: Number(values.column_id) }),
    'حُفظت تعديلات الخبر. راجعه ثم اعتمده.'));
    edit.setAttribute('aria-label', `تحرير الخبر قبل الاعتماد: ${story.headline}`);
    const reject = button('رفض', () => mutate(reject, host, `${path}/reject`, 'POST', undefined, 'رُفض الخبر ولن يُنشر.'));
    reject.setAttribute('aria-label', `رفض الخبر: ${story.headline}`);
    actions.append(edit, reject);
  }
  host.append(actions);
}

const socialStates = {
  pending: 'في الانتظار',
  sending: 'جارٍ الإرسال',
  delivered: 'أُرسل',
  failed: 'تعذر الإرسال',
  uncertain: 'غير مؤكد',
};

function webhookError(message) {
  const rejected = /^Webhook rejected the request \(HTTP (\d{3})\)/.exec(message);
  if (rejected) return `رفض الـWebhook الطلب (HTTP ${rejected[1]}). راجع إعداد التطبيق في IFTTT أو Make.`;
  const answered = /^Webhook answered HTTP (\d{3})/.exec(message);
  if (answered) return `ردّ الـWebhook برمز HTTP ${answered[1]}. تحقّق من X وإنستغرام قبل إعادة الإرسال.`;
  return serviceMessage(message);
}

// Outgoing webhooks (IFTTT, Make…): automatic for directly published stories, manual for drafts.
function renderSocial(host, story) {
  const deliveries = Array.isArray(story.social) ? story.social : [];
  const configured = data.status?.social?.configured === true;
  if (!configured && deliveries.length === 0) return;
  const box = element('div', undefined, 'social');
  box.append(element('p', 'الإرسال التلقائي عبر Webhook', 'social-title'));
  if (deliveries.length) {
    const list = element('ul', undefined, 'social-list');
    for (const item of deliveries) {
      const entry = element('li');
      entry.append(element('bdi', item.host), ` — ${socialStates[item.status] || item.status}`);
      if (item.error) entry.append(element('span', ` (${webhookError(item.error)})`, 'muted'));
      list.append(entry);
    }
    box.append(list);
  } else if (story.ghost_status === 'draft') {
    box.append(element('p', 'انشر المقال في Ghost أولًا، ثم أرسله إلى المنصات.', 'muted'));
  } else {
    box.append(element('p', 'سيُرسل تلقائيًا خلال دقائق.', 'muted'));
  }
  if (configured) {
    const sent = deliveries.some((item) => item.status === 'delivered' || item.status === 'uncertain');
    const send = button(sent ? 'إعادة الإرسال إلى المنصات' : 'إرسال إلى المنصات', () => {
      if (sent && !confirm('قد يكون الخبر منشورًا بالفعل على X أو إنستغرام. تحقّق أولًا لتجنّب التكرار. هل تريد إعادة الإرسال؟')) return;
      mutate(send, box, `/stories/${encodeURIComponent(story.id)}/social`, 'POST', { resend: sent },
        'أُضيف الخبر إلى قائمة الإرسال. سيُرسل خلال دقيقة تقريبًا.');
    });
    send.setAttribute('aria-label', `${send.textContent}: ${story.headline}`);
    box.append(send);
  }
  host.append(box);
}

// Free, manual sharing: X's web intent and copy-ready Instagram text; no paid API calls.
function renderSharing(host, story) {
  if (story.publication_status !== 'published' || !safeURL(story.publication_url)) return;
  if (story.ghost_status === 'draft') {
    if (data.status?.social?.configured !== true && !(Array.isArray(story.social) && story.social.length)) return;
    host.append(element('h4', 'المشاركة'));
    renderSocial(host, story);
    return;
  }
  host.append(element('h4', 'المشاركة'));
  const actions = element('div', undefined, 'actions');
  const tweet = `${story.headline}\n\n${safeURL(story.publication_url)}\n#رادار_صحة`;
  const x = sourceLink('نشر على X', `https://x.com/intent/tweet?text=${encodeURIComponent(tweet)}`);
  x.className = 'button quiet';
  x.setAttribute('aria-label', `نشر الخبر على X: ${story.headline} (يفتح في علامة تبويب جديدة)`);
  actions.append(x);
  const caption = `${story.headline}\n\n${story.body}\n\nالمصدر: ${story.source_title}\nالتفاصيل عبر الرابط في النبذة.\n#رادار_صحة #صحة_عامة`;
  const copy = button('نسخ نص إنستغرام', async () => {
    try {
      await navigator.clipboard.writeText(caption);
      announce('نُسخ نص إنستغرام. الصقه مع صورة المقال في التطبيق.');
    } catch {
      announce('تعذر النسخ تلقائيًا. انسخ النص من بطاقة الخبر يدويًا.');
    }
  });
  copy.setAttribute('aria-label', `نسخ نص إنستغرام للخبر: ${story.headline}`);
  actions.append(copy);
  if (safeURL(story.image_url)) {
    const image = sourceLink('فتح صورة المقال', story.image_url);
    image.className = 'button quiet';
    actions.append(image);
  }
  host.append(actions);
  renderSocial(host, story);
}

function storyCard(story) {
  const card = element('article', undefined, 'story');
  card.id = `story-${story.id}`;
  const meta = element('div', undefined, 'story-meta');
  meta.append(sourceLink(story.source_title, story.source_url));
  const time = element('time', storyDate(story));
  if (story.source_published_at) time.dateTime = story.source_published_at;
  else if (story.captured_at && !Number.isNaN(new Date(story.captured_at).getTime())) time.dateTime = new Date(story.captured_at).toISOString();
  meta.append(time);
  const headline = element('h3', story.headline);
  const body = element('p', story.body, 'story-body');
  headline.dir = body.dir = 'auto';
  card.append(meta, headline, body);
  const assessment = element('div', undefined, 'assessment');
  assessment.tabIndex = -1;
  renderAssessment(assessment, story);
  card.append(assessment);
  const feedback = element('div', undefined, 'feedback');
  feedback.tabIndex = -1;
  renderFeedback(feedback, story);
  card.append(feedback);
  const review = element('div', undefined, 'review');
  renderReview(review, story);
  if (review.children?.length !== 0) card.append(review);
  const publication = element('div', undefined, 'publication');
  publication.tabIndex = -1;
  renderPublication(publication, story);
  card.append(publication);
  const sharing = element('div', undefined, 'sharing');
  renderSharing(sharing, story);
  if (sharing.children?.length !== 0) card.append(sharing);
  const actions = element('div', undefined, 'actions');
  const hasPost = typeof story.ghost_post_id === 'string' && story.ghost_post_id.trim() !== '';
  const edit = element('a', hasPost ? 'تحرير في Ghost' : 'فتح مقالات Ghost', 'button quiet');
  edit.href = hasPost ? `/ghost/#/editor/post/${encodeURIComponent(story.ghost_post_id)}` : '/ghost/#/posts/';
  edit.target = '_blank';
  edit.rel = 'noopener noreferrer';
  edit.setAttribute('aria-label', `${edit.textContent}: ${story.headline} (يفتح في علامة تبويب جديدة)`);
  actions.append(edit);
  card.append(actions, activityLog(story.job_id));
  return card;
}

function reviewFilterControl() {
  const counts = data.status?.review?.counts || {};
  const control = element('label', undefined, 'review-filter');
  const select = element('select');
  select.id = 'review-filter';
  const options = [['all', 'كل الأخبار'], ['pending', 'بانتظار المراجعة'], ['approved', 'المعتمدة'], ['rejected', 'المرفوضة']];
  for (const [value, label] of options) {
    const option = element('option', Number.isInteger(counts[value]) ? `${label} (${counts[value]})` : label);
    option.value = value;
    option.selected = value === reviewFilter;
    select.append(option);
  }
  select.addEventListener('change', () => {
    if (!resolveDraft()) { select.value = reviewFilter; return; }
    reviewFilter = select.value;
    view.replaceChildren();
    renderStories();
    announce(`يعرض الآن: ${options.find(([value]) => value === reviewFilter)[1]}.`);
    select.focus();
  });
  control.append(element('span', 'عرض'), select);
  return control;
}

function storyOrderControl() {
  const control = element('label', undefined, 'review-filter');
  const select = element('select');
  select.id = 'story-order';
  for (const [value, label] of [['newest', 'الأحدث'], ['recommended', 'المقترح حسب التقييم']]) {
    const option = element('option', label);
    option.value = value;
    option.selected = value === storyOrder;
    select.append(option);
  }
  const error = element('p', '', 'error');
  error.setAttribute('role', 'alert');
  select.addEventListener('change', async () => {
    const current = generation;
    const requested = select.value;
    const hadFocus = document.activeElement === select;
    select.disabled = true;
    view.setAttribute('aria-busy', 'true');
    error.textContent = '';
    announce('جارٍ ترتيب الأخبار…');
    try {
      const stories = await api(`/stories?order=${requested}`);
      if (current !== generation || !select.isConnected) return;
      if (!Array.isArray(stories)) throw new Error('تعذرت قراءة ترتيب الأخبار. أعد المحاولة.');
      const previous = new Map(data.stories.map((story) => [story.id, story]));
      // Move existing rows so sorting cannot discard an open editor or its draft.
      const list = view.querySelector('.stories');
      const cards = new Map([...(list?.children || [])].map((card) => [card.id, card]));
      data.stories = stories.map((story) => previous.get(story.id) || story);
      storyOrder = requested;
      if (list) for (const story of data.stories) {
        if (reviewFilter === 'all' || story.review_status === reviewFilter) list.append(cards.get(`story-${story.id}`) || storyCard(story));
      }
      else { view.replaceChildren(); renderStories(); }
      announce('حُدّث الترتيب. التقييم استشاري؛ تبقى كل الأخبار متاحة دون استبعاد.');
    } catch (failure) {
      if (!failure.auth) error.textContent = failure.message;
      select.value = storyOrder;
    } finally {
      select.disabled = false;
      if (current === generation) view.setAttribute('aria-busy', 'false');
      if (hadFocus && select.isConnected && document.activeElement === document.body && !$('#workspace').hidden) select.focus();
    }
  });
  control.append(element('span', 'ترتيب'), select);
  const host = element('div');
  host.append(control, error);
  return host;
}

function renderStories() {
  view.append(element('p', 'الترتيب المقترح يقدّم الأخبار المؤهلة وفق تفضيلاتك ثم درجاتها الصحية. تبقى كل الأخبار متاحة؛ قرار النشر لك.'), calibrationPanel());
  const stories = reviewFilter === 'all' ? data.stories : data.stories.filter((story) => story.review_status === reviewFilter);
  if (!stories.length) {
    view.append(empty('لا توجد أخبار في هذا العرض', 'اختر عرضًا آخر، أو حدّث الصفحة بعد معالجة أخبار جديدة.'));
    return;
  }
  const list = element('div', undefined, 'stories');
  for (const story of stories) list.append(storyCard(story));
  view.append(list);
}

function renderNewsroom() {
  if (!data.stories.length) {
    view.append(empty('ستظهر الأخبار هنا', 'اربط مصدرًا وتابع المعالجة. ستظهر الأخبار التي يولّدها النموذج للمراجعة ثم النشر على الموقع.', '#sources', 'إدارة المصادر'));
    return;
  }
  $('#page-actions').append(reviewFilterControl(), storyOrderControl());
  renderStories();
}

function renderTopics() {
  const addHost = element('div', undefined, 'add-editor');
  const add = button('إضافة قسم', () => editor(addHost, add, 'قسم جديد', columnFields, (values) => api('/columns', 'POST', values), 'تمت إضافة القسم.'), 'primary');
  $('#page-actions').append(add);
  view.append(addHost);
  if (!data.columns.length) {
    view.append(empty('ابدأ بتنظيم الأخبار في أقسام', 'أضف قسمك الأول وإرشادات للنموذج، ثم اربط المصادر لبدء جمع الأخبار.', '#sources', 'إدارة المصادر'));
    return;
  }
  const list = element('div', undefined, 'list');
  for (const column of data.columns) {
    const section = element('section', undefined, 'list-row');
    const header = element('div');
    const title = element('h2', column.name);
    title.dir = 'auto';
    title.id = `topic-${column.id}`;
    section.setAttribute('aria-labelledby', title.id);
    const stories = data.stories.filter((story) => String(story.column_id) === String(column.id));
    const description = element('p', column.description || '');
    description.dir = 'auto';
    header.append(title, description);
    const actions = element('div', undefined, 'actions');
    const edit = button('تحرير القسم', () => editor(header, edit, 'تحرير القسم', (fields) => columnFields(fields, column), (values) => api(`/columns/${encodeURIComponent(column.id)}`, 'PATCH', values), 'تم حفظ القسم.'));
    edit.setAttribute('aria-label', `تحرير القسم: ${column.name}`);
    actions.append(edit);
    if (!stories.length) {
      const remove = button('حذف القسم الفارغ', () => {
        if (confirm(`هل تريد حذف القسم الفارغ «${column.name}»؟`)) mutate(remove, header, `/columns/${encodeURIComponent(column.id)}`, 'DELETE', undefined, 'تم حذف القسم.');
      }, 'danger');
      actions.append(remove);
    }
    section.append(header, actions);
    list.append(section);
  }
  view.append(list);
}

function syncButton() {
  const sync = button('مزامنة المصادر', () => mutate(sync, view, '/sync', 'POST', undefined, 'تم طلب مزامنة المصادر. حدّث الصفحة للاطلاع على اللقطات الجديدة.'), 'primary');
  return sync;
}

function renderSources() {
  const addHost = element('div', undefined, 'add-editor');
  const add = button('إضافة مصدر', () => editor(addHost, add, 'ربط مصدر', (fields) => {
    field(fields, 'اسم المصدر', 'title');
    field(fields, 'رابط موجز RSS/Atom أو صفحة الأخبار (https:// أو http://)', 'url', '', 'url');
  }, (values) => {
    if (!safeURL(values.url)) throw new Error('أدخل رابط المصدر كاملًا، بدءًا من https:// أو http://.');
    return api('/sources', 'POST', values);
  }, 'تمت إضافة المصدر. زامن المصادر لجلب التغييرات.'), 'primary');
  $('#page-actions').append(add, syncButton());
  view.append(addHost, element('p', 'أضف موقعًا لمراقبته، أو زامن المصادر لاستيراد المواقع المراقبة وتحديثاتها من ChangeDetection. إيقاف المصدر مؤقتًا يُبقي أخباره الحالية.'));
  if (!data.sources.length) {
    view.append(empty('ابدأ بمصدر تثق به', 'أضف مصدرًا من الأعلى، أو زامن المواقع التي تراقبها في ChangeDetection. تصبح التغييرات الملتقطة مادة أولية لـ EpiNews.'));
    return;
  }
  const list = element('div', undefined, 'list');
  for (const source of data.sources) {
    const row = element('article', undefined, 'list-row');
    const content = element('div');
    const title = element('h2');
    title.dir = 'auto';
    title.append(sourceLink(source.title || source.url, source.url));
    const url = element('p', source.url);
    url.dir = 'ltr';
    content.append(element('span', source.enabled ? 'قيد المراقبة' : 'متوقف مؤقتًا', 'state'), title, url, element('p', `آخر التقاط: ${date(source.last_capture)}`));
    if (source.error) content.append(element('p', serviceMessage(source.error), 'error'));
    const actions = element('div', undefined, 'actions');
    const toggle = button(source.enabled ? 'إيقاف المصدر مؤقتًا' : 'استئناف المصدر', () => mutate(toggle, content, `/sources/${encodeURIComponent(source.id)}`, 'PATCH', { enabled: !source.enabled }, source.enabled ? 'تم إيقاف المصدر مؤقتًا.' : 'تم استئناف المصدر.'));
    toggle.setAttribute('aria-label', `${source.enabled ? 'إيقاف المصدر مؤقتًا' : 'استئناف المصدر'}: ${source.title || source.url}`);
    actions.append(toggle);
    if (source.error) {
      const retry = button('إعادة المزامنة', () => mutate(retry, content, '/sync', 'POST', undefined, 'تم طلب مزامنة المصادر. حدّث الصفحة للاطلاع على الحالة.'));
      actions.append(retry);
    }
    row.append(content, actions);
    list.append(row);
  }
  view.append(list);
}

const weekdayNames = { monday: 'الاثنين', tuesday: 'الثلاثاء', wednesday: 'الأربعاء', thursday: 'الخميس', friday: 'الجمعة', saturday: 'السبت', sunday: 'الأحد' };
const epiSystems = { iso: 'ISO 8601 المعتمد لدى منظمة الصحة العالمية (الاثنين–الأحد)', mmwr: 'MMWR المعتمد لدى مراكز CDC (الأحد–السبت)' };
const digestLabels = { pending: 'قيد الإعداد', delivered: 'مسودة جاهزة في Ghost', failed: 'تعذر الإعداد', blocked: 'متوقف ويحتاج إلى مراجعة' };

function calendarDate(value) {
  const parsed = new Date(`${value}T00:00:00Z`);
  return Number.isNaN(parsed.getTime()) ? 'تاريخ غير معروف'
    : parsed.toLocaleDateString('ar', { calendar: 'gregory', dateStyle: 'medium', timeZone: 'UTC' });
}

function renderNewsletter() {
  const weekday = data.status.newsletter?.weekday;
  const zone = data.status.newsletter?.timezone === 'Asia/Riyadh' ? 'بتوقيت السعودية' : `بتوقيت ${data.status.newsletter?.timezone || 'UTC'}`;
  const system = epiSystems[data.status.newsletter?.epi_week_system] || 'غير معروف';
  view.append(element('p', `تغطي كل نشرة أسبوعًا وبائيًا مكتملًا وفق ترقيم ${system}، وتضم الأخبار المنشورة التي يقع تاريخها في ذلك الأسبوع.`));
  view.append(element('p', weekday
    ? `تُعدّ المسودة تلقائيًا كل يوم ${weekdayNames[weekday] || weekday} (${zone}) للأسبوع الوبائي المنتهي، ويمكنك إعدادها الآن يدويًا.`
    : 'الإعداد التلقائي غير مفعّل؛ أعدّ مسودة الأسبوع الوبائي الماضي يدويًا.'));
  const feed = element('bdi', '/tag/weekly-newsletter/rss/', 'path');
  feed.dir = 'ltr';
  const how = element('p', 'تحتوي المسودة على أبرز الأخبار ورصد الأوبئة ورقم الأسبوع ودراسة مبسّطة وتقويم التوعية. أكمل «معلومة طبية» و«نصيحة موسمية» في Ghost، ثم انشرها؛ يرسلها Brevo إلى المشتركين من خلاصة وسم النشرة ');
  how.append(feed, '.');
  view.append(how);
  const prepare = button('إعداد نشرة الأسبوع الوبائي الماضي', async () => {
    if (!resolveDraft()) return;
    prepare.disabled = true;
    prepare.textContent = 'جارٍ الإعداد… قد يستغرق دقيقة';
    error.textContent = '';
    try {
      await api('/digests', 'POST', undefined, 240000);
      announce('أُعدّت مسودة النشرة في Ghost. راجعها وأكمل الأقسام المطلوبة ثم انشرها.');
      await load();
      $('#page-title').focus();
    } catch (failure) {
      if (!failure.auth) error.textContent = failure.message;
    } finally {
      prepare.disabled = false;
      prepare.textContent = 'إعداد نشرة الأسبوع الوبائي الماضي';
    }
  }, 'primary');
  const error = element('p', '', 'error');
  error.setAttribute('role', 'alert');
  $('#page-actions').append(prepare);
  view.append(error);
  if (!data.digests.length) {
    view.append(empty('لا توجد نشرات بعد', 'أعدّ أول مسودة بعد نشر أخبار هذا الأسبوع.'));
    return;
  }
  const list = element('div', undefined, 'list');
  for (const digest of data.digests) {
    const row = element('article', undefined, 'list-row');
    const content = element('div');
    const state = element('span', Object.hasOwn(digestLabels, digest.status) ? digestLabels[digest.status] : `حالة غير معروفة: ${digest.status}`, 'state');
    if (digest.status === 'delivered') state.classList.add('complete');
    if (['failed', 'blocked'].includes(digest.status)) state.classList.add('failed');
    const title = element('h2', digest.title || `أسبوع ${calendarDate(digest.week_start)}`);
    title.dir = 'auto';
    const facts = [];
    if (Number.isInteger(digest.epi_week)) facts.push(`الأسبوع الوبائي ${digest.epi_week} لعام ${digest.epi_year} (${digest.epi_system === 'mmwr' ? 'MMWR' : 'ISO'})`);
    facts.push(`بداية الأسبوع: ${calendarDate(digest.week_start)}`);
    if (Number.isInteger(digest.story_count)) facts.push(`عدد الأخبار: ${digest.story_count}`);
    facts.push(`المحاولات: ${digest.attempts}`);
    content.append(state, title, element('p', facts.join(' · ')));
    if (digest.error) content.append(element('p', serviceMessage(digest.error), 'error'));
    if (typeof digest.ghost_id === 'string' && digest.ghost_id) {
      const open = element('a', 'فتح المسودة في Ghost', 'button quiet');
      open.href = `/ghost/#/editor/post/${encodeURIComponent(digest.ghost_id)}`;
      open.target = '_blank';
      open.rel = 'noopener noreferrer';
      content.append(open);
    }
    row.append(content);
    list.append(row);
  }
  view.append(list);
}

function renderProcessing() {
  $('#page-actions').append(syncButton());
  const counts = data.status.counts;
  if (counts) view.append(element('p', `قيد الانتظار: ${counts.pending ?? 0} · قيد المعالجة: ${counts.processing ?? 0} · تعذرت المعالجة: ${counts.failed ?? 0} · مكتملة: ${counts.complete ?? 0} · مستبعدة (ليست صحية): ${counts.skipped ?? 0}`));
  view.append(element('p', 'تُعالج التغييرات الملتقطة لتصبح أخبارًا. حدّث الصفحة لمتابعة التقدم. تحتفظ المهام المتعثرة ببياناتها ويمكن إعادة محاولتها.'));
  if (!data.jobs.length) {
    view.append(empty('لا توجد تغييرات ملتقطة بعد', 'اربط المصادر وزامن تحديثاتها لبدء المعالجة.', '#sources', 'إدارة المصادر'));
    return;
  }
  const list = element('div', undefined, 'list');
  for (const job of data.jobs) {
    const row = element('article', undefined, 'list-row');
    const content = element('div');
    const statuses = { pending: 'قيد الانتظار', processing: 'قيد المعالجة', failed: 'تعذرت المعالجة', complete: 'مكتملة', skipped: 'مستبعد: ليس خبرًا صحيًا' };
    const state = element('span', Object.hasOwn(statuses, job.status) ? statuses[job.status] : `حالة غير معروفة: ${job.status}`, 'state');
    if (['failed', 'complete'].includes(job.status)) state.classList.add(job.status);
    const title = element('h2', job.source_title || 'مصدر بلا اسم');
    title.dir = 'auto';
    content.append(state, title, element('p', `أُضيفت إلى الانتظار: ${date(job.created_at)} · عدد المحاولات: ${job.attempts}`));
    if (job.error) content.append(element('p', serviceMessage(job.error), 'error'));
    if (job.status === 'skipped') {
      const score = Number(job.relevance);
      content.append(element('p', `صنّف فلتر الصلة هذا المقال على أنه غير صحي${Number.isFinite(score) && job.relevance !== null ? ` (احتمال أنه صحي ${Math.round(score * 100)}%)` : ''}، فلم يُولَّد منه خبر. افتح المقال وتحقّق؛ إن كان صحيًا فاختر «توليد الخبر رغم ذلك».`));
      if (safeURL(job.source_url)) content.append(sourceLink('فتح المقال', job.source_url));
    }
    content.append(activityLog(job.id));
    row.append(content);
    if (job.status === 'skipped') {
      const generate = button('توليد الخبر رغم ذلك', () => mutate(generate, content, `/jobs/${encodeURIComponent(job.id)}/retry`, 'POST', undefined, 'سيُولَّد الخبر دون فلتر الصلة. حدّث الصفحة لمتابعة التقدم.'));
      generate.setAttribute('aria-label', `توليد الخبر رغم الفلتر: ${job.source_title || 'مصدر بلا اسم'}`);
      row.append(generate);
    }
    if (job.status === 'failed') {
      const retry = button('إعادة المحاولة', () => mutate(retry, content, `/jobs/${encodeURIComponent(job.id)}/retry`, 'POST', undefined, 'أُضيفت المهمة إلى قائمة الانتظار لإعادة المحاولة. حدّث الصفحة لمتابعة التقدم.'));
      retry.setAttribute('aria-label', `إعادة محاولة معالجة مصدر: ${job.source_title || 'مصدر بلا اسم'}`);
      row.append(retry);
    }
    list.append(row);
  }
  view.append(list);
}

async function load() {
  if (!resolveDraft()) {
    history.replaceState(null, '', `#${displayedRoute}`);
    return;
  }
  const current = ++generation;
  const page = route();
  displayedRoute = page;
  const titles = { newsroom: ['الأخبار', 'راجع الأخبار المولّدة واعتمد ما يُنشر. نسخ التوليد للقراءة فقط؛ حرّر المقالات ومراجع المصادر في Ghost بعد التسليم.'], sources: ['المصادر', 'تابع المصادر التي تهمك.'], processing: ['معالجة الأخبار', 'تابع كل لقطة من المصدر إلى الخبر.'], topics: ['إعدادات الأقسام', 'حدّد الأقسام وإرشادات النموذج لتصنيف الأخبار.'], newsletter: ['النشرة الأسبوعية', 'مسودة أسبوعية في Ghost مبنية على الأخبار المنشورة فقط.'] };
  $('#page-title').textContent = titles[page][0];
  $('#page-title').tabIndex = -1;
  $('#page-description').textContent = titles[page][1];
  document.title = `${titles[page][0]} — EpiNews`;
  document.querySelectorAll('nav a[href^="#"]').forEach((link) => {
    if (link.hash === `#${page}`) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  });
  $('#page-actions').replaceChildren();
  $('#setup').hidden = true;
  $('#sync-status').replaceChildren();
  $('#publication-status').hidden = true;
  view.setAttribute('aria-busy', 'true');
  view.replaceChildren(element('p', 'جارٍ تحميل مساحة العمل…', 'loading'));
  try {
    const paths = ['newsroom', 'topics'].includes(page) ? ['status', 'columns', 'stories']
      : ['status', { sources: 'sources', processing: 'jobs', newsletter: 'digests' }[page]];
    const results = await Promise.all(paths.map((path) => api(path === 'stories' ? `/stories?order=${storyOrder}` : `/${path}`)));
    if (current !== generation) return;
    const loaded = Object.fromEntries(paths.map((path, index) => [path, results[index]]));
    if (paths.some((path) => path !== 'status' && !Array.isArray(loaded[path]))) throw new Error('أعاد الخادم بيانات غير متوقعة. اطلب من المسؤول فحص الخدمة، ثم أعد المحاولة.');
    data = loaded;
    renderPublicationSummary();
    renderAssessmentSummary();
    const needsAttention = data.status.llm_configured === false || data.status.sync_error
      || data.status.publication?.error || data.status.publication?.configured === false
      || data.status.publication?.counts?.failed > 0 || data.status.publication?.counts?.blocked > 0
      || (data.status.assessment?.enabled && !data.status.assessment.configured)
      || data.status.assessment?.counts?.unavailable > 0;
    $('#pipeline-summary').textContent = needsAttention ? 'حالة التشغيل — تحتاج إلى مراجعة' : 'حالة التشغيل';
    const awaiting = data.status.review?.counts?.pending;
    if (Number.isInteger(awaiting) && awaiting > 0) $('#pipeline-summary').textContent += ` · ${awaiting} بانتظار المراجعة`;
    $('#pipeline-status').open = ['sources', 'processing'].includes(page);
    $('#auth').hidden = true;
    $('#workspace').hidden = false;
    $('#token').value = '';
    $('#logout').hidden = !token;
    $('#setup').hidden = data.status.llm_configured !== false;
    const status = $('#sync-status');
    status.append(element('span', `آخر مزامنة للمصادر: ${date(data.status.last_sync)}`));
    if (data.status.sync_error) {
      status.append(element('p', `تعذرت المزامنة: ${serviceMessage(data.status.sync_error)}`, 'error'), syncButton());
    }
    view.replaceChildren();
    ({ newsroom: renderNewsroom, sources: renderSources, processing: renderProcessing, topics: renderTopics, newsletter: renderNewsletter })[page]();
    $('#page-actions').append(button('تحديث', async () => {
      await load();
      if ($('#auth').hidden) $('#page-title').focus();
    }));
  } catch (error) {
    if (current !== generation || error.auth) return;
    const panel = empty('تعذر تحميل مساحة العمل', error.message);
    panel.setAttribute('role', 'alert');
    panel.append(button('إعادة التحميل', () => load(), 'primary'));
    view.replaceChildren(panel);
  } finally {
    if (current === generation) view.setAttribute('aria-busy', 'false');
  }
}

$('#auth-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  const value = $('#token').value.trim();
  if (!value) { $('#auth-error').textContent = 'أدخل رمز الوصول.'; return; }
  const submit = $('#auth-form button[type="submit"]');
  submit.disabled = true;
  submit.textContent = 'جارٍ تسجيل الدخول…';
  $('#auth-error').textContent = '';
  rememberToken(value);
  try {
    await api('/status');
    $('#auth').hidden = true;
    $('#workspace').hidden = false;
    $('#token').value = '';
    const draft = view.querySelector('form.editor');
    if (draft) {
      history.replaceState(null, '', `#${displayedRoute}`);
      announce('تم تسجيل الدخول. تعديلاتك غير المحفوظة باقية؛ يمكنك متابعة التحرير.');
      draft.querySelector('input, textarea')?.focus();
    } else {
      await load();
      $('#page-title').focus();
    }
  } catch (error) {
    if (!error.auth) $('#auth-error').textContent = error.message;
  } finally { submit.disabled = false; submit.textContent = 'تسجيل الدخول'; }
});
$('#clear-token').addEventListener('click', () => {
  rememberToken('');
  $('#token').value = '';
  $('#auth-error').textContent = '';
  $('#token').focus();
});
$('#logout').addEventListener('click', () => {
  if (!resolveDraft()) return;
  rememberToken('');
  data = {};
  view.replaceChildren();
  announce('تم تسجيل الخروج.');
  requireAuth();
});
window.addEventListener('hashchange', () => { if ($('#auth').hidden) { announce(''); load(); } });
window.addEventListener('beforeunload', (event) => {
  if (view.querySelector('form.editor')) { event.preventDefault(); event.returnValue = ''; }
});
load();
