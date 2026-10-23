type Kind = 'unhandled' | 'render' | 'request';
export function routeTemplate(path: string): string {
  const clean = path.split(/[?#]/)[0].replace(/\/$/, '');
  if (clean === '/monitoring') return '/monitoring/';
  if (/^\/monitoring\/(incidents|sources|jobs|services)$/.test(clean)) return clean;
  if (/^\/monitoring\/(incidents|sources|jobs)\/[^/]+$/.test(clean)) return clean.replace(/\/[^/]+$/, '/:id');
  if (/^\/monitoring\/api\/(overview|incidents|events|sources|jobs|services|canonical-events|alerts|source-submissions|assessments|assessment-attempts|legacy-assessments|weekly)$/.test(clean)) return clean;
  if (/^\/monitoring\/api\/(incidents|events|sources|jobs|services|canonical-events|alerts|source-submissions|assessments|assessment-attempts|legacy-assessments|weekly)\/[^/]+$/.test(clean)) return clean.replace(/\/[^/]+$/, '/:id');
  return '/monitoring/';
}

// Memory only: <=20 pending reports, <=10 sends/minute including the single retry.
export function createTelemetry(send: (input: string, init: RequestInit) => Promise<Response> = fetch, now = Date.now) {
  const pending: {body: string; due: number; attempts: number}[] = [];
  let sends: number[] = [], running = false, failed = false, lost = false;
  const listeners = new Set<() => void>();
  function state(value: boolean) { if (failed !== value) { failed = value; listeners.forEach(fn => fn()); } }
  return {
    subscribe(fn: () => void) { listeners.add(fn); return () => { listeners.delete(fn); }; },
    failed: () => failed,
    report(kind: Kind, code: string, route: string) {
      if (pending.length >= 20) { lost = true; state(true); return; }
      pending.push({body: JSON.stringify({event_id: crypto.randomUUID(), occurred_at: new Date(now()).toISOString(), kind,
        code: /^[A-Za-z0-9_:.%-]{1,200}$/.test(code) ? code : 'frontend_failure', route: routeTemplate(route), request_id: null}), due: now(), attempts: 0});
    },
    async flush() {
      if (running) return;
      running = true;
      try {
        sends = sends.filter(t => t > now() - 60_000);
        const ready = pending.findIndex(item => item.due <= now());
        if (ready < 0 || sends.length >= 10) return;
        const item = pending[ready]; sends.push(now()); item.attempts++;
        try {
          const response = await send('/monitoring/api/telemetry', {method: 'POST', credentials: 'same-origin', cache: 'no-store',
            headers: {'Content-Type': 'application/json'}, body: item.body, signal: AbortSignal.timeout(5000), redirect: 'error'});
          if (response.status !== 202) throw new Error('telemetry_unavailable');
          const result = await response.json();
          if (!['persisted', 'logged'].includes(result.durability)) throw new Error('telemetry_unavailable');
          pending.splice(ready, 1);
          if (result.durability === 'logged') lost = true;
          state(lost || pending.some(report => report.attempts > 0));
        } catch {
          state(true);
          if (item.attempts >= 2) { pending.splice(ready, 1); lost = true; }
          else item.due = now() + 30_000;
        }
      } finally { running = false; }
    },
  };
}
export const telemetry = createTelemetry();
