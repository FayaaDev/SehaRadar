"""UI-only fixture: run inside an isolated backend container with disposable PostgreSQL.

Mount backend/newsletter at /app/newsletter and frontend at /checks, set PYTHONPATH=/app, DATABASE_URL,
TYPESAFE_ENABLED=true, TYPESAFE_MODEL=jev-1.13.0, TYPESAFE_API_KEY=fixture,
APP_TOKEN=ui-fixture, NEWSROOM_REQUIRE_AUTH=true, GHOST_PUBLISHING_ENABLED=false.
Run python /checks/check_assessment_fixture.py; no worker or provider calls.
"""
from uuid import uuid4

import uvicorn
from fastapi.staticfiles import StaticFiles
from newsletter import assessment as a
from newsletter.app import app
from newsletter.db import connect, initialize

initialize()
with connect() as db:
    if db.execute("SELECT count(*) AS n FROM newsletter_stories").fetchone()["n"]:
        raise RuntimeError("Fixture requires an empty disposable database")
    db.execute("UPDATE newsletter_state SET publication_activated_at=now()-interval '2 years' WHERE id=1")
    for index, state in enumerate(("complete", "flagged", "low", "unavailable", "outdated", "pending", "processing", "not_assessed", "historic"), 1):
        source = uuid4()
        db.execute("INSERT INTO newsletter_sources(id,title,url) VALUES (%s,'مصدر تجريبي','https://example.com/news')", (source,))
        job = db.execute("""INSERT INTO newsletter_jobs
            (source_id,snapshot_id,source_title,source_url,captured_at,raw_content,status)
            VALUES (%s,%s,'مصدر تجريبي','https://example.com/news',now(),'Saved fixture evidence','complete') RETURNING id""",
            (source, str(uuid4()))).fetchone()["id"]
        story = db.execute("""INSERT INTO newsletter_stories(job_id,column_id,headline,body,review_status)
            SELECT %s,id,%s,%s,'pending' FROM newsletter_columns ORDER BY id LIMIT 1 RETURNING *""",
            (job, f"مثال {index} — {state} <img src=x onerror=alert(1)>", "نص تجريبي لمراجعة أخبار الصحة العامة مع كلمات عربية وEnglish.\n\nفقرة ثانية للتحقق من العرض فقط.")).fetchone()
        if state == "historic":
            db.execute("UPDATE newsletter_stories SET created_at=now()-interval '1 year' WHERE id=%s", (story["id"],))
        if state in ("not_assessed", "historic"):
            continue
        row = a.freeze_assessment(db, story["id"], request_id=uuid4())
        if state == "pending":
            db.execute("UPDATE newsletter_assessments SET available_at=now()+interval '1 day' WHERE id=%s", (row["id"],))
            continue
        claim = a.claim_assessment(db)
        if state == "processing":
            continue
        if state == "unavailable":
            a.fail_assessment(db, claim)
            continue
        verdict = "needs_correction" if state == "flagged" else "supported"
        confidence = 0.6 if state == "low" else 0.9
        a.finish_assessment(db, claim, {"fidelity": {"choice": verdict, "confidence": confidence},
            "scores": {name: {"score": score} for name, score in zip(a.WEIGHTS, (0, 3, 4))},
            "preference": {"choice": "favour" if state == "complete" else "neutral", "confidence": 0.9,
                           "probabilities": {"favour": 0.9, "neutral": 0.1, "downrank": 0.0}
                               if state == "complete" else {"favour": 0.0, "neutral": 1.0, "downrank": 0.0}},
            "eligible": verdict == "supported" and confidence >= 0.7})
        if state == "outdated":
            db.execute("UPDATE newsletter_stories SET revision=revision+1 WHERE id=%s", (story["id"],))

app.mount("/admin", StaticFiles(directory="/checks", html=True), name="admin")
uvicorn.run(app, host="0.0.0.0", port=8000)
