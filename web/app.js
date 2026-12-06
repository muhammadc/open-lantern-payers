/* Open Lantern for Payers — Editorial Interactive Explorer (Zero Runtime Dependencies) */

(function () {
  "use strict";

  const state = {
    config: null,
    data: null,
    researchFeed: null,
    activeView: "readiness",
    overviewChartMode: "epa",
    topPayerFilter: "all",
    newsCategory: "ALL",
    payersScope: "audited",
    postureFilter: "ALL",
    epaTierFilter: "ALL",
    epaSearch: "",
    epaSortCol: "epa",
    epaSortDir: "desc",
    uniTier: "ALL",
    uniStatus: "ALL",
    uniProgram: "ALL",
    uniState: "ALL",
    uniSearch: "",
    uniSortCol: "score",
    uniSortDir: "desc",
    uniPage: 1,
    selectedState: "NJ",
    typeaheadQuery: "",
    typeaheadIndex: -1,
    payerMix: [],
    expCounty: "ALL",
    expTier: "ALL",
    expIssue: "ALL",
    expSearch: "",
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

  function tpl(str, vars) {
    return String(str || "").replace(/\{(\w+)\}/g, (_, k) =>
      vars[k] != null ? String(vars[k]) : ""
    );
  }

  function getUsStates() {
    return (state.config && state.config.usStates) || [];
  }

  function getUsStatesAlpha() {
    return [...getUsStates()].sort((a, b) => a[1].localeCompare(b[1]));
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
    } catch (_) {}
  }

  /* Theme — Light Mode by Default (#FAFAFA) */
  function initTheme() {
    const saved = safeGetStorage("olp-theme");
    const initial = saved === "dark" ? "dark" : "light";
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

  /* Interactive Floating Chart Tooltip */
  function showTooltip(evt, title, body) {
    const tip = $("#chart-tooltip");
    if (!tip) return;
    tip.innerHTML = `<div class="chart-tooltip-title">${esc(title)}</div><div class="chart-tooltip-sub">${esc(body)}</div>`;
    tip.hidden = false;
    moveTooltip(evt);
  }

  function moveTooltip(evt) {
    const tip = $("#chart-tooltip");
    if (!tip || tip.hidden) return;
    const pad = 14;
    const rect = tip.getBoundingClientRect();
    let x = evt.clientX + pad;
    let y = evt.clientY - rect.height - 10;
    if (x + rect.width > window.innerWidth - 12) {
      x = Math.max(12, evt.clientX - rect.width - pad);
    }
    if (y < 12) {
      y = evt.clientY + 16;
    }
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  }

  function hideTooltip() {
    const tip = $("#chart-tooltip");
    if (tip) tip.hidden = true;
  }

  function bindSvgTooltips(container) {
    if (!container) return;
    container.querySelectorAll("[data-tip-title]").forEach((el) => {
      el.addEventListener("mouseenter", (e) => {
        showTooltip(e, el.dataset.tipTitle || "", el.dataset.tipBody || "");
      });
      el.addEventListener("mousemove", moveTooltip);
      el.addEventListener("mouseleave", hideTooltip);
      el.addEventListener("focus", (e) => {
        const r = el.getBoundingClientRect();
        showTooltip(
          { clientX: r.left + r.width / 2, clientY: r.top },
          el.dataset.tipTitle || "",
          el.dataset.tipBody || ""
        );
      });
      el.addEventListener("blur", hideTooltip);
    });
  }

  /* View Switching */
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

  /* Regulatory Countdown Clocks */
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
                <div class="payer-seg-sub" style="margin-bottom:8px">${esc(m.cfr_citation)}</div>
                <div class="reg-scope-links">${linksHtml}</div>
              </div>`;
            })
            .join("")}
        </div>`;
    }

    if (countdownTimerId) clearInterval(countdownTimerId);
    countdownTimerId = setInterval(updateCountdownClocks, 3600000);
  }

  function fmtCompactLives(n) {
    if (!n || n <= 0) return "—";
    if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`;
    if (n >= 1000) return `${Math.round(n / 1000)}k`;
    return fmtInt(n);
  }

  function getLiveAvailityHub(payerId) {
    const p = ((state.data && state.data.payers) || []).find((x) => x.payer_id === payerId);
    if (!p || !Array.isArray(p.intermediary_hubs)) return null;
    return p.intermediary_hubs.find((h) => h.hub_id === "availity") || null;
  }

  function getHubSignal(payerId) {
    const map = (state.researchFeed && state.researchFeed.announcedPriorAuthSignals) || {};
    if (map[payerId]) return map[payerId];
    const liveAv = getLiveAvailityHub(payerId);
    if (liveAv && liveAv.prior_auth) {
      return {
        channel: "intermediary_hub",
        shortLabel: "Availity PA Hub · H1 '27",
        partner: "Availity",
        note: `Live scraped from Availity CMS-0057-F Payer List (${liveAv.as_of_label || "live"}): ${liveAv.go_live_banner || ""}`,
      };
    }
    return null;
  }

  function getHubAnnouncedPayers() {
    const payers = (state.data && state.data.payers) || [];
    return payers.filter((p) => {
      const tier = (p.epa_depth || {}).disclosure_tier;
      return tier !== "fhir_documented" && tier !== "preview_documented" && Boolean(getHubSignal(p.payer_id));
    });
  }

  /* Hero & 4-Metric Primary KPI Strip */
  function renderHeroAndKpis() {
    if (!state.data || !state.data.epa_audit) return;
    const sum = state.data.epa_audit.summary;
    const h = state.data.headline;
    const cfg = state.config || {};
    const hubCount = getHubAnnouncedPayers().length;
    const uniSum = (state.data.universe_summary && state.data.universe_summary.summary) || {};
    const universeTotal = uniSum.total_parent_orgs || (state.data.payer_universe || []).length || 476;
    const deepSharePct = uniSum.deep_audited_enrollment_share_pct != null ? uniSum.deep_audited_enrollment_share_pct : 68.7;

    const vars = {
      fhirDocs: sum.fhir_docs_published,
      hubCount,
      totalPayers: h.total_payers_audited,
      universeTotal: fmtInt(universeTotal),
      deepSharePct,
      cptCount: sum.machine_readable_cpt_disclosed,
      openApi: h.open_data_payers,
    };

    const heroH1 = $("#hero-heading");
    if (heroH1 && cfg.hero && cfg.hero.headlineTemplate) {
      heroH1.textContent = tpl(cfg.hero.headlineTemplate, vars);
    }

    const heroLead = $("#hero-lead");
    if (heroLead && cfg.hero && cfg.hero.lead) {
      heroLead.textContent = tpl(cfg.hero.lead, vars);
    }

    const allBtn = $("#btn-view-all-epa");
    if (allBtn) allBtn.innerHTML = `Explore ${h.total_payers_audited} audited &amp; ${fmtInt(universeTotal)} US payers &rarr;`;

    const tabPayers = $("#tab-payers");
    if (tabPayers) tabPayers.textContent = "All Payers";

    const scopeAudBtn = $("#btn-scope-audited");
    if (scopeAudBtn) scopeAudBtn.textContent = `Deep Audited (${h.total_payers_audited})`;

    const scopeUniBtn = $("#btn-scope-universe");
    if (scopeUniBtn) scopeUniBtn.textContent = `Full CMS-0057-F Universe (${fmtInt(universeTotal)})`;

    const epaHead = $("#epa-view-heading");
    if (epaHead && cfg.sections && cfg.sections.allPayers) {
      epaHead.textContent = tpl(cfg.sections.allPayers.headlineTemplate, vars);
    }

    const chipAll = $("#chip-epa-all");
    if (chipAll) chipAll.textContent = `All ${h.total_payers_audited}`;

    const chipHub = $("#chip-epa-hub");
    if (chipHub) chipHub.textContent = `Hub / EHR Signal (${hubCount})`;

    const snapLabel = $("#header-snapshot-label");
    if (snapLabel && state.data.generated_at_utc) {
      snapLabel.textContent = `Snapshot ${state.data.generated_at_utc.slice(0, 10)}`;
    }

    const beaconEl = $("#hero-beacon-visual");
    if (beaconEl) {
      const tot = Math.max(1, h.total_payers_audited || 100);
      const docCount = sum.fhir_docs_published || 0;
      const prevCount = sum.preview_coming_soon || 0;
      const activeSignalCount = docCount + prevCount + hubCount;
      const undisclosedCount = Math.max(0, tot - activeSignalCount);
      const aliasTotal = uniSum.total_plan_aliases || 1672;
      const R = 56;
      const C = 2 * Math.PI * R;
      const segDoc = (docCount / tot) * C;
      const segPrev = (prevCount / tot) * C;
      const segHub = (hubCount / tot) * C;
      const offDoc = 0;
      const offPrev = -segDoc;
      const offHub = -(segDoc + segPrev);

      beaconEl.innerHTML = `
        <div class="hero-beacon-card">
          <div class="beacon-head">
            <span class="beacon-eyebrow">LIVE TELEMETRY BEACON</span>
            <span class="beacon-badge">${esc(String(deepSharePct))}% US Regulated Lives</span>
          </div>
          <div class="beacon-stage">
            <svg class="beacon-svg" viewBox="0 0 180 180" width="168" height="168" role="img" aria-label="Readiness arc: ${docCount} portal FHIR ePA specs, ${prevCount} portal previews, ${hubCount} hub or EHR signals, and ${undisclosedCount} undisclosed of ${tot} plans">
              <defs>
                <radialGradient id="lanternGlow" cx="50%" cy="50%" r="50%">
                  <stop offset="0%" stop-color="#F59E0B" stop-opacity="0.28" />
                  <stop offset="55%" stop-color="#3B82F6" stop-opacity="0.08" />
                  <stop offset="100%" stop-color="#0F172A" stop-opacity="0" />
                </radialGradient>
              </defs>
              <circle cx="90" cy="90" r="82" fill="url(#lanternGlow)" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="rgba(148,163,184,0.2)" stroke-width="11" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="#10B981" stroke-width="11" stroke-linecap="butt"
                stroke-dasharray="${segDoc.toFixed(1)} ${C.toFixed(1)}" stroke-dashoffset="${offDoc.toFixed(1)}"
                transform="rotate(-90 90 90)" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="#F59E0B" stroke-width="11" stroke-linecap="butt"
                stroke-dasharray="${segPrev.toFixed(1)} ${C.toFixed(1)}" stroke-dashoffset="${offPrev.toFixed(1)}"
                transform="rotate(-90 90 90)" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="#60A5FA" stroke-width="11" stroke-linecap="butt"
                stroke-dasharray="${segHub.toFixed(1)} ${C.toFixed(1)}" stroke-dashoffset="${offHub.toFixed(1)}"
                transform="rotate(-90 90 90)" />
              <circle cx="90" cy="90" r="41" fill="rgba(15,23,42,0.72)" stroke="rgba(148,163,184,0.18)" stroke-width="1" />
              <!-- Centered Nautical Lantern Glyph -->
              <g transform="translate(74, 68)">
                <circle cx="16" cy="4" r="2.2" fill="none" stroke="#93C5FD" stroke-width="1.5" />
                <path d="M10 10.5C10 7.2 12.6 6 16 6C19.4 6 22 7.2 22 10.5" fill="none" stroke="#CBD5E1" stroke-width="1.5" stroke-linecap="round" />
                <path d="M11.5 11H20.5L21.5 13H10.5L11.5 11Z" fill="#F8FAFC" />
                <path d="M11 13H21C22 17 22 21.5 21 25.5H11C10 21.5 10 17 11 13Z" fill="#1E3A8A" stroke="#93C5FD" stroke-width="1.2" />
                <path d="M16 15.2C17.8 17.5 18.6 19.2 18.6 20.8C18.6 22.4 17.4 23.6 16 23.6C14.6 23.6 13.4 22.4 13.4 20.8C13.4 19.2 14.2 17.5 16 15.2Z" fill="#FBBF24" />
                <path d="M16 17.8C16.9 19 17.3 19.9 17.3 20.8C17.3 21.6 16.7 22.3 16 22.3C15.3 22.3 14.7 21.6 14.7 20.8C14.7 19.9 15.1 19 16 17.8Z" fill="#FEF3C7" />
                <line x1="9.6" y1="13" x2="9.6" y2="25.5" stroke="#E2E8F0" stroke-width="1.3" stroke-linecap="round" />
                <line x1="22.4" y1="13" x2="22.4" y2="25.5" stroke="#E2E8F0" stroke-width="1.3" stroke-linecap="round" />
                <rect x="9.5" y="25.5" width="13" height="2.4" rx="1" fill="#F8FAFC" />
                <path d="M10.8 27.9H21.2L22.6 31H9.4L10.8 27.9Z" fill="#93C5FD" />
              </g>
              <text x="90" y="118" text-anchor="middle" fill="#F8FAFC" font-family="var(--font-mono)" font-size="11.5" font-weight="600">${activeSignalCount}/${tot} active</text>
            </svg>
            <div class="beacon-legend">
              <div class="beacon-stat-row">
                <span class="beacon-dot" style="background:#10B981"></span>
                <span class="beacon-stat-name">Public Portal FHIR Specs</span>
                <span class="beacon-stat-val">${docCount}</span>
              </div>
              <div class="beacon-stat-row">
                <span class="beacon-dot" style="background:#F59E0B"></span>
                <span class="beacon-stat-name">Portal Preview / 2027</span>
                <span class="beacon-stat-val">${prevCount}</span>
              </div>
              <div class="beacon-stat-row">
                <span class="beacon-dot" style="background:#60A5FA"></span>
                <span class="beacon-stat-name">Hub / EHR / Early Adopter</span>
                <span class="beacon-stat-val">${hubCount}</span>
              </div>
              <div class="beacon-stat-row">
                <span class="beacon-dot" style="background:rgba(148,163,184,0.45)"></span>
                <span class="beacon-stat-name">Undisclosed Publicly</span>
                <span class="beacon-stat-val">${undisclosedCount}</span>
              </div>
            </div>
          </div>
          <div class="beacon-foot">
            <div><strong>${fmtInt(universeTotal)}</strong> CMS-0057-F parent orgs</div>
            <div><strong>${fmtInt(aliasTotal)}</strong> plan aliases indexed</div>
          </div>
        </div>`;
    }

    const kpiStrip = $("#hero-kpi-strip");
    if (kpiStrip) {
      const kpiMeta = (cfg.heroKpis || []).reduce((acc, item) => {
        acc[item.id] = item;
        return acc;
      }, {});
      const cards = [
        {
          id: "fhir-docs",
          val: sum.fhir_docs_published,
          max: sum.total_payers || 100,
          denom: `/${sum.total_payers}`,
          tone: "ok",
          label: (kpiMeta["fhir-docs"] || {}).label || "Public FHIR ePA Specs",
          context: (kpiMeta["fhir-docs"] || {}).context || "Plans publishing verifiable CRD, DTR, or PAS docs on their own portal.",
          cue: `View ${sum.fhir_docs_published} plans →`,
        },
        {
          id: "hub-announced",
          val: hubCount,
          max: sum.total_payers || 100,
          denom: `/${sum.total_payers}`,
          tone: "accent",
          label: (kpiMeta["hub-announced"] || {}).label || "Hub / EHR / Early Adopter",
          context: (kpiMeta["hub-announced"] || {}).context || "Plans on Availity's PA hub, live EHR rollouts, or CMS Early Adopter roster (no open portal spec).",
          cue: `View ${hubCount} plans →`,
        },
        {
          id: "cpt-lists",
          val: sum.machine_readable_cpt_disclosed,
          max: sum.total_payers || 100,
          denom: `/${sum.total_payers}`,
          tone: "warn",
          label: (kpiMeta["cpt-lists"] || {}).label || "Machine-Readable CPT Lists",
          context: (kpiMeta["cpt-lists"] || {}).context || "Payers publishing structured FHIR prior-auth procedure scopes publicly.",
          cue: "Inspect FHIR scope →",
        },
        {
          id: "open-plannet",
          val: h.open_data_payers,
          max: h.total_payers_audited || 100,
          denom: `/${h.total_payers_audited}`,
          tone: "navy",
          label: (kpiMeta["open-plannet"] || {}).label || "Open Plan-Net FHIR APIs",
          context: (kpiMeta["open-plannet"] || {}).context || "Health plans serving live unauthenticated provider directory bundles.",
          cue: `View ${h.open_data_payers} open APIs →`,
        },
      ];

      kpiStrip.innerHTML = cards
        .map((c) => {
          const pct = Math.min(100, Math.max(0, Math.round((c.val / Math.max(1, c.max)) * 100)));
          return `
        <button type="button" class="kpi-card kpi-card-btn kpi-tone-${esc(c.tone)}" data-kpi-id="${esc(c.id)}">
          <div>
            <div class="kpi-label">${esc(c.label)}</div>
            <div class="kpi-value">${fmtInt(c.val)}<span class="kpi-denom">${esc(c.denom)}</span></div>
            <div class="kpi-meter-track" aria-hidden="true"><span class="kpi-meter-fill" style="width:${pct}%"></span></div>
            <p class="kpi-context">${esc(c.context)}</p>
          </div>
          <span class="kpi-action-cue">${esc(c.cue)}</span>
        </button>`;
        })
        .join("");

      const openFilteredPayers = (tier, posture) => {
        state.payersScope = "audited";
        $$(".scope-btn").forEach((b) => {
          const isAud = b.dataset.payersScope === "audited";
          b.classList.toggle("active", isAud);
          b.setAttribute("aria-selected", String(isAud));
        });
        const audPanel = $("#payers-audited-panel");
        const uniPanel = $("#payers-universe-panel");
        if (audPanel) audPanel.hidden = false;
        if (uniPanel) uniPanel.hidden = true;

        state.epaTierFilter = tier;
        state.postureFilter = posture;
        state.epaSearch = "";
        const searchEl = $("#epa-search");
        if (searchEl) searchEl.value = "";
        $$("#epa-tier-filters .seg-btn").forEach((b) => {
          b.classList.toggle("active", b.dataset.epaTier === tier);
        });
        const postureSel = $("#posture-select");
        if (postureSel) postureSel.value = posture;
        switchView("payers");
        renderEpaView();
        window.scrollTo({ top: 0, behavior: "smooth" });
      };

      kpiStrip.querySelectorAll(".kpi-card-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          const id = btn.dataset.kpiId;
          if (id === "fhir-docs") openFilteredPayers("fhir_documented", "ALL");
          else if (id === "hub-announced") openFilteredPayers("hub_announced", "ALL");
          else if (id === "open-plannet") openFilteredPayers("ALL", "OPEN");
          else openFilteredPayers("ALL", "ALL");
        });
      });
    }
  }

  /* Interactive SVG Telemetry Overview Chart (Segmented: ePA Readiness | Intermediary Hubs | Plan-Net Access) */
  function renderOverviewChart() {
    const wrap = $("#overview-svg-chart");
    const titleEl = $("#overview-chart-title");
    const subEl = $("#overview-chart-subtitle");
    const legendEl = $("#overview-chart-legend");
    const hubMetaEl = $("#overview-hub-meta");
    const hubPartnersEl = $("#overview-hub-partners");
    if (!wrap || !state.data) return;

    const payers = state.data.payers || [];
    const total = payers.length || 40;

    if (hubMetaEl) {
      hubMetaEl.hidden = state.overviewChartMode !== "hubs";
      hubMetaEl.innerHTML = "";
    }
    if (hubPartnersEl) {
      hubPartnersEl.hidden = state.overviewChartMode !== "hubs";
      hubPartnersEl.innerHTML = "";
    }

    if (state.overviewChartMode === "epa") {
      if (titleEl) titleEl.textContent = `CMS-0057-F readiness tiers & workflow disclosure across ${total} US health plans`;
      if (subEl) subEl.textContent = "Separates verified public portal specs from Availity/EHR/Early-Adopter external signals. Hover any bar segment for matching plans.";
      if (legendEl) {
        legendEl.innerHTML = `
          <span class="chart-legend-item"><span class="chart-swatch" style="background:#1d4ed8"></span> Public Docs</span>
          <span class="chart-legend-item"><span class="chart-swatch" style="background:#60a5fa"></span> Portal Preview</span>
          <span class="chart-legend-item"><span class="chart-swatch" style="background:#93c5fd"></span> Hub / EHR / Early Adopter</span>
          <span class="chart-legend-item"><span class="chart-swatch" style="background:var(--chart-muted)"></span> No Public Signal</span>
        `;
      }

      const docsPayers = payers.filter((p) => (p.epa_depth || {}).disclosure_tier === "fhir_documented");
      const prevPayers = payers.filter((p) => (p.epa_depth || {}).disclosure_tier === "preview_documented");
      const hubPayers = getHubAnnouncedPayers();
      const darkCount = Math.max(0, total - docsPayers.length - prevPayers.length - hubPayers.length);

      const workflows = [
        { key: "crd", label: "CRD (Coverage Discovery)" },
        { key: "dtr", label: "DTR (Templates & Rules)" },
        { key: "pas_submit", label: "PAS Submit (Claim/$submit)" },
        { key: "pas_updates_push", label: "PAS Push & Updates" },
      ];

      const plotX = 210;
      const plotW = 450;
      const rightLabelX = plotX + plotW + 16;
      const rowH = 42;
      const topPad = 24;
      const dividerY = topPad + rowH + 10;
      const wfStartY = dividerY + 14;
      const svgW = 860;
      const svgH = wfStartY + workflows.length * rowH + 26;
      const step = Math.max(10, Math.round(total / 4));
      const ticks = [0, step, step * 2, step * 3, total];

      const gridLines = ticks
        .map((t) => {
          const x = plotX + (t / total) * plotW;
          return `
            <line x1="${x}" y1="${topPad - 6}" x2="${x}" y2="${svgH - 22}" stroke="var(--chart-grid)" stroke-width="1" />
            <text x="${x}" y="${svgH - 6}" text-anchor="middle" fill="var(--ink-tertiary)" font-size="11" font-family="var(--font-mono)">${t}</text>
          `;
        })
        .join("");

      const oBarY = topPad + 6;
      const oBarH = 24;
      const owDoc = (docsPayers.length / total) * plotW;
      const owPrev = (prevPayers.length / total) * plotW;
      const owHub = (hubPayers.length / total) * plotW;
      const owDark = Math.max(0, plotW - owDoc - owPrev - owHub);

      const overallRowSvg = `
        <text x="${plotX - 14}" y="${oBarY + 16}" text-anchor="end" fill="var(--ink)" font-size="12.5" font-weight="700">Overall Readiness (${total})</text>
        <rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${oBarY}" width="${owDoc}" height="${oBarH}" rx="3" fill="#1d4ed8"
          data-tip-title="Public FHIR ePA Docs (${docsPayers.length}/${total})"
          data-tip-body="Published specs on payer's own portal: ${esc(docsPayers.map((p) => p.display_name).join(", "))}" />
        <rect class="chart-bar-hit" tabindex="0" x="${plotX + owDoc}" y="${oBarY}" width="${owPrev}" height="${oBarH}" rx="2" fill="#60a5fa"
          data-tip-title="Public Portal Preview (${prevPayers.length}/${total})"
          data-tip-body="Listed as Preview / Coming Soon on payer portal (both also Epic CRD Live): ${esc(prevPayers.map((p) => p.display_name).join(", "))}" />
        <rect class="chart-bar-hit" tabindex="0" x="${plotX + owDoc + owPrev}" y="${oBarY}" width="${owHub}" height="${oBarH}" rx="2" fill="#93c5fd"
          data-tip-title="Hub / EHR / Early Adopter (${hubPayers.length}/${total})"
          data-tip-body="Availity Prior Auth Payer List, live EHR rollout, CMS Early Adopter, or Q4 bulletin (no open portal spec): ${esc(hubPayers.map((p) => p.display_name).join(", "))}" />
        <rect class="chart-bar-hit" tabindex="0" x="${plotX + owDoc + owPrev + owHub}" y="${oBarY}" width="${owDark}" height="${oBarH}" rx="3" fill="var(--chart-muted)" opacity="0.65"
          data-tip-title="No Public FHIR ePA Signal (${darkCount}/${total})"
          data-tip-body="${darkCount} of ${total} plans (${((100 * darkCount) / total).toFixed(1)}%) have neither public portal specs nor a named Prior Auth hub/EHR/Early-Adopter signal." />
        <text x="${rightLabelX}" y="${oBarY + 16}" fill="var(--ink)" font-size="12" font-weight="600" font-family="var(--font-mono)">${docsPayers.length} docs · ${prevPayers.length} prev · ${hubPayers.length} ext</text>
        <line x1="24" y1="${dividerY}" x2="${svgW - 16}" y2="${dividerY}" stroke="var(--chart-grid)" stroke-dasharray="3 3" stroke-width="1" />
      `;

      const rowsSvg = workflows
        .map((wf, idx) => {
          const y = wfStartY + idx * rowH;
          const docs = payers.filter((p) => ((p.epa_depth || {}).workflows || {})[wf.key] === "documented_ig");
          const prev = payers.filter((p) => {
            const s = ((p.epa_depth || {}).workflows || {})[wf.key];
            return s === "preview_hub" || s === "coming_soon" || s === "partial_deferred";
          });
          const undisc = total - docs.length - prev.length;

          const wDoc = (docs.length / total) * plotW;
          const wPrev = (prev.length / total) * plotW;
          const wUnd = Math.max(0, plotW - wDoc - wPrev);

          const docNames = docs.length ? docs.map((p) => p.display_name).join(", ") : "None yet";
          const prevNames = prev.length ? prev.map((p) => p.display_name).join(", ") : "None";
          const barY = y + 8;
          const barH = 20;
          const docWord = docs.length === 1 ? "doc" : "docs";

          return `
            <text x="${plotX - 14}" y="${barY + 14}" text-anchor="end" fill="var(--ink-secondary)" font-size="12" font-weight="500">${esc(wf.label)}</text>
            ${
              wDoc > 0
                ? `<rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${barY}" width="${wDoc}" height="${barH}" rx="3" fill="#1d4ed8"
                    data-tip-title="${esc(wf.label)} — Public Portal Docs"
                    data-tip-body="${docs.length} of ${total} payers (${((100 * docs.length) / total).toFixed(1)}%): ${esc(docNames)}" />`
                : ""
            }
            ${
              wPrev > 0
                ? `<rect class="chart-bar-hit" tabindex="0" x="${plotX + wDoc}" y="${barY}" width="${wPrev}" height="${barH}" rx="2" fill="#60a5fa"
                    data-tip-title="${esc(wf.label)} — Portal Preview / Coming Soon"
                    data-tip-body="${prev.length} of ${total} payers (${((100 * prev.length) / total).toFixed(1)}%): ${esc(prevNames)}" />`
                : ""
            }
            <rect class="chart-bar-hit" tabindex="0" x="${plotX + wDoc + wPrev}" y="${barY}" width="${wUnd}" height="${barH}" rx="3" fill="var(--chart-muted)" opacity="0.65"
              data-tip-title="${esc(wf.label)} — Undisclosed on Public Portal"
              data-tip-body="${undisc} of ${total} payers (${((100 * undisc) / total).toFixed(1)}%) have not published public portal specs for this workflow." />
            <text x="${rightLabelX}" y="${barY + 14}" fill="var(--ink-secondary)" font-size="11.5" font-family="var(--font-mono)">${docs.length} ${docWord} · ${prev.length} preview</text>
          `;
        })
        .join("");

      wrap.innerHTML = `
        <svg viewBox="0 0 ${svgW} ${svgH}" width="100%" role="img" aria-label="CMS-0057-F readiness tiers and workflow disclosure bar chart across 40 payers">
          ${gridLines}
          ${overallRowSvg}
          ${rowsSvg}
        </svg>`;
      bindSvgTooltips(wrap);
      return;
    }

    /* Mode B: Live Intermediary Hubs (Availity Gateway + Partner-Gated Ecosystem) */
    if (state.overviewChartMode === "hubs") {
      const hs = state.data.hubs_summary || {};
      const av = (hs.hubs || []).find((h) => h.hub_id === "availity");
      const avPayers = (av && av.payers) || [];
      const avTotal = avPayers.length || 24;

      if (titleEl) titleEl.textContent = `Availity CMS-0057-F FHIR Gateway (${avTotal} listed health plans) & partner-gated intermediaries`;
      if (subEl) {
        subEl.textContent = av
          ? `Live scraped ${String(av.scraped_at_utc || "").slice(0, 10)} · Companion Guide v${av.companion_guide_version || "—"} · Hover any bar for the exact Availity payer roster.`
          : "Intermediary clearinghouse hub coverage across CMS-0057-F APIs.";
      }
      if (legendEl) {
        legendEl.innerHTML = `
          <span class="chart-legend-item"><span class="chart-swatch" style="background:var(--chart-primary)"></span> Availity Listed (${avTotal})</span>
          <span class="chart-legend-item"><span class="chart-swatch" style="background:#60a5fa"></span> Matched Top ${total}</span>
        `;
      }

      if (hubMetaEl && av) {
        hubMetaEl.hidden = false;
        hubMetaEl.innerHTML = `
          <div class="hub-meta-strip">
            <div class="hub-meta-cell">
              <div class="hub-meta-label">Production Gateway</div>
              <div class="hub-meta-val">${esc(av.production_gateway_url || "https://api.availity.com")}</div>
            </div>
            <div class="hub-meta-cell">
              <div class="hub-meta-label">Production IP Status</div>
              <div class="hub-meta-val">${esc(av.production_ip_status || "To be determined")}</div>
            </div>
            <div class="hub-meta-cell">
              <div class="hub-meta-label">Non-Prod (QA) Gateway</div>
              <div class="hub-meta-val">${esc(av.qa_gateway_url || "https://qua.api.availity.com")}</div>
            </div>
            <div class="hub-meta-cell">
              <div class="hub-meta-label">Companion Guide / Roster</div>
              <div class="hub-meta-val">v${esc(av.companion_guide_version || "—")} · ${esc(av.as_of_label || "Live")}</div>
            </div>
          </div>
          <p class="hub-banner-note">
            <strong>Availity Live Routing Note:</strong> ${esc(av.go_live_banner || "")} Single shared FHIR gateway routed via <code>Availity Payer ID</code> (requires OAuth 2.0, IP whitelisting, and Availity Essentials org approval).
            <a href="${esc(av.payer_list_url)}" target="_blank" rel="noopener">Payer List &nearr;</a> ·
            <a href="${esc(av.env_urls_page)}" target="_blank" rel="noopener">Environment URLs &nearr;</a>
          </p>`;
      }

      const paList = avPayers.filter((p) => p.prior_auth);
      const prvList = avPayers.filter((p) => p.provider_access);
      const p2pList = avPayers.filter((p) => p.payer_to_payer);
      const all3List = avPayers.filter((p) => p.prior_auth && p.provider_access && p.payer_to_payer);
      const matchedList = avPayers.filter((p) => Boolean(p.matched_payer_id));

      const hubRows = [
        { label: "Prior Authorization API", items: paList, color: "var(--chart-primary)" },
        { label: "Provider Access API", items: prvList, color: "var(--chart-primary)" },
        { label: "Payer-to-Payer API", items: p2pList, color: "var(--chart-primary)" },
        { label: "All Three APIs Combined", items: all3List, color: "#1d4ed8" },
        { label: `Matched to Top ${total} Audited`, items: matchedList, color: "#60a5fa" },
      ];

      const plotX = 215;
      const plotW = 460;
      const rightLabelX = plotX + plotW + 14;
      const rowH = 40;
      const topPad = 20;
      const svgW = 840;
      const svgH = topPad + hubRows.length * rowH + 26;
      const ticks = [0, 6, 12, 18, 24];

      const gridLines = ticks
        .map((t) => {
          const x = plotX + (t / avTotal) * plotW;
          return `
            <line x1="${x}" y1="${topPad - 6}" x2="${x}" y2="${svgH - 22}" stroke="var(--chart-grid)" stroke-width="1" />
            <text x="${x}" y="${svgH - 6}" text-anchor="middle" fill="var(--ink-tertiary)" font-size="11" font-family="var(--font-mono)">${t}</text>
          `;
        })
        .join("");

      const rowsSvg = hubRows
        .map((row, idx) => {
          const y = topPad + idx * rowH;
          const cnt = row.items.length;
          const pct = ((100 * cnt) / avTotal).toFixed(0);
          const w = Math.max(4, (cnt / avTotal) * plotW);
          const names = row.items.map((x) => x.raw_payer_name).join(", ");
          const barY = y + 7;
          return `
            <text x="${plotX - 14}" y="${barY + 15}" text-anchor="end" fill="var(--ink)" font-size="12" font-weight="500">${esc(row.label)}</text>
            <rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${barY}" width="${w}" height="21" rx="3" fill="${row.color}"
              data-tip-title="${esc(row.label)} (${cnt} of ${avTotal} Availity plans)"
              data-tip-body="${esc(names)}" />
            <text x="${rightLabelX}" y="${barY + 15}" fill="var(--ink-secondary)" font-size="11.5" font-family="var(--font-mono)">${cnt}/${avTotal} plans (${pct}%)</text>
          `;
        })
        .join("");

      wrap.innerHTML = `
        <svg viewBox="0 0 ${svgW} ${svgH}" width="100%" role="img" aria-label="Availity CMS-0057-F hub payer coverage across Prior Auth, Provider Access, and Payer-to-Payer APIs">
          ${gridLines}
          ${rowsSvg}
        </svg>`;
      bindSvgTooltips(wrap);

      if (hubPartnersEl && Array.isArray(hs.partner_gated_intermediaries) && hs.partner_gated_intermediaries.length) {
        hubPartnersEl.hidden = false;
        hubPartnersEl.innerHTML = `
          <div class="hub-partners-grid">
            ${hs.partner_gated_intermediaries
              .map(
                (pg) => `
              <div class="hub-partner-card">
                <div class="blindspot-kicker">${esc(pg.visibility_posture)}</div>
                <h4>${esc(pg.hub_name)}</h4>
                <p>${esc(pg.summary)}</p>
                <a class="signal-link" href="${esc(pg.portal_url)}" target="_blank" rel="noopener">Source &nearr;</a>
              </div>`
              )
              .join("")}
          </div>`;
      }
      return;
    }

    /* Mode C: Live Plan-Net Access Posture Breakdown */
    const medLat = state.data.headline.median_metadata_latency_ms;
    if (titleEl) titleEl.textContent = `Live FHIR Plan-Net directory access posture across ${total} health plans`;
    if (subEl) subEl.textContent = `Direct unauthenticated HTTP probes · Median /metadata latency: ${medLat != null ? medLat + " ms" : "—"}.`;
    if (legendEl) {
      legendEl.innerHTML = `
        <span class="chart-legend-item"><span class="chart-swatch" style="background:var(--chart-primary)"></span> Open Data (A3 / A2)</span>
        <span class="chart-legend-item"><span class="chart-swatch" style="background:var(--chart-secondary)"></span> Metadata Only (A1)</span>
        <span class="chart-legend-item"><span class="chart-swatch" style="background:var(--chart-muted)"></span> Gated / Unavailable (A0)</span>
      `;
    }

    const postureDefs = [
      { code: "A3", label: "A3 · Open Anonymous", color: "var(--chart-primary)", desc: "Valid FHIR R4 /metadata + live unauthenticated bundles" },
      { code: "A2", label: "A2 · Open Data w/ Quirk", color: "#60a5fa", desc: "Live unauthenticated bundles, while /metadata returns 400/404" },
      { code: "A1", label: "A1 · Metadata Only", color: "var(--chart-secondary)", desc: "Public /metadata HTTP 200, resource search gated or failing" },
      { code: "A0", label: "A0 · Gated / Unavailable", color: "var(--chart-muted)", desc: "Portal registration, OAuth2/API key required, or 5xx error" },
    ];

    const plotX = 210;
    const plotW = 470;
    const rightLabelX = plotX + plotW + 14;
    const rowH = 44;
    const topPad = 24;
    const svgW = 820;
    const svgH = topPad + postureDefs.length * rowH + 26;
    const ticks = [0, 5, 10, 15, 20];

    const gridLines = ticks
      .map((t) => {
        const x = plotX + (t / 20) * plotW;
        return `
          <line x1="${x}" y1="${topPad - 6}" x2="${x}" y2="${svgH - 22}" stroke="var(--chart-grid)" stroke-width="1" />
          <text x="${x}" y="${svgH - 6}" text-anchor="middle" fill="var(--ink-tertiary)" font-size="11" font-family="var(--font-mono)">${t}</text>
        `;
      })
      .join("");

    const rowsSvg = postureDefs
      .map((pd, idx) => {
        const y = topPad + idx * rowH;
        const matched = payers.filter((p) => p.access_posture === pd.code);
        const count = matched.length;
        const pct = ((100 * count) / total).toFixed(1);
        const w = Math.max(4, (count / 20) * plotW);
        const sampleNames = matched
          .slice(0, 4)
          .map((p) => p.display_name)
          .join(", ");
        const more = matched.length > 4 ? ` +${matched.length - 4} more` : "";
        const barY = y + 8;
        const barH = 22;

        return `
          <text x="${plotX - 14}" y="${barY + 15}" text-anchor="end" fill="var(--ink)" font-size="12.5" font-weight="500">${esc(pd.label)}</text>
          <rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${barY}" width="${w}" height="${barH}" rx="3" fill="${pd.color}"
            data-tip-title="${esc(pd.label)} (${count} of ${total} · ${pct}%)"
            data-tip-body="${esc(pd.desc)}. Examples: ${esc(sampleNames)}${esc(more)}" />
          <text x="${rightLabelX}" y="${barY + 15}" fill="var(--ink-secondary)" font-size="12" font-family="var(--font-mono)">${count} plans (${pct}%)</text>
        `;
      })
      .join("");

    wrap.innerHTML = `
      <svg viewBox="0 0 ${svgW} ${svgH}" width="100%" role="img" aria-label="Live FHIR Plan-Net access posture breakdown across 40 health plans">
        ${gridLines}
        ${rowsSvg}
      </svg>`;
    bindSvgTooltips(wrap);
  }

  /* Badges, Harvey Balls & Shared Cell Renderers */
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
    if (level >= 4) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="var(--ok-ink)" stroke="var(--ok-ink)" stroke-width="1.4"/></svg>`;
    }
    if (level === 3) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--ok-ink)" stroke-width="1.4"/><path d="M8 8 L8 1.5 A6.5 6.5 0 1 1 1.5 8 Z" fill="var(--ok-ink)"/></svg>`;
    }
    if (level === 2) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--ok-ink)" stroke-width="1.4"/><path d="M8 1.5 A6.5 6.5 0 0 1 8 14.5 Z" fill="var(--ok-ink)"/></svg>`;
    }
    if (level === 1) {
      return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--warn-ink)" stroke-width="1.4"/><path d="M8 8 L8 1.5 A6.5 6.5 0 0 1 14.5 8 Z" fill="var(--warn-ink)"/></svg>`;
    }
    return `<svg class="harvey-svg" viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="6.5" fill="none" stroke="var(--border-strong)" stroke-width="1.4"/></svg>`;
  }

  function epaReadinessScore(wf) {
    const w = wf || {};
    const vals = [w.crd, w.dtr, w.pas_submit, w.pas_updates_push];
    const docsCount = vals.filter((s) => s === "documented_ig").length;
    const previewCount = vals.filter((s) => s === "preview_hub" || s === "coming_soon" || s === "partial_deferred").length;
    return docsCount * 10 + previewCount;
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
    const shortList =
      epa && Array.isArray(epa.delegated_um_short) && epa.delegated_um_short.length
        ? epa.delegated_um_short
        : ["Undisclosed"];
    return `<div class="um-tags">${shortList
      .map((t) => `<span class="um-tag ${t === "Undisclosed" ? "muted" : ""}">${esc(t)}</span>`)
      .join("")}</div>`;
  }

  function shortScopeLabel(epa, payerId = null) {
    const tier = (epa || {}).disclosure_tier;
    if (tier === "fhir_documented") return `<span class="wf-badge wf-doc">Docs · No CPT List</span>`;
    if (tier === "preview_documented") return `<span class="wf-badge wf-preview">Preview Only</span>`;
    const hub = payerId ? getHubSignal(payerId) : null;
    if (hub) {
      return `<span class="wf-badge wf-rx" title="${esc(hub.note)}">${esc(hub.shortLabel)}</span>`;
    }
    return `<span class="wf-badge wf-none">Undisclosed</span>`;
  }

  function statusBadgeHtml(status) {
    const map = {
      verified_fhir: ["Verified FHIR", "badge-a3"],
      hub_signal: ["Hub / EHR Signal", "wf-rx"],
      metadata_qhp: ["Metadata / QHP Live", "badge-a2"],
      portal_gated: ["Portal-Gated", "badge-a1"],
      registry_only: ["Registry Only", "badge-a0"],
    };
    const [lbl, cls] = map[status] || ["Registry Only", "badge-a0"];
    return `<span class="badge ${cls}">${esc(lbl)}</span>`;
  }

  function scoreCellHtml(score) {
    const s = Math.max(0, Math.min(100, Number(score) || 0));
    const tierCls = s >= 60 ? "tier-high" : s >= 30 ? "tier-mid" : s > 0 ? "tier-low" : "tier-zero";
    return `
      <span class="score-cell" title="Open Lantern 100-point Readiness Score: ${s}/100">
        <span class="score-num">${s}<span style="color:var(--ink-tertiary);font-weight:400">/100</span></span>
        <span class="score-bar-track"><span class="score-bar-fill ${tierCls}" style="width:${s}%"></span></span>
      </span>`;
  }

  function renderScorecardChecklistHtml(checksStr, score) {
    const rubric = (state.data && state.data.scorecard_rubric) || [];
    const ch = String(checksStr || "");
    const rows = rubric
      .map((item, idx) => {
        const code = ch[idx] || "U";
        const badge =
          code === "P"
            ? `<span class="wf-badge wf-doc">Verified</span>`
            : code === "H"
            ? `<span class="wf-badge wf-preview">Partial</span>`
            : `<span class="wf-badge wf-none">Undisclosed</span>`;
        return `<tr>
          <td><span class="payer-seg-sub">${esc(item.cat)} · </span><strong>${esc(item.label)}</strong></td>
          <td class="num mono">${item.max_pts} pts</td>
          <td class="num">${badge}</td>
        </tr>`;
      })
      .join("");
    return `
      <div class="scorecard-hero-row">
        <div>
          <div class="kv-k">Open Lantern Readiness Score</div>
          <div class="payer-seg-sub">Deterministic 10-criterion primary-source rubric (FHIR API + SMART + CMS-0057-F)</div>
        </div>
        <div class="scorecard-hero-num">${Number(score) || 0}<span class="scorecard-hero-denom">/100</span></div>
      </div>
      <div class="table-wrap">
        <table class="data-table">
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  }

  function triggerDownloadBlob(filename, content, mime) {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function downloadOrgReportCardJson(orgObj, deepPayer = null) {
    const rubric = (state.data && state.data.scorecard_rubric) || [];
    const checksStr = (orgObj && orgObj.checks) || (deepPayer && deepPayer.scorecard_checks) || "";
    const checklist = rubric.map((r, i) => ({
      id: r.id,
      category: r.cat,
      criterion: r.label,
      max_points: r.max_pts,
      state: checksStr[i] === "P" ? "verified" : checksStr[i] === "H" ? "partial" : "undisclosed",
    }));
    const payload = {
      report_card_version: "1.0",
      generated_at_utc: state.data ? state.data.generated_at_utc : null,
      organization: orgObj ? orgObj.name : deepPayer.display_name,
      org_id: orgObj ? orgObj.id : deepPayer.payer_id,
      open_lantern_score: orgObj ? orgObj.score : deepPayer.open_lantern_score ?? 0,
      operational_status: orgObj ? orgObj.status : deepPayer.operational_status || "unknown",
      regulated_enrollment: orgObj ? orgObj.enr : deepPayer.regulated_enrollment || 0,
      programs: orgObj ? orgObj.progs : deepPayer.lines_of_business || [],
      states: orgObj ? orgObj.states : (deepPayer.epa_depth && deepPayer.epa_depth.states) || [],
      plan_aliases: orgObj ? orgObj.aliases || [] : deepPayer.plan_aliases || [],
      fhir_base_url: orgObj ? orgObj.fhir_url : deepPayer.plannet_base_url || null,
      developer_portal_url: orgObj ? orgObj.portal_url : deepPayer.developer_portal_url || null,
      checklist,
      deep_audit: deepPayer || null,
    };
    const slug = (orgObj ? orgObj.id : deepPayer.payer_id || "payer").replace(/[^a-z0-9_-]+/gi, "-");
    triggerDownloadBlob(
      `open-lantern-report-card-${slug}.json`,
      JSON.stringify(payload, null, 2) + "\n",
      "application/json;charset=utf-8;"
    );
  }

  /* Slide-Over Payer Readiness Drawer (Deep Audited) */
  function openPayerDrawer(p) {
    if (!p) return;
    const epa = p.epa_depth || {};
    const wf = epa.workflows || {};
    const tracked = state.payerMix.includes(p.payer_id);
    const issueUrl = buildCorrectRecordUrl(p);
    const aliases = (epa.aliases || []).join(", ");
    const matchedUni = ((state.data && state.data.payer_universe) || []).find((u) => u.pid === p.payer_id) || null;

    $("#drawer-kicker").textContent = `${p.segment} · ${epa.footprint_label || "United States"}`;
    $("#drawer-title").textContent = p.display_name;
    $("#drawer-subtitle").textContent = `${p.parent_org}${aliases ? " · Also: " + aliases : ""}`;

    const resPills = (state.data.plannet_resources || [])
      .map((r) => {
        const ok = p.resource_matrix && p.resource_matrix[r];
        return `<span class="res-pill ${ok ? "present" : "missing"}">${ok ? "✓" : "–"} ${esc(r)}</span>`;
      })
      .join("");

    const hubSignal = getHubSignal(p.payer_id);
    const hubBadgeHtml = hubSignal
      ? `<span class="wf-badge wf-rx" title="${esc(hubSignal.note)}">${esc(hubSignal.shortLabel)}</span>`
      : "";

    const liveHubs = Array.isArray(p.intermediary_hubs) ? p.intermediary_hubs : [];
    const liveHubsHtml = liveHubs
      .map((lh) => {
        const apis = [
          lh.prior_auth ? "Prior Auth ✓" : "Prior Auth —",
          lh.provider_access ? "Provider Access ✓" : "Provider Access —",
          lh.payer_to_payer ? "Payer-to-Payer ✓" : "Payer-to-Payer —",
        ].join(" · ");
        return `
          <div class="live-hub-card">
            <h5>Live Intermediary Hub: ${esc(lh.hub_name || "Availity FHIR Gateway")}</h5>
            <div class="dossier-kv" style="margin-top:8px">
              <div class="kv-item"><div class="kv-k">Listed As (${esc(lh.as_of_label || "Live")})</div><div class="kv-v">${esc(lh.raw_payer_name)}</div></div>
              <div class="kv-item"><div class="kv-k">Gateway URLs</div><div class="kv-v mono">${esc(lh.production_gateway_url || "—")} · QA: ${esc(lh.qa_gateway_url || "—")}</div></div>
              <div class="kv-item"><div class="kv-k">APIs Listed on Hub</div><div class="kv-v">${esc(apis)}</div></div>
              <div class="kv-item"><div class="kv-k">Guide &amp; Prod IP</div><div class="kv-v mono">v${esc(lh.companion_guide_version || "—")} · IP: ${esc(lh.production_ip_status || "TBD")}</div></div>
            </div>
            <p>${esc(lh.go_live_banner || "")} Routed via shared gateway using Availity Payer ID. Scraped <span class="mono">${esc(String(lh.scraped_at_utc || "").slice(0, 10))}</span> (SHA-256 <span class="mono">${esc(String(lh.payer_list_sha256 || "").slice(0, 12))}…</span>).</p>
            <div style="margin-top:8px;display:flex;gap:12px;flex-wrap:wrap">
              ${lh.payer_list_url ? `<a class="signal-link" href="${esc(lh.payer_list_url)}" target="_blank" rel="noopener">Availity Payer List &nearr;</a>` : ""}
              ${lh.env_urls_page ? `<a class="signal-link" href="${esc(lh.env_urls_page)}" target="_blank" rel="noopener">Companion Guide URLs &nearr;</a>` : ""}
            </div>
          </div>`;
      })
      .join("");

    const relatedSignals = ((state.researchFeed && state.researchFeed.articles) || []).filter(
      (a) => Array.isArray(a.payerIds) && a.payerIds.includes(p.payer_id)
    );
    const totalSourcesCount = liveHubs.length + relatedSignals.length;
    const signalsSectionHtml = totalSourcesCount
      ? `
      <details class="drawer-section" open>
        <summary><span>5. Live Intermediary Hubs &amp; Supplemental Announcements</span><span class="disclosure-hint">${totalSourcesCount} ${totalSourcesCount === 1 ? "Source" : "Sources"}</span></summary>
        <div class="drawer-section-body">
          ${liveHubsHtml}
          <div class="drawer-signal-list">
            ${relatedSignals
              .map(
                (a) => `
              <div class="drawer-signal-item">
                <div class="drawer-signal-head">
                  <span>${esc(a.source)}</span>
                  <span class="mono">${esc(a.dateLabel)}</span>
                </div>
                <h5>${esc(a.title)}</h5>
                <p>${esc(a.summary)}</p>
                <a class="signal-link" href="${esc(a.url)}" target="_blank" rel="noopener">Read primary source &nearr;</a>
              </div>`
              )
              .join("")}
          </div>
        </div>
      </details>`
      : "";

    const regLivesText =
      p.regulated_enrollment > 0
        ? `${fmtInt(p.regulated_enrollment)} lives (MA: ${fmtInt(p.ma_enrollment)} · Medicaid MCO: ${fmtInt(p.medicaid_mco_enrollment)})`
        : "Not reported in federal MA/MCO files";

    $("#drawer-body").innerHTML = `
      <div class="drawer-badges">
        <span class="badge ${
          epa.disclosure_tier === "fhir_documented"
            ? "badge-a3"
            : epa.disclosure_tier === "preview_documented"
            ? "badge-a2"
            : "badge-a0"
        }">${esc(epa.disclosure_tier_label || "Undisclosed Publicly")}</span>
        ${hubBadgeHtml}
        ${postureBadge(p.access_posture)}
        <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" id="drawer-track-btn">
          ${tracked ? "✓ In My Payer Mix" : "+ Track in My Mix"}
        </button>
      </div>

      <details class="drawer-section" open>
        <summary><span>1. 6-Workflow ePA Readiness Breakdown</span><span class="disclosure-hint">CMS-0057-F</span></summary>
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
        <summary><span>2. Plan / LOB, Regulated Scale &amp; CPT Procedure Scope</span><span class="disclosure-hint">Scope Audit</span></summary>
        <div class="drawer-section-body">
          <div class="dossier-kv" style="margin-bottom:10px">
            <div class="kv-item"><div class="kv-k">Plan Scope on FHIR</div><div class="kv-v">${esc(epa.lob_scope_disclosure || "Undisclosed")}</div></div>
            <div class="kv-item"><div class="kv-k">Specialty / CPT List</div><div class="kv-v">${esc(epa.specialty_procedure_disclosure || "Undisclosed")}</div></div>
            <div class="kv-item"><div class="kv-k">CMS Regulated Enrollment</div><div class="kv-v mono">${esc(regLivesText)}</div></div>
            <div class="kv-item"><div class="kv-k">CMS-0057-F Calendar</div><div class="kv-v">${esc(p.compliance_calendar || "Jan 1, 2027 (Mandated Plans)")}</div></div>
          </div>
          <div style="margin-bottom:6px"><strong>CMS-0057-F Mandated LOBs:</strong> ${esc((epa.mandated_lobs || []).join(", ") || "—")}</div>
          <div><strong>Exempt / Separate LOBs:</strong> ${esc((epa.exempt_lobs || []).join(", ") || "—")}</div>
        </div>
      </details>

      <details class="drawer-section" open>
        <summary><span>3. Delegated UM Carve-Outs &amp; Verification Notes</span><span class="disclosure-hint">Routing Risk</span></summary>
        <div class="drawer-section-body">
          <div style="margin-bottom:10px">${umTagsHtml(epa)}</div>
          <p class="dossier-notes" style="margin-top:0">${esc(epa.delegated_um_carveouts || "Undisclosed in public FHIR docs.")}</p>
          <p class="dossier-notes" style="margin-bottom:0">${esc(epa.evidence_notes || "")}</p>
        </div>
      </details>

      <details class="drawer-section">
        <summary><span>4. Live Public FHIR Plan-Net Telemetry</span><span class="disclosure-hint">${esc(p.access_posture)} · ${p.plannet_resources_declared}/8 Res</span></summary>
        <div class="drawer-section-body">
          <div class="dossier-kv">
            <div class="kv-item"><div class="kv-k">/metadata HTTP</div><div class="kv-v">${p.metadata_http_status ?? "Portal-Gated"} (${p.metadata_latency_ms != null ? p.metadata_latency_ms + " ms" : "—"})</div></div>
            <div class="kv-item"><div class="kv-k">Live Search / Pagination</div><div class="kv-v">HTTP ${p.smoke_http_status ?? "—"} · ${esc(p.pagination_status)}</div></div>
            <div class="kv-item"><div class="kv-k">FHIR Server</div><div class="kv-v">${esc(p.software_name || "Undisclosed")}</div></div>
            <div class="kv-item"><div class="kv-k">CMS-4208-F2 Bulk</div><div class="kv-v">${esc(p.bulk_publish_evidence)}</div></div>
          </div>
          <div class="pill-grid">${resPills}</div>
          <div class="dossier-url">
            <div class="url-copy-row">
              <span><strong>Base URL:</strong> ${esc(p.plannet_base_url || "None published (portal gated)")}</span>
              ${p.plannet_base_url ? `<button type="button" class="btn btn-outline btn-sm" id="btn-copy-url">Copy</button>` : ""}
            </div>
            <div><strong>SHA-256:</strong> ${esc(p.metadata_sha256 ? p.metadata_sha256.slice(0, 24) + "…" : "—")}</div>
          </div>
        </div>
      </details>
      ${signalsSectionHtml}
    `;

    $("#drawer-footer").innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${epa.evidence_url ? `<a class="btn btn-primary btn-sm" href="${esc(epa.evidence_url)}" target="_blank" rel="noopener">Primary Evidence &nearr;</a>` : ""}
        <a class="btn btn-outline btn-sm" href="${esc(p.developer_portal_url)}" target="_blank" rel="noopener">Developer Portal &nearr;</a>
        <button type="button" class="btn btn-outline btn-sm" id="btn-download-report-card">Report Card JSON &darr;</button>
      </div>
      <a class="btn btn-ghost btn-sm" href="${esc(issueUrl)}" target="_blank" rel="noopener">Correct the Record &rarr;</a>
    `;

    const dlBtn = $("#btn-download-report-card");
    if (dlBtn) {
      dlBtn.addEventListener("click", () => downloadOrgReportCardJson(matchedUni, p));
    }

    const dTrack = $("#drawer-track-btn");
    if (dTrack) {
      dTrack.addEventListener("click", () => {
        togglePayerMix(p.payer_id);
        openPayerDrawer(p);
      });
    }

    const copyBtn = $("#btn-copy-url");
    if (copyBtn && p.plannet_base_url) {
      copyBtn.addEventListener("click", () => {
        if (navigator.clipboard) {
          navigator.clipboard.writeText(p.plannet_base_url).catch(() => {});
        }
        copyBtn.textContent = "Copied";
        setTimeout(() => {
          copyBtn.textContent = "Copy";
        }, 1600);
      });
    }

    $("#payer-drawer-backdrop").hidden = false;
  }

  /* Slide-Over Report Card Drawer for ANY of the 476 CMS-0057-F Universe Organizations */
  function openUniverseReportCardDrawer(org) {
    if (!org) return;
    if (org.pid) {
      const deep = (state.data.payers || []).find((x) => x.payer_id === org.pid);
      if (deep) {
        openPayerDrawer(deep);
        return;
      }
    }

    const slug = (state.data && state.data.repo_slug) || "muhammadc/open-lantern-payers";
    const params = new URLSearchParams({
      template: "correct-the-record.yml",
      labels: "correct-the-record,triage",
      title: `[Deep Audit / Endpoint]: ${org.name}`,
      payer_or_npi: org.id,
      details: `CMS-0057-F Universe Org: ${org.name} (Rank #${org.r}, Score ${org.score}/100)\nPrograms: ${(org.progs || []).join(", ")}\nRegulated MA + Medicaid MCO lives: ${fmtInt(org.enr)}\n\nPlease share the payer's public Plan-Net or CMS-0057-F developer portal URL:`,
    });
    const issueUrl = `https://github.com/${slug}/issues/new?${params.toString()}`;

    const statesLabel = (org.states || []).length ? org.states.join(", ") : org.ffs ? "State Agency" : "Multi-State";
    $("#drawer-kicker").textContent = `CMS-0057-F Registry #${org.r} · ${(org.progs || []).join(" · ")}`;
    $("#drawer-title").textContent = org.name;
    $("#drawer-subtitle").textContent = `Markets: ${statesLabel} · ${org.cal || "Jan 1, 2027"}`;

    const aliases = org.aliases || [];
    const aliasesSection = aliases.length
      ? `
      <details class="drawer-section" open>
        <summary><span>3. Included Plan &amp; Brand Names</span><span class="disclosure-hint">${aliases.length} Plans</span></summary>
        <div class="drawer-section-body">
          <div class="alias-pill-list">
            ${aliases.map((al) => `<span class="um-tag">${esc(al)}</span>`).join("")}
          </div>
        </div>
      </details>`
      : "";

    const avApis = [];
    if (org.av_pa) avApis.push("Prior Auth ✓");
    if (org.av_prv) avApis.push("Provider Access ✓");
    if (org.av_p2p) avApis.push("Payer-to-Payer ✓");

    $("#drawer-body").innerHTML = `
      <div class="drawer-badges">
        ${statusBadgeHtml(org.status)}
        <span class="badge badge-a0">${org.score}/100 Score</span>
        ${org.sig ? `<span class="wf-badge wf-rx">${esc(org.sig)}</span>` : ""}
      </div>

      <details class="drawer-section" open>
        <summary><span>1. Open Lantern 100-Point Readiness Scorecard</span><span class="disclosure-hint">${org.score}/100</span></summary>
        <div class="drawer-section-body">
          ${renderScorecardChecklistHtml(org.checks, org.score)}
        </div>
      </details>

      <details class="drawer-section" open>
        <summary><span>2. Federal Enrollment &amp; Live Endpoint Telemetry</span><span class="disclosure-hint">${org.http ? "HTTP " + org.http : "Registry"}</span></summary>
        <div class="drawer-section-body">
          <div class="dossier-kv" style="margin-bottom:10px">
            <div class="kv-item"><div class="kv-k">Regulated Lives (MA + MCO)</div><div class="kv-v mono">${org.enr > 0 ? fmtInt(org.enr) : "State FFS / Exchange"}</div></div>
            <div class="kv-item"><div class="kv-k">CMS-0057-F Calendar</div><div class="kv-v">${esc(org.cal || "—")}</div></div>
            <div class="kv-item"><div class="kv-k">Live Probe HTTP / Latency</div><div class="kv-v mono">${org.http != null ? `HTTP ${org.http} (${org.lat != null ? org.lat + " ms" : "—"})` : "Not yet probed"}</div></div>
            <div class="kv-item"><div class="kv-k">FHIR / SMART Discovery</div><div class="kv-v mono">${esc(org.fver || "—")} · SMART: ${org.smart ? "HTTP 200 ✓" : "—"}</div></div>
          </div>
          ${
            org.fhir_url
              ? `<div class="dossier-url">
                  <div class="url-copy-row">
                    <span><strong>FHIR Endpoint:</strong> ${esc(org.fhir_url)}</span>
                    <button type="button" class="btn btn-outline btn-sm" id="btn-copy-url">Copy</button>
                  </div>
                  ${org.sw ? `<div><strong>FHIR Platform:</strong> ${esc(org.sw)}</div>` : ""}
                </div>`
              : `<p class="dossier-notes">No public unauthenticated FHIR base URL linked yet. Use <strong>Submit FHIR Endpoint</strong> below to nominate this organization for live probing.</p>`
          }
          ${
            avApis.length
              ? `<div class="live-hub-card" style="margin-top:12px"><h5>Live Availity CMS-0057-F Hub Listing</h5><p>${esc(avApis.join(" · "))}. Routed via shared gateway <code>https://api.availity.com</code> (rolling H1 2027 go-lives).</p></div>`
              : ""
          }
        </div>
      </details>
      ${aliasesSection}
    `;

    $("#drawer-footer").innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${org.portal_url ? `<a class="btn btn-primary btn-sm" href="${esc(org.portal_url)}" target="_blank" rel="noopener">Official Portal / URL &nearr;</a>` : ""}
        <button type="button" class="btn btn-outline btn-sm" id="btn-download-report-card">Report Card JSON &darr;</button>
      </div>
      <a class="btn btn-ghost btn-sm" href="${esc(issueUrl)}" target="_blank" rel="noopener">Submit FHIR Endpoint &rarr;</a>
    `;

    const dlBtn = $("#btn-download-report-card");
    if (dlBtn) {
      dlBtn.addEventListener("click", () => downloadOrgReportCardJson(org, null));
    }

    const copyBtn = $("#btn-copy-url");
    if (copyBtn && org.fhir_url) {
      copyBtn.addEventListener("click", () => {
        if (navigator.clipboard) {
          navigator.clipboard.writeText(org.fhir_url).catch(() => {});
        }
        copyBtn.textContent = "Copied";
        setTimeout(() => {
          copyBtn.textContent = "Copy";
        }, 1600);
      });
    }

    $("#payer-drawer-backdrop").hidden = false;
  }

  function closePayerDrawer() {
    const bd = $("#payer-drawer-backdrop");
    if (bd) bd.hidden = true;
  }

  /* Practice Payer Mix Watchlist */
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

  function exportPayerMixCsv() {
    if (!state.data || !state.payerMix.length) return;
    const tracked = state.payerMix
      .map((id) => state.data.payers.find((p) => p.payer_id === id))
      .filter(Boolean);
    const headers = [
      "payer_id",
      "display_name",
      "disclosure_tier",
      "hub_ehr_signal",
      "crd",
      "dtr",
      "pas_submit",
      "pas_updates_push",
      "delegated_um",
      "plannet_posture",
      "plannet_base_url",
    ];
    const csvEsc = (v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`;
    const rows = [
      headers.join(","),
      ...tracked.map((p) => {
        const epa = p.epa_depth || {};
        const wf = epa.workflows || {};
        const hub = getHubSignal(p.payer_id);
        return [
          p.payer_id,
          p.display_name,
          epa.disclosure_tier_label || "",
          hub ? hub.shortLabel : "",
          wf.crd || "",
          wf.dtr || "",
          wf.pas_submit || "",
          wf.pas_updates_push || "",
          (epa.delegated_um_short || []).join("; "),
          p.access_posture,
          p.plannet_base_url || "",
        ]
          .map(csvEsc)
          .join(",");
      }),
    ].join("\n");
    const blob = new Blob([rows], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "open-lantern-practice-payer-mix.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  /* US State Helpers & Tile Map */
  function payerStates(p) {
    return p.epa_depth && Array.isArray(p.epa_depth.states) ? p.epa_depth.states : ["NATIONAL"];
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
    const m = getUsStates().find((s) => s[0] === code);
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
      el.innerHTML = `Select any state square below to view monitored health plans active in that market.`;
      return;
    }
    const counts = statePayerCounts(target);
    const regionalText =
      counts.regional > 0
        ? `${counts.regional} regional + ${counts.national} national`
        : `${counts.national} national plans`;
    const verb = hoverCode && hoverCode !== state.selectedState ? "Select to filter:" : "Selected market:";
    el.innerHTML = `${verb} <strong>${esc(stateNameFor(target))} (${esc(target)})</strong>: <strong>${counts.total}</strong> monitored payers (${regionalText}).`;
  }

  function renderUsTileMap() {
    const mapEl = $("#us-tile-map");
    if (!mapEl || !state.data) return;

    mapEl.innerHTML = getUsStates()
      .map(([code, name, col, row]) => {
        const counts = statePayerCounts(code);
        const cls = [
          "us-tile",
          counts.regional > 0 ? "has-regional" : "national-only",
          state.selectedState === code ? "selected" : "",
        ]
          .filter(Boolean)
          .join(" ");
        const tip = `${name} (${code}): ${counts.total} monitored payers (${counts.regional} regional, ${counts.national} national).`;
        return `<button type="button" class="${cls}" data-tile-state="${code}" style="grid-column:${col};grid-row:${row}" title="${esc(tip)}" aria-label="${esc(tip)}" aria-pressed="${state.selectedState === code}">${code}</button>`;
      })
      .join("");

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

  /* Typeahead Search (All 476 CMS-0057-F Orgs + 1,542+ Plan Aliases) */
  function searchPayersTypeahead(query) {
    const q = (query || "").trim().toLowerCase();
    const deepAll = state.data ? state.data.payers : [];
    const uniAll = (state.data && state.data.payer_universe) || [];
    const matchedState = getUsStates().find((s) => s[0].toLowerCase() === q || s[1].toLowerCase() === q);

    const scored = [];
    const seenPids = new Set();

    for (const p of deepAll) {
      const epa = p.epa_depth || {};
      const aliases = [...(epa.aliases || []), ...(p.plan_aliases || [])];
      const states = payerStates(p);
      let score = 0;
      let matchedAlias = null;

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
        const aliasStarts = aliases.find((a) => a.toLowerCase().startsWith(q));
        const aliasHit = aliasStarts || aliases.find((a) => a.toLowerCase().includes(q));
        const um = (epa.delegated_um_carveouts || "").toLowerCase();
        const fp = (epa.footprint_label || "").toLowerCase();

        if (dn.startsWith(q) || pid.startsWith(q) || aliasStarts) {
          score += 130;
          if (aliasStarts && !dn.includes(q)) matchedAlias = aliasStarts;
        } else if (dn.includes(q) || po.includes(q) || aliasHit) {
          score += 95;
          if (aliasHit && !dn.includes(q)) matchedAlias = aliasHit;
        }
        if (matchedState && (states.includes(matchedState[0]) || states.includes("NATIONAL"))) {
          score += states.includes(matchedState[0]) ? 110 : 50;
        }
        if (um.includes(q) || fp.includes(q)) score += 60;
      }

      if (score > 0) {
        seenPids.add(p.payer_id);
        scored.push({ kind: "deep", payer: p, org: null, score, matchedAlias });
      }
    }

    // Also search the remaining 436 CMS-0057-F universe orgs & their plan aliases when user types a query
    if (q) {
      for (const o of uniAll) {
        if (o.pid && seenPids.has(o.pid)) continue;
        const nameL = (o.name || "").toLowerCase();
        const idL = (o.id || "").toLowerCase();
        const aliases = o.aliases || [];
        const aliasStarts = aliases.find((a) => a.toLowerCase().startsWith(q));
        const aliasHit = aliasStarts || aliases.find((a) => a.toLowerCase().includes(q));
        let score = 0;
        let matchedAlias = null;

        if (nameL.startsWith(q) || idL.startsWith(q) || aliasStarts) {
          score += 115;
          if (aliasStarts && !nameL.includes(q)) matchedAlias = aliasStarts;
        } else if (nameL.includes(q) || idL.includes(q) || aliasHit) {
          score += 80;
          if (aliasHit && !nameL.includes(q)) matchedAlias = aliasHit;
        }
        if (matchedState && (o.states || []).includes(matchedState[0])) {
          score += 70;
        }
        if (score > 0) {
          score += Math.min(15, Math.floor((o.score || 0) / 10));
          scored.push({ kind: "uni", payer: null, org: o, score, matchedAlias });
        }
      }
    }

    scored.sort(
      (a, b) =>
        b.score - a.score ||
        ((b.org ? b.org.score : b.payer.open_lantern_score) || 0) -
          ((a.org ? a.org.score : a.payer.open_lantern_score) || 0)
    );
    return scored.slice(0, 10);
  }

  /* Readiness Landing View */
  function renderReadinessLanding() {
    if (!state.data || !state.data.epa_audit) return;
    const sum = state.data.epa_audit.summary;
    const h = state.data.headline;
    const cfg = state.config || {};

    const summaryLine = $("#readiness-summary-line");
    if (summaryLine) {
      const template =
        (cfg.sections && cfg.sections.topPayers && cfg.sections.topPayers.subTemplate) ||
        "{fhirDocs} of {totalPayers} plans publish public FHIR ePA specs, {hubCount} are announced via Availity or EHR hubs, {cptCount} publish FHIR CPT lists, and {openApi} run open Plan-Net APIs. Select any row for the full dossier.";
      summaryLine.textContent = tpl(template, {
        fhirDocs: sum.fhir_docs_published,
        hubCount: getHubAnnouncedPayers().length,
        totalPayers: sum.total_payers,
        cptCount: sum.machine_readable_cpt_disclosed,
        openApi: h.open_data_payers,
      });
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
    if (explainerEl && cfg.epaExplainer) {
      const stepsHtml = (cfg.epaExplainer.steps || [])
        .map(
          (st) => `
          <div class="explainer-step">
            <div class="explainer-step-num">${esc(st.step)} · ${esc(st.code)}</div>
            <h4>${esc(st.title)}</h4>
            <p>${esc(st.summary)}</p>
          </div>`
        )
        .join("");
      const notesHtml = (cfg.epaExplainer.notes || [])
        .map(
          (n) => `
          <div class="explainer-note-box">
            <strong>${esc(n.title)}</strong>
            ${esc(n.body)}
          </div>`
        )
        .join("");
      explainerEl.innerHTML = `<div class="explainer-flow">${stepsHtml}</div><div class="explainer-non0057">${notesHtml}</div>`;
    }

    const sel = $("#find-state-select");
    if (sel) {
      if (sel.options.length <= 1) {
        sel.innerHTML =
          `<option value="ALL">All US States</option>` +
          getUsStatesAlpha()
            .map((s) => `<option value="${s[0]}">${s[1]} (${s[0]})</option>`)
            .join("");
      }
      sel.value = state.selectedState;
    }

    renderOverviewChart();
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
    const enrTag =
      p.regulated_enrollment > 0 ? ` · ${fmtCompactLives(p.regulated_enrollment)} reg. lives` : "";
    return `
      <tr class="clickable" data-payer-row="${esc(p.payer_id)}">
        <td>
          <div class="payer-name-cell">${esc(p.display_name)}${localTag}</div>
          <div class="payer-seg-sub">${esc(epa.footprint_label || p.parent_org)}${esc(enrTag)}</div>
        </td>
        <td>${wfMiniStrip(wf)}</td>
        <td>${shortScopeLabel(epa, p.payer_id)}</td>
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

    let list = state.data.payers
      .filter((p) => (p.epa_depth || {}).is_top_payer)
      .sort((a, b) => ((a.epa_depth || {}).top_rank || 99) - ((b.epa_depth || {}).top_rank || 99));

    if (state.topPayerFilter === "active_epa") {
      list = list.filter((p) => {
        const tier = (p.epa_depth || {}).disclosure_tier;
        return tier === "fhir_documented" || tier === "preview_documented" || Boolean(getHubSignal(p.payer_id));
      });
    } else if (state.topPayerFilter === "open_plannet") {
      list = list.filter((p) => p.access_posture === "A3" || p.access_posture === "A2");
    }

    tbody.innerHTML = list.map((p) => renderPayerRow(p, null, false)).join("");
    bindPayerTableEvents(tbody);
  }

  function renderStateResults() {
    const wrap = $("#state-results-wrap");
    if (!wrap || !state.data) return;
    const st = state.selectedState;

    if (st === "ALL") {
      const quickStates =
        (state.config && state.config.sections && state.config.sections.findPayer && state.config.sections.findPayer.quickStates) ||
        ["NJ", "CA", "TX", "FL", "NY", "WA", "MA", "PA"];
      wrap.innerHTML = `
        <div class="state-empty-box">
          <div class="state-results-title">Select a state on the map</div>
          <p>Click any state square on the left to inspect every monitored regional and national health plan active in that market.</p>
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
        <table class="data-table" id="state-results-table">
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
                const hub = getHubSignal(p.payer_id);
                const hubSub = hub
                  ? `<div style="margin-top:4px"><span class="wf-badge wf-rx" title="${esc(hub.note)}">${esc(hub.shortLabel)}</span></div>`
                  : "";
                return `
                <tr class="clickable" data-payer-row="${esc(p.payer_id)}">
                  <td>
                    <div class="payer-name-cell">${esc(p.display_name)} ${tag}</div>
                    ${umShort ? `<div class="payer-seg-sub">UM: ${esc(umShort)}</div>` : ""}
                    ${hubSub}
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
      .map((item, i) => {
        const act = i === state.typeaheadIndex ? "active" : "";
        if (item.kind === "deep") {
          const p = item.payer;
          const epa = p.epa_depth || {};
          const aliasNote = item.matchedAlias
            ? `Matched plan: ${item.matchedAlias}`
            : (epa.aliases || []).slice(0, 3).join(", ");
          return `
          <div class="typeahead-item ${act}" role="option" data-ta-payer="${esc(p.payer_id)}" data-ta-idx="${i}">
            <div>
              <div class="typeahead-name">${esc(p.display_name)}</div>
              <div class="typeahead-sub">${esc(epa.footprint_label || p.segment)}${aliasNote ? " · " + esc(aliasNote) : ""}</div>
            </div>
            <div class="typeahead-right">
              ${shortScopeLabel(epa, p.payer_id)}
              ${postureBadge(p.access_posture)}
            </div>
          </div>`;
        }
        const o = item.org;
        const sub = item.matchedAlias
          ? `Matched plan: ${item.matchedAlias} · ${(o.progs || []).join(", ")}`
          : `${(o.progs || []).join(", ")}${(o.states || []).length ? " · " + o.states.slice(0, 4).join(", ") : ""}`;
        return `
        <div class="typeahead-item ${act}" role="option" data-ta-uni="${esc(o.id)}" data-ta-idx="${i}">
          <div>
            <div class="typeahead-name">${esc(o.name)}</div>
            <div class="typeahead-sub">${esc(sub)}</div>
          </div>
          <div class="typeahead-right">
            ${statusBadgeHtml(o.status)}
            <span class="badge badge-a0">${o.score}/100</span>
          </div>
        </div>`;
      })
      .join("");
    dd.hidden = false;
    inp.setAttribute("aria-expanded", "true");

    dd.querySelectorAll("[data-ta-payer], [data-ta-uni]").forEach((el) => {
      el.addEventListener("mousedown", (e) => {
        e.preventDefault();
        if (el.dataset.taPayer) {
          const payer = state.data.payers.find((x) => x.payer_id === el.dataset.taPayer);
          if (payer) {
            inp.value = payer.display_name;
            state.typeaheadQuery = inp.value;
            renderFinderTypeahead(false);
            openPayerDrawer(payer);
          }
        } else if (el.dataset.taUni) {
          const org = (state.data.payer_universe || []).find((x) => x.id === el.dataset.taUni);
          if (org) {
            inp.value = org.name;
            state.typeaheadQuery = inp.value;
            renderFinderTypeahead(false);
            openUniverseReportCardDrawer(org);
          }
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

    const exportBtn = $("#btn-export-mix");
    if (exportBtn) exportBtn.hidden = trackedPayers.length === 0;

    if (!trackedPayers.length) {
      body.innerHTML = `
        <div class="mix-empty">
          <span>No payers pinned yet. Click <strong>+ Track</strong> on any payer, or load a starter mix.</span>
          <button type="button" class="btn btn-outline btn-sm" id="btn-load-sample-mix">Load Top 5 National</button>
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
        <table class="data-table">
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
                  <td>${shortScopeLabel(epa, p.payer_id)}</td>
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

  /* View 2: All 40 Payers (Sortable + Filterable Ledger) */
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
      const hub = getHubSignal(p.payer_id);
      if (state.epaTierFilter === "hub_announced") {
        if (!hub || epa.disclosure_tier === "fhir_documented" || epa.disclosure_tier === "preview_documented") return false;
      } else if (state.epaTierFilter !== "ALL" && epa.disclosure_tier !== state.epaTierFilter) {
        return false;
      }
      if (state.postureFilter === "OPEN") {
        if (p.access_posture !== "A3" && p.access_posture !== "A2") return false;
      } else if (state.postureFilter !== "ALL" && p.access_posture !== state.postureFilter) {
        return false;
      }
      if (q) {
        const aliases = (epa.aliases || []).join(" ");
        const states = (epa.states || []).join(" ");
        const hubTxt = hub ? `${hub.shortLabel} ${hub.partner} ${hub.note}` : "";
        const hay = `${p.display_name} ${p.parent_org} ${aliases} ${states} ${hubTxt} ${epa.delegated_um_carveouts || ""} ${epa.evidence_notes || ""} ${epa.disclosure_tier_label || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const postureRank = { A3: 3, A2: 2, A1: 1, A0: 0 };
    const tierScore = (p) => {
      const tier = (p.epa_depth || {}).disclosure_tier;
      if (tier === "fhir_documented") return 400 + epaReadinessScore((p.epa_depth || {}).workflows);
      if (tier === "preview_documented") return 300 + epaReadinessScore((p.epa_depth || {}).workflows);
      if (getHubSignal(p.payer_id)) return 200;
      if (tier === "delegated_only") return 100;
      return 0;
    };
    const dir = state.epaSortDir === "asc" ? 1 : -1;

    filtered.sort((a, b) => {
      if (state.epaSortCol === "name") {
        return dir * a.display_name.localeCompare(b.display_name);
      }
      if (state.epaSortCol === "posture") {
        const diff = (postureRank[a.access_posture] ?? 0) - (postureRank[b.access_posture] ?? 0);
        return diff !== 0 ? dir * diff : a.display_name.localeCompare(b.display_name);
      }
      if (state.epaSortCol === "latency") {
        const la = a.metadata_latency_ms != null ? a.metadata_latency_ms : 999999;
        const lb = b.metadata_latency_ms != null ? b.metadata_latency_ms : 999999;
        return dir * (la - lb) || a.display_name.localeCompare(b.display_name);
      }
      const ta = tierScore(a);
      const tb = tierScore(b);
      return ta !== tb ? dir * (ta - tb) : a.display_name.localeCompare(b.display_name);
    });

    const cntEl = $("#epa-result-count");
    if (cntEl) {
      cntEl.textContent = `Showing ${filtered.length} of ${state.data.payers.length} health plans`;
    }

    $$("#epa-matrix-table .sort-btn").forEach((btn) => {
      const active = btn.dataset.sortCol === state.epaSortCol;
      btn.classList.toggle("is-sorted", active);
      const ind = btn.querySelector(".sort-ind");
      if (ind) ind.textContent = active ? (state.epaSortDir === "asc" ? "↑" : "↓") : "";
    });

    const tbody = $("#epa-matrix-tbody");
    if (!tbody) return;
    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="7" class="muted-caption" style="padding:24px">No health plans match the current filters.</td></tr>`;
      return;
    }
    tbody.innerHTML = filtered.map((p) => renderPayerRow(p, null, true)).join("");
    bindPayerTableEvents(tbody);
  }

  /* View 2B: Full CMS-0057-F Regulated US Payer Universe (~476 Parent Orgs) */
  function openRegistryOrgModal(org) {
    if (!org) return;
    const slug = (state.data && state.data.repo_slug) || "muhammadc/open-lantern-payers";
    const params = new URLSearchParams({
      template: "correct-the-record.yml",
      labels: "correct-the-record,triage",
      title: `[Deep Audit / Endpoint]: ${org.name}`,
      payer_or_npi: org.id,
      details: `CMS-0057-F Universe Org: ${org.name} (Rank #${org.r})\nPrograms: ${(org.progs || []).join(", ")}\nRegulated MA + Medicaid MCO lives: ${fmtInt(org.enr)}\n\nPlease share the payer's public Plan-Net or CMS-0057-F developer portal URL:`,
    });
    const issueUrl = `https://github.com/${slug}/issues/new?${params.toString()}`;
    const avApis = [];
    if (org.av_pa) avApis.push("Prior Auth");
    if (org.av_prv) avApis.push("Provider Access");
    if (org.av_p2p) avApis.push("Payer-to-Payer");

    openModal(
      `${org.name} — Federal Registry Record`,
      `
        <div class="dossier-kv" style="margin-bottom:14px">
          <div class="kv-item"><div class="kv-k">Universe Rank &amp; Tier</div><div class="kv-v mono">#${org.r} · Registry Tracked (Federal)</div></div>
          <div class="kv-item"><div class="kv-k">Total Regulated Lives</div><div class="kv-v mono">${org.enr > 0 ? fmtInt(org.enr) : "State FFS / Exchange"}</div></div>
          <div class="kv-item"><div class="kv-k">Medicare Advantage</div><div class="kv-v mono">${org.ma > 0 ? fmtInt(org.ma) : "—"}</div></div>
          <div class="kv-item"><div class="kv-k">Medicaid MCO</div><div class="kv-v mono">${org.mco > 0 ? fmtInt(org.mco) : "—"}</div></div>
          <div class="kv-item"><div class="kv-k">Regulated Programs</div><div class="kv-v">${esc((org.progs || []).join(", ") || "—")}</div></div>
          <div class="kv-item"><div class="kv-k">CMS-0057-F Calendar</div><div class="kv-v">${esc(org.cal || "—")}</div></div>
        </div>
        <div style="margin-bottom:10px"><strong>States / Markets:</strong> ${esc((org.states || []).join(", ") || "Federal / Multi-State")}</div>
        <div style="margin-bottom:10px"><strong>Intermediary Hub / Early Adopter:</strong> ${
          avApis.length
            ? `Availity CMS-0057-F Roster (${esc(avApis.join(", "))})`
            : org.sig
            ? esc(org.sig)
            : "None publicly listed on Availity or CMS Early Adopter roster"
        }</div>
        <p class="dossier-notes">This parent organization is tracked deterministically from CMS Monthly MA Contract Enrollment, Medicaid.gov Table 4 MCO Enrollment, CMS PY2027 QHP MR-PUF, and State Medicaid FFS agency registries. It is not yet in the 40-plan deep manual FHIR endpoint audit cohort.</p>
        <div class="dossier-actions" style="margin-top:16px">
          <a class="btn btn-primary btn-sm" href="${esc(issueUrl)}" target="_blank" rel="noopener">Submit FHIR Endpoint / Nominate for Deep Audit &rarr;</a>
        </div>
      `
    );
  }

  function exportFilteredUniverseCsv(rows) {
    if (!rows || !rows.length) return;
    const headers = [
      "universe_rank",
      "org_id",
      "parent_org",
      "open_lantern_score",
      "operational_status",
      "audit_tier",
      "regulated_enrollment",
      "programs",
      "states",
      "external_signal",
      "fhir_base_url",
      "developer_portal_url",
      "plan_aliases_sample",
    ];
    const csvEsc = (v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`;
    const lines = [
      headers.join(","),
      ...rows.map((o) =>
        [
          o.r,
          o.id,
          o.name,
          o.score,
          o.status,
          o.tier,
          o.enr,
          (o.progs || []).join("; "),
          (o.states || []).join("; "),
          o.sig || "",
          o.fhir_url || "",
          o.portal_url || "",
          (o.aliases || []).slice(0, 8).join("; "),
        ]
          .map(csvEsc)
          .join(",")
      ),
    ].join("\n");
    triggerDownloadBlob("open-lantern-cms-0057-scorecard.csv", lines + "\n", "text/csv;charset=utf-8;");
  }

  function renderUniverseView() {
    const orgs = (state.data && state.data.payer_universe) || [];
    const uniMeta = (state.data && state.data.universe_summary && state.data.universe_summary.summary) || {};
    const statusCounts = uniMeta.status_counts || {};

    const q = state.uniSearch.toLowerCase();
    const filtered = orgs.filter((o) => {
      if (state.uniTier === "deep_audited" && o.tier !== "deep_audited") return false;
      if (state.uniTier === "registry_tracked" && o.tier !== "registry_tracked") return false;
      if (state.uniTier === "availity_pa" && !o.av_pa) return false;
      if (state.uniTier === "early_adopter" && !o.ea) return false;
      if (state.uniStatus !== "ALL" && o.status !== state.uniStatus) return false;
      if (state.uniProgram !== "ALL" && !(o.progs || []).includes(state.uniProgram)) return false;
      if (state.uniState !== "ALL" && !(o.states || []).includes(state.uniState)) return false;
      if (q) {
        const hay = `${o.name} ${o.id} ${(o.aliases || []).join(" ")} ${(o.progs || []).join(" ")} ${(o.states || []).join(" ")} ${o.sig || ""} ${o.cal || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    const sumBar = $("#universe-summary-bar");
    if (sumBar && orgs.length) {
      sumBar.innerHTML = `
        <div class="universe-summary-stats">
          <span><strong>${fmtInt(uniMeta.total_parent_orgs || orgs.length)}</strong> Parent Orgs</span>
          <span><strong>${fmtInt(uniMeta.total_plan_aliases || 1542)}</strong> Plan / Brand Names</span>
          <span><strong>${fmtInt(statusCounts.verified_fhir || 26)}</strong> Verified FHIR</span>
          <span><strong>${fmtCompactLives(uniMeta.total_regulated_enrollment || 0)}</strong> Regulated Lives</span>
          <span><strong>${uniMeta.deep_audited_count || 40}</strong> Deep Audited (${uniMeta.deep_audited_enrollment_share_pct || 68.7}%)</span>
        </div>
        <div class="universe-export-actions">
          <button type="button" class="btn btn-outline btn-sm" id="btn-export-universe-csv">Export Filtered CSV (${fmtInt(filtered.length)})</button>
          <a class="btn btn-outline btn-sm" href="data/exports/cms_0057_payer_universe.parquet" download>Parquet &darr;</a>
        </div>
      `;
      const expBtn = $("#btn-export-universe-csv");
      if (expBtn) {
        expBtn.addEventListener("click", () => exportFilteredUniverseCsv(filtered));
      }
    }

    const dir = state.uniSortDir === "asc" ? 1 : -1;
    filtered.sort((a, b) => {
      if (state.uniSortCol === "name") {
        return dir * String(a.name).localeCompare(String(b.name));
      }
      if (state.uniSortCol === "score") {
        const sd = (a.score || 0) - (b.score || 0);
        return sd !== 0 ? dir * sd : (b.enr || 0) - (a.enr || 0) || a.r - b.r;
      }
      const diff = (a.enr || 0) - (b.enr || 0);
      return diff !== 0 ? dir * diff : a.r - b.r;
    });

    const pageSize = 50;
    const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
    if (state.uniPage > totalPages) state.uniPage = totalPages;
    if (state.uniPage < 1) state.uniPage = 1;
    const startIdx = (state.uniPage - 1) * pageSize;
    const pageRows = filtered.slice(startIdx, startIdx + pageSize);

    const cntEl = $("#universe-result-count");
    if (cntEl) {
      const endNum = Math.min(startIdx + pageRows.length, filtered.length);
      cntEl.textContent = filtered.length
        ? `Showing ${fmtInt(startIdx + 1)}–${fmtInt(endNum)} of ${fmtInt(filtered.length)} organizations (${fmtInt(orgs.length)} total · ${fmtInt(uniMeta.total_plan_aliases || 1542)} plan aliases)`
        : `0 of ${fmtInt(orgs.length)} organizations matched`;
    }

    $$("#universe-table .sort-btn").forEach((btn) => {
      const active = btn.dataset.uniSort === state.uniSortCol;
      btn.classList.toggle("is-sorted", active);
      const ind = btn.querySelector(".sort-ind");
      if (ind) ind.textContent = active ? (state.uniSortDir === "asc" ? "↑" : "↓") : "";
    });

    const tbody = $("#universe-tbody");
    if (!tbody) return;
    if (!pageRows.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="muted-caption" style="padding:24px">No regulated organizations or plan names match the current filters.</td></tr>`;
    } else {
      tbody.innerHTML = pageRows
        .map((o) => {
          const progHtml = (o.progs || [])
            .map((pr) => `<span class="um-tag">${esc(pr)}</span>`)
            .join("");
          const stateStr = (o.states || []).length
            ? o.states.length > 6
              ? `${o.states.slice(0, 6).join(", ")} +${o.states.length - 6}`
              : o.states.join(", ")
            : o.ffs
            ? "State Agency"
            : "Multi-State";
          const matchedAlias =
            q && !(o.name || "").toLowerCase().includes(q)
              ? (o.aliases || []).find((a) => a.toLowerCase().includes(q))
              : null;
          const aliasPill = matchedAlias
            ? `<div class="alias-match-pill">Matched plan: ${esc(matchedAlias)}</div>`
            : (o.aliases || []).length > 1
            ? `<div class="payer-seg-sub">${o.aliases.length} plans · ${esc(stateStr)}</div>`
            : `<div class="payer-seg-sub">${esc(stateStr)}</div>`;
          const sigBadge = o.sig
            ? `<div style="margin-top:4px"><span class="wf-badge wf-rx">${esc(o.sig)}</span></div>`
            : "";
          return `
            <tr class="clickable" data-uni-org="${esc(o.id)}" data-uni-pid="${esc(o.pid || "")}">
              <td class="num mono">${o.r}</td>
              <td>
                <div class="payer-name-cell">${esc(o.name)}</div>
                ${aliasPill}
              </td>
              <td>${scoreCellHtml(o.score)}</td>
              <td>${statusBadgeHtml(o.status)}${sigBadge}</td>
              <td><div class="prog-tags">${progHtml}</div></td>
              <td class="num mono">${o.enr > 0 ? fmtInt(o.enr) : "—"}</td>
            </tr>`;
        })
        .join("");

      tbody.querySelectorAll("tr.clickable[data-uni-org]").forEach((tr) => {
        tr.addEventListener("click", () => {
          const org = orgs.find((x) => x.id === tr.dataset.uniOrg);
          if (org) openUniverseReportCardDrawer(org);
        });
      });
    }

    const pagEl = $("#universe-pagination");
    if (pagEl) {
      pagEl.innerHTML = `
        <span class="result-count">Page ${state.uniPage} of ${totalPages}</span>
        <div class="pagination-controls">
          <button type="button" class="btn btn-outline btn-sm" id="btn-uni-prev" ${state.uniPage <= 1 ? "disabled" : ""}>&larr; Previous</button>
          <button type="button" class="btn btn-outline btn-sm" id="btn-uni-next" ${state.uniPage >= totalPages ? "disabled" : ""}>Next &rarr;</button>
        </div>`;
      const prevBtn = $("#btn-uni-prev");
      if (prevBtn) {
        prevBtn.addEventListener("click", () => {
          if (state.uniPage > 1) {
            state.uniPage -= 1;
            renderUniverseView();
          }
        });
      }
      const nextBtn = $("#btn-uni-next");
      if (nextBtn) {
        nextBtn.addEventListener("click", () => {
          if (state.uniPage < totalPages) {
            state.uniPage += 1;
            renderUniverseView();
          }
        });
      }
    }
  }

  /* Conformance Matrix & PY2027 QHP Chart */
  function renderMatrix() {
    const resCols = state.data.plannet_resources;
    const spCols = state.data.key_search_params;

    $("#resource-matrix-thead").innerHTML = `
      <tr>
        <th>Health Plan</th>
        <th>Posture</th>
        ${resCols
          .map(
            (r) =>
              `<th title="${esc(r)}">${esc(
                r
                  .replace("OrganizationAffiliation", "OrgAffil")
                  .replace("HealthcareService", "HealthSvc")
                  .replace("PractitionerRole", "PracRole")
                  .replace("InsurancePlan", "InsPlan")
              )}</th>`
          )
          .join("")}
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

    // PY2027 QHP MR-PUF interactive SVG bar chart
    const qhp = state.data.federal_context.qhp_mr_puf_by_state || [];
    const topQhp = [...qhp].sort((a, b) => b.unique_issuers - a.unique_issuers).slice(0, 14);
    $("#qhp-subtitle").textContent = `CMS PY2027 Exchange Machine-Readable URL PUF tracks ${fmtInt(
      state.data.federal_context.qhp_mr_puf_py2027_rows
    )} issuer records across ${state.data.federal_context.qhp_mr_puf_states_count} FFE states (showing top 14 states by unique QHP issuers).`;

    if (topQhp.length) {
      const maxVal = Math.max(...topQhp.map((d) => d.unique_issuers), 1);
      const barH = 22;
      const gap = 10;
      const plotX = 48;
      const plotW = 430;
      const svgH = topQhp.length * (barH + gap) + 28;
      const ticks = [0, Math.round(maxVal / 2), maxVal];
      const grid = ticks
        .map((t) => {
          const x = plotX + (t / maxVal) * plotW;
          return `<line x1="${x}" y1="6" x2="${x}" y2="${svgH - 20}" stroke="var(--chart-grid)" stroke-width="1" />
                  <text x="${x}" y="${svgH - 4}" text-anchor="middle" fill="var(--ink-tertiary)" font-size="10.5" font-family="var(--font-mono)">${t}</text>`;
        })
        .join("");
      const bars = topQhp
        .map((d, idx) => {
          const y = 10 + idx * (barH + gap);
          const w = Math.max(8, Math.round((d.unique_issuers / maxVal) * plotW));
          const pct = d.issuer_records ? ((100 * d.with_mr_url) / d.issuer_records).toFixed(0) : "0";
          return `
            <text x="${plotX - 10}" y="${y + 15}" text-anchor="end" fill="var(--ink)" font-size="12" font-family="var(--font-mono)" font-weight="600">${esc(d.state)}</text>
            <rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${y}" width="${w}" height="${barH}" rx="3" fill="var(--chart-primary)"
              data-tip-title="${esc(stateNameFor(d.state))} (${esc(d.state)})"
              data-tip-body="${d.unique_issuers} unique QHP issuers · ${d.with_mr_url}/${d.issuer_records} records with MR URL (${pct}%)" />
            <text x="${plotX + w + 10}" y="${y + 15}" fill="var(--ink-secondary)" font-size="11.5" font-family="var(--font-mono)">${d.unique_issuers} issuers (${d.with_mr_url}/${d.issuer_records} MR URLs)</text>
          `;
        })
        .join("");
      const qhpContainer = $("#qhp-chart-container");
      qhpContainer.innerHTML = `<svg viewBox="0 0 700 ${svgH}" width="100%" role="img" aria-label="PY2027 QHP MR-PUF issuer counts by state">${grid}${bars}</svg>`;
      bindSvgTooltips(qhpContainer);
    }
  }

  /* View 3: Research & 2-County Audit */
  function renderCounties() {
    const cfg = state.data.counties_config;
    const tri = state.data.county_audit.triangulation;
    const fed = state.data.federal_context;

    $("#county-rationale").textContent = cfg.selection_rationale;

    $("#county-compare-grid").innerHTML = tri.measured_counties
      .map((c) => {
        const meta = cfg.counties.find((x) => x.county_id === c.county_id) || {};
        return `
        <div class="inner-card">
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

    // Interactive SVG Comparison Chart with Muted Gridlines & CMS 45-52% Reference Band
    const metrics = [
      { label: "Any Discrepancy", key: "any_discrepancy_pct", nKey: "any_discrepancy_npis", dKey: "unique_npis" },
      { label: "NPPES Addr Mismatch", key: "nppes_location_mismatch_pct", nKey: "nppes_location_mismatch_npis", dKey: "unique_npis" },
      { label: "Cross-Payer Addr", key: "address_discordance_pct_of_multipayer", nKey: "address_discordant_npis", dKey: "multi_payer_npis" },
      { label: "Cross-Payer Phone", key: "phone_discordance_pct_of_multipayer", nKey: "phone_discordant_npis", dKey: "multi_payer_npis" },
    ];
    const cUrban = tri.measured_counties[0];
    const cRural = tri.measured_counties[1];
    const plotX = 160;
    const plotW = 350;
    const bandX1 = plotX + (45.1 / 100) * plotW;
    const bandW = ((52.2 - 45.1) / 100) * plotW;
    const rowH = 54;
    const topPad = 32;
    const svgH = topPad + metrics.length * rowH + 26;
    const ticks = [0, 25, 50, 75, 100];

    const gridSvg = ticks
      .map((t) => {
        const x = plotX + (t / 100) * plotW;
        return `
          <line x1="${x}" y1="${topPad - 8}" x2="${x}" y2="${svgH - 22}" stroke="var(--chart-grid)" stroke-width="1" />
          <text x="${x}" y="${svgH - 6}" text-anchor="middle" fill="var(--ink-tertiary)" font-size="10.5" font-family="var(--font-mono)">${t}%</text>
        `;
      })
      .join("");

    const rowsSvg = metrics
      .map((m, i) => {
        const y = topPad + i * rowH;
        const vU = cUrban ? Number(cUrban[m.key] || 0) : 0;
        const vR = cRural ? Number(cRural[m.key] || 0) : 0;
        const wU = Math.max(3, (vU / 100) * plotW);
        const wR = Math.max(3, (vR / 100) * plotW);
        const nU = cUrban ? fmtInt(cUrban[m.nKey]) : "0";
        const dU = cUrban ? fmtInt(cUrban[m.dKey]) : "0";
        const nR = cRural ? fmtInt(cRural[m.nKey]) : "0";
        const dR = cRural ? fmtInt(cRural[m.dKey]) : "0";
        return `
          <text x="${plotX - 12}" y="${y + 20}" text-anchor="end" fill="var(--ink)" font-size="12" font-weight="500">${esc(m.label)}</text>
          <rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${y + 2}" width="${wU}" height="14" rx="2.5" fill="var(--chart-primary)"
            data-tip-title="Miami-Dade (Urban) — ${esc(m.label)}"
            data-tip-body="${vU.toFixed(1)}% (${nU} of ${dU} audited NPIs)" />
          <text x="${plotX + wU + 8}" y="${y + 13}" fill="var(--ink)" font-size="11" font-family="var(--font-mono)">${vU.toFixed(1)}% Urban</text>
          <rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${y + 20}" width="${wR}" height="14" rx="2.5" fill="var(--chart-secondary)"
            data-tip-title="Hendry County (Rural HPSA) — ${esc(m.label)}"
            data-tip-body="${vR.toFixed(1)}% (${nR} of ${dR} audited NPIs)" />
          <text x="${plotX + wR + 8}" y="${y + 31}" fill="var(--ink-secondary)" font-size="11" font-family="var(--font-mono)">${vR.toFixed(1)}% Rural</text>
        `;
      })
      .join("");

    const countyChart = $("#county-svg-chart");
    countyChart.innerHTML = `
      <svg viewBox="0 0 620 ${svgH}" width="100%" role="img" aria-label="Urban vs Rural directory discrepancy comparison with CMS 45-52% benchmark band">
        ${gridSvg}
        <rect x="${bandX1}" y="${topPad - 8}" width="${bandW}" height="${svgH - topPad - 14}" fill="var(--chart-band)" opacity="0.85" />
        <text x="${bandX1 + bandW / 2}" y="15" text-anchor="middle" fill="var(--warn-ink)" font-size="10.5" font-family="var(--font-mono)" font-weight="600">CMS 45–52% Band</text>
        ${rowsSvg}
      </svg>
    `;
    bindSvgTooltips(countyChart);
    $("#triangulation-note").textContent = tri.summary_comparison.interpretation;

    // Federal Reconciliation Box
    const nn = fed.nppes_national;
    const mdc = fed.cms_missing_digital_contact_official;
    const pec = fed.pecos_national;
    const oig = fed.oig_leie;
    $("#federal-reconciliation-box").innerHTML = `
      <div class="county-stat-grid" style="margin-top:14px">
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

  /* NPI Explorer */
  function renderExplorer() {
    const filtered = state.data.explorer_records.filter((r) => {
      if (state.expCounty !== "ALL" && r.county_id !== state.expCounty) return false;
      if (state.expTier !== "ALL" && r.liveness_tier !== state.expTier) return false;
      if (state.expIssue === "ADDR" && !r.has_address_discordance) return false;
      if (state.expIssue === "PHONE" && !r.has_phone_discordance) return false;
      if (state.expIssue === "SPEC" && !r.has_specialty_discordance) return false;
      if (state.expIssue === "L0_ALERT" && !(r.is_deactivated_in_network || r.is_oig_excluded_in_network)) return false;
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
      $("#explorer-tbody").innerHTML = `<tr><td colspan="7" class="muted-caption" style="padding:20px">No NPI records match the selected filters.</td></tr>`;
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
            <td class="num"><button type="button" class="btn btn-outline btn-sm">Provenance</button></td>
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

  /* Modals */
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
        <p style="margin-top:0">Open Lantern for Payers publishes strictly verifiable primary-source HTTP/FHIR telemetry. If a health plan has launched a new public Plan-Net endpoint, published a CMS-4208-F2 BulkPublish manifest, or resolved an access gate, submit the verification URL below.</p>
        <div class="dossier-url" style="margin:14px 0">Target: <strong>${subject}</strong></div>
        <p class="dossier-notes">Clicking the button below opens a pre-filled GitHub Issue form labeled <code>correct-the-record</code> + <code>triage</code> on <code>${esc(state.data.repo_slug)}</code>.</p>
        <div class="dossier-actions">
          <a class="btn btn-primary" href="${esc(issueUrl)}" target="_blank" rel="noopener">Open Pre-Filled GitHub Issue &rarr;</a>
        </div>
      `
    );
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

        <div class="dossier-actions" style="margin-top:16px">
          <a class="btn btn-primary btn-sm" href="https://npiregistry.cms.hhs.gov/provider-view/${esc(r.npi)}" target="_blank" rel="noopener">Verify on CMS NPPES Registry &rarr;</a>
          <a class="btn btn-outline btn-sm" href="https://exclusions.oig.hhs.gov/" target="_blank" rel="noopener">Check HHS-OIG LEIE</a>
        </div>
      `
    );
  }

  /* Open Data, DuckDB SQL & Methodology */
  function renderOpenData() {
    const cfg = state.config || {};
    const h = state.data.headline;

    const provHint = $("#prov-count-hint");
    if (provHint) provHint.textContent = `${fmtInt(h.total_provenance_artifacts)} Artifacts`;

    const sqlCode = $("#duckdb-sql-code");
    if (sqlCode && cfg.methodology && cfg.methodology.duckdbSql) {
      sqlCode.textContent = cfg.methodology.duckdbSql;
    }

    const methGrid = $("#methodology-grid");
    if (methGrid && cfg.methodology) {
      const postureList = (cfg.methodology.postureRubric || [])
        .map((r) => `<li><strong>${esc(r.code)} (${esc(r.label)}):</strong> ${esc(r.desc)}</li>`)
        .join("");
      const livenessList = (cfg.methodology.livenessRubric || [])
        .map((r) => `<li><strong>${esc(r.code)} (${esc(r.label)}):</strong> ${esc(r.desc)}</li>`)
        .join("");
      methGrid.innerHTML = `
        <div class="methodology-col">
          <h4>Plan-Net Access Posture (A0–A3)</h4>
          <ul class="clean-list">${postureList}</ul>
        </div>
        <div class="methodology-col">
          <h4>Practice Liveness Rubric (L0–L3)</h4>
          <ul class="clean-list">${livenessList}</ul>
        </div>
        <div class="methodology-col">
          <h4>Scope &amp; Provenance</h4>
          <ul class="clean-list">
            <li>Inspired by <a href="https://lantern.healthit.gov/" target="_blank" rel="noopener">ONC Lantern &nearr;</a>, bringing open, primary-source FHIR telemetry to US health plans.</li>
            <li>Zero PHI; every endpoint probe and registry snapshot carries a SHA-256 provenance manifest.</li>
            <li>${esc(state.data.federal_context.care_compare_note)}</li>
          </ul>
        </div>
      `;
    }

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

    const dt = state.data.generated_at_utc
      ? state.data.generated_at_utc.replace("T", " ").replace("Z", " UTC")
      : "—";
    const footerMeta = $("#footer-meta");
    if (footerMeta) {
      footerMeta.innerHTML = `<strong>Open Lantern for Payers</strong> · Snapshot ${esc(dt)} · ${h.total_payers_audited} US Health Plans · ${h.total_provenance_artifacts} SHA-256 Artifacts · CC BY 4.0`;
    }
  }

  /* Supplemental Research: Blind Spots & News / Announcements Feed */
  function signalBadgeClass(category) {
    if (category === "intermediary") return "wf-rx";
    if (category === "payer") return "badge-a3";
    if (category === "policy") return "badge-a2";
    return "badge-a0";
  }

  function renderSignalCard(article, compact = false) {
    const payers = state.data ? state.data.payers : [];
    const linkedPayers = (article.payerIds || [])
      .map((id) => payers.find((p) => p.payer_id === id))
      .filter(Boolean);
    const maxChips = compact ? 3 : 8;
    const chipsHtml = linkedPayers
      .slice(0, maxChips)
      .map(
        (p) =>
          `<button type="button" class="signal-payer-chip" data-signal-payer="${esc(p.payer_id)}">${esc(
            p.display_name.replace(/\s*\([^)]*\)/g, "")
          )}</button>`
      )
      .join("");
    const extraCount = linkedPayers.length > maxChips ? `<span class="muted-caption">+${linkedPayers.length - maxChips} more</span>` : "";

    return `
      <article class="signal-card" data-signal-id="${esc(article.id)}">
        <div class="signal-meta">
          <span class="badge ${signalBadgeClass(article.category)}">${esc(article.categoryLabel)}</span>
          <span class="signal-date">${esc(article.dateLabel)}</span>
        </div>
        <div class="signal-source">${esc(article.source)}</div>
        <h3 class="signal-title">
          <a href="${esc(article.url)}" target="_blank" rel="noopener">${esc(article.title)} &nearr;</a>
        </h3>
        <p class="signal-summary">${esc(article.summary)}</p>
        <div class="signal-footer">
          <div class="signal-payer-chips">${chipsHtml}${extraCount}</div>
          <a class="signal-link" href="${esc(article.url)}" target="_blank" rel="noopener">Source &nearr;</a>
        </div>
      </article>`;
  }

  function bindSignalPayerChips(container) {
    if (!container) return;
    container.querySelectorAll("[data-signal-payer]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const payer = state.data && state.data.payers.find((p) => p.payer_id === btn.dataset.signalPayer);
        if (payer) openPayerDrawer(payer);
      });
    });
  }

  function renderResearchFeed() {
    const rf = state.researchFeed;
    if (!rf) return;

    const blindSpotsHtml = `
      <p class="disclosure-lead">${esc(rf.blindSpotsLead)}</p>
      <div class="blindspots-grid">
        ${(rf.blindSpots || [])
          .map(
            (b) => `
          <div class="blindspot-card">
            <div class="blindspot-kicker">${esc(b.kicker)}</div>
            <h4>${esc(b.title)}</h4>
            <p>${esc(b.summary)}</p>
          </div>`
          )
          .join("")}
      </div>`;

    const bsLanding = $("#blind-spots-body");
    if (bsLanding) bsLanding.innerHTML = blindSpotsHtml;

    const bsResearch = $("#research-blindspots-box");
    if (bsResearch) bsResearch.innerHTML = blindSpotsHtml;

    const articles = rf.articles || [];
    const newsHint = $("#news-count-hint");
    if (newsHint) newsHint.textContent = `${articles.length} Primary Sources`;

    // Landing preview: top 3 most illuminating signals (WEDI survey, Availity 24-payer hub, Humana+athenahealth)
    const landingGrid = $("#landing-signals-grid");
    if (landingGrid) {
      const featuredIds = ["wedi-nov-2026", "availity-0057-list-nov-2026", "humana-athena-nov-2026"];
      const featured = featuredIds
        .map((id) => articles.find((a) => a.id === id))
        .filter(Boolean);
      const list = featured.length ? featured : articles.slice(0, 3);
      landingGrid.innerHTML = list.map((a) => renderSignalCard(a, true)).join("");
      bindSignalPayerChips(landingGrid);
    }

    // Category filter buttons in Research & Data
    const catWrap = $("#news-category-filters");
    if (catWrap && !catWrap.children.length) {
      catWrap.innerHTML = (rf.categories || [])
        .map(
          (c) =>
            `<button type="button" class="seg-btn ${c.id === state.newsCategory ? "active" : ""}" data-news-cat="${esc(c.id)}">${esc(c.label)}</button>`
        )
        .join("");
      catWrap.querySelectorAll("[data-news-cat]").forEach((btn) => {
        btn.addEventListener("click", () => {
          catWrap.querySelectorAll("[data-news-cat]").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          state.newsCategory = btn.dataset.newsCat;
          renderResearchSignalsList();
        });
      });
    }

    renderResearchSignalsList();
  }

  function renderResearchSignalsList() {
    const rf = state.researchFeed;
    const listEl = $("#research-signals-list");
    if (!rf || !listEl) return;

    const all = [...(rf.articles || [])].sort((a, b) => String(b.date).localeCompare(String(a.date)));
    const filtered = state.newsCategory === "ALL" ? all : all.filter((a) => a.category === state.newsCategory);

    const cntEl = $("#news-result-count");
    if (cntEl) {
      cntEl.textContent = `Showing ${filtered.length} of ${all.length} primary-source items`;
    }

    listEl.innerHTML = filtered.map((a) => renderSignalCard(a, false)).join("");
    bindSignalPayerChips(listEl);
  }

  /* Event Bindings */
  function bindEvents() {
    $$(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        switchView(btn.dataset.view);
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });

    const brandHome = $("#brand-home-link");
    if (brandHome) {
      brandHome.addEventListener("click", (e) => {
        e.preventDefault();
        switchView("readiness");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    // Overview SVG Chart segmented toggle
    $$("#overview-chart-tabs .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#overview-chart-tabs .seg-btn").forEach((b) => {
          b.classList.remove("active");
          b.setAttribute("aria-selected", "false");
        });
        btn.classList.add("active");
        btn.setAttribute("aria-selected", "true");
        state.overviewChartMode = btn.dataset.chartMode;
        renderOverviewChart();
      });
    });

    // Top 12 Payers segmented filter
    $$("#top-payers-filter .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#top-payers-filter .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.topPayerFilter = btn.dataset.topFilter;
        renderTopPayers();
      });
    });

    // Payers Scope Switcher (Deep Audited 40 vs Full CMS-0057-F Universe 476)
    $$("#payers-scope-tabs .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#payers-scope-tabs .seg-btn").forEach((b) => {
          b.classList.remove("active");
          b.setAttribute("aria-selected", "false");
        });
        btn.classList.add("active");
        btn.setAttribute("aria-selected", "true");
        state.payersScope = btn.dataset.payersScope;
        const audPanel = $("#payers-audited-panel");
        const uniPanel = $("#payers-universe-panel");
        if (audPanel) audPanel.hidden = state.payersScope !== "audited";
        if (uniPanel) uniPanel.hidden = state.payersScope !== "universe";
        if (state.payersScope === "universe") renderUniverseView();
      });
    });

    // Full CMS-0057-F Universe filters & sorting
    $$("#universe-tier-filters .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#universe-tier-filters .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.uniTier = btn.dataset.uniTier;
        state.uniPage = 1;
        renderUniverseView();
      });
    });

    const uniStatusSel = $("#universe-status-select");
    if (uniStatusSel) {
      uniStatusSel.addEventListener("change", (e) => {
        state.uniStatus = e.target.value;
        state.uniPage = 1;
        renderUniverseView();
      });
    }

    const uniProgSel = $("#universe-program-select");
    if (uniProgSel) {
      uniProgSel.addEventListener("change", (e) => {
        state.uniProgram = e.target.value;
        state.uniPage = 1;
        renderUniverseView();
      });
    }

    const uniStateSel = $("#universe-state-select");
    if (uniStateSel) {
      uniStateSel.addEventListener("change", (e) => {
        state.uniState = e.target.value;
        state.uniPage = 1;
        renderUniverseView();
      });
    }

    const uniSortSel = $("#universe-sort-select");
    if (uniSortSel) {
      uniSortSel.addEventListener("change", (e) => {
        const val = e.target.value;
        if (val === "score_desc") { state.uniSortCol = "score"; state.uniSortDir = "desc"; }
        else if (val === "score_asc") { state.uniSortCol = "score"; state.uniSortDir = "asc"; }
        else if (val === "enr_desc") { state.uniSortCol = "enrollment"; state.uniSortDir = "desc"; }
        else if (val === "name_asc") { state.uniSortCol = "name"; state.uniSortDir = "asc"; }
        else if (val === "name_desc") { state.uniSortCol = "name"; state.uniSortDir = "desc"; }
        state.uniPage = 1;
        renderUniverseView();
      });
    }

    const uniSearch = $("#universe-search");
    if (uniSearch) {
      uniSearch.addEventListener("input", (e) => {
        state.uniSearch = e.target.value.trim();
        state.uniPage = 1;
        renderUniverseView();
      });
    }

    $$("#universe-table .sort-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const col = btn.dataset.uniSort;
        if (state.uniSortCol === col) {
          state.uniSortDir = state.uniSortDir === "asc" ? "desc" : "asc";
        } else {
          state.uniSortCol = col;
          state.uniSortDir = col === "name" ? "asc" : "desc";
        }
        if (uniSortSel) {
          const mapKey = `${state.uniSortCol === "enrollment" ? "enr" : state.uniSortCol}_${state.uniSortDir}`;
          if ([...uniSortSel.options].some((o) => o.value === mapKey)) uniSortSel.value = mapKey;
        }
        state.uniPage = 1;
        renderUniverseView();
      });
    });

    // All 40 Payers filters & sorting
    $$("#epa-tier-filters .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#epa-tier-filters .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.epaTierFilter = btn.dataset.epaTier;
        renderEpaView();
      });
    });

    const postureSel = $("#posture-select");
    if (postureSel) {
      postureSel.addEventListener("change", (e) => {
        state.postureFilter = e.target.value;
        renderEpaView();
      });
    }

    const epaSearch = $("#epa-search");
    if (epaSearch) {
      epaSearch.addEventListener("input", (e) => {
        state.epaSearch = e.target.value.trim();
        renderEpaView();
      });
    }

    $$("#epa-matrix-table .sort-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const col = btn.dataset.sortCol;
        if (state.epaSortCol === col) {
          state.epaSortDir = state.epaSortDir === "asc" ? "desc" : "asc";
        } else {
          state.epaSortCol = col;
          state.epaSortDir = col === "name" || col === "latency" ? "asc" : "desc";
        }
        renderEpaView();
      });
    });

    // Explorer filters
    const expCounty = $("#exp-county-filter");
    if (expCounty) expCounty.addEventListener("change", (e) => { state.expCounty = e.target.value; renderExplorer(); });
    const expTier = $("#exp-tier-filter");
    if (expTier) expTier.addEventListener("change", (e) => { state.expTier = e.target.value; renderExplorer(); });
    const expIssue = $("#exp-issue-filter");
    if (expIssue) expIssue.addEventListener("change", (e) => { state.expIssue = e.target.value; renderExplorer(); });
    const expSearch = $("#exp-search");
    if (expSearch) expSearch.addEventListener("input", (e) => { state.expSearch = e.target.value.trim(); renderExplorer(); });

    // Hero & Landing CTA buttons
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
        }, 260);
      });
    }

    const viewAllEpaBtn = $("#btn-view-all-epa");
    if (viewAllEpaBtn) {
      viewAllEpaBtn.addEventListener("click", () => {
        switchView("payers");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    const viewAllResearchBtn = $("#btn-view-all-research");
    if (viewAllResearchBtn) {
      viewAllResearchBtn.addEventListener("click", () => {
        switchView("research");
        const drawer = $("#research-news-drawer");
        if (drawer) drawer.open = true;
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    // Typeahead input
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
        const items = Array.from(dd.querySelectorAll("[data-ta-payer], [data-ta-uni]"));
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
            if (chosen.dataset.taPayer) {
              const pid = chosen.dataset.taPayer;
              const payerObj = state.data.payers.find((x) => x.payer_id === pid);
              findInput.value = payerObj ? payerObj.display_name : "";
              state.typeaheadQuery = findInput.value;
              renderFinderTypeahead(false);
              if (payerObj) openPayerDrawer(payerObj);
            } else if (chosen.dataset.taUni) {
              const uid = chosen.dataset.taUni;
              const orgObj = (state.data.payer_universe || []).find((x) => x.id === uid);
              findInput.value = orgObj ? orgObj.name : "";
              state.typeaheadQuery = findInput.value;
              renderFinderTypeahead(false);
              if (orgObj) openUniverseReportCardDrawer(orgObj);
            }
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
    if (stateSel) stateSel.addEventListener("change", (e) => setSelectedState(e.target.value));

    const resetStateBtn = $("#btn-reset-state");
    if (resetStateBtn) resetStateBtn.addEventListener("click", () => setSelectedState("ALL"));

    const exportMixBtn = $("#btn-export-mix");
    if (exportMixBtn) exportMixBtn.addEventListener("click", exportPayerMixCsv);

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

    const copySqlBtn = $("#btn-copy-sql");
    if (copySqlBtn) {
      copySqlBtn.addEventListener("click", () => {
        const sql = ($("#duckdb-sql-code") || {}).textContent || "";
        if (navigator.clipboard && sql) {
          navigator.clipboard.writeText(sql).catch(() => {});
        }
        copySqlBtn.textContent = "Copied";
        setTimeout(() => {
          copySqlBtn.textContent = "Copy SQL";
        }, 1600);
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

  /* Interactive Scroll Progress & Parallax Bridges */
  function initParallaxScroll() {
    const progressEl = $("#epa-scroll-progress");
    const bridges = Array.from(document.querySelectorAll("[data-parallax-bridge]"));
    const stages = Array.from(document.querySelectorAll(".scroll-stage-section"));
    const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    if (!reduced && "IntersectionObserver" in window) {
      const io = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (entry.isIntersecting) {
              entry.target.classList.add("stage-active");
              entry.target.classList.remove("stage-pending");
            }
          });
        },
        { threshold: 0.06, rootMargin: "0px 0px -40px 0px" }
      );
      stages.forEach((sec) => {
        const rect = sec.getBoundingClientRect();
        if (rect.top > window.innerHeight * 0.92) {
          sec.classList.add("stage-pending");
        } else {
          sec.classList.add("stage-active");
        }
        io.observe(sec);
      });
    }

    let ticking = false;
    const updateParallax = () => {
      ticking = false;
      const docH = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const pct = Math.min(100, Math.max(0, (window.scrollY / docH) * 100));
      if (progressEl) progressEl.style.width = `${pct.toFixed(1)}%`;

      if (reduced) return;
      const vh = window.innerHeight || 900;
      const center = vh * 0.5;
      bridges.forEach((el) => {
        const rect = el.getBoundingClientRect();
        if (rect.bottom < -100 || rect.top > vh + 100) return;
        const mid = rect.top + rect.height * 0.5;
        const norm = Math.max(-1, Math.min(1, (mid - center) / (vh * 0.65)));
        el.style.setProperty("--p", norm.toFixed(3));
        el.classList.toggle("is-centered", Math.abs(norm) < 0.35);
      });
    };

    const onScroll = () => {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(updateParallax);
      }
    };

    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
    updateParallax();
  }

  /* Boot */
  async function boot() {
    initTheme();
    loadPayerMix();
    bindEvents();
    initParallaxScroll();
    try {
      const [cfgResp, dataResp, feedResp] = await Promise.all([
        fetch("site-config.json", { cache: "no-store" }),
        fetch("data/dataset.json", { cache: "no-store" }),
        fetch("research-feed.json", { cache: "no-store" }),
      ]);
      if (!cfgResp.ok) throw new Error(`Config HTTP ${cfgResp.status}`);
      if (!dataResp.ok) throw new Error(`Dataset HTTP ${dataResp.status}`);

      state.config = await cfgResp.json();
      state.data = await dataResp.json();
      state.researchFeed = feedResp.ok ? await feedResp.json() : null;

      const defaultSt =
        state.config &&
        state.config.sections &&
        state.config.sections.findPayer &&
        state.config.sections.findPayer.defaultState;
      if (defaultSt) state.selectedState = defaultSt;

      const expCounty = $("#exp-county-filter");
      if (expCounty) {
        expCounty.innerHTML =
          `<option value="ALL">Both Florida Counties</option>` +
          state.data.counties_config.counties
            .map((c) => `<option value="${esc(c.county_id)}">${esc(c.county_name)}, FL</option>`)
            .join("");
      }

      // Populate Full Universe State/Territory filter & live Status counts
      const uniStateSel = $("#universe-state-select");
      if (uniStateSel) {
        const extraTerr = { AS: "American Samoa", GU: "Guam", MP: "Northern Mariana Islands", PR: "Puerto Rico", VI: "U.S. Virgin Islands" };
        const baseStates = getUsStatesAlpha();
        const knownCodes = new Set(baseStates.map((s) => s[0]));
        const uniStates = new Set();
        (state.data.payer_universe || []).forEach((o) => (o.states || []).forEach((st) => uniStates.add(st)));
        const combined = [...baseStates];
        [...uniStates].sort().forEach((st) => {
          if (!knownCodes.has(st)) combined.push([st, extraTerr[st] || st]);
        });
        combined.sort((a, b) => a[1].localeCompare(b[1]));
        uniStateSel.innerHTML =
          `<option value="ALL">All States &amp; Territories</option>` +
          combined.map((s) => `<option value="${esc(s[0])}">${esc(s[1])} (${esc(s[0])})</option>`).join("");
      }

      const uniStatusSel = $("#universe-status-select");
      const statusCounts =
        state.data.universe_summary &&
        state.data.universe_summary.summary &&
        state.data.universe_summary.summary.status_counts;
      if (uniStatusSel && statusCounts) {
        const labels = {
          verified_fhir: "Verified FHIR",
          hub_signal: "Hub / EHR Signal",
          metadata_qhp: "Metadata / QHP Live",
          portal_gated: "Portal-Gated",
          registry_only: "Registry Only",
        };
        uniStatusSel.innerHTML =
          `<option value="ALL">All Statuses (${(state.data.payer_universe || []).length})</option>` +
          Object.entries(labels)
            .map(([k, lbl]) => `<option value="${k}">${lbl} (${statusCounts[k] || 0})</option>`)
            .join("");
      }

      renderHeroAndKpis();
      renderComplianceCountdowns();
      renderReadinessLanding();
      renderResearchFeed();
      renderMatrix();
      renderEpaView();
      renderUniverseView();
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
      const summary = $("#readiness-summary-line");
      if (summary) summary.textContent = `Failed to load telemetry dataset: ${err.message}`;
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
