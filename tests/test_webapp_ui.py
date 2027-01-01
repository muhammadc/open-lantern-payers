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

            # Assert 3-tab sticky header, Lantern SVG mark, ONC Lantern links, light default #FAFAFA
            assert page.locator(".nav-tab[data-view]").count() == 3, "Expected simplified 3-tab navigation"
            # Static /changes/ link is present in the nav but hidden unless the build gate is open
            assert page.locator("a#tab-changes.nav-tab").count() == 1, "Expected gated Changes nav link"
            assert page.locator(".brand-lantern svg").count() == 1, "Expected Open Lantern SVG mark"
            assert page.locator("a[href*='lantern.healthit.gov']").count() >= 2, "Expected ONC Lantern attribution links"
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "light"
            bg_light = page.evaluate("getComputedStyle(document.body).backgroundColor")
            assert bg_light == "rgb(250, 250, 250)", f"Expected #FAFAFA light canvas, got {bg_light}"

            # Assert 4-metric Hero KPI strip including distinct Hub / EHR / Early Adopter KPI
            import json
            ds_json = json.loads((WEB_DIR / "data" / "dataset.json").read_text(encoding="utf-8"))
            rf_json = json.loads((WEB_DIR / "research-feed.json").read_text(encoding="utf-8"))
            sig_map = rf_json.get("announcedPriorAuthSignals", {})
            expected_hub_count = 0
            for payer in ds_json.get("payers", []):
                tier = (payer.get("epa_depth") or {}).get("disclosure_tier")
                sig = sig_map.get(payer["payer_id"])
                if not sig:
                    hubs = payer.get("intermediary_hubs") or []
                    av = next((h for h in hubs if h.get("hub_id") == "availity"), None)
                    ox = next((h for h in hubs if h.get("hub_id") == "onyx-safhir"), None)
                    if (av and av.get("prior_auth")) or (ox and ox.get("prior_auth")):
                        sig = {"channel": "intermediary_hub"}
                    elif payer.get("live_ehr_signal"):
                        sig = {"channel": "live_ehr"}
                    elif payer.get("cms_early_adopter"):
                        sig = {"channel": "cms_early_adopter"}
                if tier not in ("fhir_documented", "preview_documented") and sig and sig.get("channel") != "payer_bulletin":
                    expected_hub_count += 1
            expected_total = ds_json["headline"]["total_payers_audited"]
            expected_hub_kpi = f"{expected_hub_count}/{expected_total}"
            kpi_count = page.locator("#hero-kpi-strip .kpi-card-btn").count()
            assert kpi_count == 4, f"Expected 4 clickable hero KPI cards, got {kpi_count}"
            hub_kpi = page.locator("#hero-kpi-strip [data-kpi-id='hub-announced'] .kpi-value").inner_text()
            assert hub_kpi == expected_hub_kpi, f"Expected {expected_hub_kpi} Hub / EHR / Early Adopter KPI, got {hub_kpi}"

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
            assert all(
                (("day until" in t or "days until" in t or "In effect (" in t) and "h " not in t and "m " not in t)
                for t in clocks_text
            ), f"Expected clean day-granularity compliance clocks: {clocks_text}"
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
            expected_fhir_docs = sum(
                1 for payer in ds_json.get("payers", []) if (payer.get("epa_depth") or {}).get("disclosure_tier") == "fhir_documented"
            )
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == expected_fhir_docs, (
                f"Expected {expected_fhir_docs} filtered FHIR ePA Docs payers"
            )
            page.click("#tab-readiness")
            page.wait_for_timeout(100)
            expected_undisclosed = int(
                page.locator("#hero-kpi-strip [data-kpi-id='undisclosed'] .kpi-value")
                .inner_text()
                .split("/")[0]
                .replace(",", "")
                .strip()
            )
            page.click("#hero-kpi-strip [data-kpi-id='undisclosed']")
            page.wait_for_timeout(120)
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == expected_undisclosed, (
                f"Expected {expected_undisclosed} filtered Undisclosed payers"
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
            assert page.locator("#blind-spots-drawer").count() == 0, "Expected duplicate #blind-spots-drawer removed from View 1"
            assert page.locator("#viz-research-link").is_visible(), "Expected compact #viz-research-link below chart card"
            page.click("#viz-research-link")
            page.wait_for_selector("#view-research:not([hidden])")
            page.click("#tab-readiness")
            page.wait_for_selector("#view-readiness:not([hidden])")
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

            # Assert 51 interactive US geographic choropleth states (non-geometric Albers USA SVG paths)
            map_check = page.evaluate(
                """() => {
                    const svg = document.querySelector('#us-geo-map svg.us-geo-svg');
                    const states = Array.from(document.querySelectorAll('#us-geo-map .us-state-group[data-state]'));
                    const paths = Array.from(document.querySelectorAll('#us-geo-map .us-state-shape'));
                    const cleanLabels = states.every(s => /^[A-Z]{2}$/.test(s.dataset.state || ''));
                    const distinctShapes = new Set(paths.map(p => (p.getAttribute('d') || '').length)).size;
                    return {
                        hasSvg: Boolean(svg),
                        stateCount: states.length,
                        pathCount: paths.length,
                        cleanLabels,
                        nonGeometric: distinctShapes > 30,
                    };
                }"""
            )
            assert map_check == {
                "hasSvg": True,
                "stateCount": 51,
                "pathCount": 51,
                "cleanLabels": True,
                "nonGeometric": True,
            }, f"Bad US geographic map: {map_check}"

            # Assert 50/50 split: map on left half, payer list on right half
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
            top_before = page.evaluate("document.querySelector('#us-geo-map').offsetTop")
            page.hover("#us-geo-map [data-state='OH']")
            top_oh = page.evaluate("document.querySelector('#us-geo-map').offsetTop")
            page.hover("#us-geo-map [data-state='DC']")
            top_dc = page.evaluate("document.querySelector('#us-geo-map').offsetTop")
            assert top_before == top_oh == top_dc, f"Map bounced on hover: {top_before}, {top_oh}, {top_dc}"
            assert page.locator("#us-geo-map [data-state='NJ'].selected").count() == 1, "Expected NJ selected by default"
            assert page.locator("#find-state-select").input_value() == "NJ", "Expected state dropdown set to NJ"
            nj_text = page.locator("#state-results-wrap").inner_text()
            assert "Horizon Blue Cross Blue Shield of New Jersey" in nj_text and "9 Payers in New Jersey (NJ)" in nj_text
            assert page.locator("#state-results-tbody .score-num").count() == 9, "Expected Score column on Market Lookup state table"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01d_default_nj.png"), full_page=False)

            # Clicking Horizon BCBS NJ opens centered editorial dossier with Availity PA, compact UM pill, and regulated lives
            page.locator("#state-results-tbody tr.clickable[data-payer-row='horizon-bcbsnj']").click()
            page.wait_for_selector("#view-dossier:not([hidden])")
            assert "Horizon Blue Cross Blue Shield of New Jersey" in page.locator(".dossier-title").inner_text()
            assert "/payer/horizon-bcbsnj/" in page.url
            assert page.locator(".dossier-verdict-card").is_visible(), "Expected verdict card in editorial dossier"
            assert page.locator(".dossier-wf-box").count() == 4, "Expected 4 Da Vinci workflow boxes"
            horizon_rec = next(p for p in ds_json["payers"] if p["payer_id"] == "horizon-bcbsnj")
            horizon_tier = (horizon_rec.get("epa_depth") or {}).get("disclosure_tier")
            expected_horizon_pill = (
                "Public Developer Portal"
                if horizon_tier == "fhir_documented"
                else "Portal Preview"
                if horizon_tier == "preview_documented"
                else "No Public Portal Specs"
            )
            assert page.locator(".dossier-source-pill").inner_text().strip() == expected_horizon_pill
            assert page.locator(".dossier-two-col .dossier-detail-card").count() == 2
            dossier_txt = page.locator("#dossier-shell").inner_text()
            assert "Availity PA" in dossier_txt and "879,632" in dossier_txt and "/ 100" in dossier_txt
            assert "EHR & CMS Signals" in dossier_txt and "EHR Rollouts" not in dossier_txt
            assert "EviCore +1" in dossier_txt and "EviCore, TurningPoint — specialty PA" in dossier_txt
            assert "Correct This Payer" in dossier_txt
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01e_horizon_dossier.png"), full_page=False)
            page.click("#dossier-back-btn")
            page.wait_for_selector("#view-dossier[hidden]", state="attached")

            # Assert Supplemental Research preview section renders 3 featured cards
            page.locator("#market-signals-preview").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            assert page.locator("#landing-signals-grid .signal-card").count() == 3
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_01f_signals_preview.png"), full_page=False)

            # Test clicking another state on the geographic map (WA) loads FULL table of all WA payers on the right half
            page.locator("#find-my-payer").scroll_into_view_if_needed()
            page.click("#us-geo-map [data-state='WA']")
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

            # Test opening Horizon dossier and toggling inline How is this scored? rubric breakdown
            page.fill("#find-payer-input", "horizo")
            page.wait_for_selector("#find-payer-dropdown:not([hidden]) [data-ta-payer='horizon-bcbsnj']")
            page.click("#find-payer-dropdown [data-ta-payer='horizon-bcbsnj']")
            page.wait_for_selector("#view-dossier:not([hidden])")
            page.click("#dossier-score-toggle")
            page.wait_for_selector("#dossier-score-breakdown:not([hidden])")
            bd_text = page.locator("#dossier-score-breakdown").inner_text()
            assert (
                f"{horizon_rec['score_hub_ehr']}/25 pts" in bd_text
                and f"{horizon_rec['score_dev_portal']}/15 pts" in bd_text
                and f"{horizon_rec['open_lantern_score']}/100" in bd_text
            ), f"Unexpected Horizon breakdown: {bd_text}"
            page.click("#dossier-score-breakdown [data-explain-score]")
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            page.keyboard.press("Escape")
            page.wait_for_selector("#modal-backdrop[hidden]", state="attached")
            assert page.locator("#view-dossier").is_visible(), "Escape should close modal without closing underlying dossier"
            page.click("#dossier-back-btn")
            page.wait_for_selector("#view-dossier[hidden]", state="attached")

            # Test Score column ? info button opens Scoring Rubric modal
            page.locator("#state-results-table .score-info-btn").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Open Lantern Readiness Score" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")

            # Test sortable columns on state-level table (Health Plan name, Portal ePA, Score)
            page.click("#state-results-table [data-state-sort-col='name']")
            page.wait_for_timeout(80)
            names_asc = [t.strip() for t in page.locator("#state-results-tbody .payer-name-cell").all_inner_texts()]
            assert names_asc == sorted(names_asc, key=lambda s: s.lower()), f"State table name asc sort failed: {names_asc}"
            page.click("#state-results-table [data-state-sort-col='name']")
            page.wait_for_timeout(80)
            names_desc = [t.strip() for t in page.locator("#state-results-tbody .payer-name-cell").all_inner_texts()]
            assert names_desc == sorted(names_desc, key=lambda s: s.lower(), reverse=True), f"State table name desc sort failed: {names_desc}"

            page.click("#state-results-table [data-state-sort-col='score']")
            page.wait_for_timeout(80)
            scores_desc = [int(t.split("/")[0].strip()) for t in page.locator("#state-results-tbody .score-num").all_inner_texts()]
            assert scores_desc == sorted(scores_desc, reverse=True), f"State table score desc sort failed: {scores_desc}"
            page.click("#state-results-table [data-state-sort-col='score']")
            page.wait_for_timeout(80)
            scores_asc = [int(t.split("/")[0].strip()) for t in page.locator("#state-results-tbody .score-num").all_inner_texts()]
            assert scores_asc == sorted(scores_asc), f"State table score asc sort failed: {scores_asc}"

            page.click("#state-results-table [data-state-sort-col='epa']")
            page.wait_for_timeout(80)
            assert page.locator("#state-results-table [data-state-sort-col='epa']").evaluate("el => el.classList.contains('is-sorted')")

            # Test typeahead search opens editorial dossier on Enter
            page.fill("#find-payer-input", "Premera")
            page.wait_for_selector("#find-payer-dropdown:not([hidden]) [data-ta-payer]")
            page.press("#find-payer-input", "Enter")
            page.wait_for_selector("#view-dossier:not([hidden])")
            assert "Premera Blue Cross" in page.locator(".dossier-title").inner_text()
            page.click("#dossier-back-btn")
            page.wait_for_selector("#view-dossier[hidden]", state="attached")

            # Test tracking a payer from the state table auto-opens My Practice Payer Mix drawer + reveals CSV export
            page.locator("#state-results-tbody [data-track-payer]").first.click()
            page.wait_for_timeout(120)
            assert page.locator("#watchlist-drawer").evaluate("el => el.open") is True
            assert page.locator("#my-payer-mix-body tbody tr").count() >= 1
            assert page.locator("#btn-export-mix").is_visible()

            # Test View 2: Deep Audited (116) + Hub / EHR Signal filter + column sorting
            page.click("#tab-payers")
            page.wait_for_timeout(150)
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == 116
            assert page.locator("#epa-matrix-tbody .score-num").count() == 116, "Expected 0-100 Score column on All Payers"
            announced_map = rf_json.get("announcedPriorAuthSignals", {})
            expected_hub_announced = sum(
                1
                for payer in ds_json.get("payers", [])
                if (payer.get("epa_depth") or {}).get("disclosure_tier") not in ("fhir_documented", "preview_documented")
                and (
                    (payer["payer_id"] in announced_map and announced_map[payer["payer_id"]].get("channel") != "payer_bulletin")
                    or any(h.get("hub_id") in ("availity", "onyx-safhir") and h.get("prior_auth") for h in (payer.get("intermediary_hubs") or []))
                    or payer.get("live_ehr_signal")
                    or payer.get("cms_early_adopter")
                )
            )
            page.click("#chip-epa-hub")
            assert page.locator("#epa-matrix-tbody tr.clickable").count() == expected_hub_announced >= 15, (
                f"Expected {expected_hub_announced} Hub / EHR / Early Adopter payers"
            )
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

            # Test View 2B: Full CMS-0057-F Universe, 100-pt scorecard & Report Card drawer
            expected_uni_total = str(ds_json["universe_summary"]["summary"]["total_parent_orgs"])
            page.click("#btn-scope-universe")
            page.wait_for_timeout(180)
            assert page.locator("#universe-tbody tr.clickable").count() == 50, "Expected 50 rows on page 1"
            assert expected_uni_total in page.locator("#universe-result-count").inner_text()
            assert page.locator("#btn-export-universe-csv").is_visible(), "Expected Export Filtered CSV button"
            first_score_txt = page.locator("#universe-tbody tr.clickable .score-num").first.inner_text()
            assert int(first_score_txt.split("/")[0]) >= 70, f"Expected highest-scored org first (>=70), got {first_score_txt}"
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

            # Filter by State (WY) and click Wyoming Medicaid FFS to open its Registry-Only editorial dossier
            page.select_option("#universe-state-select", "WY")
            page.wait_for_timeout(120)
            page.locator("#universe-tbody tr.clickable[data-uni-org='medicaid-ffs-wy']").click()
            page.wait_for_selector("#view-dossier:not([hidden])")
            assert "Wyoming" in page.locator(".dossier-title").inner_text()
            assert page.locator("#btn-download-report-card").is_visible(), "Expected Report Card JSON download button"
            reg_txt = page.locator("#dossier-shell").inner_text()
            assert "Registry Record (Not Deep-Audited)" in reg_txt
            assert "Correct This Payer" in reg_txt
            assert page.locator(".dossier-wf-box").count() == 0, "Registry-only dossier should not render empty workflow grid"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_02c_registry_dossier.png"), full_page=False)
            page.click("#dossier-back-btn")
            page.wait_for_selector("#view-dossier[hidden]", state="attached")
            page.select_option("#universe-state-select", "ALL")

            # Test pagination Next button
            page.click("#btn-uni-next")
            assert "Page 2 of" in page.locator("#universe-pagination").inner_text()
            page.click("#btn-uni-prev")
            page.click("#btn-scope-audited")

            # Test View 3: ePA Research & Data (KPI strip + News & Signals + Intermediary Hubs table & Delegated UM + 100-Pt Rubric + Open ePA Exports & MCP)
            page.click("#tab-research")
            page.wait_for_timeout(150)
            assert page.locator("#research-kpi-strip .research-kpi-card").count() == 4, "Expected 4 Research KPI cards"
            rkpi_txt = page.locator("#research-kpi-strip").inner_text()
            assert (
                f"{expected_fhir_docs} of 116" in rkpi_txt
                and "2 of 116" in rkpi_txt
                and "2 of 11" in rkpi_txt
                and "10%" in rkpi_txt
            ), f"Unexpected Research KPI strip: {rkpi_txt}"
            assert page.locator("#view-research details.disclosure-panel").count() == 4, "Expected 4 focused ePA Research drawers"
            assert page.locator("#research-news-drawer").evaluate("el => el.open") is True, "Expected #research-news-drawer open on load"
            assert page.locator("#research-hubs-um-drawer").evaluate("el => el.open") is False, "Expected #research-hubs-um-drawer collapsed on load"
            total_signals = len(rf_json.get("articles", []))
            assert page.locator("#research-signals-list .signal-card").count() == 6, "Expected 6 initial signal cards in ALL"
            assert f"Showing 6 of {total_signals}" in page.locator("#news-result-count").inner_text()
            assert page.locator("#btn-toggle-all-signals").is_visible(), "Expected Show all sources toggle button"

            # Verify #news-search-input filters without truncation and hides progressive-disclosure toggle
            page.fill("#news-search-input", "JAMA")
            page.wait_for_timeout(100)
            assert page.locator("#research-signals-list #signal-jama-meps-pa-denials-dec-2026").count() == 1, "Expected JAMA signal card when searching 'JAMA'"
            assert page.locator("#research-signals-toggle-wrap").is_hidden(), "Expected progressive toggle hidden while searching"
            page.fill("#news-search-input", "")
            page.wait_for_timeout(100)
            assert page.locator("#research-signals-list .signal-card").count() == 6, "Expected 6 cards after clearing search"

            # Verify #research/<signal-id> deep-link routing expands drawer + signals and highlights target card
            page.evaluate("window.location.hash = '#research/cms-npd-preview-dec-2026'")
            page.wait_for_timeout(150)
            assert page.locator("#view-research").is_visible()
            assert page.locator("#research-news-drawer").evaluate("el => el.open") is True
            assert page.locator("#research-signals-list .signal-card").count() == total_signals, f"Expected all {total_signals} signal cards after deep-link expansion"
            assert page.locator("#signal-cms-npd-preview-dec-2026.signal-card-highlight").count() == 1, "Expected highlighted target signal card"
            assert page.locator("#signal-cms-npd-preview-dec-2026 [data-copy-signal='cms-npd-preview-dec-2026']").is_visible(), "Expected Copy link button on signal card"
            assert f"Showing {total_signals} of {total_signals}" in page.locator("#news-result-count").inner_text()
            assert page.locator("#research-signals-list a[href*='epic.com/epic/post/payers-providers-and-epic-launch']").count() >= 1
            assert page.locator("#research-signals-list [data-signal-id='regence-multicare-davinci-2026']").count() == 1
            hl7_card = page.locator("#research-signals-list [data-signal-id='hl7-davinci-implementations-ref']")
            assert hl7_card.count() == 1 and "Not Used in Data" in hl7_card.inner_text() and "Login Required" in hl7_card.inner_text()
            cms_npd_card = page.locator("#research-signals-list [data-signal-id='cms-npd-preview-dec-2026']")
            assert cms_npd_card.count() == 1
            cms_npd_txt = cms_npd_card.inner_text()
            assert "In Progress" in cms_npd_txt and "Not Used in Scoring" in cms_npd_txt and "Login Required" not in cms_npd_txt
            assert "(NPD)" in cms_npd_txt and "{payerId}/{lob}" in cms_npd_txt
            page.click("#news-category-filters [data-news-cat='payer']")
            assert page.locator("#research-signals-list .signal-card").count() == 6
            page.click("#news-category-filters [data-news-cat='ALL']")
            page.locator("#research-hubs-um-drawer summary").click()
            page.wait_for_timeout(100)
            assert page.locator("#research-hubs-um-drawer").evaluate("el => el.open") is True, "Expected #research-hubs-um-drawer to open on click"
            assert page.locator("#partner-hubs-table tbody tr[data-partner-hub]").count() == 9, "Expected 9 partner-gated hub rows in #partner-hubs-table"
            assert page.locator("#research-um-grid .um-vendor-card").count() >= 4, "Expected clickable Delegated UM vendor cards"
            research_txt = page.locator("#view-research").inner_text()
            assert "Waystar" in research_txt and "BCBSA Interoperability Hub" in research_txt and "Experian Health" in research_txt
            assert "Miami-Dade" not in research_txt and "Hendry" not in research_txt, "Florida county audit should be removed"
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            page.locator("#research-hubs-um-drawer").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03_research.png"), full_page=False)

            page.locator("#research-methodology-drawer > summary").click()
            assert page.locator("#rubric-weight-bar .rubric-bar-seg").count() == 4, "Expected 4-segment visual 45/25/15/15 rubric weight bar"
            assert page.locator("#scorecard-rubric-tbody tr").count() == 5, "Expected 4 criteria + total row"
            rubric_txt = page.locator("#scorecard-rubric-tbody").inner_text()
            assert "45 pts" in rubric_txt and "25 pts" in rubric_txt and "15 pts" in rubric_txt and "unscored telemetry" in rubric_txt.lower()
            assert page.locator("#methodology-pipeline .pipeline-step-card").count() == 5, "Expected 5 automated search pipeline steps"
            assert page.locator("#methodology-pipeline a[href*='confluence.hl7.org/pages/viewpage.action?pageId=161057767']").count() == 1
            assert page.locator("#methodology-pipeline a[href*='directory.cms.gov/downloads']").count() == 1
            meth_txt = page.locator("#methodology-pipeline").inner_text()
            assert "not used" in meth_txt.lower() and "requires a login" in meth_txt.lower()
            assert "OpenLanternForPayers/0.1" in meth_txt and "DNS failures" in meth_txt
            assert page.locator("#provenance-sub-drawer").evaluate("el => el.open") is False, "Expected #provenance-sub-drawer closed by default"
            prov_expected = len(ds_json.get("provenance_manifest", []))
            assert page.locator("#prov-row-count").inner_text().strip() == str(prov_expected)
            page.locator("#provenance-sub-drawer summary").click()
            assert page.locator("#provenance-sub-drawer").evaluate("el => el.open") is True
            assert page.locator("#provenance-tbody tr").count() == prov_expected
            page.locator("#methodology-pipeline").scroll_into_view_if_needed()
            page.wait_for_timeout(120)
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_03c_methodology_pipeline.png"), full_page=False)
            page.locator("#research-exports-drawer summary").click()
            assert "epa_readiness_116_payers.csv" in page.locator("#exports-tbody").inner_text()
            assert page.locator("#exports-quick-query #code-quick-query").is_visible(), "Expected DuckDB/polars quick-query snippet"
            assert page.locator("#mcp-access [data-mcp-tab]").count() == 6, "Expected 6 MCP client tabs intact"
            page.click("#mcp-tab-openai")
            assert page.locator("#mcp-panel-openai").is_visible() and page.locator("#mcp-panel-claude").is_hidden()
            page.click("#mcp-tab-claude")
            assert page.locator("#mcp-panel-claude").is_visible()
            assert page.locator("#mcp-access [data-copy-target='mcp-endpoint-url']").is_visible()
            # Verify Research bottom Correct the Record callout opens the modal
            page.locator("#research-correct-link").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Correct the Record" in page.locator("#modal-title").inner_text()
            page.click("#modal-close")
            page.wait_for_selector("#modal-backdrop[hidden]", state="attached")

            # Verify About modal in footer opens with Author, Contact Us, Source Code, License, Built With, References & Prompt
            page.locator("#footer-about-btn").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            assert "Open Lantern for Payers" in page.locator("#modal-title").inner_text()
            about_txt = page.locator("#modal-body").inner_text()
            for expected in ("Author", "Contact Us", "info@payerlantern.org", "Source Code", "License", "Built With", "References", "Google Antigravity"):
                assert expected in about_txt, f"Missing {expected} in About modal"
            assert page.locator('#modal-body a[href="mailto:info@payerlantern.org"]').is_visible()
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
            # Verify all 6 dossier polish fixes on Desktop in Light & Dark modes
            # 1) BCBSRI: alias dedup, Public Developer Portal pill, EHR & CMS Signals, Correct This Payer
            page.goto(f"{base_url}/?payer=bcbs-rhode-island", wait_until="networkidle")
            page.wait_for_selector("#view-dossier:not([hidden])")
            assert page.locator(".dossier-source-pill").inner_text().strip() == "Public Developer Portal"
            bcbsri_aliases = page.locator(".dossier-aliases-line").inner_text()
            assert "Blue Cross RI" in bcbsri_aliases and "BCBSRI" not in bcbsri_aliases, f"Expected BCBSRI alias deduped: {bcbsri_aliases}"
            assert "EHR & CMS Signals" in page.locator("#dossier-shell").inner_text()
            assert "Correct This Payer" in page.locator(".dossier-correct-link").inner_text()
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_05_dossier_bcbsri_light.png"), full_page=False)
            page.click("#btn-theme-toggle")
            page.wait_for_timeout(140)
            assert page.evaluate("document.documentElement.getAttribute('data-theme')") == "dark"
            page.screenshot(path=str(SCREENSHOT_DIR / "desktop_05b_dossier_bcbsri_dark.png"), full_page=False)
            page.click("#btn-theme-toggle")
            page.wait_for_timeout(120)

            # 2) Elevance Health: compact UM pill (Carelon MBM +1) + full vendors in subtext + tier-matched source pill
            elevance_rec = next(p for p in ds_json["payers"] if p["payer_id"] == "elevance-anthem")
            elevance_tier = (elevance_rec.get("epa_depth") or {}).get("disclosure_tier")
            expected_elevance_pill = (
                "Public Developer Portal"
                if elevance_tier == "fhir_documented"
                else "Portal Preview"
                if elevance_tier == "preview_documented"
                else "No Public Portal Specs"
            )
            page.goto(f"{base_url}/?payer=elevance-anthem", wait_until="networkidle")
            page.wait_for_selector("#view-dossier:not([hidden])")
            assert page.locator(".dossier-source-pill").inner_text().strip() == expected_elevance_pill
            um_pill_txt = page.locator(".dossier-pill-compact").inner_text().strip()
            assert um_pill_txt == "Carelon MBM +1", f"Expected compact UM pill 'Carelon MBM +1', got {um_pill_txt!r}"
            assert "Carelon MBM, Carelon Post-Acute — specialty PA" in page.locator("#dossier-shell").inner_text()
            assert not page.evaluate("document.documentElement.scrollWidth > window.innerWidth")

            # 3) CareSource: multi-program punctuation ('Medicaid MCO, Medicare Advantage & FFM QHP')
            page.goto(f"{base_url}/?payer=caresource", wait_until="networkidle")
            page.wait_for_selector("#view-dossier:not([hidden])")
            cs_sub = page.locator(".dossier-subtitle").inner_text()
            assert "Medicaid MCO, Medicare Advantage & FFM QHP" in cs_sub, f"Expected comma + final ampersand in subtitle: {cs_sub}"
            assert "& FFM QHP" in cs_sub and cs_sub.count(" & ") == 1, f"Unexpected multiple ampersands: {cs_sub}"

            # 4) Sharp Health Plan: Portal Preview source pill
            page.goto(f"{base_url}/?payer=sharp-health-plan", wait_until="networkidle")
            page.wait_for_selector("#view-dossier:not([hidden])")
            assert page.locator(".dossier-source-pill").inner_text().strip() == "Portal Preview"

            # 5) Devoted Health: Unified on FHIR positive UM pill & direct 4/4 open-spec verdict without false hub/carve-out warnings
            page.goto(f"{base_url}/?payer=devoted-health", wait_until="networkidle")
            page.wait_for_selector("#view-dossier:not([hidden])")
            devoted_verdict = page.locator(".dossier-verdict-copy").inner_text().strip()
            assert "delegated medical UM unified on FHIR" in devoted_verdict, f"Unexpected Devoted verdict: {devoted_verdict!r}"
            assert "carve-outs still apply" not in devoted_verdict, f"False carve-out warning in Devoted verdict: {devoted_verdict!r}"
            assert "intermediary hub listing" not in devoted_verdict, f"False hub defect in Devoted verdict: {devoted_verdict!r}"
            devoted_shell = page.locator("#dossier-shell").inner_text()
            assert "specialty PA may bypass payer FHIR API" not in devoted_shell
            assert page.locator(".dossier-pill.tone-ok", has_text="Unified on FHIR").count() == 1

            # 6) Community Health Group CA: secondary_spec_domain without auth_gated_gateway stays Published / open-spec
            page.goto(f"{base_url}/?payer=community-health-group-ca", wait_until="networkidle")
            page.wait_for_selector("#view-dossier:not([hidden])")
            chg_verdict = page.locator(".dossier-verdict-copy").inner_text().strip()
            assert "Open FHIR ePA specs are published for all 4 Da Vinci workflows on api-chgsd-prd.safhir.io" in chg_verdict
            assert "auth-gated gateway" not in chg_verdict
            assert page.locator(".dossier-source-pill").inner_text().strip() == "API Portal (api-chgsd-prd.safhir.io)"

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

            for tab_id in ("#tab-readiness", "#tab-payers", "#tab-research"):
                mpage.click(tab_id)
                mpage.wait_for_timeout(150)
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
            assert mpage.locator("#us-geo-map svg.us-geo-svg").is_visible(), "Expected geographic US SVG map visible on mobile"
            assert mpage.locator("#us-mobile-compact-strip").is_visible(), "Expected compact East Coast quick-tap strip visible on mobile"
            mpage.click("#us-mobile-compact-strip [data-compact-state='DC']")
            mpage.wait_for_timeout(100)
            assert mpage.locator("#find-state-select").input_value() == "DC", "Expected compact pill tap to select DC"
            mpage.click("#us-mobile-compact-strip [data-compact-state='NJ']")
            mpage.wait_for_timeout(100)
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

            # Verify Mobile 390x844 Dossier in Light & Dark modes (zero overflow, compact UM pill)
            mpage.goto(f"{base_url}/?payer=elevance-anthem", wait_until="networkidle")
            mpage.wait_for_selector("#view-dossier:not([hidden])")
            sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
            assert sw <= iw, f"Mobile 390x844 overflow on Elevance dossier (light): {sw} > {iw}"
            mpage.screenshot(path=str(SCREENSHOT_DIR / "mobile_390x844_dossier_light.png"), full_page=False)
            mpage.click("#btn-theme-toggle")
            mpage.wait_for_timeout(120)
            sw, iw = mpage.evaluate("[document.documentElement.scrollWidth, window.innerWidth]")
            assert sw <= iw, f"Mobile 390x844 overflow on Elevance dossier (dark): {sw} > {iw}"
            mpage.screenshot(path=str(SCREENSHOT_DIR / "mobile_390x844_dossier_dark.png"), full_page=False)
            mpage.click("#btn-theme-toggle")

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
    print(f"[ui-verify] PASS — Intermediary Hubs tab, Full {expected_uni_total}-org CMS-0057-F Universe, Horizon live hub card, NJ default map, Desktop 1440x900 & Mobile 390x844 verified with zero errors and zero overflow.")


if __name__ == "__main__":
    run_ui_verification()
