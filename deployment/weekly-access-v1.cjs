// Ghost 6.67.0 privacy boundary. Mounted before every API and frontend router.
const path = require('node:path');
const core = '/var/lib/ghost/current/core';
const models = require(path.join(core, 'server/models'));
const session = require(path.join(core, 'server/services/auth/session'));
const fs = require('node:fs');
const onHeaders = require('/var/lib/ghost/current/node_modules/on-headers');

function noStore(res) {
    res.set('Cache-Control', 'private, no-store');
    // Ghost's frontend cache middleware runs later; enforce this at emission.
    onHeaders(res, function () { this.setHeader('Cache-Control', 'private, no-store'); });
}

function createAccess({Post, authenticate, verified, workspace}) {
    return async function weeklyAccess(req, res, next) {
        // Express has not normalized/decoded the path at this boundary.
        let route;
        try { route = decodeURIComponent(req.path).toLowerCase(); } catch { return res.sendStatus(404); }
        if (route.includes('\\') || route.includes('%') || route.split('/').some(p => p === '.' || p === '..')) return res.sendStatus(404);
        const staff = route === '/ghost/staff-weekly/' || route === '/ghost/staff-data/' || /^\/ghost\/staff-preview\/[^/]+\/$/.test(route);
        if (staff) {
            noStore(res);
            res.set('X-Robots-Tag', 'noindex, nofollow');
            if (!['GET', 'HEAD'].includes(req.method)) return res.sendStatus(405);
            try {
                await new Promise((resolve, reject) => authenticate(req, res, err => err ? reject(err) : resolve()));
                if (!req.user || !await verified(req, res)) {
                    if (route === '/ghost/staff-weekly/') return res.status(401).type('html').send('<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>تسجيل الدخول</title><p>مساحة العمل للموظفين فقط. <a href="/ghost/">سجل الدخول في Ghost</a> ثم <a href="/ghost/staff-weekly/">عُد إلى مسودة الاسبوع</a>.</p></html>');
                    return res.sendStatus(401);
                }
                if (route === '/ghost/staff-weekly/') return res.type('html').send(workspace);
                if (route === '/ghost/staff-data/') {
                    const page = Number(req.query.page || 1);
                    if (!Number.isSafeInteger(page) || page < 1 || page > 1000000) return res.sendStatus(400);
                    const result = await Post.findPage({filter: 'status:published+type:post+tag:-weekly-newsletter',
                        page, limit: 50, order: 'published_at DESC', columns: ['id', 'slug', 'title', 'custom_excerpt', 'published_at']});
                    return res.json({posts: result.data.map(p => ({id: p.id, slug: p.get('slug'), title: p.get('title'),
                        excerpt: p.get('custom_excerpt') || '', published_at: p.get('published_at')})), pagination: result.meta.pagination});
                }
                const slug = route.split('/')[3];
                const post = await Post.findOne({slug, status: 'published', type: 'post'}, {columns: ['id']});
                if (!post) return res.sendStatus(404);
                res.locals = res.locals || {};
                res.locals.epinewsStaffPreview = true;
                // Staff cookies remain scoped to /ghost; rewrite only after verification.
                req.url = `/${slug}/`;
                return next();
            } catch { return res.status(503).send('تعذّر تحميل مساحة العمل. أعد تحميل الصفحة للمحاولة مجددًا.'); }
        }
        // Never expose content through API versions, RSS, sitemap, search, member
        // endpoints, preview tokens, short URLs, AMP, or arbitrary theme listings.
        if (/^\/ghost\/api\/(?:v\d+\/|canary\/)?content(?:\/|$)/.test(route)) return res.sendStatus(404);
        if (/^\/ghost(?:\/|$)/.test(route)) return next();
        if (/^\/(?:assets|public|content\/images|content\/media|content\/files)(?:\/|$)/.test(route) || route === '/favicon.ico') return next();
        noStore(res);
        if (!['GET', 'HEAD'].includes(req.method)) return res.sendStatus(404);
        if (/^\/(?:rss|sitemap[^/]*|llms[^/]*|robots\.txt|p|r|members|email|unsubscribe|search)(?:\/|$)/.test(route)) return res.sendStatus(404);
        if (route === '/weekly-newsletter/') return res.redirect(302, '/');
        if (route === '/' || /^\/tag\/weekly-newsletter\/(?:page\/[1-9]\d*\/)?$/.test(route)) return next();
        const match = /^\/([^/]+)\/$/.exec(route);
        if (!match) return res.sendStatus(404);
        try {
            const post = await Post.findOne({slug: match[1], status: 'published', type: 'post'}, {columns: ['id', 'status'], withRelated: ['tags']});
            if (post && post.get('status') === 'published' && post.related('tags').models.some(tag => tag.get('slug') === 'weekly-newsletter' && tag.get('visibility') === 'public')) return next();
            return res.sendStatus(404);
        } catch { return res.sendStatus(503); }
    };
}

module.exports = createAccess({Post: models.Post, authenticate: session.authenticate,
    verified: session.sessionService.isVerifiedSession, workspace: fs.readFileSync('/opt/staff-weekly-v1.html', 'utf8')});
module.exports.createAccess = createAccess;
