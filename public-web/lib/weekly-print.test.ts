import { afterEach, expect, test } from "bun:test"
import { readFileSync } from "node:fs"
import { runInNewContext } from "node:vm"
import { renderToStaticMarkup } from "react-dom/server"
import Article from "../app/[slug]/page"
import LatestWeekly from "../app/weekly-newsletter/page"
import { getWeeklyPrintDownload, parseNewsPage } from "./ghost"

const id = "0123456789abcdef01234567"
const path = `/api/public/weekly/${id}/print`
const label = "تحميل النسخة المطبوعة"
const origin = "https://origin.seharadar.com"
const originalFetch = globalThis.fetch
const originalEnv = { ...process.env }
afterEach(() => {
  globalThis.fetch = originalFetch
  for (const key of Object.keys(process.env)) if (!(key in originalEnv)) delete process.env[key]
  Object.assign(process.env, originalEnv)
})
const saved = { id, slug: "weekly-42", title: "النشرة الأسبوعية", html: "<p>افتتاحية النشرة</p>", visibility: "public", published_at: "2026-10-21T10:00:00Z", updated_at: "2026-10-21T11:00:00Z", tags: [{ name: "النشرة", slug: "weekly-newsletter" }], authors: [] }
const page = (posts: unknown[]) => ({ posts, meta: { pagination: { page: 1, pages: 1, total: posts.length, limit: 1, next: null, prev: null } } })
const json = (data: unknown) => Response.json(data)
function runtime(availability: () => Response | Promise<Response>, weekly = true) {
  process.env.GHOST_CONTENT_API_ORIGIN = origin
  process.env.GHOST_CONTENT_API_KEY = "server-only-key"
  const post = { ...saved, tags: weekly ? saved.tags : [] }
  globalThis.fetch = (async (input, init) => {
    const url = new URL(String(input))
    if (url.pathname.startsWith("/ghost/")) {
      expect(url.searchParams.get("filter")).toBe(url.pathname.includes("/slug/") ? "visibility:public" : "visibility:public+tag:weekly-newsletter")
      return json(url.pathname.includes("/slug/") ? { posts: [post] } : page([post]))
    }
    expect(url.href).toBe(`${origin}${path}`)
    expect(init?.cache).toBe("no-store")
    expect(init?.redirect).toBe("manual")
    const headers = new Headers(init?.headers)
    expect(headers.get("Accept")).toBe("application/json")
    expect(headers.has("Authorization")).toBe(false)
    expect(headers.has("Cookie")).toBe(false)
    expect(url.search).toBe("")
    return availability()
  }) as typeof fetch
}

test("both views place the available PDF after the MMWR paragraph without changing surrounding content", async () => {
  const original = saved.html
  const numbering = '<p><strong>الأسبوع الوبائي 42 لعام 2026</strong> · 11 – 17 أكتوبر<br /><small>ترقيم MMWR المعتمد لدى مراكز CDC</small></p>'
  saved.html = `<p>شرح ترقيم MMWR</p>${numbering}<p>افتتاحية <strong>النشرة</strong></p>`
  try {
    runtime(() => json({ available: true, download_url: `${path}.pdf` }))
    for (const html of await bothViews()) {
      const link = `<p dir="rtl"><a href="${path}.pdf">${label}</a></p>`
      expect(html).toContain(`${numbering}${link}<p>افتتاحية <strong>النشرة</strong></p>`)
      expect(html).toContain(`<p>شرح ترقيم MMWR</p>${numbering}`)
      expect(html.split(label)).toHaveLength(2)
    }
    runtime(() => new Response(null, { status: 404 }))
    for (const html of await bothViews()) {
      expect(html).toContain(saved.html)
      expect(html).not.toContain(label)
    }
  } finally { saved.html = original }
})
async function bothViews() {
  return [renderToStaticMarkup(await Article({ params: Promise.resolve({ slug: saved.slug }) })), renderToStaticMarkup(await LatestWeekly())]
}

test("both reader views append the eligible native download outside unchanged digital content", async () => {
  let calls = 0
  runtime(() => { calls++; return json({ available: true, download_url: `${path}.pdf` }) })
  for (const html of await bothViews()) {
    expect(html).toContain(`<a href="${path}.pdf">${label}</a>`)
    expect(html.indexOf(label)).toBeGreaterThan(html.indexOf(saved.html) + saved.html.length)
    expect(html.split(saved.html)).toHaveLength(2)
    expect(html).not.toMatch(/server-only-key|origin\.seharadar|Classic|Physical Weekly/)
  }
  expect(calls).toBe(2)
})

test("404, 503, transport errors and invalid availability never create a reader link or block either view", async () => {
  for (const availability of [
    () => new Response(null, { status: 404 }), () => new Response(null, { status: 503 }),
    () => { throw Error("offline") }, () => new Response("invalid", { headers: { "Content-Type": "application/json" } }),
    () => new Response(null, { status: 302, headers: { Location: "https://other.example" } }),
    ...[null, {}, { available: false, download_url: `${path}.pdf` }, { available: "true", download_url: `${path}.pdf` },
      { available: true, download_url: `${path}.pdf?token=secret` }, { available: true, download_url: `${origin}${path}.pdf` },
      { available: true, download_url: path.replace(id, "fedcba987654321001234567") + ".pdf" }].map(data => () => json(data)),
  ]) {
    runtime(availability)
    for (const html of await bothViews()) {
      expect(html).toContain(saved.html)
      expect(html).not.toContain(label)
      expect(html).not.toContain(`${path}.pdf`)
    }
  }
})

test("ordinary articles and missing latest issues never request availability", async () => {
  let availabilityCalls = 0
  runtime(() => { availabilityCalls++; throw Error("must not fetch availability") }, false)
  expect(renderToStaticMarkup(await Article({ params: Promise.resolve({ slug: saved.slug }) }))).not.toContain(label)
  const post = parseNewsPage(page([saved]), 1, 1, true, true).posts[0]
  expect(await getWeeklyPrintDownload({ ...post, id: "../invalid" })).toBeNull()
  expect(availabilityCalls).toBe(0)
  let reads = 0
  globalThis.fetch = (async (_input: RequestInfo | URL, _init?: RequestInit) => {
    reads++
    return json({ posts: [], meta: { pagination: { page: 1, pages: 0, total: 0, limit: 1, next: null, prev: null } } })
  }) as typeof fetch
  expect(renderToStaticMarkup(await LatestWeekly())).not.toContain(label)
  expect(reads).toBe(1)
})

test("availability is re-read on every request without a Ghost key and rejects invalid origins", async () => {
  const post = parseNewsPage(page([saved]), 1, 1, true, true).posts[0]
  let calls = 0
  runtime(() => ++calls === 1 ? json({ available: true, download_url: `${path}.pdf` }) : new Response(null, { status: 404 }))
  process.env.GHOST_CONTENT_API_KEY = ""
  expect(await getWeeklyPrintDownload(post)).toBe(`${path}.pdf`)
  expect(await getWeeklyPrintDownload(post)).toBeNull()
  expect(calls).toBe(2)
  for (const value of ["https://seharadar.com", "https://user:password@origin.example", "https://origin.example/path", "http://origin.example"]) {
    Object.assign(process.env, { GHOST_CONTENT_API_ORIGIN: value })
    expect(await getWeeklyPrintDownload(post)).toBeNull()
  }
  expect(calls).toBe(2)
})

const deployment = (file: string) => readFileSync(new URL(`../../deployment/${file}`, import.meta.url), "utf8")
const script = deployment("weekly-print-download-v1.js")
async function originEnhancement(response: () => Response | Promise<Response>, issueId = id) {
  let calls = 0
  const link = { href: null as string | null, setAttribute(name: string, value: string) { expect(name).toBe("href"); this.href = value } }
  const container = { hidden: true, getAttribute: () => issueId, querySelector: () => link, closest: () => null }
  runInNewContext(script, { document: { querySelectorAll: () => [container] }, AbortSignal, fetch: async (url: string, init: RequestInit) => {
    calls++
    expect(url).toBe(path)
    expect(init.cache).toBe("no-store")
    expect(init.credentials).toBe("omit")
    expect(init.redirect).toBe("error")
    return response()
  } })
  await Bun.sleep(0)
  return { container, link, calls }
}

test("both origin templates contain a hidden, issue-bound native link outside content with the weekly-only individual guard", () => {
  for (const file of ["weekly-index.hbs", "weekly-post.hbs"]) {
    const template = deployment(file)
    const postId = file === "weekly-index.hbs" ? "{{id}}" : "{{../id}}"
    expect(template).toContain(`<p data-weekly-print-id="${postId}" hidden><a>${label}</a></p>`)
    expect(template).toContain('<script src="{{asset "js/weekly-print-download-v1.js"}}" defer></script>')
    expect(template.indexOf("data-weekly-print-id")).toBeGreaterThan(template.indexOf(file === "weekly-index.hbs" ? "{{content}}" : '{{> "content" width="wide"}}'))
    expect(template).not.toMatch(/href=|Classic|Physical Weekly/)
  }
  expect(deployment("weekly-post.hbs")).toMatch(/{{#foreach tags}}\s*{{#match slug "weekly-newsletter"}}[\s\S]*data-weekly-print-id[\s\S]*<script[\s\S]*{{\/match}}\s*{{\/foreach}}/)
})

test("origin progressive enhancement reveals only a backend-confirmed matching download; failures remain hidden", async () => {
  const ready = await originEnhancement(() => json({ available: true, download_url: `${path}.pdf` }))
  expect(ready.container.hidden).toBe(false)
  expect(ready.link.href).toBe(`${path}.pdf`)
  for (const response of [
    () => new Response(null, { status: 404 }), () => new Response(null, { status: 503 }), () => { throw Error("offline") },
    () => new Response("invalid"), () => new Response(JSON.stringify({ available: true, download_url: `${path}.pdf` }), { headers: { "Content-Type": "text/html" } }),
    ...[null, {}, { available: false, download_url: `${path}.pdf` }, { available: true, download_url: `https://evil.example${path}.pdf` },
      { available: true, download_url: `${path}.pdf?token=x` }, { available: true, download_url: "javascript:alert(1)" },
      { available: true, download_url: path.replace(id, "fedcba987654321001234567") + ".pdf" }].map(data => () => json(data)),
  ]) {
    const result = await originEnhancement(response)
    expect(result.container.hidden).toBe(true)
    expect(result.link.href).toBeNull()
  }
  expect((await originEnhancement(() => { throw Error("must not fetch") }, "invalid")).calls).toBe(0)
})

test("origin installer writes versioned JS and both template references idempotently", () => {
  const theme = "/var/lib/ghost/content/themes/epinews"
  const files = new Map<string, string | Buffer>([
    [theme, ""], [`${theme}/default.hbs`, "<body>{{navigation}}{{ghost_head}}</body>"],
    [`${theme}/partials/content.hbs`, "{{content}}"],
    ["/var/lib/ghost/current/core/server/web/parent/app.js", "  parentApp.use(mw.ghostLocals);"],
    ...["index.hbs", "post.hbs", "news.hbs", "navigation-v1.hbs", "citation-date-v1.hbs", "print-download-v1.js"].map(file => [`/opt/weekly-${file}`, deployment(`weekly-${file}`)] as [string, string]),
  ])
  const fakeFs = {
    existsSync: (file: string) => files.has(file),
    readFileSync: (file: string, encoding?: string) => { if (!files.has(file)) throw Error(`missing fixture ${file}`); return encoding ? String(files.get(file)) : Buffer.from(files.get(file)!) },
    writeFileSync: (file: string, data: string | Buffer) => { files.set(file, data) }, mkdirSync: () => {},
    copyFileSync: (from: string, to: string) => { files.set(to, files.get(from)!) }, rmSync: (file: string) => files.delete(file),
  }
  const install = () => runInNewContext(deployment("install-weekly-access-v1.cjs"), { require: (name: string) => name === "node:fs" ? fakeFs : name.endsWith("js-yaml") ? { load: JSON.parse, dump: JSON.stringify } : require(name) })
  install()
  const asset = [...files.keys()].find(file => /\/assets\/js\/weekly-print-download-v1\.[a-f0-9]{12}\.js$/.test(file))!
  expect(asset).toBeDefined()
  expect(String(files.get(asset))).toBe(script)
  for (const file of ["index.hbs", "post.hbs"]) expect(String(files.get(`${theme}/${file}`))).toContain(asset.split("/").at(-1)!)
  const first = [...files.entries()].map(([file, value]) => [file, String(value)])
  install()
  expect([...files.entries()].map(([file, value]) => [file, String(value)])).toEqual(first)
})
