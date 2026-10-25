"""Chrome-printed PDF regression; generate emits base64, verify reads it on stdin.

docker run --rm --network none -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$PWD:/workspace:ro" --entrypoint python3 epinews-smoke-print-weekly:local \
  /workspace/tests/newsletter/check_telegram_pdf_printed.py generate | \
  uv run --with pypdfium2==5.14.0 python tests/newsletter/check_telegram_pdf_printed.py verify
"""
import base64
import sys
import unicodedata


ARABIC = "أصدرت وزارة الصحة تقرير الصحة العامة"
ENGLISH = "Public health report. First English paragraph."
SECOND = "Second English paragraph preserves reading order."
MIXED = "سجل التقرير 123 حالة لدى WHO في عام 2026"


def generate():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path="/opt/google/chrome/chrome", args=["--no-sandbox"])
        page = browser.new_page()
        page.set_content(f"""<!doctype html><meta charset="utf-8">
            <style>body {{font: 20px sans-serif}} section {{break-before: page}}</style>
            <p lang="ar" dir="rtl">{ARABIC}</p>
            <section><p>{ENGLISH}</p><p>{SECOND}</p></section>
            <section lang="ar" dir="rtl"><p>{MIXED}</p></section>""")
        page.evaluate("document.fonts.ready")
        raw = page.pdf(format="A4")
        browser.close()
    print(base64.b64encode(raw).decode("ascii"))


def verify():
    from test_hermes_voting import plugin

    raw = base64.b64decode(sys.stdin.buffer.read().strip(), validate=True)
    url = "https://example.org/printed-report"
    result_url, text, title = plugin.pdf_document(raw, url)
    assert (result_url, title) == (url, None)
    assert "\0" not in text
    # Normalize presentation forms and invisible bidi controls, never word order.
    text = "".join(c for c in unicodedata.normalize("NFKC", text)
                   if unicodedata.category(c) != "Cf")
    pages = [" ".join(page.split()) for page in text.split("\n\n")]
    assert pages == [ARABIC, ENGLISH + " " + SECOND, MIXED], repr(pages)
    print("PASS: real Chrome PDF preserves Arabic, English paragraphs and mixed numbers")


if __name__ == "__main__":
    {"generate": generate, "verify": verify}[sys.argv[1]]()
