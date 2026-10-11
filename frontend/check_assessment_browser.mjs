// Run with ego-browser nodejs; pass its taskSpace to verify(). Requires a fresh isolated fixture.
import assert from 'node:assert/strict';

export async function verify(task, origin = 'http://127.0.0.1:18087') {
  const page = task.page('p1');
  await page.goto(`${origin}/admin/`);
  await page.waitForFunction(() => !document.querySelector('#auth').hidden || !!document.querySelector('#story-order'));
  if (await page.evaluate(() => !document.querySelector('#auth').hidden)) {
    await page.fill('#token', 'ui-fixture');
    await page.click('#auth-form button[type=submit]');
  }
  await page.waitForSelector('#story-order');
  const state = () => page.evaluate(() => ({
    ids: [...document.querySelectorAll('.story')].map((card) => Number(card.id.slice(6))),
    text: document.querySelector('#view').textContent,
    draft: document.querySelector('form.editor input[name=headline]')?.value,
    focus: document.activeElement.id,
    busy: document.querySelector('#view').getAttribute('aria-busy'),
    error: document.querySelector('#page-actions .error')?.textContent,
    images: document.querySelectorAll('.story img').length,
  }));
  let result = await state();
  assert.equal(result.ids.length, 9);
  assert.equal(result.images, 0);
  for (const label of ['لم يُقيّم', 'بانتظار التقييم', 'جارٍ التقييم', 'مكتمل', 'غير متاح', 'قديم', 'يحتاج إلى تصحيح', 'الثقة: 60%', 'الأدلة: 0/4', '51.25/100']) assert.ok(result.text.includes(label), label);
  await page.click('#story-9 .review button[aria-label^="تحرير"]');
  await page.fill('form.editor input[name=headline]', 'مسودة غير محفوظة <script>');
  await page.focus('#story-order');
  await page.selectOption('#story-order', 'recommended');
  await page.waitForFunction(() => document.querySelector('#story-order')?.disabled === false);
  result = await state();
  assert.equal(result.ids[0], 1);
  assert.equal(new Set(result.ids).size, 9);
  assert.equal(result.draft, 'مسودة غير محفوظة <script>');
  assert.equal(result.focus, 'story-order');
  // Feedback saves in place, remains reversible, and never discards an editor draft.
  await page.click('#story-1 .feedback [data-label="like"]');
  await page.waitForFunction(() => document.querySelector('#story-1 .feedback [data-label="like"]').getAttribute('aria-pressed') === 'true');
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');
  await page.click('form.editor button[type="button"]');
  await page.reload();
  await page.waitForSelector('#story-1 .feedback [data-label="like"][aria-pressed="true"]');
  await page.selectOption('#story-order', 'recommended');
  await page.waitForFunction(() => document.querySelector('#story-order').disabled === false);
  // Reload intentionally ends the draft; reopen it for the remaining preservation checks.
  await page.click('#story-9 .review button[aria-label^="تحرير"]');
  await page.fill('form.editor input[name=headline]', 'مسودة غير محفوظة <script>');
  await page.evaluate(() => {
    window.feedbackFetch = window.fetch;
    window.fetch = (url, options) => String(url).endsWith('/stories/1/feedback')
      ? Promise.reject(new Error('fixture disconnected')) : window.feedbackFetch(url, options);
  });
  await page.click('#story-1 .feedback [data-label="ignore"]');
  await page.waitForFunction(() => document.querySelector('#story-1 .feedback .error').textContent.length > 0);
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');
  assert.equal(await page.evaluate(() => document.querySelector('#story-1 .feedback [data-label="like"]').getAttribute('aria-pressed')), 'true');
  await page.evaluate(() => { window.fetch = window.feedbackFetch; });
  await page.click('#story-1 .feedback [data-label="ignore"]');
  await page.waitForFunction(() => document.querySelector('#story-1 .feedback [data-label="ignore"]').getAttribute('aria-pressed') === 'true');
  await page.click('#story-1 .feedback [data-label="clear"]');
  await page.waitForFunction(() => document.querySelector('#story-1 .feedback [data-label="clear"]').hidden);
  assert.equal(await page.evaluate(() => document.activeElement.dataset.label), 'like');
  await page.click('#view > details.activity-log summary');
  await page.waitForFunction(() => document.querySelector('#view > details.activity-log').textContent.includes('أخبار صنّفتها: 1'));
  await page.focus('#view > details.activity-log button');
  await page.press('#view > details.activity-log button', 'Enter');
  await page.waitForFunction(() => document.querySelector('#view > details.activity-log [aria-busy]').getAttribute('aria-busy') === 'false');
  assert.equal(await page.evaluate(() => document.activeElement.textContent), 'تحديث نتائج المعايرة');
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');
  await page.selectOption('#review-filter', 'approved').catch((error) => {
    if (error.name !== 'PageDialogOpenedError') throw error;
  });
  await page.dismissDialog();
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');
  assert.equal(await page.evaluate(() => document.querySelector('#review-filter').value), 'all');

  // Simulate a transport failure; successful actions always hit the real API/PostgreSQL.
  await page.evaluate(() => {
    window.fixtureFetch = window.fetch;
    window.fetch = (url, options) => String(url).includes('/stories?order=newest')
      ? Promise.reject(new Error('fixture disconnected')) : window.fixtureFetch(url, options);
  });
  await page.selectOption('#story-order', 'newest');
  await page.waitForFunction(() => document.querySelector('#story-order').disabled === false);
  result = await state();
  assert.ok(result.error.includes('تعذر الاتصال'));
  assert.equal(result.busy, 'false');
  assert.equal(result.draft, 'مسودة غير محفوظة <script>');
  assert.equal(await page.evaluate(() => document.querySelector('#story-order').value), 'recommended');
  await page.evaluate(() => { window.fetch = window.fixtureFetch; });
  await page.selectOption('#story-order', 'newest');
  await page.waitForFunction(() => document.querySelector('#story-order').disabled === false);
  assert.equal((await state()).ids[0], 8);

  await page.evaluate(() => rememberToken('expired-fixture'));
  await page.click('#story-4 .assessment button');
  await page.waitForSelector('#token', { state: 'visible' });
  await page.fill('#token', 'ui-fixture');
  await page.click('#auth-form button[type=submit]');
  await page.waitForFunction(() => document.querySelector('#auth').hidden && !!document.querySelector('form.editor'));
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');

  // Retry frozen failure in-place, preserving another story's editor and review authority.
  const before = await page.fetch('/api/stories', { headers: { Authorization: 'Bearer ui-fixture' } });
  const failed = JSON.parse(before.body).find((story) => story.id === 4);
  await page.click('#story-4 .assessment button');
  await page.waitForFunction(() => document.querySelector('#story-4 .assessment .state').textContent.includes('بانتظار التقييم'));
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');
  const after = JSON.parse((await page.fetch('/api/stories', { headers: { Authorization: 'Bearer ui-fixture' } })).body).find((story) => story.id === 4);
  assert.equal(after.assessment.id, failed.assessment.id);
  assert.equal(after.review_status, 'pending');
  assert.equal(after.body, failed.body);
  assert.equal(after.publication_status, failed.publication_status);
  assert.equal(await page.evaluate(() => document.activeElement.closest('.assessment')?.parentElement.id), 'story-4');

  // Lost response after an accepted POST must replay the same UUID, never duplicate assessment.
  await page.evaluate(() => {
    window.assessmentReceipts = [];
    window.fetch = async (url, options) => {
      const response = await window.fixtureFetch(url, options);
      if (String(url).endsWith('/stories/5/assessment/retry')) {
        window.assessmentReceipts.push({ body: JSON.parse(options.body), result: await response.clone().json() });
        if (window.assessmentReceipts.length === 1) throw new Error('fixture lost response');
      }
      return response;
    };
  });
  await page.click('#story-5 .assessment button');
  await page.waitForFunction(() => document.querySelector('#story-5 .assessment .error')?.textContent.includes('لم يستجب'));
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');
  await page.click('#story-5 .assessment button');
  await page.waitForFunction(() => document.querySelector('#story-5 .assessment .state').textContent.includes('بانتظار التقييم'));
  const receipts = await page.evaluate(() => window.assessmentReceipts);
  assert.equal(receipts.length, 2);
  assert.equal(receipts[0].body.request_id, receipts[1].body.request_id);
  assert.equal(receipts[0].result.assessment.id, receipts[1].result.assessment.id);
  await page.evaluate(() => { window.fetch = window.fixtureFetch; });

  // New explicit historical request, still using the saved story rather than the editor draft.
  await page.click('#story-9 .assessment button');
  await page.waitForFunction(() => document.querySelector('#story-9 .assessment .state').textContent.includes('بانتظار التقييم'));
  assert.equal((await state()).draft, 'مسودة غير محفوظة <script>');
  await page.click('form.editor button[type=submit]');
  await page.waitForFunction(() => !document.querySelector('form.editor'));
  const edited = JSON.parse((await page.fetch('/api/stories', { headers: { Authorization: 'Bearer ui-fixture' } })).body).find((story) => story.id === 9);
  assert.equal(edited.headline, 'مسودة غير محفوظة <script>');
  assert.equal(edited.revision, 2);
  assert.equal(edited.assessment.story_revision, 2);

  await page.click('#story-3 .review button[aria-label^="رفض"]');
  await page.waitForFunction(() => document.querySelector('#story-3 .review')?.textContent.includes('المراجعة: مرفوض'));
  assert.equal(await page.evaluate(() => document.querySelectorAll('#story-3 .assessment button').length), 0);
  await page.click('#story-2 .review button[aria-label^="اعتماد الخبر وإرساله"]');
  await page.waitForFunction(() => document.querySelector('#story-2 .review')?.textContent.includes('المراجعة: معتمد'));
  const approved = JSON.parse((await page.fetch('/api/stories', { headers: { Authorization: 'Bearer ui-fixture' } })).body).find((story) => story.id === 2);
  assert.equal(approved.review_status, 'approved');
  assert.equal(approved.ghost_status, 'draft');
  await page.click('#story-8 .review button[aria-label^="اعتماد الخبر ونشره"]');
  await page.waitForFunction(() => document.querySelector('#story-8 .review')?.textContent.includes('المراجعة: معتمد'));
  const published = JSON.parse((await page.fetch('/api/stories', { headers: { Authorization: 'Bearer ui-fixture' } })).body).find((story) => story.id === 8);
  assert.equal(published.ghost_status, 'published');
  await page.click('#story-8 .feedback [data-label="like"]');
  await page.waitForFunction(() => document.querySelector('#story-8 .feedback [data-label="like"]').getAttribute('aria-pressed') === 'true');
  const labelled = JSON.parse((await page.fetch('/api/stories', { headers: { Authorization: 'Bearer ui-fixture' } })).body).find((story) => story.id === 8);
  assert.equal(labelled.review_status, 'approved');
  assert.equal(labelled.ghost_status, 'published');
  await page.selectOption('#review-filter', 'rejected');
  assert.deepEqual((await state()).ids, [3]);
  await page.selectOption('#review-filter', 'all');
  assert.equal(await page.evaluate(() => document.querySelectorAll('#view > details.activity-log').length), 1);
  assert.equal((await state()).ids.length, 9);
  console.log('PASS: all states, safe DOM, ordering/recovery/focus, draft/auth protection, frozen/historical retry, lost-response UUID replay, edit/revision, reject and both persisted approval modes (real backend).');
  return page;
}
