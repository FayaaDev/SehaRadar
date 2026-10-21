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
        if (/^\/ghost\/api\/(?:v\d+\/|canary\/)?content(?:\/|$)/.test(route)) {
            // Express 4 has parsed req.query already; keep it for native auth/filtering.
            // Ghost's request-error serializer logs both URL strings verbatim.
            for (const field of ['url', 'originalUrl']) {
                req[field] = req[field].replace(/([?&])([^=&#]+)=[^&#]*/g, (match, separator, name) => {
                    try {
                        if (decodeURIComponent(name).toLowerCase() === 'key') return `${separator}${name}=[REDACTED]`;
                    } catch {}
                    return match;
                });
            }
        }
        // Ghost owns Content API published reads and native Admin authentication.
        if (/^\/ghost(?:\/|$)/.test(route)) return next();
        if (/^\/(?:assets|public|content\/images|content\/media|content\/files)(?:\/|$)/.test(route) || route === '/favicon.ico') return next();
        noStore(res);
        if (!['GET', 'HEAD'].includes(req.method)) return res.sendStatus(404);
        // Keep feeds, discovery, membership and preview routes unavailable.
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
