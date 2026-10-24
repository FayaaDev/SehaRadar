const fs = require('node:fs');
const path = require('node:path');
const printScript = fs.readFileSync('/opt/weekly-print-download-v1.js');
const printAsset = `weekly-print-download-v1.${require('node:crypto').createHash('sha256').update(printScript).digest('hex').slice(0, 12)}.js`;
const yaml = require('/var/lib/ghost/current/node_modules/js-yaml');
const routesFile = '/var/lib/ghost/content/settings/routes.yaml';
const originalRoutes = fs.existsSync(routesFile) ? fs.readFileSync(routesFile, 'utf8') : null;
const routes = originalRoutes ? yaml.load(originalRoutes) : {routes: null, taxonomies: {tag: '/tag/{slug}/', author: '/author/{slug}/'}};
const collections = routes.collections || {};
const weeklyCollection = collections['/weekly-newsletter/'] || collections['/'];
delete collections['/'];
const newsCollection = {permalink: '/{slug}/', template: 'news', filter: 'tag:-weekly-newsletter', order: 'published_at desc, updated_at desc'};
// Native collections provide public pagination without exposing the Content API.
routes.collections = {
    '/news/': newsCollection,
    ...collections,
    '/weekly-newsletter/': {...weeklyCollection, permalink: '/{slug}/', template: 'index', filter: 'tag:weekly-newsletter', order: 'published_at desc'}
};
routes.collections['/news/'] = newsCollection;
const updatedRoutes = yaml.dump(routes);
if (updatedRoutes !== originalRoutes) {
    const backup = `${routesFile}.before-public-news-v1`;
    if (originalRoutes !== null && !fs.existsSync(backup)) fs.copyFileSync(routesFile, backup);
    fs.mkdirSync(path.dirname(routesFile), {recursive: true});
    fs.writeFileSync(routesFile, updatedRoutes);
}
const app = '/var/lib/ghost/current/core/server/web/parent/app.js';
const original = fs.readFileSync(app, 'utf8');
const marker = "  parentApp.use(require('/opt/weekly-access-v1.cjs'));";
if (!original.includes(marker)) {
    const anchor = '  parentApp.use(mw.ghostLocals);';
    if (original.split(anchor).length !== 2) throw new Error('Unsupported Ghost parent middleware');
    fs.writeFileSync(app, original.replace(anchor, `${anchor}\n\n${marker}`));
}
for (const name of ['edition-epinews-ea97608', 'epinews', 'manfath-newsroom']) {
    const theme = `/var/lib/ghost/content/themes/${name}`;
    if (!fs.existsSync(theme)) continue;
    if (name === 'manfath-newsroom' || name === 'edition-epinews-ea97608') {
        // Weekly templates replace the original homepage feed and cover.
        const manifest = path.join(theme, 'package.json');
        const pkg = JSON.parse(fs.readFileSync(manifest, 'utf8'));
        const unused = name === 'manfath-newsroom' ? ['feed_title'] : ['feed_title', 'publication_cover_style'];
        if (unused.some(setting => Object.hasOwn(pkg.config.custom, setting))) {
            for (const setting of unused) delete pkg.config.custom[setting];
            fs.writeFileSync(manifest, JSON.stringify(pkg, null, 2) + '\n');
        }
        if (name === 'edition-epinews-ea97608') fs.rmSync(path.join(theme, 'partials/cover.hbs'), {force: true});
    }
    fs.mkdirSync(path.join(theme, 'assets/js'), {recursive: true});
    fs.writeFileSync(path.join(theme, 'assets/js', printAsset), printScript);
    for (const file of ['index.hbs', 'post.hbs']) fs.writeFileSync(path.join(theme, file), fs.readFileSync(`/opt/weekly-${file}`, 'utf8').replaceAll('weekly-print-download-v1.js', printAsset));
    fs.copyFileSync('/opt/weekly-news.hbs', path.join(theme, 'news.hbs'));
    const layout = path.join(theme, 'default.hbs');
    let text = fs.readFileSync(layout, 'utf8');
    text = text.replace(/{{navigation(?:\s+type="secondary")?}}/g, '{{> "weekly-navigation-v1"}}');
    text = text.replace(/<button\b[^>]*data-ghost-search[^>]*>.*?<\/button>/gs, '');
    text = text.replace('{{> "cover"}}', '');
    text = text.replace('{{ghost_head}}', '{{ghost_head exclude="search,portal,announcement,comment_counts,admin_toolbar"}}');
    const citation = '{{> "weekly-citation-date-v1"}}';
    if (!text.includes(citation)) text = text.replace('</body>', `${citation}\n</body>`);
    fs.writeFileSync(layout, text);
    fs.copyFileSync('/opt/weekly-navigation-v1.hbs', path.join(theme, 'partials/weekly-navigation-v1.hbs'));
    fs.copyFileSync('/opt/weekly-citation-date-v1.hbs', path.join(theme, 'partials/weekly-citation-date-v1.hbs'));
    // Custom feature-image templates also use these shared partials. Keep their
    // layouts, but never let an issue recommend or paginate individual articles.
    const content = path.join(theme, 'partials/content.hbs');
    fs.writeFileSync(content, fs.readFileSync(content, 'utf8').replace(/{{#(prev_post|next_post)}}[\s\S]*?{{\/\1}}/g, ''));
    for (const partial of ['related-posts', 'comments']) fs.writeFileSync(path.join(theme, `partials/${partial}.hbs`), '');
}
