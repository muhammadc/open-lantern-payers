---
name: epa-disclosures-triage
description: >-
  Triage weekly CMS-0057-F portal and PDF candidates in
  data/disclosures_review_queue.json, curate config/epa_disclosures.json
  (including URL- and marker-scoped review_dismissed entries), refresh derived
  web/MCP/changelog artifacts, and run offline contract checks. Use when
  reviewing disclosures_review_queue.json, updating payer ePA tiers or
  workflows, or performing post-probe weekly audits.
---

# ePA Disclosures Triage & Dataset Refresh

Follow this offline workflow to evaluate automated portal/PDF crawl candidates and update curated payer ePA disclosures without running live external network probes or reading `data/raw/`.

## 1. Inspect Uncovered Candidates

1. Sync `main` first (`git status && git pull --rebase origin main`).
2. Read `data/disclosures_review_queue.json` and filter `candidates` where `already_covered_in_epa_disclosures` is `false` (`coverage_status` in `uncovered_candidate` or `partial_gap`).
3. Inspect each candidate's `candidate_url`, `source_kind`, `workflows_detected`, `matched_markers`, `named_pa_hubs`, `fhir_base_urls`, and `snippets`, and cross-check against the payer's current entry in `config/epa_disclosures.json` and `config/affiliated_surfaces.json`.

## 2. Apply v2 Rubric (`45/25/15/15`) Promotion & Dismissal Rules

- **Promote to `fhir_documented`** only when public primary-source documentation exposes concrete Da Vinci Burden Reduction FHIR IG mechanics (`hl7.fhir.us.davinci-crd`, `davinci-dtr`, `davinci-pas`, `CapabilityStatement`, `.well-known/smart-configuration`, `Claim/$submit`, `Claim/$inquire`, or PAS `Subscription` specs). Never inflate scores from generic CMS-0057-F regulatory summaries, provider newsletters, EDI 278 guides, or bare marketing pages.
- **Promote to `preview_documented`** when a payer publicly announces upcoming FHIR ePA APIs or sandbox timelines without full technical IG endpoints yet.
- **Record `delegated_only` / `delegated_um_carveouts`** when evidence documents specialty UM delegation (e.g., EviCore, Carelon, Evolent, Cohere) or clearinghouse/EHR routing without open developer-portal FHIR ePA specs.
- **Dismiss reviewed false positives via scoped `review_dismissed`** in `config/epa_disclosures.json` — always pin **both** `dismissed_urls` and `dismissed_markers` (unscoped dismissals without `dismissed_urls` are ignored by contract):

```json
"review_dismissed": {
  "reviewed_utc": "2026-12-30T00:00:00Z",
  "reason": "Provider bulletin covers Patient Access API only; no Da Vinci CRD/DTR/PAS endpoints.",
  "dismissed_urls": [
    "https://example-payer.com/docs/interoperability-bulletin.pdf"
  ],
  "dismissed_markers": [
    "CapabilityStatement",
    "smart-configuration"
  ]
}
```

Any newly discovered URL or newly added FHIR workflow marker on a dismissed URL will automatically re-enter `disclosures_review_queue.json`.

## 3. Refresh Derived Artifacts Offline & Verify Contracts

1. Recompute the review queue offline (never invoke `audit_payer_portals` without `--build-review-queue`):
   ```bash
   PYTHONPATH=. python3 -m pipeline.audit_payer_portals --build-review-queue
   ```
2. Rebuild `web/data/dataset.json`, `web/data/history.json`, `web/llms*.txt`, `web/.well-known/mcp*`, and gated `web/changes/` + `web/feed.xml`:
   ```bash
   PYTHONPATH=. python3 -m pipeline.refresh_web_dataset
   ```
3. Verify referential integrity, scoped dismissal invariants, and changelog/MCP contracts:
   ```bash
   pytest -q tests/test_architecture_contracts.py tests/test_hub_and_universe.py tests/test_change_history.py tests/test_changes_page.py
   ```
