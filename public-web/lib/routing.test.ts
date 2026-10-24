import { describe, expect, test } from "bun:test"
import { handleRequest } from "./routing"
import { readerPath } from "./paths"

const env = { GHOST_CONTENT_API_ORIGIN: "https://origin.seharadar.com", ASSETS: { fetch: async () => new Response("asset") } }
const request = (path: string, init?: RequestInit) => new Request(`https://seharadar.com${path}`, init)
describe("readerPath", () => {
  test("decodes once and maps RSC transport to its trailing-slash page", () => {
    for (const [input, path, isRsc] of [["/news.rsc", "/news/", true], ["/news/page/2.rsc", "/news/page/2/", true], ["/missing.rsc", "/missing/", true], ["/news%2ersc", "/news/", true], ["/%D8%AE%D8%A8%D8%B1.rsc", "/خبر/", true], ["/news", "/news", false], ["/news/", "/news/", false], ["/", "/", false]] as const) {
      expect(readerPath(input)).toEqual({ path, isRsc })
    }
  })
  test("rejects malformed escapes, double encoding, backslashes and dot segments", () => {
    for (const path of ["/%", "/%GG.rsc", "/%FF.rsc", "/news%252ersc", "/news%5c.rsc", "/news\\x.rsc", "/a/../news.rsc", "/a/%2e/news.rsc", "/%2e%2e.rsc", "/..rsc"]) {
      expect(readerPath(path)).toBeNull()
    }
  })
})
describe("Worker boundary", () => {
  test("only exact public weekly print GET paths reach the origin, uncached with live status and PDF headers", async () => {
    const base = "/api/public/weekly/0123456789abcdef01234567/print"
    const unexpected = async () => { throw Error("unexpected dispatch") }
    for (const path of [base, `${base}.pdf`]) for (const status of [200, 404, 503]) {
      const response = await handleRequest(request(path), env, unexpected, async (input, init) => {
        expect(input.url).toBe(`https://origin.seharadar.com${path}`)
        expect(input.method).toBe("GET")
        expect(input.headers.has("Authorization")).toBe(false)
        expect(input.redirect).toBe("manual")
        expect(init?.cache).toBe("no-store")
        return new Response("live body", { status, headers: { "Content-Type": "application/pdf", "Content-Disposition": 'attachment; filename="weekly.pdf"', "Cache-Control": "public, max-age=86400" } })
      })
      expect(response.status).toBe(status)
      expect(await response.text()).toBe("live body")
      expect(response.headers.get("Content-Disposition")).toBe('attachment; filename="weekly.pdf"')
      expect(response.headers.get("Content-Type")).toBe("application/pdf")
      for (const header of ["Cache-Control", "CDN-Cache-Control", "Cloudflare-CDN-Cache-Control"]) expect(response.headers.get(header)).toContain("no-store")
    }
    for (const path of [base + "/", base + ".pdf/", base + ".pdf/extra", base + ".png", base + ".rsc", base + ".pdf.rsc", base.replace("0123456789abcdef01234567", "invalid"), base.replace("print", "%70rint"), base.replace("public", "PUBLIC"), "/api/public/weekly", "/api/public/weekly/"]) {
      expect((await handleRequest(request(path), env, unexpected, unexpected)).status).toBe(404)
    }
    for (const method of ["HEAD", "POST", "PUT", "DELETE", "OPTIONS"]) {
      expect((await handleRequest(request(base, { method }), env, unexpected, unexpected)).status).toBe(404)
    }
  })
  test("monitoring shell, assets, deep links and API forward Access JWT uncached", async () => {
    const unexpected = async () => { throw Error("unexpected public dispatch") }
    for (const path of ["/monitoring", "/monitoring/", "/monitoring/jobs/42", "/monitoring/assets/app.js", "/monitoring/api/overview", "/monitoring/api/missing", "/%6donitoring/api/events"]) {
      for (const status of [200, 401, 403, 404, 503]) {
        let proxied = false
        const response = await handleRequest(request(path, { headers: { "Cf-Access-Jwt-Assertion": "synthetic-jwt" } }),
          { ...env, ASSETS: { fetch: unexpected } }, unexpected, async (input, init) => {
            proxied = true
            expect(input.url).toBe(`https://origin.seharadar.com${path}`)
            expect(input.headers.get("Cf-Access-Jwt-Assertion")).toBe("synthetic-jwt")
            expect(init?.cache).toBe("no-store")
            return new Response("private", { status, headers: { "Cache-Control": "public, max-age=86400" } })
          })
        expect(proxied).toBe(true)
        expect(response.status).toBe(status)
        for (const header of ["Cache-Control", "CDN-Cache-Control", "Cloudflare-CDN-Cache-Control"]) expect(response.headers.get(header)).toContain("no-store")
      }
    }
    for (const path of ["/monitoring.rsc", "/monitoring/api/overview.rsc", "/monitoring/assets/app.js.rsc"]) {
      expect((await handleRequest(request(path), { ...env, ASSETS: { fetch: unexpected } }, unexpected, unexpected)).status).toBe(404)
    }
  })
  test("monitoring telemetry preserves body and absent credentials stay absent", async () => {
    const response = await handleRequest(request("/monitoring/api/telemetry", {
      method: "POST", headers: { "Content-Type": "application/json", Origin: "https://seharadar.com" }, body: '{"kind":"request"}',
    }), env, async () => { throw Error("unexpected render") }, async input => {
      expect(input.headers.has("Cf-Access-Jwt-Assertion")).toBe(false)
      expect(input.headers.get("Origin")).toBe("https://seharadar.com")
      expect(input.method).toBe("POST")
      expect(await input.text()).toBe('{"kind":"request"}')
      return new Response(null, { status: 401 })
    })
    expect(response.status).toBe(401)
    expect(response.headers.get("Cache-Control")).toContain("private")
  })
  test("redirects and retired/private routes retain status without rendering", async () => {
    for (const [path, code] of [["/", 301], ["/admin/foo", 308], ["/ghost/staff-data/", 410], ["/api/staff/weekly", 410], ["/rss/", 404], ["/members/", 404], ["/tag/private/", 404]] as const) {
      const r = await handleRequest(request(path), env, async () => { throw Error("unexpected render") })
      expect(r.status).toBe(code)
      expect(r.headers.get("cache-control")).toContain("no-store")
    }
  })
  test("uncached HTML and framework navigation, failures remain distinct from missing", async () => {
    for (const path of ["/news/", "/news.rsc", "/news/page/2.rsc", "/missing.rsc"]) for (const status of [200, 404, 500]) {
      const r = await handleRequest(request(`${path}?_rsc=1`, { headers: { RSC: "1" } }), env, async () => new Response("body", { status, headers: { "Cache-Control": "public, max-age=86400" } }))
      expect(r.status).toBe(status === 500 ? 503 : status)
      expect(r.headers.get("cloudflare-cdn-cache-control")).toBe("no-store")
    }
  })
  test("RSC reserved paths never reach rendering, assets or the origin", async () => {
    const unexpected = async () => { throw Error("unexpected dispatch") }
    for (const [path, code] of [["/rss.rsc", 404], ["/search.rsc", 404], ["/ghost.rsc", 404], ["/api.rsc", 404], ["/admin.rsc", 404], ["/tag/other.rsc", 404], ["/ghost/staff-data.rsc", 410], ["/api/staff/weekly.rsc", 410], ["/rss%2ersc", 404]] as const) {
      const r = await handleRequest(request(path), { ...env, ASSETS: { fetch: unexpected } }, unexpected, unexpected)
      expect(r.status).toBe(code)
      expect(r.headers.get("cache-control")).toContain("no-store")
    }
  })
  test("RSC public paths reach the renderer with the original request", async () => {
    for (const path of ["/news.rsc", "/news/page/2.rsc", "/missing.rsc", "/tag/weekly-newsletter.rsc"]) {
      const input = request(`${path}?_rsc=1`)
      let rendered = false
      const r = await handleRequest(input, env, async req => {
        rendered = true
        expect(req).toBe(input)
        return new Response("virtual render")
      })
      expect(rendered).toBe(true)
      expect(await r.text()).toBe("virtual render")
    }
  })
  test("origin proxy preserves method, cookies, query, upload bytes and manual redirects", async () => {
    const r = await handleRequest(request("/ghost/api/admin/images/upload/?source=x", { method: "POST", headers: { Cookie: "session=abc", "Content-Type": "application/octet-stream", "X-Forwarded-Host": "evil.test" }, body: "image-bytes" }), env, async () => new Response(), async input => {
      const req = input as Request
      expect(req.url).toBe("https://origin.seharadar.com/ghost/api/admin/images/upload/?source=x")
      expect(req.redirect).toBe("manual")
      expect(req.headers.get("cookie")).toBe("session=abc")
      expect(req.headers.get("x-forwarded-host")).toBe("seharadar.com")
      expect(await req.text()).toBe("image-bytes")
      return new Response(null, { status: 302, headers: { Location: "https://origin.seharadar.com/ghost/", "Set-Cookie": "session=abc; Secure" } })
    })
    expect(r.status).toBe(302)
    expect(r.headers.get("location")).toBe("https://seharadar.com/ghost/")
    expect(r.headers.get("set-cookie")).toContain("session=abc")
  })
  test("public content versions and asset namespaces go to intended owner", async () => {
    for (const path of ["/ghost/api/content/posts/", "/ghost/api/v5/content/posts/", "/assets/ghost.js", "/public/ghost.css", "/content/images/a.png", "/api/sources", "/health", "/changedetection/socket.io/"]) {
      const r = await handleRequest(request(path), env, async () => { throw Error("unexpected render") }, async () => new Response("origin"))
      expect(await r.text()).toBe("origin")
    }
    expect(await (await handleRequest(request("/reader/edition.css"), env, async () => new Response("render"))).text()).toBe("asset")
  })
  test("proxy preserves encoded paths and queries rather than the classification path", async () => {
    const input = request("/ghost/api/content/posts/%D8%AE%D8%A8%D8%B1/?key=a%2Fb&limit=2")
    const r = await handleRequest(input, env, async () => { throw Error("unexpected render") }, async req => {
      expect(req.url).toBe("https://origin.seharadar.com/ghost/api/content/posts/%D8%AE%D8%A8%D8%B1/?key=a%2Fb&limit=2")
      return new Response("origin")
    })
    expect(await r.text()).toBe("origin")
  })
  test("recursive origins fail unavailable", async () => {
    expect((await handleRequest(request("/ghost/"), { ...env, GHOST_CONTENT_API_ORIGIN: "https://seharadar.com" }, async () => new Response())).status).toBe(503)
  })
})
