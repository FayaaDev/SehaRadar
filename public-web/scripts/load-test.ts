import { parseArgs } from "node:util"
import assert from "node:assert/strict"

const options: Record<string, { type: "string" | "boolean" }> = Object.fromEntries([
  "target", "confirm-target", "routes", "duration-seconds", "rps", "timeout-ms",
  "max-p95-ms", "max-p99-ms", "max-error-rate", "min-achieved-rps", "evidence",
].map(key => [key, { type: "string" }]))
options.help = { type: "boolean" }; options["self-test"] = { type: "boolean" }
const { values } = parseArgs({ options, strict: true })
const help = `Controlled open-loop HTTP load (Bun). No browser/asset auto-fetch.
--target URL --routes FILE --duration-seconds N --timeout-ms N
--max-p95-ms N --max-p99-ms N --max-error-rate FRACTION --min-achieved-rps N
[--rps 100] [--confirm-target EXACT_ORIGIN] [--evidence FILE]
Every string option also accepts LOAD_<UPPER_SNAKE_NAME> environment variable.
Non-loopback targets require --confirm-target equal to target origin.
Routes JSON: [{"path":"/news/","weight":2,"status":200,"kind":"page"}, ...]
Use kind=media for an explicit media-inclusive scenario; no discovery requests.
--self-test performs only offline checks.`
const option = (key: string) => String(values[key] ?? process.env[`LOAD_${key.replaceAll("-", "_").toUpperCase()}`] ?? "")
function number(key: string, fallback?: number) {
  const raw = option(key)
  const n = raw === "" && fallback !== undefined ? fallback : Number(raw)
  if (!raw && fallback === undefined || !Number.isFinite(n) || n < 0) throw new Error(`Required nonnegative number: ${key}`)
  return n
}
function percentile(sorted: number[], p: number) { return sorted.length ? sorted[Math.max(0, Math.ceil(sorted.length * p) - 1)] : null }
type Route = { path: string; weight: number; status: number; kind: "page" | "media" }
function routesFrom(input: unknown): Route[] {
  assert(Array.isArray(input) && input.length > 0, "routes must be a nonempty JSON array")
  return input.map(r => {
    assert(r && typeof r.path === "string" && r.path.startsWith("/") && !r.path.startsWith("//") && !/[\\?#]/.test(r.path), "route must be a relative path without query/fragment")
    assert(Number.isSafeInteger(r.weight) && r.weight > 0 && r.weight <= 1000, "weight must be 1..1000")
    assert(Number.isSafeInteger(r.status) && r.status >= 200 && r.status <= 599, "explicit expected status required")
    assert(r.kind === "page" || r.kind === "media", "explicit kind=page|media required")
    return r as Route
  })
}
async function main() {
  if (values.help) { console.log(help); return }
  if (values["self-test"]) {
    assert.equal(percentile([1, 2, 3, 4], .95), 4)
    assert.throws(() => routesFrom([{ path: "//other", weight: 1, status: 200, kind: "page" }]))
    assert.equal(routesFrom([{ path: "/news/", weight: 2, status: 200, kind: "page" }])[0].weight, 2)
    console.log("Offline load checks passed"); return
  }
  const target = new URL(option("target"))
  assert(["http:", "https:"].includes(target.protocol) && target.href === `${target.origin}/` && !target.username && !target.password, "target must be an HTTP(S) origin")
  assert(["localhost", "127.0.0.1", "[::1]"].includes(target.hostname) || option("confirm-target") === target.origin, "non-loopback target needs exact --confirm-target")
  const duration = number("duration-seconds"), rps = number("rps", 100), timeout = number("timeout-ms")
  const thresholds = { maxP95Ms: number("max-p95-ms"), maxP99Ms: number("max-p99-ms"), maxErrorRate: number("max-error-rate"), minAchievedRps: number("min-achieved-rps") }
  assert(duration > 0 && rps > 0 && Number.isSafeInteger(timeout) && timeout > 0 && thresholds.maxErrorRate <= 1 && thresholds.minAchievedRps <= rps, "invalid duration/rate/timeout/thresholds")
  const routes = routesFrom(await Bun.file(option("routes")).json())
  const weighted = routes.flatMap(r => Array<Route>(r.weight).fill(r))
  const latencies: number[] = [], statuses: Record<string, number> = {}, byRoute: Record<string, { requests: number; errors: number; bytes: number }> = {}
  let bytes = 0, errors = 0, offered = 0, skipped = 0, maxInFlight = 0, maxScheduleLagMs = 0
  const pending = new Set<Promise<void>>()
  const started = performance.now(), planned = Math.floor(duration * rps)
  async function request(route: Route) {
    const start = performance.now()
    const stats = byRoute[route.path] ??= { requests: 0, errors: 0, bytes: 0 }; stats.requests++
    let failed = false
    try {
      const response = await fetch(new URL(route.path, target), { redirect: "manual", cache: "no-store", signal: AbortSignal.timeout(timeout) })
      statuses[response.status] = (statuses[response.status] || 0) + 1
      failed = response.status !== route.status
      if (response.body) for await (const chunk of response.body) { bytes += chunk.byteLength; stats.bytes += chunk.byteLength }
    } catch { statuses.transport = (statuses.transport || 0) + 1; failed = true }
    if (failed) { errors++; stats.errors++ }
    latencies.push(performance.now() - start)
  }
  // Open loop: slow responses do not lower the requested arrival rate. Missed slots
  // are reported, never replayed as a catch-up burst after generator stalls.
  for (let i = 0; i < planned; i++) {
    const due = started + i * 1000 / rps
    const wait = due - performance.now()
    if (wait > 0) await Bun.sleep(wait)
    const lag = performance.now() - due
    maxScheduleLagMs = Math.max(maxScheduleLagMs, lag)
    if (lag > 1000 / rps || performance.now() >= started + duration * 1000) { skipped++; continue }
    offered++
    const work = request(weighted[i % weighted.length])
    pending.add(work); void work.finally(() => pending.delete(work))
    maxInFlight = Math.max(maxInFlight, pending.size)
  }
  const offerElapsedSeconds = (performance.now() - started) / 1000
  await Promise.all(pending)
  const elapsedSeconds = (performance.now() - started) / 1000
  latencies.sort((a, b) => a - b)
  const p50Ms = percentile(latencies, .5), p95Ms = percentile(latencies, .95), p99Ms = percentile(latencies, .99)
  const achievedOfferedRps = offered / duration, achievedCompletedRps = latencies.length / elapsedSeconds
  const errorRate = offered ? errors / offered : 1
  const passed = p95Ms !== null && p99Ms !== null && p95Ms <= thresholds.maxP95Ms && p99Ms <= thresholds.maxP99Ms && errorRate <= thresholds.maxErrorRate && achievedCompletedRps >= thresholds.minAchievedRps && achievedOfferedRps >= thresholds.minAchievedRps
  const report = { target: target.origin, startedAt: new Date(Date.now() - elapsedSeconds * 1000).toISOString(), inputs: { durationSeconds: duration, rps, timeoutMs: timeout, thresholds, routes }, planned, offered, completed: latencies.length, skipped, offerElapsedSeconds, elapsedSeconds, achievedOfferedRps, achievedCompletedRps, maxInFlight, maxScheduleLagMs, p50Ms, p95Ms, p99Ms, errors, errorRate, statuses, bytes, byRoute, passed, limitations: "HTTP only; Worker CPU/invocations, Ghost calls, origin resources, DB and bandwidth require external monitoring. No deployment/capacity acceptance implied." }
  const json = JSON.stringify(report, null, 2)
  console.log(json)
  if (option("evidence")) await Bun.write(option("evidence"), `${json}\n`)
  if (!passed) process.exitCode = 1
}
await main().catch(() => { console.error("Load check failed: invalid configuration, input file, or evidence destination. Use --help; no request credentials are logged."); process.exitCode = 1 })
