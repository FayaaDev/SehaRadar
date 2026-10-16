"""Real Ghost acceptance, exclusively inside the newsroom-smoke backend image.

The normal worker generates; this process drives the real publisher deterministically.
Only the final DB acknowledgement is fault-injected, after Ghost accepts a write.
"""

import html
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx

from newsletter import publication
from newsletter.db import connect, initialize
from fixture import PNG
from smoke import api, request, wait, jobs, CD, CD_AUTH, FIXTURE, SOURCE, UI


STATE = Path("/home/epinews/ghost-smoke.json")
CRASH = STATE.parent / "crash-once"


def ghost(client, method, path, data=None):
    response = client.request(method, "http://ghost:2368/ghost/api/admin/" + path, json=data)
    # Never include Ghost bodies/headers: owner and integration responses contain secrets.
    assert response.is_success, f"Ghost {method} {path}: HTTP {response.status_code}"
    return response.json() if "application/json" in response.headers.get("content-type", "") else None


def setup():
    assert not STATE.exists(), "Fresh smoke volumes required; retained state exists"
    assert os.access(STATE.parent, os.W_OK), "Smoke state volume must be writable by epinews"
    with httpx.Client(headers={"Origin": "http://localhost:19080", "Host": "localhost:19080",
                              "X-Forwarded-Proto": "http"}, timeout=30) as client:
        assert not ghost(client, "GET", "authentication/setup/")["setup"][0]["status"], "Ghost already claimed"
        password = secrets.token_urlsafe(36)
        ghost(client, "POST", "authentication/setup/", {"setup": [{"name": "Smoke owner",
              "email": "owner@example.test", "password": password, "blogTitle": "رادار صحة"}]})
        ghost(client, "POST", "session/", {"username": "owner@example.test", "password": password})
        ghost(client, "PUT", "settings/", {"settings": [
            {"key": "locale", "value": "ar"},
            {"key": "description", "value": "رصد يومي لأخبار الصحة العامة"},
            {"key": "members_signup_access", "value": "none"},
            {"key": "navigation", "value": json.dumps([{"label": "الرئيسية", "url": "/"}])}]})
        ghost(client, "PUT", "themes/edition-epinews-ea97608/activate/")
        integration = ghost(client, "POST", "integrations/", {"integrations": [{"name": "EpiNews smoke"}]})
        key = next(k for k in integration["integrations"][0]["api_keys"] if k["type"] == "admin")
        state = {"key": key["secret"]}
    os.umask(0o077)
    STATE.write_text(json.dumps(state))
    print("PASS: real Ghost owner, session, integration, Arabic locale and Edition activation", flush=True)
    return state


def row(story_id):
    with connect() as db:
        return db.execute("SELECT * FROM newsletter_publications WHERE story_id=%s", (story_id,)).fetchone()


def posts(story_id):
    with httpx.Client(timeout=30) as client:
        return publication.request(client, "GET", "", params={
            "filter": f"tag:newsroom-{row(story_id)['integration_id']}",
            "formats": "html", "include": "tags", "limit": "all"})


def publish(story_id):
    assert publication.process_publication()
    result = row(story_id)
    assert result["status"] == "published", {k: result[k] for k in ("status", "error", "mutation_pending")}
    return result


def reject_edit(story_id):
    before = next(s for s in api("stories") if s["id"] == story_id)
    rejected = api(f"stories/{story_id}", "PATCH", {"headline": "Rejected edit",
                   "body": "Rejected body", "column_id": 2}, expected=410)
    assert "Ghost" in rejected["detail"]
    after = next(s for s in api("stories") if s["id"] == story_id)
    for key in ("headline", "body", "column_id", "source_title", "source_url", "captured_at", "source_published_at"):
        assert after[key] == before[key], "EpiNews must retain its generation snapshot"


EDITORIAL_FIELDS = ("title", "html", "status", "visibility", "published_at", "tags", "slug",
                    "custom_excerpt", "feature_image", "featured")


def ghost_edit(story_id, state, title):
    current = posts(story_id)[0]
    with httpx.Client(timeout=30) as client:
        edited = publication.request(client, "PUT", current["id"] + "/",
            params={"source": "html", "formats": "html", "include": "tags"},
            json={"posts": [{"updated_at": current["updated_at"], "title": title,
                "html": "<!--kg-card-begin: html--><p>محتوى تحريري للاختبار في Ghost.</p><!--kg-card-end: html-->",
                "custom_excerpt": "Ghost editorial excerpt", "featured": True}]})[0]
    state.setdefault("editorial", {})[str(story_id)] = {key: edited[key] for key in EDITORIAL_FIELDS}
    reject_edit(story_id)
    return edited


def public_check(story_id, editorial=None):
    story = next(s for s in api("stories") if s["id"] == story_id)
    post = posts(story_id)
    assert len(post) == 1
    post = post[0]
    current = row(story_id)
    image_bytes = bytes(current["generated_image"])
    assert image_bytes.startswith(b"\x89PNG\r\n\x1a\n") and current["image_mime"] == "image/png"
    assert post["feature_image"] == current["image_url"]
    image = urlsplit(post["feature_image"])
    assert (image.scheme, image.netloc) == ("http", "localhost:19080")
    assert image.path.startswith("/content/images/") and image.path.endswith(".png")
    assert post["feature_image_caption"] == publication.ILLUSTRATION_LABEL
    assert post["feature_image_alt"].startswith(publication.ILLUSTRATION_LABEL + ": ")
    with httpx.Client(timeout=30) as client:
        uploaded = client.get(UI + image.path)
        assert uploaded.status_code == 200 and uploaded.headers["content-type"].startswith("image/png")
        assert uploaded.content == image_bytes, "Real Ghost upload must retain the generated PNG"
    assert post["id"] == current["ghost_id"] == story["ghost_post_id"]
    assert story["publication_status"] == "published", "Delivery status records handoff, not current Ghost state"
    if editorial is not None:
        assert {key: post[key] for key in EDITORIAL_FIELDS} == editorial, "Delivery must not overwrite Ghost edits"
    else:
        assert post["title"] == story["headline"]
    identity = f"newsroom-{current['integration_id']}"
    internal_tags = {tag["slug"] for tag in post["tags"] if tag["visibility"] == "internal" and tag["name"] == "#" + tag["slug"]}
    assert identity in internal_tags
    assert {tag for tag in internal_tags if tag.startswith(identity + "-r")} == {f"{identity}-r{current['published_revision']}"}
    if editorial is None:
        with connect() as db:
            capture = db.execute("SELECT j.* FROM newsletter_jobs j JOIN newsletter_stories s ON s.job_id=j.id WHERE s.id=%s", (story_id,)).fetchone()
        assert html.escape(capture["source_url"], quote=True) in post["html"]
        assert html.escape(capture["source_title"]) in post["html"]
        citation_date = capture["source_published_at"] or capture["captured_at"]
        assert citation_date.isoformat() in post["html"]
    page = request(UI + urlsplit(post["url"]).path)
    assert 'lang="ar"' in page and 'dir="rtl"' in page
    assert html.escape(post["title"]) in page and "للاختبار" in page
    assert "<script>alert('unsafe')</script>" not in page
    return post


def generated_capture():
    watch = request(CD, "POST", {"url": SOURCE + "/source?automatic=" + secrets.token_hex(8),
                    "title": "مصدر النشر التلقائي", "fetch_backend": "html_requests",
                    "time_between_check": {"seconds": 2}}, CD_AUTH, expected=201)["uuid"]
    try:
        # The actual worker must synchronize and generate without a manual sync call.
        wait("automatic worker captured and generated", lambda: any(j["status"] == "complete" for j in jobs(watch)))
        with connect() as db:
            return db.execute("SELECT s.id FROM newsletter_stories s JOIN newsletter_jobs j ON s.job_id=j.id WHERE j.source_id=%s", (watch,)).fetchone()["id"]
    finally:
        request(CD + "/" + watch, "PUT", {"paused": True}, CD_AUTH)


def automatic_published(story_id, state):
    def ready():
        current = row(story_id)
        return current if current["status"] == "published" else None
    current = wait("automatic publisher confirms initial handoff", ready)
    assert not current["mutation_pending"] and current["claim_token"] is None
    public_check(story_id, state.get("editorial", {}).get(str(story_id)))
    return current


def generation_checkpoint(state):
    with connect() as db:
        state["jobs"] = db.execute("SELECT id,attempts,status FROM newsletter_jobs ORDER BY id").fetchall()
    state["events"] = {str(job["id"]): api(f"jobs/{job['id']}/events") for job in state["jobs"]}
    state["model_requests"] = request(FIXTURE + "/health")["model_requests"]
    state["image_requests"] = request(FIXTURE + "/health")["image_requests"]
    with connect() as db:
        state["saved_images"] = [str(r["story_id"]) for r in db.execute(
            "SELECT story_id FROM newsletter_publications WHERE generated_image IS NOT NULL").fetchall()]


def automatic(mode, state):
    """Observe the Compose worker; never invoke process_publication or manual retry."""
    if mode == "automatic-prepare":
        story_id = generated_capture()
        assert row(story_id)["status"] == "pending"
        state.update(automatic=True, automatic_story=story_id)
        CRASH.write_text(str(story_id))
        generation_checkpoint(state)
        STATE.write_text(json.dumps(state))
        print("PASS: generated pending story; automatic worker startup/crash fixture armed", flush=True)
        return
    story_id = state["automatic_story"]
    if mode == "automatic-start":
        wait("real worker exits after Ghost accepts create", lambda: not CRASH.exists())
        uncertain = row(story_id)
        assert uncertain["status"] == "processing" and uncertain["mutation_pending"]
        assert uncertain["ghost_id"] is None and uncertain["published_revision"] == 0
        accepted = posts(story_id)
        assert len(accepted) == 1 and accepted[0]["status"] == "published"
        assert bytes(uncertain["generated_image"]) == PNG and accepted[0]["feature_image"] == uncertain["image_url"]
        ghost_edit(story_id, state, "خبر تجريبي — تعديل Ghost قبل تأكيد التسليم")
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET lease_until=now()-interval '1 second' WHERE story_id=%s", (story_id,))
        current = automatic_published(story_id, state)
        assert current["ghost_id"] == accepted[0]["id"]
        state["published"][str(story_id)] = current["ghost_id"]
        # Ghost owns editing, including its real maximum title length.
        ghost_edit(story_id, state, "خ" * 255)
        api(f"stories/{story_id}/publication/retry", "POST", expected=409)
        assert automatic_published(story_id, state)["ghost_id"] == current["ghost_id"]
        print("PASS: actual worker startup/crash/reconciliation, Ghost-only 255-character edit and terminal handoff", flush=True)
    elif mode == "automatic-outage":
        reject_edit(story_id)
        new_story = generated_capture()
        state["outage_story"] = new_story
        wait("automatic Ghost outage recorded for initial delivery", lambda: row(new_story)["status"] == "failed")
        failed = row(new_story)
        assert not failed["mutation_pending"] and state["key"] not in failed["error"]
        assert row(story_id)["status"] == "published"
        assert row(story_id)["ghost_id"] == state["published"][str(story_id)]
        assert row(new_story)["ghost_id"] is None
        generation_checkpoint(state)
        assert all(j["status"] == "complete" for j in state["jobs"])
        print("PASS: generation continues during Ghost downtime; new delivery retries, prior handoff stays terminal", flush=True)
    elif mode == "automatic-restart-edit":
        ghost_edit(story_id, state, "خبر تجريبي — تعديل Ghost قبل إعادة التشغيل")
        assert row(story_id)["status"] == "published"
        print("PASS: Ghost edit saved while worker stopped; handoff remains terminal", flush=True)
    elif mode != "automatic-recover":
        raise AssertionError("Unknown automatic mode")
    if mode in ("automatic-recover", "automatic-start"):
        for target in (story_id, state.get("outage_story", story_id)):
            current = automatic_published(target, state)
            if str(target) in state["published"]:
                assert current["ghost_id"] == state["published"][str(target)]
            state["published"][str(target)] = current["ghost_id"]
        verify(state)
    STATE.write_text(json.dumps(state))


def verify(state, *, retained=False):
    counters = request(FIXTURE + "/health") if retained else None
    for story_id in state["historical"]:
        assert row(story_id) is None
    for story_id, ghost_id in state["published"].items():
        assert public_check(int(story_id), state.get("editorial", {}).get(story_id))["id"] == ghost_id
    with connect() as db:
        assert str(db.execute("SELECT publication_activated_at FROM newsletter_state").fetchone()["publication_activated_at"]) == state["activation"]
        actual = db.execute("SELECT id,attempts,status FROM newsletter_jobs ORDER BY id").fetchall()
    assert actual == state["jobs"], "Publication/recreation must not regenerate completed jobs"
    for job_id, retained_events in state["events"].items():
        assert api(f"jobs/{job_id}/events")[:len(retained_events)] == retained_events, "Pipeline events must survive publication/recreation"
    with connect() as db:
        for story_id in state["published"]:
            job = db.execute("SELECT j.id,j.xmin::text AS transaction FROM newsletter_jobs j JOIN newsletter_stories s ON s.job_id=j.id WHERE s.id=%s", (int(story_id),)).fetchone()
            events = api(f"jobs/{job['id']}/events")
            trail = iter(event["event"] for event in events)
            for expected in ("generation_started", "capture_saved", "llm_started", "generation_completed", "publication_queued",
                             "publication_started", "publication_write_started", "publication_published"):
                assert any(event == expected for event in trail), f"Missing/out-of-order pipeline event: {expected}"
            atomic = db.execute("SELECT event,xmin::text AS transaction FROM newsletter_events WHERE job_id=%s AND event IN ('generation_completed','publication_queued') ORDER BY id", (job["id"],)).fetchall()
            assert [event["event"] for event in atomic] == ["generation_completed", "publication_queued"]
            assert all(event["transaction"] == job["transaction"] for event in atomic), "Completion and publication intent events must commit with the completed job"
    print("PASS: authenticated end-to-end pipeline event trail, atomic completion/queue rows and retained event history", flush=True)
    if retained:
        # Later independent fixtures share these counters and Ghost; identities above remain unique.
        current = request(FIXTURE + "/health")
        assert all(current[key] == counters[key] for key in ("model_requests", "image_requests"))
    else:
        assert request(FIXTURE + "/health")["model_requests"] == state["model_requests"], "Publication must not call the model again"
        new_images = set(state["published"]) - set(state["saved_images"])
        assert request(FIXTURE + "/health")["image_requests"] == state["image_requests"] + len(new_images), "Ordinary publication retries must reuse saved images"
    with httpx.Client(timeout=30) as client:
        remote = publication.request(client, "GET", "", params={"limit": "all"})
    expected = set(state["initial_posts"]) | set(state["published"].values())
    actual = {p["id"] for p in remote}
    assert expected <= actual and (retained or actual == expected), "Missing, unexpected or duplicate Ghost posts"
    page = request(UI + "/weekly-newsletter/")
    assert 'lang="ar"' in page and 'dir="rtl"' in page
    news = request(UI + "/news/")
    assert 'lang="ar"' in news and 'dir="rtl"' in news and "newsroom-pagination" in news
    print("PASS: persisted activation, private archive, same Ghost IDs, Arabic public content, unchanged generation attempts", flush=True)


def main():
    assert os.getenv("APP_TOKEN") == "smoke-token" and os.getenv("DATABASE_URL", "").endswith("@database:5432/epinews")
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    state = setup() if mode == "run" else json.loads(STATE.read_text())
    os.environ.update(GHOST_PUBLISHING_ENABLED="true", GHOST_ADMIN_API_KEY=state["key"])
    assert publication.configuration_error() is None, publication.configuration_error()
    if mode.startswith("automatic-"):
        automatic(mode, state)
        return
    if mode in ("verify", "verify-retained"):
        verify(state, retained=mode == "verify-retained")
        return
    if mode == "outage":
        story_id = int(next(iter(state["published"])))
        reject_edit(story_id)
        api(f"stories/{story_id}/publication/retry", "POST", expected=409)
        assert not publication.process_publication()
        current = row(story_id)
        assert current["status"] == "published" and current["ghost_id"] == state["published"][str(story_id)]
        print("PASS: stopped Ghost cannot reopen completed handoff; EpiNews edit/retry rejected", flush=True)
        return
    if mode == "recover":
        story_id = int(next(iter(state["published"])))
        api(f"stories/{story_id}/publication/retry", "POST", expected=409)
        assert not publication.process_publication()
        verify(state)
        return

    historical = api("stories")
    state["historical"] = [s["id"] for s in historical]
    with httpx.Client(timeout=30) as client:
        state["initial_posts"] = [p["id"] for p in publication.request(client, "GET", "", params={"limit": "all"})]
    assert state["historical"], "Run ingestion smoke before activating publication"
    initialize()
    for story in historical:
        if story["review_status"] != "pending":
            reject_edit(story["id"])
        assert row(story["id"]) is None
    initialize()
    assert all(row(i) is None for i in state["historical"])
    print("PASS: historical snapshots stay private after activation; reviewed snapshots remain read-only", flush=True)

    watch = request(CD, "POST", {"url": SOURCE + "/source?ghost=" + secrets.token_hex(8),
                    "title": "مصدر الاختبار", "fetch_backend": "html_requests",
                    "time_between_check": {"seconds": 2}}, CD_AUTH, expected=201)["uuid"]
    try:
        wait("eligible real ChangeDetection snapshot", lambda: request(CD + f"/{watch}/history", headers=CD_AUTH))
        wait("eligible story generated by running worker", lambda: any(j["status"] == "complete" for j in jobs(watch)))
        with connect() as db:
            story_id = db.execute("SELECT s.id FROM newsletter_stories s JOIN newsletter_jobs j ON s.job_id=j.id WHERE j.source_id=%s", (watch,)).fetchone()["id"]
        assert row(story_id)["status"] == "pending"
        with patch.dict(os.environ, {"GHOST_ADMIN_API_KEY": ""}):
            assert publication.configuration_error() and not publication.process_publication()
            assert row(story_id)["status"] == "pending"
        assert api("status")["publication"]["configured"] is False
        print("PASS: missing configuration leaves eligible work pending", flush=True)

        # Exit immediately after real Ghost accepts POST, before PostgreSQL finish.
        image_requests = request(FIXTURE + "/health")["image_requests"]
        crashed = subprocess.run([sys.executable, "-c", "from newsletter import publication as p; import os; p.finish=lambda *a: os._exit(73); p.process_publication()"], check=False)
        assert crashed.returncode == 73, f"Crash hook not reached: exit={crashed.returncode}, status={row(story_id)['status']}, error={row(story_id)['error']}"
        uncertain = row(story_id)
        assert uncertain["mutation_pending"] and uncertain["ghost_id"] is None
        accepted = posts(story_id)
        assert len(accepted) == 1 and accepted[0]["status"] == "published"
        assert request(FIXTURE + "/health")["image_requests"] == image_requests + 1
        assert bytes(uncertain["generated_image"]) == PNG and accepted[0]["feature_image"] == uncertain["image_url"]
        ghost_edit(story_id, state, "خبر تجريبي — تعديل Ghost قبل تأكيد التسليم")
        # Accelerate only the five-minute lease clock; retain identity/revision/barrier.
        with connect() as db:
            db.execute("UPDATE newsletter_publications SET lease_until=now()-interval '1 second' WHERE story_id=%s", (story_id,))
        published = publish(story_id)
        assert published["ghost_id"] == accepted[0]["id"]
        public_check(story_id, state["editorial"][str(story_id)])
        assert request(FIXTURE + "/health")["image_requests"] == image_requests + 1
        print("PASS: crash after Ghost create reconciles one post without overwriting edits before acknowledgement", flush=True)

        ghost_edit(story_id, state, "خبر تجريبي — تعديل تحريري في Ghost")
        assert not publication.process_publication()
        api(f"stories/{story_id}/publication/retry", "POST", expected=409)
        # Retained pre-migration updates must be reconciled, never applied to Ghost.
        with connect() as db:
            db.execute("""UPDATE newsletter_publications SET revision=revision+1,
                sent_revision=revision+1,mutation_pending=true,status='pending',available_at=now()
                WHERE story_id=%s""", (story_id,))
        with patch.object(publication, "request", wraps=publication.request) as requests:
            updated = publish(story_id)
            assert all(call.args[1] == "GET" for call in requests.call_args_list)
        assert updated["ghost_id"] == published["ghost_id"]
        assert updated["published_revision"] == published["published_revision"]
        assert not updated["mutation_pending"] and not publication.process_publication()
        public_check(story_id, state["editorial"][str(story_id)])
        assert request(FIXTURE + "/health")["image_requests"] == image_requests + 1
        print("PASS: Ghost-owned edits survive legacy uncertain-update reconciliation; snapshot unchanged and no overwrite", flush=True)
        state["published"] = {str(story_id): updated["ghost_id"]}
    finally:
        request(CD + "/" + watch, "PUT", {"paused": True}, CD_AUTH)
    with connect() as db:
        state["activation"] = str(db.execute("SELECT publication_activated_at FROM newsletter_state").fetchone()["publication_activated_at"])
    generation_checkpoint(state)
    STATE.write_text(json.dumps(state))
    verify(state)


if __name__ == "__main__":
    main()
