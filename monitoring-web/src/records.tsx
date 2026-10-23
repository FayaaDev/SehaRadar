import { Link } from 'react-router-dom';
import type { CanonicalEvent, Event, Incident, Job, Page, Service, Source } from './types';
import { evidenceLink, safeLink } from './api';
import { CollectionLinks, DataTable, Fields, human, PageNotice, Status, Technical, Timestamp } from './common';
import { TableCell as Cell, TableRow as Row } from './ui';

export function JobRows({page, zone}: {page: Page<Job>; zone: string}) {
  if (page.available === false) return <PageNotice page={page} />;
  return <><PageNotice page={page} /><DataTable label="Article jobs" headers={['Article / job', 'State / route', 'Capture / source date', 'Attempts / next retry']} empty={!page.items.length}>{page.items.map(j => <Row key={j.id}>
    <Cell><Link to={`/jobs/${j.id}`}><bdi dir="auto">{j.source_title || `Job ${j.id}`}</bdi></Link><div className="muted">Job {j.id}{j.source_id && <> · <Link to={`/sources/${j.source_id}`}>Source details</Link></>}</div></Cell>
    <Cell><Status value={j.status} /><div>{j.route}</div><span className="muted">{human(j.acquisition_phase)}</span></Cell>
    <Cell><Timestamp value={j.article_captured_at} zone={zone} /><div className="muted">Source published</div><Timestamp value={j.source_published_at} zone={zone} /></Cell>
    <Cell>{j.attempts} generation attempts · <Status value={j.retry_state} /><div><Timestamp value={j.available_at} zone={zone} /></div></Cell>
  </Row>)}</DataTable></>;
}
export function IncidentRows({page, zone}: {page: Page<Incident>; zone: string}) {
  if (page.available === false) return <PageNotice page={page} />;
  return <><PageNotice page={page} /><DataTable label="Incidents" headers={['What happened', 'Affected scope', 'Lifecycle / retry', 'Occurrences / attempts', 'First / last occurrence']} empty={!page.items.length}>{page.items.map(i => <Row key={i.incident_id}>
    <Cell><Link to={`/incidents/${encodeURIComponent(i.incident_id)}`}>{human(i.code)}</Link><div>{human(i.component)} · {human(i.operation)}</div><Status value={i.severity} /></Cell>
    <Cell>{human(i.scope_kind)} <bdi>{i.scope_id}</bdi>{i.impact_scope && <div>Impact: {human(i.impact_scope)}</div>}{i.job_id && <div><Link to={`/jobs/${i.job_id}`}>Job {i.job_id}</Link></div>}</Cell>
    <Cell><Status value={i.lifecycle} /><div><Status value={i.retry_state} /></div></Cell><Cell>{i.occurrence_count} occurrences<br />{i.attempt_count} distinct attempts</Cell>
    <Cell><Timestamp value={i.first_occurred_at} zone={zone} /><br /><Timestamp value={i.last_occurred_at} zone={zone} />{i.duration_seconds != null && <div>{i.duration_seconds} seconds · {human(i.duration_basis)}</div>}</Cell>
  </Row>)}</DataTable></>;
}
export function SourceRows({page, zone, stale = false}: {page: Page<Source>; zone: string; stale?: boolean}) {
  if (page.available === false) return <PageNotice page={page} />;
  return <><PageNotice page={page} /><DataTable label="Source-wide discovery health (article extraction is separate)" headers={['Source', 'Watch state', 'Discovery', 'Last attempt / success', 'Last capture / next due', 'Recent articles (history)', 'Current incidents']} empty={!page.items.length}>{page.items.map(s => <Row key={s.id}>
    <Cell><Link to={`/sources/${s.id}`}><bdi dir="auto">{s.title}</bdi></Link>{safeLink(s.url) && <div><a href={safeLink(s.url)} rel="noreferrer">Original source</a></div>}</Cell>
    <Cell><Status value={s.paused ? 'paused' : s.enabled ? 'enabled' : 'disabled'} />{s.watch_verification?.verified_at ? <><div>Verification: <Status value={stale ? 'stale' : s.watch_verification.freshness} /></div><Timestamp value={s.watch_verification.verified_at} zone={zone} /></> : <div className="muted">Last synchronized detail; freshness unknown</div>}</Cell>
    <Cell><Status value={s.discovery_failed ? 'failed' : 'unknown'} /><div>Cadence: {s.cadence_seconds == null ? 'Unknown' : `${s.cadence_seconds} seconds`}</div>{s.watch_verification?.verified_at && <><div className="muted">Basis: {human(s.watch_verification.cadence_basis)}</div><div>Watch cadence: {s.watch_verification.watch_cadence_seconds == null ? 'Unknown' : `${s.watch_verification.watch_cadence_seconds} seconds`}</div></>}</Cell>
    <Cell><Timestamp value={s.last_attempt_at} zone={zone} /><br /><Timestamp value={s.last_success_at} zone={zone} />{s.last_success_at && <div className="muted">{Math.max(0, Math.floor((Date.now() - Date.parse(s.last_success_at)) / 60000))} minutes since recorded success</div>}</Cell>
    <Cell><Timestamp value={s.last_capture} zone={zone} /><br /><Timestamp value={s.next_due_at} zone={zone} /></Cell>
    <Cell>{s.recent_counts?.available ? <><div>Discovered: {s.recent_counts.discovered ?? 'Unknown'} {s.recent_counts.unit}{s.recent_counts.discovered === 1 ? '' : 's'}</div><div>Captured: {s.recent_counts.captured ?? 'Unknown'} {s.recent_counts.unit}{s.recent_counts.captured === 1 ? '' : 's'}</div>{evidenceLink(s.recent_counts.discovered_href) && <div><Link to={evidenceLink(s.recent_counts.discovered_href)!}>Discovered articles</Link></div>}{evidenceLink(s.recent_counts.captured_href) && <div><Link to={evidenceLink(s.recent_counts.captured_href)!}>Captured articles</Link></div>}<Timestamp value={s.recent_counts.range.from} zone={zone} /> to <Timestamp value={s.recent_counts.range.to} zone={zone} /><div className="muted">{s.recent_counts.coverage}</div></> : 'Article counts unavailable'}</Cell>
    <Cell>{s.current_incidents && s.current_incidents.available !== false ? <>{s.current_incidents.items.length}{s.current_incidents.next_cursor ? '+' : ''} active incident{s.current_incidents.items.length === 1 ? '' : 's'} supplied<CollectionLinks page={s.current_incidents} /></> : 'Incident evidence unavailable'}</Cell>
  </Row>)}</DataTable></>;
}
export function ServiceRows({page, zone, stale}: {page: Page<Service>; zone: string; stale: boolean}) {
  if (page.available === false) return <PageNotice page={page} />;
  return <><PageNotice page={page} /><DataTable label="Service and task observations" headers={['Component / task', 'Availability / execution', 'Heartbeat / successful pass', 'Useful progress / due', 'Eligible work / evidence']} empty={!page.items.length}>{page.items.map(s => <Row key={s.health_id}>
    <Cell>{human(s.component)}<div>{human(s.task)}</div><small>Vantage: {human(s.vantage)}</small></Cell>
    <Cell><Status value={stale ? 'stale' : s.status} /><div>{human(s.execution_state)}</div><small>Recorded: {human(s.recorded_status)}</small></Cell>
    <Cell><Timestamp value={s.heartbeat_at} zone={zone} /><br /><Timestamp value={s.last_success_at} zone={zone} /></Cell>
    <Cell><Timestamp value={s.last_progress_at} zone={zone} /><br /><Timestamp value={s.next_due_at} zone={zone} /></Cell>
    <Cell>{s.eligible_count ?? 'Unknown'} eligible<div>{human(s.coverage_reason)}</div><details><summary>Pass / lease evidence</summary><Fields zone={zone} values={{last_pass_at: s.last_pass_at, lease_expires_at: s.lease_expires_at, observed_at: s.observed_at}} /></details></Cell>
  </Row>)}</DataTable></>;
}
export function EventRows({page, zone}: {page: Page<Event>; zone: string}) {
  if (page.available === false) return <PageNotice page={page} />;
  return <><PageNotice page={page} /><DataTable label="Failure occurrences and recorded changes" headers={['Occurred', 'What happened', 'Outcome / retry', 'Correlated evidence']} empty={!page.items.length}>{page.items.map(e => <Row key={e.event_id}>
    <Cell><Timestamp value={e.occurred_at} zone={zone} /></Cell>
    <Cell>{e.summary || human(e.code)}<div className="muted">{human(e.component)} · {human(e.operation)}</div><code>{e.code}</code></Cell>
    <Cell><Status value={e.outcome} /><div><Status value={e.retry?.state} /></div>{e.retry?.next_at && <Timestamp value={e.retry.next_at} zone={zone} />}</Cell>
    <Cell>{e.references?.job_id != null && <Link to={`/jobs/${encodeURIComponent(String(e.references.job_id))}`}>Job {String(e.references.job_id)}</Link>}<Technical value={e} /></Cell>
  </Row>)}</DataTable></>;
}
export function CanonicalRows({page, zone}: {page: Page<CanonicalEvent>; zone: string}) {
  return <><PageNotice page={page} /><DataTable unavailable={page.available === false} label="Canonical job events · ascending ID order" headers={['Occurred / job', 'Event', 'Attempt / revision', 'Recorded code']} empty={!page.items.length}>{page.items.map(e => <Row key={e.id}><Cell><Timestamp value={e.occurred_at} zone={zone} /><div><Link to={`/jobs/${e.job_id}`}>Job {e.job_id}</Link></div></Cell><Cell>{human(e.event)}</Cell><Cell>{e.attempt ?? 'Unknown'} / {e.revision ?? 'Unknown'}</Cell><Cell>{human(e.code)}</Cell></Row>)}</DataTable></>;
}
