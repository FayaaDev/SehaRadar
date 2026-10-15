"""Real-stack smoke; run commands in compose.smoke.yml. One run at a time.

Requires dedicated newsroom-smoke volumes with seeded columns 1 and 2.
Leaves database records for inspection; deletes only this run's upstream watch.
"""

import json
import os
import time
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

import httpx
import psycopg
from psycopg.rows import dict_row


BACKEND = "http://backend:8000"
UI = "http://ui:8080"
FIXTURE = "http://fixture:8090"
SOURCE = "http://11.203.0.2:8090"  # Isolated public-classified smoke bridge, not internet hosting.
CD = "http://changedetection:5000/api/v1/watch"
AUTH = {"Authorization": "Bearer smoke-token"}
CD_AUTH = {"x-api-key": os.environ["CHANGEDETECTION_API_KEY"]}
TIMEOUT = float(os.getenv("SMOKE_TIMEOUT_SECONDS", "180"))


def request(url, method="GET", data=None, headers=None, expected=200):
    body = None if data is None else json.dumps(data).encode()
    req = Request(url, data=body, method=method,
                  headers={"Content-Type": "application/json", **(headers or {})})
    try:
        response = urlopen(req, timeout=35)
    except HTTPError as exc:
        response = exc
    with response:
        text = response.read().decode()
        allowed = expected if isinstance(expected, tuple) else (expected,)
        assert response.status in allowed, f"{method} {url}: {response.status}, expected {expected}: {text[:1000]}"
        return json.loads(text) if text and "application/json" in response.headers.get("Content-Type", "") else text


def api(path, method="GET", data=None, expected=200):
    return request(BACKEND + "/api/" + path, method, data, AUTH, expected)


def wait(label, probe):
    deadline = time.monotonic() + TIMEOUT
    last = None
    while time.monotonic() < deadline:
        try:
            last = probe()
            if last:
                print("PASS:", label, flush=True)
                return last
        except (URLError, TimeoutError) as exc:
            last = str(exc)
        time.sleep(2)
    raise AssertionError(f"Timed out: {label}; last result: {last!r}")


def jobs(watch):
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=10) as db:
        return db.execute("SELECT * FROM newsletter_jobs WHERE source_id=%s ORDER BY id", (watch,)).fetchall()


def archived(watch, snapshot):
    with psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row, connect_timeout=10) as db:
        return db.execute("SELECT raw_content FROM newsletter_captures WHERE source_id=%s AND snapshot_id=%s",
                          (watch, snapshot)).fetchone()


class Assets(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and attrs.get("src"):
            self.urls.append(attrs["src"])
        if tag == "link" and attrs.get("rel") == "stylesheet":
            self.urls.append(attrs["href"])


def main():
    assert os.getenv("APP_TOKEN") == "smoke-token", "Use compose.smoke.yml in the dedicated test project"
    wait("backend health", lambda: request(BACKEND + "/health")["status"] == "ok")
    wait("fixture health", lambda: request(FIXTURE + "/health")["status"] == "ok")
    assert {1, 2} <= {column["id"] for column in api("columns")}
    assert api("status")["llm_configured"] is True
    for base in (BACKEND, UI):
        for path in ("status", "columns", "sources", "stories", "jobs"):
            request(base + "/api/" + path, expected=401)
            request(base + "/api/" + path, headers={"Authorization": "Bearer wrong"}, expected=401)
        request(base + "/api/sync", "POST", expected=401)
        assert request(base + "/api/columns", headers=AUTH) == api("columns")
    request(CD, headers={"x-api-key": "wrong"}, expected=(401, 403))
    print("PASS: backend/UI proxy auth and ChangeDetection API auth", flush=True)

    with httpx.Client(follow_redirects=False, timeout=35) as client:
        for path in ("/admin", "/admin/", "/admin/stories/999", "/admin/app.js", "/admin/styles.css",
                     "/admin/assets/missing.js", "/admin/index.html?legacy=1"):
            response = client.get(UI + path)
            assert response.status_code == 308, (path, response.status_code)
            assert response.headers["Location"] == "/ghost/", (path, response.headers.get("Location"))
        response = client.get(UI + "/ghost/")
        assert response.status_code == 200, response.status_code
        assert "Content-Security-Policy" not in response.headers, "Retired admin CSP must not reach Ghost"
    page = request(UI + "/ghost/")
    assert isinstance(page, str) and "<html" in page.lower()
    assets = Assets()
    assets.feed(page)
    assert any(urlsplit(url).path.endswith(".js") for url in assets.urls), assets.urls
    assert any(urlsplit(url).path.endswith(".css") for url in assets.urls), assets.urls
    for asset in assets.urls:
        url = urljoin(UI + "/ghost/", asset)
        assert urlsplit(url).netloc == urlsplit(UI).netloc, f"Unexpected external asset: {url}"
        response = httpx.get(url, timeout=35)
        assert response.status_code == 200 and response.text.strip(), url
        expected_type = "javascript" if urlsplit(url).path.endswith(".js") else "text/css"
        assert expected_type in response.headers.get("Content-Type", ""), url
    print("PASS: direct admin/deep/asset 308 redirects; Ghost HTML, JavaScript and CSS; no retired admin CSP", flush=True)

    run = uuid4().hex
    source_url = SOURCE + "/source?run=" + run
    title = "SYNTHETIC smoke " + run
    api("sources", "POST", {"url": FIXTURE + "/source", "title": title}, expected=422)
    request(FIXTURE + "/control", "POST", {"fail": False})
    watch = request(CD, "POST", {"url": source_url, "title": title,
                    "fetch_backend": "html_requests", "time_between_check": {"seconds": 2}},
                    CD_AUTH, expected=201)["uuid"]
    print("Created test watch:", watch, flush=True)
    try:
        history_url = CD + f"/{watch}/history"
        history = wait("first real ChangeDetection snapshot", lambda: request(history_url, headers=CD_AUTH))
        first_snapshot = min(history, key=int)
        first_raw = request(history_url + "/" + first_snapshot, headers=CD_AUTH)
        assert "SYNTHETIC SMOKE SOURCE" in first_raw and run in first_raw
        # The real worker synchronizes; a manual sync can contend with article capture.
        wait("worker persisted first story", lambda: any(j["status"] == "complete" for j in jobs(watch)))
        first_job = jobs(watch)[0]
        assert first_job["article_captured_at"] and first_job["article_url"] == first_job["source_url"]
        assert first_job["snapshot_id"].startswith("article:")
        assert "SYNTHETIC SMOKE SOURCE" in first_job["raw_content"] and run in first_job["raw_content"]
        assert wait("first listing snapshot archived", lambda: archived(watch, first_snapshot))["raw_content"] == first_raw
        stories = [s for s in api("stories") if s["job_id"] == first_job["id"]]
        assert len(stories) == 1, stories
        story = stories[0]
        assert story["column_id"] == 1 and story["headline"].startswith("SYNTHETIC SMOKE STORY")
        assert first_job["raw_content"].strip() in story["body"] and story["source_title"].startswith("SYNTHETIC SMOKE SOURCE")

        # Observe the first failure and recover before its single automatic retry.
        request(FIXTURE + "/control", "POST", {"fail": True})
        time.sleep(2)  # CD history identifiers have one-second resolution.
        revision = request(FIXTURE + "/revision", "POST")["revision"]
        request(CD + f"/{watch}?recheck=true", headers=CD_AUTH)
        def two_snapshots():
            history = request(history_url, headers=CD_AUTH)
            return history if len(history) >= 2 else None

        second_history = wait("second real ChangeDetection snapshot", two_snapshots)
        assert len(second_history) == 2, second_history
        second_snapshot = max(second_history, key=int)
        second_raw = request(history_url + "/" + second_snapshot, headers=CD_AUTH)
        assert f"Revision {revision}" in second_raw and first_raw != second_raw
        failed = wait("worker records provider failure", lambda:
                      next((j for j in jobs(watch) if j["id"] != first_job["id"]
                            and j["status"] == "failed"), None))
        assert f"Revision {revision}" in failed["raw_content"] and failed["attempts"] == 1
        assert failed["article_captured_at"] and failed["article_url"] != first_job["article_url"]
        assert "Model request failed" in failed["error"] and "smoke-model-key" not in failed["error"]
        assert any(j["id"] == failed["id"] and j["status"] == "failed" for j in api("jobs"))
        assert len([s for s in api("stories") if s["job_id"] in {j["id"] for j in jobs(watch)}]) == 1
        request(FIXTURE + "/control", "POST", {"fail": False})
        api(f"jobs/{failed['id']}/retry", "POST")
        assert wait("second listing snapshot archived", lambda: archived(watch, second_snapshot))["raw_content"] == second_raw
        wait("explicit retry completes through worker", lambda:
             len(rows := jobs(watch)) == 2 and all(j["status"] == "complete" for j in rows))
        assert next(j for j in jobs(watch) if j["id"] == failed["id"])["attempts"] == 2

        edit = {"headline": "SYNTHETIC edited headline", "body": "SYNTHETIC editorial revision", "column_id": 2}
        rejected = api(f"stories/{story['id']}", "PATCH", edit, expected=410)
        assert "Ghost" in rejected["detail"]
        for base in (BACKEND, UI):
            for identifier in (story["id"], 99999999):
                for method, suffix in (("PATCH", ""), ("POST", "/approve"), ("POST", "/reject")):
                    path = base + f"/api/stories/{identifier}" + suffix
                    request(path, method, {"mode": "invalid"}, expected=401)
                    request(path, method, {"mode": "invalid"}, {"Authorization": "Bearer wrong"}, expected=401)
                    request(path, method, {"mode": "invalid"}, AUTH, expected=410)
        api(f"jobs/{first_job['id']}/retry", "POST", expected=409)
        before = [(j["id"], j["snapshot_id"], j["raw_content"], j["attempts"]) for j in jobs(watch)]
        for _ in range(3):
            api("sync", "POST")
            time.sleep(2)
        assert [(j["id"], j["snapshot_id"], j["raw_content"], j["attempts"]) for j in jobs(watch)] == before
        final = [s for s in api("stories") if s["job_id"] in {j["id"] for j in jobs(watch)}]
        assert len(final) == 2 and len({s["id"] for s in final}) == 2
        persisted = next(s for s in final if s["id"] == story["id"])
        assert all(persisted[key] == story[key] for key in edit)
        generated = next(s for s in final if s["id"] != story["id"])
        assert generated["column_id"] == 1 and failed["raw_content"].strip() in generated["body"]
        source = next(s for s in api("sources") if s["id"] == watch)
        assert source["last_capture"] and source["error"] is None
        request(FIXTURE + "/control", "POST", {"fail": True})
        request(FIXTURE + "/revision", "POST")
        request(CD + f"/{watch}?recheck=true", headers=CD_AUTH)
        retired = wait("persistent provider failure retires after one automatic retry", lambda:
                       next((j for j in jobs(watch) if j["status"] == "retired"), None))
        assert retired["attempts"] == 2 and retired["raw_content"].strip()
        api(f"jobs/{retired['id']}/retry", "POST", expected=409)
        assert api(f"jobs/{retired['id']}/events")[-1]["event"] == "generation_retired"
        before = [(j["id"], j["snapshot_id"], j["raw_content"], j["attempts"]) for j in jobs(watch)]
        print("PASS: listing archive, two distinct article captures, synthetic classification, failure/retry, dedup, authenticated retired mutations and unchanged snapshot", flush=True)
    finally:
        # Pause this run's watch even if an earlier assertion fails.
        request(FIXTURE + "/control", "POST", {"fail": False})
        request(CD + "/" + watch, "PUT", {"paused": True}, CD_AUTH)
    request(CD + "/" + watch, "DELETE", headers=CD_AUTH, expected=(200, 204))
    api("sync", "POST")
    wait("deleted watch disappears from app", lambda: all(s["id"] != watch for s in api("sources")))
    assert [(j["id"], j["snapshot_id"], j["raw_content"], j["attempts"]) for j in jobs(watch)] == before
    assert [s for s in api("stories") if s["job_id"] in {j["id"] for j in jobs(watch)}] == final
    print("PASS: newsletter Docker smoke (database records retained; manual test-project down -v)", flush=True)


if __name__ == "__main__":
    main()
