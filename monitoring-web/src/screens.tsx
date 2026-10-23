import { Link, useParams, useSearchParams } from 'react-router-dom';
import { apiQuery, countEvidenceLink, evidenceLink, safeLink, useRead } from './api';
import { CollectionLinks, DataTable, Fields, Filters, human, PageNotice, Pager, QueryState, Status, Technical, Timestamp } from './common';
import { CanonicalRows, EventRows, IncidentRows, JobRows, ServiceRows, SourceRows } from './records';
import type { CanonicalEvent, Event, Incident, Job, JobDetail, Overview, Page, Service, Source } from './types';
import { Card, TableCell as Cell, TableRow as Row } from './ui';

export function OverviewScreen() {
  const [search] = useSearchParams();
  const query = useRead<Overview>('overview', apiQuery('overview', search));
  return <><h1>Live overview</h1><p className="intro">Work in progress, articles needing attention, and the evidence behind each state.</p><Filters resource="overview" /><QueryState query={query}>{(data, meta, stale) => <>
    <Card className="evidence-panel"><div className="section-heading"><h2>Live article jobs</h2><Link to={evidenceLink(data.live_jobs.href) ?? '/jobs?live_only=true'}>All live jobs</Link></div><JobRows page={data.live_jobs} zone={meta.timezone} /><CollectionLinks page={data.live_jobs} /></Card>
    <Card className="evidence-panel"><div className="section-heading"><h2>Needs attention</h2><Link to="/incidents?lifecycle=active">Active incidents</Link></div><IncidentRows page={data.attention} zone={meta.timezone} /><CollectionLinks page={data.attention} />
      <h3>Articles needing attention, grouped by reason</h3><PageNotice page={data.attention.jobs} /><DataTable unavailable={data.attention.jobs.available === false} label="Current attention queue · all jobs" headers={['Job', 'Why attention is needed', 'State / attempts', 'Retry / lease']} empty={!data.attention.jobs.items.length}>{[...data.attention.jobs.items].sort((a, b) => a.reason.localeCompare(b.reason)).map(j => <Row key={j.id}><Cell><Link to={`/jobs/${j.id}`}>Job {j.id}</Link>{j.ghost_id && <div><a href={`/ghost/#/editor/post/${encodeURIComponent(j.ghost_id)}`}>Open existing Ghost post</a></div>}</Cell><Cell>{human(j.reason)}{j.why && <p className="muted">{j.why}</p>}{j.ghost_verification && <><Status value={stale ? 'stale' : j.ghost_verification.freshness} /><Timestamp value={j.ghost_verification.verified_at} zone={meta.timezone} /></>}</Cell><Cell><Status value={j.status} /> · {j.attempts} attempts</Cell><Cell><Timestamp value={j.available_at} zone={meta.timezone} /><br /><Timestamp value={j.lease_until} zone={meta.timezone} /></Cell></Row>)}</DataTable>
    </Card>
    <Card className="evidence-panel"><h2>Activity and backlog</h2><p className="muted">Delivery acknowledgement is not proof of a currently published post or reviewable draft. Counts identify their units and scope.</p><DataTable label="API counts with independent history/current basis" headers={['Measure', 'Count / unit', 'Basis / scope', 'Interval or as of', 'Inspect']} empty={!data.counts.length}>{data.counts.map(c => <Row key={c.name}><Cell>{human(c.name)}</Cell><Cell>{c.value ?? 'Unavailable'} {c.unit}{c.value === 1 ? '' : 's'}</Cell><Cell>{human(c.basis)} · {human(c.scope)}</Cell><Cell>{c.basis === 'current' ? <Timestamp value={c.as_of ?? meta.current_state_as_of} zone={meta.timezone} /> : <><Timestamp value={c.range.from} zone={meta.timezone} /> to <Timestamp value={c.range.to} zone={meta.timezone} /><div className="muted">Unset boundaries: available history</div></>}</Cell><Cell><Link to={countEvidenceLink(c)}>{evidenceLink(c.href) ? 'Matching records' : 'Browse evidence'}</Link></Cell></Row>)}</DataTable><p className="muted">Count links retain the API's activity, outcome and time filters. Current counts are not historical reconstructions.</p></Card>
    <Card className="evidence-panel"><h2>Recent changes</h2><EventRows page={data.recent_changes} zone={meta.timezone} /><CollectionLinks page={data.recent_changes} /></Card>
    <Card className="evidence-panel"><h2>Source discovery</h2><SourceRows page={data.source_health} zone={meta.timezone} stale={stale} /><CollectionLinks page={data.source_health} /></Card>
    <Card className="evidence-panel"><h2>Service observations</h2><ServiceRows page={data.services} zone={meta.timezone} stale={stale} /><CollectionLinks page={data.services} /></Card>
  </>}</QueryState></>;
}
export function IncidentsScreen() {
  const [search] = useSearchParams(); const view = search.get('view');
  return <><h1>Errors and incidents</h1><p className="intro">Occurrences retain individual failures. Incidents group related attempts and preserve recovery evidence.</p><nav className="tabs" aria-label="Evidence view"><Link aria-current={!view ? 'page' : undefined} to="/incidents">Incidents</Link><Link aria-current={view === 'events' ? 'page' : undefined} to="/incidents?view=events">Occurrences</Link><Link aria-current={view === 'alerts' ? 'page' : undefined} to="/incidents?view=alerts">Alert transitions</Link></nav>{view === 'events' ? <EventsList query={apiQuery('events', search)} filters /> : view === 'alerts' ? <EvidenceList resource="alerts" /> : <IncidentList />}</>;
}
function IncidentList() {
  const [search] = useSearchParams(); const query = useRead<Page<Incident>>('incidents', apiQuery('incidents', search));
  return <><Filters resource="incidents" /><QueryState query={query}>{(data, meta) => <><IncidentRows page={data} zone={meta.timezone} /><Pager page={data} /></>}</QueryState></>;
}
function EventsList({query: params, filters = false}: {query: string; filters?: boolean}) {
  const query = useRead<Page<Event>>('events', params);
  return <>{filters && <Filters resource="events" />}<QueryState query={query}>{(data, meta) => <><EventRows page={data} zone={meta.timezone} />{filters ? <Pager page={data} /> : <CollectionLinks page={data} />}</>}</QueryState></>;
}
export function IncidentScreen() {
  const {id = ''} = useParams(); const query = useRead<Incident>(`incidents/${encodeURIComponent(id)}`);
  return <><Link to="/incidents">Back to incidents</Link><h1>Incident evidence</h1><QueryState query={query}>{(i, meta) => <>
    <Card className="evidence-panel"><h2>What happened?</h2><p>{human(i.component)} recorded <strong>{human(i.code)}</strong> during {human(i.operation)}.</p><Status value={i.severity} /> <Status value={i.lifecycle} /></Card>
    <Card className="evidence-panel"><h2>What is affected?</h2><p>{human(i.scope_kind)}: <bdi>{i.scope_id}</bdi></p>{i.job_id && <Link to={`/jobs/${i.job_id}`}>Inspect job {i.job_id}</Link>} {i.source_id && <Link to={`/sources/${i.source_id}`}>Inspect source</Link>}</Card>
    <Card className="evidence-panel"><h2>What happens next?</h2><Status value={i.retry_state} /><p>{i.lifecycle === 'recovered' ? 'Recovery was recorded; inspect the confirming evidence below.' : i.retry_state === 'scheduled' ? 'An automatic retry is recorded. A retry alone does not establish recovery.' : ['held', 'exhausted'].includes(i.retry_state) ? 'Automatic progress is not confirmed. Review the evidence; this dashboard cannot retry or override work.' : 'No additional progress is implied. Follow the recorded events and retry state.'}</p>
      <Fields zone={meta.timezone} values={{first_occurred_at: i.first_occurred_at, last_occurred_at: i.last_occurred_at, qualified_at: i.qualified_at, recovered_at: i.recovered_at, occurrences: i.occurrence_count, distinct_attempts: i.attempt_count, duration_seconds: i.duration_seconds, duration_basis: i.duration_basis}} />
      {i.detail_expired && <p className="notice">Older occurrence detail has expired. The unresolved incident summary is retained.</p>}<Technical title="Recovery evidence" value={i.recovery_evidence} />
    </Card><Card className="evidence-panel"><h2>Telegram alert transitions</h2>{i.alerts ? <><EvidenceRows page={i.alerts} zone={meta.timezone} /><CollectionLinks page={i.alerts} /></> : <p>Alert evidence unavailable.</p>}</Card>
    <Card className="evidence-panel"><h2>Incident occurrences</h2><p className="muted">Exact event membership for this incident episode.</p><EventRows page={i.events} zone={meta.timezone} /><CollectionLinks page={i.events} /></Card>
  </>}</QueryState></>;
}
export function SourcesScreen() {
  const [search] = useSearchParams(); const query = useRead<Page<Source>>('sources', apiQuery('sources', search));
  return <><h1>Sources</h1><p className="intro">Source-wide discovery is separate from individual article extraction. Paused sources do not become failures through inactivity.</p><Filters resource="sources" /><QueryState query={query}>{(data, meta, stale) => <><SourceRows page={data} zone={meta.timezone} stale={stale} /><Pager page={data} /></>}</QueryState></>;
}
export function SourceScreen() {
  const {id = ''} = useParams(); const query = useRead<Source>(`sources/${encodeURIComponent(id)}`);
  return <><Link to="/sources">Back to sources</Link><h1>Source evidence</h1><QueryState query={query}>{(s, meta, stale) => <>
    <h2><bdi dir="auto">{s.title}</bdi></h2>{safeLink(s.url) && <a href={safeLink(s.url)} rel="noreferrer">Open original source</a>}<SourceRows page={{items: [s]}} zone={meta.timezone} stale={stale} />
    <p className="notice">Watch state and cadence reflect the recorded evidence below. Stale or unknown verification does not establish the current watch state.</p><Fields zone={meta.timezone} values={{state_basis: s.state_basis, present: s.present, article_mode: s.article_mode, observed_at: s.observed_at, seconds_since_last_success: s.seconds_since_last_success, duration_basis: s.duration_basis}} />{s.watch_verification && <Technical title="Watch verification evidence" value={s.watch_verification} />}
    <p><Link to={`/jobs?source_id=${s.id}`}>Affected and captured articles</Link> · <Link to={`/incidents?source_id=${s.id}`}>Source incidents</Link></p>
    {s.current_incidents && <Card className="evidence-panel"><h2>Current source and article incidents</h2><IncidentRows page={s.current_incidents} zone={meta.timezone} /><CollectionLinks page={s.current_incidents} /></Card>}
    <Card className="evidence-panel"><h2>Source occurrence history</h2><EventsList query={new URLSearchParams({source_id: s.id}).toString()} /></Card>
  </>}</QueryState></>;
}
export function JobsScreen() {
  const [search] = useSearchParams(); const view = search.get('view');
  if (view === 'canonical-events') return <><Link to="/jobs">Back to jobs</Link><h1>Canonical job history</h1><CanonicalList /></>;
  if (view && ['assessments', 'assessment-attempts', 'legacy-assessments', 'source-submissions'].includes(view)) return <><Link to="/jobs">Back to jobs</Link><h1>{human(view.replaceAll('-', '_'))}</h1><EvidenceList resource={view} /></>;
  return <JobsList />;
}
function JobsList() {
  const [search] = useSearchParams(); const query = useRead<Page<Job>>('jobs', apiQuery('jobs', search));
  return <><h1>Article jobs</h1><p className="intro">Saved capture identities and actual processing routes. Generation, delivery and publication are separate outcomes.</p><Filters resource="jobs" /><QueryState query={query}>{(data, meta) => <><JobRows page={data} zone={meta.timezone} /><Pager page={data} /></>}</QueryState></>;
}
function EvidenceRows({page, zone}: {page: Page<Record<string, unknown>>; zone: string}) {
  return <><PageNotice page={page} />{page.available !== false && !page.items.length && <p className="empty">No records supplied for this branch.</p>}{page.items.map((record, index) => {
    const events = typeof record.events_href === 'string' ? evidenceLink(record.events_href) : undefined;
    return <details className="evidence" key={String(record.id ?? record.alert_id ?? record.attempt_key ?? record.message_id ?? record.story_id ?? (record.assessment_id ? `${record.assessment_id}:${record.attempt}` : index))}><summary>{human(record.status ?? record.state ?? record.outcome ?? record.policy ?? 'Recorded evidence')}{record.reason_code ? ` · ${human(record.reason_code)}` : ''}{record.id || record.alert_id || record.attempt_key ? ` · ${String(record.id ?? record.alert_id ?? record.attempt_key)}` : ''}</summary><Fields values={record} zone={zone} />{events && <Link to={events}>Alert transport occurrences</Link>}{typeof record.ghost_id === 'string' && <p><a href={`/ghost/#/editor/post/${encodeURIComponent(record.ghost_id)}`}>Open existing Ghost issue</a></p>}</details>;
  })}</>;
}
function EvidenceList({resource}: {resource: string}) {
  const [search] = useSearchParams(); const query = useRead<Page<Record<string, unknown>>>(resource, apiQuery(resource, search));
  return <><Filters resource={resource} /><QueryState query={query}>{(data, meta) => <><EvidenceRows page={data} zone={meta.timezone} /><Pager page={data} /></>}</QueryState></>;
}
function CanonicalList() {
  const [search] = useSearchParams(); const query = useRead<Page<CanonicalEvent>>('canonical-events', apiQuery('canonical-events', search));
  return <><p className="intro">Original saved history in ascending canonical ID order, with cursor access beyond the first 50 records.</p><Filters resource="canonical-events" /><QueryState query={query}>{(data, meta) => <><CanonicalRows page={data} zone={meta.timezone} /><Pager page={data} /></>}</QueryState></>;
}
export function JobScreen() {
  const {id = ''} = useParams(); const query = useRead<JobDetail>(`jobs/${encodeURIComponent(id)}`);
  return <><Link to="/jobs">Back to jobs</Link><h1>Job {id}</h1><QueryState query={query}>{(j, meta, stale) => <>
    <h2><bdi dir="auto">{j.source_title || 'Article title unavailable'}</bdi></h2><p className="link-row">{safeLink(j.source_url) && <a href={safeLink(j.source_url)} rel="noreferrer">Original article</a>}{j.source_id && <Link to={`/sources/${j.source_id}`}>Source evidence</Link>}{typeof j.publication?.ghost_id === 'string' && <a href={`/ghost/#/editor/post/${encodeURIComponent(j.publication.ghost_id)}`}>Open existing Ghost post</a>}</p>
    <Card className="evidence-panel"><h2>Actual route</h2><p><strong>{j.route}</strong> · <Status value={j.status} /></p>{j.fast_track && <p>Telegram fast-track bypasses automatic discovery, freshness and source assessment. Skipped stages are not passes.</p>}
      <ol className="stages">{j.stages.map(s => <li key={s.stage}><span>{human(s.stage)}</span><Status value={s.state} /></li>)}</ol>
      <Fields zone={meta.timezone} values={{captured_at: j.captured_at, article_captured_at: j.article_captured_at, source_published_at: j.source_published_at, generation_attempts: j.attempts, retry_state: j.retry_state, available_at: j.available_at, lease_until: j.lease_until, acquisition_policy: j.acquisition_policy, acquisition_phase: j.acquisition_phase, acquisition_attempts: j.acquisition_attempts, acquisition_failure_code: j.acquisition_failure_code, image_policy: j.image_policy}} />
      {j.generation_evidence && <><h3>Generation evidence</h3><Fields values={j.generation_evidence} zone={meta.timezone} /></>}
    </Card>
    <Card className="evidence-panel"><h2>Ghost delivery and image verification</h2><p>Intended status and acknowledgement do not establish the current Ghost state. A terminal image checkpoint or accepted receipt does not prove image association.</p>
      {j.publication ? <Fields values={j.publication} zone={meta.timezone} /> : <p>No publication evidence supplied.</p>}
      <div className="verification"><div><h3>Last verified Ghost state</h3><Status value={j.ghost_verification.status} /> <Status value={stale ? 'stale' : j.ghost_verification.freshness} /><Fields values={j.ghost_verification} zone={meta.timezone} /></div><div><h3>Last verified image association</h3><Status value={j.image_verification.status} /> <Status value={stale ? 'stale' : j.image_verification.freshness} /><Fields values={j.image_verification} zone={meta.timezone} /></div></div>
    </Card>
    <Card className="evidence-panel"><h2>Independent branches</h2><p className="muted">These records are not a serial pipeline. Buffer acceptance is not confirmed X send. Preference versions describe the saved mechanism; planned retrieval is not inferred.</p>{Object.entries(j.branches).map(([name, page]) => <div className="branch" key={name}><h3>{human(name)}</h3><EvidenceRows page={page} zone={meta.timezone} /><CollectionLinks page={page} /></div>)}<p className="notice">Native SQLite intake correlation is not supplied by this job projection. <Link to="/services?view=weekly">Browse all weekly issues</Link>{j.branches.weekly ? ' beyond the recorded job associations above.' : '; job association is unavailable.'}</p></Card>
    <Card className="evidence-panel"><h2>Canonical timeline</h2><p className="muted">Ascending canonical ID order; original saved events, not a reconstructed history.</p><CanonicalRows page={j.canonical_timeline} zone={meta.timezone} /><CollectionLinks page={j.canonical_timeline} /></Card>
    <Card className="evidence-panel"><h2>Operational occurrences</h2><EventRows page={j.events} zone={meta.timezone} /><CollectionLinks page={j.events} /></Card>
  </>}</QueryState></>;
}
export function ServicesScreen() {
  const [search] = useSearchParams();
  return <><nav className="tabs" aria-label="Service evidence"><Link to="/services" aria-current={search.get('view') !== 'weekly' ? 'page' : undefined}>Services and tasks</Link><Link to="/services?view=weekly" aria-current={search.get('view') === 'weekly' ? 'page' : undefined}>Weekly issues</Link></nav>{search.get('view') === 'weekly' ? <><h1>Weekly issues</h1><p className="intro">All recorded issues, revisions, write barriers and publication timestamps. This list is not a job-to-issue association or a current Ghost verification.</p><EvidenceList resource="weekly" /></> : <ServiceList />}</>;
}
function ServiceList() {
  const [search] = useSearchParams(); const query = useRead<Page<Service>>('services', apiQuery('services', search));
  return <><h1>Services and scheduled tasks</h1><p className="intro">A heartbeat proves a check ran. Useful progress requires a recorded completion or reconciled outcome.</p><Filters resource="services" /><QueryState query={query}>{(data, meta, stale) => <><ServiceRows page={data} zone={meta.timezone} stale={stale} /><Pager page={data} /><p className="notice">Unknown deadlines cannot establish overdue work. Missing task rows remain uncovered; no healthy state is inferred from container uptime.</p></>}</QueryState></>;
}
