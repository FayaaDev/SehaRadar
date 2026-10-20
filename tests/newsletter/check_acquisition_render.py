"""Bounded acquisition regressions in CD; --live checks the two public examples."""
import asyncio
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, "/app")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / "deployment"))
if "--backend" not in sys.argv:
    import epinews_render as r

URL = "https://source.example/news/report"
REPORT = "https://beaconbio.org/en/report/?reportid=ab48ca89-da50-484b-ba23-3019d52205ca&filtersOpen=false"
TEXT = "A verified public health article describes the investigation and its findings. " * 8
HTML = f"<article><h1>Health investigation</h1><p>{TEXT}</p></article>"


def rejects(code, fn, *args):
    try:
        fn(*args)
    except Exception as error:
        assert r.failure_code(error) == code, (code, r.failure_code(error))
    else:
        raise AssertionError("Expected " + code)


def parser_checks():
    # Observed SABA h5/bare-text structure, with unrelated stories alongside it.
    saba = f'''<div class="col-md-9"><div class="col-md-12 newsheader"><h5>Health investigation</h5></div>
    <div class="col-md-12">2026-10-20</div><div class="row"><img src="/photo.jpg"></div>
    <div class="col-md-12">{TEXT}<br>Final paragraph.</div>
    <div class="newsheader"><h2>Related stories</h2></div><a>Unrelated story</a></div>'''
    page = r.parse_document(saba, "https://www.sabanew.net/story/ar/153883", "article")
    assert page["title"] == "Health investigation" and "Unrelated" not in page["text"]
    assert page["source_published_at"] is None  # Never invent a date from discovery.
    for html in ("<body>Loading report</body>", HTML, '<main><h2>Promotional story</h2><p>' + TEXT + '</p></main>'):
        rejects("report_not_ready", r.parse_document, html, REPORT, "article")
    for final in (REPORT.replace("ab48ca89", "bb48ca89"), "https://beaconbio.org/en/", URL):
        rejects("unsupported", r.checked_redirect, REPORT, final)
    for html in (f'<main><h1>Access denied</h1><p>{TEXT}</p></main>',
                 '<title>Just a moment</title><body>Challenge shell</body>',
                 f'<main><h1>Report</h1><p>Please log in to continue. {TEXT}</p></main>'):
        rejects("access_restricted", r.parse_document, html, URL, "article")


def reply(status=200, headers=None, chunks=None):
    response = MagicMock(status_code=status, headers=headers or {"Content-Type": "text/html"}, encoding="utf-8")
    response.__enter__.return_value = response
    response.iter_content.return_value = iter(chunks if chunks is not None else [HTML.encode()])
    return response


def http_checks():
    import requests
    cases = [
        ("access_restricted", [reply(status=402)]),
        ("access_restricted", [reply(status=403)]),
        ("unsupported", [reply(headers={"Content-Type": "application/json"})]),
        ("unsupported", [reply(headers={"Content-Type": "text/html", "Content-Length": str(r.MAX_DOCUMENT + 1)})]),
        ("unsupported", [reply(chunks=[b"x" * (r.MAX_DOCUMENT + 1)])]),
        ("unsupported", [reply(status=302, headers={"Location": "http://127.0.0.1/private"})]),
        ("unsupported", [reply(status=302, headers={"Location": "https://elsewhere.example/report"})]),
        ("no_article", [reply(chunks=[b"<main>Loading</main>"])]),
    ]
    with patch.object(r, "validate_dns"):
        for code, responses in cases:
            with patch.object(requests, "Session") as factory:
                session = factory.return_value.__enter__.return_value
                session.get.side_effect = responses
                rejects(code, r.fetch_article, URL)
        with patch.object(requests, "Session") as factory:
            session = factory.return_value.__enter__.return_value
            session.get.side_effect = [reply(status=302, headers={"Location": "/news/final"}), reply()]
            page = r.fetch_article(URL)
            assert page["acquisition_method"] == "http" and page["url"].endswith("/news/final")
            assert session.trust_env is False and session.cookies.clear.call_count == 2
            assert session.get.call_args.kwargs["allow_redirects"] is False
            assert set(session.get.call_args.kwargs["headers"]) == {"Accept", "User-Agent"}
        with patch.object(requests, "Session") as factory, \
                patch.object(r.time, "monotonic", side_effect=[0, 0, 9]):
            factory.return_value.__enter__.return_value.get.return_value = reply()
            rejects("timeout", r.fetch_article, URL)
        arabic = "تقرير الصحة العامة حول نتائج التحقيق والاستجابة الصحية. " * 8
        for prefix, content_type, encoding in (
                ('<meta charset="utf-8">', "text/html", "utf-8"),
                ('', "text/html", "utf-8"),
                ('\ufeff', "text/html", "utf-8"),
                ('', "text/html; charset=windows-1256", "windows-1256")):
            response = reply(headers={"Content-Type": content_type}, chunks=[
                (prefix + f'<article><h1>تقرير صحي</h1><p>{arabic}</p></article>').encode(encoding)])
            response.encoding = "ISO-8859-1"  # Requests' misleading implicit default.
            with patch.object(requests, "Session") as factory:
                factory.return_value.__enter__.return_value.get.return_value = response
                page = r.fetch_article(URL)
                assert page["title"] == "تقرير صحي" and page["text"] == arabic.strip()
    # Real installed connection guard, not just public_url syntax checks.
    import fetch_guard
    from urllib3.util import connection
    with patch.object(connection, "create_connection", connection.create_connection):
        fetch_guard.install()
        with patch.object(r.socket, "getaddrinfo", return_value=[(2, 1, 6, "", ("10.0.0.1", 80))]):
            rejects("unsupported", r.fetch_article, "http://source.example/news/report")
            with patch.object(r, "validate_dns"):
                rejects("network", r.fetch_article, "http://source.example/news/report")


async def browser_checks():
    page = SimpleNamespace(goto=AsyncMock(return_value=SimpleNamespace(status=200)),
                           url=URL, evaluate=AsyncMock(side_effect=["<main>Loading</main>", HTML]), on=MagicMock())
    first = SimpleNamespace(new_page=AsyncMock(side_effect=RuntimeError("Target page, context or browser has been closed")), close=AsyncMock())
    second = SimpleNamespace(new_page=AsyncMock(return_value=page), close=AsyncMock())
    browser = SimpleNamespace(new_context=AsyncMock(side_effect=[first, second]), close=AsyncMock())
    playwright = SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=AsyncMock(return_value=browser)))
    manager = AsyncMock()
    manager.__aenter__.return_value = playwright
    with patch("playwright.async_api.async_playwright", return_value=manager), \
            patch.dict(r.os.environ, {"PLAYWRIGHT_DRIVER_URL": "ws://browser:3000"}), \
            patch.object(r, "guarded_http", return_value=None) as http:
        result = await r.render(URL, "article")
        assert result["acquisition_method"] == "browser" and result["text"] == TEXT.strip()
        assert browser.new_context.await_count == 2 and page.evaluate.await_count == 2
        first.close.assert_awaited_once()
        second.close.assert_awaited_once()
        assert len(http.call_args_list) == 3 and all(call.args[1] == "dns" for call in http.call_args_list)
        http.reset_mock()
        # Exact public report endpoint's access response must stop before extraction.
        browser.new_context.side_effect = None
        browser.new_context.return_value = second
        page.url = REPORT
        page.evaluate.reset_mock()
        def register(event, callback):
            callback(SimpleNamespace(url="https://api.beaconbio.org/public/report/ab48ca89-da50-484b-ba23-3019d52205ca", status=402))
        page.on.side_effect = register
        try:
            await r.render(REPORT, "article")
        except r.AcquisitionFailure as error:
            assert error.failure_code == "access_restricted"
        else:
            raise AssertionError("Restricted report accepted")
        page.evaluate.assert_not_called()
        assert all(call.args[1] == "dns" for call in http.call_args_list)
        http.reset_mock()
        # An unrelated report's status is not evidence about the requested ID.
        page.on.side_effect = lambda event, callback: callback(SimpleNamespace(
            url="https://api.beaconbio.org/public/report/bb48ca89-da50-484b-ba23-3019d52205ca", status=402))
        page.evaluate.side_effect = None
        page.evaluate.return_value = HTML
        with patch.object(r, "ARTICLE_READY_SECONDS", 0):
            try:
                await r.render(REPORT, "article")
            except r.AcquisitionFailure as error:
                assert error.failure_code == "report_not_ready"
            else:
                raise AssertionError("Unrelated report DOM accepted")
        assert all(call.args[1] == "dns" for call in http.call_args_list)
    for code, expected_calls in (("browser_session", 2), ("timeout", 1), ("network", 1)):
        with patch.object(r, "browser_render", AsyncMock(side_effect=r.AcquisitionFailure(code))) as browser, \
                patch.object(r, "guarded_http", return_value={"text": TEXT, "acquisition_method": "http"}) as http:
            assert (await r.render(URL, "article"))["acquisition_method"] == "http"
            assert browser.await_count == expected_calls
            http.assert_called_once()
    for code in ("access_restricted", "unsupported"):
        with patch.object(r, "browser_render", AsyncMock(side_effect=r.AcquisitionFailure(code))), patch.object(r, "guarded_http") as http:
            try:
                await r.render(URL, "article")
            except r.AcquisitionFailure as error:
                assert error.failure_code == code
            else:
                raise AssertionError("Terminal restriction bypassed")
            http.assert_not_called()
    for primary in ("browser_session", "timeout", "network"):
        with patch.object(r, "browser_render", AsyncMock(side_effect=r.AcquisitionFailure(primary))), \
                patch.object(r, "guarded_http", side_effect=r.AcquisitionFailure("access_restricted")):
            try:
                await r.render(URL, "article")
            except r.AcquisitionFailure as error:
                assert error.failure_code == primary
            else:
                raise AssertionError("HTTP-only rejection hid browser failure")
    calls = []
    async def stalled_browser(url, mode, deadline):
        calls.append(deadline)
        if len(calls) == 1:
            raise r.AcquisitionFailure("browser_session")
        await asyncio.sleep(10)
    with patch.object(r, "browser_render", side_effect=stalled_browser), \
            patch.object(r, "BROWSER_ATTEMPT_SECONDS", 0.02), patch.object(r, "BROWSER_STAGE_SECONDS", 0.04), \
            patch.object(r, "guarded_http", return_value={"text": TEXT, "acquisition_method": "http"}) as http:
        result = await asyncio.wait_for(r.render(URL, "article"), timeout=0.5)
        assert len(calls) == 2 and result["acquisition_method"] == "http"
        http.assert_called_once()
    with patch.object(r, "browser_render", AsyncMock(side_effect=r.AcquisitionFailure("network"))), \
            patch.object(r, "guarded_http", side_effect=[{"text": TEXT, "acquisition_method": "http",
                                                         "source_image_url": "https://source.example/photo"},
                                                        TimeoutError("optional image")]):
        assert (await r.render(URL, "article"))["text"] == TEXT


async def process_checks():
    import time

    # Parent-side requests mocks cannot cross exec. Inject only the fetch result
    # into the actual child code; imports, guard installation and IPC stay real.
    fixture = {"url": URL, "title": "تقرير صحي", "text": TEXT, "links": [], "acquisition_method": "http"}
    child = r.HTTP_CHILD.replace("    try:\n", "    assert fetch_guard.connection.create_connection.__name__ == 'public_connection'\n"
                                + f"    renderer.fetch_article = lambda url: {fixture!r}\n    try:\n")
    with patch.object(r, "HTTP_CHILD", child):
        assert await r.guarded_http(URL) == fixture
    child = r.HTTP_CHILD.replace("    try:\n", "    def fail(url):\n        raise RuntimeError('private transport details')\n"
                                "    renderer.fetch_article = fail\n    try:\n")
    with patch.object(r, "HTTP_CHILD", child):
        try:
            await r.guarded_http(URL)
        except r.AcquisitionFailure as error:
            assert error.failure_code == "network" and "private" not in str(error)
        else:
            raise AssertionError("Child exception was not classified")
    try:
        await r.guarded_http("http://127.0.0.1/private")
    except r.AcquisitionFailure as error:
        assert error.failure_code == "unsupported"
    else:
        raise AssertionError("Child accepted a private URL")

    processes = []
    real_spawn = asyncio.create_subprocess_exec
    async def record_spawn(*args, **kwargs):
        process = await real_spawn(*args, **kwargs)
        processes.append(process)
        return process
    # A real child deliberately ignores TERM and hangs beyond the real deadline.
    # This exercises KILL/reaping, not mocked time or a cancelled requests thread.
    hang = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"
    with patch.object(r, "HTTP_CHILD", hang), patch.object(r.asyncio, "create_subprocess_exec", side_effect=record_spawn):
        started = time.monotonic()
        try:
            await r.guarded_http(URL)
        except asyncio.TimeoutError:
            pass
        else:
            raise AssertionError("Hung child exceeded deadline")
        assert time.monotonic() - started < 10 and processes[-1].returncode == -9
        task = asyncio.create_task(r.guarded_http(URL))
        while len(processes) < 2:
            await asyncio.sleep(0.01)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        else:
            raise AssertionError("Cancellation swallowed")
        assert processes[-1].returncode is not None
    print("Real HTTP subprocess guard/Unicode IPC/deadline/TERM-to-KILL/reaping/cancellation checks passed")


def browser_deadline_checks():
    """Real hung children through Flask -> asyncio.run -> browser -> slot release."""
    import time
    from flask import Flask
    from flask_restful import Api

    app = Flask(__name__)
    datastore = SimpleNamespace(data={"settings": {"application": {
        "api_access_token": "fixture-token", "api_access_token_enabled": True}}})
    Api(app).add_resource(r.EpiNewsRender, "/render", resource_class_kwargs={"datastore": datastore})
    client = app.test_client()
    page = SimpleNamespace(goto=AsyncMock(return_value=SimpleNamespace(status=200)), on=MagicMock(),
                           evaluate=AsyncMock(return_value='<meta property="og:image" content="https://source.example/photo">' + HTML))
    context = SimpleNamespace(new_page=AsyncMock(return_value=page), close=AsyncMock())
    browser = SimpleNamespace(new_context=AsyncMock(return_value=context), close=AsyncMock())
    manager = AsyncMock()
    manager.__aenter__.return_value = SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=AsyncMock(return_value=browser)))
    processes = []
    real_spawn = asyncio.create_subprocess_exec
    original_render = r.render
    async def record_spawn(*args, **kwargs):
        process = await real_spawn(*args, **kwargs)
        processes.append((process, args[-1]))
        return process

    with patch("playwright.async_api.async_playwright", return_value=manager), \
            patch.dict(r.os.environ, {"PLAYWRIGHT_DRIVER_URL": "ws://browser:3000"}), \
            patch.object(r.asyncio, "create_subprocess_exec", side_effect=record_spawn), \
            patch.object(r.asyncio, "to_thread", side_effect=AssertionError("Browser used a blocking thread")):
        for phase in ("initial_dns", "final_dns", "image", "cancel_dns", "cancel_image"):
            processes.clear()
            url = REPORT if phase in {"initial_dns", "final_dns"} else URL
            page.url = url + "&hydrated=true" if phase == "final_dns" else url
            child = r.HTTP_CHILD.replace("    try:\n", f"""    import signal, time
    def hang():
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        time.sleep(60)
    def dns(url):
        if {phase!r} in ('initial_dns', 'cancel_dns') or ({phase!r} == 'final_dns' and 'hydrated=true' in url):
            hang()
    renderer.validate_dns = dns
    renderer.fetch_source_image = lambda url: hang()
    try:
""")
            async def cancel_browser(url, mode):
                task = asyncio.create_task(original_render(url, mode))
                target = "image" if phase == "cancel_image" else "dns"
                try:
                    async def wait_for_child():
                        while not any(operation == target for _, operation in processes):
                            await asyncio.sleep(0.01)
                    await asyncio.wait_for(wait_for_child(), timeout=5)
                finally:
                    task.cancel()
                    await task

            started = time.monotonic()
            with patch.object(r, "HTTP_CHILD", child):
                if phase.startswith("cancel_"):
                    with patch.object(r, "render", side_effect=cancel_browser):
                        try:
                            client.post("/render", json={"url": url, "mode": "article"}, headers={"x-api-key": "fixture-token"})
                        except asyncio.CancelledError:
                            pass
                        else:
                            raise AssertionError("Browser cancellation swallowed")
                else:
                    response = client.post("/render", json={"url": url, "mode": "article"}, headers={"x-api-key": "fixture-token"})
                    if phase == "image":
                        assert response.status_code == 200 and response.json["text"] == TEXT.strip()
                        assert response.json["acquisition_method"] == "browser" and "source_image" not in response.json
                    else:
                        assert response.status_code == 502 and response.json["failure_code"] == "timeout"
            elapsed = time.monotonic() - started  # Includes asyncio.run/executor shutdown.
            assert elapsed < (12 if phase == "image" else 6), (phase, elapsed)
            assert processes and all(process.returncode is not None for process, _ in processes)
            assert r.RENDER_SLOT.acquire(blocking=False), "Render slot retained after browser hang"
            r.RENDER_SLOT.release()
            print(json.dumps({"browser_deadline_phase": phase, "elapsed_seconds": round(elapsed, 2), "slot_released": True}))


async def live():
    for name, url in (("saba", "https://www.sabanew.net/story/ar/153883"), ("beacon", REPORT)):
        try:
            result = await asyncio.wait_for(r.render(url, "article"), timeout=50)
            print(json.dumps({"site": name, "method": result["acquisition_method"],
                              "title_length": len(result["title"]), "text_length": len(result["text"]),
                              "published": result.get("source_published_at")}))
        except Exception as error:
            print(json.dumps({"site": name, "failure_code": r.failure_code(error)}))


async def diagnose():
    """Run via docker exec stdin against the unchanged installed renderer."""
    from contextlib import suppress
    import os
    from urllib.parse import urlsplit
    from playwright.async_api import async_playwright

    async with async_playwright() as playwright:
        for name, url in (("saba", "https://www.sabanew.net/story/ar/153883"), ("beacon", REPORT)):
            browser = context = None
            try:
                browser = await playwright.chromium.connect_over_cdp(os.environ["PLAYWRIGHT_DRIVER_URL"], timeout=10000)
                context = await browser.new_context(service_workers="block", accept_downloads=False)
                page = await context.new_page()
                report_status = []
                page.on("response", lambda response: report_status.append(response.status)
                        if response.url == "https://api.beaconbio.org/public/report/ab48ca89-da50-484b-ba23-3019d52205ca" else None)
                response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                final = urlsplit(page.url)
                print(json.dumps({"site": name, "phase": "navigation", "status": response.status if response else None,
                                  "final_url": final.scheme + "://" + final.netloc + final.path, "context_error": None}))
                for delay in (0, 5, 10):
                    await asyncio.sleep(delay)
                    html = await page.content()
                    rejection = None
                    try:
                        result = r.parse_document(html, page.url, "article")
                        length = len(result["text"])
                    except ValueError as error:
                        length = 0
                        rejection = str(error) if str(error) in {
                            "Article heading unavailable", "Article content unavailable", "Article content too short",
                            "Listing is not an article", "access_restricted", "report_not_ready"} else "other_rejection"
                    print(json.dumps({"site": name, "delay": delay, "dom_bytes": len(html.encode()),
                                      "h1_count": await page.locator("h1").count(),
                                      "paragraph_count": await page.locator("p").count(),
                                      "extraction_rejection": rejection, "text_length": length,
                                      "report_status": report_status[-2:]}))
            except Exception as error:
                print(json.dumps({"site": name, "phase": "context_navigation", "context_error":
                                  "timeout" if type(error).__name__ == "TimeoutError" else "browser_error"}))
            finally:
                for resource in (context, browser):
                    if resource:
                        with suppress(Exception):
                            await asyncio.wait_for(resource.close(), timeout=2)


def backend_checks():
    import httpx
    from newsletter.articles import ACQUISITION_RETRYABLE, AcquisitionError, render_page

    def capture(payload, status=200, mode="article"):
        with httpx.Client(transport=httpx.MockTransport(
                lambda request: httpx.Response(status, json=payload))) as client:
            return render_page(client, URL, mode)

    page = {"url": URL, "title": "Health investigation", "text": TEXT, "links": [],
            "source_published_at": "2026-10-20", "acquisition_method": "browser"}
    legacy = {key: value for key, value in page.items() if key != "acquisition_method"}
    assert capture(legacy)["acquisition_method"] == "browser"
    discovery = capture(dict(legacy, text="", links=[{"url": URL, "title": "Report"}]), mode="discover")
    assert "acquisition_method" not in discovery and discovery["links"]
    for method in ("browser", "http"):
        result = capture(dict(page, acquisition_method=method))
        assert result["acquisition_method"] == method
        assert result["source_published_at"].isoformat() == "2026-10-20"
        assert result["source_image"] is None
    for method in (None, [], {}, "arbitrary-json", True):
        try:
            capture(dict(page, acquisition_method=method))
        except AcquisitionError as error:
            assert error.failure_code == "unsupported" and not error.retryable
        else:
            raise AssertionError("Unvalidated method accepted")
    for code, retryable in ACQUISITION_RETRYABLE.items():
        try:
            capture({"error": "secret upstream message", "failure_code": code, "retryable": retryable}, 502)
        except AcquisitionError as error:
            assert error.failure_code == code and error.retryable is retryable and "secret" not in str(error)
        else:
            raise AssertionError("Expected acquisition failure")
    for payload in ({"failure_code": "access_restricted", "retryable": True},
                    {"failure_code": "network", "retryable": 1},
                    {"failure_code": [], "retryable": False},
                    {"failure_code": "secret message", "retryable": False}, [], None):
        try:
            capture(payload, 502)
        except AcquisitionError as error:
            assert error.failure_code == "network" and error.retryable and "secret" not in str(error)
        else:
            raise AssertionError("Unvalidated failure accepted")
    print("Backend acquisition method/error/retryability/date/optional-image contract checks passed")


if __name__ == "__main__":
    if "--backend" in sys.argv:
        backend_checks()
    elif "--diagnose" in sys.argv:
        asyncio.run(diagnose())
    elif "--live" in sys.argv:
        asyncio.run(live())
    else:
        parser_checks()
        http_checks()
        asyncio.run(browser_checks())
        process_started = r.time.monotonic()
        asyncio.run(process_checks())
        assert r.time.monotonic() - process_started < 15  # Includes asyncio.run shutdown.
        browser_deadline_checks()
        print("Acquisition shell/delay/session/static fallback/report identity/access/boundary checks passed")
