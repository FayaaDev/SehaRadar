import { readerPath } from "./paths"

type RoutingEnv = { GHOST_CONTENT_API_ORIGIN?: string; GHOST_ALLOW_LOCAL_ORIGIN?: string; ASSETS: { fetch(request: Request): Promise<Response> } }
const noStore = { "Cache-Control": "private, no-store, max-age=0", "CDN-Cache-Control": "no-store", "Cloudflare-CDN-Cache-Control": "no-store" }
const unavailable = () => new Response('<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8"><title>الخدمة غير متاحة مؤقتًا</title><h1>الخدمة غير متاحة مؤقتًا</h1><p>تعذّر تحميل المحتوى. حاول مجددًا بعد قليل.</p><a href="">إعادة المحاولة</a></html>', { status: 503, headers: { ...noStore, "Content-Type": "text/html; charset=utf-8", "Retry-After": "30" } })

export async function handleRequest(request: Request, env: RoutingEnv, render: (request: Request) => Promise<Response>, fetcher: (request: Request, init?: RequestInit) => Promise<Response> = fetch): Promise<Response> {
  const url = new URL(request.url)
  const parsed = readerPath(url.pathname)
  if (!parsed) return new Response(null, { status: 404, headers: noStore })
  const { path, isRsc } = parsed
  const lower = path.toLowerCase()
  if (/^\/admin(?:\/|$)/.test(lower)) return new Response(null, { status: isRsc ? 404 : 308, headers: isRsc ? noStore : { ...noStore, Location: `/ghost/${url.search}` } })
  if (/^\/ghost\/(?:staff-weekly|staff-data|staff-preview)(?:\/|$)/.test(lower) || /^\/api\/staff\/weekly(?:\/|$)/.test(lower)) return new Response(null, { status: 410, headers: noStore })
  if (/^\/api\/public\/weekly(?:\/|$)/.test(lower) && (isRsc || request.method !== "GET" || !/^\/api\/public\/weekly\/[a-f0-9]{24}\/print(?:\.pdf)?$/.test(url.pathname))) return new Response(null, { status: 404, headers: noStore })
  const proxy = /^\/(?:monitoring|ghost|api|health|changedetection|assets|public|content\/(?:images|media|files))(?:\/|$)/.test(lower) || lower === "/favicon.ico" || (isRsc && lower === "/favicon.ico/")
  if (proxy) {
    if (isRsc) return new Response(null, { status: 404, headers: noStore })
    try {
      if (!env.GHOST_CONTENT_API_ORIGIN) return unavailable()
      const origin = new URL(env.GHOST_CONTENT_API_ORIGIN)
      const local = ["localhost", "127.0.0.1", "[::1]", "host.docker.internal", "ui", "ghost"].includes(origin.hostname)
      if ((origin.protocol !== "https:" && !(origin.protocol === "http:" && local && env.GHOST_ALLOW_LOCAL_ORIGIN === "true")) || origin.username || origin.password || origin.pathname !== "/" || origin.search || origin.hash || origin.host === url.host || origin.hostname === "seharadar.com") return unavailable()
      const target = new URL(url.pathname + url.search, origin)
      const headers = new Headers(request.headers)
      headers.set("Host", origin.host)
      headers.set("X-Forwarded-Host", "seharadar.com")
      headers.set("X-Forwarded-Proto", "https")
      const upstream = new Request(target, { method: request.method, headers, body: request.body, redirect: "manual" })
      const response = await fetcher(upstream, { cache: "no-store" })
      // A WebSocket response must retain its platform-owned socket and status 101.
      if (response.status === 101) return response
      const output = new Response(response.body, response)
      for (const [key, value] of Object.entries(noStore)) output.headers.set(key, value)
      const location = output.headers.get("Location")
      if (location) {
        const redirect = new URL(location, target)
        if (redirect.origin === origin.origin) output.headers.set("Location", `https://seharadar.com${redirect.pathname}${redirect.search}${redirect.hash}`)
      }
      return output
    } catch { return unavailable() }
  }
  if (lower.startsWith("/reader/") || lower.startsWith("/_next/") || lower.startsWith("/vinext/")) return env.ASSETS.fetch(request)
  if (!["GET", "HEAD"].includes(request.method)) return new Response(null, { status: 404, headers: noStore })
  if (path === "/") return new Response(null, { status: 301, headers: { ...noStore, Location: `/news/${url.search}` } })
  if (/^\/(?:rss|sitemap[^/]*|llms[^/]*|robots\.txt|p|r|members|email|unsubscribe|search|tag(?!\/weekly-newsletter(?:\/|$)))(?:\/|$)/.test(lower)) return new Response(null, { status: 404, headers: noStore })
  try {
    const response = await render(request)
    if (response.status >= 500) { void response.body?.cancel(); return unavailable() }
    const output = new Response(request.method === "HEAD" ? null : response.body, response)
    for (const [key, value] of Object.entries(noStore)) output.headers.set(key, value)
    return output
  } catch { return unavailable() }
}
