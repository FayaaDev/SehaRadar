"""Run in CD with the browser service running; --watch requires the smoke stack."""
import asyncio
import json
import os
import sys
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from playwright.async_api import Error, async_playwright


def request(path, method="GET", data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = Request("http://changedetection:5000/api/v1/watch" + path, data=body, method=method,
                  headers={"x-api-key": os.environ["CHANGEDETECTION_API_KEY"],
                           "Content-Type": "application/json"})
    with urlopen(req, timeout=10) as response:
        text = response.read().decode()
        return json.loads(text) if text and "application/json" in response.headers.get("Content-Type", "") else text


async def main():
    # This service really is reachable; a refused browser request is not merely
    # an absent service. The browser's own loopback hosts this same listener.
    with urlopen("http://browser:8080/stats", timeout=10) as response:
        assert response.status == 200
    async with async_playwright() as p:
        # Simulate a public-looking hostname resolving to loopback inside Chrome,
        # after application URL validation. The kernel sees the final IP only.
        query = urlencode({"--host-resolver-rules": "MAP rebound.example 127.0.0.1"})
        browser = await p.chromium.connect_over_cdp("ws://browser:3000?" + query)
        try:
            page = await browser.new_page()
            await page.goto("https://example.com", timeout=60000)
            assert await page.title() == "Example Domain"
            print("PASS: real public HTTPS navigation", flush=True)

            async def synthetic(route):
                if route.request.url.endswith("/redirect"):
                    await route.fulfill(status=302, headers={"Location": "http://browser:8080/stats"})
                else:
                    await route.fulfill(content_type="text/html", body="""
                        <body>before<script>document.body.textContent = 'JavaScript rendered';</script>
                    """)

            await page.route("https://browser-check.example/**", synthetic)
            await page.goto("https://browser-check.example/page")
            assert await page.inner_text("body") == "JavaScript rendered"
            assert await page.evaluate("""async () => {
                try {
                    await fetch('http://browser:8080/stats', {signal: AbortSignal.timeout(5000)});
                    return false;
                } catch { return true; }
            }""")
            print("PASS: JavaScript rendering and private subresource blocked", flush=True)
            for url in (
                "http://browser:8080/stats", "http://changedetection:5000/",
                "http://127.0.0.1:8080/stats", "http://[::1]:8080/stats",
                "http://169.254.169.254/", "http://10.0.0.1/",
                "http://192.168.0.1/", "http://100.64.0.1/",
                "http://rebound.example:8080/stats",
                "https://browser-check.example/redirect",
            ):
                try:
                    await page.goto(url, timeout=10000)
                except Error as exc:
                    assert "net::ERR_" in str(exc) and "ERR_NAME_NOT_RESOLVED" not in str(exc), str(exc)
                else:
                    raise AssertionError("Browser reached private destination: " + url)
            print("PASS: private/loopback/metadata/shared destinations, redirect and late DNS mapping blocked", flush=True)
        finally:
            await browser.close()

    if "--watch" in sys.argv:
        assert os.getenv("NEWSROOM_ALLOW_PRIVATE_SOURCES") == "true", "Use the isolated smoke project"
        watch = request("", "POST", {"url": "https://example.com", "title": "SYNTHETIC browser check",
                                    "fetch_backend": "html_webdriver"})["uuid"]
        try:
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                history = request(f"/{watch}/history")
                if history:
                    snapshot = request(f"/{watch}/history/{max(history, key=int)}")
                    assert "documentation examples" in snapshot, repr(snapshot)[:500]
                    print("PASS: real CD html_webdriver watch persisted a browser snapshot", flush=True)
                    break
                await asyncio.sleep(2)
            else:
                raise AssertionError("CD browser watch did not capture a snapshot")
        finally:
            request(f"/{watch}", "DELETE")


asyncio.run(main())
