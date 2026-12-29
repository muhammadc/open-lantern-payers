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

const MAX_BODY_BYTES = 16384;

function isAllowedOrigin(origin, allowLocalhost) {
  if (
    origin === "https://payerlantern.org" ||
    origin === "https://www.payerlantern.org" ||
    origin === "https://muhammadc.github.io"
  ) {
    return true;
  }
  if (!allowLocalhost || !origin) return false;
  try {
    const u = new URL(origin);
    return (
      !u.username &&
      !u.password &&
      u.protocol === "http:" &&
      (u.hostname === "localhost" || u.hostname === "127.0.0.1") &&
      u.origin === origin
    );
  } catch {
    return false;
  }
}

function corsHeaders(request, env) {
  const origin = request.headers.get("Origin") || "";
  const allowLocalhost = env && env.ALLOW_LOCALHOST_CORS === "true";
  const allowed = isAllowedOrigin(origin, allowLocalhost);
  return {
    "Access-Control-Allow-Origin": allowed ? origin : "https://payerlantern.org",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    Vary: "Origin",
  };
}

function jsonResponse(request, env, payload, status = 200) {
  return new Response(JSON.stringify(payload), {
    status,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...corsHeaders(request, env),
    },
  });
}

function cleanText(val, maxLen) {
  if (typeof val !== "string") return "";
  return val.trim().slice(0, maxLen);
}

function neutralizeMentions(text) {
  // Prevent GitHub @user / @org/team mention notification spam from bot-authored issues.
  return String(text || "").replace(/(^|[\s(])@([a-zA-Z0-9-]+)/g, "$1@\u200b$2");
}

function escapeFenceText(text) {
  return neutralizeMentions(text).replace(/```/g, "`\u200b``");
}

function isValidPublicHttpUrl(raw) {
  try {
    const u = new URL(raw);
    if (u.protocol !== "https:" && u.protocol !== "http:") return false;
    if (u.username || u.password) return false;
    const host = (u.hostname || "").toLowerCase();
    if (
      !host ||
      host === "localhost" ||
      host === "localhost.localdomain" ||
      host.endsWith(".local") ||
      host.endsWith(".internal")
    ) {
      return false;
    }
    if (
      /^127\./.test(host) ||
      /^10\./.test(host) ||
      /^192\.168\./.test(host) ||
      /^169\.254\./.test(host) ||
      /^172\.(1[6-9]|2\d|3[01])\./.test(host) ||
      /^100\.(6[4-9]|[7-9]\d|1[01]\d|12[0-7])\./.test(host) ||
      /^0\./.test(host)
    ) {
      return false;
    }
    if (host.includes(":")) {
      const bare = host.replace(/^\[|\]$/g, "");
      if (
        bare === "::" ||
        bare === "::1" ||
        /^0*:0*:0*:0*:0*:0*:0*:[01]$/.test(bare) ||
        bare.startsWith("::ffff:") ||
        /^0*:0*:0*:0*:0*:ffff:/.test(bare) ||
        bare.startsWith("fe8") ||
        bare.startsWith("fe9") ||
        bare.startsWith("fea") ||
        bare.startsWith("feb") ||
        bare.startsWith("fc") ||
        bare.startsWith("fd") ||
        bare.startsWith("ff") ||
        bare.startsWith("2002:") ||
        bare.startsWith("2001:db8:") ||
        bare.startsWith("100:")
      ) {
        return false;
      }
    }
    return true;
  } catch {
    return false;
  }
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

async function checkRateLimit(ip, env) {
  if (env && env.RATE_LIMITER && typeof env.RATE_LIMITER.limit === "function") {
    const { success } = await env.RATE_LIMITER.limit({ key: `ctr:${ip || "unknown"}` });
    return Boolean(success);
  }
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
      return new Response(null, { status: 204, headers: corsHeaders(request, env) });
    }

    const url = new URL(request.url);
    if (request.method === "GET" && (url.pathname === "/health" || url.pathname === "/")) {
      return jsonResponse(request, env, {
        ok: true,
        service: "open-lantern-correct-record",
      });
    }

    if (request.method !== "POST") {
      return jsonResponse(request, env, { ok: false, error: "Method not allowed." }, 405);
    }

    const bounded = await readBoundedText(request, MAX_BODY_BYTES);
    if (bounded.tooLarge) {
      return jsonResponse(request, env, { ok: false, error: "Payload too large." }, 413);
    }

    let body;
    try {
      body = JSON.parse(bounded.text);
      if (!body || typeof body !== "object" || Array.isArray(body)) {
        throw new Error("Expected JSON object");
      }
    } catch {
      return jsonResponse(request, env, { ok: false, error: "Invalid JSON body." }, 400);
    }

    // Honeypot check: bots filling hidden field get a silent 200 without creating an issue.
    if (cleanText(body.website, 200)) {
      return jsonResponse(request, env, { ok: true, ignored: true }, 200);
    }

    const payerOrNpi = cleanText(body.payer_or_npi, 160);
    const displayName = cleanText(body.display_name, 160);
    const correctionType = cleanText(body.correction_type, 120);
    const primaryUrl = cleanText(body.primary_url, 500);
    const details = cleanText(body.details, 4000);
    const contact = cleanText(body.contact, 160);

    if (!payerOrNpi) {
      return jsonResponse(request, env, { ok: false, error: "Health Plan / Payer ID or NPI is required." }, 400);
    }
    if (!ALLOWED_CORRECTION_TYPES.has(correctionType)) {
      return jsonResponse(request, env, { ok: false, error: "Please select a valid correction type." }, 400);
    }
    if (!primaryUrl || !isValidPublicHttpUrl(primaryUrl)) {
      return jsonResponse(
        request,
        env,
        { ok: false, error: "A valid public http(s) primary-source verification URL is required." },
        400
      );
    }
    if (!details || details.length < 10) {
      return jsonResponse(
        request,
        env,
        { ok: false, error: "Please include at least 10 characters of technical details." },
        400
      );
    }

    if (!env.GITHUB_ISSUES_TOKEN) {
      return jsonResponse(
        request,
        env,
        {
          ok: false,
          error: "Direct submission relay is not configured yet. Please use the GitHub Issues fallback link below.",
        },
        503
      );
    }

    const clientIp = request.headers.get("CF-Connecting-IP") || "unknown";
    const withinLimit = await checkRateLimit(clientIp, env);
    if (!withinLimit) {
      return jsonResponse(
        request,
        env,
        { ok: false, error: "Rate limit reached (max 5 submissions per 10 minutes). Please try again shortly." },
        429
      );
    }

    const safeTitleTarget = neutralizeMentions(
      (displayName ? `${displayName} (${payerOrNpi})` : payerOrNpi).replace(/[\r\n]+/g, " ")
    );
    const issueTitle = `[Correct the Record]: ${safeTitleTarget}`.slice(0, 200);
    const issueBody = [
      "### Health Plan / Payer ID or NPI",
      "```text",
      escapeFenceText(payerOrNpi),
      "```",
      "",
      "### Type of Update / Correction",
      correctionType,
      "",
      "### Primary-Source Verification URL",
      `<${primaryUrl.replace(/[<>]/g, "")}>`,
      "",
      "### Technical Details / Observed Response",
      "```text",
      escapeFenceText(details),
      "```",
      "",
      "### Submitter Contact (Optional)",
      contact ? `\`\`\`text\n${escapeFenceText(contact)}\n\`\`\`` : "_Not provided (submitted via accountless web form)_",
      "",
      "---",
      "_Submitted via Open Lantern for Payers accountless web form._",
    ].join("\n");

    let ghResp;
    try {
      ghResp = await fetch(`https://api.github.com/repos/${REPO_SLUG}/issues`, {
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
    } catch (err) {
      console.error(
        JSON.stringify({
          message: "github_issue_fetch_failed",
          error: err instanceof Error ? err.message : String(err),
        })
      );
      return jsonResponse(
        request,
        env,
        {
          ok: false,
          error: "Could not reach GitHub API. Please use the GitHub Issues fallback link.",
        },
        502
      );
    }

    if (!ghResp.ok) {
      console.error(
        JSON.stringify({
          message: "github_issue_rejected",
          status: ghResp.status,
        })
      );
      return jsonResponse(
        request,
        env,
        {
          ok: false,
          error: `GitHub API rejected issue creation (HTTP ${ghResp.status}). Please use the GitHub Issues fallback link.`,
        },
        502
      );
    }

    const created = await ghResp.json();
    return jsonResponse(
      request,
      env,
      {
        ok: true,
        issue_number: created.number,
        issue_url: created.html_url,
      },
      201
    );
  },
};

