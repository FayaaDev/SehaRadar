// Ghost 6.67.0: independent native-session bridge; never mounts a workspace.
const core = '/var/lib/ghost/current/core';
const session = require(`${core}/server/services/auth/session`);
const permissions = require(`${core}/server/services/permissions`);
const models = require(`${core}/server/models`);
const urlUtils = require(`${core}/shared/url-utils`).default;
const express = require('/var/lib/ghost/current/node_modules/express');

function createBridge({authenticate, verified, Post, canEdit, origin, token, request = fetch}) {
    const router = express.Router();
    router.use('/ghost/epinews-feedback', (req, res, next) => {
        res.set('Cache-Control', 'private, no-store');
        res.set('X-Robots-Tag', 'noindex, nofollow');
        if (!/^\/[a-f0-9]{24}(?:\/eligibility)?\/?$/.test(req.path) || Object.keys(req.query).length) return res.sendStatus(404);
        if (req.path.split('/')[2] === 'eligibility' && req.method !== 'GET') return res.set('Allow', 'GET').sendStatus(405);
        if (!['GET', 'POST'].includes(req.method)) return res.set('Allow', 'GET, POST').sendStatus(405);
        if (req.method === 'GET' && (req.get('transfer-encoding') || Number(req.get('content-length') || 0) > 0)) return res.sendStatus(400);
        if (req.method === 'POST') {
            if (req.get('origin') !== origin()) return res.sendStatus(403);
            if (!/^application\/json(?:\s*;\s*charset=utf-8)?$/i.test(req.get('content-type') || '')) return res.sendStatus(415);
        }
        next();
    }, express.json({limit: 128, strict: true, inflate: false}), async (req, res) => {
        const id = req.path.split('/')[1];
        if (req.method === 'POST' && (!req.body || Object.keys(req.body).length !== 1 ||
            !Object.hasOwn(req.body, 'label') || !['like', 'ignore', 'clear'].includes(req.body.label))) return res.sendStatus(400);
        try {
            await new Promise((resolve, reject) => authenticate(req, res, err => err ? reject(err) : resolve()));
            if (!req.user || !await verified(req, res)) return res.sendStatus(401);
        } catch { return res.sendStatus(401); }
        try {
            const post = await Post.findOne({id, status: 'all'});
            if (!post || post.get('type') !== 'post' || post.get('status') !== 'draft') return res.sendStatus(404);
            await canEdit(req.user.id, id);
        } catch (err) { return res.sendStatus(err.statusCode === 403 ? 403 : 503); }
        if (!token()) return res.sendStatus(503);
        try {
            const response = await request(`http://backend:8000/api/ghost/posts/${id}/feedback`, {
                method: req.method, headers: {Authorization: `Bearer ${token()}`, 'Content-Type': 'application/json'},
                ...(req.method === 'POST' ? {body: JSON.stringify({label: req.body.label, ghost_staff_id: req.user.id})} : {}),
                signal: AbortSignal.timeout(req.method === 'POST' ? 180000 : 8000), redirect: 'error'
            });
            if (response.status === 404) return res.sendStatus(404);
            if (!response.ok) return res.sendStatus(503);
            const state = await response.json();
            if (![null, 'like', 'ignore'].includes(state.label) ||
                !(state.event_id === null || Number.isSafeInteger(state.event_id))) return res.sendStatus(503);
            const action = state.action;
            if (req.method === 'POST' && (state.label !== (req.body.label === 'clear' ? null : req.body.label) ||
                (req.body.label === 'clear' ? action !== null : !action) ||
                (action?.status === 'published' && req.body.label !== 'like') ||
                (action?.status === 'deleted' && req.body.label !== 'ignore'))) return res.sendStatus(503);
            const result = {label: state.label, event_id: state.event_id, action: null};
            if (action !== null) {
                if (!action || action.ghost_post_id !== id ||
                    !['published', 'deleted', 'uncertain', 'failed'].includes(action.status)) return res.sendStatus(503);
                result.action = {ghost_post_id: id, status: action.status};
                if (action.url !== undefined) {
                    if (action.status !== 'published' || typeof action.url !== 'string' ||
                        action.url.length > 2048 || /[\\\s\x00-\x1f\x7f]/.test(action.url) ||
                        !/^https?:\/\//.test(action.url)) return res.sendStatus(503);
                    const url = new URL(action.url);
                    if (url.origin !== origin() || url.username || url.password) return res.sendStatus(503);
                    result.action.url = url.href;
                }
            }
            return res.json(req.path.split('/')[2] === 'eligibility' ? {eligible: true} : result);
        } catch { return res.sendStatus(503); }
    });
    router.use('/ghost/epinews-feedback', (err, req, res, next) => {
        res.sendStatus(err.status === 413 ? 413 : err.status === 415 ? 415 : 400);
    });
    return router;
}

module.exports = createBridge({authenticate: session.authenticate, verified: session.sessionService.isVerifiedSession,
    Post: models.Post, canEdit: (user, id) => permissions.canThis({user}).edit.post(id),
    origin: () => new URL(urlUtils.getAdminUrl() || urlUtils.getSiteUrl()).origin, token: () => process.env.APP_TOKEN});
module.exports.createBridge = createBridge;
