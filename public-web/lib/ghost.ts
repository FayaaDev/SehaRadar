import sanitizeHtml from "sanitize-html"
import { AsyncLocalStorage } from "node:async_hooks"
import { readerPath } from "./paths"
import type { Metadata } from "next"

const ghostRequests = new AsyncLocalStorage<Map<string, Promise<unknown | null>>>()
export function withGhostRequestScope<T>(callback: () => T): T {
  return ghostRequests.run(new Map(), callback)
}

export type NewsPost = {
  id: string; slug: string; title: string; excerpt: string; html: string; plaintext: string
  feature_image: string | null; feature_image_alt: string | null
  feature_image_caption: string | null
  canonical_url: string | null; meta_title: string | null; meta_description: string | null
  og_title: string | null; og_description: string | null; og_image: string | null
  twitter_title: string | null; twitter_description: string | null; twitter_image: string | null
  published_at: string; updated_at: string
  tags: { name: string; slug: string }[]; authors: { name: string }[]
}
export type NewsPage = {
  posts: NewsPost[]
  pagination: { page: number; pages: number; total: number; next: number | null; prev: number | null }
}
export class NewsUnavailableError extends Error {
  constructor() { super("News is temporarily unavailable"); this.name = "NewsUnavailableError" }
}

type GhostSettings = {
  GHOST_CONTENT_API_ORIGIN?: string
  GHOST_CONTENT_API_KEY?: string
  GHOST_ALLOW_LOCAL_ORIGIN?: string
}
// The pinned Edition package has config.posts_per_page = 10; neither installer overrides it.
const PAGE_SIZE = 10
const PUBLIC_ORIGIN = "https://seharadar.com"
const MAX_BYTES = 2 * 1024 * 1024
const record = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v)
const integer = (v: unknown): v is number => Number.isSafeInteger(v) && Number(v) >= 0
const validPage = (v: number) => Number.isSafeInteger(v) && v >= 1 && v <= 1000
const validSlug = (v: string) => typeof v === "string" && v.length > 0 && v.length <= 200 && v !== "." && v !== ".." && !/[/?#\\\s\u0000-\u001f\u007f]/u.test(v)
const date = (v: unknown): v is string => typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v) && Number.isFinite(Date.parse(v))
const text = (v: unknown) => typeof v === "string" ? v : ""

function publicUrl(value: string | undefined): string {
  if (!value?.trim()) return ""
  try {
    const url = new URL(value, PUBLIC_ORIGIN)
    return url.protocol === "https:" && !url.username && !url.password ? url.href : ""
  } catch { return "" }
}

function srcset(value = ""): string {
  const candidates = value.split(",").map(candidate => {
    const [src, descriptor, extra] = candidate.trim().split(/\s+/)
    const url = publicUrl(src)
    return url && !extra && (!descriptor || /^(?:[1-9]\d*w|(?:\d+\.)?\d+x)$/.test(descriptor)) ? `${url}${descriptor ? ` ${descriptor}` : ""}` : ""
  })
  return candidates.every(Boolean) ? candidates.join(", ") : ""
}

function articleHtml(html: string): string {
  return sanitizeHtml(html, {
    allowedTags: [...sanitizeHtml.defaults.allowedTags, "img", "figure", "figcaption", "picture", "source", "video", "audio", "iframe"],
    allowedAttributes: {
      "*": ["id", "class", "lang", "dir"],
      a: ["href", "title", "rel"], img: ["src", "srcset", "sizes", "alt", "width", "height", "loading"],
      source: ["src", "srcset", "sizes", "type", "media"],
      video: ["src", "poster", "controls", "width", "height"], audio: ["src", "controls"],
      iframe: ["src", "title", "width", "height", "loading", "sandbox", "allowfullscreen"],
      th: ["colspan", "rowspan", "scope"], td: ["colspan", "rowspan"],
    },
    allowedSchemes: ["https", "mailto"], allowProtocolRelative: false,
    transformTags: {
      a: (tagName, a) => ({ tagName, attribs: { ...a, href: /^(#|mailto:)/i.test(a.href || "") ? a.href : publicUrl(a.href), rel: "noopener noreferrer" } }),
      img: (tagName, a) => ({ tagName, attribs: { ...a, src: publicUrl(a.src), srcset: srcset(a.srcset), loading: "lazy" } }),
      source: (tagName, a) => ({ tagName, attribs: { ...a, src: publicUrl(a.src), srcset: srcset(a.srcset) } }),
      video: (tagName, a) => ({ tagName, attribs: { ...a, src: publicUrl(a.src), poster: publicUrl(a.poster), controls: "" } }),
      audio: (tagName, a) => ({ tagName, attribs: { ...a, src: publicUrl(a.src), controls: "" } }),
      iframe: (tagName, a) => {
        const src = publicUrl(a.src)
        const url = src ? new URL(src) : null
        const trusted = url && ((["www.youtube.com", "www.youtube-nocookie.com"].includes(url.hostname) && url.pathname.startsWith("/embed/")) || (url.hostname === "player.vimeo.com" && url.pathname.startsWith("/video/")))
        return { tagName, attribs: { src: trusted ? src : "", title: a.title || "Embedded media", width: a.width, height: a.height, loading: "lazy", sandbox: "allow-scripts allow-same-origin allow-presentation", allowfullscreen: "" } }
      },
    },
    exclusiveFilter: frame => frame.tag === "iframe" && !frame.attribs.src,
  })
}

function post(value: unknown, full = false): NewsPost {
  if (!record(value) || typeof value.id !== "string" || !value.id || !validSlug(text(value.slug)) ||
    typeof value.title !== "string" || !value.title.trim() || !date(value.published_at) || !date(value.updated_at) ||
    value.visibility !== "public" || (value.status !== undefined && value.status !== "published") ||
    (full && typeof value.html !== "string") || (value.html != null && typeof value.html !== "string") ||
    !Array.isArray(value.tags) || !Array.isArray(value.authors) ||
    value.tags.some(t => !record(t) || typeof t.name !== "string" || typeof t.slug !== "string") ||
    value.authors.some(a => !record(a) || typeof a.name !== "string") ||
    ["excerpt", "custom_excerpt", "plaintext", "feature_image", "feature_image_alt", "feature_image_caption", "canonical_url", "meta_title", "meta_description", "og_title", "og_description", "og_image", "twitter_title", "twitter_description", "twitter_image"].some(k => value[k] != null && typeof value[k] !== "string")) throw new NewsUnavailableError()
  return {
    id: value.id, slug: text(value.slug), title: value.title,
    excerpt: sanitizeHtml(text(value.custom_excerpt) || text(value.excerpt), { allowedTags: [], allowedAttributes: {} }),
    html: articleHtml(text(value.html)),
    plaintext: text(value.plaintext),
    feature_image: publicUrl(text(value.feature_image)) || null, feature_image_alt: text(value.feature_image_alt) || null,
    feature_image_caption: articleHtml(text(value.feature_image_caption)) || null,
    canonical_url: publicUrl(text(value.canonical_url)) || null,
    meta_title: text(value.meta_title).trim() || null, meta_description: text(value.meta_description).trim() || null,
    og_title: text(value.og_title).trim() || null, og_description: text(value.og_description).trim() || null,
    og_image: publicUrl(text(value.og_image)) || null,
    twitter_title: text(value.twitter_title).trim() || null, twitter_description: text(value.twitter_description).trim() || null,
    twitter_image: publicUrl(text(value.twitter_image)) || null,
    published_at: value.published_at, updated_at: value.updated_at,
    tags: value.tags.filter(t => t.visibility !== "internal" && !t.name.startsWith("#")).map(t => ({ name: t.name, slug: t.slug })),
    authors: value.authors.map(a => ({ name: a.name })),
  }
}

export function newsPostMetadata(post: NewsPost): Metadata {
  const canonical = post.canonical_url || `/${encodeURIComponent(post.slug)}/`
  const title = post.meta_title || post.title
  const description = post.meta_description || post.excerpt
  const ogImage = post.og_image || post.feature_image
  const twitterImage = post.twitter_image || post.feature_image
  const image = (url: string | null) => url ? [{ url, alt: post.feature_image_alt || post.title }] : []
  return { title, description, alternates: { canonical },
    openGraph: { title: post.og_title || title, description: post.og_description || description, url: canonical, siteName: "رادار صحة", locale: "ar_SA", type: "article", publishedTime: post.published_at, modifiedTime: post.updated_at, authors: post.authors.map(author => author.name), images: image(ogImage) },
    twitter: { card: twitterImage ? "summary_large_image" : "summary", title: post.twitter_title || title, description: post.twitter_description || description, images: image(twitterImage) } }
}

export function parseNewsPage(data: unknown, page: number, limit = PAGE_SIZE, weekly?: boolean, full = false): NewsPage {
  if (!validPage(page) || !record(data) || !Array.isArray(data.posts) || !record(data.meta) || !record(data.meta.pagination)) throw new NewsUnavailableError()
  const p = data.meta.pagination
  const next = integer(p.pages) && page < p.pages ? page + 1 : null
  const prev = page > 1 ? page - 1 : null
  if (!integer(p.page) || p.page !== page || !integer(p.pages) || !integer(p.total) || p.limit !== limit ||
    (p.total > 0 ? p.pages !== Math.ceil(p.total / limit) : p.pages !== 0 && p.pages !== 1) ||
    p.next !== next || p.prev !== prev ||
    data.posts.length !== Math.max(0, Math.min(limit, p.total - (page - 1) * limit))) throw new NewsUnavailableError()
  const posts = data.posts.map(value => post(value, full))
  if (new Set(posts.map(p => p.id)).size !== posts.length || (weekly !== undefined && posts.some(p => p.tags.some(t => t.slug === "weekly-newsletter") !== weekly))) throw new NewsUnavailableError()
  return { posts, pagination: { page, pages: p.pages, total: p.total, next: next !== null && next <= 1000 ? next : null, prev } }
}

async function settings(): Promise<GhostSettings> {
  try { const { env } = await import("cloudflare:workers"); return env as GhostSettings } catch {
    return { GHOST_CONTENT_API_ORIGIN: process.env.GHOST_CONTENT_API_ORIGIN, GHOST_CONTENT_API_KEY: process.env.GHOST_CONTENT_API_KEY, GHOST_ALLOW_LOCAL_ORIGIN: process.env.GHOST_ALLOW_LOCAL_ORIGIN }
  }
}

// Retain transport promises only within the current request, including concurrent reads and failures.
export function readGhost(path: string, params: Record<string, string>, config: GhostSettings, fetcher: typeof fetch = fetch, timeoutMs = 8000): Promise<unknown | null> {
  const scope = ghostRequests.getStore()
  const key = JSON.stringify([path, Object.entries(params).sort(([a], [b]) => a.localeCompare(b)), config.GHOST_CONTENT_API_ORIGIN, config.GHOST_CONTENT_API_KEY, config.GHOST_ALLOW_LOCAL_ORIGIN, timeoutMs])
  if (scope?.has(key)) return scope.get(key)!
  const result = fetchGhost(path, params, config, fetcher, timeoutMs)
  scope?.set(key, result)
  return result
}

async function fetchGhost(path: string, params: Record<string, string>, config: GhostSettings, fetcher: typeof fetch, timeoutMs: number): Promise<unknown | null> {
  if (!config.GHOST_CONTENT_API_KEY?.trim()) throw new NewsUnavailableError()
  return fetchOriginJson(`/ghost/api/content/posts/${path}`, { ...params, key: config.GHOST_CONTENT_API_KEY }, config, fetcher, timeoutMs, { "Accept-Version": "v5.0", Accept: "application/json" }, !!path)
}

async function fetchOriginJson(path: string, params: Record<string, string>, config: GhostSettings, fetcher: typeof fetch, timeoutMs: number, headers: Record<string, string> = { Accept: "application/json" }, missingIsNull = false): Promise<unknown | null> {
  const controller = new AbortController()
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined
  let timer: ReturnType<typeof setTimeout> | undefined
  try {
    if (!config.GHOST_CONTENT_API_ORIGIN) throw new NewsUnavailableError()
    const origin = new URL(config.GHOST_CONTENT_API_ORIGIN)
    const local = ["localhost", "127.0.0.1", "[::1]", "host.docker.internal", "ghost", "ui"].includes(origin.hostname)
    if ((origin.protocol !== "https:" && !(origin.protocol === "http:" && config.GHOST_ALLOW_LOCAL_ORIGIN === "true" && local)) || origin.hostname === "seharadar.com" || origin.username || origin.password || origin.pathname !== "/" || origin.search || origin.hash) throw new NewsUnavailableError()
    const url = new URL(path, origin)
    url.search = new URLSearchParams(params).toString()
    const deadline = new Promise<never>((_, reject) => {
      timer = setTimeout(() => { controller.abort(); void reader?.cancel().catch(() => {}); reject(new NewsUnavailableError()) }, timeoutMs)
    })
    const work = async () => {
      const response = await fetcher(url, { headers, signal: controller.signal, redirect: "manual", cache: "no-store" })
      reader = response.body?.getReader()
      if (controller.signal.aborted) { void reader?.cancel().catch(() => {}); throw new NewsUnavailableError() }
      if (response.status === 404 && missingIsNull) return null
      if (!response.ok || !/^application\/json(?:\s*;|$)/i.test(response.headers.get("content-type") || "")) throw new NewsUnavailableError()
      const length = response.headers.get("content-length")
      if (length !== null && (!/^\d+$/.test(length) || Number(length) > MAX_BYTES)) throw new NewsUnavailableError()
      if (!reader) throw new NewsUnavailableError()
      const chunks: Uint8Array[] = []; let size = 0
      while (true) {
        const { done, value } = await reader.read()
        if (controller.signal.aborted) throw new NewsUnavailableError()
        if (done) break
        size += value.byteLength
        if (size > MAX_BYTES) throw new NewsUnavailableError()
        chunks.push(value)
      }
      const bytes = new Uint8Array(size); let offset = 0
      for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength }
      return JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(bytes)) as unknown
    }
    return await Promise.race([work(), deadline])
  } catch { throw new NewsUnavailableError() } finally {
    clearTimeout(timer)
    // Do not await cancellation: a hostile/failed stream may never settle it.
    void reader?.cancel().catch(() => {})
  }
}

export async function getWeeklyPrintDownload(post: NewsPost): Promise<string | null> {
  if (!post.tags.some(tag => tag.slug === "weekly-newsletter") || !/^[a-f0-9]{24}$/.test(post.id)) return null
  const path = `/api/public/weekly/${post.id}/print`
  try {
    const data = await fetchOriginJson(path, {}, await settings(), fetch, 1500, undefined, true)
    return record(data) && data.available === true && data.download_url === `${path}.pdf` ? data.download_url : null
  } catch { return null }
}

const params = (weekly?: boolean) => ({
  filter: `visibility:public${weekly === undefined ? "" : weekly ? "+tag:weekly-newsletter" : "+tag:-weekly-newsletter"}`,
  include: "tags,authors", order: "published_at desc,id desc",
})
async function listing(page: number, weekly: boolean): Promise<NewsPage> {
  if (!validPage(page)) throw new NewsUnavailableError()
  const data = await readGhost("", { ...params(weekly), page: String(page), limit: String(PAGE_SIZE), fields: `id,slug,title,excerpt,custom_excerpt,feature_image,feature_image_alt,published_at,updated_at,visibility${weekly ? "" : ",plaintext"}`, ...(weekly ? {} : { formats: "plaintext" }) }, await settings())
  return parseNewsPage(data, page, PAGE_SIZE, weekly)
}

export const getNews = (page: number): Promise<NewsPage> => listing(page, false)
export const getWeekly = (page: number): Promise<NewsPage> => listing(page, true)
export const getLatestWeekly = async (): Promise<NewsPost | null> => {
  const data = await readGhost("", { ...params(true), page: "1", limit: "1", formats: "html" }, await settings())
  return parseNewsPage(data, 1, 1, true, true).posts[0] || null
}
export const getNewsArticle = async (slug: string): Promise<NewsPost | null> => {
  if (!validSlug(slug)) return null
  const data = await readGhost(`slug/${encodeURIComponent(slug)}/`, { ...params(), formats: "html" }, await settings())
  if (data === null) return null
  if (!record(data) || !Array.isArray(data.posts) || data.posts.length !== 1) throw new NewsUnavailableError()
  const article = post(data.posts[0], true)
  if (article.slug !== slug) throw new NewsUnavailableError()
  return article
}

// Validate the page's read before vinext can stream an error boundary with HTTP 200.
export async function preflightReader(request: Request): Promise<404 | undefined> {
  if (!["GET", "HEAD"].includes(request.method)) return
  const parsed = readerPath(new URL(request.url).pathname)
  if (!parsed) return 404
  const { path } = parsed
  const listing = /^\/(news|tag\/weekly-newsletter)(?:\/page\/([^/]+))?\/$/.exec(path)
  if (listing) {
    const value = listing[2]
    if (value !== undefined && (!/^[1-9]\d{0,3}$/.test(value) || !validPage(Number(value)))) return 404
    const page = value === undefined ? 1 : Number(value)
    const { posts } = await (listing[1] === "news" ? getNews : getWeekly)(page)
    if (!posts.length && (listing[1] !== "news" || page > 1)) return 404
  } else if (path === "/weekly-newsletter/") {
    await getLatestWeekly()
  } else if (/^\/[^/]+\/$/.test(path) && !/^\/(?:admin|ghost|api|health|changedetection|assets|public|reader|_next|vinext|rss|sitemap[^/]*|llms[^/]*|robots\.txt|favicon\.ico|p|r|members|email|unsubscribe|search|tag)\/$/i.test(path)) {
    if (await getNewsArticle(path.slice(1, -1)) === null) return 404
  }
}
