/* Open Lantern for Payers — Interactive Static Explorer (Zero Runtime Dependencies) */

(function () {
  "use strict";

  const state = {
    data: null,
    activeView: "scorecard",
    postureFilter: "ALL",
    segmentFilter: "ALL",
    payerSearch: "",
    selectedPayerId: null,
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
    const valid = ["scorecard", "matrix", "epa", "counties", "explorer", "opendata"];
    const target = valid.includes(viewName) ? viewName : "scorecard";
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

  function renderEpaView() {
    const audit = state.data.epa_audit;
    if (!audit) return;
    const sum = audit.summary;

    $("#epa-methodology-note").textContent = audit.methodology_statement;

    $("#epa-kpi-strip").innerHTML = [
      {
        label: "FHIR ePA Docs Published",
        val: `${sum.fhir_docs_published} / ${sum.total_payers}`,
        sub: "Public CRD/DTR/PAS IG docs (CareSource, BCBS NC)",
      },
      {
        label: "Preview / Coming Soon",
        val: `${sum.preview_coming_soon} / ${sum.total_payers}`,
        sub: "Publicly listed as Coming Soon (Optum/UHC, Aetna)",
      },
      {
        label: "Machine-Readable CPT Scope",
        val: `${sum.machine_readable_cpt_disclosed} / ${sum.total_payers}`,
        sub: "Payers publishing public FHIR-linked CPT/LOB lists",
      },
      {
        label: "Delegated UM Carve-Outs",
        val: `${sum.delegated_um_documented} / ${sum.total_payers}`,
        sub: "Verified EviCore, Carelon, Evolent, Dental or IPA splits",
      },
      {
        label: "No Public FHIR ePA Docs",
        val: `${sum.undisclosed_publicly} / ${sum.total_payers}`,
        sub: "Undisclosed publicly or portal-gated as of Dec 2026",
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
        const hay = `${p.display_name} ${p.parent_org} ${epa.delegated_um_carveouts || ""} ${epa.evidence_notes || ""} ${epa.disclosure_tier_label || ""}`.toLowerCase();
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
