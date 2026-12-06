/* Open Lantern for Payers — Interactive Static Explorer (Zero Runtime Dependencies) */

(function () {
  "use strict";

  // Canonical 12x8 equal-square US tile grid coordinates: [code, name, col, row]
  const US_STATES = [
    ["AK", "Alaska", 1, 1], ["ME", "Maine", 12, 1],
    ["VT", "Vermont", 11, 2], ["NH", "New Hampshire", 12, 2],
    ["WA", "Washington", 2, 3], ["ID", "Idaho", 3, 3], ["MT", "Montana", 4, 3], ["ND", "North Dakota", 5, 3],
    ["MN", "Minnesota", 6, 3], ["WI", "Wisconsin", 7, 3], ["MI", "Michigan", 9, 3], ["NY", "New York", 10, 3],
    ["MA", "Massachusetts", 11, 3], ["RI", "Rhode Island", 12, 3],
    ["OR", "Oregon", 2, 4], ["NV", "Nevada", 3, 4], ["WY", "Wyoming", 4, 4], ["SD", "South Dakota", 5, 4],
    ["IA", "Iowa", 6, 4], ["IL", "Illinois", 7, 4], ["IN", "Indiana", 8, 4], ["OH", "Ohio", 9, 4],
    ["PA", "Pennsylvania", 10, 4], ["NJ", "New Jersey", 11, 4], ["CT", "Connecticut", 12, 4],
    ["CA", "California", 2, 5], ["UT", "Utah", 3, 5], ["CO", "Colorado", 4, 5], ["NE", "Nebraska", 5, 5],
    ["MO", "Missouri", 6, 5], ["KY", "Kentucky", 7, 5], ["WV", "West Virginia", 8, 5], ["VA", "Virginia", 9, 5],
    ["MD", "Maryland", 10, 5], ["DE", "Delaware", 11, 5],
    ["AZ", "Arizona", 3, 6], ["NM", "New Mexico", 4, 6], ["KS", "Kansas", 5, 6], ["AR", "Arkansas", 6, 6],
    ["TN", "Tennessee", 7, 6], ["NC", "North Carolina", 8, 6], ["SC", "South Carolina", 9, 6], ["DC", "District of Columbia", 10, 6],
    ["OK", "Oklahoma", 5, 7], ["LA", "Louisiana", 6, 7], ["MS", "Mississippi", 7, 7], ["AL", "Alabama", 8, 7], ["GA", "Georgia", 9, 7],
    ["HI", "Hawaii", 1, 8], ["TX", "Texas", 5, 8], ["FL", "Florida", 10, 8],
  ];
  const US_STATES_ALPHA = [...US_STATES].sort((a, b) => a[1].localeCompare(b[1]));

  const state = {
    data: null,
    activeView: "readiness",
    postureFilter: "ALL",
    segmentFilter: "ALL",
    payerSearch: "",
    selectedPayerId: null,
    selectedFinderPayerId: "uhc-optum",
    selectedState: "ALL",
    typeaheadQuery: "",
    typeaheadIndex: -1,
    payerMix: [],
    expCounty: "ALL",
    expTier: "ALL",
    expIssue: "ALL",
    expSearch: "",
    epaTierFilter: "ALL",
    epaSearch: "",
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtInt(n) {
    return n == null ? "—" : Number(n).toLocaleString("en-US");
  }

  function postureBadge(code) {
    const cls = "badge-" + String(code || "a0").toLowerCase();
    return `<span class="badge ${cls}">${esc(code)}</span>`;
  }

  function livenessBadge(code) {
    const cls = "badge-" + String(code || "l1").toLowerCase();
    return `<span class="badge ${cls}">${esc(code)}</span>`;
  }

  function buildCorrectRecordUrl(payer) {
    const slug = (state.data && state.data.repo_slug) || "muhammadc/open-lantern-payers";
    const base = `https://github.com/${slug}/issues/new`;
    const params = new URLSearchParams({
      template: "correct-the-record.yml",
      labels: "correct-the-record,triage",
    });
    if (payer) {
      params.set("title", `[Correct the Record]: ${payer.display_name} (${payer.payer_id})`);
      params.set("payer_or_npi", payer.payer_id);
      if (payer.plannet_base_url || payer.developer_portal_url) {
        params.set("primary_url", payer.plannet_base_url || payer.developer_portal_url);
      }
      params.set(
        "details",
        `Observed posture: ${payer.access_posture} (${payer.access_posture_label})\nObserved /metadata status: ${payer.metadata_http_status ?? "none"}\nObserved search status: ${payer.smoke_http_status ?? "none"}\n\nPlease describe the updated public Plan-Net endpoint or correction:`
      );
    }
    return `${base}?${params.toString()}`;
  }

  function safeGetStorage(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (_) {
      return null;
    }
  }

  function safeSetStorage(key, val) {
    try {
      window.localStorage.setItem(key, val);
    } catch (_) {
      /* Storage disabled (private mode / sandboxed iframe) — keep in-memory theme */
    }
  }

  function initTheme() {
    const saved = safeGetStorage("olp-theme");
    let initial = document.documentElement.getAttribute("data-theme");
    if (saved === "dark" || saved === "light") {
      initial = saved;
    } else if (initial !== "dark" && initial !== "light") {
      const prefersDark =
        window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
      initial = prefersDark ? "dark" : "light";
    }
    applyTheme(initial);
    const btn = $("#btn-theme-toggle");
    if (btn) {
      btn.addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme") || "light";
        const next = cur === "dark" ? "light" : "dark";
        safeSetStorage("olp-theme", next);
        applyTheme(next);
      });
    }
  }

  function applyTheme(theme) {
    const resolved = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", resolved);
    if (document.body) {
      document.body.setAttribute("data-theme", resolved);
    }
    const btn = $("#btn-theme-toggle");
    if (btn) {
      btn.textContent = resolved === "dark" ? "Light" : "Dark";
      btn.setAttribute("aria-pressed", String(resolved === "dark"));
    }
  }

  function switchView(viewName, pushHash = true) {
    const aliasMap = {
      epa: "payers",
      plannet: "payers",
      scorecard: "payers",
      matrix: "payers",
      counties: "research",
      explorer: "research",
      opendata: "research",
      "find-my-payer": "readiness",
    };
    const normalized = aliasMap[viewName] || viewName;
    const valid = ["readiness", "payers", "research"];
    const target = valid.includes(normalized) ? normalized : "readiness";
    state.activeView = target;

    $$(".nav-tab").forEach((btn) => {
      const isMatch = btn.dataset.view === target;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-selected", String(isMatch));
    });

    $$(".view-panel").forEach((panel) => {
      const isMatch = panel.id === `view-${target}`;
      panel.hidden = !isMatch;
      panel.classList.toggle("active", isMatch);
    });

    if (pushHash && window.location.hash !== `#${target}`) {
      history.replaceState(null, "", `#${target}`);
    }
  }

  function formatDaysPrefix(targetIso) {
    const targetMs = Date.parse(targetIso);
    const nowMs = Date.now();
    const diffMs = targetMs - nowMs;
    if (Number.isNaN(targetMs)) return `<span>—</span>`;
    if (diffMs > 0) {
      const days = Math.ceil(diffMs / (1000 * 60 * 60 * 24));
      return `<span class="ribbon-days">${fmtInt(days)} ${days === 1 ? "day" : "days"} until</span>`;
    }
    const elapsedDays = Math.floor(Math.abs(diffMs) / (1000 * 60 * 60 * 24));
    return `<span class="ribbon-days">In effect (${fmtInt(elapsedDays)} days) ·</span>`;
  }

  let countdownTimerId = null;

  function updateCountdownClocks() {
    $$("[data-countdown-target]").forEach((el) => {
      el.innerHTML = formatDaysPrefix(el.dataset.countdownTarget);
    });
  }

  function renderComplianceCountdowns() {
    const strip = $("#compliance-countdown-strip");
    if (!strip || !state.data || !state.data.regulatory_deadlines) return;
    const milestones = state.data.regulatory_deadlines.milestones || [];
    const kindClass = {
      upcoming_urgent: "urgent",
      upcoming: "upcoming",
      proposed: "proposed",
      in_effect: "in-effect",
    };

    strip.innerHTML = milestones
      .map((m) => {
        const cls = kindClass[m.status_kind] || "upcoming";
        const primaryLink =
          (m.links || []).find((l) => (l.url || "").includes("federalregister.gov")) || (m.links || [])[0];
        const linkHtml = primaryLink
          ? `<a class="ribbon-link" href="${esc(primaryLink.url)}" target="_blank" rel="noopener">Rule &nearr;</a>`
          : "";
        const eventTitle = m.clear_event_title || m.title;
        const subText = m.plain_subtitle || m.title;
        return `
        <article class="ribbon-cell ${cls}">
          <div class="ribbon-meta">
            <span>${esc(m.deadline_label)} · ${esc(m.rule_code)}</span>
            ${linkHtml}
          </div>
          <div class="ribbon-headline">
            <span class="ribbon-clock" data-countdown-target="${esc(m.target_utc)}">${formatDaysPrefix(m.target_utc)}</span>
            <span class="ribbon-event">${esc(eventTitle)}</span>
          </div>
          <div class="ribbon-sub">${esc(subText)}</div>
        </article>`;
      })
      .join("");

    const scopeBody = $("#reg-scope-body");
    if (scopeBody) {
      scopeBody.innerHTML = `
        <div class="reg-scope-grid">
          ${milestones
            .map((m) => {
              const linksHtml = (m.links || [])
                .map((lnk) => `<a href="${esc(lnk.url)}" target="_blank" rel="noopener">${esc(lnk.label)} &nearr;</a>`)
                .join("");
              return `
              <div class="reg-scope-item">
                <h4>${esc(m.rule_code)} · ${esc(m.deadline_label)}</h4>
                <p>${esc(m.scope_summary)}</p>
                <div class="payer-seg-sub" style="margin-bottom:6px">${esc(m.cfr_citation)}</div>
                <div class="reg-scope-links">${linksHtml}</div>
              </div>`;
            })
            .join("")}
        </div>`;
    }

    if (countdownTimerId) clearInterval(countdownTimerId);
    countdownTimerId = setInterval(updateCountdownClocks, 3600000);
  }

  function wfBadge(status) {
    const map = {
      documented_ig: ["Docs Pub.", "wf-doc", "Explicitly documented in public developer portal (registration required for tokens)"],
      preview_hub: ["Preview", "wf-preview", "Preview / FHIR Hub documented; production plan/CPT scope undisclosed"],
      coming_soon: ["Coming Soon", "wf-preview", "Listed as Coming Soon on public developer portal"],
      partial_deferred: ["Deferred", "wf-partial", "Explicitly deferred or partial in public developer portal"],
      active_portal: ["Portal / 278", "wf-rx", "Legacy provider portal (e.g., Availity) or X12 278 fallback"],
      separate_pbm_ncpdp: ["NCPDP Rx", "wf-rx", "Pharmacy/Part D drugs are excluded from CMS-0057-F and route via separate PBM/NCPDP SCRIPT rails"],
      undisclosed: ["Undisclosed", "wf-none", "Not disclosed in public unauthenticated developer documentation"],
    };
    const [label, cls, title] = map[status] || ["Undisclosed", "wf-none", "Undisclosed publicly"];
    return `<span class="wf-badge ${cls}" title="${esc(title)}">${esc(label)}</span>`;
  }

  function harveyBallSvg(level) {
    // 5-state McKinsey Harvey Ball: 0 (0%), 1 (25%), 2 (50%), 3 (75%), 4 (100%)
    if (level >= 4) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="var(--a3-ink)" stroke="var(--a3-ink)" stroke-width="1.4"/></svg>`;
    }
    if (level === 3) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--a3-ink)" stroke-width="1.4"/><path d="M8 8 L8 1.5 A6.5 6.5 0 1 1 1.5 8 Z" fill="var(--a3-ink)"/></svg>`;
    }
    if (level === 2) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--a3-ink)" stroke-width="1.4"/><path d="M8 1.5 A6.5 6.5 0 0 1 8 14.5 Z" fill="var(--a3-ink)"/></svg>`;
    }
    if (level === 1) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--a2-ink)" stroke-width="1.4"/><path d="M8 8 L8 1.5 A6.5 6.5 0 0 1 14.5 8 Z" fill="var(--a2-ink)"/></svg>`;
    }
    return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--border-strong)" stroke-width="1.4"/></svg>`;
  }

  function wfMiniStrip(wf) {
    const w = wf || {};
    const vals = [w.crd, w.dtr, w.pas_submit, w.pas_updates_push];
    const docsCount = vals.filter((s) => s === "documented_ig").length;
    const previewCount = vals.filter((s) => s === "preview_hub" || s === "coming_soon" || s === "partial_deferred").length;

    let level = 0;
    let cls = "is-empty";
    let label = "0/4";
    if (docsCount >= 4) {
      level = 4;
      cls = "is-full";
      label = "4/4 Docs";
    } else if (docsCount === 3) {
      level = 3;
      cls = "is-threeq";
      label = "3/4 Docs";
    } else if (docsCount === 2) {
      level = 2;
      cls = "is-half";
      label = "2/4 Docs";
    } else if (docsCount === 1) {
      level = 1;
      cls = "is-quarter";
      label = "1/4 Docs";
    } else if (previewCount > 0) {
      level = 1;
      cls = "is-quarter";
      label = "Preview";
    }

    const fmtOne = (s) =>
      s === "documented_ig"
        ? "Docs Pub."
        : s === "preview_hub"
        ? "Preview"
        : s === "coming_soon"
        ? "Coming Soon"
        : s === "partial_deferred"
        ? "Deferred"
        : "Undisclosed";
    const tip = `CRD: ${fmtOne(w.crd)} · DTR: ${fmtOne(w.dtr)} · PAS Submit: ${fmtOne(w.pas_submit)} · PAS Push: ${fmtOne(w.pas_updates_push)}`;
    return `<span class="harvey-single ${cls}" title="${esc(tip)}">${harveyBallSvg(level)}<span class="harvey-lbl">${label}</span></span>`;
  }

  function umTagsHtml(epa) {
    const shortList = (epa && Array.isArray(epa.delegated_um_short) && epa.delegated_um_short.length)
      ? epa.delegated_um_short
      : ["Undisclosed"];
    return `<div class="um-tags">${shortList
      .map((t) => `<span class="um-tag ${t === "Undisclosed" ? "muted" : ""}">${esc(t)}</span>`)
      .join("")}</div>`;
  }

  function shortScopeLabel(epa) {
    const tier = (epa || {}).disclosure_tier;
    if (tier === "fhir_documented") return `<span class="wf-badge wf-doc">Docs · No CPT List</span>`;
    if (tier === "preview_documented") return `<span class="wf-badge wf-preview">Preview Only</span>`;
    return `<span class="wf-badge wf-none">Undisclosed</span>`;
  }

  function openPayerDrawer(p) {
    if (!p) return;
    const epa = p.epa_depth || {};
    const wf = epa.workflows || {};
    const tracked = state.payerMix.includes(p.payer_id);
    const issueUrl = buildCorrectRecordUrl(p);
    const aliases = (epa.aliases || []).join(", ");

    $("#drawer-kicker").textContent = `${p.segment} · ${epa.footprint_label || "United States"}`;
    $("#drawer-title").textContent = p.display_name;
    $("#drawer-subtitle").textContent = `${p.parent_org}${aliases ? " · Also: " + aliases : ""}`;

    const resPills = (state.data.plannet_resources || [])
      .map((r) => {
        const ok = p.resource_matrix && p.resource_matrix[r];
        return `<span class="res-pill ${ok ? "present" : "missing"}">${ok ? "✓" : "–"} ${esc(r)}</span>`;
      })
      .join("");

    $("#drawer-body").innerHTML = `
      <div class="drawer-badges">
        <span class="badge ${epa.disclosure_tier === "fhir_documented" ? "badge-a3" : epa.disclosure_tier === "preview_documented" ? "badge-a2" : "badge-a0"}">${esc(epa.disclosure_tier_label || "Undisclosed Publicly")}</span>
        ${postureBadge(p.access_posture)}
        <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" id="drawer-track-btn">
          ${tracked ? "✓ In My Payer Mix" : "+ Track in My Mix"}
        </button>
      </div>

      <details class="drawer-section" open>
        <summary><span>1. 6-Workflow ePA Readiness Breakdown</span><span class="accordion-hint">CMS-0057-F</span></summary>
        <div class="drawer-section-body">
          <div class="table-wrap">
            <table class="data-table">
              <tbody>
                <tr><td><strong>CRD</strong> <span class="payer-seg-sub">(CDS Hooks)</span></td><td class="num">${wfBadge(wf.crd)}</td></tr>
                <tr><td><strong>DTR</strong> <span class="payer-seg-sub">(SMART Questionnaires)</span></td><td class="num">${wfBadge(wf.dtr)}</td></tr>
                <tr><td><strong>PAS Submit</strong> <span class="payer-seg-sub">(Claim/$submit)</span></td><td class="num">${wfBadge(wf.pas_submit)}</td></tr>
                <tr><td><strong>PAS Push / Upd</strong> <span class="payer-seg-sub">($inquire / Sub)</span></td><td class="num">${wfBadge(wf.pas_updates_push)}</td></tr>
                <tr><td><strong>Portal / X12 278</strong> <span class="payer-seg-sub">(Fallback)</span></td><td class="num">${wfBadge(wf.portal_x12_fallback)}</td></tr>
                <tr><td><strong>Pharmacy Rx</strong> <span class="payer-seg-sub">(NCPDP · Exempt)</span></td><td class="num">${wfBadge(wf.pharmacy_rx_epa)}</td></tr>
              </tbody>
            </table>
          </div>
        </div>
      </details>

      <details class="drawer-section" open>
        <summary><span>2. Plan / LOB &amp; CPT Procedure Scope</span><span class="accordion-hint">Scope Audit</span></summary>
        <div class="drawer-section-body">
          <div class="dossier-kv" style="margin-bottom:10px">
            <div class="kv-item"><div class="kv-k">Plan Scope on FHIR</div><div class="kv-v">${esc(epa.lob_scope_disclosure || "Undisclosed")}</div></div>
            <div class="kv-item"><div class="kv-k">Specialty / CPT List</div><div class="kv-v">${esc(epa.specialty_procedure_disclosure || "Undisclosed")}</div></div>
          </div>
          <div style="margin-bottom:6px"><strong>CMS-0057-F Mandated LOBs:</strong> ${esc((epa.mandated_lobs || []).join(", ") || "—")}</div>
          <div><strong>Exempt / Separate LOBs:</strong> ${esc((epa.exempt_lobs || []).join(", ") || "—")}</div>
        </div>
      </details>

      <details class="drawer-section" open>
        <summary><span>3. Delegated UM Carve-Outs &amp; Verification Notes</span><span class="accordion-hint">Routing Risk</span></summary>
        <div class="drawer-section-body">
          <div style="margin-bottom:8px">${umTagsHtml(epa)}</div>
          <p class="dossier-notes" style="margin-top:0">${esc(epa.delegated_um_carveouts || "Undisclosed in public FHIR docs.")}</p>
          <p class="dossier-notes" style="margin-bottom:0">${esc(epa.evidence_notes || "")}</p>
        </div>
      </details>

      <details class="drawer-section">
        <summary><span>4. Live Public FHIR Plan-Net Telemetry</span><span class="accordion-hint">${esc(p.access_posture)} · ${p.plannet_resources_declared}/8 Res</span></summary>
        <div class="drawer-section-body">
          <div class="dossier-kv">
            <div class="kv-item"><div class="kv-k">/metadata HTTP</div><div class="kv-v">${p.metadata_http_status ?? "Portal-Gated"} (${p.metadata_latency_ms != null ? p.metadata_latency_ms + " ms" : "—"})</div></div>
            <div class="kv-item"><div class="kv-k">Live Search / Pagination</div><div class="kv-v">HTTP ${p.smoke_http_status ?? "—"} · ${esc(p.pagination_status)}</div></div>
            <div class="kv-item"><div class="kv-k">FHIR Server</div><div class="kv-v">${esc(p.software_name || "Undisclosed")}</div></div>
            <div class="kv-item"><div class="kv-k">CMS-4208-F2 Bulk</div><div class="kv-v">${esc(p.bulk_publish_evidence)}</div></div>
          </div>
          <div class="pill-grid">${resPills}</div>
          <div class="dossier-url" style="margin-bottom:0">
            <div><strong>Base URL:</strong> ${esc(p.plannet_base_url || "None published (portal gated)")}</div>
            <div><strong>SHA-256:</strong> ${esc(p.metadata_sha256 ? p.metadata_sha256.slice(0, 24) + "…" : "—")}</div>
          </div>
        </div>
      </details>
    `;

    $("#drawer-footer").innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${epa.evidence_url ? `<a class="btn btn-primary btn-sm" href="${esc(epa.evidence_url)}" target="_blank" rel="noopener">Primary Evidence &nearr;</a>` : ""}
        <a class="btn btn-outline btn-sm" href="${esc(p.developer_portal_url)}" target="_blank" rel="noopener">Developer Portal &nearr;</a>
      </div>
      <a class="btn btn-ghost btn-sm" href="${esc(issueUrl)}" target="_blank" rel="noopener">Correct the Record &rarr;</a>
    `;

    const dTrack = $("#drawer-track-btn");
    if (dTrack) {
      dTrack.addEventListener("click", () => {
        togglePayerMix(p.payer_id);
        openPayerDrawer(p);
      });
    }

    $("#payer-drawer-backdrop").hidden = false;
  }

  function closePayerDrawer() {
    const bd = $("#payer-drawer-backdrop");
    if (bd) bd.hidden = true;
  }

  function openEpaPayerModal(p) {
    openPayerDrawer(p);
  }

  function loadPayerMix() {
    const raw = safeGetStorage("olp-payer-mix");
    if (!raw) return;
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        state.payerMix = parsed.filter((id) => typeof id === "string");
      }
    } catch (_) {}
  }

  function savePayerMix() {
    safeSetStorage("olp-payer-mix", JSON.stringify(state.payerMix));
  }

  function togglePayerMix(payerId) {
    if (!payerId) return;
    const idx = state.payerMix.indexOf(payerId);
    if (idx >= 0) {
      state.payerMix.splice(idx, 1);
    } else {
      state.payerMix.push(payerId);
    }
    savePayerMix();
    renderTopPayers();
    renderStateResults();
    renderEpaView();
    renderPayerMix();
  }

  function payerStates(p) {
    return (p.epa_depth && Array.isArray(p.epa_depth.states) ? p.epa_depth.states : ["NATIONAL"]);
  }

  function payerMatchesState(p, stateCode) {
    if (!stateCode || stateCode === "ALL") return true;
    const st = payerStates(p);
    return st.includes("NATIONAL") || st.includes(stateCode);
  }

  function isRegionalMatch(p, stateCode) {
    if (!stateCode || stateCode === "ALL") return false;
    const st = payerStates(p);
    return !st.includes("NATIONAL") && st.includes(stateCode);
  }

  function stateNameFor(code) {
    const m = US_STATES.find((s) => s[0] === code);
    return m ? m[1] : code;
  }

  function statePayerCounts(stCode) {
    const all = state.data ? state.data.payers : [];
    let regional = 0;
    let national = 0;
    for (const p of all) {
      if (isRegionalMatch(p, stCode)) regional += 1;
      else if (payerMatchesState(p, stCode)) national += 1;
    }
    return { total: regional + national, regional, national };
  }

  function updateTileCallout(hoverCode = null) {
    const el = $("#us-tile-callout");
    if (!el || !state.data) return;
    const target = hoverCode || (state.selectedState !== "ALL" ? state.selectedState : null);
    if (!target) {
      el.innerHTML = `Click any state square below to view monitored health plans active in that market.`;
      return;
    }
    const counts = statePayerCounts(target);
    const regionalText = counts.regional > 0 ? `${counts.regional} regional + ${counts.national} national` : `${counts.national} national plans`;
    const verb = hoverCode && hoverCode !== state.selectedState ? "Click to filter:" : "Selected market:";
    el.innerHTML = `${verb} <strong>${esc(stateNameFor(target))} (${esc(target)})</strong> — <strong>${counts.total}</strong> monitored payers (${regionalText}).`;
  }

  function renderUsTileMap() {
    const mapEl = $("#us-tile-map");
    if (!mapEl || !state.data) return;

    mapEl.innerHTML = US_STATES.map(([code, name, col, row]) => {
      const counts = statePayerCounts(code);
      const cls = [
        "us-tile",
        counts.regional > 0 ? "has-regional" : "national-only",
        state.selectedState === code ? "selected" : "",
      ]
        .filter(Boolean)
        .join(" ");
      const tip = `${name} (${code}) — ${counts.total} monitored payers (${counts.regional} regional, ${counts.national} national). Click to inspect.`;
      return `<button type="button" class="${cls}" data-tile-state="${code}" style="grid-column:${col};grid-row:${row}" title="${esc(tip)}" aria-label="${esc(tip)}" aria-pressed="${state.selectedState === code}">${code}</button>`;
    }).join("");

    mapEl.querySelectorAll("[data-tile-state]").forEach((btn) => {
      const st = btn.dataset.tileState;
      btn.addEventListener("mouseenter", () => updateTileCallout(st));
      btn.addEventListener("focus", () => updateTileCallout(st));
      btn.addEventListener("mouseleave", () => updateTileCallout(null));
      btn.addEventListener("blur", () => updateTileCallout(null));
      btn.addEventListener("click", () => {
        setSelectedState(state.selectedState === st ? "ALL" : st);
      });
    });

    updateTileCallout(null);
  }

  function searchPayersTypeahead(query) {
    const q = (query || "").trim().toLowerCase();
    const all = state.data ? state.data.payers : [];
    const matchedState = US_STATES.find(
      (s) => s[0].toLowerCase() === q || s[1].toLowerCase() === q
    );

    const scored = [];
    for (const p of all) {
      const epa = p.epa_depth || {};
      const aliases = epa.aliases || [];
      const states = payerStates(p);
      let score = 0;

      if (!q) {
        if (state.selectedState !== "ALL") {
          if (!payerMatchesState(p, state.selectedState)) continue;
          score = isRegionalMatch(p, state.selectedState) ? 100 : 60;
        } else {
          score = epa.is_top_payer ? 80 - (epa.top_rank || 20) : 20;
        }
      } else {
        const dn = p.display_name.toLowerCase();
        const po = (p.parent_org || "").toLowerCase();
        const pid = p.payer_id.toLowerCase();
        const aliasHit = aliases.find((a) => a.toLowerCase().includes(q));
        const aliasStarts = aliases.find((a) => a.toLowerCase().startsWith(q));
        const um = (epa.delegated_um_carveouts || "").toLowerCase();
        const fp = (epa.footprint_label || "").toLowerCase();

        if (dn.startsWith(q) || pid.startsWith(q) || aliasStarts) score += 120;
        else if (dn.includes(q) || po.includes(q) || aliasHit) score += 90;
        if (matchedState && (states.includes(matchedState[0]) || states.includes("NATIONAL"))) {
          score += states.includes(matchedState[0]) ? 110 : 50;
        }
        if (um.includes(q) || fp.includes(q)) score += 60;
      }

      if (score > 0) {
        scored.push({ payer: p, score });
      }
    }

    scored.sort(
      (a, b) =>
        b.score - a.score ||
        ((a.payer.epa_depth || {}).top_rank || 99) - ((b.payer.epa_depth || {}).top_rank || 99)
    );
    return scored.slice(0, 8).map((x) => x.payer);
  }

  function renderReadinessLanding() {
    if (!state.data || !state.data.epa_audit) return;
    const sum = state.data.epa_audit.summary;
    const h = state.data.headline;

    const heroCnt = $("#hero-payer-count");
    if (heroCnt) heroCnt.textContent = String(h.total_payers_audited);
    const allBtn = $("#btn-view-all-epa");
    if (allBtn) allBtn.innerHTML = `All ${h.total_payers_audited} Payers &rarr;`;
    const tabPayers = $("#tab-payers");
    if (tabPayers) tabPayers.textContent = `All ${h.total_payers_audited} Payers`;
    const epaHead = $("#epa-view-heading");
    if (epaHead) epaHead.textContent = `All ${h.total_payers_audited} Health Plans — ePA & FHIR Directory Ledger`;
    const chipAll = $("#chip-epa-all");
    if (chipAll) chipAll.textContent = `All ${h.total_payers_audited}`;

    const summaryLine = $("#readiness-summary-line");
    if (summaryLine) {
      summaryLine.innerHTML =
        `<strong>${sum.fhir_docs_published}/${sum.total_payers}</strong> public FHIR ePA docs · ` +
        `<strong>${sum.machine_readable_cpt_disclosed}/${sum.total_payers}</strong> public FHIR CPT lists · ` +
        `<strong>${h.open_data_payers}/${h.total_payers_audited}</strong> open Plan-Net FHIR APIs. Click any row for the full dossier.`;
    }

    const legendEl = $("#harvey-legend-bar");
    if (legendEl) {
      legendEl.innerHTML =
        `<span class="harvey-legend-item">${harveyBallSvg(4)} 4/4 Docs</span>` +
        `<span class="harvey-legend-item">${harveyBallSvg(3)} 3/4 Docs</span>` +
        `<span class="harvey-legend-item">${harveyBallSvg(2)} 2/4 Docs</span>` +
        `<span class="harvey-legend-item">${harveyBallSvg(1)} Preview / 1/4</span>` +
        `<span class="harvey-legend-item">${harveyBallSvg(0)} 0/4 Undisclosed</span>`;
    }

    const explainerEl = $("#epa-explainer-body");
    if (explainerEl) {
      explainerEl.innerHTML = `
        <div class="explainer-flow">
          <div class="explainer-step">
            <div class="explainer-step-num">Step 1 · CRD</div>
            <h4>Coverage Requirements Discovery</h4>
            <p>Real-time CDS Hooks check at order entry: asks the payer whether prior authorization is required for this patient, plan, and CPT/HCPCS code.</p>
          </div>
          <div class="explainer-step">
            <div class="explainer-step-num">Step 2 · DTR</div>
            <h4>Documentation Templates &amp; Rules</h4>
            <p>Pulls payer-specific FHIR Questionnaires &amp; CQL rules so clinical evidence can be auto-populated from the chart before submitting.</p>
          </div>
          <div class="explainer-step">
            <div class="explainer-step-num">Step 3 · PAS Submit</div>
            <h4>Prior Authorization Support</h4>
            <p>Submits the structured medical prior authorization request via FHIR <code>Claim/$submit</code> (mapped to X12 278) for near-real-time or pended determination.</p>
          </div>
          <div class="explainer-step">
            <div class="explainer-step-num">Step 4 · PAS Push / Upd</div>
            <h4>Status, Inquiries &amp; Updates</h4>
            <p>Handles pended decisions via FHIR Subscriptions (push notifications), <code>$inquire</code> status polling, and authorization updates or cancellations.</p>
          </div>
        </div>
        <div class="explainer-non0057">
          <div class="explainer-note-box">
            <strong>5. Portal / X12 278 Fallback (Outside FHIR):</strong> Legacy provider portals (Availity, NaviNet) and delegated UM vendor portals (EviCore, Carelon, Evolent) remain required where FHIR endpoints or carve-out specialties are not live.
          </div>
          <div class="explainer-note-box">
            <strong>6. Pharmacy / Rx ePA (Excluded from CMS-0057-F):</strong> Retail &amp; Part D prescription drugs route via <strong>NCPDP SCRIPT</strong> / PBM rails — not CMS-0057-F medical FHIR APIs. Commercial ERISA plans are also exempt from CMS-0057-F.
          </div>
        </div>`;
    }

    const sel = $("#find-state-select");
    if (sel && sel.options.length <= 1) {
      sel.innerHTML =
        `<option value="ALL">All US States</option>` +
        US_STATES_ALPHA.map((s) => `<option value="${s[0]}">${s[1]} (${s[0]})</option>`).join("");
    }

    renderUsTileMap();
    renderTopPayers();
    renderStateResults();
    renderPayerMix();
  }

  function setSelectedState(stCode) {
    state.selectedState = stCode || "ALL";
    const sel = $("#find-state-select");
    if (sel) sel.value = state.selectedState;
    renderUsTileMap();
    renderStateResults();
  }

  function bindPayerTableEvents(container) {
    if (!container) return;
    container.querySelectorAll("tr.clickable[data-payer-row]").forEach((tr) => {
      tr.addEventListener("click", (e) => {
        if (e.target.closest("[data-track-payer]")) return;
        const payer = state.data.payers.find((x) => x.payer_id === tr.dataset.payerRow);
        if (payer) openPayerDrawer(payer);
      });
    });

    container.querySelectorAll("[data-track-payer]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const wasTracked = state.payerMix.includes(btn.dataset.trackPayer);
        togglePayerMix(btn.dataset.trackPayer);
        if (!wasTracked) {
          const wd = $("#watchlist-drawer");
          if (wd) wd.open = true;
        }
      });
    });
  }

  function renderPayerRow(p, localStateCode = null, includeLatency = false) {
    const epa = p.epa_depth || {};
    const wf = epa.workflows || {};
    const tracked = state.payerMix.includes(p.payer_id);
    const isLocal = localStateCode && isRegionalMatch(p, localStateCode);
    const localTag = isLocal
      ? ` <span class="badge badge-a3">${esc(localStateCode)}</span>`
      : localStateCode
      ? ` <span class="badge badge-a0">Nat</span>`
      : "";
    const latCell = includeLatency
      ? `<td class="num mono">${p.metadata_latency_ms != null ? p.metadata_latency_ms + " ms" : "—"}</td>`
      : "";
    return `
      <tr class="clickable" data-payer-row="${esc(p.payer_id)}">
        <td>
          <div class="payer-name-cell">${esc(p.display_name)}${localTag}</div>
          <div class="payer-seg-sub">${esc(epa.footprint_label || p.parent_org)}</div>
        </td>
        <td>${wfMiniStrip(wf)}</td>
        <td>${shortScopeLabel(epa)}</td>
        <td>${umTagsHtml(epa)}</td>
        <td>${postureBadge(p.access_posture)}</td>
        ${latCell}
        <td class="num">
          <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" data-track-payer="${esc(p.payer_id)}">
            ${tracked ? "✓ Mix" : "+ Track"}
          </button>
        </td>
      </tr>`;
  }

  function renderTopPayers() {
    const tbody = $("#top-payers-tbody");
    if (!tbody || !state.data) return;

    const list = state.data.payers
      .filter((p) => (p.epa_depth || {}).is_top_payer)
      .sort((a, b) => ((a.epa_depth || {}).top_rank || 99) - ((b.epa_depth || {}).top_rank || 99));

    tbody.innerHTML = list.map((p) => renderPayerRow(p, null, false)).join("");
    bindPayerTableEvents(tbody);
  }

  function renderStateResults() {
    const wrap = $("#state-results-wrap");
    if (!wrap || !state.data) return;
    const st = state.selectedState;

    if (st === "ALL") {
      const quickStates = ["CA", "TX", "FL", "NY", "WA", "MA", "PA", "IL"];
      wrap.innerHTML = `
        <div class="state-empty-box">
          <div class="state-results-title">Select a State on the Map</div>
          <div>Click any state square on the left to load the full list of regional and national health plans active in that state.</div>
          <div class="quick-state-pills">
            ${quickStates.map((code) => `<button type="button" class="btn btn-outline btn-sm" data-quick-state="${code}">${code}</button>`).join("")}
          </div>
        </div>`;
      wrap.querySelectorAll("[data-quick-state]").forEach((btn) => {
        btn.addEventListener("click", () => setSelectedState(btn.dataset.quickState));
      });
      return;
    }

    const matching = state.data.payers
      .filter((p) => payerMatchesState(p, st))
      .sort(
        (a, b) =>
          (isRegionalMatch(b, st) ? 1 : 0) - (isRegionalMatch(a, st) ? 1 : 0) ||
          ((a.epa_depth || {}).top_rank || 99) - ((b.epa_depth || {}).top_rank || 99)
      );

    const regionalCount = matching.filter((p) => isRegionalMatch(p, st)).length;
    const nationalCount = matching.length - regionalCount;
    const qhpRow = ((state.data.federal_context || {}).qhp_mr_puf_by_state || []).find((r) => r.state === st);
    const qhpNote = qhpRow ? ` · ${fmtInt(qhpRow.unique_issuers)} ACA QHP issuers` : "";

    wrap.innerHTML = `
      <div class="state-results-head">
        <div>
          <div class="state-results-title">${matching.length} Payers in ${esc(stateNameFor(st))} (${esc(st)})</div>
          <div class="state-results-sub">${regionalCount} regional + ${nationalCount} national${qhpNote} · Click any row for full dossier</div>
        </div>
      </div>
      <div class="state-list-scroll">
        <table class="data-table exec-table" id="state-results-table">
          <thead>
            <tr>
              <th>Health Plan</th>
              <th>ePA</th>
              <th>Plan-Net</th>
              <th class="num">Mix</th>
            </tr>
          </thead>
          <tbody id="state-results-tbody">
            ${matching
              .map((p) => {
                const epa = p.epa_depth || {};
                const wf = epa.workflows || {};
                const tracked = state.payerMix.includes(p.payer_id);
                const isLocal = isRegionalMatch(p, st);
                const tag = isLocal
                  ? `<span class="badge badge-a3">${esc(st)}</span>`
                  : `<span class="badge badge-a0">Nat</span>`;
                const umShort = (epa.delegated_um_short || []).filter((x) => x !== "Undisclosed").join(", ");
                return `
                <tr class="clickable" data-payer-row="${esc(p.payer_id)}">
                  <td>
                    <div class="payer-name-cell">${esc(p.display_name)} ${tag}</div>
                    ${umShort ? `<div class="payer-seg-sub">UM: ${esc(umShort)}</div>` : ""}
                  </td>
                  <td>${wfMiniStrip(wf)}</td>
                  <td>${postureBadge(p.access_posture)}</td>
                  <td class="num">
                    <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" data-track-payer="${esc(p.payer_id)}">
                      ${tracked ? "✓" : "+"}
                    </button>
                  </td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    `;

    bindPayerTableEvents(wrap);
  }

  function renderFinderTypeahead(show = true) {
    const dd = $("#find-payer-dropdown");
    const inp = $("#find-payer-input");
    if (!dd || !inp) return;
    if (!show) {
      dd.hidden = true;
      inp.setAttribute("aria-expanded", "false");
      state.typeaheadIndex = -1;
      return;
    }

    const matches = searchPayersTypeahead(state.typeaheadQuery);
    if (!matches.length) {
      dd.innerHTML = `<div class="typeahead-item"><div class="typeahead-sub">No monitored health plan matched "${esc(state.typeaheadQuery)}". Try Anthem, Ambetter, Premera, EviCore, or a 2-letter state code.</div></div>`;
      dd.hidden = false;
      inp.setAttribute("aria-expanded", "true");
      return;
    }

    dd.innerHTML = matches
      .map((p, i) => {
        const epa = p.epa_depth || {};
        const aliases = (epa.aliases || []).slice(0, 3).join(", ");
        const act = i === state.typeaheadIndex ? "active" : "";
        return `
        <div class="typeahead-item ${act}" role="option" data-ta-payer="${esc(p.payer_id)}" data-ta-idx="${i}">
          <div>
            <div class="typeahead-name">${esc(p.display_name)}</div>
            <div class="typeahead-sub">${esc(epa.footprint_label || p.segment)}${aliases ? " · " + esc(aliases) : ""}</div>
          </div>
          <div class="typeahead-right">
            ${shortScopeLabel(epa)}
            ${postureBadge(p.access_posture)}
          </div>
        </div>`;
      })
      .join("");
    dd.hidden = false;
    inp.setAttribute("aria-expanded", "true");

    dd.querySelectorAll("[data-ta-payer]").forEach((el) => {
      el.addEventListener("mousedown", (e) => {
        e.preventDefault();
        const payer = state.data.payers.find((x) => x.payer_id === el.dataset.taPayer);
        if (payer) {
          inp.value = payer.display_name;
          state.typeaheadQuery = inp.value;
          renderFinderTypeahead(false);
          openPayerDrawer(payer);
        }
      });
    });
  }

  function renderPayerMix() {
    const body = $("#my-payer-mix-body");
    if (!body || !state.data) return;

    const trackedPayers = state.payerMix
      .map((id) => state.data.payers.find((p) => p.payer_id === id))
      .filter(Boolean);

    const sumTitle = $("#watchlist-summary-title");
    if (sumTitle) sumTitle.textContent = `My Practice Payer Mix (${trackedPayers.length})`;

    if (!trackedPayers.length) {
      body.innerHTML = `
        <div class="mix-empty">
          No payers pinned yet. Click <strong>+ Track</strong> on any payer, or load a starter mix:
          <button type="button" class="btn btn-outline btn-sm" id="btn-load-sample-mix" style="margin-left:8px">Load Top 5 National</button>
        </div>`;
      const sampleBtn = $("#btn-load-sample-mix");
      if (sampleBtn) {
        sampleBtn.addEventListener("click", () => {
          state.payerMix = ["uhc-optum", "elevance-anthem", "aetna", "cigna", "humana"];
          savePayerMix();
          renderTopPayers();
          renderStateResults();
          renderEpaView();
          renderPayerMix();
        });
      }
      return;
    }

    body.innerHTML = `
      <div class="table-wrap">
        <table class="data-table exec-table">
          <thead>
            <tr>
              <th>Tracked Health Plan</th>
              <th>CMS-0057-F Workflows</th>
              <th>FHIR Scope</th>
              <th>Delegated UM</th>
              <th>Plan-Net</th>
              <th class="num">Remove</th>
            </tr>
          </thead>
          <tbody>
            ${trackedPayers
              .map((p) => {
                const epa = p.epa_depth || {};
                const wf = epa.workflows || {};
                return `
                <tr class="clickable" data-mix-inspect="${esc(p.payer_id)}">
                  <td class="payer-name-cell">${esc(p.display_name)}</td>
                  <td>${wfMiniStrip(wf)}</td>
                  <td>${shortScopeLabel(epa)}</td>
                  <td>${umTagsHtml(epa)}</td>
                  <td>${postureBadge(p.access_posture)}</td>
                  <td class="num"><button type="button" class="btn btn-ghost btn-sm" data-mix-remove="${esc(p.payer_id)}">Remove</button></td>
                </tr>`;
              })
              .join("")}
          </tbody>
        </table>
      </div>
    `;

    body.querySelectorAll("[data-mix-inspect]").forEach((tr) => {
      tr.addEventListener("click", (e) => {
        if (e.target.closest("[data-mix-remove]")) return;
        const payer = state.data.payers.find((x) => x.payer_id === tr.dataset.mixInspect);
        if (payer) openPayerDrawer(payer);
      });
    });
    body.querySelectorAll("[data-mix-remove]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        togglePayerMix(btn.dataset.mixRemove);
      });
    });
  }

  function renderEpaView() {
    const audit = state.data.epa_audit;
    if (!audit) return;

    const noteEl = $("#epa-methodology-note");
    if (noteEl) noteEl.textContent = audit.methodology_statement;

    const wfGrid = $("#epa-workflows-grid");
    if (wfGrid) {
      wfGrid.innerHTML = (audit.workflows_catalog || [])
        .map(
          (w) => `
        <div class="workflow-card">
          <div class="workflow-card-head">
            <h4>${esc(w.name)}</h4>
            <span class="badge ${w.cms_0057_mandated ? "badge-a3" : "badge-a0"}">${w.cms_0057_mandated ? "CMS-0057-F" : "Outside 0057"}</span>
          </div>
          <div class="workflow-std">${esc(w.standard)}</div>
          <p class="workflow-role">${esc(w.role)}</p>
        </div>`
        )
        .join("");
    }

    const q = state.epaSearch.toLowerCase();
    const filtered = state.data.payers.filter((p) => {
      const epa = p.epa_depth || {};
      if (state.epaTierFilter !== "ALL" && epa.disclosure_tier !== state.epaTierFilter) return false;
      if (state.postureFilter !== "ALL" && p.access_posture !== state.postureFilter) return false;
      if (q) {
        const aliases = (epa.aliases || []).join(" ");
        const states = (epa.states || []).join(" ");
        const hay = `${p.display_name} ${p.parent_org} ${aliases} ${states} ${epa.delegated_um_carveouts || ""} ${epa.evidence_notes || ""} ${epa.disclosure_tier_label || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const tierOrder = { fhir_documented: 0, preview_documented: 1, delegated_only: 2, undisclosed: 3 };
    filtered.sort(
      (a, b) =>
        (tierOrder[(a.epa_depth || {}).disclosure_tier] ?? 9) -
          (tierOrder[(b.epa_depth || {}).disclosure_tier] ?? 9) ||
        a.display_name.localeCompare(b.display_name)
    );

    const tbody = $("#epa-matrix-tbody");
    if (!tbody) return;
    tbody.innerHTML = filtered.map((p) => renderPayerRow(p, null, true)).join("");
    bindPayerTableEvents(tbody);
  }

  function openModal(title, htmlContent) {
    $("#modal-title").textContent = title;
    $("#modal-body").innerHTML = htmlContent;
    $("#modal-backdrop").hidden = false;
  }

  function closeModal() {
    $("#modal-backdrop").hidden = true;
  }

  function openCorrectRecordModal(payer = null) {
    const issueUrl = buildCorrectRecordUrl(payer);
    const subject = payer ? esc(payer.display_name) : "any health plan or NPI record";
    openModal(
      "Correct the Record — Telemetry Triage",
      `
        <p>Open Lantern for Payers publishes strictly verifiable primary-source HTTP/FHIR telemetry. If a health plan has launched a new public Plan-Net endpoint, published a CMS-4208-F2 BulkPublish manifest, or resolved an access gate, submit the verification URL below.</p>
        <div class="dossier-url">Target: <strong>${subject}</strong></div>
        <p class="dossier-notes">Clicking the button below opens a pre-filled GitHub Issue form labeled <code>correct-the-record</code> + <code>triage</code> on <code>${esc(state.data.repo_slug)}</code>.</p>
        <div class="dossier-actions">
          <a class="btn btn-primary" href="${esc(issueUrl)}" target="_blank" rel="noopener">Open Pre-Filled GitHub Issue &rarr;</a>
        </div>
      `
    );
  }

  function renderHeadline() {
    const d = state.data;
    const h = d.headline;
    const dt = d.generated_at_utc ? d.generated_at_utc.replace("T", " ").replace("Z", " UTC") : "—";
    const footerMeta = $("#footer-meta");
    if (footerMeta) {
      footerMeta.innerHTML = `<strong>Open Lantern for Payers</strong> · Snapshot ${esc(dt)} · ${h.total_payers_audited} US Health Plans · ${h.total_provenance_artifacts} SHA-256 Artifacts · Apache 2.0 / CC BY 4.0`;
    }
  }

  function getFilteredPayers() {
    return state.data.payers.filter((p) => {
      if (state.postureFilter !== "ALL" && p.access_posture !== state.postureFilter) return false;
      if (state.segmentFilter !== "ALL" && p.segment !== state.segmentFilter) return false;
      if (state.payerSearch) {
        const q = state.payerSearch.toLowerCase();
        const hay = `${p.display_name} ${p.parent_org} ${p.payer_id} ${p.segment} ${p.access_notes}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderScorecard() {
    const tbody = $("#scorecard-tbody");
    if (!tbody) return;
    const rows = getFilteredPayers();

    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="dossier-empty">No health plans match the current filters.</td></tr>`;
      return;
    }

    if (!state.selectedPayerId || !rows.some((r) => r.payer_id === state.selectedPayerId)) {
      state.selectedPayerId = rows[0].payer_id;
    }

    tbody.innerHTML = rows
      .map((p) => {
        const sel = p.payer_id === state.selectedPayerId ? "selected" : "";
        const mStatus = p.metadata_http_status != null ? `HTTP ${p.metadata_http_status}` : "Portal";
        const sStatus = p.smoke_http_status != null ? `HTTP ${p.smoke_http_status}` : "—";
        const lat = p.metadata_latency_ms != null ? `${p.metadata_latency_ms} ms` : "—";
        const bulk = p.bulk_publish_supported
          ? `<span class="badge badge-ok">Declared</span>`
          : `<span class="badge badge-a0">None</span>`;
        return `
          <tr class="clickable ${sel}" data-payer-id="${esc(p.payer_id)}">
            <td>
              <div class="payer-name-cell">${esc(p.display_name)}</div>
              <div class="payer-seg-sub">${esc(p.segment)}</div>
            </td>
            <td>${postureBadge(p.access_posture)}</td>
            <td class="num mono">${esc(mStatus)}</td>
            <td class="num mono">${esc(lat)}</td>
            <td class="num mono">${p.plannet_resources_declared}/8</td>
            <td class="mono">${esc(sStatus)}</td>
            <td>${bulk}</td>
          </tr>
        `;
      })
      .join("");

    $$("#scorecard-tbody tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        state.selectedPayerId = tr.dataset.payerId;
        renderScorecard();
      });
    });

    const selected = state.data.payers.find((p) => p.payer_id === state.selectedPayerId);
    renderDossier(selected);
  }

  function renderDossier(p) {
    const el = $("#payer-dossier");
    if (!p) {
      el.innerHTML = `<div class="dossier-empty">Select a health plan to inspect telemetry.</div>`;
      return;
    }

    const resPills = state.data.plannet_resources
      .map((r) => {
        const ok = p.resource_matrix && p.resource_matrix[r];
        return `<span class="res-pill ${ok ? "present" : "missing"}">${ok ? "✓" : "–"} ${esc(r)}</span>`;
      })
      .join("");

    const spPills = state.data.key_search_params
      .map((sp) => {
        const ok = p.search_param_matrix && p.search_param_matrix[sp];
        return `<span class="res-pill ${ok ? "present" : "missing"}">${ok ? "✓" : "–"} ${esc(sp)}</span>`;
      })
      .join("");

    const igText = p.ig_versions && p.ig_versions.length ? p.ig_versions.join(", ") : "Undeclared in /metadata";
    const issueUrl = buildCorrectRecordUrl(p);

    el.innerHTML = `
      <div class="dossier-head">
        <div>
          <h2>${esc(p.display_name)}</h2>
          <div class="payer-seg-sub">${esc(p.parent_org)} · ${esc(p.lines_of_business.join(", "))}</div>
        </div>
        ${postureBadge(p.access_posture)}
      </div>

      <div class="dossier-kv">
        <div class="kv-item">
          <div class="kv-k">Access Posture</div>
          <div class="kv-v">${esc(p.access_posture_label)}</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">FHIR &amp; Plan-Net IG</div>
          <div class="kv-v">${esc(p.fhir_version || "—")} · ${esc(igText)}</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">/metadata Telemetry</div>
          <div class="kv-v">${p.metadata_http_status ?? "Portal-Gated"} (${p.metadata_latency_ms != null ? p.metadata_latency_ms + " ms" : "—"})</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">Search &amp; Pagination</div>
          <div class="kv-v">HTTP ${p.smoke_http_status ?? "—"} · ${esc(p.pagination_status)}</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">Server Software</div>
          <div class="kv-v">${esc(p.software_name || "Undisclosed")}</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">CMS-4208-F2 Bulk</div>
          <div class="kv-v">${esc(p.bulk_publish_evidence)}</div>
        </div>
      </div>

      <div class="kv-k">Plan-Net Resources (${p.plannet_resources_declared}/8)</div>
      <div class="pill-grid">${resPills}</div>

      <div class="kv-k">Key CMS Search Parameters</div>
      <div class="pill-grid">${spPills}</div>

      <div class="kv-k">Base URL / Provenance SHA-256</div>
      <div class="dossier-url">
        <div><strong>Base:</strong> ${esc(p.plannet_base_url || "None published (portal gated)")}</div>
        <div><strong>Metadata SHA-256:</strong> ${esc(p.metadata_sha256 ? p.metadata_sha256.slice(0, 24) + "…" : "—")}</div>
      </div>

      ${(() => {
        const epa = p.epa_depth || {};
        const wf = epa.workflows || {};
        return `
        <div class="dossier-epa-box">
          <div class="dossier-epa-title">CMS-0057-F ePA Workflow &amp; Scope Depth (Non-Blanket)</div>
          <div class="pill-grid" style="margin:4px 0 8px 0">
            <span><strong>CRD:</strong> ${wfBadge(wf.crd)}</span>
            <span><strong>DTR:</strong> ${wfBadge(wf.dtr)}</span>
            <span><strong>PAS:</strong> ${wfBadge(wf.pas_submit)}</span>
            <span><strong>Push/Upd:</strong> ${wfBadge(wf.pas_updates_push)}</span>
          </div>
          <div><strong>Plan/LOB Scope:</strong> ${esc(epa.lob_scope_disclosure || "Undisclosed Publicly")}</div>
          <div><strong>CPT/Specialty Scope:</strong> ${esc(epa.specialty_procedure_disclosure || "Undisclosed Publicly")}</div>
          <div><strong>Delegated UM:</strong> ${esc(epa.delegated_um_carveouts || "Undisclosed")}</div>
        </div>`;
      })()}

      <p class="dossier-notes">${esc(p.posture_reason)} ${esc(p.access_notes)}</p>

      <div class="dossier-actions">
        <a class="btn btn-primary btn-sm" href="${esc(issueUrl)}" target="_blank" rel="noopener">Correct the Record &rarr;</a>
        <button type="button" class="btn btn-outline btn-sm" id="dossier-epa-detail-btn">Full ePA Depth</button>
        <a class="btn btn-outline btn-sm" href="${esc(p.developer_portal_url)}" target="_blank" rel="noopener">Developer Portal</a>
        ${p.plannet_base_url ? `<a class="btn btn-outline btn-sm" href="${esc(p.plannet_base_url.replace(/\/$/, "") + "/metadata")}" target="_blank" rel="noopener">Raw /metadata</a>` : ""}
      </div>
    `;

    const epaBtn = $("#dossier-epa-detail-btn");
    if (epaBtn) epaBtn.addEventListener("click", () => openEpaPayerModal(p));
  }

  function renderMatrix() {
    const resCols = state.data.plannet_resources;
    const spCols = state.data.key_search_params;

    $("#resource-matrix-thead").innerHTML = `
      <tr>
        <th>Health Plan</th>
        <th>Posture</th>
        ${resCols.map((r) => `<th title="${esc(r)}">${esc(r.replace("OrganizationAffiliation", "OrgAffil").replace("HealthcareService", "HealthSvc").replace("PractitionerRole", "PracRole").replace("InsurancePlan", "InsPlan"))}</th>`).join("")}
        ${spCols.map((s) => `<th title="Search param: ${esc(s)}"><code>${esc(s.replace("address-postalcode", "postal"))}</code></th>`).join("")}
      </tr>
    `;

    $("#resource-matrix-tbody").innerHTML = state.data.payers
      .map(
        (p) => `
      <tr>
        <td class="payer-name-cell">${esc(p.display_name)}</td>
        <td>${postureBadge(p.access_posture)}</td>
        ${resCols.map((r) => (p.resource_matrix[r] ? `<td class="cell-yes">✓</td>` : `<td class="cell-no">·</td>`)).join("")}
        ${spCols.map((s) => (p.search_param_matrix[s] ? `<td class="cell-yes">✓</td>` : `<td class="cell-no">·</td>`)).join("")}
      </tr>
    `
      )
      .join("");

    // Render PY2027 QHP MR-PUF SVG bar chart
    const qhp = state.data.federal_context.qhp_mr_puf_by_state || [];
    const topQhp = [...qhp].sort((a, b) => b.unique_issuers - a.unique_issuers).slice(0, 14);
    $("#qhp-subtitle").textContent =
      `CMS PY2027 Exchange Machine-Readable URL PUF tracks ${fmtInt(state.data.federal_context.qhp_mr_puf_py2027_rows)} issuer records across ${state.data.federal_context.qhp_mr_puf_states_count} FFE states (showing top 14 states by unique QHP issuers).`;

    if (topQhp.length) {
      const maxVal = Math.max(...topQhp.map((d) => d.unique_issuers), 1);
      const barH = 22;
      const gap = 8;
      const svgH = topQhp.length * (barH + gap) + 24;
      const bars = topQhp
        .map((d, idx) => {
          const y = 12 + idx * (barH + gap);
          const w = Math.max(8, Math.round((d.unique_issuers / maxVal) * 440));
          return `
            <text x="34" y="${y + 15}" text-anchor="end" fill="currentColor" font-size="12" font-family="ui-monospace, monospace" font-weight="600">${esc(d.state)}</text>
            <rect x="44" y="${y}" width="${w}" height="${barH}" rx="3" fill="var(--accent)" opacity="0.88"></rect>
            <text x="${50 + w}" y="${y + 15}" fill="var(--ink-muted)" font-size="12" font-family="ui-monospace, monospace">${d.unique_issuers} issuers (${d.with_mr_url}/${d.issuer_records} MR URLs)</text>
          `;
        })
        .join("");
      $("#qhp-chart-container").innerHTML = `<svg viewBox="0 0 680 ${svgH}" width="100%" height="${svgH}" role="img" aria-label="PY2027 QHP MR-PUF issuer counts by state">${bars}</svg>`;
    }
  }

  function renderCounties() {
    const cfg = state.data.counties_config;
    const tri = state.data.county_audit.triangulation;
    const fed = state.data.federal_context;

    $("#county-rationale").textContent = cfg.selection_rationale;

    $("#county-compare-grid").innerHTML = tri.measured_counties
      .map((c) => {
        const meta = cfg.counties.find((x) => x.county_id === c.county_id) || {};
        return `
        <div class="panel-box">
          <div class="county-card-head">
            <div>
              <h3>${esc(c.county_name)}, FL</h3>
              <div class="payer-seg-sub">FIPS ${esc(c.fips)} · ${esc(c.classification)} · ZIPs: ${esc((meta.zips || []).join(", "))}</div>
            </div>
            <span class="badge ${c.county_id.includes("hendry") ? "badge-a2" : "badge-a3"}">${c.county_id.includes("hendry") ? "Rural HPSA" : "Urban Metro"}</span>
          </div>
          <div class="county-stat-grid">
            <div class="kv-item">
              <div class="kv-k">Unique NPIs / Listings</div>
              <div class="kv-v">${fmtInt(c.unique_npis)} / ${fmtInt(c.total_listings)}</div>
            </div>
            <div class="kv-item">
              <div class="kv-k">Multi-Payer Overlap (&ge;2)</div>
              <div class="kv-v">${fmtInt(c.multi_payer_npis)} NPIs</div>
            </div>
            <div class="kv-item">
              <div class="kv-k">Deactivated / OIG LEIE</div>
              <div class="kv-v">${fmtInt(c.deactivated_npis_in_network)} deact · ${fmtInt(c.oig_excluded_npis_in_network)} OIG</div>
            </div>
            <div class="kv-item">
              <div class="kv-k">L1 NPPES-Only Share</div>
              <div class="kv-v">${c.unique_npis ? ((100 * c.liveness_breakdown.L1) / c.unique_npis).toFixed(1) : "0.0"}% (${fmtInt(c.liveness_breakdown.L1)})</div>
            </div>
            <div class="kv-item">
              <div class="kv-k">Cross-Payer Addr Conflict</div>
              <div class="kv-v">${c.address_discordance_pct_of_multipayer}% (${fmtInt(c.address_discordant_npis)})</div>
            </div>
            <div class="kv-item">
              <div class="kv-k">Cross-Payer Phone Conflict</div>
              <div class="kv-v">${c.phone_discordance_pct_of_multipayer}% (${fmtInt(c.phone_discordant_npis)})</div>
            </div>
            <div class="kv-item">
              <div class="kv-k">NPPES Location Mismatch</div>
              <div class="kv-v">${c.nppes_location_mismatch_pct}% (${fmtInt(c.nppes_location_mismatch_npis)})</div>
            </div>
            <div class="kv-item">
              <div class="kv-k">Any Discrepancy Flag</div>
              <div class="kv-v">${c.any_discrepancy_pct}% (${fmtInt(c.any_discrepancy_npis)})</div>
            </div>
          </div>
        </div>
      `;
      })
      .join("");

    // SVG Comparison Chart with CMS 45-52% Reference Band
    const metrics = [
      { label: "Any Discrepancy", key: "any_discrepancy_pct" },
      { label: "NPPES Addr Mismatch", key: "nppes_location_mismatch_pct" },
      { label: "Cross-Payer Addr", key: "address_discordance_pct_of_multipayer" },
      { label: "Cross-Payer Phone", key: "phone_discordance_pct_of_multipayer" },
    ];
    const cUrban = tri.measured_counties[0];
    const cRural = tri.measured_counties[1];
    const plotX = 165;
    const plotW = 360;
    const bandX1 = plotX + (45.1 / 100) * plotW;
    const bandW = ((52.2 - 45.1) / 100) * plotW;
    const rowH = 50;
    const svgH = metrics.length * rowH + 46;

    const rowsSvg = metrics
      .map((m, i) => {
        const y = 32 + i * rowH;
        const vU = cUrban ? Number(cUrban[m.key] || 0) : 0;
        const vR = cRural ? Number(cRural[m.key] || 0) : 0;
        const wU = Math.max(2, (vU / 100) * plotW);
        const wR = Math.max(2, (vR / 100) * plotW);
        return `
          <text x="${plotX - 10}" y="${y + 18}" text-anchor="end" fill="currentColor" font-size="12" font-weight="600">${esc(m.label)}</text>
          <rect x="${plotX}" y="${y}" width="${wU}" height="14" rx="2" fill="var(--accent)"></rect>
          <text x="${plotX + wU + 6}" y="${y + 11}" fill="currentColor" font-size="11" font-family="ui-monospace, monospace">${vU.toFixed(1)}% Urban</text>
          <rect x="${plotX}" y="${y + 18}" width="${wR}" height="14" rx="2" fill="#c97a2b"></rect>
          <text x="${plotX + wR + 6}" y="${y + 29}" fill="var(--ink-muted)" font-size="11" font-family="ui-monospace, monospace">${vR.toFixed(1)}% Rural</text>
        `;
      })
      .join("");

    $("#county-svg-chart").innerHTML = `
      <svg viewBox="0 0 600 ${svgH}" width="100%" height="${svgH}" role="img" aria-label="Urban vs Rural directory discrepancy comparison with CMS 45-52% benchmark band">
        <rect x="${bandX1}" y="22" width="${bandW}" height="${svgH - 36}" fill="var(--a2-bg)" opacity="0.8"></rect>
        <text x="${bandX1 + bandW / 2}" y="14" text-anchor="middle" fill="var(--a2-ink)" font-size="10" font-family="ui-monospace, monospace" font-weight="700">CMS 45–52% Band</text>
        <line x1="${plotX}" y1="22" x2="${plotX}" y2="${svgH - 14}" stroke="var(--border-strong)"></line>
        ${rowsSvg}
      </svg>
    `;
    $("#triangulation-note").textContent = tri.summary_comparison.interpretation;

    // Federal Reconciliation Box
    const nn = fed.nppes_national;
    const mdc = fed.cms_missing_digital_contact_official;
    const pec = fed.pecos_national;
    const oig = fed.oig_leie;
    $("#federal-reconciliation-box").innerHTML = `
      <div class="county-stat-grid">
        <div class="kv-item">
          <div class="kv-k">National NPPES Total / Active</div>
          <div class="kv-v">${fmtInt(nn.total_npis)} / ${fmtInt(nn.active_npis)}</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">CMS Missing Digital (Q3 2026)</div>
          <div class="kv-v">${fmtInt(mdc.total_rows)} official rows</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">PECOS PPEF Active NPIs</div>
          <div class="kv-v">${fmtInt(pec.ppef_unique_npis)} US (${fmtInt(pec.ppef_state_unique_npis)} FL)</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">CMS Order &amp; Referring</div>
          <div class="kv-v">${fmtInt(pec.order_referring_unique_npis)} US NPIs</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">HHS-OIG LEIE Active Excl.</div>
          <div class="kv-v">${fmtInt(oig.active_excluded_unique_npis)} unique NPIs</div>
        </div>
        <div class="kv-item">
          <div class="kv-k">Florida Liveness (L3/L2/L1/L0)</div>
          <div class="kv-v">${fmtInt(fed.fl_liveness_distribution.L3)} / ${fmtInt(fed.fl_liveness_distribution.L2)} / ${fmtInt(fed.fl_liveness_distribution.L1)} / ${fmtInt(fed.fl_liveness_distribution.L0)}</div>
        </div>
      </div>
      <p class="benchmark-note">${esc(fed.care_compare_note)}</p>
    `;

    // Per-Payer County Table
    $("#payer-county-tbody").innerHTML = state.data.county_audit.payer_county_breakdown
      .map(
        (r) => `
      <tr>
        <td>${esc(r.county_id === "hendry-fl" ? "Hendry (Rural HPSA)" : "Miami-Dade (Urban)")}</td>
        <td class="payer-name-cell">${esc(r.payer_name)}</td>
        <td class="num mono">${fmtInt(r.total_listings)}</td>
        <td class="num mono">${fmtInt(r.unique_npis)}</td>
        <td class="num mono">${fmtInt(r.l3_verified_npis)}</td>
        <td class="num mono">${fmtInt(r.l1_only_npis)}</td>
        <td class="num mono">${r.deactivated_npis ? `<span class="badge badge-alert">${r.deactivated_npis}</span>` : "0"}</td>
        <td class="num mono">${r.oig_excluded_npis ? `<span class="badge badge-alert">${r.oig_excluded_npis}</span>` : "0"}</td>
        <td class="num mono">${fmtInt(r.nppes_mismatch_npis)}</td>
      </tr>
    `
      )
      .join("");
  }

  function renderExplorer() {
    const filtered = state.data.explorer_records.filter((r) => {
      if (state.expCounty !== "ALL" && r.county_id !== state.expCounty) return false;
      if (state.expTier !== "ALL" && r.liveness_tier !== state.expTier) return false;
      if (state.expIssue === "ADDR" && !r.has_address_discordance) return false;
      if (state.expIssue === "PHONE" && !r.has_phone_discordance) return false;
      if (state.expIssue === "SPEC" && !r.has_specialty_discordance) return false;
      if (state.expIssue === "L0_ALERT" && !(r.is_deactivated_in_network || r.is_oig_excluded_in_network)) return false;
      if (state.expIssue === "CLEAN" && r.has_any_discrepancy) return false;
      if (state.expSearch) {
        const q = state.expSearch.toLowerCase();
        const hay = `${r.npi} ${r.provider_name} ${r.nppes_taxonomy} ${r.payers_listing.join(" ")}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    $("#exp-result-count").textContent = `Showing ${Math.min(filtered.length, 100)} of ${filtered.length} matching public NPIs`;
    const slice = filtered.slice(0, 100);

    if (!slice.length) {
      $("#explorer-tbody").innerHTML = `<tr><td colspan="7">No NPI records match the selected filters.</td></tr>`;
      return;
    }

    $("#explorer-tbody").innerHTML = slice
      .map((r) => {
        const sigs = [];
        if (r.is_oig_excluded_in_network) sigs.push(`<span class="badge badge-alert">OIG LEIE</span>`);
        if (r.is_deactivated_in_network) sigs.push(`<span class="badge badge-alert">Deactivated</span>`);
        if (r.has_address_discordance) sigs.push(`<span class="badge badge-a2">Addr Conflict (${r.distinct_streets})</span>`);
        if (r.has_phone_discordance) sigs.push(`<span class="badge badge-a2">Phone Conflict (${r.distinct_phones})</span>`);
        if (r.has_specialty_discordance) sigs.push(`<span class="badge badge-a0">Spec Conflict</span>`);
        if (!sigs.length) sigs.push(`<span class="badge badge-ok">Aligned</span>`);

        return `
          <tr class="clickable" data-record-key="${esc(r.record_key)}">
            <td class="mono">${esc(r.npi)}</td>
            <td>
              <div class="payer-name-cell">${esc(r.provider_name || "Unnamed NPI")}</div>
              <div class="payer-seg-sub">${esc(r.nppes_taxonomy || "Taxonomy not in FL NPPES slice")}</div>
            </td>
            <td>${esc(r.county_name)}</td>
            <td>${livenessBadge(r.liveness_tier)}</td>
            <td class="num mono">${r.payer_count}</td>
            <td><div class="pill-grid" style="margin:0">${sigs.join("")}</div></td>
            <td><button type="button" class="btn btn-outline btn-sm">Provenance</button></td>
          </tr>
        `;
      })
      .join("");

    $$("#explorer-tbody tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        const rec = state.data.explorer_records.find((x) => x.record_key === tr.dataset.recordKey);
        if (rec) openNpiModal(rec);
      });
    });
  }

  function openNpiModal(r) {
    const payerRows = (r.payer_details || [])
      .map(
        (pd) => `
      <tr>
        <td class="payer-name-cell">${esc(pd.payer_id)}</td>
        <td class="mono">${esc(pd.street || "—")} ${esc(pd.zip5 || "")}</td>
        <td class="mono">${esc(pd.phone || "—")}</td>
        <td>${esc(pd.specialty || "—")}</td>
        <td class="mono">${esc((pd.artifact_sha256 || "").slice(0, 12))}…</td>
      </tr>
    `
      )
      .join("");

    openModal(
      `NPI ${r.npi} — ${r.provider_name || "Public Record"}`,
      `
        <div class="dossier-kv">
          <div class="kv-item">
            <div class="kv-k">Practice Liveness</div>
            <div class="kv-v">${esc(r.liveness_tier)} ${r.is_oig_excluded_in_network ? "(OIG LEIE " + esc(r.oig_excl_type) + ")" : ""} ${r.is_deactivated_in_network ? "(NPPES Deactivated)" : ""}</div>
          </div>
          <div class="kv-item">
            <div class="kv-k">NPPES Primary Practice Location</div>
            <div class="kv-v">${esc(r.nppes_street || "Not in FL slice")} ${esc(r.nppes_city)} ${esc(r.nppes_state)} ${esc(r.nppes_zip5)}</div>
          </div>
          <div class="kv-item">
            <div class="kv-k">NPPES Phone &amp; Last Update</div>
            <div class="kv-v">${esc(r.nppes_phone || "—")} · Updated ${esc(r.nppes_last_update || "—")}</div>
          </div>
          <div class="kv-item">
            <div class="kv-k">Testbed County</div>
            <div class="kv-v">${esc(r.county_name)}, FL (${r.payer_count} payers listing)</div>
          </div>
        </div>

        <h4>Side-by-Side Payer Plan-Net Listings (USPS Pub 28 &amp; E.164 Normalized)</h4>
        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Payer</th>
                <th>Normalized Street &amp; ZIP</th>
                <th>E.164 Phone</th>
                <th>Specialty</th>
                <th>Bundle SHA-256</th>
              </tr>
            </thead>
            <tbody>${payerRows}</tbody>
          </table>
        </div>

        <div class="dossier-actions" style="margin-top:14px">
          <a class="btn btn-primary btn-sm" href="https://npiregistry.cms.hhs.gov/provider-view/${esc(r.npi)}" target="_blank" rel="noopener">Verify on CMS NPPES Registry &rarr;</a>
          <a class="btn btn-outline btn-sm" href="https://exclusions.oig.hhs.gov/" target="_blank" rel="noopener">Check HHS-OIG LEIE</a>
        </div>
      `
    );
  }

  function renderOpenData() {
    $("#care-compare-disclosure").textContent = state.data.federal_context.care_compare_note;

    $("#exports-tbody").innerHTML = state.data.open_exports
      .map(
        (e) => `
      <tr>
        <td class="mono"><a href="${esc(e.path)}" download>${esc(e.filename)}</a></td>
        <td>${esc(e.format)}</td>
        <td class="num mono">${fmtInt(e.rows)}</td>
        <td class="num mono">${e.size_kb} KB</td>
      </tr>
    `
      )
      .join("");

    $("#provenance-tbody").innerHTML = state.data.provenance_manifest
      .map(
        (p) => `
      <tr>
        <td class="mono">${esc(p.artifact_path)}</td>
        <td class="mono">${esc(p.fetched_at_utc)}</td>
        <td class="num mono">${p.http_status ?? "—"}</td>
        <td class="mono" title="${esc(p.sha256)}">${esc(p.sha256.slice(0, 16))}…</td>
        <td>${esc(p.notes || "")}</td>
      </tr>
    `
      )
      .join("");
  }

  function bindEvents() {
    $$(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    const brandHome = $("#brand-home-link");
    if (brandHome) {
      brandHome.addEventListener("click", (e) => {
        e.preventDefault();
        switchView("readiness");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    const postureSel = $("#posture-select");
    if (postureSel) {
      postureSel.addEventListener("change", (e) => {
        state.postureFilter = e.target.value;
        renderEpaView();
      });
    }

    const expCounty = $("#exp-county-filter");
    if (expCounty) expCounty.addEventListener("change", (e) => { state.expCounty = e.target.value; renderExplorer(); });
    const expTier = $("#exp-tier-filter");
    if (expTier) expTier.addEventListener("change", (e) => { state.expTier = e.target.value; renderExplorer(); });
    const expIssue = $("#exp-issue-filter");
    if (expIssue) expIssue.addEventListener("change", (e) => { state.expIssue = e.target.value; renderExplorer(); });
    const expSearch = $("#exp-search");
    if (expSearch) expSearch.addEventListener("input", (e) => { state.expSearch = e.target.value.trim(); renderExplorer(); });

    $$("#epa-tier-filters .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        $$("#epa-tier-filters .chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        state.epaTierFilter = chip.dataset.epaTier;
        renderEpaView();
      });
    });

    const epaSearch = $("#epa-search");
    if (epaSearch) {
      epaSearch.addEventListener("input", (e) => {
        state.epaSearch = e.target.value.trim();
        renderEpaView();
      });
    }

    const jumpBtn = $("#btn-jump-find-payer");
    if (jumpBtn) {
      jumpBtn.addEventListener("click", (e) => {
        e.preventDefault();
        switchView("readiness");
        const sec = $("#find-my-payer");
        if (sec) sec.scrollIntoView({ behavior: "smooth", block: "start" });
        setTimeout(() => {
          const inp = $("#find-payer-input");
          if (inp) {
            inp.focus();
            renderFinderTypeahead(true);
          }
        }, 250);
      });
    }

    const viewAllEpaBtn = $("#btn-view-all-epa");
    if (viewAllEpaBtn) {
      viewAllEpaBtn.addEventListener("click", () => {
        switchView("payers");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    const findInput = $("#find-payer-input");
    if (findInput) {
      findInput.addEventListener("focus", () => renderFinderTypeahead(true));
      findInput.addEventListener("input", (e) => {
        state.typeaheadQuery = e.target.value;
        state.typeaheadIndex = 0;
        renderFinderTypeahead(true);
      });
      findInput.addEventListener("keydown", (e) => {
        const dd = $("#find-payer-dropdown");
        if (!dd || dd.hidden) return;
        const items = Array.from(dd.querySelectorAll("[data-ta-payer]"));
        if (!items.length) return;
        if (e.key === "ArrowDown") {
          e.preventDefault();
          state.typeaheadIndex = (state.typeaheadIndex + 1) % items.length;
          renderFinderTypeahead(true);
        } else if (e.key === "ArrowUp") {
          e.preventDefault();
          state.typeaheadIndex = (state.typeaheadIndex - 1 + items.length) % items.length;
          renderFinderTypeahead(true);
        } else if (e.key === "Enter") {
          e.preventDefault();
          const chosen = items[Math.max(0, state.typeaheadIndex)] || items[0];
          if (chosen) {
            const pid = chosen.dataset.taPayer;
            const payerObj = state.data.payers.find((x) => x.payer_id === pid);
            findInput.value = payerObj ? payerObj.display_name : "";
            state.typeaheadQuery = findInput.value;
            renderFinderTypeahead(false);
            if (payerObj) openPayerDrawer(payerObj);
          }
        } else if (e.key === "Escape") {
          renderFinderTypeahead(false);
        }
      });
      findInput.addEventListener("blur", () => {
        setTimeout(() => renderFinderTypeahead(false), 160);
      });
    }

    const stateSel = $("#find-state-select");
    if (stateSel) {
      stateSel.addEventListener("change", (e) => setSelectedState(e.target.value));
    }

    const resetStateBtn = $("#btn-reset-state");
    if (resetStateBtn) {
      resetStateBtn.addEventListener("click", () => setSelectedState("ALL"));
    }

    const clearMixBtn = $("#btn-clear-mix");
    if (clearMixBtn) {
      clearMixBtn.addEventListener("click", () => {
        state.payerMix = [];
        savePayerMix();
        renderTopPayers();
        renderStateResults();
        renderEpaView();
        renderPayerMix();
      });
    }

    const footerCorrect = $("#footer-correct-link");
    if (footerCorrect) {
      footerCorrect.addEventListener("click", (e) => {
        e.preventDefault();
        openCorrectRecordModal(null);
      });
    }
    const footerMethod = $("#footer-methodology-link");
    if (footerMethod) {
      footerMethod.addEventListener("click", (e) => {
        e.preventDefault();
        switchView("research");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    $("#drawer-close").addEventListener("click", closePayerDrawer);
    $("#payer-drawer-backdrop").addEventListener("click", (e) => {
      if (e.target === $("#payer-drawer-backdrop")) closePayerDrawer();
    });
    $("#modal-close").addEventListener("click", closeModal);
    $("#modal-backdrop").addEventListener("click", (e) => {
      if (e.target === $("#modal-backdrop")) closeModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (!$("#modal-backdrop").hidden) closeModal();
        else if (!$("#payer-drawer-backdrop").hidden) closePayerDrawer();
      }
    });
    window.addEventListener("hashchange", () => {
      const h = window.location.hash.replace("#", "");
      if (h) switchView(h, false);
    });
  }

  async function boot() {
    initTheme();
    loadPayerMix();
    bindEvents();
    try {
      const resp = await fetch("data/dataset.json", { cache: "no-store" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.data = await resp.json();

      const expCounty = $("#exp-county-filter");
      if (expCounty) {
        expCounty.innerHTML =
          `<option value="ALL">Both Florida Counties</option>` +
          state.data.counties_config.counties
            .map((c) => `<option value="${esc(c.county_id)}">${esc(c.county_name)}, FL</option>`)
            .join("");
      }

      renderComplianceCountdowns();
      renderHeadline();
      renderReadinessLanding();
      renderScorecard();
      renderMatrix();
      renderEpaView();
      renderCounties();
      renderExplorer();
      renderOpenData();

      const initialHash = window.location.hash.replace("#", "");
      if (initialHash) switchView(initialHash, false);

      const urlParams = new URLSearchParams(window.location.search);
      if (urlParams.get("correct") === "1") {
        openCorrectRecordModal(null);
      }
    } catch (err) {
      $("#header-meta").textContent = `Failed to load telemetry dataset: ${err.message}`;
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
