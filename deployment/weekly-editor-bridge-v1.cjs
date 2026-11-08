// Ghost 6.67.0: saved-draft handoff, never a second editor of the same post.
const core = '/var/lib/ghost/current/core';
const session = require(`${core}/server/services/auth/session`);
const permissions = require(`${core}/server/services/permissions`);
const models = require(`${core}/server/models`);
const urlUtils = require(`${core}/shared/url-utils`).default;
const express = require('/var/lib/ghost/current/node_modules/express');
const {createHash} = require('node:crypto');
const fs = require('node:fs');

function page(id, version) {
    return `<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>تحرير النشرة الأسبوعية — Ghost</title>
<link rel="stylesheet" href="/ghost/assets/epinews-weekly-v1.css?v=${version}">
<script defer src="/ghost/assets/epinews-weekly-v1.js?v=${version}"></script></head>
<body class="epinews-weekly-start"><main data-weekly-id="${id}">
<a href="/ghost/#/posts/">العودة إلى مسودات Ghost</a>
<h1>تحرير النشرة الأسبوعية</h1><h2 data-title></h2>
<p>حوّل المسودة المحفوظة إلى فقرات وعناوين وصور قابلة للتحرير مباشرة في محرر Ghost، بدلًا من بطاقة HTML واحدة.</p>
<p>يتوقف التحديث التلقائي لهذا العدد فقط. تبقى المسودة نفسها ورابطها، ولا ينشر هذا الإجراء أي محتوى. تبقى الجداول بطاقات HTML.</p>
<p>احفظ تعديلاتك وأغلق هذه المسودة في أي نافذة أخرى قبل المتابعة.</p>
<label class="epinews-weekly-confirm"><input type="checkbox" data-confirm> حفظت المسودة وأغلقتها في النوافذ الأخرى.</label>
<div class="epinews-weekly-actions"><button type="button" data-takeover disabled>تفعيل التحرير اليدوي</button>
<button type="button" data-refresh>تحديث الحالة</button>
<a href="/ghost/#/editor/post/${id}" data-open hidden>فتح محرر Ghost</a></div>
<p role="status" aria-live="polite" data-status>جارٍ تحميل الحالة المحفوظة…</p>
</main></body></html>`;
}

function state(value, id) {
    if (!value || value.eligible !== true || value.ghost_post_id !== id ||
        typeof value.title !== 'string' || value.title.length > 2000 ||
        typeof value.updated_at !== 'string' || value.updated_at.length > 100 ||
        !['automatic', 'manual', 'uncertain'].includes(value.mode) || typeof value.convertible !== 'boolean') throw new Error('Invalid state');
    return {eligible: true, ghost_post_id: id, title: value.title, updated_at: value.updated_at,
        mode: value.mode, convertible: value.convertible};
}

function createBridge({authenticate, verified, Post, canEdit, origin, token, request = fetch, version = '1'}) {
    const router = express.Router();
    const fail = (res, status) => res.status(status).json({error: ({401: 'session_required', 403: 'edit_denied',
        404: 'not_found', 409: 'version_conflict', 422: 'invalid_request'})[status] || 'unavailable'});
    router.use('/ghost/epinews-weekly', (req, res, next) => {
        res.set('Cache-Control', 'private, no-store');
        res.set('X-Robots-Tag', 'noindex, nofollow');
        res.set('X-Content-Type-Options', 'nosniff');
        if (!/^\/[a-f0-9]{24}(?:\/state)?\/?$/.test(req.path) || Object.keys(req.query).length) return fail(res, 404);
        if (!['GET', 'POST'].includes(req.method) || (req.path.split('/')[2] === 'state' && req.method !== 'GET')) {
            res.set('Allow', req.path.split('/')[2] === 'state' ? 'GET' : 'GET, POST');
            return res.sendStatus(405);
        }
        if (req.method === 'GET' && (req.get('transfer-encoding') || Number(req.get('content-length') || 0) > 0)) return fail(res, 422);
        if (req.method === 'POST') {
            if (req.get('origin') !== origin()) return fail(res, 403);
            if (!/^application\/json(?:\s*;\s*charset=utf-8)?$/i.test(req.get('content-type') || '')) return res.sendStatus(415);
        }
        next();
    }, express.json({limit: '2kb', strict: true, inflate: false}), async (req, res) => {
        const id = req.path.split('/')[1];
        if (req.method === 'POST' && (!req.body || Object.keys(req.body).length !== 2 ||
            req.body.action !== 'takeover' || typeof req.body.updated_at !== 'string' ||
            !req.body.updated_at || req.body.updated_at.length > 100)) return fail(res, 422);
        try {
            await new Promise((resolve, reject) => authenticate(req, res, err => err ? reject(err) : resolve()));
            if (!req.user || !await verified(req, res)) return fail(res, 401);
        } catch { return fail(res, 401); }
        try {
            const post = await Post.findOne({id, status: 'all'});
            if (!post || post.get('type') !== 'post' || post.get('status') !== 'draft') return fail(res, 404);
            await canEdit(req.user.id, id);
        } catch (err) { return fail(res, err.statusCode === 403 ? 403 : 503); }
        if (!token()) return fail(res, 503);
        try {
            const response = await request(`http://backend:8000/api/ghost/posts/${id}/weekly-editor`, {
                method: req.method, headers: {Authorization: `Bearer ${token()}`, 'Content-Type': 'application/json'},
                ...(req.method === 'POST' ? {body: JSON.stringify(req.body)} : {}),
                signal: AbortSignal.timeout(req.method === 'POST' ? 45000 : 10000), redirect: 'error'
            });
            if (!response.ok) {
                await response.body?.cancel();
                return fail(res, [403, 404, 409, 422].includes(response.status) ? response.status : 503);
            }
            if (!/^application\/json(?:;|$)/i.test(response.headers.get('content-type') || '')) throw new Error('Invalid response');
            const value = state(await response.json(), id);
            if (req.method === 'GET' && req.path.split('/')[2] !== 'state') return res.type('html').send(page(id, version));
            return res.json(value);
        } catch { return fail(res, 503); }
    });
    router.use('/ghost/epinews-weekly', (err, req, res, next) => res.sendStatus(err.status === 413 ? 413 : err.status === 415 ? 415 : 400));
    return router;
}

const version = createHash('sha256').update(fs.readFileSync('/opt/epinews-weekly-v1.js'))
    .update(fs.readFileSync('/opt/epinews-weekly-v1.css'))
    .update(fs.readFileSync('/opt/weekly-article-order-v1.js')).digest('hex').slice(0, 12);
module.exports = createBridge({authenticate: session.authenticate, verified: session.sessionService.isVerifiedSession,
    Post: models.Post, canEdit: (user, id) => permissions.canThis({user}).edit.post(id),
    origin: () => new URL(urlUtils.getAdminUrl() || urlUtils.getSiteUrl()).origin, token: () => process.env.APP_TOKEN, version});
module.exports.createBridge = createBridge;
module.exports.state = state;
