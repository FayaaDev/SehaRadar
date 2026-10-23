// Disposable browser-check server; never a deployment entrypoint.
// Mount dist read-only and forward synthetic Access headers to the smoke origin.
import { resolve, sep } from 'node:path';

if (process.env.MONITORING_ENVIRONMENT !== 'epinews-smoke') throw new Error('Smoke only');
const upstream = 'http://host.docker.internal:19080';
const root = resolve('/app/dist');
const privateHeaders = {'Cache-Control': 'private, no-store', 'CDN-Cache-Control': 'no-store'};
Bun.serve({port: 8080, async fetch(request) {
  const url = new URL(request.url);
  if (!url.pathname.startsWith('/monitoring/')) return new Response('Not found', {status: 404, headers: privateHeaders});
  const headers = new Headers();
  headers.set('Cf-Access-Jwt-Assertion', request.headers.get('Cf-Access-Jwt-Assertion') ?? '');
  const auth = await fetch(upstream + '/monitoring/api/auth', {headers, redirect: 'manual'});
  if (auth.status !== 204) return new Response('Owner authentication required', {status: auth.status, headers: privateHeaders});
  if (url.pathname.startsWith('/monitoring/api/')) {
    if (request.method !== 'GET' && !(request.method === 'POST' && url.pathname === '/monitoring/api/telemetry')) return new Response(null, {status: 405, headers: privateHeaders});
    if (request.method === 'POST') {
      headers.set('Content-Type', 'application/json');
      headers.set('Origin', 'http://localhost:19080');
      headers.set('Sec-Fetch-Site', 'same-origin');
    }
    const response = await fetch(upstream + url.pathname + url.search, {method: request.method, headers,
      body: request.method === 'POST' ? await request.text() : undefined, redirect: 'manual'});
    return new Response(response.body, {status: response.status, headers: {...privateHeaders, 'Content-Type': response.headers.get('Content-Type') ?? 'application/json'}});
  }
  if (!['GET', 'HEAD'].includes(request.method)) return new Response(null, {status: 405, headers: privateHeaders});
  const path = resolve(root, decodeURIComponent(url.pathname.slice('/monitoring/'.length)));
  if (path !== root && !path.startsWith(root + sep)) return new Response(null, {status: 404, headers: privateHeaders});
  const file = Bun.file(path);
  return new Response(await file.exists() ? file : Bun.file(root + '/index.html'), {headers: privateHeaders});
}});
