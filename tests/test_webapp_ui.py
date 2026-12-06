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
        "/home/antigravity/.gemini/jetski/brain/v1/default/jetski_remote_agents_3p_devbox/c57ba829-d90c-44ac-82d0-f7f2eeea71e4/screenshots",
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

            # Assert 3-tab sticky header, Lantern SVG mark, ONC Lantern links, light default #FAFAFA
            assert page.locator(".nav-tab").count() == 3, "Expected simplified 3-tab navigation"
            assert page.locator(".brand-lantern svg").count() == 1, "Expected Open Lantern SVG mark"
            assert page.locator("a[href*='lantern.healthit.gov']").count() >= 2, "Expected ONC Lantern attribution links"
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
            bg_light = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert bg_light == "rgb(250, 250, 250)", f"Expected #FAFAFA light canvas, got {bg_light}"

            # Assert 4-metric Hero KPI strip including distinct Hub / EHR Announced (9/40)
            kpi_count = page.locator("#hero-kpi-strip .kpi-card").count()
            assert kpi_count == 4, f"Expected 4 hero KPI cards, got {kpi_count}"
            hub_kpi = page.locator("#hero-kpi-strip [data-kpi-id='hub-announced'] .kpi-value").inner_text()
            assert hub_kpi == "9/40", f"Expected 9/40 Hub / EHR Announced KPI, got {hub_kpi}"

            # Assert 3 compliance timeline cells read clearly as 'X days until <Event>'
            cd_count = page.locator("#compliance-countdown-strip .ribbon-cell").count()
            assert cd_count == 3, f"Expected 3 compliance ribbon cells, got {cd_count}"
            assert page.locator("#compliance-countdown-strip a[href*='federalregister.gov']").count() >= 2
            clocks_text = page.locator("#compliance-countdown-strip .ribbon-clock").all_inner_texts()
            assert all("days until" in t and "h " not in t and "m " not in t for t in clocks_text), f"Expected 'days until' clocks: {clocks_text}"
            ribbon_full = page.locator("#compliance-countdown-strip").inner_text()
            assert "Payer Medical ePA APIs Go Live" in ribbon_full and "Mandatory Provider ePA Reporting" in ribbon_full
            same_size = page.evaluate(
                "getComputedStyle(document.querySelector('.ribbon-days')).fontSize === getComputedStyle(document.querySelector('.ribbon-event')).fontSize"
            )
            assert same_size, "Expected .ribbon-days and .ribbon-event to share identical font-size"

            # Assert zero horizontal overflow & capture light-mode hero at top of page
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01_hero_light.png"), full_page=False)

            # Assert interactive SVG Overview Chart & segmented toggle + hover tooltip
            assert page.locator("#overview-svg-chart svg").count() == 1
            page.locator("#overview-svg-chart .chart-bar-hit").first.hover()
            page.wait_for_selector("#chart-tooltip:not([hidden])")
            page.click("#seg-chart-plannet")
            page.wait_for_timeout(100)
            assert "Plan-Net" in page.locator("#overview-chart-title").inner_text()
            page.click("#seg-chart-epa")

            # Assert favicon.ico returns HTTP 200
            ico_status = page.evaluate("fetch('favicon.ico').then(r => r.status)")
            assert ico_status == 200, f"favicon.ico failed: HTTP {ico_status}"

            # Capture visual snapshot + top payers section
            page.locator("#viz-heading").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01b_viz_snapshot.png"), full_page=False)

            # Assert 1 Harvey Ball per payer row + 5-level Harvey legend + ePA workflow explainer
            top_rows = page.locator("#top-payers-tbody tr.clickable").count()
            assert top_rows >= 10, f"Expected >=10 top payer rows, got {top_rows}"
            assert page.locator("#top-payers-tbody svg.harvey-svg").count() == top_rows, "Expected exactly 1 Harvey Ball per payer row"
            assert page.locator("#harvey-legend-bar svg.harvey-svg").count() == 5
            page.locator("#top-payers-section").scroll_into_view_if_needed()
            page.wait_for_timeout(100)
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01c_top_payers.png"), full_page=False)

            page.locator("#epa-explainer-drawer summary").click()
            assert page.locator("#epa-explainer-drawer").evaluate("el => el.open") is True
            assert page.locator("#epa-explainer-body .explainer-step").count() == 4
            page.locator("#epa-explainer-drawer summary").click()

            # Assert regulatory scope accordion expands cleanly
            page.locator("#reg-scope-drawer summary").click()
            assert page.locator("#reg-scope-drawer").evaluate("el => el.open") is True
            page.locator("#reg-scope-drawer summary").click()

            # Assert 51 equal-square US map tiles with clean 2-letter labels only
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

            # Assert 50/50 split: map on left half, payer list on right half
            split_check = page.evaluate(
                """() => {
                    const left = document.querySelector('.finder-map-pane').getBoundingClientRect();
                    const right = document.querySelector('.finder-list-pane').getBoundingClientRect();
                    return {
                        sideBySide: Math.abs(left.top - right.top) <= 2 && right.left > left.left + 100,
                        equalWidth: Math.abs(left.width - right.width) <= 4,
                    };
                }"""
            )
            assert split_check == {"sideBySide": True, "equalWidth": True}, f"Expected 50/50 split: {split_check}"

            # Assert NJ is loaded by default on first load with Horizon BCBS NJ visible
            page.locator("#find-my-payer").scroll_into_view_if_needed()
            assert page.locator("#us-tile-map [data-tile-state='NJ'].selected").count() == 1, "Expected NJ selected by default"
            assert page.locator("#find-state-select").input_value() == "NJ", "Expected state dropdown set to NJ"
            nj_text = page.locator("#state-results-wrap").inner_text()
            assert "Horizon Blue Cross Blue Shield of New Jersey" in nj_text and "9 Payers in New Jersey (NJ)" in nj_text
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01d_default_nj.png"), full_page=False)

            # Clicking Horizon BCBS NJ opens drawer with Section 5 Supplemental News & Intermediary Signals (Availity)
            page.locator("#state-results-tbody tr.clickable[data-payer-row='horizon-bcbsnj']").click()
            page.wait_for_selector("#payer-drawer-backdrop:not([hidden])")
            assert "Horizon Blue Cross Blue Shield of New Jersey" in page.locator("#drawer-title").inner_text()
            assert page.locator("#payer-drawer details.drawer-section").count() == 5
            assert "Availity" in page.locator("#drawer-body").inner_text()
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01e_horizon_drawer.png"), full_page=False)
            page.click("#drawer-close")
            page.wait_for_selector("#payer-drawer-backdrop[hidden]", state="attached")

            # Assert Supplemental Research preview section renders 3 featured cards
            page.locator("#market-signals-preview").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            assert page.locator("#landing-signals-grid .signal-card").count() == 3
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01f_signals_preview.png"), full_page=False)

            # Test clicking another state square (WA) loads FULL table of all WA payers on the right half
            page.locator("#find-my-payer").scroll_into_view_if_needed()
            page.click("#us-tile-map [data-tile-state='WA']")
            page.wait_for_selector("#state-results-tbody tr.clickable")
            wa_rows = page.locator("#state-results-tbody tr.clickable").count()
            assert wa_rows >= 10, f"Expected full WA payer list (>=10 rows), got {wa_rows}"
            assert page.locator("#state-results-tbody svg.harvey-svg").count() == wa_rows
            wa_text = page.locator("#state-results-wrap").inner_text()
            assert "Premera Blue Cross" in wa_text and "Regence" in wa_text and "UnitedHealthcare" in wa_text

            # Test typeahead search opens drawer on Enter
            page.fill("#find-payer-input", "Premera")
            page.wait_for_selector("#find-payer-dropdown:not([hidden]) [data-ta-payer]")
            page.press("#find-payer-input", "Enter")
            page.wait_for_selector("#payer-drawer-backdrop:not([hidden])")
            assert "Premera Blue Cross" in page.locator("#drawer-title").inner_text()
            page.click("#drawer-close")

            # Test tracking a payer from the state table auto-opens My Practice Payer Mix drawer + reveals CSV export
            page.locator("#state-results-tbody [data-track-payer]").first.click()
            page.wait_for_timeout(120)
            assert page.locator("#watchlist-drawer").evaluate("el => el.open") is True
            assert page.locator("#my-payer-mix-body tbody tr").count() >= 1
            assert page.locator("#btn-export-mix").is_visible()

            # Test View 2: All 40 Payers + Hub / EHR Signal filter + column sorting
            page.click("#tab-payers")
            page.wait_for_timeout(150)
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 40
            page.click("#chip-epa-hub")
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 9, "Expected 9 Hub / EHR Signal payers"
            page.click("#chip-epa-all")
            page.click("#epa-matrix-table [data-sort-col='name']")
            first_sorted = page.locator("#epa-matrix-tbody tr.clickable .payer-name-cell").first.inner_text()
            assert first_sorted.startswith("A"), f"Expected alphabetical sort, got {first_sorted}"
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_02_all_payers.png"), full_page=False)

            # Test View 3: Research & Data (News & Announcements + 2-County Audit + NPI Explorer)
            page.click("#tab-research")
            page.wait_for_timeout(150)
            assert page.locator("#research-signals-list .signal-card").count() == 8
            page.click("#news-category-filters [data-news-cat='payer']")
            assert page.locator("#research-signals-list .signal-card").count() == 3
            page.click("#news-category-filters [data-news-cat='ALL']")
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03_research.png"), full_page=False)

            page.locator("#research-explorer-drawer summary").click()
            page.wait_for_selector("#explorer-tbody tr.clickable")
            page.locator("#explorer-tbody tr.clickable").first.click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "NPI " in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Verify Correct the Record is in footer and opens modal
            page.locator("#footer-correct-link").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Correct the Record" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Test Dark Theme Toggle on Landing
            page.click("#tab-readiness")
            page.evaluate("window.scrollTo(0, 0)")
            page.click("#btn-theme-toggle")
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
            page.evaluate("document.activeElement && document.activeElement.blur()")
            page.wait_for_timeout(200)
            bg_dark = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert bg_dark != bg_light and bg_dark == "rgb(11, 15, 25)", f"Dark mode bg failed: {bg_dark}"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_04_hero_dark.png"), full_page=False)
            page.click("#btn-theme-toggle")
            page.wait_for_timeout(120)
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
            assert page.evaluate("getComputedStyle(document.body).backgroundColor") == "rgb(250, 250, 250)"
            ctx.close()

            # --- 2. Mobile 390x844 Zero-Overflow Verification ---
            mctx = browser.new_context(viewport={"width": 390, "height": 844})
            mpage = mctx.new_page()
            mpage.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            mpage.on("pageerror", lambda e: page_errors.append(str(e)))

            mpage.goto(base_url, wait_until="networkidle")
            mpage.wait_for_selector("#top-payers-tbody tr.clickable")
            for tab_id in ("#tab-readiness", "#tab-payers", "#tab-research"):
                mpage.click(tab_id)
                mpage.wait_for_timeout(150)
                sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
                assert sw <= iw, f"Mobile 390x844 overflow on {tab_id}: scrollWidth={sw} > innerWidth={iw}"
            mpage.click("#tab-readiness")
            mpage.wait_for_timeout(220)
            mpage.screenshot(path=str(SCREENSHOT_DIR / "mobile_390x844_readiness.png"), full_page=False)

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
    print("[ui-verify] PASS — Editorial minimalist redesign, 4-KPI strip, interactive SVG charts, sortable 40-payer ledger, Desktop 1440x900 & Mobile 390x844 verified with zero errors and zero overflow.")


if __name__ == "__main__":
    run_ui_verification()
