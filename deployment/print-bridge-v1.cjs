// Ghost 6.67.0 native-session bridge; managed weekly identity belongs to the backend.
const core = '/var/lib/ghost/current/core';
const session = require(`${core}/server/services/auth/session`);
const permissions = require(`${core}/server/services/permissions`);
const models = require(`${core}/server/models`);
const urlUtils = require(`${core}/shared/url-utils`).default;
const express = require('/var/lib/ghost/current/node_modules/express');

const integer = value => Number.isSafeInteger(value) && value >= 0;
const object = value => value !== null && typeof value === 'object' && !Array.isArray(value);
function text(value, limit = 50000) {
    if (typeof value !== 'string' || value.length > limit) throw new Error('Invalid text');
    return value;
}
function copy(value, fields) {
    if (!object(value)) throw new Error('Invalid object');
    return Object.fromEntries(fields.map(key => [key, text(value[key])]));
}
function linkedCopy(value, fields) {
    const result = copy(value, fields);
    if (Object.hasOwn(value, 'article_id')) {
        if (value.article_id !== null && (!integer(value.article_id) || value.article_id === 0)) throw new Error('Invalid association');
        result.article_id = value.article_id;
    }
    for (const key of ['image_url', 'image_alt', 'caption']) {
        if (Object.hasOwn(value, key)) result[key] = text(value[key], key === 'image_url' ? 4096 : 50000);
    }
    return result;
}
function composition(value) {
    if (value === null) return null;
    const result = copy(value, ['title', 'date_label', 'opening']);
    if (!integer(value.year) || !integer(value.week) || value.layout !== 'classic-newspaper' ||
        !Array.isArray(value.articles) || !Array.isArray(value.highlights) || !Array.isArray(value.surveillance)) throw new Error('Invalid composition');
    Object.assign(result, {year: value.year, week: value.week, layout: value.layout});
    result.articles = value.articles.map(article => {
        if (!integer(article.id) || !['front-lead', 'back-main', 'back-support'].includes(article.slot)) throw new Error('Invalid article');
        return {...copy(article, ['headline', 'body', 'source', 'image_alt', 'caption']),
            id: article.id, slot: article.slot, image_url: article.image_url === null ? null : text(article.image_url, 4096)};
    });
    result.highlights = value.highlights.map(item => linkedCopy(item, ['headline', 'body', 'source']));
    result.surveillance = value.surveillance.map(item => copy(item, ['disease', 'place', 'figure']));
    if (Object.hasOwn(value, 'surveillance_note')) result.surveillance_note = text(value.surveillance_note, 100000);
    if (Object.hasOwn(value, 'surveillance_format')) {
        if (!['legacy', 'cumulative'].includes(value.surveillance_format)) throw new Error('Invalid surveillance format');
        result.surveillance_format = value.surveillance_format;
    }
    result.knowledge = Object.fromEntries(['number', 'study', 'medical', 'seasonal', 'history'].map(key =>
        [key, (key === 'study' ? linkedCopy : copy)(value.knowledge?.[key], ['body', 'source'])]));
    return result;
}
function state(value) {
    if (!object(value) || !integer(value.version) || !(value.approved_version === null || integer(value.approved_version)) ||
        typeof value.published !== 'boolean' || value.layout !== 'classic-newspaper' || !Array.isArray(value.candidates) ||
        !object(value.export) || !['idle', 'queued', 'rendering', 'failed', 'ready'].includes(value.export.status) ||
        !(value.export.artifact_version === null || integer(value.export.artifact_version))) throw new Error('Invalid state');
    if (Object.hasOwn(value, 'study_article_ids') && (!Array.isArray(value.study_article_ids) ||
        !value.study_article_ids.every(id => integer(id) && id > 0))) throw new Error('Invalid study IDs');
    return {version: value.version, approved_version: value.approved_version, composition: composition(value.composition),
        candidates: value.candidates.map(candidate => {
            if (!integer(candidate.id) || !Array.isArray(candidate.images)) throw new Error('Invalid candidate');
            return {...copy(candidate, ['headline', 'body', 'source']), id: candidate.id,
                images: candidate.images.map(image => copy(image, ['url', 'alt', 'caption']))};
        }), export: {status: value.export.status, artifact_version: value.export.artifact_version,
            error: value.export.error === null ? null : text(value.export.error, 4000)},
        published: value.published, layout: value.layout,
        ...(Object.hasOwn(value, 'opening_suggestion') ? {opening_suggestion: text(value.opening_suggestion, 20000)} : {}),
        ...(Object.hasOwn(value, 'study_article_ids') ? {study_article_ids: value.study_article_ids.slice()} : {})};
}
async function boundedBody(response, limit) {
    const reader = response.body.getReader();
    const chunks = [];
    let length = 0;
    try {
        while (true) {
            const {done, value} = await reader.read();
            if (done) break;
            length += value.byteLength;
            if (length > limit) throw new Error('Upstream response too large');
            chunks.push(Buffer.from(value));
        }
        return Buffer.concat(chunks);
    } catch (err) { await reader.cancel().catch(() => {}); throw err; }
    finally { reader.releaseLock(); }
}
function createBridge({authenticate, verified, Post, canEdit, origin, token, request = fetch}) {
    const router = express.Router();
    const fail = (res, status, error) => res.status(status).json({error});
    router.use('/ghost/epinews-print', (req, res, next) => {
        res.set('Cache-Control', 'private, no-store');
        res.set('X-Robots-Tag', 'noindex, nofollow');
        res.set('X-Content-Type-Options', 'nosniff');
        if (!/^\/[a-f0-9]{24}(?:\/preview)?\/?$/.test(req.path) || Object.keys(req.query).length) return fail(res, 404, 'not_found');
        const preview = req.path.split('/')[2] === 'preview';
        if (!['GET', 'POST'].includes(req.method) || (preview && req.method !== 'POST')) {
            res.set('Allow', preview ? 'POST' : 'GET, POST');
            return fail(res, 405, 'method_not_allowed');
        }
        if (req.method === 'GET' && (req.get('transfer-encoding') || Number(req.get('content-length') || 0) > 0)) return fail(res, 400, 'get_body_denied');
        if (req.method === 'POST') {
            if (req.get('origin') !== origin()) return fail(res, 403, 'origin_denied');
            if (!/^application\/json(?:\s*;\s*charset=utf-8)?$/i.test(req.get('content-type') || '')) return fail(res, 415, 'json_required');
        }
        next();
    }, express.json({limit: '512kb', strict: true, inflate: false}), async (req, res) => {
        const id = req.path.split('/')[1];
        const preview = req.path.split('/')[2] === 'preview';
        if (req.method === 'POST') {
            const body = req.body;
            const fields = preview ? ['version'] : {prepare: ['action', 'version'], save: ['action', 'version', 'composition'],
                suggest: ['action', 'version', 'article_id'], approve: ['action', 'version'], export: ['action', 'version', 'replace']}[body?.action];
            if (!object(body) || !fields || Object.keys(body).length !== fields.length || !fields.every(key => Object.hasOwn(body, key)) ||
                (fields.includes('version') && (!integer(body.version) || (body.action !== 'prepare' && body.version === 0))) ||
                (body.action === 'save' && !object(body.composition)) ||
                (body.action === 'suggest' && !integer(body.article_id)) ||
                (body.action === 'export' && typeof body.replace !== 'boolean')) return fail(res, 422, 'invalid_request');
        }
        try {
            await new Promise((resolve, reject) => authenticate(req, res, err => err ? reject(err) : resolve()));
            if (!req.user || !await verified(req, res)) return fail(res, 401, 'session_required');
        } catch { return fail(res, 401, 'session_required'); }
        try {
            const post = await Post.findOne({id, status: 'all'});
            if (!post || post.get('type') !== 'post' || !['draft', 'scheduled', 'published'].includes(post.get('status'))) return fail(res, 404, 'not_found');
            await canEdit(req.user.id, id);
        } catch (err) { return fail(res, err.statusCode === 403 ? 403 : 503, err.statusCode === 403 ? 'edit_denied' : 'unavailable'); }
        if (!token()) return fail(res, 503, 'unavailable');
        try {
            const response = await request(`http://backend:8000/api/ghost/posts/${id}/print${preview ? '/preview' : ''}`, {
                method: req.method, headers: {Authorization: `Bearer ${token()}`, 'Content-Type': 'application/json'},
                ...(req.method === 'POST' ? {body: JSON.stringify(req.body)} : {}),
                signal: AbortSignal.timeout(preview || req.body?.action === 'suggest' ? 180000 : req.method === 'POST' ? 30000 : 8000), redirect: 'error'
            });
            if (!response.ok) {
                if (response.status === 422) {
                    let detail;
                    try {
                        if (/^application\/json(?:;|$)/i.test(response.headers.get('content-type') || '')) {
                            const error = JSON.parse((await boundedBody(response, 8192)).toString('utf8'));
                            if (typeof error.detail === 'string' && !error.detail.includes(token())) detail = error.detail.slice(0, 500);
                        } else await response.body?.cancel();
                    } catch { /* Malformed diagnostics retain the original 422 without their body. */ }
                    return res.status(422).json({error: 'invalid_composition', ...(detail !== undefined ? {detail} : {})});
                }
                await response.body?.cancel();
                const errors = {401: 'unavailable', 403: 'edit_denied', 404: 'not_found', 409: 'version_conflict', 422: 'invalid_composition'};
                return fail(res, [403, 404, 409, 422].includes(response.status) ? response.status : 503, errors[response.status] || 'unavailable');
            }
            const contentType = response.headers.get('content-type') || '';
            if (preview) {
                if (!/^application\/pdf(?:;|$)/i.test(contentType)) { await response.body?.cancel(); return fail(res, 503, 'invalid_pdf'); }
                const pdf = await boundedBody(response, 32 * 1024 * 1024);
                if (pdf.subarray(0, 5).toString() !== '%PDF-') return fail(res, 503, 'invalid_pdf');
                res.set('Content-Type', 'application/pdf');
                res.set('Content-Disposition', 'inline; filename="seharadar-preview.pdf"');
                res.set('X-EpiNews-Print-Fits', response.headers.get('X-EpiNews-Print-Fits') === 'true' ? 'true' : 'false');
                const warning = response.headers.get('X-EpiNews-Print-Warning');
                if (warning && !warning.includes(token())) res.set('X-EpiNews-Print-Warning', warning.replace(/[^\x20-\x7e]/g, '').slice(0, 500));
                return res.send(pdf);
            }
            if (!/^application\/json(?:;|$)/i.test(contentType)) { await response.body?.cancel(); return fail(res, 503, 'invalid_state'); }
            return res.json(state(JSON.parse((await boundedBody(response, 2 * 1024 * 1024)).toString('utf8'))));
        } catch { return fail(res, 503, 'unavailable'); }
    });
    router.use('/ghost/epinews-print', (err, req, res, next) => {
        fail(res, err.status === 413 ? 413 : err.status === 415 ? 415 : 400, 'invalid_json');
    });
    return router;
}

module.exports = createBridge({authenticate: session.authenticate, verified: session.sessionService.isVerifiedSession,
    Post: models.Post, canEdit: (user, id) => permissions.canThis({user}).edit.post(id),
    origin: () => new URL(urlUtils.getAdminUrl() || urlUtils.getSiteUrl()).origin, token: () => process.env.APP_TOKEN});
module.exports.createBridge = createBridge;
