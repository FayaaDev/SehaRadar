-- Run with psql -X -v ON_ERROR_STOP=1 -f this_file against the intended database,
-- in autocommit mode (no BEGIN or --single-transaction), before deploying new init code.
-- Precondition: inspect any existing newsletter_monitoring_events_ingested index's
-- definition and pg_index.indisvalid/indisready. IF NOT EXISTS does not repair an
-- invalid index left by a failed/cancelled concurrent build or check its definition.
-- If invalid or mismatched, stop and arrange a reviewed, scoped repair before retrying
-- this file. Do not blindly drop an existing index.
SET statement_timeout = '30min';
SET lock_timeout = '5s';
CREATE INDEX CONCURRENTLY IF NOT EXISTS newsletter_monitoring_events_ingested
    ON newsletter_monitoring_events(ingested_at,event_id);
RESET lock_timeout;
RESET statement_timeout;
