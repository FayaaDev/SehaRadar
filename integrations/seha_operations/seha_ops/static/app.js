/* Founder token lives only in this closure; all record content is rendered as text. */
'use strict';
(() => {
  let bearer = '';
  let session = 0;
  let edit = null;
  const app = document.getElementById('app');
  const login = document.getElementById('login');
  const message = document.getElementById('message');
  const statuses = {todo: 'للتنفيذ', in_progress: 'قيد التنفيذ', blocked: 'متعطل', review: 'للمراجعة', done: 'مكتمل'};
  const taskLabels = {title: 'العنوان', executor: 'المنفذ', reviewer: 'المراجع', priority: 'الأولوية', due_date: 'الموعد الاختياري', dependencies: 'التبعيات (معرفات مفصولة بفاصلة)', blocker: 'العائق', waiting_on: 'بانتظار', next_action: 'الخطوة التالية', evidence: 'دليل الإنجاز', plan_id: 'معرف الخطة', plan_version: 'إصدار الخطة'};
  function node(tag, text, parent) {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    if (parent) parent.append(element);
    return element;
  }
  function button(text, parent, action) {
    const b = node('button', text, parent);
    b.type = 'button';
    b.addEventListener('click', () => act(action, b));
    return b;
  }
  function field(form, name, label, options = {}) {
    const wrap = node('label', label, form);
    const input = node(options.choices ? 'select' : options.multiline ? 'textarea' : 'input', undefined, wrap);
    input.name = name;
    input.id = form.id + '-' + name;
    if (options.choices) {
      for (const [value, title] of Object.entries(options.choices)) {
        const option = node('option', title, input); option.value = value;
      }
    } else if (!options.multiline) input.type = options.type || 'text';
    input.required = Boolean(options.required);
    input.maxLength = name === 'title' ? 240 : 4000;
    return input;
  }
  function form(id, title, parent, action) {
    const section = node('section', undefined, parent);
    node('h3', title, section);
    const f = node('form', undefined, section); f.id = id;
    f.addEventListener('submit', event => { event.preventDefault(); act(() => action(f), f.querySelector('button[type="submit"]')); });
    return f;
  }
  function submit(f, title) { const b = node('button', title, f); b.type = 'submit'; }
  function values(f) { return Object.fromEntries(new FormData(f)); }
  function logout() {
    session += 1;
    bearer = ''; edit = null;
    app.replaceChildren(); app.hidden = true; login.hidden = false;
    document.getElementById('bearer').value = '';
  }
  async function api(path, method = 'GET', body) {
    const requestSession = session;
    const response = await fetch(path, {method, mode: 'same-origin', credentials: 'omit', redirect: 'error', cache: 'no-store',
      headers: {Authorization: 'Bearer ' + bearer, 'Content-Type': 'application/json'},
      body: body === undefined ? undefined : JSON.stringify(body)});
    const result = await response.json();
    if (requestSession !== session) throw new Error('انتهت الجلسة.');
    if (response.status === 401) { logout(); message.textContent = result.error || 'تعذر التحقق من المفتاح.'; }
    if (!response.ok) throw new Error(result.error || 'تعذر الحفظ. حدّث البيانات قبل إعادة المحاولة.');
    return result;
  }
  async function act(action, control) {
    const actionSession = session;
    if (control) control.disabled = true;
    message.textContent = 'جارٍ التنفيذ…';
    try { await action(); if (session === actionSession) message.textContent = 'تمت العملية.'; }
    catch (error) { if (session === actionSession) message.textContent = error.message; }
    finally { if (control) control.disabled = false; }
  }
  async function moneyWrite(path, data, description) {
    if (!confirm(description + '\n' + JSON.stringify(data, null, 2) + '\nتسجيل محاسبي فقط؛ لا ينفذ دفعاً حقيقياً. هل تؤكد؟')) return;
    await api(path, 'POST', {...data, confirm_write: true});
    await refresh();
  }
  function provenance(record, parent) {
    const details = node('details', undefined, parent);
    node('summary', 'المصدر والدليل والبيانات الكاملة', details);
    node('pre', JSON.stringify(record, null, 2), details);
  }
  function taskEditor(parent) {
    const f = form('task-form', 'إضافة / تعديل مهمة', parent, async current => {
      const data = values(current);
      data.due_date = data.due_date || null;
      data.dependencies = data.dependencies.split(',').map(x => x.trim()).filter(Boolean);
      if (edit) await api('/api/tasks/' + edit.id, 'PATCH', {changes: data, expected_revision: edit.revision});
      else await api('/api/tasks', 'POST', data);
      edit = null; await refresh();
    });
    field(f, 'status', 'الحالة', {choices: statuses});
    for (const [key, label] of Object.entries(taskLabels)) field(f, key, label, {type: key === 'due_date' ? 'date' : 'text', required: key === 'title', multiline: ['blocker', 'next_action', 'evidence'].includes(key)});
    f.elements.namedItem('reviewer').value = 'Fayaa + Dab';
    f.elements.namedItem('priority').value = 'normal';
    node('p', 'لا موعد افتراضي. الإنجاز يتطلب دليلاً. تعديل متزامن قد يرفض الحفظ؛ احتفظ بنصك ثم حدّث.', f);
    submit(f, 'حفظ المهمة');
    button('إلغاء التعديل', f, async () => { edit = null; await refresh(); });
    return f;
  }
  function render(state) {
    edit = null; // Rebuilt blank form must not retain a previous task's identity.
    app.replaceChildren();
    login.hidden = true; app.hidden = false;
    node('p', 'المؤسس المتحقق: ' + state.actor_id, app);
    button('تحديث البيانات', app, refresh);
    button('خروج ومسح المفتاح', app, logout);
    const editor = taskEditor(app);
    const board = node('div', undefined, app); board.id = 'board';
    for (const [status, title] of Object.entries(statuses)) {
      const column = node('section', undefined, board); column.dataset.status = status;
      node('h2', title, column);
      const tasks = state.tasks.filter(t => t.status === status);
      if (!tasks.length) node('p', 'لا مهام', column);
      for (const task of tasks) {
        const card = node('article', undefined, column); card.dataset.taskId = task.id;
        node('h3', task.title, card);
        node('p', 'المعرف: ' + task.id + ' · الإصدار: ' + task.revision, card);
        for (const [key, label] of Object.entries(taskLabels)) {
          if (key !== 'title') node('p', label + ': ' + (Array.isArray(task[key]) ? task[key].join(', ') : task[key] || '—'), card);
        }
        provenance(task, card);
        button('تعديل المهمة / الحالة', card, () => {
          edit = {id: task.id, revision: task.revision};
          for (const key of ['status', ...Object.keys(taskLabels)]) editor.elements.namedItem(key).value = Array.isArray(task[key]) ? task[key].join(', ') : task[key] || '';
          editor.scrollIntoView({block: 'start'}); editor.elements.namedItem('title').focus();
        });
      }
    }
    const ledger = node('section', undefined, app); ledger.id = 'ledger';
    node('h2', 'سجل المصروفات والتسويات — 50/50 لكل عملة', ledger);
    node('p', 'السجل المسجل فقط؛ التغطية غير مكتملة. الفواتير غير المؤكدة ليست مدفوعات. لا تحويل عملات أو تقديرات رموز أو دفع حقيقي.', ledger);
    for (const [currency, data] of Object.entries(state.summary.currencies)) {
      const summary = node('article', undefined, ledger);
      node('h3', currency, summary);
      node('p', 'مدفوع مؤكد: ' + data.confirmed_total + ' · غير مؤكد: ' + data.unconfirmed_total, summary);
      node('p', 'دفع Fayaa: ' + data.paid_by.Fayaa + ' · دفع Dab: ' + data.paid_by.Dab, summary);
      const balance = data.balance_dab_to_fayaa;
      node('p', balance.startsWith('-') ? 'مستحق من Fayaa إلى Dab: ' + balance.slice(1) : 'مستحق من Dab إلى Fayaa: ' + balance, summary);
      node('p', 'القيم دقيقة وتشمل أنصاف السنت؛ لا تقريب صامت.', summary);
    }
    if (!Object.keys(state.summary.currencies).length) node('p', 'لم تسجل أي مبالغ؛ لا يعني ذلك عدم وجود إنفاق.', ledger);
    const expense = form('expense-form', 'تسجيل فاتورة غير مؤكدة الدفع', ledger, f => moneyWrite('/api/expenses', values(f), 'تسجيل الفاتورة ' + f.elements.namedItem('invoice_id').value));
    for (const [name, label] of Object.entries({vendor: 'المورد', invoice_id: 'رقم الفاتورة', amount: 'المبلغ العشري الدقيق', currency: 'العملة ISO', service_period: 'فترة الخدمة', category: 'التصنيف', evidence: 'مصدر الفاتورة'})) field(expense, name, label, {required: ['vendor', 'invoice_id', 'amount', 'currency'].includes(name)});
    submit(expense, 'تأكيد تسجيل الفاتورة فقط');
    for (const record of state.expenses) {
      const card = node('article', undefined, ledger);
      node('h3', record.vendor + ' · ' + record.invoice_id + ' · ' + record.amount + ' ' + record.currency, card);
      node('p', record.payment_confirmed ? 'دفع مؤكد مسجل بواسطة ' + record.confirmed_by : 'فاتورة فقط — الدفع غير مؤكد', card);
      provenance(record, card);
      if (!record.payment_confirmed) {
        const f = form('confirm-' + record.id, 'تأكيد دفع وقع بالفعل (يتطلب دليلاً)', card, current => moneyWrite('/api/expenses/' + record.id + '/confirm', values(current), 'تأكيد دفع ' + record.amount + ' ' + record.currency + ' للفاتورة ' + record.invoice_id));
        field(f, 'payer', 'من دفع؟', {choices: {Fayaa: 'Fayaa', Dab: 'Dab'}});
        field(f, 'paid_on', 'تاريخ الدفع الفعلي', {type: 'date', required: true});
        field(f, 'evidence', 'دليل الدفع', {required: true});
        submit(f, 'تأكيد الدفع المسجل');
      }
    }
    const reimbursement = form('reimbursement-form', 'تسجيل تسوية حدثت فعلاً بين المؤسسين', ledger, f => moneyWrite('/api/reimbursements', values(f), 'تسجيل تسوية ' + f.elements.namedItem('amount').value + ' ' + f.elements.namedItem('currency').value));
    field(reimbursement, 'from_founder', 'من', {choices: {Dab: 'Dab', Fayaa: 'Fayaa'}});
    field(reimbursement, 'to_founder', 'إلى', {choices: {Fayaa: 'Fayaa', Dab: 'Dab'}});
    for (const [name, label] of Object.entries({amount: 'المبلغ الدقيق', currency: 'العملة ISO', paid_on: 'تاريخ التحويل الفعلي', evidence: 'دليل التحويل', reference: 'مرجع فريد للتحويل'})) field(reimbursement, name, label, {type: name === 'paid_on' ? 'date' : 'text', required: true});
    submit(reimbursement, 'تأكيد تسجيل التسوية');
    for (const record of state.reimbursements) { const item = node('article', undefined, ledger); node('h3', record.from_founder + ' → ' + record.to_founder + ': ' + record.amount + ' ' + record.currency, item); provenance(record, item); }
  }
  async function refresh() {
    const requestSession = session;
    const state = await api('/api/state');
    if (session === requestSession && bearer) render(state);
  }
  login.addEventListener('submit', event => {
    event.preventDefault();
    session += 1;
    bearer = document.getElementById('bearer').value;
    document.getElementById('bearer').value = '';
    act(refresh, login.querySelector('button'));
  });
  window.addEventListener('pagehide', logout);
})();
