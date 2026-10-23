export interface Meta {
  schema_version: 1; as_of: string; current_state_as_of?: string; timezone: string;
  range: { from: string | null; to: string | null };
  freshness: { state: 'fresh' | 'stale' | 'unknown'; observed_at: string | null; stale_after_seconds: number };
  coverage: { activated_at: string | null; detail_from: string | null; host_loss: 'unavailable'; missing_components: string[]; gaps: Record<string, unknown>[] };
  partial: boolean; errors: { component: string; code: string; summary: string }[];
  pagination?: string;
}
export interface Envelope<T> { data: T | null; meta: Meta }
export interface Page<T> { items: T[]; next_cursor?: string | null; available?: boolean; truncated?: boolean; href?: string; coverage?: string }
export interface Job {
  id: string; source_id: string | null; source_title: string | null; source_url: string | null;
  captured_at: string | null; article_captured_at: string | null; source_published_at: string | null;
  created_at: string; status: string; attempts: number; available_at: string | null; lease_until: string | null;
  assessment_policy: string | null; acquisition_policy: string | null; acquisition_phase: string | null;
  acquisition_attempts: number; acquisition_failure_code: string | null; image_policy: string | null;
  fast_track: boolean; route: string; retry_state: string; observed_at: string;
}
export interface Source {
  id: string; title: string; url: string | null; enabled: boolean; paused: boolean; present: boolean;
  article_mode: boolean; last_capture: string | null; discovery_failed: boolean;
  last_discovery: string | null; discovery_checked_at: string | null; state_basis: string;
  observed_at: string | null; next_due_at: string | null; cadence_seconds: number | null;
  last_attempt_at: string | null; last_success_at: string | null;
  watch_verification?: Verification;
  recent_counts?: {available: boolean; unit: string; range: Meta['range']; basis: string; discovered: number | null; captured: number | null; discovered_href: string; captured_href: string; coverage: string};
  current_incidents?: Page<Incident>;
  seconds_since_last_success?: number | null; duration_basis?: string;
}
export interface Verification extends Record<string, unknown> {
  status: string; verified_at: string | null; freshness?: 'fresh' | 'stale' | 'unknown';
}
export interface Incident {
  incident_id: string; component: string; operation: string; scope_kind: string; scope_id: string;
  code: string; severity: string; lifecycle: string; first_occurred_at: string; last_occurred_at: string;
  qualified_at: string | null; recovered_at: string | null; occurrence_count: number; attempt_count: number;
  detected_at: string | null; retry_state: string; source_id: string | null; job_id: string | null;
  recovery_evidence: unknown; detail_expired: boolean; observed_at: string; events_href: string;
  alerts?: Page<Record<string, unknown>>;
  events: Page<Event>;
  duration_seconds?: number | null; duration_basis?: string; impact_scope?: string;
}
export interface Service {
  health_id: string; component: string; task: string; vantage: string; status: string; recorded_status: string;
  heartbeat_at: string | null; last_pass_at: string | null; last_success_at: string | null;
  last_progress_at: string | null; next_due_at: string | null; lease_expires_at: string | null;
  eligible_count: number | null; execution_state: string; coverage_reason: string | null; observed_at: string | null;
}
export interface Event {
  event_id: string; occurred_at: string; ingested_at?: string; component?: string; operation?: string;
  summary?: string; code: string; outcome?: string | null; severity?: string;
  scope?: {kind: string; id: string}; references?: Record<string, unknown>;
  retry?: { state: string; attempt: number | null; next_at: string | null }; detail?: Record<string, unknown>;
}
export interface JobDetail extends Job {
  publication: Record<string, unknown> | null;
  ghost_verification: Verification;
  image_verification: Verification;
  stages: { stage: string; state: string }[];
  branches: Record<string, Page<Record<string, unknown>>>;
  canonical_timeline: Page<CanonicalEvent>;
  events: Page<Event>; events_href: string;
  generation_evidence?: Record<string, unknown>;
}
export interface CanonicalEvent {
  id: string; job_id: string; occurred_at: string; event: string;
  attempt: number | null; revision: number | null; code: string | null;
}
export interface Count { name: string; value: number | null; unit: string; basis: string; as_of?: string; range: Meta['range']; scope?: string; href?: string }
export interface Overview {
  live_jobs: Page<Job>; attention: Page<Incident> & {jobs: Page<Pick<Job, 'id' | 'status' | 'attempts' | 'available_at' | 'lease_until'> & {reason: string; why?: string; ghost_id?: string | null; ghost_verification?: Verification}>};
  source_health: Page<Source>; recent_changes: Page<Event>; services: Page<Service>; counts: Count[];
}
