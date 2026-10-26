import { afterEach, describe, expect, test } from 'bun:test';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { apiQuery, countEvidenceLink, evidenceLink, freshness, readAPI, safeLink } from './api';
import { createTelemetry, routeTemplate } from './telemetry';
import { CollectionLinks, DataTable, Fields, Timestamp } from './common';
import { ServiceRows, SourceRows, EventRows, JobRows } from './records';
import type { Meta, Service, Source } from './types';
import { IncidentScreen, JobsScreen, JobScreen, OverviewScreen, ServicesScreen } from './screens';
import { Shell } from './layout';

const originalFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = originalFetch; });
const meta: Meta = {schema_version: 1, as_of: '2026-10-22T12:00:00Z', timezone: 'Asia/Riyadh', range: {from: null, to: null}, freshness: {state: 'fresh', observed_at: '2026-10-22T12:00:00Z', stale_after_seconds: 65}, coverage: {activated_at: null, detail_from: null, host_loss: 'unavailable', missing_components: [], gaps: []}, partial: true, errors: []};

describe('wire contract and freshness', () => {
  test('count links retain the failure interval and use the actual live backlog filter', () => {
    const count = {name: 'failure_occurrences', value: 27, unit: 'occurrence', basis: 'history', range: {from: '2026-10-22T22:40:00Z', to: '2026-10-22T22:50:00Z'}};
    const params = new URL(countEvidenceLink(count), 'https://example.test').searchParams;
    expect(params.get('view')).toBe('events'); expect(params.get('from')).toBe(count.range.from); expect(params.get('to')).toBe(count.range.to);
    expect(countEvidenceLink({...count, name: 'backlog', basis: 'current'})).toBe('/jobs?live_only=true');
    expect(countEvidenceLink({...count, range: {from: null, to: null}})).toBe('/incidents?view=events');
    expect(countEvidenceLink({...count, name: 'active_incidents'})).toBe('/incidents?lifecycle=active');
  });
  test('API-supplied count scopes retain outcome, activity, recovery interval and cursor filters', () => {
    const base = {name: 'failure_occurrences', value: 27, unit: 'occurrence', basis: 'history', range: {from: '2026-10-22T22:40:00Z', to: '2026-10-22T22:50:00Z'}};
    for (const [name, resource, filter] of [['failure_occurrences', 'events', 'outcome=failure'], ['generated_articles', 'jobs', 'activity=generated'], ['recovered_incidents', 'incidents', 'lifecycle=recovered']]) {
      const href = `/monitoring/api/${resource}?${filter}&from=${base.range.from}&to=${base.range.to}`;
      const link = new URL(countEvidenceLink({...base, name, href}), 'https://example.test');
      const [key, value] = filter.split('=');
      expect(link.searchParams.get(key)).toBe(value); expect(link.searchParams.get('from')).toBe(base.range.from); expect(link.searchParams.get('to')).toBe(base.range.to);
      const next = new URL(evidenceLink(href, 'next')!, 'https://example.test');
      expect(next.searchParams.get('cursor')).toBe('next'); expect(apiQuery(resource, next.searchParams)).toContain(filter);
    }
  });
  test('API href pagination retains exact resource filters and replaces the cursor', () => {
    for (const resource of ['canonical-events', 'assessments', 'assessment-attempts', 'legacy-assessments', 'source-submissions']) {
      const link = evidenceLink(`/monitoring/api/${resource}?job_id=42&limit=50&cursor=old`, 'next_cursor');
      expect(link).toBeDefined();
      const params = new URL(link!, 'https://example.test').searchParams;
      expect(params.get('job_id')).toBe('42'); expect(params.get('view')).toBe(resource);
      expect(params.getAll('cursor')).toEqual(['next_cursor']); expect(params.get('limit')).toBe('50');
      expect(apiQuery(resource, params)).toContain('job_id=42');
    }
    expect(evidenceLink('/monitoring/api/jobs?live_only=true&source_id=abc', 'next')).toBe('/jobs?live_only=true&source_id=abc&cursor=next');
    expect(evidenceLink('/monitoring/api/events?incident_id=episode', 'next')).toBe('/incidents?incident_id=episode&cursor=next&view=events');
    expect(evidenceLink('/monitoring/api/events?alert_id=episode%3Aopen', 'next')).toBe('/incidents?alert_id=episode%3Aopen&cursor=next&view=events');
    expect(evidenceLink('/monitoring/api/alerts?incident_id=episode', 'next')).toBe('/incidents?incident_id=episode&cursor=next&view=alerts');
    expect(evidenceLink('/monitoring/api/weekly', 'next')).toBe('/services?cursor=next&view=weekly');
    expect(evidenceLink('https://provider.test/monitoring/api/events?token=secret')).toBeUndefined();
    expect(evidenceLink('/monitoring/api/telemetry')).toBeUndefined();
  });
  test('new evidence scopes are endpoint-specific and telemetry recognizes only route templates', () => {
    expect(apiQuery('events', new URLSearchParams('incident_id=i&alert_id=i%3Aopen&live_only=true'))).toBe('alert_id=i%3Aopen&incident_id=i');
    expect(apiQuery('alerts', new URLSearchParams('incident_id=i&job_id=42'))).toBe('incident_id=i');
    expect(apiQuery('weekly', new URLSearchParams('job_id=42&cursor=next'))).toBe('cursor=next');
    for (const name of ['canonical-events', 'assessments', 'assessment-attempts', 'legacy-assessments', 'source-submissions', 'weekly', 'alerts']) {
      expect(routeTemplate(`/monitoring/api/${name}?job_id=private`)).toBe(`/monitoring/api/${name}`);
    }
  });
  test('only supported endpoint filters reach the API; opaque cursor stays URL backed', () => {
    const params = new URLSearchParams('source_id=abc&retry_state=held&lifecycle=active&cursor=a_b-9&token=secret');
    expect(apiQuery('jobs', params)).toBe('cursor=a_b-9&retry_state=held&source_id=abc');
    expect(apiQuery('events', params)).not.toContain('lifecycle');
    expect(apiQuery('overview', params)).toBe('');
  });
  test('a failed poll and advancing clock cannot leave cached green', () => {
    const now = Date.parse(meta.as_of);
    expect(freshness(meta, false, now + 65000)).toBe('fresh');
    expect(freshness(meta, false, now + 65001)).toBe('stale');
    expect(freshness(meta, true, now)).toBe('stale');
    expect(freshness({...meta, freshness: {...meta.freshness, observed_at: null}}, false, now)).toBe('unknown');
  });
  test('partial 200 accepted, HTML session response and database failure rejected', async () => {
    globalThis.fetch = (async (_url, options) => {
      expect(options?.credentials).toBe('same-origin'); expect(options?.cache).toBe('no-store');
      expect(options?.headers).toBeUndefined();
      return Response.json({data: {items: [], available: false}, meta});
    }) as typeof fetch;
    expect((await readAPI('sources', '')).meta.partial).toBe(true);
    globalThis.fetch = Object.assign(async () => new Response('<html>Sign in</html>', {headers: {'Content-Type': 'text/html'}}), {preconnect: originalFetch.preconnect});
    await expect(readAPI('jobs', '')).rejects.toMatchObject({code: 'session_or_response_invalid'});
    globalThis.fetch = Object.assign(async () => Response.json({data: null, meta}, {status: 503}), {preconnect: originalFetch.preconnect});
    await expect(readAPI('services', '')).rejects.toMatchObject({status: 503});
  });
  test('links exclude executable protocols, credentials and query secrets', () => {
    expect(safeLink('javascript:alert(1)')).toBeUndefined();
    expect(safeLink('https://owner:password@example.org/')).toBeUndefined();
    expect(safeLink('https://example.org/article?token=secret#private')).toBe('https://example.org/article');
  });
});

describe('paginated canonical and exact incident screens', () => {
  function renderCached(path: string, resource: string, query: string, data: unknown, screen: React.ReactNode, route = '*') {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    client.setQueryData(['monitoring', resource, query], {data, meta});
    return renderToStaticMarkup(<QueryClientProvider client={client}><MemoryRouter initialEntries={[path]}><Routes><Route path={route} element={screen} /></Routes></MemoryRouter></QueryClientProvider>);
  }
  test('canonical page 51+ is rendered with its job scope and further continuation', () => {
    const data = {items: [{id: '51', job_id: '42', occurred_at: meta.as_of, event: 'generation_failed', attempt: 2, revision: null, code: 'provider_failure'}], next_cursor: 'page3', href: '/monitoring/api/canonical-events?job_id=42'};
    const html = renderCached('/jobs?view=canonical-events&job_id=42&cursor=page2', 'canonical-events', 'cursor=page2&job_id=42', data, <JobsScreen />);
    expect(html).toContain('generation failed'); expect(html).toContain('Job 42');
    expect(html).toContain('Next page'); expect(html).not.toContain('Further detail is unavailable');
    const links = renderToStaticMarkup(<MemoryRouter><CollectionLinks page={data} /></MemoryRouter>);
    expect(links).toContain('job_id=42&amp;cursor=page3&amp;view=canonical-events');
  });
  test('every new job branch renders records beyond 50 without losing the selected job', () => {
    for (const resource of ['assessments', 'assessment-attempts', 'legacy-assessments', 'source-submissions']) {
      const data = {items: [{id: '51', job_id: '42', status: 'failed', reason_code: `${resource}_page2`}], next_cursor: 'page3', href: `/monitoring/api/${resource}?job_id=42`};
      const html = renderCached(`/jobs?view=${resource}&job_id=42&cursor=page2`, resource, 'cursor=page2&job_id=42', data, <JobsScreen />);
      expect(html).toContain(`${resource} page2`); expect(html).toContain('Next page');
      expect(html).not.toContain('No records supplied');
    }
  });
  test('incident detail uses exact nested occurrences and paginated alert transport links', () => {
    const incident = {incident_id: 'episode', component: 'provider', operation: 'read', code: 'timeout', severity: 'error', lifecycle: 'active', scope_kind: 'dependency', scope_id: 'provider', retry_state: 'held', occurrence_count: 51, attempt_count: 51, recovery_evidence: null,
      events: {items: [{event_id: 'exact', occurred_at: meta.as_of, code: 'timeout', summary: 'Exact episode evidence'}], next_cursor: 'eventPage2', href: '/monitoring/api/events?incident_id=episode'},
      alerts: {items: [{alert_id: 'episode:open', state: 'failed', events_href: '/monitoring/api/events?alert_id=episode%3Aopen'}], next_cursor: 'alertPage2', href: '/monitoring/api/alerts?incident_id=episode'}};
    const html = renderCached('/incidents/episode', 'incidents/episode', '', incident, <IncidentScreen />, '/incidents/:id');
    expect(html).toContain('Exact episode evidence'); expect(html).toContain('incident_id=episode&amp;cursor=eventPage2&amp;view=events');
    expect(html).toContain('incident_id=episode&amp;cursor=alertPage2&amp;view=alerts');
    expect(html).toContain('alert_id=episode%3Aopen&amp;view=events'); expect(html).not.toContain('component=provider');
    expect(html).not.toContain('other scopes or episodes');
  });
  test('weekly list renders actual write barrier and publication evidence with a next page', () => {
    const html = renderCached('/services?view=weekly&cursor=page2', 'weekly', 'cursor=page2', {items: [{id: '51', status: 'draft', week_start: '2026-10-18', mutation_pending: true, first_published_at: null}], href: '/monitoring/api/weekly', next_cursor: 'page3'}, <ServicesScreen />);
    expect(html).toContain('mutation pending'); expect(html).toContain('first published at'); expect(html).toContain('Next page');
  });
  test('job detail keeps stale Ghost/image verification and supplied weekly association inspectable', () => {
    const job = {id: '8', source_id: null, source_title: 'مصدر اصطناعي', route: 'telegram-source-v1', fast_track: true,
      stages: [{stage: 'source_assessment', state: 'not_applicable'}], publication: {intended_status: 'published', delivered_at: meta.as_of},
      ghost_verification: {status: 'published', verified_at: meta.as_of, freshness: 'stale', read_status: 'unavailable'},
      image_verification: {status: 'associated', verified_at: meta.as_of, freshness: 'stale', bytes_verified: false, receipt_association: 'verified'},
      generation_evidence: {available: true, model: null, prompt_version: null, snapshot: {story_id: '5', revision: 1}, coverage: 'Generation model/prompt versions were not frozen in PostgreSQL.'},
      branches: {weekly: {items: [{id: '2', status: 'delivered'}]}, native_intake: {items: [], available: false, coverage: 'Native SQLite intake is not projected into PostgreSQL.'}}, canonical_timeline: {items: []}, events: {items: []}};
    const html = renderCached('/jobs/8', 'jobs/8', '', job, <JobScreen />, '/jobs/:id');
    expect(html).not.toContain('/sources/null'); expect(html).toContain('stale</span>');
    expect(html).toContain('read status'); expect(html).toContain('bytes verified'); expect(html).toContain('receipt association');
    expect(html).toContain('recorded job associations above'); expect(html).not.toContain('Weekly job association and native');
    expect(html).toContain('not applicable'); expect(html).toContain('Skipped stages are not passes');
    expect(html).toContain('Generation evidence'); expect(html).toContain('Generation model/prompt versions were not frozen in PostgreSQL.');
    expect(html).toContain('Native SQLite intake is not projected into PostgreSQL.');
  });
  test('overview renders verified reviewable-draft reasons and the existing Ghost link', () => {
    const page = {items: []};
    const ghost = '0123456789abcdef01234567';
    const data = {live_jobs: page, attention: {...page, jobs: {items: [{id: '7', status: 'complete', attempts: 1, reason: 'reviewable_managed_draft', why: 'An identity-matched read confirms a draft awaiting editorial review.', ghost_id: ghost, ghost_verification: {status: 'draft', freshness: 'fresh', verified_at: meta.as_of}}]}}, counts: [], recent_changes: page, source_health: page, services: page};
    const html = renderCached('/', 'overview', '', data, <OverviewScreen />);
    expect(html).toContain('Articles needing attention'); expect(html).toContain('reviewable managed draft');
    expect(html).toContain('An identity-matched read confirms a draft awaiting editorial review.'); expect(html).toContain(`/ghost/#/editor/post/${ghost}`);
    expect(html).not.toContain('Articles held or exhausted');
  });
});

describe('bounded nonrecursive telemetry', () => {
  test('known route templates contain no query, identifiers or unknown URL', () => {
    expect(routeTemplate('/monitoring/jobs/123?token=private')).toBe('/monitoring/jobs/:id');
    expect(routeTemplate('/monitoring/api/incidents/secret')).toBe('/monitoring/api/incidents/:id');
    expect(routeTemplate('/monitoring/api/telemetry')).toBe('/monitoring/');
    expect(routeTemplate('https://provider.example/token')).toBe('/monitoring/');
  });
  test('failed send retries once after 30 seconds with identical event; never reports itself', async () => {
    let now = 0; const bodies: string[] = [];
    const reporter = createTelemetry(async (_url, init) => { bodies.push(String(init.body)); throw new Error('private provider error'); }, () => now);
    reporter.report('request', 'http_503', '/monitoring/api/jobs?private=secret');
    await reporter.flush(); expect(reporter.failed()).toBe(true);
    now = 29999; await reporter.flush(); expect(bodies).toHaveLength(1);
    now = 30000; await reporter.flush(); expect(bodies).toHaveLength(2); expect(bodies[0]).toBe(bodies[1]);
    now = 120000; await reporter.flush(); expect(bodies).toHaveLength(2);
    expect(Object.keys(JSON.parse(bodies[0])).sort()).toEqual(['code', 'event_id', 'kind', 'occurred_at', 'request_id', 'route']);
    expect(bodies[0]).not.toContain('secret'); expect(bodies[0]).not.toContain('private');
  });
  test('rate ceiling includes sends, queue caps at 20, dropped evidence remains visible', async () => {
    let now = 0, count = 0;
    const reporter = createTelemetry(async () => { count++; return Response.json({durability: 'persisted'}, {status: 202}); }, () => now);
    for (let i = 0; i < 50; i++) reporter.report('render', 'render_failed', '/monitoring/');
    for (let i = 0; i < 50; i++) await reporter.flush();
    expect(count).toBe(10);
    now = 60000;
    for (let i = 0; i < 50; i++) await reporter.flush();
    expect(count).toBe(20); expect(reporter.failed()).toBe(true);
  });
  test('logged is not reported as durable; successful retry clears a temporary failure', async () => {
    let now = 0, count = 0;
    const reporter = createTelemetry(async () => { count++; return count === 1 ? new Response('', {status: 503}) : Response.json({durability: 'persisted'}, {status: 202}); }, () => now);
    reporter.report('request', 'http_503', '/monitoring/api/overview');
    await reporter.flush(); expect(reporter.failed()).toBe(true);
    now = 30000; await reporter.flush(); expect(reporter.failed()).toBe(false);
    const logged = createTelemetry(async () => Response.json({durability: 'logged'}, {status: 202}));
    logged.report('unhandled', 'unhandled_error', '/monitoring/'); await logged.flush(); expect(logged.failed()).toBe(true);
  });
});

describe('semantic presentation against current projections', () => {
  test('dashboard shell retains mounted evidence navigation and active detail ownership', () => {
    const html = renderToStaticMarkup(<MemoryRouter basename="/monitoring" initialEntries={['/monitoring/jobs/42']}><Routes><Route element={<Shell />}><Route path="jobs/:id" element={<h1>Saved job evidence</h1>} /></Route></Routes></MemoryRouter>);
    expect(html).toContain('data-slot="sidebar-inset"');
    expect(html).toContain('aria-label="Monitoring screens"');
    for (const path of ['/', '/incidents', '/sources', '/jobs', '/services']) expect(html).toContain(`href="/monitoring${path === '/' ? '' : path}"`);
    expect(html).toMatch(/data-active[^>]+aria-label="Article jobs"/);
    expect(html).toContain('Toggle monitoring navigation'); expect(html).toContain('aria-expanded="true"');
    expect(html).toContain('href="#main"'); expect(html).toContain('id="main"');
    expect(html).toContain('Saved job evidence'); expect(html).toContain('href="/ghost/"');
    expect(html).toContain('Owner workspace · read-only');
    expect(html).toContain('src="/monitoring/logov2-logo-128-128x128.png"');
    expect(html).toContain('width="28" height="28"');
  });
  test('focused overflow regions handle both arrows without taking child-control or non-scroll keys', () => {
    const moves: number[] = []; let prevented = 0;
    const region = {scrollWidth: 780, clientWidth: 356, scrollBy: ({left}: {left: number}) => moves.push(left)};
    const handler = DataTable({label: 'Evidence', headers: ['A'], children: null}).props.onKeyDown;
    const event = {currentTarget: region, target: region, preventDefault: () => prevented++};
    handler({...event, key: 'ArrowRight'}); handler({...event, key: 'ArrowLeft'});
    handler({...event, key: 'ArrowRight', target: {tagName: 'INPUT'}}); handler({...event, key: 'Tab'});
    handler({...event, key: 'ArrowRight', metaKey: true});
    region.clientWidth = region.scrollWidth; handler({...event, key: 'ArrowRight'});
    expect(moves).toEqual([40, -40]); expect(prevented).toBe(2);
  });
  test('all table data is in a named keyboard scroll region and source text is escaped', () => {
    const html = renderToStaticMarkup(<MemoryRouter><EventRows zone="Asia/Riyadh" page={{items: [{event_id: 'e', occurred_at: meta.as_of, code: 'failed', summary: '<script>private</script>', references: {job_id: '12'}}]}} /></MemoryRouter>);
    expect(html).toContain('tabindex="0"'); expect(html).toContain('scroll horizontally for all columns');
    expect(html).toContain('&lt;script&gt;'); expect(html).not.toContain('<script>'); expect(html).toContain('/jobs/12');
    expect(renderToStaticMarkup(<DataTable headers={['A']} label="Evidence" empty>{null}</DataTable>)).toContain('No matching records');
    const unavailable = renderToStaticMarkup(<EventRows page={{items: [], available: false}} zone="UTC" />);
    expect(unavailable).toContain('unavailable, not empty');
    expect(unavailable).not.toContain('No matching records');
  });
  test('stale read explicitly replaces healthy service status; heartbeat and progress stay separate', () => {
    const row: Service = {health_id: 'h', component: 'worker', task: 'generation', vantage: 'host', status: 'healthy', recorded_status: 'healthy', heartbeat_at: meta.as_of, last_pass_at: meta.as_of, last_success_at: null, last_progress_at: null, next_due_at: null, lease_expires_at: null, eligible_count: 2, execution_state: 'running', coverage_reason: null, observed_at: meta.as_of};
    const html = renderToStaticMarkup(<ServiceRows page={{items: [row]}} zone="UTC" stale />);
    expect(html).toContain('stale</span>'); expect(html).not.toContain('status good'); expect(html).toContain('Recorded: healthy');
    expect(html).toContain('Useful progress'); expect(html).toContain('Heartbeat');
  });
  test('paused watch remains explicit and no discovery success is invented', () => {
    const source: Source = {id: 'source', title: 'صحة عامة <unsafe>', url: null, enabled: false, paused: true, present: true, article_mode: true, last_capture: null, discovery_failed: false, last_discovery: null, discovery_checked_at: null, state_basis: 'last_synchronized_watch_detail', observed_at: null, next_due_at: null, cadence_seconds: null, last_attempt_at: null, last_success_at: null};
    const html = renderToStaticMarkup(<MemoryRouter><SourceRows page={{items: [source]}} zone="UTC" /></MemoryRouter>);
    expect(html).toContain('paused</span>'); expect(html).toContain('dir="auto"'); expect(html).toContain('Cadence: Unknown'); expect(html).not.toContain('healthy');
  });
  test('exact Riyadh timestamps and null verification never imply success', () => {
    expect(renderToStaticMarkup(<Timestamp value={meta.as_of} zone="Asia/Riyadh" />)).toContain('15:00:00');
    const html = renderToStaticMarkup(<Fields zone="UTC" values={{intended_status: 'draft', delivered_at: meta.as_of, image_completed: true, verified_at: null}} />);
    expect(html).toContain('image completed'); expect(html).toContain('Unknown'); expect(html).not.toContain('associated');
  });
  test('date-only source publication preserves its calendar day without inventing a time', () => {
    for (const zone of ['Asia/Riyadh', 'America/Los_Angeles']) {
      const html = renderToStaticMarkup(<Timestamp value="2026-10-23" zone={zone} />);
      expect(html).toContain('23 Oct 2026'); expect(html).toContain('date only');
      expect(html).not.toContain('03:00:00'); expect(html).not.toContain('22 Oct');
    }
  });
  test('fast-track jobs without a source identity do not link to a nonexistent source', () => {
    const job = {id: '8', source_id: null, source_title: 'مصدر اصطناعي', status: 'complete', route: 'telegram-source-v1', attempts: 1};
    const html = renderToStaticMarkup(<MemoryRouter><JobRows page={{items: [job as import('./types').Job]}} zone="UTC" /></MemoryRouter>);
    expect(html).toContain('/jobs/8'); expect(html).not.toContain('/sources/null');
  });
  test('authoritative watch evidence exposes freshness and keeps worker and watch cadence distinct', () => {
    const source: Source = {id: 's', title: 'Synthetic', url: null, enabled: false, paused: true, cadence_seconds: 7200,
      present: true, article_mode: true, last_capture: null, discovery_failed: false, last_discovery: null,
      discovery_checked_at: null, state_basis: 'authoritative_watch_detail', observed_at: meta.as_of,
      next_due_at: null, last_attempt_at: null, last_success_at: null,
      watch_verification: {status: 'verified', verified_at: meta.as_of, freshness: 'stale', cadence_basis: 'worker_DISCOVERY_INTERVAL_HOURS', watch_cadence_seconds: 3600}};
    const html = renderToStaticMarkup(<MemoryRouter><SourceRows page={{items: [source]}} zone="UTC" /></MemoryRouter>);
    expect(html).toContain('stale</span>'); expect(html).toContain('Watch cadence: 3600 seconds');
    expect(html).toContain('worker DISCOVERY'); expect(html).not.toContain('Last synchronized detail; freshness unknown');
    source.recent_counts = {available: true, unit: 'article', range: {from: meta.as_of, to: '2026-10-23T12:00:00Z'}, basis: 'saved_job_discovery_and_article_capture_timestamps', discovered: 2, captured: 1,
      discovered_href: '/monitoring/api/jobs?source_id=s&activity=discovered&from=2026-10-22T12:00:00Z&to=2026-10-23T12:00:00Z', captured_href: '/monitoring/api/jobs?source_id=s&activity=article_capture&from=2026-10-22T12:00:00Z&to=2026-10-23T12:00:00Z', coverage: 'Saved jobs only; baseline discoveries and unsaved articles are not counted.'};
    source.current_incidents = {items: [], href: '/monitoring/api/incidents?source_id=s&lifecycle=active'};
    const projected = renderToStaticMarkup(<MemoryRouter><SourceRows page={{items: [source]}} zone="UTC" /></MemoryRouter>);
    expect(projected).toContain('Discovered: 2 article'); expect(projected).toContain('Captured: 1 article');
    expect(projected).toContain('activity=article_capture'); expect(projected).toContain('source_id=s'); expect(projected).toContain('lifecycle=active');
    expect(projected).toContain('from=2026-10-22T12%3A00%3A00Z');
    expect(projected).toContain('0 active incidents supplied'); expect(projected).toContain('baseline discoveries and unsaved articles are not counted');
  });
});
