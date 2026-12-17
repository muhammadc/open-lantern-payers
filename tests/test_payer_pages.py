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
        assert stats["registry_pages"] >= 300
        assert stats["alias_pages"] >= 1
        assert stats["og_images_generated"] == stats["deep_pages"] + stats["registry_pages"]

        # 1. Verify deep-audited payer HTML meta tags & OG image
        bcbsri_html = (out_dir / "payer" / "bcbs-rhode-island" / "index.html").read_text(encoding="utf-8")
        assert '<link rel="canonical" href="https://payerlantern.org/payer/bcbs-rhode-island/" />' in bcbsri_html
        assert '<meta property="og:url" content="https://payerlantern.org/payer/bcbs-rhode-island/" />' in bcbsri_html
        assert '<meta property="og:image" content="https://payerlantern.org/payer/bcbs-rhode-island/og.png" />' in bcbsri_html
        assert "payerlantern.org/payer/bcbs-rhode-island" in bcbsri_html
        assert 'href="../../styles.css' in bcbsri_html
        assert 'src="../../app.js' in bcbsri_html

        with Image.open(out_dir / "payer" / "bcbs-rhode-island" / "og.png") as im:
            assert im.size == (1200, 630)

        # 2. Verify alias page points canonical & OG image to canonical deep payer slug
        alias_html = (out_dir / "payer" / "unitedhealth-group" / "index.html").read_text(encoding="utf-8")
        assert '<meta property="og:url" content="https://payerlantern.org/payer/uhc-optum/" />' in alias_html
        assert '<meta property="og:image" content="https://payerlantern.org/payer/uhc-optum/og.png" />' in alias_html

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


if __name__ == "__main__":
    test_payer_pages_generation_and_routing()
    print("test_payer_pages_generation_and_routing: PASSED")
