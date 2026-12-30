---
name: cloudflare-workers-ops
description: >-
  Maintain, contract-test, and deploy Open Lantern's standalone Cloudflare
  Workers (open-lantern-payers-mcp in worker/mcp/ and
  open-lantern-correct-record in worker/correct-the-record/) while keeping
  web/.well-known/mcp discovery manifests and WebMCP synchronized. Use when
  editing Worker code, MCP tool/resource schemas, or Correct-the-Record
  submission validation.
---

# Cloudflare Workers & MCP Operations

Pushing to `main` deploys GitHub Pages and Cloudflare Pages (`payerlantern.org`), **not** the two standalone Cloudflare Workers. Follow this runbook whenever modifying `worker/mcp/` or `worker/correct-the-record/`.

## 1. Cross-Layer Synchronization Contracts

- **Remote MCP & Discovery Cards (`open-lantern-payers-mcp` -> `https://payerlantern.org/mcp`):**
  - `worker/mcp/worker.js` (`TOOLS`, `RESOURCES`, `PROTOCOL_VERSION`, `SUPPORTED_PROTOCOL_VERSIONS`) must stay synchronized with `write_ai_discovery_artifacts()` in `pipeline/refresh_web_dataset.py`, which generates `web/.well-known/mcp.json` and `web/.well-known/mcp/server-card.json`.
  - Keep tool and resource descriptions in `worker/mcp/worker.js` free of hardcoded universe org counts so weekly CMS-0057-F registry scope updates never stale the deployed Worker; `refresh_web_dataset.py` stamps dynamic snapshot counts into `serverInfo.description` and `web/llms*.txt`.
  - If MCP tool arguments change, mirror compatible client-side updates in browser WebMCP (`navigator.modelContext.registerTool` in `web/app.js`) and bump `app.js?v=<N>` in `web/index.html`.
- **Correct-the-Record Relay (`open-lantern-correct-record`):**
  - `ALLOWED_CORRECTION_TYPES` in `worker/correct-the-record/worker.js` must match `config/domain_schema.json` (`CORRECTION_TYPES`), `web/site-config.json` (`correctionTypes`), and `.github/ISSUE_TEMPLATE/correct-the-record.yml`.

## 2. Security & Performance Invariants

Preserve all hardened Worker controls tested by `tests/test_workers.py`:
- **Zero npm dependencies** across `worker/mcp/` and `worker/correct-the-record/`.
- **MCP Worker:** 32 KB streaming request cap (`413`), JSON-RPC batch limit (`1..20`, `400` on empty/oversized batch), pre-fetch tool-name check (`-32601`), 300s TTL isolate memory bundle cache with single-flight fetch deduplication, sanitized `-32603` internal error messages, `RATE_LIMITER` / Cache API rate-limiting, `X-Content-Type-Options: nosniff`, `Referrer-Policy`, and intentional wildcard CORS (`*`) on read-only `/mcp`.
- **Correct-the-Record Worker:** Strict `Origin` hostname allowlist (`payerlantern.org`, `www.payerlantern.org`, `muhammadc.github.io`), IPv4/IPv6/IPv4-mapped/6to4/CGNAT (`100.64.0.0/10`) SSRF URL validation, `Cache-Control: no-store`, and no secret-presence fields on `GET /health`.

## 3. Verify & Deploy

1. Regenerate `.well-known/mcp*` and run the Node 22 + Python contract tests:
   ```bash
   PYTHONPATH=. python3 -m pipeline.refresh_web_dataset
   pytest -q tests/test_workers.py tests/test_architecture_contracts.py
   ```
2. After merging to `main`, deploy the modified Worker(s) to Cloudflare:
   ```bash
   npx wrangler deploy --config worker/mcp/wrangler.toml
   npx wrangler deploy --config worker/correct-the-record/wrangler.toml
   ```
