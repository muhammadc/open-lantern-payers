/**
 * Standalone stateless MCP JSON-RPC 2.0 Cloudflare Worker for Open Lantern for Payers.
 * Zero npm dependencies. Edge-caches https://payerlantern.org/data/dataset.json for 300s.
 */

const PRIMARY_DATASET_URL = "https://payerlantern.org/data/dataset.json";
const FALLBACK_DATASET_URL = "https://muhammadc.github.io/open-lantern-payers/data/dataset.json";
const LLMS_URL = "https://payerlantern.org/llms.txt";
const LLMS_FULL_URL = "https://payerlantern.org/llms-full.txt";
const PROTOCOL_VERSION = "2025-03-26";
const SUPPORTED_PROTOCOL_VERSIONS = ["2026-07-28", "2025-03-26"];

const SERVER_INFO = {
  name: "open-lantern-payers-mcp",
  version: "1.0.0",
  title: "Open Lantern for Payers MCP Server",
};

const TOOLS = [
  {
    name: "search_payers",
    description:
      "Search CMS-0057-F ePA readiness records from the latest weekly telemetry snapshot across deep-audited US health plans (default) or the full regulated parent-organization universe.",
    inputSchema: {
      type: "object",
      properties: {
        query: { type: "string", description: "Payer name, alias, or UM vendor keyword" },
        state: { type: "string", description: "Two-letter US state or territory code (e.g. CA, TX)" },
        disclosure_tier: {
          type: "string",
          enum: ["fhir_documented", "preview_documented", "delegated_only", "undisclosed"],
          description: "Filter by disclosure tier (fhir_documented, preview_documented, delegated_only, undisclosed)",
        },
        program: {
          type: "string",
          description: "Filter by regulated program (e.g. Medicare Advantage, Medicaid MCO, Medicaid FFS, FFM QHP)",
        },
        um_vendor: {
          type: "string",
          description: "Filter by delegated UM vendor keyword (e.g. evicore, carelon, evolent)",
        },
        min_score: {
          type: "number",
          minimum: 0,
          maximum: 100,
          description: "Minimum Open Lantern readiness score (0-100)",
        },
        include_universe: {
          type: "boolean",
          description: "When true, search the full regulated CMS-0057-F parent-organization universe instead of only deep-audited health plans",
        },
        limit: {
          type: "number",
          minimum: 1,
          maximum: 100,
          description: "Maximum number of results to return (1-100, default 20)",
        },
      },
    },
  },
  {
    name: "get_payer_dossier",
    description:
      "Return the full payer readiness dossier and deterministic 4-part score breakdown (45/25/15/15) by payer_id, org_id, name, or alias.",
    inputSchema: {
      type: "object",
      properties: {
        payer_id: { type: "string", description: "Canonical payer_id, org_id, display name, or plan alias" },
      },
      required: ["payer_id"],
    },
  },
  {
    name: "get_epa_market_summary",
    description:
      "Return aggregate CMS-0057-F market summary including snapshot date, disclosure tier counts, workflow counts, regulated lives share, and Availity & OnyxOS hub counts.",
    inputSchema: {
      type: "object",
      properties: {},
    },
  },
];

const RESOURCES = [
  {
    uri: PRIMARY_DATASET_URL,
    name: "dataset.json",
    mimeType: "application/json",
    description: "Latest weekly telemetry dataset snapshot for Open Lantern for Payers",
  },
  {
    uri: LLMS_URL,
    name: "llms.txt",
    mimeType: "text/markdown",
    description: "Concise llmstxt.org index and top payer dossiers",
  },
  {
    uri: LLMS_FULL_URL,
    name: "llms-full.txt",
    mimeType: "text/markdown",
    description: "Single-fetch Markdown reference with rubric and deep-audited payer table",
  },
];

const MAX_BODY_BYTES = 32768;
const MAX_BATCH_SIZE = 20;
const MAX_STRING_ARG_LEN = 200;
const KNOWN_TOOL_NAMES = new Set(TOOLS.map((t) => t.name));

function corsHeaders() {
  return {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers":
      "Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, Mcp-Method, Mcp-Name",
    "Access-Control-Max-Age": "86400",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
  };
}

function jsonResponse(payload, status = 200, extraHeaders = {}) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...corsHeaders(),
      ...extraHeaders,
    },
  });
}

async function readBoundedText(request, maxBytes) {
  const declared = Number(request.headers.get("Content-Length") || 0);
  if (Number.isFinite(declared) && declared > maxBytes) {
    return { tooLarge: true, text: "" };
  }
  if (!request.body) {
    return { tooLarge: false, text: "" };
  }
  const reader = request.body.getReader();
  const chunks = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > maxBytes) {
      await reader.cancel().catch(() => {});
      return { tooLarge: true, text: "" };
    }
    chunks.push(value);
  }
  const merged = new Uint8Array(total);
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { tooLarge: false, text: new TextDecoder().decode(merged) };
}

async function checkRateLimit(request, env) {
  const ip = request.headers.get("CF-Connecting-IP") || "";
  if (env && env.RATE_LIMITER && typeof env.RATE_LIMITER.limit === "function") {
    const { success } = await env.RATE_LIMITER.limit({ key: `mcp:${ip || "unknown"}` });
    return Boolean(success);
  }
  if (ip && typeof caches !== "undefined" && caches && caches.default) {
    const cache = caches.default;
    const key = new Request(`https://rate-limit.local/mcp/${encodeURIComponent(ip)}`);
    const cached = await cache.match(key);
    let count = 0;
    if (cached) {
      const parsed = await cached.json().catch(() => ({ count: 0 }));
      count = Number(parsed.count || 0);
    }
    if (count >= 120) {
      return false;
    }
    await cache.put(
      key,
      new Response(JSON.stringify({ count: count + 1 }), {
        headers: { "Cache-Control": "public, max-age=60" },
      })
    );
  }
  return true;
}

function rpcResult(id, result) {
  return { jsonrpc: "2.0", id: id ?? null, result };
}

function rpcError(id, code, message, data) {
  const err = { code, message };
  if (data !== undefined) err.data = data;
  return { jsonrpc: "2.0", id: id ?? null, error: err };
}

const DATASET_CACHE_TTL_MS = 300_000;
let cachedBundle = null;
let inflightDatasetPromise = null;

function computeMarketSummary(dataset) {
  const payers = dataset.payers || [];
  const universe = dataset.payer_universe || [];
  const epaSum = (dataset.epa_audit && dataset.epa_audit.summary) || {};
  const uniSum = (dataset.universe_summary && dataset.universe_summary.summary) || {};
  const hubs = (dataset.hubs_summary && dataset.hubs_summary.hubs) || [];

  const tierCounts = {};
  const workflowCounts = { crd: {}, dtr: {}, pas_submit: {}, pas_updates_push: {} };
  let deepLives = 0;
  for (const p of payers) {
    deepLives += Number(p.regulated_enrollment || 0);
    const epa = p.epa_depth || {};
    const tier = epa.disclosure_tier || "undisclosed";
    tierCounts[tier] = (tierCounts[tier] || 0) + 1;
    const wf = epa.workflows || {};
    for (const k of Object.keys(workflowCounts)) {
      const v = wf[k] || "undisclosed";
      workflowCounts[k][v] = (workflowCounts[k][v] || 0) + 1;
    }
  }
  const totalUniLives = universe.reduce((acc, o) => acc + Number(o.enr || 0), 0);
  const availity = hubs.find((h) => h.hub_id === "availity");
  const onyx = hubs.find((h) => h.hub_id === "onyx-safhir");

  return {
    telemetry_snapshot_utc: dataset.telemetry_snapshot_utc || dataset.generated_at_utc || null,
    rubric: dataset.scorecard_rubric || [],
    deep_audited_payers: payers.length,
    universe_parent_orgs: universe.length,
    regulated_lives: {
      deep_audited: deepLives,
      universe_total: totalUniLives,
      deep_audited_share_pct: totalUniLives > 0 ? Number(((deepLives / totalUniLives) * 100).toFixed(1)) : null,
    },
    epa_summary: epaSum,
    tier_counts: tierCounts,
    workflow_counts: workflowCounts,
    hub_counts: {
      availity_listed: availity ? (availity.summary?.total_listed_payers ?? (availity.payers || []).length) : 0,
      availity_prior_auth: availity ? (availity.summary?.prior_auth_count ?? 0) : 0,
      availity_prior_auth_orgs: uniSum.availity_prior_auth_orgs ?? null,
      onyx_listed: onyx ? (onyx.summary?.total_listed_payers ?? (onyx.payers || []).length) : 0,
      onyx_prior_auth: onyx ? (onyx.summary?.prior_auth_count ?? 0) : 0,
      onyx_prior_auth_orgs: uniSum.onyx_prior_auth_orgs ?? null,
    },
  };
}

function buildDatasetBundle(dataset) {
  const deepById = new Map();
  const deepByName = new Map();
  const deepOriginal = (dataset.payers || []).map((p) => {
    const epa = p.epa_depth || {};
    const idNorm = norm(p.payer_id);
    const orgIdNorm = norm(p.org_id);
    const nameNorm = norm(p.display_name);
    if (idNorm && !deepById.has(idNorm)) deepById.set(idNorm, p);
    if (orgIdNorm && !deepById.has(orgIdNorm)) deepById.set(orgIdNorm, p);
    if (nameNorm && !deepByName.has(nameNorm)) deepByName.set(nameNorm, p);
    return {
      raw: p,
      epa,
      scoreNum: Number(p.open_lantern_score || 0),
      enrNum: Number(p.regulated_enrollment || 0),
      tierNorm: norm(epa.disclosure_tier, 40),
      umNorm: norm(epa.delegated_um_carveouts, 400),
      statesSet: new Set((epa.states || []).map((x) => String(x).toUpperCase())),
      lobsLower: [...(epa.mandated_lobs || []), ...(p.lines_of_business || [])].join(" ").toLowerCase(),
      hay: [
        p.payer_id,
        p.org_id,
        p.display_name,
        p.parent_org,
        epa.delegated_um_carveouts,
        ...(p.plan_aliases || []),
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase(),
      nameNorm,
      aliasesNorm: (p.plan_aliases || []).map((a) => norm(a)),
    };
  });
  const deepSorted = [...deepOriginal].sort((a, b) => b.scoreNum - a.scoreNum || b.enrNum - a.enrNum);

  const uniById = new Map();
  const uniByName = new Map();
  const uniOriginal = (dataset.payer_universe || []).map((o) => {
    const idNorm = norm(o.id);
    const pidNorm = norm(o.pid);
    const nameNorm = norm(o.name);
    if (idNorm && !uniById.has(idNorm)) uniById.set(idNorm, o);
    if (pidNorm && !uniById.has(pidNorm)) uniById.set(pidNorm, o);
    if (nameNorm && !uniByName.has(nameNorm)) uniByName.set(nameNorm, o);
    const linkedDeep = pidNorm ? deepById.get(pidNorm) : null;
    const linkedEpa = (linkedDeep && linkedDeep.epa_depth) || {};
    return {
      raw: o,
      scoreNum: Number(o.score || 0),
      enrNum: Number(o.enr || 0),
      tierNorm: norm(linkedEpa.disclosure_tier || "undisclosed", 40),
      umNorm: norm(linkedEpa.delegated_um_carveouts, 400),
      statesSet: new Set((o.states || []).map((x) => String(x).toUpperCase())),
      progsLower: (o.progs || []).map((x) => norm(x)),
      hay: [o.id, o.pid, o.name, linkedEpa.delegated_um_carveouts, ...(o.aliases || [])]
        .filter(Boolean)
        .join(" ")
        .toLowerCase(),
      nameNorm,
      aliasesNorm: (o.aliases || []).map((a) => norm(a)),
    };
  });
  const uniSorted = [...uniOriginal].sort((a, b) => b.scoreNum - a.scoreNum || b.enrNum - a.enrNum);

  return {
    dataset,
    rawJson: null,
    deepById,
    deepByName,
    deepOriginal,
    deepSorted,
    uniById,
    uniByName,
    uniOriginal,
    uniSorted,
    marketSummary: computeMarketSummary(dataset),
    expiresAt: Date.now() + DATASET_CACHE_TTL_MS,
  };
}

async function fetchUpstreamDataset() {
  const resp = await fetch(PRIMARY_DATASET_URL, {
    cf: { cacheTtl: 300, cacheEverything: true },
    headers: { Accept: "application/json" },
  });
  if (resp.ok) {
    const ds = await resp.json();
    const rubric = (ds.scorecard_rubric || []).map((r) => r.max_pts).join(",");
    if (rubric === "45,25,15,15") {
      return ds;
    }
  }
  const fbResp = await fetch(FALLBACK_DATASET_URL, {
    cf: { cacheTtl: 300, cacheEverything: true },
    headers: { Accept: "application/json" },
  });
  if (!fbResp.ok) {
    throw new Error(`Failed to fetch dataset.json (primary HTTP ${resp.status}, fallback HTTP ${fbResp.status})`);
  }
  return fbResp.json();
}

async function getDatasetBundle() {
  const now = Date.now();
  if (cachedBundle && now < cachedBundle.expiresAt) {
    return cachedBundle;
  }
  if (!inflightDatasetPromise) {
    inflightDatasetPromise = fetchUpstreamDataset()
      .then((ds) => {
        const bundle = buildDatasetBundle(ds);
        cachedBundle = bundle;
        inflightDatasetPromise = null;
        return bundle;
      })
      .catch((err) => {
        inflightDatasetPromise = null;
        throw err;
      });
  }
  return inflightDatasetPromise;
}

function norm(s, maxLen = MAX_STRING_ARG_LEN) {
  return String(s || "").trim().slice(0, maxLen).toLowerCase();
}

function parseBoundedNumber(val, fallback, min, max, integer = false) {
  if (val === undefined || val === null || val === "") return fallback;
  const n = Number(val);
  if (!Number.isFinite(n)) return fallback;
  const clamped = Math.max(min, Math.min(max, n));
  return integer ? Math.trunc(clamped) : clamped;
}

function runSearchPayers(bundle, args = {}) {
  const q = norm(args.query);
  const st = String(args.state || "").trim().slice(0, 16).toUpperCase();
  const tier = norm(args.disclosure_tier, 40);
  const prog = norm(args.program, 80);
  const umVendor = norm(args.um_vendor, 80);
  const minScore = parseBoundedNumber(args.min_score, 0, 0, 100, false);
  const includeUniverse = Boolean(args.include_universe);
  const limit = parseBoundedNumber(args.limit, 20, 1, 100, true);

  if (includeUniverse) {
    const matches = [];
    for (const item of bundle.uniSorted) {
      if (item.scoreNum < minScore) continue;
      if (tier && item.tierNorm !== tier) continue;
      if (umVendor && !item.umNorm.includes(umVendor)) continue;
      if (st && !item.statesSet.has(st) && !item.statesSet.has("NATIONAL")) continue;
      if (prog && !item.progsLower.some((x) => x.includes(prog))) continue;
      if (q && !item.hay.includes(q)) continue;
      matches.push(item.raw);
    }

    return {
      scope: "universe",
      total_matches: matches.length,
      returned: Math.min(matches.length, limit),
      results: matches.slice(0, limit).map((o) => ({
        org_id: o.id,
        payer_id: o.pid || null,
        name: o.name,
        score: o.score,
        s_epa: o.s_epa,
        s_hub: o.s_hub,
        s_fhir: o.s_fhir,
        s_dev: o.s_dev,
        status: o.status,
        programs: o.progs || [],
        states: o.states || [],
        regulated_enrollment: o.enr || 0,
        availity_prior_auth: Boolean(o.av_pa),
        onyx_prior_auth: Boolean(o.ox_pa),
        portal_url: o.portal_url || null,
      })),
    };
  }

  const matches = [];
  for (const item of bundle.deepSorted) {
    if (item.scoreNum < minScore) continue;
    if (tier && item.tierNorm !== tier) continue;
    if (umVendor && !item.umNorm.includes(umVendor)) continue;
    if (st && !item.statesSet.has(st) && !item.statesSet.has("NATIONAL")) continue;
    if (prog && !item.lobsLower.includes(prog)) continue;
    if (q && !item.hay.includes(q)) continue;
    matches.push(item.raw);
  }

  return {
    scope: "deep_audited",
    total_matches: matches.length,
    returned: Math.min(matches.length, limit),
    results: matches.slice(0, limit).map((p) => {
      const epa = p.epa_depth || {};
      return {
        payer_id: p.payer_id,
        org_id: p.org_id || null,
        display_name: p.display_name,
        parent_org: p.parent_org || null,
        score: p.open_lantern_score,
        score_epa_specs: p.score_epa_specs,
        score_hub_ehr: p.score_hub_ehr,
        score_fhir_baseline: p.score_fhir_baseline,
        score_dev_portal: p.score_dev_portal,
        disclosure_tier: epa.disclosure_tier || "undisclosed",
        workflows: epa.workflows || {},
        delegated_um_carveouts: epa.delegated_um_carveouts || "",
        access_posture: p.access_posture || "U",
        regulated_enrollment: p.regulated_enrollment || 0,
        dossier_url: `https://payerlantern.org/payer/${p.payer_id}/`,
      };
    }),
  };
}

function runGetPayerDossier(bundle, args = {}) {
  const raw = String(args.payer_id || "").trim().slice(0, MAX_STRING_ARG_LEN);
  const q = norm(raw);
  if (!q) {
    return { error: "payer_id is required" };
  }

  let deep = bundle.deepById.get(q) || bundle.deepByName.get(q);
  if (!deep) {
    const found = bundle.deepOriginal.find(
      (item) =>
        item.nameNorm.includes(q) ||
        item.aliasesNorm.some((a) => a === q || a.includes(q))
    );
    if (found) deep = found.raw;
  }

  if (deep) {
    return {
      kind: "deep_audited",
      dossier_url: `https://payerlantern.org/payer/${deep.payer_id}/`,
      score_breakdown: {
        total: deep.open_lantern_score,
        epa_workflow_specs: `${deep.score_epa_specs}/45`,
        live_ehr_and_pa_hubs: `${deep.score_hub_ehr}/25`,
        plannet_fhir_baseline: `${deep.score_fhir_baseline}/15`,
        portal_quality_and_scope: `${deep.score_dev_portal}/15`,
      },
      payer: deep,
    };
  }

  let org = bundle.uniById.get(q) || bundle.uniByName.get(q);
  if (!org) {
    const found = bundle.uniOriginal.find(
      (item) =>
        item.nameNorm.includes(q) ||
        item.aliasesNorm.some((a) => a === q || a.includes(q))
    );
    if (found) org = found.raw;
  }

  if (org) {
    return {
      kind: "universe_registry",
      dossier_url: `https://payerlantern.org/payer/${org.id}/`,
      score_breakdown: {
        total: org.score,
        epa_workflow_specs: `${org.s_epa}/45`,
        live_ehr_and_pa_hubs: `${org.s_hub}/25`,
        plannet_fhir_baseline: `${org.s_fhir}/15`,
        portal_quality_and_scope: `${org.s_dev}/15`,
      },
      org,
    };
  }

  return { error: `No payer found matching '${raw}'` };
}

async function handleRpcMessage(msg) {
  if (!msg || typeof msg !== "object" || Array.isArray(msg) || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") {
    return rpcError(msg?.id, -32600, "Invalid Request");
  }
  const { id, method, params } = msg;

  if (method === "notifications/initialized") {
    return null;
  }
  if (method === "server/discover") {
    return rpcResult(id, {
      protocolVersions: SUPPORTED_PROTOCOL_VERSIONS,
      capabilities: {
        tools: { listChanged: false },
        resources: { subscribe: false, listChanged: false },
      },
      serverInfo: SERVER_INFO,
    });
  }
  if (method === "initialize") {
    const requestedVersion = String(params?.protocolVersion || "");
    const negotiatedVersion = SUPPORTED_PROTOCOL_VERSIONS.includes(requestedVersion)
      ? requestedVersion
      : PROTOCOL_VERSION;
    return rpcResult(id, {
      protocolVersion: negotiatedVersion,
      capabilities: {
        tools: { listChanged: false },
        resources: { subscribe: false, listChanged: false },
      },
      serverInfo: SERVER_INFO,
    });
  }
  if (method === "ping") {
    return rpcResult(id, {});
  }
  if (method === "tools/list") {
    return rpcResult(id, { tools: TOOLS });
  }
  if (method === "resources/list") {
    return rpcResult(id, { resources: RESOURCES });
  }
  if (method === "resources/read") {
    const uri = String(params?.uri || "").slice(0, MAX_STRING_ARG_LEN);
    if (uri === PRIMARY_DATASET_URL) {
      const bundle = await getDatasetBundle();
      if (!bundle.rawJson) bundle.rawJson = JSON.stringify(bundle.dataset);
      return rpcResult(id, {
        contents: [{ uri, mimeType: "application/json", text: bundle.rawJson }],
      });
    }
    if (uri === LLMS_URL || uri === LLMS_FULL_URL) {
      const resp = await fetch(uri, { cf: { cacheTtl: 300, cacheEverything: true } });
      if (!resp.ok) return rpcError(id, -32002, `Resource unavailable (HTTP ${resp.status})`);
      const text = await resp.text();
      return rpcResult(id, {
        contents: [{ uri, mimeType: "text/markdown", text }],
      });
    }
    return rpcError(id, -32002, "Resource not found");
  }
  if (method === "tools/call") {
    const name = String(params?.name || "").slice(0, 80);
    if (!KNOWN_TOOL_NAMES.has(name)) {
      return rpcError(id, -32601, `Unknown tool: ${name}`);
    }
    const args =
      params?.arguments && typeof params.arguments === "object" && !Array.isArray(params.arguments)
        ? params.arguments
        : {};
    const bundle = await getDatasetBundle();

    if (name === "search_payers") {
      const out = runSearchPayers(bundle, args);
      return rpcResult(id, {
        content: [{ type: "text", text: JSON.stringify(out, null, 2) }],
      });
    }
    if (name === "get_payer_dossier") {
      const out = runGetPayerDossier(bundle, args);
      return rpcResult(id, {
        content: [{ type: "text", text: JSON.stringify(out, null, 2) }],
        isError: Boolean(out.error),
      });
    }
    if (name === "get_epa_market_summary") {
      return rpcResult(id, {
        content: [{ type: "text", text: JSON.stringify(bundle.marketSummary, null, 2) }],
      });
    }
  }

  return rpcError(id, -32601, `Method not found: ${method.slice(0, 80)}`);
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders() });
    }

    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";

    if (request.method === "GET" && (path === "/" || path === "/mcp" || path === "/health")) {
      return jsonResponse({
        ok: true,
        serverInfo: SERVER_INFO,
        protocolVersion: PROTOCOL_VERSION,
        protocolVersions: SUPPORTED_PROTOCOL_VERSIONS,
        endpoint: "https://payerlantern.org/mcp",
        transport: "streamable-http",
        tools: TOOLS.map((t) => t.name),
        resources: RESOURCES.map((r) => r.uri),
      });
    }

    if (request.method !== "POST" || (path !== "/" && path !== "/mcp")) {
      return jsonResponse({ ok: false, error: "Method or path not allowed. POST JSON-RPC 2.0 to /mcp." }, 405);
    }

    const withinLimit = await checkRateLimit(request, env);
    if (!withinLimit) {
      return jsonResponse(
        rpcError(null, -32000, "Rate limit exceeded. Please retry shortly."),
        429,
        { "Retry-After": "60" }
      );
    }

    const bounded = await readBoundedText(request, MAX_BODY_BYTES);
    if (bounded.tooLarge) {
      return jsonResponse(rpcError(null, -32600, "Payload too large (max 32 KB)"), 413);
    }

    let payload;
    try {
      payload = JSON.parse(bounded.text);
    } catch {
      return jsonResponse(rpcError(null, -32700, "Parse error: invalid JSON"), 400);
    }

    try {
      if (Array.isArray(payload)) {
        if (payload.length === 0) {
          return jsonResponse(rpcError(null, -32600, "Invalid Request: empty batch"), 400);
        }
        if (payload.length > MAX_BATCH_SIZE) {
          return jsonResponse(
            rpcError(null, -32600, `Invalid Request: batch size exceeds maximum (${MAX_BATCH_SIZE})`),
            400
          );
        }
        const responses = [];
        for (const item of payload) {
          const res = await handleRpcMessage(item);
          if (res !== null) responses.push(res);
        }
        if (responses.length === 0) {
          return new Response(null, { status: 202, headers: corsHeaders() });
        }
        return jsonResponse(responses);
      }
      const res = await handleRpcMessage(payload);
      if (res === null) {
        return new Response(null, { status: 202, headers: corsHeaders() });
      }
      return jsonResponse(res);
    } catch (err) {
      console.error(
        JSON.stringify({
          message: "mcp_rpc_internal_error",
          error: err instanceof Error ? err.message : String(err),
        })
      );
      return jsonResponse(
        rpcError(Array.isArray(payload) ? null : payload?.id, -32603, "Internal server error"),
        500
      );
    }
  },
  __resetCacheForTests() {
    cachedBundle = null;
    inflightDatasetPromise = null;
  },
};
