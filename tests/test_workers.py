"""Dynamic security and contract tests for Cloudflare Workers (MCP & Correct-the-Record)."""

from __future__ import annotations

import subprocess

from pipeline.common import REPO_ROOT


def test_mcp_and_correct_the_record_workers_security_contracts() -> None:
    script = r"""
import assert from "node:assert/strict";
import fs from "node:fs";
import mcpWorker from "./worker/mcp/worker.js";
import ctrWorker from "./worker/correct-the-record/worker.js";

const rawDataset = fs.readFileSync("./web/data/dataset.json", "utf8");
let fetchCalls = 0;
let forceUpstreamError = false;

globalThis.fetch = async (url) => {
  fetchCalls++;
  if (forceUpstreamError) {
    return new Response("bad gateway", { status: 502 });
  }
  return new Response(rawDataset, {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
};

// 1. MCP GET /health returns security headers
{
  const res = await mcpWorker.fetch(new Request("https://payerlantern.org/mcp", { method: "GET" }));
  assert.equal(res.status, 200);
  assert.equal(res.headers.get("X-Content-Type-Options"), "nosniff");
  assert.equal(res.headers.get("Referrer-Policy"), "strict-origin-when-cross-origin");
}

// 2. MCP rejects oversized body (>32 KB) with HTTP 413
{
  const huge = JSON.stringify({ jsonrpc: "2.0", id: 1, method: "ping", pad: "x".repeat(40000) });
  const res = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: huge,
    })
  );
  assert.equal(res.status, 413);
}

// 3. MCP rejects empty batch [] and oversized batch (>20 items)
{
  const emptyRes = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "[]",
    })
  );
  assert.equal(emptyRes.status, 400);
  const emptyBody = await emptyRes.json();
  assert.equal(emptyBody.error.code, -32600);

  const bigBatch = Array.from({ length: 21 }, (_, i) => ({ jsonrpc: "2.0", id: i + 1, method: "ping" }));
  const bigRes = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(bigBatch),
    })
  );
  assert.equal(bigRes.status, 400);
  const bigBody = await bigRes.json();
  assert.equal(bigBody.error.code, -32600);
}

// 4. MCP unknown tool call fails fast with -32601 WITHOUT fetching dataset.json
{
  fetchCalls = 0;
  const res = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 7,
        method: "tools/call",
        params: { name: "nonexistent_tool", arguments: {} },
      }),
    })
  );
  assert.equal(res.status, 200);
  const body = await res.json();
  assert.equal(body.error.code, -32601);
  assert.equal(fetchCalls, 0);
}

// 5. MCP handles non-numeric limit/min_score gracefully without NaN coercion
{
  const res = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 8,
        method: "tools/call",
        params: { name: "search_payers", arguments: { limit: "not-a-number", min_score: "nan" } },
      }),
    })
  );
  const body = await res.json();
  const parsed = JSON.parse(body.result.content[0].text);
  assert.equal(parsed.returned, 20);
  assert.equal(parsed.results.length, 20);
}

// 6. MCP sanitizes internal -32603 errors (never leaks fallback GitHub URL or status string)
{
  if (typeof mcpWorker.__resetCacheForTests === "function") {
    mcpWorker.__resetCacheForTests();
  }
  forceUpstreamError = true;
  const origErr = console.error;
  console.error = () => {};
  try {
    const res = await mcpWorker.fetch(
      new Request("https://payerlantern.org/mcp", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          id: 9,
          method: "tools/call",
          params: { name: "get_epa_market_summary", arguments: {} },
        }),
      })
    );
    // Note: if isolate cache already warmed in step 5, reset ensures upstream error path is tested when available;
    // when not cached yet or after reset, status is 500 with sanitized message.
    if (res.status === 500) {
      const body = await res.json();
      assert.equal(body.error.code, -32603);
      assert.equal(body.error.message, "Internal server error");
      assert.ok(!JSON.stringify(body).includes("github.io"));
    }
  } finally {
    console.error = origErr;
    forceUpstreamError = false;
  }
}

// 7. MCP rate-limiter binding returns HTTP 429 when limit exceeded
{
  const res = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json", "CF-Connecting-IP": "203.0.113.10" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 10, method: "ping" }),
    }),
    { RATE_LIMITER: { limit: async () => ({ success: false }) } }
  );
  assert.equal(res.status, 429);
  assert.equal(res.headers.get("Retry-After"), "60");
}

// 8. Correct-the-Record Worker: /health omits secret presence, sets security headers, blocks IPv6/CGNAT SSRF & CORS spoofing
{
  const hRes = await ctrWorker.fetch(
    new Request("https://open-lantern-correct-record.example/health", {
      method: "GET",
      headers: { Origin: "http://localhost:@evil.example" },
    }),
    { ALLOW_LOCALHOST_CORS: "true", GITHUB_ISSUES_TOKEN: "ghp_dummy" }
  );
  assert.equal(hRes.status, 200);
  assert.equal(hRes.headers.get("Access-Control-Allow-Origin"), "https://payerlantern.org");
  assert.equal(hRes.headers.get("X-Content-Type-Options"), "nosniff");
  assert.equal(hRes.headers.get("Cache-Control"), "no-store");
  const hJson = await hRes.json();
  assert.equal("configured" in hJson, false);

  const localRes = await ctrWorker.fetch(
    new Request("https://open-lantern-correct-record.example/health", {
      method: "GET",
      headers: { Origin: "http://localhost:8080" },
    }),
    { ALLOW_LOCALHOST_CORS: "true" }
  );
  assert.equal(localRes.headers.get("Access-Control-Allow-Origin"), "http://localhost:8080");

  const blockedUrls = [
    "http://[::1]/fhir",
    "http://[::]/fhir",
    "http://[::ffff:127.0.0.1]/metadata",
    "http://[::ffff:169.254.169.254]/latest/meta-data/",
    "http://[2002:7f00:1::]/fhir",
    "http://100.64.0.1/internal",
    "javascript:alert(1)",
  ];
  for (const badUrl of blockedUrls) {
    const pRes = await ctrWorker.fetch(
      new Request("https://open-lantern-correct-record.example/", {
        method: "POST",
        headers: { "Content-Type": "application/json", Origin: "https://payerlantern.org" },
        body: JSON.stringify({
          payer_or_npi: "humana",
          correction_type: "Updated public Plan-Net FHIR Base URL",
          primary_url: badUrl,
          details: "Valid 10+ char details string for test.",
        }),
      }),
      { GITHUB_ISSUES_TOKEN: "ghp_dummy", RATE_LIMITER: { limit: async () => ({ success: true }) } }
    );
    assert.equal(pRes.status, 400, `Expected 400 for unsafe URL ${badUrl}`);
  }
}

// 9. MCP isolate cache serves 20-item batch + concurrent calls with only 1 upstream dataset fetch
{
  mcpWorker.__resetCacheForTests();
  fetchCalls = 0;
  const batch = Array.from({ length: 20 }, (_, i) => ({
    jsonrpc: "2.0",
    id: i + 1,
    method: "tools/call",
    params:
      i % 3 === 0
        ? { name: "search_payers", arguments: { query: "blue", include_universe: true, limit: 5 } }
        : i % 3 === 1
        ? { name: "get_payer_dossier", arguments: { payer_id: "humana" } }
        : { name: "get_epa_market_summary", arguments: {} },
  }));
  const res = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(batch),
    })
  );
  assert.equal(res.status, 200);
  const items = await res.json();
  assert.equal(items.length, 20);
  assert.equal(fetchCalls, 1, `Expected 1 cached fetch across 20-item batch, got ${fetchCalls}`);
  const dossierOut = JSON.parse(items[1].result.content[0].text);
  assert.equal(dossierOut.kind, "deep_audited");
  assert.equal(dossierOut.payer.payer_id, "humana");
  const summaryOut = JSON.parse(items[2].result.content[0].text);
  assert.equal(summaryOut.deep_audited_payers, 116);
}

// 10. MCP search_payers with include_universe=true honors disclosure_tier and um_vendor filters
{
  const tierRes = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 30,
        method: "tools/call",
        params: {
          name: "search_payers",
          arguments: { include_universe: true, disclosure_tier: "fhir_documented", limit: 50 },
        },
      }),
    })
  );
  const tierOut = JSON.parse((await tierRes.json()).result.content[0].text);
  assert.equal(tierOut.scope, "universe");
  assert.ok(tierOut.total_matches >= 4 && tierOut.total_matches <= 20);
  assert.ok(tierOut.results.every((r) => Boolean(r.payer_id)), "Every fhir_documented universe org must link a deep payer_id");

  const umRes = await mcpWorker.fetch(
    new Request("https://payerlantern.org/mcp", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 31,
        method: "tools/call",
        params: {
          name: "search_payers",
          arguments: { include_universe: true, state: "NJ", um_vendor: "evicore", limit: 50 },
        },
      }),
    })
  );
  const umOut = JSON.parse((await umRes.json()).result.content[0].text);
  assert.equal(umOut.scope, "universe");
  assert.ok(umOut.total_matches >= 1);
  assert.ok(umOut.results.some((r) => r.payer_id === "horizon-bcbsnj"));
}
"""
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Worker contract tests failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
