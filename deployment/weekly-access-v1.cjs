// Ghost 6.67.0 privacy boundary. Mounted before every API and frontend router.
const path = require('node:path');
const core = '/var/lib/ghost/current/core';
const models = require(path.join(core, 'server/models'));
const onHeaders = require('/var/lib/ghost/current/node_modules/on-headers');

function noStore(res) {
    res.set('Cache-Control', 'private, no-store');
    // Ghost's frontend cache middleware runs later; enforce this at emission.
    onHeaders(res, function () { this.setHeader('Cache-Control', 'private, no-store'); });
}

function createAccess({Post}) {
    return async function weeklyAccess(req, res, next) {
        // Express has not normalized/decoded the path at this boundary.
        let route;
        try { route = decodeURIComponent(req.path).toLowerCase(); } catch { return res.sendStatus(404); }
        if (route.includes('\\') || route.includes('%') || route.split('/').some(p => p === '.' || p === '..')) return res.sendStatus(404);
        const staff = /^\/ghost\/(?:staff-weekly|staff-data|staff-preview)(?:\/|$)/.test(route);
        if (staff) {
            noStore(res);
            res.set('X-Robots-Tag', 'noindex, nofollow');
            return res.sendStatus(410);
        }
        // Never expose content through API versions, RSS, sitemap, search, member
        // endpoints, preview tokens, short URLs, AMP, or arbitrary theme listings.
        if (/^\/ghost\/api\/(?:v\d+\/|canary\/)?content(?:\/|$)/.test(route)) return res.sendStatus(404);
        if (/^\/ghost(?:\/|$)/.test(route)) return next();
        if (/^\/(?:assets|public|content\/images|content\/media|content\/files)(?:\/|$)/.test(route) || route === '/favicon.ico') return next();
        noStore(res);
        if (!['GET', 'HEAD'].includes(req.method)) return res.sendStatus(404);
        if (/^\/(?:rss|sitemap[^/]*|llms[^/]*|robots\.txt|p|r|members|email|unsubscribe|search)(?:\/|$)/.test(route)) return res.sendStatus(404);
        if (route === '/') return res.redirect(301, '/news/');
        if (route === '/weekly-newsletter/' || /^\/news\/(?:page\/[1-9]\d*\/)?$/.test(route) || /^\/tag\/weekly-newsletter\/(?:page\/[1-9]\d*\/)?$/.test(route)) return next();
        const match = /^\/([^/]+)\/$/.exec(route);
        if (!match) return res.sendStatus(404);
        try {
            const post = await Post.findOne({slug: match[1], status: 'published', type: 'post'}, {columns: ['id', 'status']});
            if (post && post.get('status') === 'published') return next();
            return res.sendStatus(404);
        } catch { return res.sendStatus(503); }
    };
}

module.exports = createAccess({Post: models.Post});
module.exports.createAccess = createAccess;
