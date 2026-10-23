import { useQuery } from '@tanstack/react-query';
import type { Count, Envelope, Meta } from './types';
import { telemetry } from './telemetry';

export const filterKeys: Record<string, string[]> = {
  overview: ['from', 'to'], incidents: ['from', 'to', 'component', 'severity', 'source_id', 'job_id', 'code', 'retry_state', 'lifecycle', 'incident_id'],
  events: ['from', 'to', 'component', 'severity', 'source_id', 'job_id', 'code', 'retry_state', 'incident_id', 'alert_id', 'outcome'],
  sources: ['source_id'], jobs: ['source_id', 'job_id', 'retry_state', 'live_only', 'activity', 'from', 'to'], services: ['component'],
  'canonical-events': ['from', 'to', 'job_id'], assessments: ['job_id'], 'assessment-attempts': ['job_id'],
  'legacy-assessments': ['job_id'], 'source-submissions': ['job_id'], weekly: [], alerts: ['incident_id'],
};
export function apiQuery(resource: string, search: URLSearchParams) {
  const output = new URLSearchParams();
  for (const key of [...(filterKeys[resource] ?? []), 'cursor', 'limit']) {
    const value = search.get(key);
    if (value && !(resource === 'overview' && key === 'cursor')) output.set(key, value);
  }
  output.sort();
  return output.toString();
}
// Translate only known API collection links to existing screens, retaining scope.
export function evidenceLink(href: string | undefined, cursor?: string | null, limit?: string | null): string | undefined {
  if (!href) return;
  const match = /^\/monitoring\/api\/([a-z-]+)(?:\?([^#]*))?$/.exec(href);
  if (!match || !(match[1] in filterKeys) || match[1] === 'overview') return;
  const resource = match[1];
  const params = new URLSearchParams(apiQuery(resource, new URLSearchParams(match[2])));
  params.delete('cursor');
  if (cursor) params.set('cursor', cursor);
  if (limit) params.set('limit', limit);
  let path = `/${resource}`;
  if (['events', 'alerts'].includes(resource)) { path = '/incidents'; params.set('view', resource); }
  if (['canonical-events', 'assessments', 'assessment-attempts', 'legacy-assessments', 'source-submissions'].includes(resource)) { path = '/jobs'; params.set('view', resource); }
  if (resource === 'weekly') { path = '/services'; params.set('view', resource); }
  return path + (params.size ? `?${params}` : '');
}
export function countEvidenceLink(count: Count) {
  const supplied = evidenceLink(count.href);
  if (supplied) return supplied;
  if (count.name === 'backlog') return '/jobs?live_only=true';
  if (count.name.includes('incidents')) return `/incidents?lifecycle=${count.name.startsWith('active') ? 'active' : 'recovered'}`;
  if (count.name !== 'failure_occurrences') return '/jobs';
  const params = new URLSearchParams({view: 'events'});
  for (const key of ['from', 'to'] as const) if (count.range[key]) params.set(key, count.range[key]);
  return `/incidents?${params}`;
}
export class ReadError extends Error {
  constructor(public status: number, public code: string) { super(code); }
}
export async function readAPI<T>(resource: string, query: string, signal?: AbortSignal): Promise<Envelope<T>> {
  const path = `/monitoring/api/${resource}`;
  try {
    const timeout = AbortSignal.timeout(10_000);
    const response = await fetch(path + (query ? `?${query}` : ''), {credentials: 'same-origin', cache: 'no-store', redirect: 'error', signal: signal ? AbortSignal.any([signal, timeout]) : timeout});
    if (!response.headers.get('content-type')?.includes('application/json')) throw new ReadError(response.status, 'session_or_response_invalid');
    if (!response.ok) throw new ReadError(response.status, `http_${response.status}`);
    const result = await response.json();
    if (result?.meta?.schema_version !== 1 || !result.meta.freshness || !result.meta.coverage || !('data' in result)) throw new ReadError(0, 'invalid_response');
    return result;
  } catch (error) {
    if (signal?.aborted) throw error;
    const safe = error instanceof ReadError ? error : new ReadError(0, 'request_unavailable');
    telemetry.report('request', safe.code, path);
    throw safe;
  }
}
export function useRead<T>(resource: string, query = '') {
  return useQuery({queryKey: ['monitoring', resource, query], queryFn: ({signal}) => readAPI<T>(resource, query, signal),
    refetchInterval: 15_000, staleTime: 0, retry: false, refetchOnWindowFocus: true});
}
export function freshness(meta: Meta | undefined, failed: boolean, now: number) {
  if (failed) return 'stale';
  if (!meta) return 'unknown';
  const observed = Date.parse(meta.freshness.observed_at ?? '');
  if (!Number.isFinite(observed)) return 'unknown';
  if (now - observed > meta.freshness.stale_after_seconds * 1000 || observed > now + 30_000) return 'stale';
  return meta.freshness.state;
}
export function safeLink(value: unknown): string | undefined {
  if (typeof value !== 'string') return;
  try {
    const url = new URL(value);
    if (!['https:', 'http:'].includes(url.protocol) || url.username || url.password) return;
    url.search = ''; url.hash = '';
    return url.href;
  } catch { return; }
}
