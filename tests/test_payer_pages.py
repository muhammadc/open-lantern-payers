"""Verification tests for static per-payer share pages, OG cards, and path routing."""

from __future__ import annotations

import functools
import http.server
import re
import socketserver
import tempfile
import threading
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

from pipeline.build_payer_pages import build_all

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass


def _start_static_server(directory: Path) -> tuple[socketserver.TCPServer, str, threading.Thread]:
    handler = functools.partial(_QuietHandler, directory=str(directory))
    httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, f"http://127.0.0.1:{port}", thread


def test_payer_pages_generation_and_routing() -> None:
    with tempfile.TemporaryDirectory(prefix="olp_payer_pages_test_") as tmp:
        out_dir = Path(tmp) / "site"
        stats = build_all(
            web_dir=WEB_DIR,
            output_dir=out_dir,
            base_url="https://payerlantern.org",
            rewrite_root_urls=True,
            skip_images=False,
        )
        assert stats["deep_pages"] >= 100
        assert stats["registry_pages"] >= 250
        assert stats["alias_pages"] >= 1
        assert stats["og_images_generated"] == stats["deep_pages"] + stats["registry_pages"]

        # 1. Verify deep-audited payer HTML meta tags & light-theme OG image
        bcbsri_html = (out_dir / "payer" / "bcbs-rhode-island" / "index.html").read_text(encoding="utf-8")
        assert '<link rel="canonical" href="https://payerlantern.org/payer/bcbs-rhode-island/" />' in bcbsri_html
        assert '<meta property="og:url" content="https://payerlantern.org/payer/bcbs-rhode-island/" />' in bcbsri_html
        assert '<meta property="og:image" content="https://payerlantern.org/payer/bcbs-rhode-island/og.png?v=' in bcbsri_html
        assert '<meta property="og:image:width" content="1200" />' in bcbsri_html
        assert '<meta property="og:image:height" content="630" />' in bcbsri_html
        assert "payerlantern.org/payer/bcbs-rhode-island" in bcbsri_html
        assert 'href="../../styles.css' in bcbsri_html
        assert 'src="../../app.js' in bcbsri_html

        with Image.open(out_dir / "payer" / "bcbs-rhode-island" / "og.png") as im:
            assert im.size == (1200, 630)
            assert im.convert("RGB").getpixel((10, 10))[0] >= 245

        # 2. Verify alias page points canonical & OG image to canonical deep payer slug
        alias_html = (out_dir / "payer" / "unitedhealth-group" / "index.html").read_text(encoding="utf-8")
        assert '<meta property="og:url" content="https://payerlantern.org/payer/uhc-optum/" />' in alias_html
        assert '<meta property="og:image" content="https://payerlantern.org/payer/uhc-optum/og.png?v=' in alias_html

        # 3. Verify sitemap contains root + payer URLs and robots.txt points to payerlantern.org
        sitemap = (out_dir / "sitemap.xml").read_text(encoding="utf-8")
        assert "<loc>https://payerlantern.org/</loc>" in sitemap
        assert "<loc>https://payerlantern.org/payer/horizon-bcbsnj/</loc>" in sitemap
        robots = (out_dir / "robots.txt").read_text(encoding="utf-8")
        assert "Sitemap: https://payerlantern.org/sitemap.xml" in robots

        # 4. Verify live browser navigation on static build via Playwright
        httpd, base_url, _ = _start_static_server(out_dir)
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                context = browser.new_context(viewport={"width": 1440, "height": 900})
                page = context.new_page()
                console_errors: list[str] = []
                failed_requests: list[str] = []
                page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
                page.on("requestfailed", lambda req: failed_requests.append(f"{req.url}: {req.failure}"))

                # Direct hit on /payer/bcbs-rhode-island/
                page.goto(f"{base_url}/payer/bcbs-rhode-island/", wait_until="networkidle")
                page.wait_for_selector("#view-dossier:not([hidden])")
                assert "Rhode Island" in page.locator(".dossier-title").inner_text()
                assert page.url.endswith("/payer/bcbs-rhode-island/")

                # Click Back button -> returns to root and resets title
                page.click("#dossier-back-btn")
                page.wait_for_selector("#view-dossier[hidden]", state="attached")
                assert "/payer/" not in page.url
                assert "Open Lantern for Payers" in page.title()
                assert "Rhode Island" not in page.title()

                # Legacy ?payer=horizon-bcbsnj upgrades to /payer/horizon-bcbsnj/
                page.goto(f"{base_url}/?payer=horizon-bcbsnj", wait_until="networkidle")
                page.wait_for_selector("#view-dossier:not([hidden])")
                assert "Horizon Blue Cross Blue Shield of New Jersey" in page.locator(".dossier-title").inner_text()
                assert page.url.endswith("/payer/horizon-bcbsnj/")

                # Alias /payer/unitedhealth-group/ resolves to uhc-optum and normalizes URL
                page.goto(f"{base_url}/payer/unitedhealth-group/", wait_until="networkidle")
                page.wait_for_selector("#view-dossier:not([hidden])")
                assert "UnitedHealthcare" in page.locator(".dossier-title").inner_text()
                assert page.url.endswith("/payer/uhc-optum/")

                # Registry-only org direct path loads cleanly
                page.goto(f"{base_url}/payer/community-care-behavioral-health/", wait_until="networkidle")
                page.wait_for_selector("#view-dossier:not([hidden])")
                assert "Community Care Behavioral Health" in page.locator(".dossier-title").inner_text()
                assert page.url.endswith("/payer/community-care-behavioral-health/")

                assert not console_errors, f"Console errors: {console_errors}"
                # Filter out external fonts/GTM network blocks in sandboxed test runs
                local_failures = [r for r in failed_requests if r.startswith(base_url)]
                assert not local_failures, f"Local asset failures: {local_failures}"

                browser.close()
        finally:
            httpd.shutdown()


def test_static_security_headers_csp_and_ssr_url_sanitization() -> None:
    from pipeline.build_payer_pages import build_payer_html, build_payer_record

    headers_txt = (WEB_DIR / "_headers").read_text(encoding="utf-8")
    for required in (
        "Strict-Transport-Security:",
        "X-Content-Type-Options: nosniff",
        "Referrer-Policy: strict-origin-when-cross-origin",
        "X-Frame-Options: DENY",
        "Permissions-Policy:",
        "Content-Security-Policy:",
        "Cache-Control: public, max-age=300, stale-while-revalidate=3600",
    ):
        assert required in headers_txt, f"Missing {required} in web/_headers"

    csp_line = next(
        line.split("Content-Security-Policy:", 1)[1].strip()
        for line in headers_txt.splitlines()
        if "Content-Security-Policy:" in line
    )

    # Verify SSR fallback strips javascript: portal_url / fhir_url
    template_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    rec = build_payer_record(
        kind="registry",
        raw={
            "id": "safe-test-org",
            "name": "Safe Test Org",
            "score": 10,
            "s_epa": 0,
            "s_hub": 0,
            "s_fhir": 10,
            "s_dev": 0,
            "status": "verified_fhir",
            "portal_url": "javascript:alert(1)",
            "fhir_url": "data:text/html,<script>alert(1)</script>",
            "progs": ["FFM QHP"],
            "enr": 1000,
        },
        base_url="https://payerlantern.org",
        snapshot_date="2026-12-28",
    )
    rendered = build_payer_html(template_html, rec)
    assert 'href="javascript:' not in rendered
    assert 'href="data:' not in rendered

    # Serve web/ with the live Content-Security-Policy header and verify zero CSP violations in Chromium
    class CspHandler(http.server.SimpleHTTPRequestHandler):
        def end_headers(self) -> None:
            self.send_header("Content-Security-Policy", csp_line)
            self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def log_message(self, format: str, *args: object) -> None:
            pass

    handler = functools.partial(CspHandler, directory=str(WEB_DIR))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    csp_violations: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 800})
            page.add_init_script(
                "document.addEventListener('securitypolicyviolation', e => console.error('CSP_VIOLATION:' + e.violatedDirective + ':' + e.blockedURI));"
            )
            page.on(
                "console",
                lambda m: csp_violations.append(m.text) if "CSP_VIOLATION:" in m.text or "Content Security Policy" in m.text else None,
            )
            page.goto(f"http://127.0.0.1:{port}/", wait_until="networkidle")
            page.wait_for_selector("#top-payers-tbody tr.clickable")
            if (WEB_DIR / "changes" / "index.html").exists():
                page.goto(f"http://127.0.0.1:{port}/changes/", wait_until="networkidle")
                page.wait_for_selector("#chg-payer-filter")
            browser.close()
    finally:
        httpd.shutdown()

    assert not csp_violations, f"CSP violations detected: {csp_violations}"


if __name__ == "__main__":
    test_payer_pages_generation_and_routing()
    test_static_security_headers_csp_and_ssr_url_sanitization()
    print("test_payer_pages: PASSED")
