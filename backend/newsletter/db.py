import hashlib
import json
import os
from typing import Literal
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


MAX_GENERATION_ATTEMPTS = 2
MAX_PREPARATION_FAILURES = 2
ACQUISITION_POLICY = "telegram-acquisition-v1"
MAX_ACQUISITION_ATTEMPTS = 3
ACQUISITION_FAILURES = frozenset(("access_restricted", "browser_session", "no_article",
                                 "report_not_ready", "timeout", "network", "unsupported"))

Event = Literal[
    "capture_saved", "generation_started", "llm_started", "generation_completed", "generation_failed",
    "generation_recovered", "generation_retired", "generation_skipped", "generation_retry_requested", "publication_queued",
    "publication_started", "publication_write_started", "publication_published",
    "publication_failed", "publication_blocked", "publication_recovered",
    "publication_retry_requested", "story_edited", "story_approved", "story_rejected",
    "relevance_skipped", "duplicate_flagged",
    "acquisition_started", "acquisition_failed", "acquisition_retired", "acquisition_recovery_requested",
]
EVENTS = frozenset(Event.__args__)
EVENT_DETAILS = frozenset(("story_retained", "generation_error", "story_save_error",
                           "ghost_error", "ghost_revision_unconfirmed", "ghost_reconciled", "jev_non_draftable",
                           "assessment_inconclusive", "source_freshness", "source_preparation")) | ACQUISITION_FAILURES


# Public-health topics seeded once on a fresh database; editors own them afterwards.
DEFAULT_COLUMNS = (
    ("الأوبئة والأمراض المعدية",
     "تفشّي الأمراض والأوبئة والترصّد الوبائي: أعداد الحالات والوفيات، المسبّبات الجديدة أو المتحوّرة، "
     "حملات التطعيم لاحتواء التفشّي، الأمراض الحيوانية المنشأ ومقاومة مضادات الميكروبات. "
     "اختر هذا القسم لأي خبر يكون مرضٌ معدٍ محورَه الرئيسي."),
    ("الطوارئ الصحية والإنسانية",
     "الأثر الصحي للكوارث الطبيعية والنزاعات والنزوح والمجاعات، وجاهزية الأنظمة الصحية للطوارئ "
     "والاستجابة الإنسانية، عندما لا يكون المرض المعدي هو المحور الرئيسي."),
    ("السياسات والأنظمة الصحية",
     "القرارات والتشريعات الصحية، التمويل والتأمين الصحي، اعتماد الأدوية واللقاحات وسحبها، "
     "القوى العاملة الصحية، التغطية الصحية الشاملة واجتماعات المنظمات الصحية الدولية."),
    ("الأبحاث والدراسات",
     "نتائج الدراسات والتجارب السريرية والتقارير الوبائية والإحصائية الجديدة. "
     "اختره عندما تكون الدراسة نفسها هي الخبر، لا الاستجابة الحكومية لها."),
    ("الأمراض المزمنة والصحة النفسية",
     "الأمراض غير السارية مثل السكري وأمراض القلب والسرطان والسمنة، والتبغ والتغذية والنشاط البدني، "
     "والصحة النفسية والإدمان وصحة الأم والطفل خارج سياق التفشّي."),
    ("البيئة والصحة",
     "أثر المناخ والحرارة الشديدة وتلوّث الهواء والمياه وسلامة الغذاء والمواد الكيميائية على الصحة العامة."),
)

def record_event(db, job_id: int, event: Event, *, attempt: int | None = None,
                 revision: int | None = None, detail: str | None = None):
    """Call inside the state transition's transaction; never accept external text."""
    if (event not in EVENTS or (detail is not None and detail not in EVENT_DETAILS)
            or any(value is not None and (type(value) is not int or value < 0)
                   for value in (attempt, revision))):
        raise ValueError("Invalid pipeline event")
    db.execute("""INSERT INTO newsletter_events(job_id,event,attempt,revision,detail)
        VALUES (%s,%s,%s,%s,%s)""", (job_id, event, attempt, revision, detail))


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], autocommit=True,
                           row_factory=dict_row, connect_timeout=10)


def preparation_failures(db, job_id):
    # Attempt-zero failures cover saved history before preparation had its own code.
    return db.execute("""SELECT count(*) AS n FROM newsletter_events WHERE job_id=%s
        AND event='generation_failed' AND (attempt=0 OR detail='source_preparation')""",
        (job_id,)).fetchone()["n"]


def activate_assessments(db):
    """Persist first enabled startup; serialize with story creation, never backfill."""
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        return db.execute("""UPDATE newsletter_state
            SET assessment_activated_at=COALESCE(assessment_activated_at,clock_timestamp())
            WHERE id=1 RETURNING assessment_activated_at""").fetchone()["assessment_activated_at"]


def enqueue_assessment(db, story_id: int, story_revision: int, *, model: str,
                       rubric_version: str, source: dict, brief: dict, context: dict,
                       request_id: UUID | None = None):
    """Return durable row (including original inputs on replay), or None if ineligible.

    Caller supplies bounded, JSON-compatible inputs and a stable UUID for each explicit
    reassessment. Automatic work covers pending post-activation snapshots or existing
    undelivered draft intent; explicit requests may assess historical pending stories.
    Neither path changes snapshots or creates publication intent. Acquire advisory
    lock 710301 before locking the story in the caller's transaction.
    """
    with db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        if request_id is not None:
            existing = db.execute("SELECT * FROM newsletter_assessments WHERE request_id=%s", (request_id,)).fetchone()
            if existing:
                if existing["story_id"] != story_id:
                    raise ValueError("Assessment request identity already used")
                return existing
        state = {"source": source, "brief": brief, "context": context}
        serialized = json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        input_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
        story = db.execute("""SELECT s.id FROM newsletter_stories s
            CROSS JOIN newsletter_state n WHERE s.id=%s AND s.revision=%s
            AND s.review_status IN ('pending','approved') AND n.id=1
            AND NOT EXISTS (SELECT 1 FROM newsletter_publications p WHERE p.story_id=s.id
                AND (p.delivered_at IS NOT NULL OR p.ghost_id IS NOT NULL OR p.published_revision>0 OR p.mutation_pending))
            AND ((s.review_status='pending' AND (%s::uuid IS NOT NULL OR s.created_at >= n.assessment_activated_at))
                OR EXISTS (SELECT 1 FROM newsletter_publications p WHERE p.story_id=s.id
                    AND p.ghost_status='draft' AND p.ghost_id IS NULL AND p.published_revision=0 AND NOT p.mutation_pending))
            FOR UPDATE OF s""", (story_id, story_revision, request_id)).fetchone()
        if story is None:
            return None
        inserted = db.execute("""INSERT INTO newsletter_assessments
            (story_id,story_revision,model,rubric_version,source,brief,context,input_hash,request_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING *""",
            (story_id, story_revision, model, rubric_version, Jsonb(source), Jsonb(brief),
             Jsonb(context), input_hash, request_id)).fetchone()
        if inserted:
            return inserted
        if request_id is not None:
            row = db.execute("SELECT * FROM newsletter_assessments WHERE request_id=%s", (request_id,)).fetchone()
            if row["story_id"] != story_id:
                raise ValueError("Assessment request identity already used")
            return row
        return db.execute("""SELECT * FROM newsletter_assessments
            WHERE story_id=%s AND story_revision=%s AND model=%s AND rubric_version=%s
            AND request_id IS NULL""", (story_id, story_revision, model, rubric_version)).fetchone()


def initialize():
    with connect() as db, db.transaction():
        db.execute("SELECT pg_advisory_xact_lock(710301)")
        db.execute("""
            -- The superseded edition assessment table has the same name but incompatible columns.
            -- Keep it intact so old rows remain recoverable before creating the current queue.
            DO $$ DECLARE assessments regclass := to_regclass('newsletter_assessments'); BEGIN
                IF assessments IS NOT NULL
                    AND NOT EXISTS (SELECT FROM pg_attribute
                        WHERE attrelid=assessments
                        AND attname='request_id' AND NOT attisdropped) THEN
                    ALTER TABLE newsletter_assessments RENAME TO newsletter_legacy_assessments;
                END IF;
            END $$;
            CREATE TABLE IF NOT EXISTS newsletter_state (
                id integer PRIMARY KEY CHECK (id = 1),
                last_sync timestamptz, sync_error text
            );
            CREATE TABLE IF NOT EXISTS newsletter_columns (
                id serial PRIMARY KEY,
                name text NOT NULL UNIQUE,
                description text NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS newsletter_sources (
                id uuid PRIMARY KEY,
                title text NOT NULL,
                url text NOT NULL,
                enabled boolean NOT NULL DEFAULT true,
                last_capture timestamptz,
                error text
            );
            ALTER TABLE newsletter_sources ADD COLUMN IF NOT EXISTS capture_cursor text;
            ALTER TABLE newsletter_sources ADD COLUMN IF NOT EXISTS present boolean NOT NULL DEFAULT true;
            ALTER TABLE newsletter_sources ADD COLUMN IF NOT EXISTS article_mode boolean NOT NULL DEFAULT false;
            ALTER TABLE newsletter_sources ADD COLUMN IF NOT EXISTS discovery_failed boolean NOT NULL DEFAULT false;
            ALTER TABLE newsletter_sources ADD COLUMN IF NOT EXISTS last_discovery timestamptz;
            ALTER TABLE newsletter_sources ADD COLUMN IF NOT EXISTS discovery_checked_at timestamptz;
            -- Articles already listed when a source was first discovered: never generated.
            CREATE TABLE IF NOT EXISTS newsletter_baseline_articles (
                source_id uuid NOT NULL REFERENCES newsletter_sources(id),
                article_url text NOT NULL,
                recorded_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (source_id, article_url)
            );
            CREATE TABLE IF NOT EXISTS newsletter_captures (
                id bigserial PRIMARY KEY,
                source_id uuid NOT NULL REFERENCES newsletter_sources(id),
                snapshot_id text NOT NULL,
                captured_at timestamptz NOT NULL,
                raw_content text NOT NULL,
                UNIQUE(source_id, snapshot_id)
            );
            CREATE TABLE IF NOT EXISTS newsletter_jobs (
                id bigserial PRIMARY KEY,
                source_id uuid NOT NULL REFERENCES newsletter_sources(id),
                snapshot_id text NOT NULL,
                source_title text NOT NULL,
                source_url text NOT NULL,
                captured_at timestamptz NOT NULL,
                raw_content text NOT NULL,
                status text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'processing', 'failed', 'complete')),
                attempts integer NOT NULL DEFAULT 0,
                error text,
                available_at timestamptz NOT NULL DEFAULT now(),
                lease_until timestamptz,
                claim_token uuid,
                created_at timestamptz NOT NULL DEFAULT now(),
                UNIQUE(source_id, snapshot_id)
            );
            CREATE INDEX IF NOT EXISTS newsletter_jobs_ready
                ON newsletter_jobs(status, available_at);
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS article_url text;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS discovered_at timestamptz;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS article_captured_at timestamptz;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS source_published_at date;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS source_image bytea;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS source_image_mime text;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS source_image_url text;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS image_policy text;
            -- NULL policy preserves every historical job's existing retry semantics.
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS acquisition_policy text
                CHECK (acquisition_policy='telegram-acquisition-v1');
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS acquisition_attempts integer NOT NULL DEFAULT 0
                CHECK (acquisition_attempts>=0);
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS acquisition_cycle_attempts integer NOT NULL DEFAULT 0
                CHECK (acquisition_cycle_attempts BETWEEN 0 AND 3);
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS acquisition_failure_code text
                CHECK (acquisition_failure_code IN ('access_restricted','browser_session','no_article',
                    'report_not_ready','timeout','network','unsupported'));
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS acquisition_method text
                CHECK (acquisition_method IN ('browser','http'));
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS acquisition_phase text
                CHECK (acquisition_phase IN ('acquisition','generation'));
            CREATE OR REPLACE FUNCTION newsletter_acquisition_policy_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                IF NEW.acquisition_policy IS DISTINCT FROM OLD.acquisition_policy THEN
                    RAISE EXCEPTION 'Acquisition policy is immutable';
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_acquisition_policy_frozen ON newsletter_jobs;
            CREATE TRIGGER newsletter_acquisition_policy_frozen BEFORE UPDATE OF acquisition_policy
                ON newsletter_jobs FOR EACH ROW EXECUTE FUNCTION newsletter_acquisition_policy_frozen();
            CREATE TABLE IF NOT EXISTS newsletter_acquisition_recoveries (
                request_id uuid PRIMARY KEY,
                job_id bigint NOT NULL REFERENCES newsletter_jobs(id),
                acquisition_attempts integer NOT NULL CHECK (acquisition_attempts>0),
                failure_code text NOT NULL CHECK (failure_code IN ('access_restricted','browser_session','no_article',
                    'report_not_ready','timeout','network','unsupported')),
                requested_by text NOT NULL DEFAULT 'operator' CHECK (requested_by='operator'),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                UNIQUE(job_id,acquisition_attempts)
            );
            CREATE OR REPLACE FUNCTION newsletter_acquisition_recovery_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                RAISE EXCEPTION 'Acquisition recovery provenance is append-only';
            END $$;
            DROP TRIGGER IF EXISTS newsletter_acquisition_recovery_frozen ON newsletter_acquisition_recoveries;
            CREATE TRIGGER newsletter_acquisition_recovery_frozen BEFORE UPDATE OR DELETE
                ON newsletter_acquisition_recoveries FOR EACH ROW EXECUTE FUNCTION newsletter_acquisition_recovery_frozen();
            ALTER TABLE newsletter_jobs ALTER COLUMN source_id DROP NOT NULL;
            CREATE TABLE IF NOT EXISTS newsletter_fast_track (
                id bigserial PRIMARY KEY,
                bot_id bigint NOT NULL CHECK (bot_id > 0),
                telegram_user_id bigint NOT NULL CHECK (telegram_user_id > 0),
                telegram_chat_id bigint NOT NULL CHECK (telegram_chat_id < 0),
                message_id bigint NOT NULL CHECK (message_id > 0),
                original_url text NOT NULL,
                normalized_url text NOT NULL,
                policy text NOT NULL DEFAULT 'telegram-source-v1' CHECK (policy='telegram-source-v1'),
                job_id bigint NOT NULL REFERENCES newsletter_jobs(id),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                UNIQUE(bot_id,telegram_chat_id,message_id,normalized_url)
            );
            CREATE INDEX IF NOT EXISTS newsletter_fast_track_url
                ON newsletter_fast_track(telegram_chat_id,normalized_url);
            CREATE INDEX IF NOT EXISTS newsletter_fast_track_job ON newsletter_fast_track(job_id);
            CREATE OR REPLACE FUNCTION newsletter_fast_track_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                RAISE EXCEPTION 'Fast-track provenance is append-only';
            END $$;
            DROP TRIGGER IF EXISTS newsletter_fast_track_frozen ON newsletter_fast_track;
            CREATE TRIGGER newsletter_fast_track_frozen BEFORE UPDATE OR DELETE ON newsletter_fast_track
                FOR EACH ROW EXECUTE FUNCTION newsletter_fast_track_frozen();
            CREATE TABLE IF NOT EXISTS newsletter_fast_track_images (
                job_id bigint PRIMARY KEY REFERENCES newsletter_jobs(id),
                source_submission_id bigint NOT NULL REFERENCES newsletter_fast_track(id),
                bot_id bigint NOT NULL CHECK (bot_id>0),
                telegram_chat_id bigint NOT NULL CHECK (telegram_chat_id<0),
                telegram_user_id bigint NOT NULL CHECK (telegram_user_id>0),
                message_id bigint NOT NULL CHECK (message_id>0),
                source_message_id bigint NOT NULL CHECK (source_message_id>0),
                image_sha256 text NOT NULL CHECK (image_sha256 ~ '^[0-9a-f]{64}$'),
                image_mime text NOT NULL CHECK (image_mime IN ('image/jpeg','image/png','image/webp')),
                caption text NOT NULL,
                credit text NOT NULL,
                status text NOT NULL CHECK (status IN ('accepted','preserved')),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                UNIQUE (bot_id,telegram_chat_id,message_id)
            );
            DROP TRIGGER IF EXISTS newsletter_fast_track_images_frozen ON newsletter_fast_track_images;
            CREATE TRIGGER newsletter_fast_track_images_frozen BEFORE UPDATE OR DELETE ON newsletter_fast_track_images
                FOR EACH ROW EXECUTE FUNCTION newsletter_fast_track_frozen();
            ALTER TABLE newsletter_jobs ALTER COLUMN captured_at DROP NOT NULL;
            CREATE UNIQUE INDEX IF NOT EXISTS newsletter_jobs_article
                ON newsletter_jobs(source_id,article_url) WHERE article_url IS NOT NULL;
            CREATE TABLE IF NOT EXISTS newsletter_events (
                id bigserial PRIMARY KEY,
                job_id bigint NOT NULL REFERENCES newsletter_jobs(id),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                event text NOT NULL,
                attempt integer,
                revision bigint,
                detail text
            );
            CREATE INDEX IF NOT EXISTS newsletter_events_job
                ON newsletter_events(job_id,id);
            CREATE TABLE IF NOT EXISTS newsletter_stories (
                id bigserial PRIMARY KEY,
                job_id bigint NOT NULL UNIQUE REFERENCES newsletter_jobs(id),
                column_id integer NOT NULL REFERENCES newsletter_columns(id),
                headline text NOT NULL,
                body text NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            );
            -- Stories from before editorial approval existed keep their original, approved path.
            ALTER TABLE newsletter_stories ADD COLUMN IF NOT EXISTS review_status text NOT NULL DEFAULT 'approved';
            ALTER TABLE newsletter_stories ADD COLUMN IF NOT EXISTS reviewed_at timestamptz;
            -- Editorial code increments this only for actual headline/body/topic edits.
            ALTER TABLE newsletter_stories ADD COLUMN IF NOT EXISTS revision bigint NOT NULL DEFAULT 1
                CHECK (revision > 0);
            DO $$ BEGIN
                ALTER TABLE newsletter_stories ADD CONSTRAINT newsletter_stories_review_status
                    CHECK (review_status IN ('pending', 'approved', 'rejected'));
            EXCEPTION WHEN duplicate_object THEN NULL;
            END $$;
            ALTER TABLE newsletter_state ADD COLUMN IF NOT EXISTS publication_activated_at timestamptz;
            ALTER TABLE newsletter_state ADD COLUMN IF NOT EXISTS assessment_activated_at timestamptz;
            ALTER TABLE newsletter_state ADD COLUMN IF NOT EXISTS source_assessment_activated_at timestamptz;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS assessment_policy text
                CHECK (assessment_policy IS NULL OR assessment_policy='source-editorial-v1');
            CREATE OR REPLACE FUNCTION newsletter_job_assessment_policy() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                IF TG_OP='UPDATE' THEN
                    IF NEW.assessment_policy IS DISTINCT FROM OLD.assessment_policy THEN
                        RAISE EXCEPTION 'Job assessment policy is immutable';
                    END IF;
                ELSE
                    NEW.assessment_policy := NULL;
                    -- A shared state-row lock serializes INSERT with cutover without
                    -- making concurrent initialization DDL wait on an advisory lock.
                    PERFORM id FROM newsletter_state WHERE id=1 FOR SHARE;
                    IF NEW.source_id IS NOT NULL AND EXISTS (SELECT 1 FROM newsletter_state
                            WHERE id=1 AND source_assessment_activated_at IS NOT NULL) THEN
                        NEW.assessment_policy := 'source-editorial-v1';
                    END IF;
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_job_assessment_policy ON newsletter_jobs;
            CREATE TRIGGER newsletter_job_assessment_policy BEFORE INSERT OR UPDATE OF assessment_policy
                ON newsletter_jobs FOR EACH ROW EXECUTE FUNCTION newsletter_job_assessment_policy();
            CREATE TABLE IF NOT EXISTS newsletter_source_assessments (
                id bigserial PRIMARY KEY,
                job_id bigint NOT NULL REFERENCES newsletter_jobs(id),
                request_id uuid NOT NULL UNIQUE,
                automatic boolean NOT NULL,
                policy text NOT NULL CHECK (policy='source-editorial-v1'),
                model text NOT NULL CHECK (model ~ '^jev-[0-9]+[.][0-9]+[.][0-9]+$'),
                source jsonb NOT NULL CHECK (jsonb_typeof(source)='object'),
                preferences jsonb NOT NULL CHECK (jsonb_typeof(preferences)='object'),
                preference_version text NOT NULL,
                preference_input_version text NOT NULL,
                capture_hash text NOT NULL CHECK (capture_hash ~ '^[0-9a-f]{64}$'),
                input_hash text NOT NULL CHECK (input_hash ~ '^[0-9a-f]{64}$'),
                status text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','processing','failed','inconclusive','complete')),
                attempts integer NOT NULL DEFAULT 0 CHECK (attempts>=0),
                provider_failures integer NOT NULL DEFAULT 0 CHECK (provider_failures>=0),
                inconclusive_attempts integer NOT NULL DEFAULT 0 CHECK (inconclusive_attempts BETWEEN 0 AND 2),
                available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                claim_token uuid,
                claimed_at timestamptz,
                lease_until timestamptz,
                reason_code text,
                eligible boolean NOT NULL DEFAULT false,
                result jsonb CHECK (jsonb_typeof(result)='object'),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                completed_at timestamptz,
                CHECK (NOT eligible OR (status='complete' AND result IS NOT NULL)),
                CHECK (status NOT IN ('complete','inconclusive') OR (result IS NOT NULL AND completed_at IS NOT NULL))
            );
            CREATE INDEX IF NOT EXISTS newsletter_source_assessments_ready
                ON newsletter_source_assessments(status,available_at);
            CREATE INDEX IF NOT EXISTS newsletter_source_assessments_job
                ON newsletter_source_assessments(job_id,id DESC);
            CREATE TABLE IF NOT EXISTS newsletter_source_assessment_attempts (
                assessment_id bigint NOT NULL REFERENCES newsletter_source_assessments(id),
                attempt integer NOT NULL CHECK (attempt>0),
                claimed_at timestamptz NOT NULL,
                completed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                outcome text NOT NULL CHECK (outcome IN ('eligible','excluded','withheld','inconclusive','failed')),
                reason_code text,
                result jsonb,
                diagnostics jsonb NOT NULL CHECK (jsonb_typeof(diagnostics)='object'),
                PRIMARY KEY (assessment_id,attempt)
            );
            ALTER TABLE newsletter_stories ADD COLUMN IF NOT EXISTS source_assessment_id bigint
                REFERENCES newsletter_source_assessments(id);
            CREATE OR REPLACE FUNCTION newsletter_source_assessment_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                IF TG_OP='DELETE' OR TG_TABLE_NAME='newsletter_source_assessment_attempts' THEN
                    RAISE EXCEPTION 'Source assessment evidence is immutable';
                END IF;
                IF ROW(NEW.job_id,NEW.request_id,NEW.automatic,NEW.policy,NEW.model,NEW.source,
                       NEW.preferences,NEW.preference_version,NEW.preference_input_version,NEW.capture_hash,NEW.input_hash)
                    IS DISTINCT FROM ROW(OLD.job_id,OLD.request_id,OLD.automatic,OLD.policy,OLD.model,OLD.source,
                       OLD.preferences,OLD.preference_version,OLD.preference_input_version,OLD.capture_hash,OLD.input_hash) THEN
                    RAISE EXCEPTION 'Source assessment inputs are frozen';
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_source_assessment_frozen ON newsletter_source_assessments;
            CREATE TRIGGER newsletter_source_assessment_frozen BEFORE UPDATE OR DELETE
                ON newsletter_source_assessments FOR EACH ROW EXECUTE FUNCTION newsletter_source_assessment_frozen();
            DROP TRIGGER IF EXISTS newsletter_source_assessment_frozen ON newsletter_source_assessment_attempts;
            CREATE TRIGGER newsletter_source_assessment_frozen BEFORE UPDATE OR DELETE
                ON newsletter_source_assessment_attempts FOR EACH ROW EXECUTE FUNCTION newsletter_source_assessment_frozen();
            -- Frozen assessment inputs and results are independent of generation and Ghost.
            CREATE TABLE IF NOT EXISTS newsletter_assessments (
                id bigserial PRIMARY KEY,
                story_id bigint NOT NULL REFERENCES newsletter_stories(id),
                story_revision bigint NOT NULL CHECK (story_revision > 0),
                request_id uuid UNIQUE,
                model text NOT NULL CHECK (model <> ''),
                rubric_version text NOT NULL CHECK (rubric_version <> ''),
                source jsonb NOT NULL CHECK (jsonb_typeof(source) = 'object'),
                brief jsonb NOT NULL CHECK (jsonb_typeof(brief) = 'object'),
                context jsonb NOT NULL CHECK (jsonb_typeof(context) = 'object'),
                input_hash text NOT NULL CHECK (input_hash ~ '^[0-9a-f]{64}$'),
                status text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','processing','failed','complete')),
                attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
                available_at timestamptz NOT NULL DEFAULT now(),
                claim_token uuid,
                lease_until timestamptz,
                error text,
                fidelity_verdict text CHECK (fidelity_verdict IN
                    ('supported','needs_correction','insufficient_evidence')),
                fidelity_confidence double precision CHECK (fidelity_confidence BETWEEN 0 AND 1),
                evidence_score double precision CHECK (evidence_score BETWEEN 0 AND 4),
                significance_score double precision CHECK (significance_score BETWEEN 0 AND 4),
                updates_score double precision CHECK (updates_score BETWEEN 0 AND 4),
                overall_score double precision GENERATED ALWAYS AS
                    (25 * (0.40 * evidence_score + 0.35 * significance_score + 0.25 * updates_score)) STORED,
                eligible boolean,
                result jsonb CHECK (jsonb_typeof(result) = 'object'),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                completed_at timestamptz,
                CHECK (status <> 'complete' OR (fidelity_verdict IS NOT NULL
                    AND fidelity_confidence IS NOT NULL AND evidence_score IS NOT NULL
                    AND significance_score IS NOT NULL AND updates_score IS NOT NULL
                    AND eligible IS NOT NULL AND result IS NOT NULL AND completed_at IS NOT NULL))
            );
            CREATE UNIQUE INDEX IF NOT EXISTS newsletter_assessments_automatic
                ON newsletter_assessments(story_id,story_revision,model,rubric_version)
                WHERE request_id IS NULL;
            ALTER TABLE newsletter_assessments DROP CONSTRAINT IF EXISTS newsletter_assessments_fidelity_verdict_check;
            ALTER TABLE newsletter_assessments ADD CONSTRAINT newsletter_assessments_fidelity_verdict_check
                CHECK (fidelity_verdict IN ('supported','needs_correction','insufficient_evidence','draftable','non_draftable'));
            ALTER TABLE newsletter_assessments DROP CONSTRAINT IF EXISTS newsletter_assessments_check;
            ALTER TABLE newsletter_assessments ADD CONSTRAINT newsletter_assessments_check
                CHECK (status NOT IN ('complete','inconclusive') OR (fidelity_verdict IS NOT NULL
                    AND fidelity_confidence IS NOT NULL
                    AND (evidence_score IS NOT NULL OR rubric_version IN ('draftability-v1','public-health-significance-v1'))
                    AND significance_score IS NOT NULL
                    AND (updates_score IS NOT NULL OR rubric_version='public-health-significance-v1')
                    AND eligible IS NOT NULL AND result IS NOT NULL AND completed_at IS NOT NULL));
            ALTER TABLE newsletter_assessments DROP CONSTRAINT IF EXISTS newsletter_assessments_status_check;
            ALTER TABLE newsletter_assessments ADD CONSTRAINT newsletter_assessments_status_check
                CHECK (status IN ('pending','processing','failed','complete','inconclusive'));
            ALTER TABLE newsletter_assessments ADD COLUMN IF NOT EXISTS inconclusive_attempts integer NOT NULL DEFAULT 0
                CHECK (inconclusive_attempts BETWEEN 0 AND 2);
            ALTER TABLE newsletter_assessments ADD COLUMN IF NOT EXISTS reason_code text
                CHECK (reason_code IN ('uncertainty','provider_unavailable','invalid_response',
                    'saved_input_unavailable','lease_expired'));
            ALTER TABLE newsletter_assessments DROP CONSTRAINT IF EXISTS newsletter_assessments_inconclusive_check;
            ALTER TABLE newsletter_assessments ADD CONSTRAINT newsletter_assessments_inconclusive_check
                CHECK (status <> 'inconclusive' OR (inconclusive_attempts > 0 AND NOT eligible
                    AND fidelity_confidence < 0.7 AND reason_code='uncertainty'));
            CREATE TABLE IF NOT EXISTS newsletter_assessment_evaluations (
                assessment_id bigint NOT NULL REFERENCES newsletter_assessments(id),
                attempt integer NOT NULL CHECK (attempt > 0),
                result jsonb NOT NULL CHECK (jsonb_typeof(result)='object'),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                outcome text NOT NULL CHECK (outcome IN ('eligible','ineligible','inconclusive')),
                PRIMARY KEY (assessment_id,attempt)
            );
            CREATE OR REPLACE FUNCTION newsletter_assessment_evaluations_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                RAISE EXCEPTION 'Assessment evaluations are append-only';
            END $$;
            DROP TRIGGER IF EXISTS newsletter_assessment_evaluations_frozen ON newsletter_assessment_evaluations;
            CREATE TRIGGER newsletter_assessment_evaluations_frozen BEFORE UPDATE OR DELETE
                ON newsletter_assessment_evaluations FOR EACH ROW
                EXECUTE FUNCTION newsletter_assessment_evaluations_frozen();
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS relevance_version text;
            CREATE INDEX IF NOT EXISTS newsletter_assessments_ready
                ON newsletter_assessments(status,available_at);
            CREATE INDEX IF NOT EXISTS newsletter_assessments_story
                ON newsletter_assessments(story_id,story_revision,id);
            CREATE OR REPLACE FUNCTION newsletter_assessment_inputs_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                IF ROW(NEW.story_id,NEW.story_revision,NEW.request_id,NEW.model,NEW.rubric_version,
                       NEW.source,NEW.brief,NEW.context,NEW.input_hash) IS DISTINCT FROM
                   ROW(OLD.story_id,OLD.story_revision,OLD.request_id,OLD.model,OLD.rubric_version,
                       OLD.source,OLD.brief,OLD.context,OLD.input_hash) THEN
                    RAISE EXCEPTION 'Assessment inputs are frozen';
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_assessment_inputs_frozen ON newsletter_assessments;
            CREATE TRIGGER newsletter_assessment_inputs_frozen BEFORE UPDATE ON newsletter_assessments
                FOR EACH ROW EXECUTE FUNCTION newsletter_assessment_inputs_frozen();
            CREATE TABLE IF NOT EXISTS newsletter_feedback_events (
                id bigserial PRIMARY KEY,
                story_id bigint NOT NULL REFERENCES newsletter_stories(id),
                label text NOT NULL CHECK (label IN ('like','ignore','clear')),
                snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot)='object'),
                prelabel_assessment_id bigint,
                prelabel_prediction jsonb CHECK (jsonb_typeof(prelabel_prediction)='object'),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp()
            );
            ALTER TABLE newsletter_feedback_events ADD COLUMN IF NOT EXISTS ghost_staff_id text;
            ALTER TABLE newsletter_feedback_events ADD COLUMN IF NOT EXISTS semantics_version text;
            ALTER TABLE newsletter_feedback_events ADD COLUMN IF NOT EXISTS telegram_user_id bigint;
            ALTER TABLE newsletter_feedback_events ADD COLUMN IF NOT EXISTS telegram_chat_id bigint;
            ALTER TABLE newsletter_feedback_events ADD COLUMN IF NOT EXISTS telegram_message_id bigint;
            ALTER TABLE newsletter_feedback_events ADD COLUMN IF NOT EXISTS telegram_callback_id text;
            ALTER TABLE newsletter_feedback_events ADD COLUMN IF NOT EXISTS telegram_ghost_post_id text;
            CREATE UNIQUE INDEX IF NOT EXISTS newsletter_feedback_telegram_callback
                ON newsletter_feedback_events(telegram_callback_id);
            CREATE TABLE IF NOT EXISTS newsletter_telegram_publications (
                ghost_post_id text PRIMARY KEY,
                callback_id text UNIQUE NOT NULL,
                telegram_user_id bigint NOT NULL,
                telegram_chat_id bigint NOT NULL,
                message_id bigint NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                result jsonb
            );
            CREATE TABLE IF NOT EXISTS newsletter_draft_actions (
                ghost_post_id text PRIMARY KEY,
                event_id bigint UNIQUE NOT NULL REFERENCES newsletter_feedback_events(id),
                action text NOT NULL CHECK (action IN ('publish','delete')),
                result jsonb NOT NULL,
                created_at timestamptz NOT NULL DEFAULT clock_timestamp()
            );
            ALTER TABLE newsletter_draft_actions ADD COLUMN IF NOT EXISTS statement text
                CHECK (statement IS NULL OR (action='publish' AND char_length(statement) BETWEEN 1 AND 500));
            ALTER TABLE newsletter_draft_actions ADD COLUMN IF NOT EXISTS statement_message_id bigint
                CHECK (statement_message_id IS NULL OR (statement IS NOT NULL AND statement_message_id > 0));
            CREATE OR REPLACE FUNCTION newsletter_draft_statement_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                IF TG_OP='DELETE' THEN
                    IF OLD.statement IS NOT NULL THEN RAISE EXCEPTION 'Statement association is immutable'; END IF;
                    RETURN OLD;
                END IF;
                IF ROW(NEW.statement,NEW.statement_message_id) IS DISTINCT FROM ROW(OLD.statement,OLD.statement_message_id)
                    OR (OLD.statement IS NOT NULL AND ROW(NEW.event_id,NEW.ghost_post_id,NEW.action)
                        IS DISTINCT FROM ROW(OLD.event_id,OLD.ghost_post_id,OLD.action)) THEN
                    RAISE EXCEPTION 'Statement association is immutable';
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_draft_statement_frozen ON newsletter_draft_actions;
            CREATE TRIGGER newsletter_draft_statement_frozen BEFORE UPDATE OR DELETE ON newsletter_draft_actions
                FOR EACH ROW EXECUTE FUNCTION newsletter_draft_statement_frozen();
            CREATE INDEX IF NOT EXISTS newsletter_feedback_story
                ON newsletter_feedback_events(story_id,id DESC);
            CREATE OR REPLACE FUNCTION newsletter_feedback_append_only() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                RAISE EXCEPTION 'Feedback events are append-only';
            END $$;
            DROP TRIGGER IF EXISTS newsletter_feedback_append_only ON newsletter_feedback_events;
            CREATE TRIGGER newsletter_feedback_append_only BEFORE UPDATE OR DELETE ON newsletter_feedback_events
                FOR EACH ROW EXECUTE FUNCTION newsletter_feedback_append_only();
            CREATE TABLE IF NOT EXISTS newsletter_editorial_memory_runs (
                id bigserial PRIMARY KEY,
                vote_cutoff bigint NOT NULL CHECK (vote_cutoff >= 0),
                previous_version bigint,
                rebuild boolean NOT NULL,
                rebuild_requested bigint NOT NULL,
                covered_event_ids bigint[] NOT NULL,
                active_event_ids bigint[] NOT NULL,
                input_event_ids bigint[] NOT NULL,
                provider text NOT NULL,
                model text NOT NULL,
                prompt_version text NOT NULL,
                status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','complete','superseded')),
                cursor integer NOT NULL DEFAULT 0 CHECK (cursor >= 0),
                summary text NOT NULL DEFAULT '' CHECK (char_length(summary) <= 2200),
                attempts integer NOT NULL DEFAULT 0 CHECK (attempts >= 0),
                available_at timestamptz NOT NULL DEFAULT now(),
                error text,
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                completed_at timestamptz
            );
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='newsletter_editorial_memory_runs'::regclass
                        AND conname='newsletter_editorial_memory_runs_status_check'
                        AND pg_get_constraintdef(oid) LIKE '%superseded%') THEN
                    ALTER TABLE newsletter_editorial_memory_runs DROP CONSTRAINT IF EXISTS newsletter_editorial_memory_runs_status_check;
                    ALTER TABLE newsletter_editorial_memory_runs ADD CONSTRAINT newsletter_editorial_memory_runs_status_check
                        CHECK (status IN ('pending','complete','superseded'));
                END IF;
            END $$;
            CREATE UNIQUE INDEX IF NOT EXISTS newsletter_editorial_memory_pending
                ON newsletter_editorial_memory_runs((true)) WHERE status='pending';
            CREATE TABLE IF NOT EXISTS newsletter_editorial_memory_versions (
                id bigserial PRIMARY KEY,
                run_id bigint NOT NULL UNIQUE REFERENCES newsletter_editorial_memory_runs(id),
                content text NOT NULL CHECK (char_length(content) BETWEEN 1 AND 2200 AND btrim(content) <> ''),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp()
            );
            CREATE TABLE IF NOT EXISTS newsletter_editorial_memory_state (
                id integer PRIMARY KEY CHECK (id=1),
                version_id bigint REFERENCES newsletter_editorial_memory_versions(id),
                rebuild_requested bigint NOT NULL DEFAULT 0,
                completed_rebuild bigint NOT NULL DEFAULT 0,
                rebuilt_at timestamptz,
                artifact_error text
            );
            INSERT INTO newsletter_editorial_memory_state(id) VALUES (1) ON CONFLICT DO NOTHING;
            CREATE OR REPLACE FUNCTION newsletter_editorial_memory_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                IF TG_OP='DELETE' OR TG_TABLE_NAME='newsletter_editorial_memory_versions' THEN
                    RAISE EXCEPTION 'Editorial memory provenance is immutable';
                END IF;
                IF ROW(NEW.vote_cutoff,NEW.previous_version,NEW.rebuild,NEW.rebuild_requested,
                       NEW.covered_event_ids,NEW.active_event_ids,NEW.input_event_ids,
                       NEW.provider,NEW.model,NEW.prompt_version) IS DISTINCT FROM
                   ROW(OLD.vote_cutoff,OLD.previous_version,OLD.rebuild,OLD.rebuild_requested,
                       OLD.covered_event_ids,OLD.active_event_ids,OLD.input_event_ids,
                        OLD.provider,OLD.model,OLD.prompt_version) OR OLD.status<>'pending' THEN
                    RAISE EXCEPTION 'Editorial memory provenance is immutable';
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_editorial_memory_frozen ON newsletter_editorial_memory_runs;
            CREATE TRIGGER newsletter_editorial_memory_frozen BEFORE UPDATE OR DELETE ON newsletter_editorial_memory_runs
                FOR EACH ROW EXECUTE FUNCTION newsletter_editorial_memory_frozen();
            DROP TRIGGER IF EXISTS newsletter_editorial_memory_frozen ON newsletter_editorial_memory_versions;
            CREATE TRIGGER newsletter_editorial_memory_frozen BEFORE UPDATE OR DELETE ON newsletter_editorial_memory_versions
                FOR EACH ROW EXECUTE FUNCTION newsletter_editorial_memory_frozen();
            CREATE TABLE IF NOT EXISTS newsletter_publications (
                story_id bigint PRIMARY KEY REFERENCES newsletter_stories(id),
                integration_id uuid NOT NULL UNIQUE,
                ghost_id text UNIQUE,
                publication_url text,
                status text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','processing','published','failed','blocked')),
                revision bigint NOT NULL DEFAULT 1,
                published_revision bigint NOT NULL DEFAULT 0,
                sent_revision bigint,
                mutation_pending boolean NOT NULL DEFAULT false,
                attempts integer NOT NULL DEFAULT 0,
                available_at timestamptz NOT NULL DEFAULT now(),
                lease_until timestamptz,
                claim_token uuid,
                error text
            );
            CREATE INDEX IF NOT EXISTS newsletter_publications_ready
                ON newsletter_publications(status, available_at);
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS generated_image bytea;
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS image_mime text;
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS image_url text;
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS image_attempted boolean NOT NULL DEFAULT false;
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS image_mutation_pending boolean NOT NULL DEFAULT false;
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS image_completed boolean NOT NULL DEFAULT false;
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS source_image_rejected boolean NOT NULL DEFAULT false;
            -- One newsletter draft per epidemiological week (week_start is its first day), created once in Ghost.
            CREATE TABLE IF NOT EXISTS newsletter_digests (
                id bigserial PRIMARY KEY,
                week_start date NOT NULL UNIQUE,
                integration_id uuid NOT NULL UNIQUE,
                status text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'delivered', 'failed', 'blocked')),
                title text,
                html text,
                story_count integer,
                ghost_id text,
                ghost_url text,
                mutation_pending boolean NOT NULL DEFAULT false,
                attempts integer NOT NULL DEFAULT 0,
                error text,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz
            );
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS epi_year integer;
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS epi_week integer;
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS epi_system text;
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS selection_inputs jsonb
                CHECK (jsonb_typeof(selection_inputs) = 'object');
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS managed_html text;
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS revision bigint NOT NULL DEFAULT 1;
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS pending_update jsonb
                CHECK (jsonb_typeof(pending_update) = 'object');
            ALTER TABLE newsletter_digests ADD COLUMN IF NOT EXISTS first_published_at timestamptz;
            -- Print versions/artifacts are independent of digital and article delivery markers.
            CREATE TABLE IF NOT EXISTS newsletter_print_editions (
                digest_id bigint PRIMARY KEY REFERENCES newsletter_digests(id),
                current_version bigint NOT NULL DEFAULT 0 CHECK (current_version >= 0),
                artifact_version bigint,
                requested_version bigint,
                status text NOT NULL DEFAULT 'idle'
                    CHECK (status IN ('idle','queued','rendering','failed','ready')),
                attempts integer NOT NULL DEFAULT 0,
                available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                claim_token uuid,
                lease_until timestamptz,
                error text
            );
            CREATE TABLE IF NOT EXISTS newsletter_print_versions (
                digest_id bigint NOT NULL REFERENCES newsletter_print_editions(digest_id),
                version bigint NOT NULL CHECK (version > 0),
                composition jsonb NOT NULL CHECK (jsonb_typeof(composition)='object'),
                sources jsonb NOT NULL CHECK (jsonb_typeof(sources)='object'),
                dictionaries jsonb NOT NULL CHECK (jsonb_typeof(dictionaries)='object'),
                frozen_html text,
                html_sha256 text,
                template_version text,
                preview_checks jsonb,
                approved_at timestamptz,
                artifact bytea,
                artifact_sha256 text,
                artifact_checks jsonb,
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                PRIMARY KEY (digest_id,version),
                CHECK (approved_at IS NULL OR (frozen_html IS NOT NULL AND html_sha256 IS NOT NULL)),
                CHECK (artifact IS NULL OR (approved_at IS NOT NULL AND artifact_sha256 IS NOT NULL))
            );
            CREATE INDEX IF NOT EXISTS newsletter_print_ready
                ON newsletter_print_editions(available_at) WHERE requested_version IS NOT NULL;
            CREATE OR REPLACE FUNCTION newsletter_print_frozen() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                IF TG_OP='DELETE' THEN
                    RAISE EXCEPTION 'Print versions are retained';
                END IF;
                IF (NEW.digest_id,NEW.version,NEW.created_at,NEW.composition,NEW.sources,NEW.dictionaries) IS DISTINCT FROM
                   (OLD.digest_id,OLD.version,OLD.created_at,OLD.composition,OLD.sources,OLD.dictionaries) OR
                   (OLD.frozen_html IS NOT NULL AND
                    (NEW.frozen_html,NEW.html_sha256,NEW.template_version,NEW.preview_checks) IS DISTINCT FROM
                    (OLD.frozen_html,OLD.html_sha256,OLD.template_version,OLD.preview_checks)) OR
                   (OLD.approved_at IS NOT NULL AND
                    (NEW.frozen_html,NEW.html_sha256,NEW.template_version,NEW.preview_checks,NEW.approved_at)
                    IS DISTINCT FROM
                    (OLD.frozen_html,OLD.html_sha256,OLD.template_version,OLD.preview_checks,OLD.approved_at)) OR
                   (OLD.artifact IS NOT NULL AND
                    (NEW.artifact,NEW.artifact_sha256,NEW.artifact_checks) IS DISTINCT FROM
                    (OLD.artifact,OLD.artifact_sha256,OLD.artifact_checks)) THEN
                    RAISE EXCEPTION 'Print version is immutable';
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_print_frozen ON newsletter_print_versions;
            CREATE TRIGGER newsletter_print_frozen BEFORE UPDATE OR DELETE ON newsletter_print_versions
                FOR EACH ROW EXECUTE FUNCTION newsletter_print_frozen();
            -- Editors choose at approval whether Ghost receives a public post or a draft.
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS ghost_status text NOT NULL DEFAULT 'published';
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS ghost_only boolean NOT NULL DEFAULT false;
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS created_at timestamptz NOT NULL DEFAULT clock_timestamp();
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS assessment_tags text[];
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS assessment_hold_id bigint
                CHECK (assessment_hold_id > 0);
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS assessment_hold_reason text
                CHECK (assessment_hold_reason IN ('assessment_inconclusive','assessment_rejected','coverage_preference'));
            DO $$ BEGIN
                ALTER TABLE newsletter_publications ADD CONSTRAINT newsletter_publications_ghost_status
                    CHECK (ghost_status IN ('published', 'draft'));
            EXCEPTION WHEN duplicate_object THEN NULL;
            END $$;
            -- Pre-generation screening: health relevance (skipped jobs) and possible duplicates.
            DO $$ BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='newsletter_jobs'::regclass
                        AND conname='newsletter_jobs_status_check' AND pg_get_constraintdef(oid) LIKE '%retired%') THEN
                    ALTER TABLE newsletter_jobs DROP CONSTRAINT IF EXISTS newsletter_jobs_status_check;
                    ALTER TABLE newsletter_jobs ADD CONSTRAINT newsletter_jobs_status_check
                        CHECK (status IN ('pending', 'processing', 'failed', 'complete', 'skipped', 'retired'));
                END IF;
            END $$;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS relevance real;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS relevance_override boolean NOT NULL DEFAULT false;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS embedding bytea;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS embedding_model text;
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS duplicate_of_job bigint REFERENCES newsletter_jobs(id);
            ALTER TABLE newsletter_jobs ADD COLUMN IF NOT EXISTS duplicate_score real;
            -- When the story reached Ghost; social webhooks announce only stories delivered after a target was added.
            ALTER TABLE newsletter_publications ADD COLUMN IF NOT EXISTS delivered_at timestamptz;
            -- Activation is this empty table: only future first-delivery finishes enqueue.
            CREATE TABLE IF NOT EXISTS newsletter_telegram_announcements (
                ghost_post_id text PRIMARY KEY CHECK (ghost_post_id ~ '^[0-9a-f]{24}$'),
                story_id bigint NOT NULL UNIQUE REFERENCES newsletter_stories(id),
                status text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending','sending','sent','uncertain','skipped')),
                token text CHECK (token ~ '^[0-9a-f]{24}$'),
                message_id bigint CHECK (message_id > 0),
                receipts jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(receipts)='object'),
                created_at timestamptz NOT NULL DEFAULT clock_timestamp()
            );
            CREATE INDEX IF NOT EXISTS newsletter_telegram_announcements_pending
                ON newsletter_telegram_announcements(created_at,ghost_post_id) WHERE status='pending';
            -- Buffer X has its own activation and outbox; retired social rows are untouched.
            CREATE TABLE IF NOT EXISTS newsletter_buffer_x_state (
                id integer PRIMARY KEY CHECK (id=1),
                activated_at timestamptz,
                organization_id text,
                channel_id text,
                error text,
                checked_at timestamptz
            );
            INSERT INTO newsletter_buffer_x_state(id) VALUES (1) ON CONFLICT DO NOTHING;
            CREATE TABLE IF NOT EXISTS newsletter_buffer_x_outbox (
                story_id bigint PRIMARY KEY REFERENCES newsletter_stories(id),
                status text NOT NULL DEFAULT 'waiting' CHECK (status IN
                    ('waiting','processing','failed','held','submitted','sent','error','excluded')),
                reason_code text,
                ghost_post_id text,
                channel_id text,
                payload jsonb CHECK (jsonb_typeof(payload)='object'),
                buffer_post_id text UNIQUE,
                buffer_status text,
                external_link text,
                mutation_pending boolean NOT NULL DEFAULT false,
                attempts integer NOT NULL DEFAULT 0 CHECK (attempts>=0),
                available_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                claim_token uuid,
                lease_until timestamptz,
                created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
                checked_at timestamptz,
                submitted_at timestamptz,
                sent_at timestamptz,
                CHECK (payload IS NULL OR (channel_id IS NOT NULL AND ghost_post_id IS NOT NULL)),
                CHECK (NOT mutation_pending OR payload IS NOT NULL),
                CHECK (buffer_post_id IS NULL OR payload IS NOT NULL)
            );
            CREATE INDEX IF NOT EXISTS newsletter_buffer_x_ready
                ON newsletter_buffer_x_outbox(status,available_at);
            CREATE OR REPLACE FUNCTION newsletter_buffer_x_frozen() RETURNS trigger
                LANGUAGE plpgsql AS $$ BEGIN
                IF TG_OP='DELETE' THEN
                    RAISE EXCEPTION 'Buffer identity history cannot be deleted';
                END IF;
                IF TG_TABLE_NAME='newsletter_buffer_x_state' THEN
                    IF OLD.activated_at IS NOT NULL AND ROW(NEW.activated_at,NEW.organization_id,NEW.channel_id)
                        IS DISTINCT FROM ROW(OLD.activated_at,OLD.organization_id,OLD.channel_id) THEN
                        RAISE EXCEPTION 'Buffer activation is immutable';
                    END IF;
                ELSE
                    IF NEW.story_id IS DISTINCT FROM OLD.story_id
                        OR (OLD.payload IS NOT NULL AND ROW(NEW.payload,NEW.channel_id,NEW.ghost_post_id)
                            IS DISTINCT FROM ROW(OLD.payload,OLD.channel_id,OLD.ghost_post_id))
                        OR (OLD.buffer_post_id IS NOT NULL AND NEW.buffer_post_id IS DISTINCT FROM OLD.buffer_post_id)
                        OR (OLD.mutation_pending AND NOT NEW.mutation_pending AND NEW.buffer_post_id IS NULL) THEN
                        RAISE EXCEPTION 'Buffer payload, identity and uncertain-write barrier are immutable';
                    END IF;
                END IF;
                RETURN NEW;
            END $$;
            DROP TRIGGER IF EXISTS newsletter_buffer_x_frozen ON newsletter_buffer_x_state;
            CREATE TRIGGER newsletter_buffer_x_frozen BEFORE UPDATE OR DELETE ON newsletter_buffer_x_state
                FOR EACH ROW EXECUTE FUNCTION newsletter_buffer_x_frozen();
            DROP TRIGGER IF EXISTS newsletter_buffer_x_frozen ON newsletter_buffer_x_outbox;
            CREATE TRIGGER newsletter_buffer_x_frozen BEFORE UPDATE OR DELETE ON newsletter_buffer_x_outbox
                FOR EACH ROW EXECUTE FUNCTION newsletter_buffer_x_frozen();
            -- Social webhook targets are known only by a hash of their URL (the URL carries a key).
            CREATE TABLE IF NOT EXISTS newsletter_social_targets (
                target text PRIMARY KEY,
                host text NOT NULL,
                activated_at timestamptz NOT NULL DEFAULT clock_timestamp()
            );
            CREATE TABLE IF NOT EXISTS newsletter_social_deliveries (
                story_id bigint NOT NULL REFERENCES newsletter_stories(id),
                target text NOT NULL REFERENCES newsletter_social_targets(target),
                status text NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'sending', 'delivered', 'failed', 'uncertain')),
                attempts integer NOT NULL DEFAULT 0,
                available_at timestamptz NOT NULL DEFAULT now(),
                error text,
                delivered_at timestamptz,
                updated_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (story_id, target)
            );
        """)
        # Share the existing startup transaction/lock across backend and worker.
        from newsletter.monitoring_events import initialize_schema
        from newsletter.monitor import initialize_projection_schema
        initialize_schema(db)
        initialize_projection_schema(db)
        # Seed only on first initialization, never restore columns editors removed.
        if db.execute("INSERT INTO newsletter_state(id) VALUES (1) ON CONFLICT DO NOTHING RETURNING id").fetchone():
            for name, description in DEFAULT_COLUMNS:
                db.execute("INSERT INTO newsletter_columns(name,description) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                           (name, description))
        if os.getenv("GHOST_PUBLISHING_ENABLED", "false").lower() == "true":
            db.execute("""UPDATE newsletter_state SET publication_activated_at=clock_timestamp()
                WHERE id=1 AND publication_activated_at IS NULL""")
        if os.getenv("ASSESSMENT_ENABLED", os.getenv("TYPESAFE_ENABLED", "false")).lower() == "true":
            activate_assessments(db)
