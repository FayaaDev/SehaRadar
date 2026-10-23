import { useEffect, useState, type ReactNode } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { AlertCircle, CheckCircle2, CircleHelp, Clock3 } from 'lucide-react';
import type { UseQueryResult } from '@tanstack/react-query';
import { evidenceLink, freshness, ReadError, filterKeys } from './api';
import type { Envelope, Meta, Page } from './types';
import { Badge, Button, Input, Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from './ui';

export const human = (value: unknown) => value == null ? 'Unknown' : String(value).replaceAll('_', ' ');
export function Timestamp({value, zone = 'UTC'}: {value: unknown; zone?: string}) {
  if (typeof value !== 'string' || !Number.isFinite(Date.parse(value))) return <span className="muted">Unknown</span>;
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return <time dateTime={value} title={value} className="timestamp">{new Intl.DateTimeFormat('en-GB', {timeZone: 'UTC', year: 'numeric', month: 'short', day: '2-digit'}).format(new Date(value))} <span className="muted">date only</span></time>;
  let label: string;
  try { label = new Intl.DateTimeFormat('en-GB', {timeZone: zone, year: 'numeric', month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23'}).format(new Date(value)); }
  catch { label = new Date(value).toISOString(); }
  return <time dateTime={value} title={value} className="timestamp">{label} <span className="muted">{zone}</span></time>;
}
export function Status({value}: {value: unknown}) {
  const text = String(value ?? 'unknown');
  const good = ['healthy', 'success', 'fresh', 'recovered', 'sent', 'saved'].includes(text);
  const bad = ['failure', 'failed', 'unavailable', 'error', 'exhausted', 'retired'].includes(text);
  const waiting = ['stale', 'partial', 'uncertain', 'held', 'scheduled', 'attention', 'warning', 'inconclusive'].includes(text);
  const Icon = good ? CheckCircle2 : bad ? AlertCircle : waiting ? Clock3 : CircleHelp;
  return <Badge variant="secondary" className={`status ${good ? 'good' : bad ? 'bad' : waiting ? 'waiting' : ''}`}><Icon size={14} aria-hidden="true" />{human(text)}</Badge>;
}
export function Technical({value, title = 'Technical details'}: {value: unknown; title?: string}) {
  return <details className="technical"><summary>{title}</summary><pre dir="ltr">{JSON.stringify(value, null, 2)}</pre></details>;
}
export function Fields({values, zone}: {values: Record<string, unknown>; zone: string}) {
  return <dl className="fields">{Object.entries(values).map(([key, value]) => <div key={key}><dt>{human(key)}</dt><dd>{key.endsWith('_at') || key.endsWith('_until') ? <Timestamp value={value} zone={zone} /> : typeof value === 'object' && value !== null ? <Technical value={value} /> : <bdi dir="auto">{typeof value === 'boolean' ? value ? 'Yes' : 'No' : human(value)}</bdi>}</dd></div>)}</dl>;
}
export function DataTable({headers, children, label, empty, unavailable}: {headers: string[]; children: ReactNode; label: string; empty?: boolean; unavailable?: boolean}) {
  if (unavailable) return <p className="notice">{label}: evidence unavailable.</p>;
  return <div className="table-scroll" role="region" aria-label={`${label}; scroll horizontally for all columns`} tabIndex={0} onKeyDown={event => {
    if (event.target !== event.currentTarget || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || !['ArrowLeft', 'ArrowRight'].includes(event.key) || event.currentTarget.scrollWidth <= event.currentTarget.clientWidth) return;
    event.preventDefault(); event.currentTarget.scrollBy({left: event.key === 'ArrowRight' ? 40 : -40});
  }}><Table><caption>{label}</caption><TableHeader><TableRow>{headers.map(h => <TableHead key={h}>{h}</TableHead>)}</TableRow></TableHeader><TableBody>{empty ? <TableRow><TableCell colSpan={headers.length}><p className="empty">No matching records in the available evidence.</p></TableCell></TableRow> : children}</TableBody></Table></div>;
}
export function PageNotice({page}: {page: Page<unknown>}) {
  return page.available === false ? <><p role="status" className="notice">This collection is unavailable, not empty.</p>{page.coverage && <p className="notice">{page.coverage}</p>}</> : page.truncated ? <p className="notice">Only the first 50 records are supplied by this detail endpoint. Further detail is unavailable here.</p> : null;
}
export function Pager({page}: {page: Page<unknown>}) {
  const [search, setSearch] = useSearchParams();
  const navigate = useNavigate();
  function go(cursor: string | null) {
    const target = evidenceLink(page.href, cursor, search.get('limit'));
    if (target) { navigate(target); return; }
    const params = new URLSearchParams(search);
    params.delete('cursor');
    if (cursor) params.set('cursor', cursor);
    setSearch(params);
  }
  return <div className="pager"><span className="muted">{page.items.length} records on this page · live lists can change between pages</span><Button variant="outline" disabled={!search.has('cursor')} onClick={() => go(null)}>First page / refresh</Button><Button variant="outline" disabled={!page.next_cursor} onClick={() => go(page.next_cursor!)}>Next page</Button></div>;
}
export function CollectionLinks({page}: {page: Page<unknown>}) {
  const first = evidenceLink(page.href);
  const next = page.next_cursor && evidenceLink(page.href, page.next_cursor);
  return first ? <p className="link-row"><Link to={first}>Browse all matching records</Link>{next && <Link to={next}>Next page of matching records</Link>}</p> : null;
}
const options: Record<string, string[]> = {severity: ['info', 'warning', 'error'], retry_state: ['none', 'scheduled', 'running', 'exhausted', 'held', 'unknown'], lifecycle: ['active', 'recovered'], live_only: ['true', 'false'], outcome: ['success', 'failure', 'expected', 'attention', 'uncertain'], activity: ['captured', 'generated', 'draft_delivery', 'discovered', 'article_capture']};
export function Filters({resource}: {resource: string}) {
  const [search, setSearch] = useSearchParams();
  const keys = filterKeys[resource] ?? [];
  return <form className="filters" key={`${resource}:${search.toString()}`} onSubmit={event => {
    event.preventDefault(); const data = new FormData(event.currentTarget); const next = new URLSearchParams();
    if (search.get('view')) next.set('view', search.get('view')!);
    for (const key of keys) { const value = String(data.get(key) ?? '').trim(); if (value) next.set(key, value); }
    setSearch(next);
  }}>
    {keys.map(key => <label key={key}>{key === 'from' ? 'History from (inclusive)' : key === 'to' ? 'History to (exclusive)' : human(key)}
      {options[key] ? <select name={key} defaultValue={search.get(key) ?? ''}><option value="">All</option>{options[key].map(v => <option key={v} value={v}>{human(v)}</option>)}</select> : <Input name={key} defaultValue={search.get(key) ?? ''} placeholder={['from', 'to'].includes(key) ? '2026-10-22T00:00:00+03:00' : undefined} aria-label={human(key)} />}
    </label>)}
    <Button type="submit">Apply filters</Button><Button variant="outline" type="button" onClick={() => setSearch(search.get('view') ? {view: search.get('view')!} : {})}>Clear filters</Button>
    {keys.includes('from') && <p className="filter-note">Use offset-aware timestamps. History filters select this evidence view; overview backlog and health remain current.</p>}
  </form>;
}
export function QueryState<T>({query, children}: {query: UseQueryResult<Envelope<T>, Error>; children: (data: T, meta: Meta, stale: boolean) => ReactNode}) {
  const [search] = useSearchParams();
  const firstPage = new URLSearchParams(search);
  firstPage.delete('cursor');
  const [now, setNow] = useState(Date.now);
  const [hadFailure, setHadFailure] = useState(false);
  useEffect(() => { const timer = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  useEffect(() => { if (query.isError) setHadFailure(true); }, [query.isError]);
  const meta = query.data?.meta;
  const state = freshness(meta, query.isError, now);
  const error = query.error instanceof ReadError ? query.error : null;
  const session = error && ([401, 403].includes(error.status) || error.code === 'session_or_response_invalid');
  return <>
    <div className="freshness" role="status"><Status value={state} />{meta && <span>Observed <Timestamp value={meta.freshness.observed_at} zone={meta.timezone} /></span>}<span>Polling every 15 seconds{query.isFetching ? ' · refreshing' : ''}</span></div>
    {!meta && <p className="notice">Coverage is unknown. Host-wide loss detection is unavailable; the external observer is deferred.</p>}
    {query.isPending && <p role="status" className="notice">Loading monitoring evidence…</p>}
    {query.isError && <div className="notice error" role="alert"><strong>{session ? 'Session expired or access unavailable.' : error?.status === 404 ? 'Record not found.' : 'Monitoring request failed.'}</strong> {query.data ? 'Retained data is stale; it does not establish current health.' : 'No current evidence is available.'} <Button onClick={() => query.refetch()}>Refresh read</Button>{session && <a href="/monitoring/">Reload owner session</a>}{(error?.status === 410 || (error?.status === 422 && search.has('cursor'))) && <Link to={`?${firstPage}`}>Return to the first page</Link>}</div>}
    {hadFailure && !query.isError && query.data && <p role="status" className="notice">Connection recovered. The latest response is shown below.</p>}
    {meta && <details className="coverage"><summary>Partial coverage · host-wide loss detection unavailable{meta.coverage.missing_components.length ? ` · ${meta.coverage.missing_components.length} missing components` : ''}</summary>
      <p>A same-host monitor cannot detect total host loss. History before activation or after detail expiry is unavailable.</p>
      <p>Current state as of <Timestamp value={meta.current_state_as_of ?? meta.as_of} zone={meta.timezone} />. History retained from <Timestamp value={meta.coverage.detail_from} zone={meta.timezone} />.</p>
      <p>Missing components: {meta.coverage.missing_components.join(', ') || 'None reported'}.</p>
      {meta.errors.map(e => <p key={`${e.component}:${e.code}`}><strong>{human(e.component)}:</strong> {e.summary} <code>{e.code}</code></p>)}
      {meta.coverage.gaps.length > 0 && <Technical title={`${meta.coverage.gaps.length} coverage gaps`} value={meta.coverage.gaps} />}
    </details>}
    {query.data && query.data.data === null && <p className="notice">Requested evidence is unavailable. This is not a successful empty result.</p>}
    {query.data?.data != null && meta && children(query.data.data, meta, state !== 'fresh')}
  </>;
}
