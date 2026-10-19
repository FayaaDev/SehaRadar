"""Append-only feedback shared by operators and the trusted Ghost bridge."""
from psycopg.types.json import Jsonb

from newsletter import assessment, source_assessment


SEMANTICS_VERSION = "coverage-feedback-v1"


def write_feedback(db, story_id, label, *, ghost_staff_id=None, semantics_version=None,
                   telegram_user_id=None, telegram_chat_id=None, telegram_message_id=None,
                   telegram_callback_id=None, telegram_ghost_post_id=None):
    """Caller owns the transaction; staff provenance comes only from the bridge."""
    db.execute("SELECT pg_advisory_xact_lock(710301)")
    story = db.execute("""SELECT s.*,j.source_title,j.source_url,j.captured_at,
        j.source_published_at,j.assessment_policy FROM newsletter_stories s JOIN newsletter_jobs j ON j.id=s.job_id
        WHERE s.id=%s FOR UPDATE OF s""", (story_id,)).fetchone()
    if story is None:
        return None
    first = db.execute("""SELECT prelabel_assessment_id,prelabel_prediction
        FROM newsletter_feedback_events WHERE story_id=%s ORDER BY id LIMIT 1""", (story_id,)).fetchone()
    prediction_id = prediction = None
    if first:
        prediction_id, prediction = first["prelabel_assessment_id"], first["prelabel_prediction"]
    elif story["assessment_policy"] == source_assessment.POLICY:
        row = db.execute("""SELECT * FROM newsletter_source_assessments
            WHERE id=%s AND job_id=%s FOR SHARE""",
            (story["source_assessment_id"], story["job_id"])).fetchone()
        if row and row["status"] == "complete":
            try:
                result = source_assessment.validate_result(row["result"], row["model"], row["preferences"])
            except source_assessment.SourceAssessmentError:
                pass
            else:
                prediction = {"model": row["model"], "rubric_version": row["policy"],
                    "policy": row["policy"], "source_assessment_id": row["id"],
                    "input_hash": row["input_hash"], "preference_version": row["preference_version"],
                    "preference_input_version": row["preference_input_version"],
                    "completed_at": row["completed_at"].isoformat(), "preference": result["preference"]}
    else:
        # Freeze the current prediction identity before any feedback, even if unfinished.
        row = db.execute("""SELECT * FROM newsletter_assessments WHERE story_id=%s
            AND story_revision=%s AND model=%s AND rubric_version=%s
            ORDER BY created_at DESC,id DESC LIMIT 1 FOR SHARE""",
            (story_id, story["revision"], assessment.configured_model(), assessment.RUBRIC_VERSION)).fetchone()
        if row:
            prediction_id = row["id"]
            if row["status"] == "complete" and row["result"].get("preference"):
                prediction = {"model": row["model"], "rubric_version": row["rubric_version"],
                              "completed_at": row["completed_at"].isoformat(),
                              "preference": row["result"]["preference"]}
    snapshot = {key: story[key] for key in
                ("id", "revision", "headline", "body", "column_id", "review_status", "source_title", "source_url")}
    for key in ("created_at", "captured_at", "source_published_at"):
        snapshot[key] = story[key].isoformat() if story[key] is not None else None
    return db.execute("""INSERT INTO newsletter_feedback_events
        (story_id,label,snapshot,prelabel_assessment_id,prelabel_prediction,
         ghost_staff_id,semantics_version,telegram_user_id,telegram_chat_id,telegram_message_id,
         telegram_callback_id,telegram_ghost_post_id,created_at)
         VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp()) RETURNING id AS event_id,label""",
        (story_id, label, Jsonb(snapshot), prediction_id, Jsonb(prediction) if prediction else None,
          ghost_staff_id, SEMANTICS_VERSION if ghost_staff_id is not None else semantics_version,
          telegram_user_id, telegram_chat_id, telegram_message_id, telegram_callback_id,
          telegram_ghost_post_id)).fetchone()


def current_feedback(db, story_id):
    row = db.execute("""SELECT id AS event_id,
        CASE WHEN semantics_version=%s THEN label ELSE 'clear' END AS label
        FROM newsletter_feedback_events WHERE story_id=%s ORDER BY id DESC LIMIT 1""",
        (SEMANTICS_VERSION, story_id)).fetchone()
    return feedback_state(row)


def feedback_state(row):
    return {"label": row["label"] if row and row["label"] != "clear" else None,
            "event_id": row["event_id"] if row else None}
