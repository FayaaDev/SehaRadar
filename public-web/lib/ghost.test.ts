import { afterEach, describe, expect, mock, test } from "bun:test"
import { getLatestWeekly, getNews, getNewsArticle, getWeekly, newsPostMetadata, NewsUnavailableError, parseNewsPage, preflightReader, readGhost, withGhostRequestScope } from "./ghost"
import { handleRequest } from "./routing"
import { renderToStaticMarkup } from "react-dom/server"
import Article, { generateMetadata as articleMetadata } from "../app/[slug]/page"
import LatestWeekly, { generateMetadata as weeklyMetadata } from "../app/weekly-newsletter/page"
import News from "../app/news/page"

const config = { GHOST_CONTENT_API_ORIGIN: "https://origin.example", GHOST_CONTENT_API_KEY: "secret-reader-key" }
const originalFetch = globalThis.fetch
const originalEnv = { ...process.env }
afterEach(() => {
  globalThis.fetch = originalFetch
  for (const key of Object.keys(process.env)) if (!(key in originalEnv)) delete process.env[key]
  Object.assign(process.env, originalEnv)
})
function article(overrides: Record<string, unknown> = {}) {
  return {
    id: "a", slug: "خبر", title: "خبر صحي", excerpt: "نص", custom_excerpt: null,
    html: '<p dir="rtl">العربية English</p>', feature_image: "/content/images/photo.png", feature_image_alt: "صورة",
    visibility: "public", published_at: "2026-10-21T10:00:00.000Z", updated_at: "2026-10-21T11:00:00.000Z",
    tags: [], authors: [{ name: "المحرر" }], ...overrides,
  }
}
function page(posts: unknown[] = [article()], overrides: Record<string, unknown> = {}) {
  return { posts, meta: { pagination: { page: 1, pages: 1, total: posts.length, limit: 10, next: null, prev: null, ...overrides } } }
}
const json = (value: unknown) => new Response(JSON.stringify(value), { headers: { "content-type": "application/json; charset=utf-8" } })
function transport(fn: (url: URL, init?: RequestInit) => Response | Promise<Response>): typeof fetch {
  return ((url: URL | RequestInfo, init?: RequestInit) => fn(new URL(String(url)), init)) as typeof fetch
}
function runtime(fn: (url: URL, init?: RequestInit) => Response | Promise<Response>) {
  Object.assign(process.env, config)
  globalThis.fetch = transport(fn)
}

describe("Ghost schema and pagination", () => {
  test("preserves canonical media, edited text and source publication date", () => {
    const result = parseNewsPage(page([article({ custom_excerpt: "<b>تحرير</b>", tags: [{ name: "#internal", slug: "hash-internal", visibility: "internal" }] })]), 1)
    expect(result.posts[0]).toMatchObject({ excerpt: "تحرير", feature_image: "https://seharadar.com/content/images/photo.png", tags: [], published_at: "2026-10-21T10:00:00.000Z" })
  })
  test("empty, full, last and out-of-range pages have native boundaries", () => {
    expect(parseNewsPage(page([], { total: 0, pages: 0 }), 1).posts).toEqual([])
    expect(parseNewsPage(page([], { total: 0, pages: 1 }), 1).posts).toEqual([])
    const ten = Array.from({ length: 10 }, (_, i) => article({ id: String(i) }))
    expect(parseNewsPage(page(ten, { total: 21, pages: 3, next: 2 }), 1).pagination.next).toBe(2)
    expect(parseNewsPage(page([article()], { page: 3, total: 21, pages: 3, prev: 2 }), 3).pagination.prev).toBe(2)
    expect(parseNewsPage(page([], { page: 4, total: 21, pages: 3, prev: 3 }), 4).posts).toEqual([])
  })
  test("rejects malformed pagination rather than fabricating an empty archive", () => {
    for (const change of [{ page: 0 }, { page: 2 }, { pages: 2 }, { pages: "1" }, { total: -1 }, { total: 11 }, { limit: 12 }, { next: 2 }, { prev: 0 }, { prev: 1 }]) {
      expect(() => parseNewsPage(page([article()], change), 1)).toThrow(NewsUnavailableError)
    }
    for (const value of [null, {}, { posts: [], meta: {} }, { posts: "bad" }, page([article(), article()])]) {
      expect(() => parseNewsPage(value, 1)).toThrow(NewsUnavailableError)
    }
    expect(() => parseNewsPage(page(), 1001)).toThrow(NewsUnavailableError)
  })
  test("requires published public posts and valid field types", () => {
    for (const change of [{ id: "" }, { slug: "../" }, { title: null }, { visibility: "members" }, { visibility: undefined }, { status: "draft" }, { status: "scheduled" }, { published_at: null }, { published_at: "nonsense" }, { updated_at: false }, { html: 2 }, { tags: {} }, { authors: [null] }, { feature_image: {} }]) {
      expect(() => parseNewsPage(page([article(change)]), 1)).toThrow(NewsUnavailableError)
    }
  })
  test("checks weekly membership independently of the upstream filter", () => {
    const weekly = article({ tags: [{ name: "النشرة", slug: "weekly-newsletter" }] })
    expect(parseNewsPage(page([weekly]), 1, 10, true).posts).toHaveLength(1)
    expect(() => parseNewsPage(page([weekly]), 1, 10, false)).toThrow(NewsUnavailableError)
    expect(() => parseNewsPage(page(), 1, 10, true)).toThrow(NewsUnavailableError)
  })
})

describe("Ghost editorial cards", () => {
  test("expert statement is sanitized and rendered once between headline and image", async () => {
    const statement = '<aside class="epinews-expert-statement" dir="rtl"><p><strong>خبراء رادار صحة:</strong> A &amp; B\n&lt;example&gt;<script>evil()</script></p></aside>'
    for (const image of ["/content/images/photo.png", null]) {
      runtime(() => json({ posts: [article({ html: statement + '<p id="edited">Body</p>', feature_image: image })] }))
      const html = renderToStaticMarkup(await Article({ params: Promise.resolve({ slug: "خبر" }) }))
      expect(html.match(/epinews-expert-statement/g)).toHaveLength(1)
      expect(html.indexOf('</h1>')).toBeLessThan(html.indexOf('<aside'))
      expect(html.indexOf('</aside>')).toBeLessThan(html.indexOf('id="edited"'))
      if (image) expect(html.indexOf('</aside>')).toBeLessThan(html.indexOf('<figure'))
      expect(html).toContain('A &amp; B\n&lt;example&gt;')
      expect(html).not.toContain('evil')
    }
  })
  test("retains sanitized feature-image citations and AI labels on article and latest weekly", async () => {
    const caption = '<em>صورة مولدة بالذكاء الاصطناعي</em> <a href="/source/" onclick="evil()">المصدر</a><script>evil()</script><img src="x" onerror="evil()">'
    const saved = article({ feature_image_caption: caption, tags: [{ name: "النشرة", slug: "weekly-newsletter" }] })
    const clean = parseNewsPage(page([saved]), 1).posts[0].feature_image_caption
    expect(clean).toContain("<em>صورة مولدة بالذكاء الاصطناعي</em>")
    expect(clean).toContain('href="https://seharadar.com/source/"')
    expect(clean).not.toMatch(/evil|onclick|onerror|<script/)
    runtime(url => json(url.pathname.includes("/slug/") ? { posts: [saved] } : page([saved], { limit: 1 })))
    for (const element of [await Article({ params: Promise.resolve({ slug: encodeURIComponent("خبر") }) }), await LatestWeekly()]) {
      const html = renderToStaticMarkup(element)
      expect(html).toContain(`<figcaption dir="auto">${clean}</figcaption>`)
      expect(html).not.toContain("evil")
    }
  })
  test("retains image/gallery/table/embed semantics without executable arbitrary content", () => {
    const html = `<div class="kg-gallery-container"><div class="kg-gallery-row"><figure class="kg-image-card kg-width-wide">
      <img src="/content/images/a.png" srcset="/content/images/a.png 600w, /content/images/b.png 1200w" sizes="100vw" alt="صورة" width="600" height="400" onerror="evil()">
      <figcaption dir="rtl">تعليق <a href="/citation/">المصدر</a></figcaption></figure></div></div>
      <table><thead><tr><th scope="col">الفئة</th></tr></thead><tbody><tr><td colspan="2">نص</td></tr></tbody></table>
      <figure class="kg-embed-card"><iframe src="https://www.youtube-nocookie.com/embed/abc" title="فيديو" onload="evil()" srcdoc="bad"></iframe><figcaption>شرح</figcaption></figure>
      <blockquote class="twitter-tweet"><a href="https://x.com/example/status/1">اقرأ المنشور</a></blockquote><script src="https://platform.twitter.com/widgets.js">evil()</script>
      <iframe src="https://evil.example/embed/"></iframe><iframe src="https://www.youtube.com.evil.example/embed/"></iframe>
      <iframe src="https://www.youtube.com/redirect?url=https://evil.example"></iframe>
      <svg onload="evil()"><script>evil()</script></svg><style>body{display:none}</style><form><input></form>
      <a href="javascript:evil()">unsafe</a><img src="data:image/svg+xml,bad"><img src="https://user:pass@evil.example/x">`
    const clean = parseNewsPage(page([article({ html })]), 1).posts[0].html
    expect(clean).toContain('class="kg-gallery-container"')
    expect(clean).toContain('srcset="https://seharadar.com/content/images/a.png 600w, https://seharadar.com/content/images/b.png 1200w"')
    expect(clean).toContain('<th scope="col">')
    expect(clean).toContain('<td colspan="2">')
    expect(clean).toContain('href="https://seharadar.com/citation/"')
    expect(clean).toContain('src="https://www.youtube-nocookie.com/embed/abc"')
    expect(clean).toContain('sandbox="allow-scripts allow-same-origin allow-presentation"')
    expect(clean).toContain('href="https://x.com/example/status/1"')
    expect(clean).not.toMatch(/evil|<script|<style|<svg|<form|<input|onerror|onload|srcdoc|javascript:|data:|user:pass/)
  })
  test("normalizes picture/video/audio URLs, blocks mixed schemes and srcset injection", () => {
    const html = `<picture><source srcset="/content/images/a.webp 1x, /content/images/b.webp 2x" type="image/webp"><img src="//seharadar.com/content/images/a.png"></picture>
      <video src="/content/media/a.mp4" poster="/content/images/poster.png"></video><audio src="/content/media/a.mp3"></audio>
      <img src="http://evil.example/x" srcset="/good.png 1x, javascript:bad 2x"><a href="#source">source</a><a href="mailto:editor@example.com">mail</a>`
    const clean = parseNewsPage(page([article({ html })]), 1).posts[0].html
    expect(clean).toContain('srcset="https://seharadar.com/content/images/a.webp 1x, https://seharadar.com/content/images/b.webp 2x"')
    expect(clean).toContain('poster="https://seharadar.com/content/images/poster.png"')
    expect(clean).toContain('src="https://seharadar.com/content/media/a.mp3"')
    expect(clean).toContain('href="#source"')
    expect(clean).toContain('href="mailto:editor@example.com"')
    expect(clean).not.toMatch(/http:|javascript:|\/good.png/)
  })
})

describe("Ghost editorial SEO", () => {
  test("preserves nullable optional fields, rejects wrong types and drops unsafe URLs", () => {
    const keys = ["canonical_url", "meta_title", "meta_description", "og_title", "og_description", "og_image", "twitter_title", "twitter_description", "twitter_image", "feature_image_caption", "plaintext"]
    for (const key of keys) {
      expect(() => parseNewsPage(page([article({ [key]: {} })]), 1)).toThrow(NewsUnavailableError)
      expect(() => parseNewsPage(page([article({ [key]: null })]), 1)).not.toThrow()
    }
    for (const url of ["javascript:alert(1)", "data:text/html,bad", "http://example.com/image", "https://user:pass@example.com/"]) {
      const post = parseNewsPage(page([article({ canonical_url: url, og_image: url, twitter_image: url })]), 1).posts[0]
      expect(post.canonical_url).toBeNull()
      expect(post.og_image).toBeNull()
      expect(post.twitter_image).toBeNull()
    }
    const metadata = newsPostMetadata(parseNewsPage(page(), 1).posts[0])
    expect(metadata).toMatchObject({ title: "خبر صحي", description: "نص", alternates: { canonical: `/${encodeURIComponent("خبر")}/` }, openGraph: { title: "خبر صحي", images: [{ url: "https://seharadar.com/content/images/photo.png" }] }, twitter: { title: "خبر صحي", card: "summary_large_image" } })
    const noImage = newsPostMetadata(parseNewsPage(page([article({ feature_image: null, meta_title: "SEO", meta_description: "Description" })]), 1).posts[0])
    expect(noImage).toMatchObject({ openGraph: { title: "SEO", description: "Description", images: [] }, twitter: { title: "SEO", description: "Description", card: "summary", images: [] } })
  })
  test("article and latest weekly honor independent Ghost overrides and canonical", async () => {
    const saved = article({ canonical_url: "https://publisher.example/original/", meta_title: "SEO", meta_description: "SEO description", og_title: "OG", og_description: "OG description", og_image: "/content/images/og.png", twitter_title: "Twitter", twitter_description: "Twitter description", twitter_image: "https://cdn.example/twitter.png", tags: [{ name: "النشرة", slug: "weekly-newsletter" }] })
    runtime(url => {
      expect(url.searchParams.has("fields")).toBe(false)
      return json(url.pathname.includes("/slug/") ? { posts: [saved] } : page([saved], { limit: 1 }))
    })
    for (const metadata of [await articleMetadata({ params: Promise.resolve({ slug: encodeURIComponent("خبر") }) }), await weeklyMetadata()]) {
      expect(metadata).toMatchObject({ title: "SEO", description: "SEO description", alternates: { canonical: "https://publisher.example/original/" }, openGraph: { title: "OG", description: "OG description", url: "https://publisher.example/original/", images: [{ url: "https://seharadar.com/content/images/og.png" }] }, twitter: { title: "Twitter", description: "Twitter description", images: [{ url: "https://cdn.example/twitter.png" }] } })
    }
  })
})

describe("reader route regressions", () => {
  test("article shows headline above image and body once below without an excerpt", async () => {
    const body = "النص الكامل للخبر"
    runtime(() => json({ posts: [article({ excerpt: body, html: `<p>${body}</p>`, feature_image_caption: "تعليق الصورة" })] }))
    const html = renderToStaticMarkup(await Article({ params: Promise.resolve({ slug: "خبر" }) }))
    expect(html).not.toContain('class="single-excerpt"')
    expect(html.split(body)).toHaveLength(2)
    expect(html.indexOf('<h1')).toBeLessThan(html.indexOf('<figure'))
    expect(html.indexOf('<figure')).toBeLessThan(html.indexOf(body))
    expect(html).toContain('<figcaption dir="auto">تعليق الصورة</figcaption>')
  })
  test("page and metadata decode vinext slugs exactly once before the Ghost request", async () => {
    for (const slug of ["خبر", "%D8%AE", "100%", "percent%2Fslug"]) {
      let calls = 0
      runtime(url => {
        calls++
        expect(url.pathname).toBe(`/ghost/api/content/posts/slug/${encodeURIComponent(slug)}/`)
        return json({ posts: [article({ slug })] })
      })
      const params = Promise.resolve({ slug: encodeURIComponent(slug) })
      expect((await articleMetadata({ params })).alternates?.canonical).toBe(`/${encodeURIComponent(slug)}/`)
      expect(renderToStaticMarkup(await Article({ params }))).toContain("خبر صحي")
      expect(calls).toBe(2)
    }
    runtime(() => { throw new Error("must not fetch") })
    for (const slug of ["%ZZ", "%E0%A4%A", "a%2Fb"]) {
      for (const read of [Article, articleMetadata]) {
        await expect(read({ params: Promise.resolve({ slug }) })).rejects.toThrow("NEXT_HTTP_ERROR_FALLBACK;404")
      }
    }
  })
  test("news uses saved thumbnails only and 200 body characters with escaped plaintext", async () => {
    const body = "<خبر> & ".repeat(40)
    runtime(url => {
      expect(url.searchParams.get("formats")).toBe("plaintext")
      expect(url.searchParams.get("fields")).toContain(",plaintext")
      expect(url.searchParams.get("fields")).not.toContain("meta_title")
      return json(page([article({ plaintext: body, custom_excerpt: "Do not use custom excerpt" }), article({ id: "b", slug: "other", feature_image: null, plaintext: "ثان" })]))
    })
    const html = renderToStaticMarkup(await News({ params: Promise.resolve({}) }))
    expect(html).toContain('class="post-feed news-feed"')
    expect(html.match(/class="news-thumbnail"/g)).toHaveLength(1)
    expect(html).toContain('loading="lazy" decoding="async"')
    expect(html).toContain(body.slice(0, 200).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;") + "...</p>")
    expect(html).not.toMatch(/Do not use custom excerpt|feed-calendar|feed-icon/)
  })
})

describe("bounded uncached reads", () => {
  test("requires explicit configured origins and opt-in local HTTP", async () => {
    let calls = 0
    const fetcher = transport(() => { calls++; return json({}) })
    for (const origin of ["", "http://origin.example", "https://user:pass@origin.example", "https://origin.example/path", "https://origin.example?x=1", "https://origin.example/#hash", "https://seharadar.com", "https://seharadar.com:8443"]) {
      await expect(readGhost("", {}, { ...config, GHOST_CONTENT_API_ORIGIN: origin }, fetcher)).rejects.toBeInstanceOf(NewsUnavailableError)
    }
    await expect(readGhost("", {}, { ...config, GHOST_CONTENT_API_KEY: "" }, fetcher)).rejects.toBeInstanceOf(NewsUnavailableError)
    await expect(readGhost("", {}, { ...config, GHOST_CONTENT_API_ORIGIN: "http://localhost:19080" }, fetcher)).rejects.toBeInstanceOf(NewsUnavailableError)
    await expect(readGhost("", {}, { ...config, GHOST_CONTENT_API_ORIGIN: "http://evil.example", GHOST_ALLOW_LOCAL_ORIGIN: "true" }, fetcher)).rejects.toBeInstanceOf(NewsUnavailableError)
    expect(calls).toBe(0)
    for (const host of ["localhost:19080", "127.0.0.1:19080", "[::1]:19080", "ghost:2368", "host.docker.internal:19080"]) {
      await readGhost("", {}, { ...config, GHOST_CONTENT_API_ORIGIN: `http://${host}`, GHOST_ALLOW_LOCAL_ORIGIN: "true" }, fetcher)
    }
    expect(calls).toBe(5)
  })
  test("rejects redirects, upstream errors, wrong MIME, malformed JSON and invalid UTF-8", async () => {
    for (const response of [new Response(null, { status: 301, headers: { location: "https://evil.example/" } }), new Response(null, { status: 500 }), new Response("{}", { headers: { "content-type": "text/html" } }), new Response("broken", { headers: { "content-type": "application/json" } }), new Response(new Uint8Array([255]), { headers: { "content-type": "application/json" } })]) {
      await expect(readGhost("", {}, config, transport((_, init) => {
        expect(init?.redirect).toBe("manual")
        expect(init?.cache).toBe("no-store")
        return response
      }))).rejects.toBeInstanceOf(NewsUnavailableError)
    }
  })
  test("only article 404 means missing; no key or upstream details escape errors", async () => {
    expect(await readGhost("slug/missing/", {}, config, transport(() => new Response(null, { status: 404 })))).toBeNull()
    await expect(readGhost("", {}, config, transport(() => new Response(null, { status: 404 })))).rejects.toBeInstanceOf(NewsUnavailableError)
    try {
      await readGhost("", {}, config, transport(url => { throw new Error(String(url)) }))
      throw new Error("should fail")
    } catch (error) {
      expect(error).toBeInstanceOf(NewsUnavailableError)
      expect(String(error)).not.toContain(config.GHOST_CONTENT_API_KEY)
      expect(String(error)).not.toContain("origin.example")
      expect((error as Error).cause).toBeUndefined()
    }
  })
  test("bounds declared and streamed bytes and cancels rejected bodies", async () => {
    for (const declared of [null, "1", "2097153"]) {
      let cancelled = false
      const stream = new ReadableStream<Uint8Array>({ pull(c) { c.enqueue(new Uint8Array(1024 * 1024)) }, cancel() { cancelled = true } })
      await expect(readGhost("", {}, config, transport(() => new Response(stream, { headers: { "content-type": "application/json", ...(declared ? { "content-length": declared } : {}) } })))).rejects.toBeInstanceOf(NewsUnavailableError)
      expect(cancelled).toBe(true)
    }
  })
  test("accepts a valid response exactly at the 2 MiB limit", async () => {
    const body = `"${"a".repeat(2 * 1024 * 1024 - 2)}"`
    const result = await readGhost("", {}, config, transport(() => new Response(body, { headers: { "content-type": "application/json", "content-length": String(body.length) } })))
    expect(typeof result).toBe("string")
    expect((result as string).length).toBe(body.length - 2)
  })
  test("deadline covers stalled fetch and stalled streamed body, even without abort support", async () => {
    let signal: AbortSignal | null | undefined
    await expect(readGhost("", {}, config, transport((_, init) => { signal = init?.signal; return new Promise(() => {}) }), 20)).rejects.toBeInstanceOf(NewsUnavailableError)
    expect(signal?.aborted).toBe(true)
    let cancelled = false
    const started = performance.now()
    const stream = new ReadableStream<Uint8Array>({ start(c) { c.enqueue(new TextEncoder().encode('{"posts":')) }, cancel() { cancelled = true } })
    await expect(readGhost("", {}, config, transport(() => new Response(stream, { headers: { "content-type": "application/json" } })), 20)).rejects.toBeInstanceOf(NewsUnavailableError)
    expect(performance.now() - started).toBeLessThan(500)
    expect(cancelled).toBe(true)
  })
})

describe("reader interface and freshness", () => {
  test("queries news/weekly separately with 10-item deterministic pagination", async () => {
    const calls: URL[] = []
    runtime(url => {
      calls.push(url)
      const weekly = url.searchParams.get("filter")?.endsWith("+tag:weekly-newsletter")
      return json(page([article({ tags: weekly ? [{ name: "النشرة", slug: "weekly-newsletter" }] : [] })]))
    })
    await getNews(1); await getWeekly(1)
    expect(calls.map(u => u.searchParams.get("filter"))).toEqual(["visibility:public+tag:-weekly-newsletter", "visibility:public+tag:weekly-newsletter"])
    for (const url of calls) {
      expect(url.pathname).toBe("/ghost/api/content/posts/")
      expect(url.searchParams.get("limit")).toBe("10")
      expect(url.searchParams.get("order")).toBe("published_at desc,id desc")
      expect(url.searchParams.get("include")).toBe("tags,authors")
    }
  })
  test("latest weekly reads full content and distinguishes empty from outage", async () => {
    runtime(url => {
      expect(url.searchParams.get("limit")).toBe("1")
      expect(url.searchParams.get("formats")).toBe("html")
      return json(page([article({ tags: [{ name: "النشرة", slug: "weekly-newsletter" }] })], { limit: 1 }))
    })
    expect((await getLatestWeekly())?.html).toContain("العربية")
    runtime(() => json(page([], { limit: 1, total: 0, pages: 0 })))
    expect(await getLatestWeekly()).toBeNull()
    runtime(() => new Response(null, { status: 503 }))
    await expect(getLatestWeekly()).rejects.toBeInstanceOf(NewsUnavailableError)
  })
  test("new reads reflect edits, unpublish/delete and recovery without retained content", async () => {
    let calls = 0
    runtime((url, init) => {
      expect(init?.cache).toBe("no-store")
      expect(url.pathname).toBe(`/ghost/api/content/posts/slug/${encodeURIComponent("خبر")}/`)
      expect(url.searchParams.get("filter")).toBe("visibility:public")
      calls++
      if (calls === 3 || calls === 4) return new Response(null, { status: 404 })
      if (calls === 5) return new Response(null, { status: 503 })
      return json({ posts: [article({ title: `revision ${calls}` })] })
    })
    expect((await getNewsArticle("خبر"))?.title).toBe("revision 1")
    expect((await getNewsArticle("خبر"))?.title).toBe("revision 2")
    expect(await getNewsArticle("خبر")).toBeNull()
    expect(await getNewsArticle("خبر")).toBeNull()
    await expect(getNewsArticle("خبر")).rejects.toBeInstanceOf(NewsUnavailableError)
    expect((await getNewsArticle("خبر"))?.title).toBe("revision 6")
    expect(calls).toBe(6)
  })
  test("invalid routes do not fetch; invalid slug response is unavailable", async () => {
    runtime(() => { throw new Error("must not fetch") })
    for (const slug of ["", "..", ".", "a/b", "a?b", "a#b", "a\\b", "a\u0000b", "a".repeat(201)]) expect(await getNewsArticle(slug)).toBeNull()
    for (const page of [0, -1, 1.5, 1001, Infinity]) await expect(getNews(page)).rejects.toBeInstanceOf(NewsUnavailableError)
    for (const posts of [[], [article({ slug: "other" })], [article(), article()], [article({ html: null })], [article({ status: "draft" })]]) {
      runtime(() => json({ posts }))
      await expect(getNewsArticle("خبر")).rejects.toBeInstanceOf(NewsUnavailableError)
    }
  })
})

describe("request-scoped preflight", () => {
  const request = (path: string) => new Request(`https://seharadar.com${path}`)
  test("preflight, metadata and concurrent page reads share one transport per public route", async () => {
    for (const path of ["/news/", "/news/page/2/", "/tag/weekly-newsletter/", "/tag/weekly-newsletter/page/2/", "/weekly-newsletter/", `/${encodeURIComponent("خبر")}/`]) {
      let calls = 0
      runtime(async url => {
        calls++
        await Bun.sleep(1)
        if (url.pathname.includes("/slug/")) return json({ posts: [article()] })
        const number = Number(url.searchParams.get("page"))
        const limit = Number(url.searchParams.get("limit"))
        const weekly = !url.searchParams.get("filter")?.includes("-weekly-newsletter")
        return json(page([article({ tags: weekly ? [{ name: "النشرة", slug: "weekly-newsletter" }] : [] })], {
          page: number, limit, total: number === 2 ? 11 : 1, pages: number === 2 ? 2 : 1, prev: number === 2 ? 1 : null,
        }))
      })
      await withGhostRequestScope(async () => {
        expect(await Promise.all([preflightReader(request(path)), preflightReader(request(path))])).toEqual([undefined, undefined])
        const read = path.startsWith("/news/") ? () => getNews(path.includes("/2/") ? 2 : 1)
          : path.startsWith("/tag/") ? () => getWeekly(path.includes("/2/") ? 2 : 1)
          : path === "/weekly-newsletter/" ? getLatestWeekly : () => getNewsArticle("خبر")
        await Promise.all([read(), read()])
        expect(calls).toBe(1)
      })
    }
  })
  test("overlapping requests, failures and misses never retain data between scopes", async () => {
    let calls = 0
    runtime(async () => {
      const revision = ++calls
      await Bun.sleep(1)
      return json({ posts: [article({ title: `revision ${revision}` })] })
    })
    const read = () => withGhostRequestScope(async () => {
      const [first, second] = await Promise.all([getNewsArticle("خبر"), getNewsArticle("خبر")])
      expect(first).toEqual(second)
      return first?.title
    })
    expect(await Promise.all([read(), read()])).toEqual(["revision 1", "revision 2"])
    expect(await read()).toBe("revision 3")
    runtime(() => { calls++; return new Response(null, { status: 503 }) })
    await withGhostRequestScope(async () => {
      const results = await Promise.allSettled([getNewsArticle("خبر"), getNewsArticle("خبر")])
      expect(results.map(r => r.status)).toEqual(["rejected", "rejected"])
      await expect(getNewsArticle("خبر")).rejects.toBeInstanceOf(NewsUnavailableError)
    })
    expect(calls).toBe(4)
    runtime(() => { calls++; return new Response(null, { status: 404 }) })
    await withGhostRequestScope(async () => {
      expect(await preflightReader(request(`/${encodeURIComponent("خبر")}/`))).toBe(404)
      expect(await getNewsArticle("خبر")).toBeNull()
    })
    expect(calls).toBe(5)
    runtime(() => { calls++; return json({ posts: [article({ title: "recovered" })] }) })
    expect(await read()).toBe("recovered")
    expect(calls).toBe(6)
  })
  test("invalid pagination returns 404 without fetching", async () => {
    let calls = 0
    runtime(() => { calls++; throw new Error("must not fetch") })
    for (const base of ["/news", "/tag/weekly-newsletter"]) {
      for (const value of ["0", "01", "-1", "1.5", "1001", "10000", "nope"]) {
        expect(await preflightReader(request(`${base}/page/${value}/`))).toBe(404)
      }
    }
    expect(calls).toBe(0)
  })
  test("empty news/latest stay valid; empty archive and out-of-range listings return 404", async () => {
    for (const pages of [0, 1]) {
      runtime(url => json(page([], { pages, limit: Number(url.searchParams.get("limit")), page: Number(url.searchParams.get("page")), prev: url.searchParams.get("page") === "2" ? 1 : null })))
      for (const path of ["/news/", "/news/page/1/", "/weekly-newsletter/"]) {
        expect(await preflightReader(request(path))).toBeUndefined()
      }
      for (const path of ["/tag/weekly-newsletter/", "/tag/weekly-newsletter/page/1/", "/news/page/2/", "/tag/weekly-newsletter/page/2/"]) {
        expect(await preflightReader(request(path))).toBe(404)
      }
    }
    runtime(() => json(page([], { page: 4, total: 21, pages: 3, prev: 3 })))
    for (const path of ["/news/page/4/", "/tag/weekly-newsletter/page/4/"]) {
      expect(await preflightReader(request(path))).toBe(404)
    }
  })
  test("unrecognized and reserved paths do not prefetch", async () => {
    let calls = 0
    runtime(() => { calls++; throw new Error("must not fetch") })
    for (const path of ["/", "/weekly-newsletter/page/2/", "/other/deep/", "/ghost/", "/admin/", "/api/", "/health/", "/changedetection/", "/assets/", "/public/", "/reader/", "/_next/", "/vinext/", "/rss/", "/sitemap.xml/", "/llms.txt/", "/robots.txt/", "/favicon.ico/", "/p/", "/r/", "/members/", "/email/", "/unsubscribe/", "/search/", "/tag/", "/%ZZ/", "/a%2Fb/"]) {
      expect(await withGhostRequestScope(() => preflightReader(request(path)))).toBe(path === "/%ZZ/" ? 404 : undefined)
    }
    await preflightReader(new Request("https://seharadar.com/news/", { method: "POST" }))
    expect(calls).toBe(0)
  })
  test("preflight outage and malformed data become recoverable 503 before rendering; next request recovers", async () => {
    let renders = 0
    const env = { ASSETS: { fetch: async () => new Response(null, { status: 404 }) } }
    const run = () => withGhostRequestScope(() => handleRequest(request("/news/"), env, async req => {
      await preflightReader(req)
      renders++
      const data = await getNews(1)
      return new Response(data.posts.length ? "news" : "empty")
    }))
    for (const response of [() => new Response(null, { status: 503 }), () => json({}), () => new Response(null, { status: 404 })]) {
      runtime(response)
      const result = await run()
      expect(result.status).toBe(503)
      expect(result.headers.get("Retry-After")).toBe("30")
      expect(result.headers.get("Cache-Control")).toContain("no-store")
      expect(await result.text()).toContain("إعادة المحاولة")
      expect(renders).toBe(0)
    }
    let calls = 0
    runtime(() => { calls++; return json(page()) })
    expect((await run()).status).toBe(200)
    expect(calls).toBe(1)
    expect(renders).toBe(1)
    runtime(() => json(page([], { total: 0, pages: 0 })))
    expect(await (await run()).text()).toBe("empty")
  })
  test("worker normalizes only missing 200s, preserving streamed RSC/native HTML and one read per render", async () => {
    let render: (request: Request) => Promise<Response>
    mock.module("vinext/server/fetch-handler", () => ({ default: { fetch: (request: Request) => render(request) } }))
    const { default: worker } = await import("../worker/index")
    const env = { ASSETS: { fetch: async () => new Response(null, { status: 404 }) } } as unknown as Cloudflare.Env
    const ctx = {} as ExecutionContext
    for (const [path, missing, expected, reads] of [
      ["/خبر/", true, 404, 1], ["/خبر/", false, 200, 1],
      ["/خبر.rsc", true, 404, 1], ["/خبر.rsc", false, 200, 1],
      ["/news/", true, 200, 1], ["/weekly-newsletter/", true, 200, 1],
      ["/news.rsc", true, 200, 1], ["/weekly-newsletter.rsc", true, 200, 1],
      ["/tag/weekly-newsletter/", true, 404, 1], ["/tag/weekly-newsletter/", false, 200, 1],
      ["/news/page/2/", true, 404, 1], ["/news/page/2/", false, 200, 1],
      ["/tag/weekly-newsletter/page/2/", true, 404, 1], ["/tag/weekly-newsletter/page/2/", false, 200, 1],
      ["/news/page/01/", true, 404, 0], ["/tag/weekly-newsletter/page/1001/", true, 404, 0],
    ] as const) {
      for (const native404 of [false, true]) {
        let calls = 0; let renders = 0
        runtime(url => {
          calls++
          if (url.pathname.includes("/slug/")) return missing ? new Response(null, { status: 404 }) : json({ posts: [article()] })
          const number = Number(url.searchParams.get("page"))
          const limit = Number(url.searchParams.get("limit"))
          const weekly = !url.searchParams.get("filter")?.includes("-weekly-newsletter")
          return json(page(missing ? [] : [article({ tags: weekly ? [{ name: "النشرة", slug: "weekly-newsletter" }] : [] })], {
            page: number, limit, total: missing ? 0 : number === 2 ? 11 : 1, pages: missing ? 0 : number,
            prev: number === 2 ? 1 : null,
          }))
        })
        let controller!: ReadableStreamDefaultController<Uint8Array<ArrayBuffer>>
        const body = new ReadableStream<Uint8Array<ArrayBuffer>>({ start(c) { controller = c } })
        render = async req => {
          renders++
          expect(calls).toBe(reads)
          if (reads) await preflightReader(req)
          return new Response(body, { status: native404 ? 404 : 200, headers: {
            "Content-Type": native404 ? "text/html" : "text/x-component", Vary: "RSC, Accept", "X-Renderer": "preserved",
          } })
        }
        const response = await worker.fetch(new Request(`https://seharadar.com${path}?_rsc=navigation`, { headers: { RSC: "1" } }), env, ctx)
        expect(response.status).toBe(native404 ? 404 : expected)
        expect(response.body).toBe(body)
        expect(body.locked).toBe(false)
        expect(response.headers.get("Content-Type")).toBe(native404 ? "text/html" : "text/x-component")
        expect(response.headers.get("Vary")).toBe("RSC, Accept")
        expect(response.headers.get("X-Renderer")).toBe("preserved")
        controller.enqueue(new TextEncoder().encode("native renderer payload")); controller.close()
        expect(await response.text()).toBe("native renderer payload")
        expect(calls).toBe(reads)
        expect(renders).toBe(1)
      }
    }
    let renders = 0
    render = async () => { renders++; return new Response("must not render") }
    runtime(() => new Response(null, { status: 503 }))
    expect((await worker.fetch(request("/خبر/"), env, ctx)).status).toBe(503)
    expect(renders).toBe(0)
  })
})
