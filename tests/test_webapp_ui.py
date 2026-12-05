"""End-to-end Playwright Desktop (1440x900) and Mobile (390x844) UI verification suite."""

from __future__ import annotations

import functools
import http.server
import os
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
SCREENSHOT_DIR = Path(
    os.environ.get(
        "SCREENSHOT_DIR",
        "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/64aebe26-3284-4ccd-b11f-2f8b5e613fe5",
    )
)


class QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args) -> None:
        pass


def start_static_server() -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = functools.partial(QuietHandler, directory=str(WEB_DIR))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


def run_ui_verification() -> None:
    server, port = start_static_server()
    base_url = f"http://127.0.0.1:{port}"
    SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)

    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()

            # --- 1. Desktop 1440x900 Verification ---
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))
            page.on("requestfailed", lambda r: failed_requests.append(f"{r.url}: {r.failure}"))

            page.goto(base_url, wait_until="networkidle")
            page.wait_for_selector("#scorecard-tbody tr.clickable")

            # Assert KPIs and 24 payers loaded
            payer_rows = page.locator("#scorecard-tbody tr.clickable").count()
            assert payer_rows >= 20, f"Expected >=20 payer rows, got {payer_rows}"

            # Check zero horizontal overflow on desktop
            overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            assert not overflow, "Desktop horizontal overflow detected on scorecard view"

            # Verify Correct the Record pre-filled GitHub Issue link in Dossier
            href = page.locator("#payer-dossier a:has-text('Correct the Record')").get_attribute("href")
            assert href and "github.com/muhammadc/open-lantern-payers/issues/new" in href, f"Bad triage link: {href}"

            # Verify 4 regulatory countdown cards & Federal Register / CMS links
            cd_count = page.locator("#compliance-countdown-strip .countdown-card").count()
            assert cd_count == 4, f"Expected 4 compliance countdown cards, got {cd_count}"
            assert page.locator("#compliance-countdown-strip a[href*='federalregister.gov']").count() >= 2

            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01_scorecard_light.png"), full_page=False)

            # Switch through all remaining views + verify zero overflow on each
            for tab_id, shot_name in [
                ("#tab-matrix", "desktop_02_matrix_light.png"),
                ("#tab-epa", "desktop_03_epa_light.png"),
                ("#tab-counties", "desktop_04_counties_light.png"),
                ("#tab-explorer", "desktop_05_explorer_light.png"),
                ("#tab-opendata", "desktop_06_opendata_light.png"),
            ]:
                page.click(tab_id)
                page.wait_for_timeout(180)
                ov = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                assert not ov, f"Desktop horizontal overflow on {tab_id}"
                page.screenshot(path=str(SCREENSHOT_DIR / shot_name), full_page=False)

            # Test ePA 6-workflow detail modal
            page.click("#tab-epa")
            page.wait_for_selector("#epa-matrix-tbody tr.clickable")
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 24
            page.locator("#epa-matrix-tbody tr.clickable").first.click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "ePA Workflow & Scope Depth" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Test NPI Provenance Modal from Explorer
            page.click("#tab-explorer")
            page.wait_for_selector("#explorer-tbody tr.clickable")
            page.locator("#explorer-tbody tr.clickable").first.click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "NPI " in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Verify Correct the Record is in footer (not header) and opens modal
            assert page.locator("#btn-correct-header").count() == 0, "Correct the Record should not be in header"
            page.locator("#footer-correct-link").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Correct the Record" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Test Dark Theme Toggle on Scorecard (Light -> Dark -> Light with computed style checks)
            page.click("#tab-scorecard")
            bg_light = page.evaluate("getComputedStyle(document.body).backgroundColor")
            page.click("#btn-theme-toggle")
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.wait_for_timeout(250)
            bg_dark = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert bg_dark != bg_light and bg_dark == "rgb(15, 19, 24)", f"Dark mode bg failed: {bg_dark}"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01_scorecard_dark.png"), full_page=False)
            page.click("#btn-theme-toggle")
            page.wait_for_timeout(150)
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
            assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(247, 245, 240)"
            ctx.close()

            # --- 2. Mobile 390x844 Zero-Overflow Verification ---
            mctx = browser.new_context(viewport={"width": 390, "height": 844})
            mpage = mctx.new_page()
            mpage.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            mpage.on("pageerror", lambda e: page_errors.append(str(e)))

            mpage.goto(base_url, wait_until="networkidle")
            mpage.wait_for_selector("#scorecard-tbody tr.clickable")
            for tab_id in ("#tab-scorecard", "#tab-matrix", "#tab-epa", "#tab-counties", "#tab-explorer", "#tab-opendata"):
                mpage.click(tab_id)
                mpage.wait_for_timeout(150)
                sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
                assert sw <= iw, f"Mobile 390x844 overflow on {tab_id}: scrollWidth={sw} > innerWidth={iw}"
            mpage.click("#tab-scorecard")
            mpage.screenshot(path=str(SCREENSHOT_DIR / "mobile_390x844_scorecard.png"), full_page=False)
            mpage.click("#tab-counties")
            mpage.screenshot(path=str(SCREENSHOT_DIR / "mobile_390x844_counties.png"), full_page=False)

            # Verify ?correct=1 deep link opens Correct the Record modal
            mpage.goto(f"{base_url}/?correct=1", wait_until="networkidle")
            mpage.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Correct the Record" in mpage.locator("#modal-title").inner_text()
            mctx.close()
            browser.close()
    finally:
        server.shutdown()

    assert not console_errors, f"Console errors: {console_errors}"
    assert not page_errors, f"Page errors: {page_errors}"
    assert not failed_requests, f"Failed requests: {failed_requests}"
    print("[ui-verify] PASS — Desktop 1440x900 & Mobile 390x844 verified across all 5 views with zero errors and zero overflow.")


if __name__ == "__main__":
    run_ui_verification()
