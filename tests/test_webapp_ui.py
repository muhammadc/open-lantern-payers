"""End-to-end Playwright Desktop (1440x900) and Mobile (390x844) UI verification suite."""

from __future__ import annotations

import functools
import http.server
import os
import tempfile
import threading
from pathlib import Path

from playwright.sync_api import sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = REPO_ROOT / "web"
SCREENSHOT_DIR = Path(
    os.environ.get(
        "SCREENSHOT_DIR",
        str(Path(tempfile.gettempdir()) / "open_lantern_screenshots"),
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

            # Assert 4-tab sticky header (including Changes), Lantern SVG mark, ONC Lantern links, light default #FAFAFA
            assert page.locator(".nav-tab").count() == 4, "Expected 4-tab navigation (including Changes)"
            assert page.locator("#tab-changes").is_visible(), "Expected Changes nav tab to be visible"
            assert page.locator(".brand-lantern svg").count() == 1, "Expected Open Lantern SVG mark"
            assert page.locator("a[href*='lantern.healthit.gov']").count() >= 2, "Expected ONC Lantern attribution links"
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
            bg_light = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert bg_light == "rgb(250, 250, 250)", f"Expected #FAFAFA light canvas, got {bg_light}"

            # Assert 4-metric Hero KPI strip including distinct Hub / EHR / Early Adopter KPI (29/100)
            kpi_count = page.locator("#hero-kpi-strip .kpi-card-btn").count()
            assert kpi_count == 4, f"Expected 4 clickable hero KPI cards, got {kpi_count}"
            hub_kpi = page.locator("#hero-kpi-strip [data-kpi-id='hub-announced'] .kpi-value").inner_text()
            assert hub_kpi == "29/100", f"Expected 29/100 Hub / EHR / Early Adopter KPI, got {hub_kpi}"

            # Assert Market Lookup map sits directly under Regulatory Timeline (and above Telemetry Snapshot)
            section_order = page.evaluate(
                """() => {
                    const t = document.querySelector('#timeline-section').getBoundingClientRect().top;
                    const m = document.querySelector('#find-my-payer').getBoundingClientRect().top;
                    const v = document.querySelector('#viz-section').getBoundingClientRect().top;
                    return { t, m, v, ok: t < m && m < v };
                }"""
            )
            assert section_order["ok"], f"Expected Timeline -> Market Lookup -> Telemetry order: {section_order}"
            assert page.locator("[data-parallax-bridge]").count() == 0, "Expected decorative parallax scroll bridges to be removed"

            # Assert ONC branding (no ASTP) and CC BY 4.0 (no Apache 2.0)
            body_text = page.locator("body").inner_text()
            assert "ASTP" not in body_text, "Unexpected ASTP reference still visible"
            assert "Apache 2.0" not in body_text, "Unexpected Apache 2.0 reference still visible"
            assert "CC BY 4.0" in body_text, "Expected CC BY 4.0 license visible"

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

            # Assert clickable KPI stat cards drill straight into filtered All Payers view
            page.click("#hero-kpi-strip [data-kpi-id='fhir-docs']")
            page.wait_for_timeout(120)
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 2, "Expected 2 filtered FHIR ePA Docs payers"
            page.click("#tab-readiness")
            page.wait_for_timeout(100)
            page.click("#hero-kpi-strip [data-kpi-id='open-plannet']")
            page.wait_for_timeout(120)
            import json
            expected_open = json.loads((WEB_DIR / "data" / "dataset.json").read_text(encoding="utf-8"))["headline"]["open_data_payers"]
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == expected_open, (
                f"Expected {expected_open} filtered Open Plan-Net payers"
            )
            # Reset filters and return to readiness view
            page.select_option("#posture-select", "ALL")
            page.click("#chip-epa-all")
            page.click("#tab-readiness")
            page.wait_for_timeout(120)

            # Assert interactive SVG Overview Chart & 3 segmented tabs (ePA | Intermediary Hubs | Plan-Net) + hover tooltip
            assert page.locator("#overview-svg-chart svg").count() == 1
            page.locator("#overview-svg-chart .chart-bar-hit").first.hover()
            page.wait_for_selector("#chart-tooltip:not([hidden])")

            # Switch to Intermediary Hubs tab and verify live Availity gateway metadata + 9 clearinghouse/hub cards
            page.locator("#viz-heading").scroll_into_view_if_needed()
            page.click("#seg-chart-hubs")
            page.wait_for_timeout(140)
            hub_meta_txt = page.locator("#overview-hub-meta").inner_text()
            assert "https://api.availity.com" in hub_meta_txt and "To be determined" in hub_meta_txt
            assert "https://developer.safhir.io/portal" in hub_meta_txt, "Expected OnyxOS/Safhir portal in Intermediary Hubs"
            assert page.locator("#overview-hub-partners .hub-partner-card").count() == 9
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01b_hubs_tab.png"), full_page=False)

            page.click("#seg-chart-plannet")
            page.wait_for_timeout(100)
            assert "Plan-Net" in page.locator("#overview-chart-title").inner_text()
            page.click("#seg-chart-epa")
            page.wait_for_timeout(120)
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01b_viz_snapshot.png"), full_page=False)

            # Assert favicon.ico and og-image.png return HTTP 200 + social meta tags exist
            ico_status = page.evaluate("fetch('favicon.ico').then(r => r.status)")
            assert ico_status == 200, f"favicon.ico failed: HTTP {ico_status}"
            og_status = page.evaluate("fetch('og-image.png').then(r => r.status)")
            assert og_status == 200, f"og-image.png failed: HTTP {og_status}"
            assert page.locator("meta[property='og:image']").count() == 1
            assert page.locator("meta[name='twitter:card'][content='summary_large_image']").count() == 1

            # Assert 1 Harvey Ball per payer row + 5-level Harvey legend + ePA workflow explainer
            top_rows = page.locator("#top-payers-tbody tr.clickable").count()
            assert top_rows >= 10, f"Expected >=10 top payer rows, got {top_rows}"
            assert page.locator("#top-payers-tbody svg.harvey-svg").count() == top_rows, "Expected exactly 1 Harvey Ball per payer row"
            assert page.locator("#harvey-legend-bar svg.harvey-svg").count() == 5
            assert page.locator("#top-payers-tbody .score-num").count() == top_rows, "Expected Score column on Top Payers"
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

            # Assert side-by-side 5fr/7fr split: map on left, wider payer list on right (widened desktop layout)
            split_check = page.evaluate(
                """() => {
                    const left = document.querySelector('.finder-map-pane').getBoundingClientRect();
                    const right = document.querySelector('.finder-list-pane').getBoundingClientRect();
                    return {
                        sideBySide: Math.abs(left.top - right.top) <= 2 && right.left > left.left + 100,
                        listWider: right.width > left.width,
                    };
                }"""
            )
            assert split_check == {"sideBySide": True, "listWider": True}, f"Expected 5fr/7fr split: {split_check}"

            # Assert NJ is loaded by default on first load with Horizon BCBS NJ visible
            page.locator("#find-my-payer").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            # Assert zero vertical map bounce when hovering short (OH) vs long (DC) state names
            top_before = page.evaluate("document.querySelector('#us-tile-map').offsetTop")
            page.hover("#us-tile-map [data-tile-state='OH']")
            top_oh = page.evaluate("document.querySelector('#us-tile-map').offsetTop")
            page.hover("#us-tile-map [data-tile-state='DC']")
            top_dc = page.evaluate("document.querySelector('#us-tile-map').offsetTop")
            assert top_before == top_oh == top_dc, f"Map bounced on hover: {top_before}, {top_oh}, {top_dc}"
            assert page.locator("#us-tile-map [data-tile-state='NJ'].selected").count() == 1, "Expected NJ selected by default"
            assert page.locator("#find-state-select").input_value() == "NJ", "Expected state dropdown set to NJ"
            nj_text = page.locator("#state-results-wrap").inner_text()
            assert "Horizon Blue Cross Blue Shield of New Jersey" in nj_text and "10 Payers in New Jersey (NJ)" in nj_text
            assert page.locator("#state-results-tbody .score-num").count() == 10, "Expected Score column on Market Lookup state table"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01d_default_nj.png"), full_page=False)

            # Clicking Horizon BCBS NJ opens drawer with Live Intermediary Hub card (Availity) & regulated enrollment
            page.locator("#state-results-tbody tr.clickable[data-payer-row='horizon-bcbsnj']").click()
            page.wait_for_selector("#payer-drawer-backdrop:not([hidden])")
            assert "Horizon Blue Cross Blue Shield of New Jersey" in page.locator("#drawer-title").inner_text()
            assert page.locator("#payer-drawer details.drawer-section").count() == 3
            assert page.locator("#payer-drawer .dossier-split-grid .dossier-col-card").count() == 2
            assert page.locator("#drawer-score-card").is_visible(), "Expected score bar card in payer drawer"
            assert page.locator("#payer-drawer .live-hub-card").count() == 1
            drawer_txt = page.locator("#drawer-body").inner_text()
            assert "https://api.availity.com" in drawer_txt and "908,221" in drawer_txt and "/100" in drawer_txt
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

            # Test typeahead layout does not crush long names or clip hub badges, and shows unified /100 scores
            page.fill("#find-payer-input", "horizo")
            page.wait_for_selector("#find-payer-dropdown:not([hidden]) [data-ta-payer='horizon-bcbsnj']")
            ta_metrics = page.evaluate("""() => {
                const dd = document.querySelector('#find-payer-dropdown');
                const ddRect = dd.getBoundingClientRect();
                const nameRect = dd.querySelector('.typeahead-name').getBoundingClientRect();
                const badges = Array.from(dd.querySelectorAll('.typeahead-right .badge, .typeahead-right .wf-badge'));
                const maxBadgeRight = Math.max(...badges.map((b) => b.getBoundingClientRect().right));
                const horizonText = dd.querySelector("[data-ta-payer='horizon-bcbsnj'] .typeahead-right").innerText;
                return {
                    scrollW: dd.scrollWidth,
                    clientW: dd.clientWidth,
                    nameWidth: nameRect.width,
                    badgeClipped: maxBadgeRight > ddRect.right + 1,
                    horizonText,
                };
            }""")
            assert ta_metrics["scrollW"] <= ta_metrics["clientW"], f"Desktop typeahead horizontal overflow: {ta_metrics}"
            assert ta_metrics["nameWidth"] >= 280, f"Desktop typeahead payer name crushed: {ta_metrics}"
            assert not ta_metrics["badgeClipped"], f"Desktop typeahead badge clipped: {ta_metrics}"
            assert "/100" in ta_metrics["horizonText"], f"Expected /100 score badge on Horizon typeahead item: {ta_metrics}"

            # Test Explain score button in typeahead footer opens Scoring Rubric modal
            page.click("#typeahead-explain-score-btn")
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Open Lantern Readiness Score" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")
            page.wait_for_selector("#modal-backdrop[hidden]", state="attached")

            # Test opening Horizon drawer and toggling inline Explain this score breakdown
            page.fill("#find-payer-input", "horizo")
            page.wait_for_selector("#find-payer-dropdown:not([hidden]) [data-ta-payer='horizon-bcbsnj']")
            page.click("#find-payer-dropdown [data-ta-payer='horizon-bcbsnj']")
            page.wait_for_selector("#payer-drawer-backdrop:not([hidden])")
            page.click("#drawer-explain-score-btn")
            page.wait_for_selector("#drawer-score-breakdown:not([hidden])")
            bd_text = page.locator("#drawer-score-breakdown").inner_text()
            assert "18/25 pts" in bd_text and "5/15 pts" in bd_text and "23/100" in bd_text, f"Unexpected Horizon breakdown: {bd_text}"
            page.click("#drawer-score-breakdown [data-explain-score]")
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            page.keyboard.press("Escape")
            page.wait_for_selector("#modal-backdrop[hidden]", state="attached")
            assert page.locator("#payer-drawer-backdrop").is_visible(), "Escape should close modal without closing underlying drawer"
            page.click("#drawer-close")
            page.wait_for_selector("#payer-drawer-backdrop[hidden]", state="attached")

            # Test Score column ? info button opens Scoring Rubric modal
            page.locator("#state-results-table .score-info-btn").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Open Lantern Readiness Score" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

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

            # Test View 2: Deep Audited (100) + Hub / EHR Signal filter + column sorting
            page.click("#tab-payers")
            page.wait_for_timeout(150)
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 100
            assert page.locator("#epa-matrix-tbody .score-num").count() == 100, "Expected 0-100 Score column on All Payers"
            page.click("#chip-epa-hub")
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 29, "Expected 29 Hub / EHR / Early Adopter payers"
            page.click("#chip-epa-all")
            # Verify Watchlist bar & chip on All Payers view (1 item already pinned from WA state table)
            assert page.locator("#payers-watchlist-bar").is_visible(), "Expected Watchlist bar visible on All Payers"
            assert "Watchlist (1)" in page.locator("#chip-epa-watchlist").inner_text()
            page.click("#chip-epa-watchlist")
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 1, "Expected 1 Watchlist row"
            page.click("#btn-payers-clear-mix")
            assert page.locator("#btn-epa-load-sample-mix").is_visible(), "Expected starter mix button when Watchlist empty"
            page.click("#chip-epa-all")
            page.click("#epa-matrix-table [data-sort-col='name']")
            first_sorted = page.locator("#epa-matrix-tbody tr.clickable .payer-name-cell").first.inner_text()
            assert first_sorted.startswith("A"), f"Expected alphabetical sort, got {first_sorted}"
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_02_all_payers.png"), full_page=False)

            # Test View 2B: Full CMS-0057-F Universe (477 orgs + 1,672+ plan aliases), 100-pt scorecard & Report Card drawer
            page.click("#btn-scope-universe")
            page.wait_for_timeout(180)
            assert page.locator("#universe-tbody tr.clickable").count() == 50, "Expected 50 rows on page 1"
            assert "477" in page.locator("#universe-result-count").inner_text()
            assert page.locator("#btn-export-universe-csv").is_visible(), "Expected Export Filtered CSV button"
            first_score_txt = page.locator("#universe-tbody tr.clickable .score-num").first.inner_text()
            assert int(first_score_txt.split("/")[0]) >= 75, f"Expected highest-scored org first (>=75), got {first_score_txt}"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_02b_universe.png"), full_page=False)

            # Filter universe by Verified FHIR status
            page.select_option("#universe-status-select", "verified_fhir")
            page.wait_for_timeout(100)
            vf_rows = page.locator("#universe-tbody tr.clickable").count()
            assert vf_rows >= 20, f"Expected >=20 Verified FHIR orgs, got {vf_rows}"
            page.select_option("#universe-status-select", "ALL")

            # Filter universe by Availity PA Hub (21)
            page.click("#universe-tier-filters [data-uni-tier='availity_pa']")
            assert page.locator("#universe-tbody tr.clickable").count() == 21, "Expected 21 Availity PA Hub orgs"
            page.click("#universe-tier-filters [data-uni-tier='ALL']")

            # Test plan-alias search ("Peoples Health") displays matched plan pill under UnitedHealth Group
            page.fill("#universe-search", "Peoples Health")
            page.wait_for_timeout(120)
            assert page.locator("#universe-tbody tr.clickable").count() >= 1
            assert page.locator("#universe-tbody .alias-match-pill").count() >= 1, "Expected matched plan alias pill"
            page.fill("#universe-search", "")

            # Filter by State (WY) and click Wyoming Medicaid FFS to open its 100-pt Report Card slide-over drawer
            page.select_option("#universe-state-select", "WY")
            page.wait_for_timeout(120)
            page.locator("#universe-tbody tr.clickable[data-uni-org='medicaid-ffs-wy']").click()
            page.wait_for_selector("#payer-drawer-backdrop:not([hidden])")
            assert "Wyoming Medicaid" in page.locator("#drawer-title").inner_text()
            assert page.locator("#btn-download-report-card").is_visible(), "Expected Report Card JSON download button"
            drawer_body_txt = page.locator("#drawer-body").inner_text()
            assert "/100" in drawer_body_txt and "Open Lantern 100-Point Readiness Scorecard" in drawer_body_txt
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_02c_report_card_drawer.png"), full_page=False)
            page.click("#drawer-close")
            page.wait_for_selector("#payer-drawer-backdrop[hidden]", state="attached")
            page.select_option("#universe-state-select", "ALL")

            # Test pagination Next button
            page.click("#btn-uni-next")
            assert "Page 2 of" in page.locator("#universe-pagination").inner_text()
            page.click("#btn-uni-prev")
            page.click("#btn-scope-audited")

            # Test View 3: ePA Research & Data (News & Signals + Intermediary Hubs & Delegated UM + 100-Pt Rubric + Open ePA Exports)
            page.click("#tab-research")
            page.wait_for_timeout(150)
            assert page.locator("#view-research details.disclosure-panel").count() == 4, "Expected 4 focused ePA Research drawers"
            assert page.locator("#research-signals-list .signal-card").count() == 13
            assert page.locator("#research-signals-list a[href*='epic.com/epic/post/payers-providers-and-epic-launch']").count() >= 1
            assert page.locator("#research-signals-list [data-signal-id='regence-multicare-davinci-2026']").count() == 1
            hl7_card = page.locator("#research-signals-list [data-signal-id='hl7-davinci-implementations-ref']")
            assert hl7_card.count() == 1 and "Not Used in Data" in hl7_card.inner_text() and "Login Required" in hl7_card.inner_text()
            page.click("#news-category-filters [data-news-cat='payer']")
            assert page.locator("#research-signals-list .signal-card").count() == 6
            page.click("#news-category-filters [data-news-cat='ALL']")
            assert page.locator("#research-hubs-landscape .hub-partner-card").count() == 9, "Expected 9 clearinghouse & hub cards in Research"
            assert page.locator("#research-um-grid .um-vendor-card").count() >= 4, "Expected clickable Delegated UM vendor cards"
            research_txt = page.locator("#view-research").inner_text()
            assert "Waystar" in research_txt and "BCBSA Interoperability Hub" in research_txt and "Experian Health" in research_txt
            assert "Miami-Dade" not in research_txt and "Hendry" not in research_txt, "Florida county audit should be removed"
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            page.locator("#research-hubs-um-drawer").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03_research.png"), full_page=False)

            page.locator("#research-methodology-drawer summary").click()
            assert page.locator("#scorecard-rubric-tbody tr").count() == 5, "Expected 4 criteria + total row"
            assert page.locator("#methodology-pipeline .pipeline-step-card").count() == 5, "Expected 5 automated search pipeline steps"
            assert page.locator("#methodology-pipeline a[href*='confluence.hl7.org/pages/viewpage.action?pageId=161057767']").count() == 1
            meth_txt = page.locator("#methodology-pipeline").inner_text()
            assert "not used" in meth_txt.lower() and "requires a login" in meth_txt.lower()
            page.locator("#methodology-pipeline").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03c_methodology_pipeline.png"), full_page=False)
            page.locator("#research-exports-drawer summary").click()
            assert "epa_readiness_100_payers.csv" in page.locator("#exports-tbody").inner_text()

            # Verify About modal in footer opens with Author, Source Code, License, Built With, References & Prompt
            page.locator("#footer-about-btn").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Open Lantern for Payers" in page.locator("#modal-title").inner_text()
            about_txt = page.locator("#modal-body").inner_text()
            for expected in ("Author", "Source Code", "License", "Built With", "References", "Google Antigravity"):
                assert expected in about_txt, f"Missing {expected} in About modal"
            page.locator("#about-prompt-details summary").click()
            assert page.locator("#about-rebuild-prompt").is_visible()
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03b_about_modal.png"), full_page=False)
            page.click("#modal-close")

            # Verify Correct the Record is in footer and opens accountless form modal
            page.locator("#footer-correct-link").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Correct the Record" in page.locator("#modal-title").inner_text()
            assert page.locator("#ctr-form").is_visible(), "Expected accountless Correct the Record form"
            assert page.locator("#ctr-submit-btn").is_visible() and page.locator("#ctr-github-fallback").is_visible()
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03d_correct_record_modal.png"), full_page=False)
            page.click("#modal-close")

            # Verify Changes Over Time tab (Desktop 1440x900)
            page.click("#header-snapshot-label")
            page.wait_for_selector("#view-changes:not([hidden])")
            page.wait_for_selector("#changes-svg-chart svg")
            assert page.locator("#changes-range-toggle .seg-btn").count() == 5, "Expected 5 range buttons (7d, 14d, 21d, 28d, All time)"
            for rid in ("#btn-range-7", "#btn-range-14", "#btn-range-21", "#btn-range-28", "#btn-range-all"):
                assert page.locator(rid).is_visible(), f"Expected range button {rid}"
            assert page.locator("#changes-range-caption").inner_text().strip() != ""
            assert page.locator("#changes-summary").inner_text().strip() != ""
            assert page.locator("#changes-kpi-strip .changes-kpi-card").count() == 4, "Expected 4 Changes KPI cards"
            assert page.locator("#changes-tbody tr").count() >= 1, "Expected change rows in selected range diff"
            # Switch trend chart modes
            page.click("#seg-trend-readiness")
            page.wait_for_timeout(80)
            page.click("#seg-trend-hubs")
            page.wait_for_timeout(80)
            page.click("#seg-trend-plannet")
            page.wait_for_timeout(80)
            # Test Hide unstable endpoints toggle
            total_before_mute = page.locator("#changes-tbody tr").count()
            page.check("#changes-hide-flapping")
            page.wait_for_timeout(80)
            assert page.locator("#changes-tbody tr").count() <= total_before_mute
            page.uncheck("#changes-hide-flapping")
            # Test 28d and All time range buttons (shows cohort expansion note for 40 -> 100)
            page.click("#btn-range-28")
            page.wait_for_timeout(80)
            page.click("#btn-range-all")
            page.wait_for_timeout(100)
            assert page.locator("#changes-context-banner").is_visible(), "Expected cohort/backfill context note"
            assert "common payers" in page.locator("#changes-context-banner").inner_text()
            # Open a payer row from Changes to verify Dossier Recent Run History strip
            page.click("#btn-range-7")
            page.wait_for_timeout(80)
            page.locator("#changes-tbody tr.clickable").first.click()
            page.wait_for_selector("#payer-drawer-backdrop:not([hidden])")
            page.wait_for_selector("#drawer-run-history-slot .dossier-history-box")
            assert page.locator("#drawer-run-history-slot .dossier-run-chip").count() >= 2
            page.click("#drawer-close")
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03e_changes_view.png"), full_page=False)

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
            # Check Intermediary Hubs tab on mobile
            mpage.click("#seg-chart-hubs")
            mpage.wait_for_timeout(120)
            sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
            assert sw <= iw, f"Mobile 390x844 overflow on Intermediary Hubs tab: {sw} > {iw}"
            mpage.click("#seg-chart-epa")

            for tab_id in ("#tab-readiness", "#tab-payers", "#tab-changes", "#tab-research"):
                mpage.click(tab_id)
                mpage.wait_for_timeout(200)
                sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
                assert sw <= iw, f"Mobile 390x844 overflow on {tab_id}: scrollWidth={sw} > innerWidth={iw}"

            # Check Full Universe tab on mobile
            mpage.click("#tab-payers")
            mpage.click("#btn-scope-universe")
            mpage.wait_for_timeout(150)
            sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
            assert sw <= iw, f"Mobile 390x844 overflow on Full Universe tab: {sw} > {iw}"

            mpage.click("#tab-readiness")
            mpage.wait_for_timeout(220)
            mpage.locator("#find-my-payer").scroll_into_view_if_needed()
            mpage.fill("#find-payer-input", "horizo")
            mpage.wait_for_selector("#find-payer-dropdown:not([hidden]) [data-ta-payer='horizon-bcbsnj']")
            mta_metrics = mpage.evaluate("""() => {
                const dd = document.querySelector('#find-payer-dropdown');
                const ddRect = dd.getBoundingClientRect();
                const nameRect = dd.querySelector('.typeahead-name').getBoundingClientRect();
                const badges = Array.from(dd.querySelectorAll('.typeahead-right .badge, .typeahead-right .wf-badge'));
                const maxBadgeRight = Math.max(...badges.map((b) => b.getBoundingClientRect().right));
                return {
                    scrollW: dd.scrollWidth,
                    clientW: dd.clientWidth,
                    nameWidth: nameRect.width,
                    badgeClipped: maxBadgeRight > ddRect.right + 1,
                    pageOverflow: document.documentElement.scrollWidth > window.innerWidth,
                };
            }""")
            assert mta_metrics["scrollW"] <= mta_metrics["clientW"], f"Mobile typeahead horizontal overflow: {mta_metrics}"
            assert mta_metrics["nameWidth"] >= 220, f"Mobile typeahead payer name crushed: {mta_metrics}"
            assert not mta_metrics["badgeClipped"], f"Mobile typeahead badge clipped: {mta_metrics}"
            assert not mta_metrics["pageOverflow"], f"Mobile page overflow with open typeahead: {mta_metrics}"
            mpage.press("#find-payer-input", "Escape")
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
    print("[ui-verify] PASS — Intermediary Hubs tab, Full 476-org CMS-0057-F Universe, Horizon live hub card, NJ default map, Desktop 1440x900 & Mobile 390x844 verified with zero errors and zero overflow.")


if __name__ == "__main__":
    run_ui_verification()
