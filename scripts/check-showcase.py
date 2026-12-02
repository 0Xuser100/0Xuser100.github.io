import contextlib
import http.server
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

@contextlib.contextmanager
def serve():
    if len(sys.argv) > 1:
        yield sys.argv[1]
        return
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory="dist", **kwargs)
    with socketserver.TCPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_address[1]}/"
        finally:
            server.shutdown()

with serve() as url, sync_playwright() as playwright:
    browser = playwright.chromium.launch()
    for width, height in [(1440, 960), (390, 844)]:
        page = browser.new_page(viewport={"width": width, "height": height}, reduced_motion="reduce")
        page.goto(url, wait_until="domcontentloaded")
        for lang in ("en", "ar"):
            if lang == "ar":
                page.locator("#language").click()
            tab = page.get_by_role("tab", name="Temporal AI Agent", exact=False)
            tab.click()
            panel = page.locator("#showcase-panel")
            assert tab.get_attribute("aria-selected") == "true"
            assert panel.get_by_role("heading", name="Temporal AI Agent").is_visible()
            assert panel.get_by_text("contract.pdf", exact=True).is_visible()
            assert panel.locator('a[href="#case-5"]').is_visible()
            assert "Temporal-ai-agent" in page.locator("#case-5 a[target=_blank]").get_attribute("href")
            assert page.locator("#project-6 h3").inner_text() == "Telegram Data Analyst"
            assert page.locator("#project-5").count() == 0
            assert page.locator("html").get_attribute("dir") == ("rtl" if lang == "ar" else "ltr")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
            if width >= 1200:
                gap = page.evaluate("""() => {
                    const desc = document.querySelector('.showcase-story > p').getBoundingClientRect()
                    const evidence = document.querySelector('.showcase-evidence').getBoundingClientRect()
                    return evidence.top - desc.bottom
                }""")
                assert 0 <= gap <= 24, gap
            page.locator("#showcase").screenshot(path=f"showcase-{width}-{lang}.png", timeout=30000)
            print(f"Passed {width}px {lang} against {url}")
        page.close()
    browser.close()
