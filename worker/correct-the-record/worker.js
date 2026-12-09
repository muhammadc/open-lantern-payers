/**
 * Cloudflare Worker relay for Open Lantern for Payers "Correct the Record".
 * Accepts accountless form submissions from GitHub Pages and opens a labeled
 * GitHub Issue (`correct-the-record`, `triage`) using a scoped PAT secret.
 */

const REPO_SLUG = "muhammadc/open-lantern-payers";

const ALLOWED_CORRECTION_TYPES = new Set([
  "Updated public Plan-Net FHIR Base URL",
  "New CMS-4208-F2 Bulk FHIR Publish URL",
  "Authentication / Access Posture Change",
  "CMS-0057-F ePA Portal / Hub Update",
  "County Testbed / NPI Reconciliation Question",
  "Add New Health Plan to Cohort",
  "Deep Audit / Public Portal URL",
]);

function corsHeaders(request) {
  const origin = request.headers.get("Origin") || "";
  const allowed =
    origin === "https://muhammadc.github.io" ||
    origin.startsWith("http://localhost:") ||
    origin.startsWith("http://127.0.0.1:");
  return {
    "Access-Control-Allow-Origin": allowed ? origin : "https://muhammadc.github.io",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    Vary: "Origin",
  };
}

function jsonResponse(request, payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      ...corsHeaders(request),
    },
  });
}

function cleanText(val, maxLen) {
  if (typeof val !== "string") return "";
  return val.trim().slice(0, maxLen);
}

function isValidHttpUrl(raw) {
  try {
    const u = new URL(raw);
    return u.protocol === "https:" || u.protocol === "http:";
  } catch {
    return false;
  }
}

async function checkRateLimit(ip) {
  const cache = caches.default;
  const key = new Request(`https://rate-limit.local/ctr/${encodeURIComponent(ip || "unknown")}`);
  const cached = await cache.match(key);
  let count = 0;
  if (cached) {
    const parsed = await cached.json().catch(() => ({ count: 0 }));
    count = Number(parsed.count || 0);
  }
  if (count >= 5) {
    return false;
  }
  await cache.put(
    key,
    new Response(JSON.stringify({ count: count + 1 }), {
      headers: { "Cache-Control": "public, max-age=600" },
    })
  );
  return true;
}

export default {
  async fetch(request, env) {
    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: corsHeaders(request) });
    }

    const url = new URL(request.url);
    if (request.method === "GET" && (url.pathname === "/health" || url.pathname === "/")) {
      return jsonResponse(request, {
        ok: true,
        service: "open-lantern-correct-record",
        configured: Boolean(env.GITHUB_ISSUES_TOKEN),
      });
    }

    if (request.method !== "POST") {
      return jsonResponse(request, { ok: false, error: "Method not allowed." }, 405);
    }

    const contentLength = Number(request.headers.get("Content-Length") || 0);
    if (contentLength > 16384) {
      return jsonResponse(request, { ok: false, error: "Payload too large." }, 413);
    }

    let body;
    try {
      body = await request.json();
    } catch {
      return jsonResponse(request, { ok: false, error: "Invalid JSON body." }, 400);
    }

    // Honeypot check: bots filling hidden field get a silent 200 without creating an issue.
    if (cleanText(body.website, 200)) {
      return jsonResponse(request, { ok: true, ignored: true }, 200);
    }

    const payerOrNpi = cleanText(body.payer_or_npi, 160);
    const displayName = cleanText(body.display_name, 160);
    const correctionType = cleanText(body.correction_type, 120);
    const primaryUrl = cleanText(body.primary_url, 500);
    const details = cleanText(body.details, 4000);
    const contact = cleanText(body.contact, 160);

    if (!payerOrNpi) {
      return jsonResponse(request, { ok: false, error: "Health Plan / Payer ID or NPI is required." }, 400);
    }
    if (!ALLOWED_CORRECTION_TYPES.has(correctionType)) {
      return jsonResponse(request, { ok: false, error: "Please select a valid correction type." }, 400);
    }
    if (!primaryUrl || !isValidHttpUrl(primaryUrl)) {
      return jsonResponse(request, { ok: false, error: "A valid http(s) primary-source verification URL is required." }, 400);
    }
    if (!details || details.length < 10) {
      return jsonResponse(request, { ok: false, error: "Please include at least 10 characters of technical details." }, 400);
    }

    if (!env.GITHUB_ISSUES_TOKEN) {
      return jsonResponse(
        request,
        {
          ok: false,
          error: "Direct submission relay is not configured yet. Please use the GitHub Issues fallback link below.",
        },
        503
      );
    }

    const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";
    const withinLimit = await checkRateLimit(clientIp);
    if (!withinLimit) {
      return jsonResponse(
        request,
        { ok: false, error: "Rate limit reached (max 5 submissions per 10 minutes). Please try again shortly." },
        429
      );
    }

    const titleTarget = displayName ? `${displayName} (${payerOrNpi})` : payerOrNpi;
    const issueTitle = `[Correct the Record]: ${titleTarget}`.slice(0, 200);
    const issueBody = [
      "### Health Plan / Payer ID or NPI",
      payerOrNpi,
      "",
      "### Type of Update / Correction",
      correctionType,
      "",
      "### Primary-Source Verification URL",
      primaryUrl,
      "",
      "### Technical Details / Observed Response",
      details,
      "",
      "### Submitter Contact (Optional)",
      contact || "_Not provided (submitted via accountless web form)_",
      "",
      "---",
      "_Submitted via Open Lantern for Payers accountless web form._",
    ].join("\n");

    const ghResp = await fetch(`https://api.github.com/repos/${REPO_SLUG}/issues`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GITHUB_ISSUES_TOKEN}`,
        Accept: "application/vnd.github+json",
        "User-Agent": "open-lantern-correct-record-worker",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        title: issueTitle,
        body: issueBody,
        labels: ["correct-the-record", "triage"],
      }),
    });

    if (!ghResp.ok) {
      const errText = await ghResp.text().catch(() => "");
      return jsonResponse(
        request,
        {
          ok: false,
          error: `GitHub API rejected issue creation (HTTP ${ghResp.status}). Please use the GitHub Issues fallback link.`,
          detail: errText.slice(0, 200),
        },
        502
      );
    }

    const created = await ghResp.json();
    return jsonResponse(
      request,
      {
        ok: true,
        issue_number: created.number,
        issue_url: created.html_url,
      },
      201
    );
  },
};
