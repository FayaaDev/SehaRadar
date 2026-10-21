import { createHmac, randomUUID } from "node:crypto"
import assert from "node:assert/strict"

const help = `Real Ghost smoke lifecycle (Bun); execute only after coordinator readiness.
Required env: GHOST_ADMIN_API_KEY, GHOST_CONTENT_API_KEY,
LIFECYCLE_GHOST_ORIGIN (http://ui:8080 inside smoke),
LIFECYCLE_READER_ORIGIN (http://127.0.0.1:19300 outside Docker),
LIFECYCLE_FAILURE_ORIGIN (separate reader with broken upstream/config),
LIFECYCLE_IMAGE_A, LIFECYCLE_IMAGE_B (distinct existing HTTPS smoke image URLs).
Optional: LIFECYCLE_EVIDENCE (JSON path), LIFECYCLE_VISIBILITY_MS (1..120000,
default 120000), LIFECYCLE_DELAY_MS (default 2000).
Reuses media without uploading; creates up to 200 pagination posts plus lifecycle
fixtures; deletes only this run's posts and any weekly tag it created in finally.
Fresh HTTP direct loads follow plain anchor hrefs; no Next navigation cache.
--help and --self-test do not access services.`
function jwt(key: string, now = Math.floor(Date.now() / 1000)) {
  const [id, secret] = key.split(":")
  assert(id && /^[a-f\d]+$/i.test(secret || "") && secret.length % 2 === 0, "invalid Admin key")
  const encode = (v: unknown) => Buffer.from(JSON.stringify(v)).toString("base64url")
  const token = `${encode({ alg: "HS256", typ: "JWT", kid: id })}.${encode({ iat: now, exp: now + 300, aud: "/admin/" })}`
  return `${token}.${createHmac("sha256", Buffer.from(secret, "hex")).update(token).digest("base64url")}`
}
type Post = { id: string; slug: string; title: string; updated_at: string; html?: string; feature_image?: string | null }
type Page = { posts: Post[]; meta: { pagination: { pages: number; total: number } } }
const env = (name: string) => { const v = process.env[name]; assert(v, `missing ${name}`); return v }
const links = (html: string) => [...html.matchAll(/<a\b[^>]*\bhref="([^"]+)"/g)].map(m => m[1].replaceAll("&amp;", "&"))
// Report structure only: Admin values can include private author details.
function diffPaths(before: unknown, after: unknown, path = "$", paths: string[] = [], keyOrderPaths: string[] = []): string[] {
  if (Object.is(before, after)) return paths
  if (before && after && typeof before === "object" && typeof after === "object" && Array.isArray(before) === Array.isArray(after)) {
    if (JSON.stringify(Object.keys(before)) !== JSON.stringify(Object.keys(after))) keyOrderPaths.push(path)
    for (const key of new Set([...Object.keys(before), ...Object.keys(after)])) {
      diffPaths((before as Record<string, unknown>)[key], (after as Record<string, unknown>)[key], `${path}.${key}`, paths, keyOrderPaths)
    }
  } else paths.push(path)
  return paths
}
async function main() {
  if (process.argv.includes("--help")) { console.log(help); return }
  if (process.argv.includes("--self-test")) {
    const token = jwt(`id:${"ab".repeat(32)}`, 10).split(".")
    assert.equal(JSON.parse(Buffer.from(token[1], "base64url").toString()).aud, "/admin/")
    assert.equal(links('<a href="/news/page/10/">10</a>')[0], "/news/page/10/")
    const original = { title: "unchanged", authors: [{ id: "a" }, { id: "b" }] }
    const reordered = { authors: original.authors, title: original.title }
    assert.notEqual(JSON.stringify(original), JSON.stringify(reordered))
    assert.deepEqual(original, reordered)
    const orderPaths: string[] = []
    assert.deepEqual(diffPaths(original, reordered, "$", [], orderPaths), [])
    assert.deepEqual(orderPaths, ["$"])
    assert.deepEqual(diffPaths(original, { ...original, title: "changed" }), ["$.title"])
    assert.throws(() => assert.deepEqual(original, { ...original, authors: [...original.authors].reverse() }))
    assert.throws(() => assert.deepEqual(original, { ...original, title: "changed" }))
    console.log("Offline lifecycle checks passed"); return
  }
  const adminKey = env("GHOST_ADMIN_API_KEY"), contentKey = env("GHOST_CONTENT_API_KEY")
  const ghost = new URL(env("LIFECYCLE_GHOST_ORIGIN")), reader = new URL(env("LIFECYCLE_READER_ORIGIN")), failure = new URL(env("LIFECYCLE_FAILURE_ORIGIN"))
  const images = [env("LIFECYCLE_IMAGE_A"), env("LIFECYCLE_IMAGE_B")]
  assert(images[0] !== images[1] && images.every(i => new URL(i).protocol === "https:"), "two distinct HTTPS smoke image URLs required")
  const budget = Number(process.env.LIFECYCLE_VISIBILITY_MS || 120000), delay = Number(process.env.LIFECYCLE_DELAY_MS || 2000)
  assert(budget > 0 && budget <= 120000 && delay > 0 && Number.isFinite(delay), "invalid visibility/delay")
  const scope = `reader-check-${Date.now()}-${randomUUID().slice(0, 8)}`
  const attempted = new Set<string>(), created = new Map<string, Post>(), deleted = new Set<string>()
  const checks: { name: string; elapsedMs: number }[] = [], cleanupErrors: string[] = []
  const preservationDeltas: { id: string; paths: string[]; keyOrderPaths: string[]; serializationOnly: boolean }[] = []
  let createdTag = "", failed = false, stage = "weekly tag setup"
  async function admin(path: string, method = "GET", body?: unknown) {
    const response = await fetch(new URL(`/ghost/api/admin/${path}`, ghost), { method, redirect: "manual", headers: { Authorization: `Ghost ${jwt(adminKey)}`, "Accept-Version": "v5.0", "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(15000) })
    assert(response.ok, `Admin ${method} failed (${response.status})`)
    return response.status === 204 ? null : response.json()
  }
  async function content(path = "", params: Record<string, string> = {}): Promise<{ status: number; data: Page | null }> {
    const url = new URL(`/ghost/api/content/posts/${path}`, ghost)
    url.search = new URLSearchParams({ key: contentKey, include: "tags,authors", ...params }).toString()
    const response = await fetch(url, { redirect: "manual", cache: "no-store", signal: AbortSignal.timeout(15000) })
    assert(response.ok || response.status === 404, `Content read failed (${response.status})`)
    return { status: response.status, data: response.ok ? await response.json() as Page : null }
  }
  async function direct(path: string, origin = reader) {
    const response = await fetch(new URL(path, origin), { redirect: "manual", cache: "no-store", signal: AbortSignal.timeout(15000) })
    const html = await response.text()
    assert(response.headers.get("content-type")?.includes("text/html"), "reader must return HTML")
    assert(!html.includes(adminKey) && !html.includes(contentKey), "credential leaked into HTML")
    assert(/no-store/i.test(response.headers.get("cache-control") || ""), "missing no-store")
    return { status: response.status, html }
  }
  async function eventually(name: string, check: () => Promise<void>) {
    stage = name
    const start = performance.now()
    while (true) {
      try { await check(); assert(performance.now() - start <= budget); break } catch { if (performance.now() - start >= budget) throw new Error(name); await Bun.sleep(500) }
    }
    checks.push({ name, elapsedMs: performance.now() - start })
  }
  async function create(suffix: string, fields: Record<string, unknown> = {}) {
    stage = `create ${suffix}`
    const slug = `${scope}-${suffix}`; attempted.add(slug)
    const result = await admin("posts/?source=html", "POST", { posts: [{ title: slug, slug, html: `<p>${slug} body</p>`, status: "draft", ...fields }] })
    const post = result.posts[0] as Post; created.set(post.id, post); return post
  }
  async function edit(post: Post, fields: Record<string, unknown>) {
    stage = `edit ${post.slug}`
    const current = (await admin(`posts/${post.id}/`)).posts[0]
    const result = await admin(`posts/${post.id}/?source=html`, "PUT", { posts: [{ updated_at: current.updated_at, ...fields }] })
    Object.assign(post, result.posts[0]); return post
  }
  async function visible(post: Post, text: string, image?: string) {
    const api = await content(`slug/${post.slug}/`, { formats: "html" })
    assert.equal(api.status, 200); assert(api.data?.posts[0].html?.includes(text))
    const page = await direct(`/${post.slug}/`)
    assert.equal(page.status, 200); assert(page.html.includes(text)); assert(page.html.includes(post.title))
    if (image) { assert.equal(api.data?.posts[0].feature_image, image); assert(page.html.includes(image.replaceAll("&", "&amp;"))) }
  }
  async function absent(slug: string) {
    assert.equal((await content(`slug/${slug}/`)).status, 404)
    assert.equal((await direct(`/${slug}/`)).status, 404)
  }
  async function inventory() {
    const posts: Post[] = []
    for (let page = 1; ; page++) {
      const result = await admin(`posts/?limit=100&page=${page}&formats=html&include=tags,authors`)
      posts.push(...result.posts)
      if (page >= result.meta.pagination.pages) break
    }
    return posts
  }
  const baseline = new Map((await inventory()).map(p => [p.id, JSON.stringify(p)]))
  try {
    const tag = await admin("tags/?filter=slug:weekly-newsletter")
    if (!tag.tags.length) createdTag = (await admin("tags/", "POST", { tags: [{ name: "weekly-newsletter", slug: "weekly-newsletter" }] })).tags[0].id
    const post = await create("lifecycle")
    await eventually("draft hidden", () => absent(post.slug))
    await edit(post, { status: "published" })
    await eventually("publication", () => visible(post, `${scope}-lifecycle body`))
    const oldSlug = post.slug
    await edit(post, { title: `${scope} edited title`, slug: `${scope}-renamed`, html: `<p>${scope} edited body</p>` })
    await eventually("title body slug edit", async () => { await visible(post, `${scope} edited body`); await absent(oldSlug) })
    await edit(post, { feature_image: images[0] })
    await eventually("initial image", () => visible(post, `${scope} edited body`, images[0]))
    await edit(post, { feature_image: images[1] })
    await eventually("replacement image", () => visible(post, `${scope} edited body`, images[1]))
    await edit(post, { feature_image: null })
    await eventually("image removal", async () => { assert.equal((await content(`slug/${post.slug}/`)).data?.posts[0].feature_image, null); const p = await direct(`/${post.slug}/`); assert.equal(p.status, 200); assert(!p.html.includes(images[1])) })
    await Bun.sleep(delay)
    await edit(post, { feature_image: images[0] })
    await eventually("delayed image", () => visible(post, `${scope} edited body`, images[0]))
    stage = "reader media availability"
    for (const image of images) {
      const url = new URL(image)
      assert(url.pathname.startsWith("/content/images/"), "use existing smoke Ghost images")
      const response = await fetch(new URL(url.pathname, reader), { redirect: "manual", signal: AbortSignal.timeout(15000) })
      assert(response.ok && response.headers.get("content-type")?.startsWith("image/")); assert((await response.arrayBuffer()).byteLength > 0)
    }
    await edit(post, { status: "draft" })
    await eventually("unpublish", () => absent(post.slug))
    await edit(post, { status: "published" })
    await eventually("republish", () => visible(post, `${scope} edited body`))
    await admin(`posts/${post.id}/`, "DELETE"); deleted.add(post.id)
    await eventually("delete", () => absent(post.slug))
    const scheduled = await create("scheduled", { status: "scheduled", published_at: new Date(Date.now() + 86400000).toISOString() })
    await eventually("scheduled hidden", () => absent(scheduled.slug))
    await edit(scheduled, { status: "published", published_at: new Date().toISOString() })
    await eventually("scheduled to published", () => visible(scheduled, `${scheduled.slug} body`))
    // 100 posts per category guarantee a full tenth page without altering old posts.
    const timestamp = Date.now() - 10000
    for (const weekly of [false, true]) {
      for (let i = 0; i < 100; i++) await create(`${weekly ? "weekly" : "news"}-${i}`, { status: "published", published_at: new Date(timestamp - Math.floor(i / 2) * 1000).toISOString(), tags: weekly ? [{ slug: "weekly-newsletter", name: "weekly-newsletter" }] : [] })
      await eventually(`${weekly ? "weekly" : "news"} sorting pagination exclusion`, async () => {
        for (const page of [1, 2, 10]) {
          const api = await content("", { filter: `visibility:public+tag:${weekly ? "" : "-"}weekly-newsletter`, order: "published_at desc,id desc", limit: "10", page: String(page) })
          assert.equal(api.data?.posts.length, 10)
          const base = weekly ? "/tag/weekly-newsletter/" : "/news/"
          const result = await direct(page === 1 ? base : `${base}page/${page}/`)
          assert.equal(result.status, 200)
          const hrefs = links(result.html)
          const expected = api.data!.posts.map(p => `/${encodeURIComponent(p.slug)}/`)
          const actual = hrefs.filter(h => expected.includes(h)).filter((h, i, a) => a.indexOf(h) === i)
          assert.deepEqual(actual, expected)
          assert(!hrefs.some(h => h.startsWith(`/${scope}-${weekly ? "news" : "weekly"}-`)), "category leakage")
          if (page === 1) assert(hrefs.includes(`${base}page/2/`), "plain pagination anchor missing")
        }
      })
    }
    await eventually("latest weekly", async () => {
      const api = await content("", { filter: "tag:weekly-newsletter", order: "published_at desc,id desc", limit: "1", formats: "html" })
      const result = await direct("/weekly-newsletter/"); assert.equal(result.status, 200); assert(result.html.includes(api.data!.posts[0].title))
    })
    await eventually("genuine 404 vs upstream failure", async () => {
      const path = `/${scope}-missing/`
      assert.equal((await direct(path)).status, 404)
      for (const route of [path, "/news/", "/weekly-newsletter/", "/tag/weekly-newsletter/"]) {
        const result = await direct(route, failure); assert(result.status >= 500 && result.status <= 599, "outage must be 5xx, not 404/empty success")
      }
      assert.equal((await direct("/news/")).status, 200)
    })
  } catch { failed = true } finally {
    // Reconcile a POST whose response was lost, using exact attempted slugs and this
    // run's UUID prefix; never delete by a broad title/tag or preexisting identity.
    try {
      for (const p of await inventory()) if (!baseline.has(p.id) && attempted.has(p.slug) && p.slug.startsWith(`${scope}-`)) created.set(p.id, p)
    } catch { cleanupErrors.push("Could not reconcile fixture inventory") }
    for (const [id] of created) if (!deleted.has(id)) {
      try { await admin(`posts/${id}/`, "DELETE"); deleted.add(id) } catch { cleanupErrors.push(`Could not delete fixture ${id}`) }
    }
    if (createdTag) { try { await admin(`tags/${createdTag}/`, "DELETE") } catch { cleanupErrors.push("Could not delete created weekly tag") } }
    try {
      const after = await inventory()
      for (const [id, snapshot] of baseline) {
        const current = after.find(p => p.id === id)
        if (JSON.stringify(current) !== snapshot) {
          const keyOrderPaths: string[] = []
          const paths = diffPaths(JSON.parse(snapshot), current, "$", [], keyOrderPaths)
          preservationDeltas.push({ id, paths, keyOrderPaths, serializationOnly: paths.length === 0 })
        }
      }
      // JSON property insertion order is not content; all values and array order are.
      for (const [id, snapshot] of baseline) assert.deepEqual(after.find(p => p.id === id), JSON.parse(snapshot))
      assert(!after.some(p => created.has(p.id) || (p.slug.startsWith(`${scope}-`) && attempted.has(p.slug))))
    } catch { cleanupErrors.push("Existing-content preservation or fixture removal verification failed") }
    const report = { scope, passed: !failed && cleanupErrors.length === 0, failedStage: failed ? stage : null, visibilityBudgetMs: budget, checks, createdIds: [...created.keys()], deletedIds: [...deleted], preservationDeltas, cleanupErrors, limitations: "Direct HTTP loads only; no browser layout, framework navigation, edge, persistence/recreation or capacity acceptance." }
    const json = JSON.stringify(report, null, 2)
    console.log(JSON.stringify({ scope, passed: report.passed, failedStage: report.failedStage, checks: checks.length, created: created.size, deleted: deleted.size, changedPosts: preservationDeltas.filter(d => !d.serializationOnly).length, serializationOnlyPosts: preservationDeltas.filter(d => d.serializationOnly).length, deltaPaths: [...new Set(preservationDeltas.flatMap(d => d.paths))], keyOrderPaths: [...new Set(preservationDeltas.flatMap(d => d.keyOrderPaths))], cleanupErrors }))
    if (process.env.LIFECYCLE_EVIDENCE) await Bun.write(process.env.LIFECYCLE_EVIDENCE, `${json}\n`)
    if (!report.passed) process.exitCode = 1
  }
}
await main().catch(() => { console.error("Lifecycle configuration/preflight failed. Check required environment and smoke readiness; credentials and upstream error bodies are never logged."); process.exitCode = 1 })
