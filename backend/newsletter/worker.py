import logging
import os
import time
from threading import Thread, current_thread
from uuid import uuid4

import psycopg
import httpx

from newsletter.articles import render_page
from newsletter.assessment import assessment_loop
from newsletter.buffer_x import buffer_loop
from newsletter.monitoring_observations import (heartbeat, observe, register_worker_thread,
                                              supervise_worker_thread)
from newsletter.db import (ACQUISITION_FAILURES, ACQUISITION_POLICY, MAX_ACQUISITION_ATTEMPTS,
                           MAX_GENERATION_ATTEMPTS, MAX_PREPARATION_FAILURES, connect, initialize,
                           preparation_failures, record_event)
from newsletter.services import (ServiceError, SourceFreshnessError, approval_required, discovery_interval_hours, generate_story,
                                 llm_configured, require_fresh_source, source_max_age_days, sync_sources)
from newsletter.digest import epi_system, newsroom_timezone, scheduled_digest, scheduled_weekday
from newsletter.editorial_memory import process_editorial_memory
from newsletter.images import output_format
from newsletter.screening import (check_relevance, closest, embed, embedding_configuration, pack,
                                  relevance_configuration, RELEVANCE_VERSION)
from newsletter.publication import ghost_only, publication_loop
from newsletter import source_assessment


def recover_claims(db):
    with db.transaction():
        expired = db.execute("""SELECT * FROM newsletter_jobs WHERE status='processing'
            AND acquisition_policy=%s AND acquisition_phase='acquisition'
            AND lease_until<clock_timestamp() FOR UPDATE SKIP LOCKED""", (ACQUISITION_POLICY,)).fetchall()
        for job in expired:
            fail_acquisition(db, job, job["claim_token"], "timeout", True, expired=True)
        expired = db.execute("""SELECT j.* FROM newsletter_jobs j WHERE j.status='processing'
            AND j.assessment_policy=%s AND j.lease_until<clock_timestamp()
            AND NOT EXISTS (SELECT 1 FROM newsletter_events e WHERE e.job_id=j.id
                AND e.event='llm_started' AND e.created_at>=j.lease_until-interval '5 minutes')
            FOR UPDATE OF j SKIP LOCKED""", (source_assessment.POLICY,)).fetchall()
        for job in expired:
            fail_preparation(db, job, job["claim_token"], "Worker lease expired", expired=True)
        recovered = db.execute("""UPDATE newsletter_jobs
            SET status=CASE WHEN attempts >= %s THEN 'retired' ELSE 'pending' END,
            claim_token=NULL,lease_until=NULL,available_at=now(),
            error=CASE WHEN status='processing' THEN 'Worker lease expired' ELSE error END
            WHERE (status='processing' AND lease_until < clock_timestamp()
                    AND (acquisition_policy IS DISTINCT FROM %s OR acquisition_phase IS DISTINCT FROM 'acquisition'))
                OR (status IN ('pending','failed') AND attempts >= %s
                    AND (assessment_policy='source-editorial-v1' OR NOT EXISTS (
                        SELECT 1 FROM newsletter_state WHERE id=1 AND source_assessment_activated_at IS NOT NULL)))
            RETURNING id,attempts,status""", (MAX_GENERATION_ATTEMPTS, ACQUISITION_POLICY, MAX_GENERATION_ATTEMPTS)).fetchall()
        for job in recovered:
            record_event(db, job["id"], "generation_retired" if job["status"] == "retired" else "generation_recovered",
                         attempt=job["attempts"])


def fail_acquisition(db, job, token, code, retryable, *, expired=False):
    """Finish one durable acquisition claim without spending a generation attempt."""
    code = code if isinstance(code, str) and code in ACQUISITION_FAILURES else "network"
    terminal = (not retryable or code in ("access_restricted", "unsupported")
                or job["acquisition_cycle_attempts"] >= MAX_ACQUISITION_ATTEMPTS)
    delay = 0 if terminal else (30 if job["acquisition_cycle_attempts"] == 1 else 120)
    row = db.execute("""UPDATE newsletter_jobs SET status=%s,error=%s,acquisition_failure_code=%s,
        available_at=clock_timestamp()+(%s * interval '1 second'),claim_token=NULL,lease_until=NULL
        WHERE id=%s AND claim_token=%s AND status='processing' AND acquisition_phase='acquisition'
        AND ((%s AND lease_until<clock_timestamp()) OR (NOT %s AND lease_until>clock_timestamp()))
        RETURNING id""", ("retired" if terminal else "failed", "Article acquisition failed: " + code,
                          code, delay, job["id"], token, expired, expired)).fetchone()
    if row:
        record_event(db, job["id"], "acquisition_retired" if terminal else "acquisition_failed",
                     attempt=job["acquisition_attempts"], detail=code)


def fail_preparation(db, job, token, error, *, expired=False):
    """Bound source preparation failures independently of generation and Jev attempts."""
    owned = db.execute("""SELECT id FROM newsletter_jobs WHERE id=%s AND claim_token=%s
        AND status='processing' AND ((%s AND lease_until<clock_timestamp())
            OR (NOT %s AND lease_until>clock_timestamp())) FOR UPDATE""",
        (job["id"], token, expired, expired)).fetchone()
    if owned is None:
        return
    retired = preparation_failures(db, job["id"]) + 1 >= MAX_PREPARATION_FAILURES
    failed = db.execute("""UPDATE newsletter_jobs SET status=%s,error=%s,
        available_at=clock_timestamp()+(%s * interval '1 second'),claim_token=NULL,lease_until=NULL
        WHERE id=%s AND claim_token=%s AND status='processing'
        AND ((%s AND lease_until<clock_timestamp()) OR (NOT %s AND lease_until>clock_timestamp()))
        RETURNING id""", ("retired" if retired else "failed", error, 0 if retired else 30,
                          job["id"], token, expired, expired)).fetchone()
    if failed:
        record_event(db, job["id"], "generation_retired" if retired else "generation_failed",
                     attempt=job["attempts"], detail="source_preparation")


def screen(db, job, token):
    """Positive health gate and advisory duplicate check before generation.

    Returns True when the job needs no generation now (skipped, or its claim was lost).
    """
    relevance, duplicates = relevance_configuration(), embedding_configuration()
    if not relevance:
        raise ServiceError("Health classifier disabled; generation held for retry")
    skip, score, vector, match = False, None, None, None
    with httpx.Client(timeout=60, follow_redirects=False) as client:
        skip, score = check_relevance(client, job, relevance)
        if duplicates and not skip and job["embedding"] is None:
            vector = embed(client, job, duplicates)
    if vector is not None:
        found, similarity = closest(db, job["id"], vector, duplicates[1], duplicates[4])
        match = (found, similarity) if found is not None and similarity >= duplicates[3] else None
    with db.transaction():
        owned = db.execute("""SELECT id FROM newsletter_jobs WHERE id=%s AND claim_token=%s
            AND status='processing' AND lease_until>clock_timestamp() FOR UPDATE""", (job["id"], token)).fetchone()
        if not owned:
            return True
        if skip:
            db.execute("""UPDATE newsletter_jobs SET status='skipped',relevance=%s,error=NULL,
                claim_token=NULL,lease_until=NULL WHERE id=%s""", (score, job["id"]))
            record_event(db, job["id"], "relevance_skipped", attempt=job["attempts"] + 1)
            return True
        if score is not None:
            db.execute("UPDATE newsletter_jobs SET relevance=%s,relevance_version=%s WHERE id=%s",
                       (score, RELEVANCE_VERSION, job["id"]))
        if vector is not None:
            db.execute("""UPDATE newsletter_jobs SET embedding=%s,embedding_model=%s,duplicate_of_job=%s,
                duplicate_score=%s WHERE id=%s""", (pack(vector), duplicates[1], match and match[0],
                                                  match and round(match[1], 4), job["id"]))
            if match:
                record_event(db, job["id"], "duplicate_flagged", attempt=job["attempts"] + 1)
    return False


def process_one(job_id=None, *, fast_track_only=False):
    with connect() as db:
        recover_claims(db)
        model_ready = llm_configured()
        token = uuid4()
        with db.transaction():
            db.execute("SELECT pg_advisory_xact_lock(710301)")
            job = db.execute("""SELECT j.*,j.source_id IS NULL AND EXISTS (SELECT 1 FROM newsletter_fast_track f
                    WHERE f.job_id=j.id AND f.policy='telegram-source-v1') AS fast_track
                FROM newsletter_jobs j LEFT JOIN newsletter_sources s ON s.id=j.source_id
                WHERE j.status IN ('pending','failed') AND j.available_at <= now()
                AND ((%s AND j.source_id IS NULL AND EXISTS (SELECT 1 FROM newsletter_fast_track f
                    WHERE f.job_id=j.id AND f.policy='telegram-source-v1'))
                    OR (NOT %s AND s.enabled AND s.present AND (NOT s.article_mode OR j.article_url IS NOT NULL)))
                AND j.attempts < %s AND (%s::bigint IS NULL OR j.id=%s)
                AND (j.acquisition_policy IS DISTINCT FROM 'telegram-acquisition-v1'
                    OR j.article_captured_at IS NOT NULL OR j.acquisition_cycle_attempts<3)
                AND (%s OR j.assessment_policy=%s OR NOT EXISTS (SELECT 1 FROM newsletter_state
                    WHERE id=1 AND source_assessment_activated_at IS NOT NULL))
                ORDER BY j.available_at, j.id FOR UPDATE OF j SKIP LOCKED LIMIT 1""",
                             (fast_track_only, fast_track_only, MAX_GENERATION_ATTEMPTS, job_id, job_id,
                              fast_track_only, source_assessment.POLICY)).fetchone()
            if job is None:
                return False
            source_policy = job["assessment_policy"] == source_assessment.POLICY
            if source_policy and preparation_failures(db, job["id"]) >= MAX_PREPARATION_FAILURES:
                db.execute("UPDATE newsletter_jobs SET status='retired',claim_token=NULL,lease_until=NULL WHERE id=%s",
                           (job["id"],))
                record_event(db, job["id"], "generation_retired", attempt=job["attempts"], detail="source_preparation")
                return True
            acquisition_policy = job["fast_track"] and job["acquisition_policy"] == ACQUISITION_POLICY
            if not model_ready and not source_policy:
                return False
            generation_started = not source_policy and not acquisition_policy
            assessment_id = None
            acquiring = acquisition_policy and job["article_captured_at"] is None
            db.execute("""UPDATE newsletter_jobs SET status='processing', attempts=attempts+%s,
                claim_token=%s, lease_until=clock_timestamp()+interval '5 minutes', error=NULL WHERE id=%s""",
                       (int(generation_started), token, job["id"]))
            if acquisition_policy:
                db.execute("""UPDATE newsletter_jobs SET acquisition_phase=%s,
                    acquisition_attempts=acquisition_attempts+%s,
                    acquisition_cycle_attempts=acquisition_cycle_attempts+%s WHERE id=%s""",
                    ("acquisition" if acquiring else "generation", int(acquiring), int(acquiring), job["id"]))
                if acquiring:
                    job["acquisition_attempts"] += 1
                    job["acquisition_cycle_attempts"] += 1
                    record_event(db, job["id"], "acquisition_started", attempt=job["acquisition_attempts"])
            # Processing starts at claim; article capture may still precede the model.
            if generation_started:
                record_event(db, job["id"], "generation_started", attempt=job["attempts"] + 1)
        try:
            if job["article_url"] is not None and job["article_captured_at"] is None:
                with httpx.Client(timeout=90, follow_redirects=False) as client:
                    page = render_page(client, job["article_url"], "article")
                image_outcome = page.get("image_observation")
                if image_outcome in ("decoded", "not_supplied", "rejected"):
                    observe("source_image", "decode", {"decoded": "success", "not_supplied": "expected", "rejected": "failure"}[image_outcome],
                            scope={"kind": "job", "id": str(job["id"])},
                            references={"job_id": job["id"], "source_id": job["source_id"]},
                            code="image_" + image_outcome, progress=image_outcome == "decoded")
                if not job["fast_track"] and not source_policy and page["source_published_at"] is None:
                    from newsletter.digest import local_today
                    page["source_published_at"] = local_today()
                with db.transaction():
                    saved = db.execute("""UPDATE newsletter_jobs j SET raw_content=%s,
                        source_url=%s,source_title=%s,source_published_at=%s,
                        source_image=%s,source_image_mime=%s,source_image_url=%s,image_policy='source-first-v1',
                        captured_at=statement_timestamp(),article_captured_at=statement_timestamp()
                        WHERE j.id=%s AND j.claim_token=%s
                        AND j.status='processing' AND j.lease_until>clock_timestamp()
                         AND (%s OR EXISTS (SELECT 1 FROM newsletter_sources s
                             WHERE s.id=j.source_id AND s.enabled AND s.present))
                        RETURNING j.raw_content,j.source_url,j.source_title,j.source_published_at,j.captured_at,j.article_captured_at,
                            j.source_image,j.source_image_mime,j.source_image_url,j.image_policy""",
                                       (page["text"].replace("\x00", "\ufffd"), page["url"],
                                         page["title"][:500], page["source_published_at"],
                                         page.get("source_image"), page.get("source_image_mime"),
                                         page.get("source_image_url"), job["id"], token,
                                         job["fast_track"])).fetchone()
                    if saved is None:
                        return True
                    if acquisition_policy:
                        method = page.get("acquisition_method", "browser")
                        if method not in ("browser", "http"):
                            method = "browser"
                        db.execute("""UPDATE newsletter_jobs SET acquisition_method=%s,
                            acquisition_phase='generation',acquisition_failure_code=NULL WHERE id=%s""",
                            (method, job["id"]))
                    record_event(db, job["id"], "capture_saved")
                    db.execute("""UPDATE newsletter_sources SET last_capture=GREATEST(last_capture,%s)
                        WHERE id=%s""", (saved["article_captured_at"], job["source_id"]))
                job.update(saved)
            if not job["fast_track"]:
                if source_policy and job["source_published_at"] is None:
                    raise SourceFreshnessError("missing")
                require_fresh_source(job["source_published_at"])
                if source_policy:
                    # Freeze only the durable capture, while still owning the capture claim.
                    with db.transaction():
                        db.execute("SELECT pg_advisory_xact_lock(710301)")
                        owned = db.execute("""SELECT id FROM newsletter_jobs WHERE id=%s AND claim_token=%s
                            AND status='processing' AND lease_until>clock_timestamp() FOR UPDATE""",
                            (job["id"], token)).fetchone()
                        if not owned:
                            return True
                        source_assessment.ensure_assessment(db, job)
                        decision = source_assessment.status(db, job["id"], lock=True)
                        if not source_assessment.enabled() or not decision["eligible"] or not model_ready:
                            defer_source_job(db, job, token)
                            return True
                        assessment_id = decision["id"]
                elif screen(db, job, token):
                    return True
            columns = db.execute("SELECT id,name,description FROM newsletter_columns ORDER BY id").fetchall()
            with db.transaction():
                owned = db.execute("""SELECT j.id FROM newsletter_jobs j
                    LEFT JOIN newsletter_sources s ON s.id=j.source_id
                    WHERE j.id=%s AND j.claim_token=%s AND j.status='processing'
                    AND j.lease_until>clock_timestamp()
                    AND (%s OR %s OR (s.enabled AND s.present AND (NOT s.article_mode OR j.article_url IS NOT NULL)))
                    FOR UPDATE OF j""", (job["id"], token, job["fast_track"], source_policy)).fetchone()
                if not owned:
                    return True
                if source_policy:
                    source = db.execute("SELECT * FROM newsletter_sources WHERE id=%s FOR SHARE",
                                        (job["source_id"],)).fetchone()
                    if not source["enabled"] or not source["present"] or (source["article_mode"] and job["article_url"] is None):
                        defer_source_job(db, job, token)
                        return True
                    decision = source_assessment.status(db, job["id"], lock=True)
                    if not source_assessment.enabled() or not decision["eligible"] or decision["id"] != assessment_id:
                        defer_source_job(db, job, token)
                        return True
                    require_fresh_source(job["source_published_at"])
                    db.execute("UPDATE newsletter_jobs SET attempts=attempts+1 WHERE id=%s", (job["id"],))
                    record_event(db, job["id"], "generation_started", attempt=job["attempts"] + 1)
                if acquisition_policy:
                    db.execute("UPDATE newsletter_jobs SET attempts=attempts+1 WHERE id=%s", (job["id"],))
                    record_event(db, job["id"], "generation_started", attempt=job["attempts"] + 1)
                record_event(db, job["id"], "llm_started", attempt=job["attempts"] + 1)
            generation_started = True
            story = generate_story(job, columns)
            if job["fast_track"] and (len(story.headline) > 90 or len(story.body) > 700
                    or len(story.body.split("\n\n")) != 2
                    or any(not paragraph.strip() for paragraph in story.body.split("\n\n"))):
                raise ServiceError("Fast-track brief must have two paragraphs within headline/body limits")
            with db.transaction():
                # Serialize the activation boundary with startup migration.
                db.execute("SELECT pg_advisory_xact_lock(710301)")
                owned = db.execute("""SELECT j.id FROM newsletter_jobs j LEFT JOIN newsletter_sources s ON s.id=j.source_id
                    WHERE j.id=%s AND j.claim_token=%s AND j.status='processing' AND j.lease_until>clock_timestamp()
                     AND (%s OR (j.source_id IS NULL AND EXISTS (SELECT 1 FROM newsletter_fast_track f
                         WHERE f.job_id=j.id AND f.policy='telegram-source-v1'))
                         OR (s.enabled AND s.present AND (NOT s.article_mode OR j.article_url IS NOT NULL)))
                      FOR UPDATE OF j""", (job["id"], token, source_policy)).fetchone()
                if owned:
                    if source_policy:
                        source = db.execute("SELECT * FROM newsletter_sources WHERE id=%s FOR SHARE",
                                            (job["source_id"],)).fetchone()
                        if not source["enabled"] or not source["present"] or (source["article_mode"] and job["article_url"] is None):
                            defer_source_job(db, job, token)
                            return True
                        decision = source_assessment.status(db, job["id"], lock=True)
                        if not source_assessment.enabled() or not decision["eligible"] or decision["id"] != assessment_id:
                            defer_source_job(db, job, token)
                            return True
                        require_fresh_source(job["source_published_at"])
                    # Existing stories may be edited: retries never overwrite them.
                    draft_handoff = ghost_only() and not job["fast_track"]
                    review = "pending" if not job["fast_track"] and (draft_handoff or approval_required()) else "approved"
                    inserted = db.execute("""INSERT INTO newsletter_stories
                        (job_id,column_id,headline,body,review_status,source_assessment_id,created_at)
                        VALUES (%s,%s,%s,%s,%s,%s,clock_timestamp())
                        ON CONFLICT(job_id) DO NOTHING RETURNING id,created_at""",
                               (job["id"], story.column_id, story.headline, story.body, review,
                                assessment_id if source_policy else None)).fetchone()
                    queued = None
                    if inserted and (draft_handoff or review == "approved"):
                        queued = db.execute("""INSERT INTO newsletter_publications(story_id,integration_id,ghost_status,ghost_only)
                            SELECT %s,%s,%s,%s FROM newsletter_state WHERE id=1
                             AND (%s OR publication_activated_at <= %s) RETURNING revision""",
                                   (inserted["id"], uuid4(), "draft" if draft_handoff else "published",
                                     draft_handoff, job["fast_track"], inserted["created_at"])).fetchone()
                    db.execute("""UPDATE newsletter_jobs SET status='complete', claim_token=NULL,
                        lease_until=NULL, error=NULL WHERE id=%s""", (job["id"],))
                    record_event(db, job["id"], "generation_completed", attempt=job["attempts"] + 1,
                                 detail=None if inserted else "story_retained")
                    if inserted and queued:
                        record_event(db, job["id"], "publication_queued", revision=queued["revision"])
        except Exception as exc:
            if not acquisition_policy and not isinstance(exc, (ServiceError, psycopg.Error, source_assessment.SourceAssessmentError)):
                raise
            if acquisition_policy and job["article_captured_at"] is None and not generation_started:
                with db.transaction():
                    fail_acquisition(db, job, token, getattr(exc, "failure_code", "network"),
                                     getattr(exc, "retryable", True))
                return True
            error = str(exc) if isinstance(exc, (ServiceError, source_assessment.SourceAssessmentError)) else "Could not save story; column may have changed"
            stale = isinstance(exc, SourceFreshnessError) and exc.reason == "stale"
            if source_policy and not generation_started and not stale:
                with db.transaction():
                    if isinstance(exc, source_assessment.SourceAssessmentError) and exc.reason_code == "invalid_model":
                        defer_source_job(db, job, token)
                    else:
                        fail_preparation(db, job, token, error)
                return True
            attempt = job["attempts"] + int(generation_started)
            retired = attempt >= MAX_GENERATION_ATTEMPTS
            status, event = ("retired", "generation_retired") if retired else ("failed", "generation_failed")
            detail = "generation_error" if isinstance(exc, ServiceError) else "story_save_error"
            if isinstance(exc, SourceFreshnessError):
                detail = "source_freshness"
                if stale:
                    status, event = "skipped", "generation_skipped"
            with db.transaction():
                delay = 0 if stale or retired else 30
                failed = db.execute("""UPDATE newsletter_jobs SET status=%s, error=%s,
                    available_at=now()+(%s * interval '1 second'), claim_token=NULL, lease_until=NULL
                    WHERE id=%s AND claim_token=%s AND status='processing'
                    AND lease_until>clock_timestamp() RETURNING id""",
                                    (status, error, delay, job["id"], token)).fetchone()
                if failed:
                    record_event(db, job["id"], event, attempt=attempt, detail=detail)
        return True


def defer_source_job(db, job, token):
    """Keep assessments independent; a held decision must not spin the generation queue."""
    saved = db.execute("""UPDATE newsletter_jobs SET status=CASE WHEN attempts>=%s THEN 'retired' ELSE 'pending' END,
        claim_token=NULL,lease_until=NULL,available_at=clock_timestamp()+interval '30 seconds'
        WHERE id=%s AND claim_token=%s AND status='processing' AND lease_until>clock_timestamp()
        RETURNING status,attempts""", (MAX_GENERATION_ATTEMPTS, job["id"], token)).fetchone()
    if saved and saved["status"] == "retired":
        record_event(db, job["id"], "generation_retired", attempt=saved["attempts"])


def source_assessment_loop(interval):
    while True:
        invocation = str(uuid4())
        heartbeat("source_assessment", operation_id=invocation)
        try:
            for _ in range(10):
                if not source_assessment.process_assessment():
                    break
        except Exception:
            observe("source_assessment", "loop", "failure", code="loop_failed", operation_id=invocation)
            logging.warning("Source assessment processing unavailable; will retry")
        else:
            observe("source_assessment", "loop", "expected", code="loop_pass_completed", operation_id=invocation)
        time.sleep(interval)


def fast_track_loop(interval):
    """Dedicated durable claims keep manual intake independent of slow discovery."""
    while True:
        invocation = str(uuid4())
        heartbeat("fast_track", operation_id=invocation)
        try:
            for _ in range(10):
                if not process_one(fast_track_only=True):
                    break
        except (ServiceError, psycopg.Error):
            observe("fast_track", "loop", "failure", code="loop_failed", operation_id=invocation)
            logging.warning("Fast-track generation unavailable; will retry")
        else:
            observe("fast_track", "loop", "expected", code="loop_pass_completed", operation_id=invocation)
        time.sleep(interval)


def main():
    logging.basicConfig(level=logging.INFO)
    interval = float(os.getenv("POLL_INTERVAL_SECONDS", "30"))
    if not 0 < interval <= 86400:
        raise ValueError("POLL_INTERVAL_SECONDS must be between 0 and 86400")
    discovery_interval_hours()  # Fail fast on an invalid discovery cadence.
    scheduled_weekday()  # Fail fast on an invalid newsletter schedule or week system.
    epi_system()
    newsroom_timezone()
    source_max_age_days()
    output_format()
    initialize()
    with connect() as db:
        source_assessment.activate(db)
    from newsletter.physical import export_loop
    for target, cadence, tasks in (
            (publication_loop, interval, ("publication", "image")),
            (assessment_loop, interval, ()),
            (source_assessment_loop, interval, ("source_assessment",)),
            (fast_track_loop, min(interval, 2), ("fast_track",)),
            (buffer_loop, interval, ("buffer",)),
            (export_loop, interval, ())):
        thread = Thread(target=target, args=(cadence,), daemon=True)
        if tasks:
            register_worker_thread(thread, tasks)
        thread.start()
        if tasks:
            try:
                Thread(target=supervise_worker_thread, args=(thread,), daemon=True).start()
            except Exception:
                logging.warning("Worker liveness supervision unavailable")
    register_worker_thread(current_thread(), ("synchronization", "generation", "memory", "weekly"))
    try:
        Thread(target=supervise_worker_thread, args=(current_thread(),), daemon=True).start()
    except Exception:
        logging.warning("Worker liveness supervision unavailable")
    while True:
        # Legacy post-generation assessment is superseded by the source policy.
        heartbeat("legacy_assessment", detail={"execution_state": "disabled"})
        invocation = str(uuid4())
        heartbeat("synchronization", operation_id=invocation)
        try:
            sync_sources()
        except (ServiceError, psycopg.Error):
            observe("synchronization", "loop", "failure", code="loop_failed", operation_id=invocation)
            logging.warning("Synchronization failed; will retry")
        else:
            observe("synchronization", "loop", "expected", code="loop_pass_completed", operation_id=invocation)
        invocation = str(uuid4())
        heartbeat("generation", operation_id=invocation)
        try:
            for _ in range(10):
                if not process_one():
                    break
        except psycopg.Error:
            observe("generation", "loop", "failure", code="loop_failed", operation_id=invocation)
            logging.warning("Database unavailable; will retry")
        else:
            observe("generation", "loop", "expected", code="loop_pass_completed", operation_id=invocation)
        invocation = str(uuid4())
        heartbeat("memory", operation_id=invocation)
        try:
            process_editorial_memory()
        except Exception:
            observe("memory", "loop", "failure", code="loop_failed", operation_id=invocation)
            logging.warning("Editorial memory check failed; will retry")
        else:
            observe("memory", "loop", "expected", code="loop_pass_completed", operation_id=invocation)
        invocation = str(uuid4())
        heartbeat("weekly", operation_id=invocation)
        try:
            scheduled_digest()
        except (ServiceError, psycopg.Error):
            observe("weekly", "loop", "failure", code="loop_failed", operation_id=invocation)
            logging.warning("Weekly newsletter check failed; will retry")
        else:
            observe("weekly", "loop", "expected", code="loop_pass_completed", operation_id=invocation)
        time.sleep(interval)


if __name__ == "__main__":
    main()
