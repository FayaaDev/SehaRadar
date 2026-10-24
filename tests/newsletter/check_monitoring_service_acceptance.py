"""Network-none Docker check: synthetic HTTP, installed code, disposable SQLite.

No application services, PG, native bot or live providers are contacted. Cadence
is accelerated by driving the scheduler's probe generator directly; this checks
qualification/recovery counts, not the scheduler's wall-clock SLA.
Ghost/CD and useful-render adapters below are test-only injected callables.
"""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

from newsletter import articles, monitor, monitoring_verification as verification
from newsletter.services import ServiceError


def report(gate, **values):
    print(json.dumps({"gate": gate, **values}), flush=True)


def records(spool, kind):
    return [json.loads(row[0]) for row in spool.execute(
        "SELECT payload FROM projections WHERE kind=? ORDER BY id", (kind,))]


def main():
    assert os.environ.get("MONITORING_ENVIRONMENT") == "epinews-smoke"
    os.environ["MONITORING_TELEGRAM_ENABLED"] = "true"  # Synthetic sender only.
    post = {"id": "a" * 24, "title": "SYNTHETIC edited title", "status": "published",
            "feature_image": None, "feature_image_caption": None}
    watch = {"paused": False, "time_between_check": {"hours": 3}}
    page = {"title": "SYNTHETIC article", "text": "Synthetic saved public-health text. " * 12,
            "links": [], "url": "https://example.test/synthetic", "acquisition_method": "browser"}
    routes = {"/ghost/api/admin/posts/" + post["id"] + "/": (200, {"posts": [post]}),
              "/api/v1/watch/synthetic": (200, watch),
              "/api/v1/epinews/render": (200, page), "/stats": (200, {"running": True}),
              "/origin": (200, "SYNTHETIC origin"),
              "/news/": (200, "<main>SYNTHETIC reader page</main>"),
              "/content/images/synthetic.png": (200, b"\x89PNG\r\n\x1a\nsynthetic")}
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def respond(self):
            path = self.path.split("?", 1)[0]
            requests.append((self.command, path))
            if self.command == "POST":
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert payload == {"url": page["url"], "mode": "article"}
            status, body = routes.get(path, (404, {}))
            if isinstance(body, dict):
                mime, raw = "application/json", json.dumps(body).encode()
            elif isinstance(body, bytes):
                mime, raw = "image/png", body
            else:
                mime, raw = "text/html", body.encode()
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        do_GET = do_POST = respond

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:" + str(server.server_port)
    os.environ.update(GHOST_API_URL=base, GHOST_PUBLIC_URL="https://example.test",
        GHOST_ADMIN_API_KEY="a" * 24 + ":" + "b" * 64, CHANGEDETECTION_URL=base,
        CHANGEDETECTION_API_KEY="synthetic-only", DISCOVERY_INTERVAL_HOURS="2",
        HTTP_PROXY="", HTTPS_PROXY="", ALL_PROXY="", NO_PROXY="*")

    def adapter(component):
        def probe():
            now = datetime.now(timezone.utc)
            with httpx.Client(timeout=2, trust_env=False) as client:
                try:
                    if component == "ghost":
                        payload, ok = verification.verify_ghost(client, {"ghost_id": post["id"]}, now=now)
                        probe.payload = payload
                    elif component == "changedetection":
                        probe.payload = verification.verify_source(client, {"id": "synthetic", "present": True,
                            "article_mode": True, "discovery_failed": False, "discovery_checked_at": now}, now=now)
                        ok = True
                    else:
                        probe.payload = articles.render_page(client, page["url"], "article")
                        ok = probe.payload["acquisition_method"] == "browser"
                except (ServiceError, ValueError, TypeError, KeyError):
                    ok = False
            return {"events": [verification._event(component, "synthetic", ok, now)],
                    "task": "useful_render" if component == "browser" else "read_probe", "vantage": "synthetic"}
        return probe

    try:
        with tempfile.TemporaryDirectory(prefix="monitoring-service-") as directory:
            readers, _ = monitor._configured_probes([
                {"component": component, "kind": "http", "url": base + path, "vantage": vantage}
                for component, path, vantage in (("origin", "/origin", "origin"),
                    ("reader_page", "/news/", "public"),
                    ("reader_media", "/content/images/synthetic.png", "public"))], directory + "/unused.sqlite3")
            readers = {key: probe for key, probe in readers.items()
                       if probe and getattr(probe, "component", None) in ("origin", "reader_page", "reader_media")}

            def cycle(label, probes, component, path, broken):
                original = routes[path]
                spool = monitor.open_spool(directory + "/" + label + ".sqlite3")
                sent = []

                def sample():
                    for name, probe in probes.items():
                        monitor._complete(monitor._probe_check(spool, name, probe,
                            monitor._stamp(), 0))
                        assert not monitor._get(spool, "state", "monitor")["errors"]
                    return [row for row in records(spool, "incidents") if row["component"] == component]

                def send(text, alert_id):
                    sent.append(alert_id)
                    return {"outcome": "sent", "message_id": "synthetic-" + str(len(sent))}

                try:
                    assert not sample()
                    routes[path] = broken
                    first = sample()
                    assert len(first) == 1 and first[0]["qualified_at"] is None, first
                    second = sample()[0]
                    assert second["qualified_at"] and second["attempt_count"] == 2, second
                    if component == "browser":
                        assert httpx.get(base + "/stats").status_code == 200
                    assert monitor.send_alerts_once(spool, now=datetime.now(timezone.utc), send=send)["sent"] == 1
                    assert monitor.send_alerts_once(spool, now=datetime.now(timezone.utc), send=send)["sent"] == 0
                    # Healthy independent vantages cannot recover this outage.
                    assert all(row["status"] == "success" for row in records(spool, "health")
                               if row["component"] != component)
                    routes[path] = original
                    assert sample()[0]["lifecycle"] == "active"
                    recovered = sample()[0]
                    assert recovered["incident_id"] == second["incident_id"]
                    assert recovered["lifecycle"] == "recovered" and recovered["recovery_evidence"]
                    assert monitor.send_alerts_once(spool, now=datetime.now(timezone.utc), send=send)["sent"] == 1
                    assert monitor.send_alerts_once(spool, now=datetime.now(timezone.utc), send=send)["sent"] == 0
                    assert len(sent) == len(set(sent)) == 2
                    assert len(records(spool, "incidents")) == 1
                    assert {row["transition"] for row in records(spool, "alerts")} == {"open", "recovered"}
                    report(label, result="passed", failure_attempts=2, recovery_confirmations=2,
                           synthetic_sends=2, cadence="accelerated", independent_vantages=len(probes) - 1)
                finally:
                    routes[path] = original
                    spool.close()

            for component, path, failures in (
                ("ghost", "/ghost/api/admin/posts/" + post["id"] + "/", [(503, {}), (200, {"posts": []})]),
                ("changedetection", "/api/v1/watch/synthetic", [(503, {}), (200, {"paused": "false"})]),
                ("browser", "/api/v1/epinews/render", [(503, {"failure_code": "browser_session", "retryable": True}),
                    (200, page | {"text": "too short"}), (200, page | {"acquisition_method": "http"})])):
                probe = adapter(component)
                for index, failure in enumerate(failures):
                    cycle(component + "_" + str(index), {component: probe}, component, path, failure)
                if component == "ghost":
                    assert probe.payload["ghost_verification"]["status"] == "published"
                    assert probe.payload["image_verification"]["bytes_verified"] is False
                elif component == "changedetection":
                    assert probe.payload["cadence_seconds"] == 7200
                    assert probe.payload["watch_cadence_seconds"] == 10800
                else:
                    assert probe.payload["text"] == page["text"]
            for component, path in (("origin", "/origin"), ("reader_page", "/news/"),
                                    ("reader_media", "/content/images/synthetic.png")):
                cycle(component, readers, component, path, (503, "SYNTHETIC outage"))

            # Document actual HTTP probe limits instead of calling status-only reads
            # useful rendering or media-byte verification.
            routes["/news/"] = (200, "")
            routes["/content/images/synthetic.png"] = (200, "not an image")
            for probe in readers.values():
                assert probe()["events"][0]["outcome"] == "success"
            report("status_only_limit", empty_page_accepted=True, nonimage_media_accepted=True,
                   useful_render_adapter="test-only; validates render_page response, no actual Chromium")

            spool = monitor.open_spool(directory + "/native.sqlite3")
            try:
                result = monitor.collect_once(spool, now=datetime.now(timezone.utc),
                    probes={"native_bot": None, "telegram": None}, canonical_reader=None)
                assert not result["errors"]
                assert all(row["status"] == "unknown" and row["coverage_reason"] == "probe_not_configured"
                           for row in records(spool, "health"))
                assert not records(spool, "incidents")
                report("native_polling", implemented=False, runtime_representation="unknown/probe_not_configured",
                       polling_fault_recovery_verified=False)
            finally:
                spool.close()
            assert all(method == ("POST" if path == "/api/v1/epinews/render" else "GET")
                       for method, path in requests)
            report("complete", cycles=10, synthetic_http_requests=len(requests),
                   installed_modules={module.__name__: hashlib.sha256(Path(module.__file__).read_bytes()).hexdigest()
                                      for module in (monitor, verification, articles)})
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


if __name__ == "__main__":
    main()
