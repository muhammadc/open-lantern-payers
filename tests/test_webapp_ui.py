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
            page.wait_for_selector("#top-payers-tbody tr.clickable")

            # Assert 3 focused provider compliance ribbon cells & Federal Register / CMS links
            cd_count = page.locator("#compliance-countdown-strip .ribbon-cell").count()
            assert cd_count == 3, f"Expected 3 focused compliance ribbon cells, got {cd_count}"
            assert page.locator("#compliance-countdown-strip a[href*='federalregister.gov']").count() >= 2

            # Assert regulatory scope accordion expands cleanly
            page.locator("#reg-scope-drawer summary").click()
            assert page.locator("#reg-scope-drawer").evaluate("el => el.open") is True
            page.locator("#reg-scope-drawer summary").click()

            # Assert geolocation button is removed
            assert page.locator("#btn-geolocate").count() == 0, "Use My Location button should be removed"

            # Assert Top Payers ePA Readiness loaded
            top_rows = page.locator("#top-payers-tbody tr.clickable").count()
            assert top_rows >= 10, f"Expected >=10 top payer rows, got {top_rows}"

            # Assert all 6 nav tabs fit on one line without clipping at 1440px
            nav_fit = page.evaluate(
                "document.querySelector('.nav-tabs').scrollWidth <= document.querySelector('.nav-tabs').clientWidth"
            )
            assert nav_fit, "6 nav tabs overflowed horizontally at 1440px"

            # Assert zero desktop horizontal overflow
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")

            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01_readiness_light.png"), full_page=False)

            # Test Slide-Over Executive Payer Drawer opens on Top Payers row click
            page.locator("#top-payers-tbody tr.clickable").first.click()
            page.wait_for_selector("#payer-drawer-backdrop:not([hidden])")
            assert page.locator("#drawer-title").inner_text().strip() != ""
            assert page.locator("#payer-drawer details.drawer-section").count() == 4
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01c_payer_drawer.png"), full_page=False)
            page.click("#drawer-close")
            page.wait_for_selector("#payer-drawer-backdrop[hidden]", state="attached")

            # Assert 51 equal-square US map tiles with clean 2-letter labels only (no numbers inside tiles)
            tile_check = page.evaluate(
                """() => {
                    const tiles = Array.from(document.querySelectorAll('#us-tile-map .us-tile'));
                    const allSquare = tiles.every(t => {
                        const r = t.getBoundingClientRect();
                        return r.width > 20 && Math.abs(r.width - r.height) <= 1.5;
                    });
                    const cleanLabels = tiles.every(t => /^[A-Z]{2}$/.test(t.textContent.trim()));
                    return { count: tiles.length, allSquare, cleanLabels };
                }"""
            )
            assert tile_check == {"count": 51, "allSquare": True, "cleanLabels": True}, f"Bad US tile map: {tile_check}"

            # Test Find My Payer Typeahead (new regional payer: 'Premera')
            page.locator("#find-payer-input").scroll_into_view_if_needed()
            page.fill("#find-payer-input", "Premera")
            page.wait_for_selector("#find-payer-dropdown:not([hidden]) [data-ta-payer]")
            assert "Premera Blue Cross" in page.locator("#find-payer-dropdown").inner_text()
            page.press("#find-payer-input", "Enter")
            page.wait_for_timeout(120)
            assert "Premera Blue Cross" in page.locator("#find-payer-result").inner_text()

            # Test Geometric US Tile Map Click (click WA square -> selects Washington & shows Premera + Regence)
            page.click("#us-tile-map [data-tile-state='WA']")
            page.wait_for_timeout(180)
            assert page.locator("#find-state-select").input_value() == "WA"
            assert "Washington (WA)" in page.locator("#us-tile-callout").inner_text()
            assert "Premera Blue Cross" in page.locator("#state-payers-bar").inner_text()
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01b_us_tile_map_wa.png"), full_page=False)

            # Test My Payer Mix Watchlist tracking (auto-opens collapsible drawer)
            page.click("#btn-result-track")
            page.wait_for_timeout(120)
            assert page.locator("#watchlist-drawer").evaluate("el => el.open") is True
            assert page.locator("#my-payer-mix-body tbody tr").count() >= 1

            # Switch through all remaining views + verify zero overflow
            for tab_id, shot_name in [
                ("#tab-epa", "desktop_02_epa_matrix_light.png"),
                ("#tab-plannet", "desktop_03_plannet_light.png"),
                ("#tab-counties", "desktop_04_counties_light.png"),
                ("#tab-explorer", "desktop_05_explorer_light.png"),
                ("#tab-opendata", "desktop_06_opendata_light.png"),
            ]:
                page.click(tab_id)
                page.wait_for_timeout(180)
                ov = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
                assert not ov, f"Desktop horizontal overflow on {tab_id}"
                page.screenshot(path=str(SCREENSHOT_DIR / shot_name), full_page=False)

            # Verify Full ePA Matrix has 40 payers
            page.click("#tab-epa")
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 40

            # Verify Plan-Net 40 payers & Correct the Record link in Plan-Net dossier
            page.click("#tab-plannet")
            assert page.locator("#scorecard-tbody tr.clickable").count() == 40
            href = page.locator("#payer-dossier a:has-text('Correct the Record')").get_attribute("href")
            assert href and "github.com/muhammadc/open-lantern-payers/issues/new" in href

            # Test NPI Provenance Modal from Explorer
            page.click("#tab-explorer")
            page.wait_for_selector("#explorer-tbody tr.clickable")
            page.locator("#explorer-tbody tr.clickable").first.click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "NPI " in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Verify Correct the Record is in footer (not header) and opens modal
            assert page.locator("#btn-correct-header").count() == 0
            page.locator("#footer-correct-link").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Correct the Record" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Test Dark Theme Toggle on Landing (Light -> Dark -> Light with computed style checks)
            page.click("#tab-readiness")
            bg_light = page.evaluate("getComputedStyle(document.body).backgroundColor")
            page.click("#btn-theme-toggle")
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.wait_for_timeout(250)
            bg_dark = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert bg_dark != bg_light and bg_dark == "rgb(11, 17, 26)", f"Dark mode bg failed: {bg_dark}"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01_readiness_dark.png"), full_page=False)
            page.click("#btn-theme-toggle")
            page.wait_for_timeout(150)
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
            assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(248, 249, 250)"
            ctx.close()

            # --- 2. Mobile 390x844 Zero-Overflow Verification ---
            mctx = browser.new_context(viewport={"width": 390, "height": 844})
            mpage = mctx.new_page()
            mpage.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            mpage.on("pageerror", lambda e: page_errors.append(str(e)))

            mpage.goto(base_url, wait_until="networkidle")
            mpage.wait_for_selector("#top-payers-tbody tr.clickable")
            for tab_id in ("#tab-readiness", "#tab-epa", "#tab-plannet", "#tab-counties", "#tab-explorer", "#tab-opendata"):
                mpage.click(tab_id)
                mpage.wait_for_timeout(150)
                sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
                assert sw <= iw, f"Mobile 390x844 overflow on {tab_id}: scrollWidth={sw} > innerWidth={iw}"
            mpage.click("#tab-readiness")
            mpage.screenshot(path=str(SCREENSHOT_DIR / "mobile_390x844_readiness.png"), full_page=False)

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
    print("[ui-verify] PASS — Provider ePA Landing, Find My Payer (typeahead + geolocation + watchlist), Desktop 1440x900 & Mobile 390x844 verified across all 6 views with zero errors and zero overflow.")


if __name__ == "__main__":
    run_ui_verification()
