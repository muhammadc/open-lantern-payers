/* Open Lantern for Payers — Interactive Static Explorer (Zero Runtime Dependencies) */

(function () {
  "use strict";

  const US_STATES = [
    ["AL", "Alabama", 32.8, -86.8], ["AK", "Alaska", 64.0, -152.0], ["AZ", "Arizona", 34.3, -111.7],
    ["AR", "Arkansas", 34.9, -92.4], ["CA", "California", 36.8, -119.4], ["CO", "Colorado", 39.0, -105.5],
    ["CT", "Connecticut", 41.6, -72.7], ["DE", "Delaware", 39.0, -75.5], ["DC", "District of Columbia", 38.9, -77.0],
    ["FL", "Florida", 27.8, -81.7], ["GA", "Georgia", 32.7, -83.4], ["HI", "Hawaii", 20.8, -156.3],
    ["ID", "Idaho", 44.4, -114.6], ["IL", "Illinois", 40.0, -89.2], ["IN", "Indiana", 39.9, -86.3],
    ["IA", "Iowa", 42.0, -93.5], ["KS", "Kansas", 38.5, -98.3], ["KY", "Kentucky", 37.5, -85.3],
    ["LA", "Louisiana", 31.1, -92.0], ["ME", "Maine", 45.3, -69.2], ["MD", "Maryland", 39.0, -76.7],
    ["MA", "Massachusetts", 42.3, -71.8], ["MI", "Michigan", 44.3, -85.4], ["MN", "Minnesota", 46.3, -94.3],
    ["MS", "Mississippi", 32.7, -89.7], ["MO", "Missouri", 38.4, -92.5], ["MT", "Montana", 47.0, -109.6],
    ["NE", "Nebraska", 41.5, -99.8], ["NV", "Nevada", 39.3, -116.6], ["NH", "New Hampshire", 43.7, -71.6],
    ["NJ", "New Jersey", 40.1, -74.7], ["NM", "New Mexico", 34.4, -106.1], ["NY", "New York", 42.9, -75.5],
    ["NC", "North Carolina", 35.5, -79.4], ["ND", "North Dakota", 47.4, -100.5], ["OH", "Ohio", 40.4, -82.8],
    ["OK", "Oklahoma", 35.6, -97.5], ["OR", "Oregon", 43.9, -120.6], ["PA", "Pennsylvania", 40.9, -77.8],
    ["RI", "Rhode Island", 41.7, -71.5], ["SC", "South Carolina", 33.9, -80.9], ["SD", "South Dakota", 44.4, -100.2],
    ["TN", "Tennessee", 35.9, -86.4], ["TX", "Texas", 31.5, -99.3], ["UT", "Utah", 39.3, -111.7],
    ["VT", "Vermont", 44.0, -72.7], ["VA", "Virginia", 37.5, -78.8], ["WA", "Washington", 47.4, -120.5],
    ["WV", "West Virginia", 38.6, -80.6], ["WI", "Wisconsin", 44.6, -89.7], ["WY", "Wyoming", 43.0, -107.5],
  ];
  const QUICK_STATES = ["FL", "CA", "TX", "PA", "OH", "NC", "MI", "IL", "NY", "MN"];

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
      btn.textContent = resolved === "dark" ? "Light Theme" : "Dark Theme";
      btn.setAttribute("aria-pressed", String(resolved === "dark"));
    }
  }

  function switchView(viewName, pushHash = true) {
    const aliasMap = { scorecard: "plannet", matrix: "plannet", "find-my-payer": "readiness" };
    const normalized = aliasMap[viewName] || viewName;
    const valid = ["readiness", "epa", "plannet", "counties", "explorer", "opendata"];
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

  function formatCountdownHtml(targetIso) {
    const targetMs = Date.parse(targetIso);
    const nowMs = Date.now();
    const diffMs = targetMs - nowMs;
    if (Number.isNaN(targetMs)) return `<span>—</span>`;
    if (diffMs > 0) {
      const totalMins = Math.floor(diffMs / 60000);
      const days = Math.floor(totalMins / (60 * 24));
      const hrs = Math.floor((totalMins % (60 * 24)) / 60);
      const mins = totalMins % 60;
      return `${days}d ${String(hrs).padStart(2, "0")}h ${String(mins).padStart(2, "0")}m<span class="countdown-clock-sub">until compliance</span>`;
    }
    const elapsedDays = Math.floor(Math.abs(diffMs) / (1000 * 60 * 60 * 24));
    return `In Effect<span class="countdown-clock-sub">· ${fmtInt(elapsedDays)}d active</span>`;
  }

  let countdownTimerId = null;

  function updateCountdownClocks() {
    $$("[data-countdown-target]").forEach((el) => {
      el.innerHTML = formatCountdownHtml(el.dataset.countdownTarget);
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
        const linksHtml = (m.links || [])
          .map((lnk) => `<a href="${esc(lnk.url)}" target="_blank" rel="noopener">${esc(lnk.label)} &nearr;</a>`)
          .join("");
        return `
        <article class="countdown-card ${cls}">
          <div>
            <div class="countdown-top">
              <span class="countdown-rule">${esc(m.rule_code)}</span>
              <span class="countdown-date-pill">${esc(m.deadline_label)}</span>
            </div>
            <div class="countdown-clock" data-countdown-target="${esc(m.target_utc)}">${formatCountdownHtml(m.target_utc)}</div>
            <div class="countdown-title">${esc(m.title)}</div>
            <div class="countdown-scope">${esc(m.scope_summary)}</div>
          </div>
          <div class="countdown-links" title="${esc(m.cfr_citation)}">${linksHtml}</div>
        </article>`;
      })
      .join("");

    if (countdownTimerId) clearInterval(countdownTimerId);
    countdownTimerId = setInterval(updateCountdownClocks, 60000);
  }

  function wfBadge(status) {
    const map = {
      documented_ig: ["Docs Pub.", "wf-doc", "Explicitly documented in public developer portal (registration required for tokens)"],
      preview_hub: ["Preview Hub", "wf-preview", "Preview / FHIR Hub documented; production plan/CPT scope undisclosed"],
      coming_soon: ["Coming Soon", "wf-preview", "Listed as Coming Soon on public developer portal"],
      partial_deferred: ["Deferred", "wf-partial", "Explicitly deferred or partial in public developer portal"],
      active_portal: ["Portal / 278", "wf-rx", "Legacy provider portal (e.g., Availity) or X12 278 fallback"],
      separate_pbm_ncpdp: ["NCPDP (Non-0057)", "wf-rx", "Pharmacy/Part D drugs are excluded from CMS-0057-F and route via separate PBM/NCPDP SCRIPT rails"],
      undisclosed: ["Undisclosed", "wf-none", "Not disclosed in public unauthenticated developer documentation"],
    };
    const [label, cls, title] = map[status] || ["Undisclosed", "wf-none", "Undisclosed publicly"];
    return `<span class="wf-badge ${cls}" title="${esc(title)}">${esc(label)}</span>`;
  }

  function openEpaPayerModal(p) {
    const epa = p.epa_depth || {};
    const wf = epa.workflows || {};
    const issueUrl = buildCorrectRecordUrl(p);
    openModal(
      `${p.display_name} — CMS-0057-F ePA Workflow & Scope Depth`,
      `
      <div class="dossier-kv">
        <div class="kv-item"><div class="kv-k">Public Disclosure Status</div><div class="kv-v">${esc(epa.disclosure_tier_label || "Undisclosed")}</div></div>
        <div class="kv-item"><div class="kv-k">Plan / LOB Scope on FHIR API</div><div class="kv-v">${esc(epa.lob_scope_disclosure || "Undisclosed Publicly")}</div></div>
        <div class="kv-item"><div class="kv-k">Specialty / CPT Code Disclosure</div><div class="kv-v">${esc(epa.specialty_procedure_disclosure || "Undisclosed Publicly")}</div></div>
        <div class="kv-item"><div class="kv-k">Plan-Net Posture (Baseline)</div><div class="kv-v">${esc(p.access_posture)} · ${esc(p.access_posture_label)}</div></div>
      </div>

      <h4 style="margin:12px 0 8px 0">6-Workflow Breakdown (No Blanket ePA Support Implied)</h4>
      <div class="table-wrap">
        <table class="data-table">
          <thead><tr><th>Workflow</th><th>Status</th></tr></thead>
          <tbody>
            <tr><td><strong>1. Da Vinci CRD</strong> (CDS Hooks order-select / order-sign)</td><td>${wfBadge(wf.crd)}</td></tr>
            <tr><td><strong>2. Da Vinci DTR</strong> (SMART Questionnaires &amp; CQL rules)</td><td>${wfBadge(wf.dtr)}</td></tr>
            <tr><td><strong>3. Da Vinci PAS Submit</strong> (FHIR Claim/$submit)</td><td>${wfBadge(wf.pas_submit)}</td></tr>
            <tr><td><strong>4. Da Vinci PAS Push / Updates</strong> ($inquire, Subscriptions, Cancel/Update)</td><td>${wfBadge(wf.pas_updates_push)}</td></tr>
            <tr><td><strong>5. Legacy X12 278 / Portal Fallback</strong> (Availity / Delegated UM)</td><td>${wfBadge(wf.portal_x12_fallback)}</td></tr>
            <tr><td><strong>6. Pharmacy / Rx ePA</strong> (NCPDP SCRIPT — Excluded from CMS-0057-F)</td><td>${wfBadge(wf.pharmacy_rx_epa)}</td></tr>
          </tbody>
        </table>
      </div>

      <div class="dossier-url" style="margin-top:12px">
        <div><strong>CMS-0057-F Mandated LOBs:</strong> ${esc((epa.mandated_lobs || []).join(", ") || "—")}</div>
        <div><strong>Exempt / Separate LOBs:</strong> ${esc((epa.exempt_lobs || []).join(", ") || "—")}</div>
        <div><strong>Delegated UM Carve-Outs:</strong> ${esc(epa.delegated_um_carveouts || "Undisclosed")}</div>
      </div>

      <p class="dossier-notes">${esc(epa.evidence_notes || "")}</p>

      <div class="dossier-actions">
        ${epa.evidence_url ? `<a class="btn btn-outline btn-sm" href="${esc(epa.evidence_url)}" target="_blank" rel="noopener">Primary Evidence Source &nearr;</a>` : ""}
        <a class="btn btn-primary btn-sm" href="${esc(issueUrl)}" target="_blank" rel="noopener">Publish Verified ePA Scope (Correct the Record) &rarr;</a>
      </div>
      `
    );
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
    renderFinderResult();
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

  function findNearestUsState(lat, lon) {
    let best = US_STATES[0];
    let bestDist = Infinity;
    for (const st of US_STATES) {
      const dLat = lat - st[2];
      const dLon = (lon - st[3]) * Math.cos((lat * Math.PI) / 180);
      const d2 = dLat * dLat + dLon * dLon;
      if (d2 < bestDist) {
        bestDist = d2;
        best = st;
      }
    }
    return { code: best[0], name: best[1] };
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

    const kpiEl = $("#readiness-kpi-strip");
    if (kpiEl) {
      kpiEl.innerHTML = [
        {
          label: "FHIR ePA Docs Published",
          val: `${sum.fhir_docs_published} / ${sum.total_payers}`,
          sub: "Public CRD/DTR/PAS IG docs (CareSource, BCBS NC)",
        },
        {
          label: "Preview / Coming Soon",
          val: `${sum.preview_coming_soon} / ${sum.total_payers}`,
          sub: "Listed Coming Soon (Optum/UHC, Aetna)",
        },
        {
          label: "Machine-Readable CPT Scope",
          val: `${sum.machine_readable_cpt_disclosed} / ${sum.total_payers}`,
          sub: "Zero payers publish public FHIR CPT/LOB lists",
        },
        {
          label: "Delegated UM Carve-Outs",
          val: `${sum.delegated_um_documented} / ${sum.total_payers}`,
          sub: "EviCore, Carelon, Evolent, Dental or IPA splits",
        },
        {
          label: "Live Open Plan-Net FHIR",
          val: `${h.open_data_payers} / ${h.total_payers_audited}`,
          sub: `${h.posture_counts.A3} A3 open + ${h.posture_counts.A2} A2 w/ quirk`,
        },
      ]
        .map(
          (c) => `
        <div class="kpi-card">
          <div class="kpi-label">${esc(c.label)}</div>
          <div class="kpi-value">${esc(c.val)}</div>
          <div class="kpi-sub">${esc(c.sub)}</div>
        </div>`
        )
        .join("");
    }

    // Populate State Select & Quick State Pills
    const sel = $("#find-state-select");
    if (sel && sel.options.length <= 1) {
      sel.innerHTML =
        `<option value="ALL">All US States (National)</option>` +
        US_STATES.map((s) => `<option value="${s[0]}">${s[1]} (${s[0]})</option>`).join("");
    }
    const quickWrap = $("#quick-state-pills");
    if (quickWrap) {
      quickWrap.innerHTML =
        `<span class="quick-state-label">Quick market:</span>` +
        `<button type="button" class="chip ${state.selectedState === "ALL" ? "active" : ""}" data-qstate="ALL">All US</button>` +
        QUICK_STATES.map(
          (st) =>
            `<button type="button" class="chip ${state.selectedState === st ? "active" : ""}" data-qstate="${st}">${st}</button>`
        ).join("");
      quickWrap.querySelectorAll("[data-qstate]").forEach((btn) => {
        btn.addEventListener("click", () => setSelectedState(btn.dataset.qstate));
      });
    }

    renderTopPayers();
    renderStateDiscovery();
    renderFinderResult();
    renderPayerMix();
  }

  function setSelectedState(stCode, geoNote = "") {
    state.selectedState = stCode || "ALL";
    const sel = $("#find-state-select");
    if (sel) sel.value = state.selectedState;
    $$("#quick-state-pills [data-qstate]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.qstate === state.selectedState);
    });
    const geoBar = $("#geo-status-bar");
    if (geoBar) {
      geoBar.textContent = geoNote;
    }
    // If current selected payer doesn't operate in chosen state, switch to top local plan
    const cur = state.data.payers.find((p) => p.payer_id === state.selectedFinderPayerId);
    if (state.selectedState !== "ALL" && (!cur || !payerMatchesState(cur, state.selectedState))) {
      const local = state.data.payers.find((p) => isRegionalMatch(p, state.selectedState)) ||
        state.data.payers.find((p) => payerMatchesState(p, state.selectedState));
      if (local) state.selectedFinderPayerId = local.payer_id;
    }
    renderTopPayers();
    renderStateDiscovery();
    renderFinderResult();
  }

  function renderTopPayers() {
    const tbody = $("#top-payers-tbody");
    if (!tbody || !state.data) return;

    const st = state.selectedState;
    let list;
    if (st !== "ALL") {
      list = state.data.payers
        .filter((p) => payerMatchesState(p, st))
        .sort(
          (a, b) =>
            (isRegionalMatch(b, st) ? 1 : 0) - (isRegionalMatch(a, st) ? 1 : 0) ||
            ((a.epa_depth || {}).top_rank || 99) - ((b.epa_depth || {}).top_rank || 99)
        )
        .slice(0, 12);
      const sub = $("#top-payers-sub");
      if (sub) {
        sub.textContent = `Showing regional & national plans operating in ${stateNameFor(st)} (${st}) — regional plans listed first. Click any row to inspect full 6-workflow ePA readiness below.`;
      }
    } else {
      list = state.data.payers
        .filter((p) => (p.epa_depth || {}).is_top_payer)
        .sort((a, b) => ((a.epa_depth || {}).top_rank || 99) - ((b.epa_depth || {}).top_rank || 99));
      const sub = $("#top-payers-sub");
      if (sub) {
        sub.textContent =
          'No blanket "Yes/No" claims: each major health plan is audited across the 4 CMS-0057-F FHIR workflows, plan/CPT scope transparency, delegated UM carve-outs (EviCore, Carelon, Evolent), and live Plan-Net FHIR infrastructure. Click any row to inspect full provider readiness below.';
      }
    }

    tbody.innerHTML = list
      .map((p) => {
        const epa = p.epa_depth || {};
        const wf = epa.workflows || {};
        const tracked = state.payerMix.includes(p.payer_id);
        const selCls = p.payer_id === state.selectedFinderPayerId ? "selected" : "";
        const aliasPreview = (epa.aliases || []).slice(0, 3).join(", ");
        const localTag = isRegionalMatch(p, st) ? ` · <span class="badge badge-a3">${esc(st)} Local</span>` : "";
        return `
        <tr class="clickable ${selCls}" data-top-payer="${esc(p.payer_id)}">
          <td>
            <div class="payer-name-cell">${esc(p.display_name)}${localTag}</div>
            <div class="payer-seg-sub">${esc(aliasPreview || epa.footprint_label || p.parent_org)}</div>
          </td>
          <td>${wfBadge(wf.crd)}</td>
          <td>${wfBadge(wf.dtr)}</td>
          <td>${wfBadge(wf.pas_submit)}</td>
          <td>${wfBadge(wf.pas_updates_push)}</td>
          <td>${esc(epa.lob_scope_disclosure || "Undisclosed")}</td>
          <td>${esc(epa.delegated_um_carveouts || "Undisclosed")}</td>
          <td>${postureBadge(p.access_posture)}</td>
          <td class="num">
            <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" data-track-payer="${esc(p.payer_id)}">
              ${tracked ? "✓ Tracked" : "+ Track"}
            </button>
          </td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", (e) => {
        if (e.target.closest("[data-track-payer]")) return;
        selectFinderPayer(tr.dataset.topPayer, true);
      });
    });

    tbody.querySelectorAll("[data-track-payer]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        togglePayerMix(btn.dataset.trackPayer);
      });
    });
  }

  function renderStateDiscovery() {
    const bar = $("#state-payers-bar");
    if (!bar || !state.data) return;
    const st = state.selectedState;
    if (st === "ALL") {
      bar.innerHTML = "";
      return;
    }

    const matching = state.data.payers
      .filter((p) => payerMatchesState(p, st))
      .sort(
        (a, b) =>
          (isRegionalMatch(b, st) ? 1 : 0) - (isRegionalMatch(a, st) ? 1 : 0) ||
          ((a.epa_depth || {}).top_rank || 99) - ((b.epa_depth || {}).top_rank || 99)
      );

    const qhpRow = ((state.data.federal_context || {}).qhp_mr_puf_by_state || []).find((r) => r.state === st);
    const qhpNote = qhpRow
      ? ` · CMS PY2027 Exchange MR-PUF lists <strong>${fmtInt(qhpRow.unique_issuers)}</strong> ACA QHP issuers in ${esc(st)}.`
      : "";

    bar.innerHTML = `
      <div class="state-payers-head">
        <strong>${matching.length} monitored health plans</strong> active in <strong>${esc(stateNameFor(st))} (${esc(st)})</strong>${qhpNote} Click any plan to inspect its ePA readiness:
      </div>
      <div class="state-payer-chips">
        ${matching
          .map((p) => {
            const local = isRegionalMatch(p, st);
            const active = p.payer_id === state.selectedFinderPayerId ? "selected" : "";
            return `<button type="button" class="state-payer-chip ${active}" data-state-payer="${esc(p.payer_id)}">
              ${esc(p.display_name)} <span class="chip-tag">${local ? st : "NAT"}</span>
            </button>`;
          })
          .join("")}
      </div>
    `;

    bar.querySelectorAll("[data-state-payer]").forEach((btn) => {
      btn.addEventListener("click", () => selectFinderPayer(btn.dataset.statePayer, false));
    });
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
      dd.innerHTML = `<div class="typeahead-item"><div class="typeahead-sub">No monitored health plan matched "${esc(state.typeaheadQuery)}". Try Anthem, Ambetter, UHC, EviCore, or a 2-letter state code.</div></div>`;
      dd.hidden = false;
      inp.setAttribute("aria-expanded", "true");
      return;
    }

    dd.innerHTML = matches
      .map((p, i) => {
        const epa = p.epa_depth || {};
        const aliases = (epa.aliases || []).slice(0, 4).join(", ");
        const act = i === state.typeaheadIndex ? "active" : "";
        return `
        <div class="typeahead-item ${act}" role="option" data-ta-payer="${esc(p.payer_id)}" data-ta-idx="${i}">
          <div>
            <div class="typeahead-name">${esc(p.display_name)}</div>
            <div class="typeahead-sub">${esc(epa.footprint_label || p.segment)}${aliases ? " · " + esc(aliases) : ""}</div>
          </div>
          <div class="typeahead-right">
            ${wfBadge((epa.workflows || {}).pas_submit)}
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
        selectFinderPayer(el.dataset.taPayer, false);
        inp.value = state.data.payers.find((x) => x.payer_id === el.dataset.taPayer)?.display_name || "";
        state.typeaheadQuery = inp.value;
        renderFinderTypeahead(false);
      });
    });
  }

  function selectFinderPayer(payerId, scrollToResult = false) {
    if (!payerId) return;
    state.selectedFinderPayerId = payerId;
    renderTopPayers();
    renderStateDiscovery();
    renderFinderResult();
    if (scrollToResult) {
      const target = $("#find-payer-result");
      if (target) target.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function renderFinderResult() {
    const shell = $("#find-payer-result");
    if (!shell || !state.data) return;
    const p = state.data.payers.find((x) => x.payer_id === state.selectedFinderPayerId) || state.data.payers[0];
    if (!p) return;

    const epa = p.epa_depth || {};
    const wf = epa.workflows || {};
    const tracked = state.payerMix.includes(p.payer_id);
    const issueUrl = buildCorrectRecordUrl(p);
    const aliases = (epa.aliases || []).join(", ");

    shell.innerHTML = `
      <div class="finder-result-card">
        <div class="result-head">
          <div>
            <h3>${esc(p.display_name)}</h3>
            <div class="payer-seg-sub">${esc(p.parent_org)} · ${esc(epa.footprint_label || p.segment)}</div>
            ${aliases ? `<div class="result-aliases"><strong>Also searched as:</strong> ${esc(aliases)}</div>` : ""}
          </div>
          <div class="result-head-badges">
            <span class="badge ${epa.disclosure_tier === "fhir_documented" ? "badge-a3" : epa.disclosure_tier === "preview_documented" ? "badge-a2" : "badge-a0"}">${esc(epa.disclosure_tier_label || "Undisclosed Publicly")}</span>
            ${postureBadge(p.access_posture)}
            <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" id="btn-result-track">
              ${tracked ? "✓ In My Payer Mix" : "+ Add to My Payer Mix"}
            </button>
          </div>
        </div>

        <div class="result-workflow-strip">
          <div class="rwf-cell">
            <div class="rwf-name">1. Da Vinci CRD</div>
            <div>${wfBadge(wf.crd)}</div>
            <div class="rwf-sub">Real-time CDS Hooks PA check (CMS-0057-F)</div>
          </div>
          <div class="rwf-cell">
            <div class="rwf-name">2. Da Vinci DTR</div>
            <div>${wfBadge(wf.dtr)}</div>
            <div class="rwf-sub">SMART Questionnaire &amp; CQL rules</div>
          </div>
          <div class="rwf-cell">
            <div class="rwf-name">3. PAS Submit</div>
            <div>${wfBadge(wf.pas_submit)}</div>
            <div class="rwf-sub">FHIR Claim/$submit medical PA</div>
          </div>
          <div class="rwf-cell">
            <div class="rwf-name">4. PAS Push / Upd</div>
            <div>${wfBadge(wf.pas_updates_push)}</div>
            <div class="rwf-sub">$inquire, updates &amp; push alerts</div>
          </div>
          <div class="rwf-cell">
            <div class="rwf-name">5. Portal / X12 278</div>
            <div>${wfBadge(wf.portal_x12_fallback)}</div>
            <div class="rwf-sub">Operational fallback channel</div>
          </div>
          <div class="rwf-cell">
            <div class="rwf-name">6. Pharmacy Rx</div>
            <div>${wfBadge(wf.pharmacy_rx_epa)}</div>
            <div class="rwf-sub">Excluded from CMS-0057-F</div>
          </div>
        </div>

        <div class="result-scope-grid">
          <div class="scope-box">
            <div class="scope-box-title">CMS-0057-F Mandated vs. Exempt Plans (LOBs)</div>
            <div class="scope-box-val">
              <div><strong>Mandated:</strong> ${esc((epa.mandated_lobs || []).join(", ") || "—")}</div>
              <div><strong>Exempt / Separate:</strong> ${esc((epa.exempt_lobs || []).join(", ") || "—")}</div>
            </div>
          </div>
          <div class="scope-box">
            <div class="scope-box-title">Plan / LOB &amp; CPT Procedure Disclosure on FHIR API</div>
            <div class="scope-box-val">
              <div><strong>Plan Scope Disclosed:</strong> ${esc(epa.lob_scope_disclosure || "Undisclosed Publicly")}</div>
              <div><strong>Specialty / CPT List:</strong> ${esc(epa.specialty_procedure_disclosure || "Undisclosed Publicly")}</div>
            </div>
          </div>
          <div class="scope-box">
            <div class="scope-box-title">Delegated UM Carve-Outs &amp; Routing Watchouts</div>
            <div class="scope-box-val">${esc(epa.delegated_um_carveouts || "Undisclosed in public FHIR docs")}</div>
          </div>
          <div class="scope-box">
            <div class="scope-box-title">Live Public FHIR Infrastructure Signal (Plan-Net Probe)</div>
            <div class="scope-box-val">
              <strong>${esc(p.access_posture)} — ${esc(p.access_posture_label)}</strong> ·
              /metadata HTTP ${p.metadata_http_status ?? "Portal-Gated"} (${p.metadata_latency_ms != null ? p.metadata_latency_ms + " ms" : "—"}) ·
              ${p.plannet_resources_declared}/8 Plan-Net resources · Bulk: ${esc(p.bulk_publish_evidence)}
            </div>
          </div>
        </div>

        <p class="dossier-notes">${esc(epa.evidence_notes || "")}</p>

        <div class="dossier-actions">
          ${epa.evidence_url ? `<a class="btn btn-primary btn-sm" href="${esc(epa.evidence_url)}" target="_blank" rel="noopener">Primary ePA Evidence &nearr;</a>` : ""}
          <a class="btn btn-outline btn-sm" href="${esc(p.developer_portal_url)}" target="_blank" rel="noopener">Developer Portal &nearr;</a>
          <button type="button" class="btn btn-outline btn-sm" id="btn-result-plannet">Inspect Live Plan-Net Telemetry</button>
          <a class="btn btn-ghost btn-sm" href="${esc(issueUrl)}" target="_blank" rel="noopener">Correct the Record &rarr;</a>
        </div>
      </div>
    `;

    const trackBtn = $("#btn-result-track");
    if (trackBtn) trackBtn.addEventListener("click", () => togglePayerMix(p.payer_id));
    const pnBtn = $("#btn-result-plannet");
    if (pnBtn) {
      pnBtn.addEventListener("click", () => {
        state.selectedPayerId = p.payer_id;
        renderScorecard();
        switchView("plannet");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }
  }

  function renderPayerMix() {
    const body = $("#my-payer-mix-body");
    if (!body || !state.data) return;

    const trackedPayers = state.payerMix
      .map((id) => state.data.payers.find((p) => p.payer_id === id))
      .filter(Boolean);

    if (!trackedPayers.length) {
      body.innerHTML = `
        <div class="mix-empty">
          No payers pinned yet. Click <strong>+ Track</strong> on any payer above, or load a starter mix:
          <button type="button" class="btn btn-outline btn-sm" id="btn-load-sample-mix" style="margin-left:8px">Load Top 5 National Mix</button>
        </div>`;
      const sampleBtn = $("#btn-load-sample-mix");
      if (sampleBtn) {
        sampleBtn.addEventListener("click", () => {
          state.payerMix = ["uhc-optum", "elevance-anthem", "aetna", "cigna", "humana"];
          savePayerMix();
          renderTopPayers();
          renderFinderResult();
          renderPayerMix();
        });
      }
      return;
    }

    body.innerHTML = `
      <div class="table-wrap">
        <table class="data-table epa-matrix-table">
          <thead>
            <tr>
              <th>Tracked Health Plan</th>
              <th>CRD</th>
              <th>DTR</th>
              <th>PAS Submit</th>
              <th>PAS Push/Upd</th>
              <th>Plan / CPT Scope</th>
              <th>Delegated UM Risk</th>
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
                  <td>${wfBadge(wf.crd)}</td>
                  <td>${wfBadge(wf.dtr)}</td>
                  <td>${wfBadge(wf.pas_submit)}</td>
                  <td>${wfBadge(wf.pas_updates_push)}</td>
                  <td>${esc(epa.lob_scope_disclosure || "Undisclosed")}</td>
                  <td>${esc(epa.delegated_um_carveouts || "Undisclosed")}</td>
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
        selectFinderPayer(tr.dataset.mixInspect, true);
      });
    });
    body.querySelectorAll("[data-mix-remove]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        togglePayerMix(btn.dataset.mixRemove);
      });
    });
  }

  function runBrowserGeolocation() {
    const geoBar = $("#geo-status-bar");
    if (!navigator.geolocation) {
      if (geoBar) geoBar.textContent = "Browser geolocation is unavailable — choose your state from the dropdown or quick-market pills above.";
      return;
    }
    if (geoBar) geoBar.textContent = "Detecting your US state locally in your browser (no coordinates leave your device)…";
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const nearest = findNearestUsState(pos.coords.latitude, pos.coords.longitude);
        setSelectedState(
          nearest.code,
          `Detected ${nearest.name} (${nearest.code}) locally via browser geolocation — prioritizing regional plans & national payers active in ${nearest.code}.`
        );
      },
      () => {
        if (geoBar) {
          geoBar.textContent =
            "Location permission was declined or unavailable — pick your state from the dropdown or quick-market pills above.";
        }
      },
      { timeout: 8000, maximumAge: 600000 }
    );
  }

  function renderEpaView() {
    const audit = state.data.epa_audit;
    if (!audit) return;

    const noteEl = $("#epa-methodology-note");
    if (noteEl) noteEl.textContent = audit.methodology_statement;

    $("#epa-workflows-grid").innerHTML = (audit.workflows_catalog || [])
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

    const q = state.epaSearch.toLowerCase();
    const filtered = state.data.payers.filter((p) => {
      const epa = p.epa_depth || {};
      if (state.epaTierFilter !== "ALL" && epa.disclosure_tier !== state.epaTierFilter) return false;
      if (q) {
        const aliases = (epa.aliases || []).join(" ");
        const hay = `${p.display_name} ${p.parent_org} ${aliases} ${epa.delegated_um_carveouts || ""} ${epa.evidence_notes || ""} ${epa.disclosure_tier_label || ""}`.toLowerCase();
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
    tbody.innerHTML = filtered
      .map((p) => {
        const epa = p.epa_depth || {};
        const wf = epa.workflows || {};
        return `
        <tr class="clickable" data-epa-payer="${esc(p.payer_id)}">
          <td>
            <div class="payer-name-cell">${esc(p.display_name)}</div>
            <div class="payer-seg-sub">${esc(epa.disclosure_tier_label || "Undisclosed")}</div>
          </td>
          <td>${wfBadge(wf.crd)}</td>
          <td>${wfBadge(wf.dtr)}</td>
          <td>${wfBadge(wf.pas_submit)}</td>
          <td>${wfBadge(wf.pas_updates_push)}</td>
          <td>${wfBadge(wf.pharmacy_rx_epa)}</td>
          <td>${esc(epa.lob_scope_disclosure || "Undisclosed")}</td>
          <td>${esc(epa.specialty_procedure_disclosure || "Undisclosed")}</td>
          <td>${esc(epa.delegated_um_carveouts || "Undisclosed")}</td>
        </tr>`;
      })
      .join("");

    tbody.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        const payer = state.data.payers.find((x) => x.payer_id === tr.dataset.epaPayer);
        if (payer) openEpaPayerModal(payer);
      });
    });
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
    $("#header-meta").textContent = `Snapshot ${dt} · ${h.total_payers_audited} US Health Plans · ${h.total_provenance_artifacts} SHA-256 Artifacts`;

    const kpis = [
      { label: "Health Plans Audited", value: fmtInt(h.total_payers_audited), sub: "MA, Medicaid MCO, Regional Blues & QHP" },
      { label: "A3 Open Anonymous", value: fmtInt(h.posture_counts.A3), sub: `Plus ${h.posture_counts.A2} A2 open w/ metadata quirk` },
      { label: "A1 Metadata Only", value: fmtInt(h.posture_counts.A1), sub: "Search returns 401 / 404 / 500 / 502" },
      { label: "A0 Gated / Unavail", value: fmtInt(h.posture_counts.A0), sub: "API key, OAuth2, portal gate, or 503" },
      { label: "Median /metadata", value: h.median_metadata_latency_ms != null ? `${h.median_metadata_latency_ms} ms` : "—", sub: `${h.bulk_publish_ready_payers} payers advertising Bulk / Export` },
      { label: "2-County FL NPIs", value: fmtInt(h.total_county_unique_npis), sub: `${fmtInt(h.total_county_listings)} normalized payer listings` },
    ];

    $("#kpi-strip").innerHTML = kpis
      .map(
        (k) => `
      <div class="kpi-card">
        <div class="kpi-label">${esc(k.label)}</div>
        <div class="kpi-value">${esc(k.value)}</div>
        <div class="kpi-sub">${esc(k.sub)}</div>
      </div>`
      )
      .join("");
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
    const rows = getFilteredPayers();
    const tbody = $("#scorecard-tbody");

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

    $$("#posture-filters .chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        $$("#posture-filters .chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        state.postureFilter = chip.dataset.posture;
        renderScorecard();
      });
    });

    $("#segment-filter").addEventListener("change", (e) => {
      state.segmentFilter = e.target.value;
      renderScorecard();
    });

    $("#payer-search").addEventListener("input", (e) => {
      state.payerSearch = e.target.value.trim();
      renderScorecard();
    });

    $("#exp-county-filter").addEventListener("change", (e) => {
      state.expCounty = e.target.value;
      renderExplorer();
    });
    $("#exp-tier-filter").addEventListener("change", (e) => {
      state.expTier = e.target.value;
      renderExplorer();
    });
    $("#exp-issue-filter").addEventListener("change", (e) => {
      state.expIssue = e.target.value;
      renderExplorer();
    });
    $("#exp-search").addEventListener("input", (e) => {
      state.expSearch = e.target.value.trim();
      renderExplorer();
    });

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
        switchView("epa");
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
            selectFinderPayer(pid, false);
            const payerObj = state.data.payers.find((x) => x.payer_id === pid);
            findInput.value = payerObj ? payerObj.display_name : "";
            state.typeaheadQuery = findInput.value;
            renderFinderTypeahead(false);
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

    const geoBtn = $("#btn-geolocate");
    if (geoBtn) {
      geoBtn.addEventListener("click", runBrowserGeolocation);
    }

    const clearMixBtn = $("#btn-clear-mix");
    if (clearMixBtn) {
      clearMixBtn.addEventListener("click", () => {
        state.payerMix = [];
        savePayerMix();
        renderTopPayers();
        renderFinderResult();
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
        switchView("opendata");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    $("#modal-close").addEventListener("click", closeModal);
    $("#modal-backdrop").addEventListener("click", (e) => {
      if (e.target === $("#modal-backdrop")) closeModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("#modal-backdrop").hidden) closeModal();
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

      // Populate dynamic selects
      const segments = Array.from(new Set(state.data.payers.map((p) => p.segment)));
      $("#segment-filter").innerHTML =
        `<option value="ALL">All Market Segments</option>` +
        segments.map((s) => `<option value="${esc(s)}">${esc(s)}</option>`).join("");

      $("#exp-county-filter").innerHTML =
        `<option value="ALL">Both Florida Counties</option>` +
        state.data.counties_config.counties
          .map((c) => `<option value="${esc(c.county_id)}">${esc(c.county_name)}, FL</option>`)
          .join("");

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
