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
    history: null,
    historyPromise: null,
    changesRange: "7",
    changesFrom: null,
    changesTo: null,
    changesScope: "all",
    changesTrendMode: "plannet",
    changesCat: "ALL",
    changesSearch: "",
    changesHideFlapping: false,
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

  function buildCorrectRecordUrl(target, overrides = null) {
    const slug = (state.data && state.data.repo_slug) || "muhammadc/open-lantern-payers";
    const base = `https://github.com/${slug}/issues/new`;
    const params = new URLSearchParams({
      template: "correct-the-record.yml",
      labels: "correct-the-record,triage",
    });
    const isDeep = target && target.payer_id;
    const isOrg = target && !target.payer_id && target.id;
    if (isDeep) {
      params.set("title", `[Correct the Record]: ${target.display_name} (${target.payer_id})`);
      params.set("payer_or_npi", target.payer_id);
      if (target.plannet_base_url || target.developer_portal_url) {
        params.set("primary_url", target.plannet_base_url || target.developer_portal_url);
      }
      params.set(
        "details",
        `Observed posture: ${target.access_posture} (${target.access_posture_label})\nObserved /metadata status: ${target.metadata_http_status ?? "none"}\nObserved search status: ${target.smoke_http_status ?? "none"}\n\nPlease describe the updated public Plan-Net endpoint or correction:`
      );
    } else if (isOrg) {
      params.set("title", `[Correct the Record]: ${target.name} (${target.id})`);
      params.set("payer_or_npi", target.id);
      if (target.fhir_url || target.portal_url) {
        params.set("primary_url", target.fhir_url || target.portal_url);
      }
      params.set(
        "details",
        `CMS-0057-F Universe Org: ${target.name} (Rank #${target.r}, Score ${target.score}/100)\nPrograms: ${(target.progs || []).join(", ")}\n\nPlease share the payer's public Plan-Net or CMS-0057-F developer portal URL:`
      );
    }
    if (overrides) {
      if (overrides.payer_or_npi) {
        const subj = overrides.display_name ? `${overrides.display_name} (${overrides.payer_or_npi})` : overrides.payer_or_npi;
        params.set("title", `[Correct the Record]: ${subj}`);
        params.set("payer_or_npi", overrides.payer_or_npi);
      }
      if (overrides.correction_type) params.set("correction_type", overrides.correction_type);
      if (overrides.primary_url) params.set("primary_url", overrides.primary_url);
      if (overrides.details) params.set("details", overrides.details);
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
    const raw = String(viewName || "");
    const qIdx = raw.indexOf("?");
    const baseView = qIdx >= 0 ? raw.slice(0, qIdx) : raw;
    const hashQuery = qIdx >= 0 ? new URLSearchParams(raw.slice(qIdx + 1)) : null;

    const aliasMap = {
      epa: "payers",
      plannet: "payers",
      scorecard: "payers",
      matrix: "payers",
      history: "changes",
      changelog: "changes",
      activity: "changes",
      counties: "research",
      explorer: "research",
      opendata: "research",
      "find-my-payer": "readiness",
    };
    const normalized = aliasMap[baseView] || baseView;
    const valid = ["readiness", "payers", "changes", "research"];
    const target = valid.includes(normalized) ? normalized : "readiness";
    state.activeView = target;

    if (target === "changes" && hashQuery) {
      if (hashQuery.get("range")) {
        const r = hashQuery.get("range");
        if (["7", "14", "21", "28", "all"].includes(r)) state.changesRange = r;
      }
      if (hashQuery.get("from")) {
        state.changesFrom = hashQuery.get("from");
        state.changesRange = "custom";
      }
      if (hashQuery.get("to")) {
        state.changesTo = hashQuery.get("to");
        state.changesRange = "custom";
      }
      if (hashQuery.get("watchlist") === "1") {
        state.changesScope = "watchlist";
        const wlChk = $("#changes-watchlist-only");
        if (wlChk) wlChk.checked = true;
      }
      if (hashQuery.get("q")) {
        state.changesSearch = hashQuery.get("q");
        const sEl = $("#changes-search");
        if (sEl) sEl.value = state.changesSearch;
      }
    }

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

    if (target === "changes") {
      ensureHistoryAndRender();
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

  function getLiveOnyxHub(payerId) {
    const p = ((state.data && state.data.payers) || []).find((x) => x.payer_id === payerId);
    if (!p || !Array.isArray(p.intermediary_hubs)) return null;
    return p.intermediary_hubs.find((h) => h.hub_id === "onyx-safhir") || null;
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
    const liveOx = getLiveOnyxHub(payerId);
    if (liveOx && liveOx.prior_auth) {
      return {
        channel: "intermediary_hub",
        shortLabel: "OnyxOS / Safhir ePA Hub",
        partner: "OnyxOS / Safhir",
        note: `Live scraped from OnyxOS / Safhir public Data Providers roster (${liveOx.raw_payer_name}, status: active): Electronic Prior Authorization (ePA) enabled via OAuth 2.0 / JWKS registration.`,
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
      const R = 64;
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
            <span class="beacon-eyebrow">PAYER ePA READINESS BEACON</span>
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
              <circle cx="90" cy="90" r="84" fill="url(#lanternGlow)" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="rgba(148,163,184,0.2)" stroke-width="10" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="#10B981" stroke-width="10" stroke-linecap="butt"
                stroke-dasharray="${segDoc.toFixed(1)} ${C.toFixed(1)}" stroke-dashoffset="${offDoc.toFixed(1)}"
                transform="rotate(-90 90 90)" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="#F59E0B" stroke-width="10" stroke-linecap="butt"
                stroke-dasharray="${segPrev.toFixed(1)} ${C.toFixed(1)}" stroke-dashoffset="${offPrev.toFixed(1)}"
                transform="rotate(-90 90 90)" />
              <circle cx="90" cy="90" r="${R}" fill="none" stroke="#60A5FA" stroke-width="10" stroke-linecap="butt"
                stroke-dasharray="${segHub.toFixed(1)} ${C.toFixed(1)}" stroke-dashoffset="${offHub.toFixed(1)}"
                transform="rotate(-90 90 90)" />
              <circle cx="90" cy="90" r="50" fill="rgba(15,23,42,0.72)" stroke="rgba(148,163,184,0.18)" stroke-width="1" />
              <!-- Centered Nautical Lantern Glyph -->
              <g transform="translate(74, 56)">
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
              <text x="90" y="108" text-anchor="middle" fill="#F8FAFC" font-family="var(--font-mono)" font-size="13.5" font-weight="600">${activeSignalCount}/${tot}</text>
              <text x="90" y="122" text-anchor="middle" fill="#94A3B8" font-family="var(--font-mono)" font-size="9" font-weight="600" letter-spacing="1.2">ACTIVE</text>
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
          context: (kpiMeta["hub-announced"] || {}).context || "Plans on Availity or OnyxOS/Safhir PA hubs, live EHR CRD/PAS rollouts, or CMS Early Adopter roster (no open portal spec).",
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
        .map(
          (c) => `
        <button type="button" class="kpi-card kpi-card-btn kpi-tone-${esc(c.tone)}" data-kpi-id="${esc(c.id)}">
          <div>
            <div class="kpi-label">${esc(c.label)}</div>
            <div class="kpi-value">${fmtInt(c.val)}<span class="kpi-denom">${esc(c.denom)}</span></div>
            <p class="kpi-context">${esc(c.context)}</p>
          </div>
          <span class="kpi-action-cue">${esc(c.cue)}</span>
        </button>`
        )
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
      if (subEl) subEl.textContent = "Separates verified public portal specs from Availity, OnyxOS/Safhir, EHR, and Early Adopter signals. Hover any bar segment for matching plans.";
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

    /* Mode B: Live Intermediary Hubs (Availity + OnyxOS/Safhir + Partner-Gated Ecosystem) */
    if (state.overviewChartMode === "hubs") {
      const hs = state.data.hubs_summary || {};
      const av = (hs.hubs || []).find((h) => h.hub_id === "availity");
      const ox = (hs.hubs || []).find((h) => h.hub_id === "onyx-safhir");
      const avPayers = (av && av.payers) || [];
      const oxPayers = (ox && ox.payers) || [];
      const avTotal = avPayers.length || 24;
      const oxTotal = oxPayers.length || 61;

      if (titleEl) {
        titleEl.textContent = `Open CMS-0057-F FHIR Hubs: Availity (${avTotal} plans) & OnyxOS / Safhir (${oxTotal} active orgs)`;
      }
      if (subEl) {
        subEl.textContent = av
          ? `Live scraped ${String(av.scraped_at_utc || "").slice(0, 10)} · Availity Guide v${av.companion_guide_version || "—"} + OnyxOS/Safhir active roster · Hover any bar for the exact payer list.`
          : "Intermediary clearinghouse hub coverage across CMS-0057-F APIs.";
      }
      if (legendEl) {
        legendEl.innerHTML = `
          <span class="chart-legend-item"><span class="chart-swatch" style="background:var(--chart-primary)"></span> Availity (${avTotal} listed)</span>
          <span class="chart-legend-item"><span class="chart-swatch" style="background:#059669"></span> OnyxOS / Safhir (${oxTotal} prod active)</span>
          <span class="chart-legend-item"><span class="chart-swatch" style="background:#60a5fa"></span> Matched Top ${total}</span>
        `;
      }

      if (hubMetaEl && av) {
        hubMetaEl.hidden = false;
        const oxSum = (ox && ox.summary) || {};
        hubMetaEl.innerHTML = `
          <div class="hub-meta-strip">
            <div class="hub-meta-cell">
              <div class="hub-meta-label">Availity Gateway</div>
              <div class="hub-meta-val">${esc(av.production_gateway_url || "https://api.availity.com")}</div>
            </div>
            <div class="hub-meta-cell">
              <div class="hub-meta-label">Availity Prod IP &amp; Guide</div>
              <div class="hub-meta-val">${esc(av.production_ip_status || "To be determined")} · v${esc(av.companion_guide_version || "—")}</div>
            </div>
            <div class="hub-meta-cell">
              <div class="hub-meta-label">OnyxOS / Safhir Portal</div>
              <div class="hub-meta-val">${esc(String((ox && ox.production_gateway_url) || "https://developer.safhir.io/portal").replace(/\/+$/, ""))}</div>
            </div>
            <div class="hub-meta-cell">
              <div class="hub-meta-label">OnyxOS Prod Active Orgs</div>
              <div class="hub-meta-val">${oxTotal} active (${oxSum.prior_auth_count || 0} ePA · ${oxSum.matched_medicaid_ffs_epa || 0} State Medicaid)</div>
            </div>
          </div>
          <p class="hub-banner-note">
            <strong>2 Open FHIR Hub Rosters Scraped Live:</strong>
            <strong>Availity</strong> (${avTotal} plans, ${avPayers.filter((p) => p.prior_auth).length} Prior Auth; ${esc(av.go_live_banner || "")})
            <a href="${esc(av.payer_list_url)}" target="_blank" rel="noopener">Availity List &nearr;</a> ·
            <a href="${esc(av.env_urls_page)}" target="_blank" rel="noopener">Guide URLs &nearr;</a>
            &nbsp;|&nbsp;
            <strong>OnyxOS / Safhir</strong> (${oxTotal} production active orgs, ${oxSum.prior_auth_count || 0} active ePA incl. Wellmark, SCAN, Point32Health, NHPRI, MedStar &amp; ${oxSum.matched_medicaid_ffs_epa || 0} State Medicaid agencies; OAuth 2.0 / JWKS onboarding).
            ${ox && ox.payer_list_url ? `<a href="${esc(ox.payer_list_url)}" target="_blank" rel="noopener">OnyxOS Roster &nearr;</a>` : ""}
          </p>`;
      }

      const paList = avPayers.filter((p) => p.prior_auth);
      const prvList = avPayers.filter((p) => p.provider_access);
      const p2pList = avPayers.filter((p) => p.payer_to_payer);
      const avMatchedList = avPayers.filter((p) => Boolean(p.matched_payer_id));
      const oxPaList = oxPayers.filter((p) => p.prior_auth);
      const oxFfsPaList = oxPayers.filter((p) => p.prior_auth && p.matched_org_id);
      const oxDeepPaList = oxPayers.filter((p) => p.prior_auth && p.matched_payer_id);

      const hubRows = [
        { label: "Availity · Prior Auth API", items: paList, color: "var(--chart-primary)" },
        { label: "Availity · Provider Access", items: prvList, color: "var(--chart-primary)" },
        { label: "Availity · Payer-to-Payer", items: p2pList, color: "var(--chart-primary)" },
        { label: `Availity · Matched Top ${total}`, items: avMatchedList, color: "#60a5fa" },
        { label: "OnyxOS · Active ePA Orgs", items: oxPaList, color: "#059669" },
        { label: "OnyxOS · State Medicaid ePA", items: oxFfsPaList, color: "#10b981" },
        { label: `OnyxOS · Matched Top ${total} ePA`, items: oxDeepPaList, color: "#60a5fa" },
      ];

      const maxScale = Math.max(30, avTotal, oxPaList.length);
      const plotX = 225;
      const plotW = 450;
      const rightLabelX = plotX + plotW + 14;
      const rowH = 38;
      const topPad = 20;
      const svgW = 840;
      const svgH = topPad + hubRows.length * rowH + 26;
      const ticks = [0, 10, 20, 30];

      const gridLines = ticks
        .map((t) => {
          const x = plotX + (t / maxScale) * plotW;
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
          const isOnyx = row.label.startsWith("OnyxOS");
          const w = Math.max(4, (cnt / maxScale) * plotW);
          const names = row.items.map((x) => x.raw_payer_name).join(", ");
          const barY = y + 7;
          const tipSuffix = isOnyx ? `${cnt} prod active orgs` : `${cnt} of ${avTotal} Availity plans`;
          const rightTxt = isOnyx ? `${cnt} orgs (active)` : `${cnt}/${avTotal} plans`;
          return `
            <text x="${plotX - 14}" y="${barY + 15}" text-anchor="end" fill="var(--ink)" font-size="12" font-weight="500">${esc(row.label)}</text>
            <rect class="chart-bar-hit" tabindex="0" x="${plotX}" y="${barY}" width="${w}" height="21" rx="3" fill="${row.color}"
              data-tip-title="${esc(row.label)} (${tipSuffix})"
              data-tip-body="${esc(names)}" />
            <text x="${rightLabelX}" y="${barY + 15}" fill="var(--ink-secondary)" font-size="11.5" font-family="var(--font-mono)">${rightTxt}</text>
          `;
        })
        .join("");

      wrap.innerHTML = `
        <svg viewBox="0 0 ${svgW} ${svgH}" width="100%" role="img" aria-label="Availity and OnyxOS/Safhir CMS-0057-F hub payer coverage across Prior Auth, Provider Access, and Payer-to-Payer APIs">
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

  function scoreBadgeHtml(score) {
    const s = Math.max(0, Math.min(100, Number(score) || 0));
    const cls = s >= 60 ? "badge-a3" : s >= 30 ? "wf-rx" : s > 0 ? "badge-a2" : "badge-a0";
    return `<span class="badge ${cls}" title="Open Lantern Readiness Score: ${s}/100">${s}/100</span>`;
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

  function computeScoreBreakdown(deep = null, org = null) {
    const rubric = (state.data && state.data.scorecard_rubric) || [
      { id: "epa_portal", cat: "CMS-0057-F", label: "Public Portal FHIR ePA Specs (CRD / DTR / PAS)", max_pts: 35 },
      { id: "epa_external", cat: "CMS-0057-F", label: "Live Hub / EHR / Early Adopter Execution", max_pts: 25 },
      { id: "fhir_live", cat: "FHIR API", label: "Live Public FHIR API (/metadata & Open Search)", max_pts: 25 },
      { id: "dev_smart", cat: "Dev & Auth", label: "SMART-on-FHIR & Developer Portal Discovery", max_pts: 15 },
    ];
    const ch = String((org && org.checks) || (deep && deep.scorecard_checks) || "UUUU");

    // 1. Public Portal FHIR ePA Specs (35 pts)
    const epaTier = deep && deep.epa_depth ? deep.epa_depth.disclosure_tier : null;
    let pts1 = 0;
    let reason1 = "No public CRD / DTR / PAS specs found on developer portal.";
    if (epaTier === "fhir_documented") {
      pts1 = 35;
      reason1 = "Public developer portal documents FHIR ePA specs (CRD / DTR / PAS).";
    } else if (epaTier === "preview_documented") {
      pts1 = 18;
      reason1 = "Public developer portal publishes preview / coming-soon ePA docs.";
    }

    // 2. Live Hub / EHR / Early Adopter Execution (25 pts)
    let liveEhr = null;
    let avPa = false;
    let oxPa = false;
    let ea = false;
    let otherHub = false;
    if (org) {
      liveEhr = org.ehr || null;
      avPa = Boolean(org.av_pa);
      oxPa = Boolean(org.ox_pa);
      ea = Boolean(org.ea);
      otherHub = Boolean(org.av_p2p || org.ox_prv || org.ox_p2p);
    } else if (deep) {
      liveEhr = deep.live_ehr_signal || null;
      const hubs = Array.isArray(deep.intermediary_hubs) ? deep.intermediary_hubs : [];
      const av = hubs.find((h) => h.hub_id === "availity");
      const ox = hubs.find((h) => h.hub_id === "onyx-safhir");
      avPa = Boolean(av && av.prior_auth);
      oxPa = Boolean(ox && ox.prior_auth);
      ea = Boolean(deep.cms_early_adopter);
      otherHub = Boolean((av && av.payer_to_payer) || (ox && (ox.provider_access || ox.payer_to_payer)));
    }
    let pts2 = 0;
    let reason2 = "No live EHR rollout, PA clearinghouse hub listing, or CMS Early Adopter signal.";
    if (liveEhr) {
      pts2 = 25;
      reason2 = `Confirmed live EHR rollout (${liveEhr}).`;
    } else if (avPa || oxPa) {
      pts2 = 18;
      const hubNames = [avPa ? "Availity" : null, oxPa ? "OnyxOS / Safhir" : null].filter(Boolean).join(" & ");
      reason2 = `Listed for Prior Auth on ${hubNames} hub.`;
    } else if (ea) {
      pts2 = 12;
      reason2 = "Named CMS-0057-F Early Adopter.";
    } else if (otherHub) {
      pts2 = 5;
      reason2 = "Listed on clearinghouse hub for Provider Access or Payer-to-Payer (no Prior Auth yet).";
    }

    // 3. Live Public FHIR API (25 pts)
    const c3 = ch[2] || "U";
    const posture = deep && deep.access_posture ? deep.access_posture : null;
    const postureSuffix = posture ? ` (Plan-Net posture ${posture})` : "";
    let pts3 = 0;
    let reason3 = `Public FHIR endpoint gated, requires registration/auth, or unreachable${postureSuffix}.`;
    if (c3 === "P") {
      pts3 = 25;
      reason3 = `Live FHIR R4 /metadata and open unauthenticated endpoint verified${postureSuffix}.`;
    } else if (c3 === "H") {
      pts3 = 15;
      reason3 = `Public /metadata or QHP machine-readable JSON returned HTTP 200 without open search${postureSuffix}.`;
    }

    // 4. SMART-on-FHIR & Developer Portal Discovery (15 pts)
    const smart = Boolean((org && org.smart) || (deep && deep.smart_config_valid));
    const portal = Boolean((org && org.portal_url) || (deep && deep.developer_portal_url));
    let pts4 = 0;
    let reason4 = "No public SMART-on-FHIR discovery or developer portal URL found.";
    if (smart && portal) {
      pts4 = 15;
      reason4 = "Valid .well-known/smart-configuration + discoverable developer portal URL.";
    } else if (smart) {
      pts4 = 10;
      reason4 = "Valid .well-known/smart-configuration discovered.";
    } else if (portal) {
      pts4 = 5;
      reason4 = "Discoverable developer portal / registration URL (no live SMART config).";
    }

    const earnedArr = [pts1, pts2, pts3, pts4];
    const reasonsArr = [reason1, reason2, reason3, reason4];
    const items = rubric.map((r, idx) => ({
      id: r.id,
      cat: r.cat,
      label: r.label,
      max_pts: r.max_pts,
      earned: earnedArr[idx] ?? 0,
      code: ch[idx] || "U",
      reason: reasonsArr[idx] || "",
    }));
    const total = items.reduce((acc, x) => acc + x.earned, 0);
    return { items, total };
  }

  function renderScoreBreakdownHtml(breakdown) {
    return `
      ${breakdown.items
        .map(
          (item) => `
        <div class="score-breakdown-row">
          <div class="score-breakdown-main">
            <div class="score-breakdown-title">${esc(item.label)}</div>
            <div class="score-breakdown-reason">${esc(item.reason)}</div>
          </div>
          <div class="score-breakdown-pts ${item.earned === 0 ? "is-zero" : ""}">${item.earned}/${item.max_pts} pts</div>
        </div>`
        )
        .join("")}
      <div class="score-breakdown-foot">
        <span>Total: <strong class="mono">${breakdown.total}/100</strong></span>
        <button type="button" class="score-explain-link" data-explain-score>Full scoring rubric &rarr;</button>
      </div>
    `;
  }

  function openScoreExplainerModal() {
    const html = `
      <div class="about-stack">
        <div class="about-card">
          <h4>Deterministic 100-Point Readiness Rubric</h4>
          <p>
            Every deeply audited payer (100) and regulated CMS-0057-F parent organization (477) is scored automatically on the same 4 criteria:
            <strong>60 points</strong> for CMS-0057-F electronic prior authorization (ePA) readiness plus <strong>40 points</strong> for live public FHIR API &amp; SMART-on-FHIR discovery.
          </p>
          <div class="score-modal-tiers" aria-label="Score color tiers">
            <span class="score-modal-tier-item"><span class="badge badge-a3">60–100</span> Strong public readiness</span>
            <span class="score-modal-tier-item"><span class="badge wf-rx">30–59</span> Partial / active rollout</span>
            <span class="score-modal-tier-item"><span class="badge badge-a2">1–29</span> Early or portal-only signal</span>
            <span class="score-modal-tier-item"><span class="badge badge-a0">0</span> No public signal yet</span>
          </div>
        </div>

        <div class="table-wrap">
          <table class="data-table">
            <thead>
              <tr>
                <th>Criterion</th>
                <th class="num">Max</th>
                <th>How Points Are Awarded</th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><span class="payer-seg-sub">CMS-0057-F</span><div class="payer-name-cell">Public Portal FHIR ePA Specs</div></td>
                <td class="num mono"><strong>35</strong></td>
                <td class="payer-seg-sub"><strong>35 pts</strong> public CRD/DTR/PAS specs · <strong>18 pts</strong> preview / coming-soon docs · <strong>0 pts</strong> undisclosed.</td>
              </tr>
              <tr>
                <td><span class="payer-seg-sub">CMS-0057-F</span><div class="payer-name-cell">Live Hub / EHR / Early Adopter</div></td>
                <td class="num mono"><strong>25</strong></td>
                <td class="payer-seg-sub"><strong>25 pts</strong> confirmed live EHR rollout (e.g. Epic CRD, athenahealth) · <strong>18 pts</strong> Availity or OnyxOS/Safhir Prior Auth hub · <strong>12 pts</strong> CMS Early Adopter · <strong>5 pts</strong> non-PA hub listing (Provider Access / P2P) · <strong>0 pts</strong> none.</td>
              </tr>
              <tr>
                <td><span class="payer-seg-sub">FHIR API</span><div class="payer-name-cell">Live Public FHIR API</div></td>
                <td class="num mono"><strong>25</strong></td>
                <td class="payer-seg-sub"><strong>25 pts</strong> valid FHIR R4 <code>/metadata</code> + open unauthenticated search (Plan-Net posture <code>A3</code> or <code>A2</code>) · <strong>15 pts</strong> public <code>/metadata</code> or QHP JSON HTTP 200 without open search (<code>A1</code>) · <strong>0 pts</strong> gated, auth-only, or error (<code>A0</code>).</td>
              </tr>
              <tr>
                <td><span class="payer-seg-sub">Dev &amp; Auth</span><div class="payer-name-cell">SMART-on-FHIR &amp; Developer Portal</div></td>
                <td class="num mono"><strong>15</strong></td>
                <td class="payer-seg-sub"><strong>15 pts</strong> valid <code>.well-known/smart-configuration</code> + developer portal URL · <strong>10 pts</strong> SMART config only · <strong>5 pts</strong> developer portal URL only · <strong>0 pts</strong> neither found.</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="about-card">
          <h4>Where Plan-Net Access Posture (A0–A3) Fits In</h4>
          <p>
            <strong>A0–A3</strong> is Open Lantern’s 4-tier public reachability rubric for CMS-9115-F FHIR Plan-Net directories:
            <code>A3</code> (Open Anonymous), <code>A2</code> (Open w/ Quirk), <code>A1</code> (Metadata Only), and <code>A0</code> (Gated / Unavailable).
            It feeds directly into the 25-point <strong>Live Public FHIR API</strong> bucket above. Click any payer row to view its exact point-by-point breakdown.
          </p>
        </div>
      </div>
    `;
    openModal("Open Lantern Readiness Score (0–100)", html, "Scoring Methodology");
  }

  function renderScorecardChecklistHtml(checksStr, score, org = null, deep = null) {
    const bd = computeScoreBreakdown(deep, org);
    const rows = bd.items
      .map((item) => {
        const badge =
          item.code === "P"
            ? `<span class="wf-badge wf-doc">Verified</span>`
            : item.code === "H"
            ? `<span class="wf-badge wf-preview">Partial</span>`
            : `<span class="wf-badge wf-none">Undisclosed</span>`;
        return `<tr>
          <td>
            <span class="payer-seg-sub">${esc(item.cat)} · </span><strong>${esc(item.label)}</strong>
            <div class="score-breakdown-reason">${esc(item.reason)}</div>
          </td>
          <td class="num mono">${item.earned}/${item.max_pts} pts</td>
          <td class="num">${badge}</td>
        </tr>`;
      })
      .join("");
    return `
      <div class="scorecard-hero-row">
        <div>
          <div class="drawer-score-head-row">
            <div class="kv-k">Open Lantern Readiness Score</div>
            <button type="button" class="score-explain-link" data-explain-score>Explain rubric</button>
          </div>
          <div class="payer-seg-sub">Deterministic 4-criterion rubric (60 pts CMS-0057-F ePA · 40 pts FHIR API &amp; SMART)</div>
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
          lh.prior_auth ? "Prior Auth (ePA) ✓" : "Prior Auth —",
          lh.provider_access ? "Provider Access ✓" : "Provider Access —",
          lh.payer_to_payer ? "Payer-to-Payer ✓" : "Payer-to-Payer —",
        ].join(" · ");
        if (lh.hub_id === "onyx-safhir") {
          return `
            <div class="live-hub-card">
              <h5>Live Intermediary Hub: ${esc(lh.hub_name || "OnyxOS / Safhir")}</h5>
              <div class="dossier-kv" style="margin-top:8px">
                <div class="kv-item"><div class="kv-k">Listed As (Prod Active)</div><div class="kv-v">${esc(lh.raw_payer_name)}</div></div>
                <div class="kv-item"><div class="kv-k">Registration Portal</div><div class="kv-v mono">${esc(lh.production_gateway_url || "https://developer.safhir.io/portal/")}</div></div>
                <div class="kv-item"><div class="kv-k">APIs Listed on Hub</div><div class="kv-v">${esc(apis)}</div></div>
                <div class="kv-item"><div class="kv-k">UM Vendor Role</div><div class="kv-v">${lh.um_vendor ? "Active (UMV)" : "—"}</div></div>
              </div>
              <p>${esc(lh.go_live_banner || "")} Scraped <span class="mono">${esc(String(lh.scraped_at_utc || "").slice(0, 10))}</span> (SHA-256 <span class="mono">${esc(String(lh.payer_list_sha256 || "").slice(0, 12))}…</span>).</p>
              <div style="margin-top:8px;display:flex;gap:12px;flex-wrap:wrap">
                ${lh.payer_list_url ? `<a class="signal-link" href="${esc(lh.payer_list_url)}" target="_blank" rel="noopener">OnyxOS Data Providers Roster &nearr;</a>` : ""}
                ${lh.portal_url ? `<a class="signal-link" href="${esc(lh.portal_url)}" target="_blank" rel="noopener">OnyxOS Registration Portal &nearr;</a>` : ""}
              </div>
            </div>`;
        }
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
        <summary><span>Live Intermediary Hubs &amp; Supplemental Announcements</span><span class="disclosure-hint">${totalSourcesCount} ${totalSourcesCount === 1 ? "Source" : "Sources"}</span></summary>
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

    const regLivesShort = p.regulated_enrollment > 0 ? `${fmtInt(p.regulated_enrollment)} lives` : "Not reported";
    const regLivesText =
      p.regulated_enrollment > 0
        ? `${fmtInt(p.regulated_enrollment)} lives (MA: ${fmtInt(p.ma_enrollment)} · Medicaid MCO: ${fmtInt(p.medicaid_mco_enrollment)})`
        : "Not reported in federal MA/MCO files";

    const portalWfItems = [
      { key: "crd", label: "CRD" },
      { key: "dtr", label: "DTR" },
      { key: "pas_submit", label: "PAS" },
      { key: "pas_updates_push", label: "Push" },
    ];
    const portalDocCount = portalWfItems.filter((i) =>
      ["documented_ig", "preview_hub", "coming_soon", "partial_deferred"].includes(wf[i.key])
    ).length;
    const portalMiniChips = portalWfItems
      .map((i) => {
        const st = wf[i.key];
        const cls = st === "documented_ig" ? "ok" : st === "preview_hub" || st === "coming_soon" || st === "partial_deferred" ? "warn" : "";
        const sym = st === "documented_ig" ? "✓" : cls === "warn" ? "◐" : "–";
        return `<span class="wf-mini-chip ${cls}" title="${esc(i.label)} on public developer portal: ${esc(st || "undisclosed")}">${sym} ${esc(i.label)}</span>`;
      })
      .join("");

    const portalSummaryCopy =
      epa.disclosure_tier === "fhir_documented"
        ? "Standalone Da Vinci FHIR ePA technical specs published on public developer portal."
        : epa.disclosure_tier === "preview_documented"
        ? "Public portal lists FHIR ePA as Preview / Coming Soon; gated onboarding required."
        : "No standalone public CRD/DTR/PAS API specs published on their developer portal (0/4).";

    const hasExternalSignal = Boolean(hubSignal || liveHubs.length || p.live_ehr_signal || p.cms_early_adopter);
    const externalSummaryCopy = hubSignal
      ? hubSignal.note
      : p.live_ehr_signal
      ? `Confirmed live EHR rollout: ${p.live_ehr_signal}.`
      : liveHubs.length
      ? `Listed on ${liveHubs.map((h) => h.hub_name).join(" & ")}.`
      : "No public hub listing, live EHR rollout, or CMS Early Adopter signal found.";

    const sc = Number(p.open_lantern_score ?? (matchedUni ? matchedUni.score : 0)) || 0;
    const ch = String(p.scorecard_checks || (matchedUni ? matchedUni.checks : "") || "");
    const rubric = (state.data && state.data.scorecard_rubric) || [];
    const tierCls = sc >= 60 ? "tier-high" : sc >= 30 ? "tier-mid" : sc > 0 ? "tier-low" : "tier-zero";
    const scoreBreakdown = computeScoreBreakdown(p, matchedUni);
    const shortRubricNames = {
      epa_portal: "Portal ePA",
      epa_external: "Hub / EHR",
      fhir_live: "Plan-Net API",
      dev_smart: "Dev & SMART",
    };
    const pills = rubric
      .map((item, idx) => {
        const code = ch[idx] || "U";
        const cls = code === "P" ? "wf-doc" : code === "H" ? "wf-preview" : "wf-none";
        const stTxt = code === "P" ? "Verified" : code === "H" ? "Partial" : "None";
        const shortName = shortRubricNames[item.id] || item.cat;
        return `<span class="wf-badge ${cls}" title="${esc(item.label)} (${item.max_pts} pts): ${stTxt}">${esc(shortName)}: ${stTxt}</span>`;
      })
      .join("");

    $("#drawer-body").innerHTML = `
      <div class="drawer-score-actions">
        <span class="payer-seg-sub mono">${esc(regLivesShort)}</span>
        <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" id="drawer-track-btn">
          ${tracked ? "✓ In Watchlist" : "+ Add to Watchlist"}
        </button>
      </div>

      <div class="drawer-score-card" id="drawer-score-card">
        <div class="drawer-score-top">
          <div>
            <div class="drawer-score-head-row">
              <div class="kv-k">Open Lantern Readiness Score</div>
              <button type="button" class="score-explain-link" id="drawer-explain-score-btn" aria-expanded="false" aria-controls="drawer-score-breakdown">
                Explain this score
              </button>
            </div>
            <div class="score-bar-track drawer-score-track"><span class="score-bar-fill ${tierCls}" style="width:${sc}%"></span></div>
          </div>
          <div class="scorecard-hero-num">${sc}<span class="scorecard-hero-denom">/100</span></div>
        </div>
        ${pills ? `<div class="drawer-score-pills">${pills}</div>` : ""}
        <div class="drawer-score-breakdown" id="drawer-score-breakdown" hidden>
          ${renderScoreBreakdownHtml(scoreBreakdown)}
        </div>
      </div>

      <div class="dossier-split-grid">
        <div class="dossier-col-card">
          <div class="dossier-col-label">Public Developer Portal</div>
          <div>
            <span class="badge ${
              epa.disclosure_tier === "fhir_documented"
                ? "badge-a3"
                : epa.disclosure_tier === "preview_documented"
                ? "badge-a2"
                : "badge-a0"
            }">${esc(epa.disclosure_tier === "fhir_documented" ? `Open Specs (${portalDocCount}/4)` : epa.disclosure_tier === "preview_documented" ? "Preview / Coming Soon" : "No Public ePA Specs (0/4)")}</span>
          </div>
          <div class="wf-mini-row">${portalMiniChips}</div>
          <p class="dossier-col-copy">${esc(portalSummaryCopy)}</p>
        </div>
        <div class="dossier-col-card ${hasExternalSignal ? "accent" : ""}">
          <div class="dossier-col-label">Hubs, EHRs &amp; Pilots</div>
          <div>
            ${hubBadgeHtml || (p.live_ehr_signal ? `<span class="wf-badge wf-rx">${esc(p.live_ehr_signal)}</span>` : `<span class="wf-badge wf-none">No Hub / EHR Signal</span>`)}
          </div>
          <p class="dossier-col-copy">${esc(externalSummaryCopy)}</p>
        </div>
      </div>

      <div class="dossier-summary-block">
        <div class="dossier-meta-strip">
          <div class="kv-item"><div class="kv-k">CMS Regulated Scale</div><div class="kv-v mono">${esc(regLivesShort)}</div></div>
          <div class="kv-item"><div class="kv-k">CMS-0057-F Deadline</div><div class="kv-v">${esc(p.compliance_calendar || "Jan 1, 2027")}</div></div>
          <div class="kv-item kv-item-wide"><div class="kv-k">Delegated UM</div><div class="kv-v">${umTagsHtml(epa)}</div></div>
        </div>
        <p class="dossier-notes" style="margin:0">${esc(epa.evidence_notes || "")}</p>
      </div>

      ${signalsSectionHtml}

      <details class="drawer-section">
        <summary><span>Public Portal ePA Matrix, LOB &amp; UM Details</span><span class="disclosure-hint">${portalDocCount}/4 Public · 6 Workflows</span></summary>
        <div class="drawer-section-body">
          <div class="table-wrap" style="margin-bottom:12px">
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
          <div class="dossier-kv" style="margin-bottom:10px">
            <div class="kv-item"><div class="kv-k">Plan Scope on FHIR</div><div class="kv-v">${esc(epa.lob_scope_disclosure || "Undisclosed")}</div></div>
            <div class="kv-item"><div class="kv-k">Specialty / CPT List</div><div class="kv-v">${esc(epa.specialty_procedure_disclosure || "Undisclosed")}</div></div>
            <div class="kv-item"><div class="kv-k">CMS Regulated Enrollment</div><div class="kv-v mono">${esc(regLivesText)}</div></div>
            <div class="kv-item"><div class="kv-k">CMS-0057-F Calendar</div><div class="kv-v">${esc(p.compliance_calendar || "Jan 1, 2027 (Mandated Plans)")}</div></div>
          </div>
          <div style="margin-bottom:6px"><strong>CMS-0057-F Mandated LOBs:</strong> ${esc((epa.mandated_lobs || []).join(", ") || "—")}</div>
          <div style="margin-bottom:8px"><strong>Exempt / Separate LOBs:</strong> ${esc((epa.exempt_lobs || []).join(", ") || "—")}</div>
          <p class="dossier-notes" style="margin:0"><strong>Delegated UM Carve-Outs:</strong> ${esc(epa.delegated_um_carveouts || "Undisclosed in public FHIR docs.")}</p>
        </div>
      </details>

      <details class="drawer-section">
        <summary><span>Live Public FHIR Plan-Net Telemetry</span><span class="disclosure-hint">${esc(p.access_posture)} · ${p.plannet_resources_declared}/8 Res</span></summary>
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

      <div id="drawer-run-history-slot"></div>
    `;

    renderDossierRunHistory(p.payer_id, p.display_name);

    $("#drawer-footer").innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${epa.evidence_url ? `<a class="btn btn-primary btn-sm" href="${esc(epa.evidence_url)}" target="_blank" rel="noopener">Primary Evidence &nearr;</a>` : ""}
        <a class="btn btn-outline btn-sm" href="${esc(p.developer_portal_url)}" target="_blank" rel="noopener">Developer Portal &nearr;</a>
        <button type="button" class="btn btn-outline btn-sm" id="btn-download-report-card">Report Card JSON &darr;</button>
      </div>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-drawer-correct">Correct the Record &rarr;</button>
    `;

    const drawerCorrectBtn = $("#btn-drawer-correct");
    if (drawerCorrectBtn) {
      drawerCorrectBtn.addEventListener("click", () => {
        closePayerDrawer();
        openCorrectRecordModal(p);
      });
    }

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

    const explainScoreBtn = $("#drawer-explain-score-btn");
    const scoreBreakdownEl = $("#drawer-score-breakdown");
    if (explainScoreBtn && scoreBreakdownEl) {
      explainScoreBtn.addEventListener("click", () => {
        const willShow = scoreBreakdownEl.hidden;
        scoreBreakdownEl.hidden = !willShow;
        explainScoreBtn.setAttribute("aria-expanded", String(willShow));
        explainScoreBtn.textContent = willShow ? "Hide breakdown" : "Explain this score";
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
        ${scoreBadgeHtml(org.score)}
        ${org.sig ? `<span class="wf-badge wf-rx">${esc(org.sig)}</span>` : ""}
      </div>

      <details class="drawer-section" open>
        <summary><span>1. Open Lantern 100-Point Readiness Scorecard</span><span class="disclosure-hint">${org.score}/100</span></summary>
        <div class="drawer-section-body">
          ${renderScorecardChecklistHtml(org.checks, org.score, org)}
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
          ${(() => {
            const oxApis = [];
            if (org.ox_pa) oxApis.push("Electronic Prior Auth (ePA)");
            if (org.ox_prv) oxApis.push("Provider Access (PVA)");
            if (org.ox_p2p) oxApis.push("Payer-to-Payer (P2P)");
            return oxApis.length
              ? `<div class="live-hub-card" style="margin-top:12px"><h5>Live OnyxOS / Safhir Hub Listing</h5><p>${esc(oxApis.join(" · "))}. Listed as production active on <a href="https://developer.safhir.io/portal/data-providers/list" target="_blank" rel="noopener">developer.safhir.io &nearr;</a> (OAuth 2.0 / JWKS onboarding).</p></div>`
              : "";
          })()}
        </div>
      </details>
      ${aliasesSection}
    `;

    $("#drawer-footer").innerHTML = `
      <div style="display:flex;gap:8px;flex-wrap:wrap">
        ${org.portal_url ? `<a class="btn btn-primary btn-sm" href="${esc(org.portal_url)}" target="_blank" rel="noopener">Official Portal / URL &nearr;</a>` : ""}
        <button type="button" class="btn btn-outline btn-sm" id="btn-download-report-card">Report Card JSON &darr;</button>
      </div>
      <button type="button" class="btn btn-ghost btn-sm" id="btn-drawer-correct">Submit FHIR Endpoint &rarr;</button>
    `;

    const drawerCorrectBtn = $("#btn-drawer-correct");
    if (drawerCorrectBtn) {
      drawerCorrectBtn.addEventListener("click", () => {
        closePayerDrawer();
        openCorrectRecordModal(org);
      });
    }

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
          const readinessView = $("#view-readiness");
          const wd = $("#watchlist-drawer");
          if (wd && readinessView && !readinessView.hidden) wd.open = true;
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
    const scoreCell = includeLatency
      ? `<td class="num">${scoreCellHtml(p.open_lantern_score)}</td>`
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
        ${scoreCell}
        <td class="num">
          <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" data-track-payer="${esc(p.payer_id)}">
            ${tracked ? "✓ Tracked" : "+ Track"}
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

    tbody.innerHTML = list.map((p) => renderPayerRow(p, null, true)).join("");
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
              <th>Portal ePA</th>
              <th class="num">Score <button type="button" class="th-info-tip score-info-btn" data-explain-score title="Explain Open Lantern Readiness Score (0–100)" aria-label="Explain Open Lantern Readiness Score">?</button></th>
              <th class="num">Watchlist</th>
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
                    ${umShort ? `<div class="payer-seg-sub" title="Delegated Utilization Management (specialty prior-auth vendors)">PA Vendors: ${esc(umShort)}</div>` : ""}
                    ${hubSub}
                  </td>
                  <td>${wfMiniStrip(wf)}</td>
                  <td class="num">${scoreCellHtml(p.open_lantern_score)}</td>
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

    dd.innerHTML =
      matches
        .map((item, i) => {
          const isActive = i === state.typeaheadIndex;
          const act = isActive ? "active" : "";
          if (item.kind === "deep") {
            const p = item.payer;
            const epa = p.epa_depth || {};
            const aliasNote = item.matchedAlias
              ? `Matched plan: ${item.matchedAlias}`
              : (epa.aliases || []).slice(0, 3).join(", ");
            return `
          <div class="typeahead-item ${act}" role="option" aria-selected="${isActive}" data-ta-payer="${esc(p.payer_id)}" data-ta-idx="${i}">
            <div class="typeahead-main">
              <div class="typeahead-name">${esc(p.display_name)}</div>
              <div class="typeahead-sub">${esc(epa.footprint_label || p.segment)}${aliasNote ? " · " + esc(aliasNote) : ""}</div>
            </div>
            <div class="typeahead-right">
              ${shortScopeLabel(epa, p.payer_id)}
              ${scoreBadgeHtml(p.open_lantern_score)}
            </div>
          </div>`;
          }
          const o = item.org;
          const sub = item.matchedAlias
            ? `Matched plan: ${item.matchedAlias} · ${(o.progs || []).join(", ")}`
            : `${(o.progs || []).join(", ")}${(o.states || []).length ? " · " + o.states.slice(0, 4).join(", ") : ""}`;
          return `
        <div class="typeahead-item ${act}" role="option" aria-selected="${isActive}" data-ta-uni="${esc(o.id)}" data-ta-idx="${i}">
          <div class="typeahead-main">
            <div class="typeahead-name">${esc(o.name)}</div>
            <div class="typeahead-sub">${esc(sub)}</div>
          </div>
          <div class="typeahead-right">
            ${statusBadgeHtml(o.status)}
            ${scoreBadgeHtml(o.score)}
          </div>
        </div>`;
        })
        .join("") +
      `<div class="typeahead-footer">
        <span>Open Lantern Readiness Score (0–100)</span>
        <button type="button" class="score-explain-link" id="typeahead-explain-score-btn">Explain score</button>
      </div>`;
    dd.hidden = false;
    inp.setAttribute("aria-expanded", "true");
    const activeEl = dd.querySelector(".typeahead-item.active");
    if (activeEl) activeEl.scrollIntoView({ block: "nearest" });

    const taExplainBtn = dd.querySelector("#typeahead-explain-score-btn");
    if (taExplainBtn) {
      taExplainBtn.addEventListener("mousedown", (e) => {
        e.preventDefault();
        renderFinderTypeahead(false);
        openScoreExplainerModal();
      });
      taExplainBtn.addEventListener("click", (e) => {
        e.preventDefault();
        renderFinderTypeahead(false);
        openScoreExplainerModal();
      });
    }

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
    if (sumTitle) sumTitle.textContent = `My Practice Watchlist (${trackedPayers.length})`;

    const exportBtn = $("#btn-export-mix");
    if (exportBtn) exportBtn.hidden = trackedPayers.length === 0;

    const chipWatchlist = $("#chip-epa-watchlist");
    if (chipWatchlist) chipWatchlist.textContent = `Watchlist (${trackedPayers.length})`;

    const chgWlLabel = $("#changes-watchlist-label");
    if (chgWlLabel) {
      chgWlLabel.textContent = trackedPayers.length ? `Watchlist only (${trackedPayers.length})` : "Watchlist only";
    }
    if (state.activeView === "changes" && state.history) {
      renderChangesView();
    }

    const payersBar = $("#payers-watchlist-bar");
    if (payersBar) {
      payersBar.hidden = trackedPayers.length === 0 && state.epaTierFilter !== "watchlist";
      const cntSpan = $("#payers-watchlist-count");
      if (cntSpan) cntSpan.textContent = String(trackedPayers.length);
      const filterBtn = $("#btn-payers-filter-watchlist");
      if (filterBtn) {
        filterBtn.textContent = state.epaTierFilter === "watchlist" ? "Show All 100" : `View Watchlist (${trackedPayers.length})`;
      }
      const pExportBtn = $("#btn-payers-export-mix");
      if (pExportBtn) pExportBtn.hidden = trackedPayers.length === 0;
      const pClearBtn = $("#btn-payers-clear-mix");
      if (pClearBtn) pClearBtn.hidden = trackedPayers.length === 0;
    }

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
              <th>Delegated UM <span class="th-info-tip" tabindex="0" title="Delegated Utilization Management: third-party specialty prior-auth vendors (e.g., EviCore, Carelon, Evolent) handling radiology, cardiology, oncology, or MSK auths outside the payer's main portal/API." aria-label="Delegated Utilization Management: third-party specialty prior-auth vendors">?</span></th>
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
      if (state.epaTierFilter === "watchlist") {
        if (!state.payerMix.includes(p.payer_id)) return false;
      } else if (state.epaTierFilter === "hub_announced") {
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
      if (state.epaSortCol === "score") {
        const sa = Number(a.open_lantern_score) || 0;
        const sb = Number(b.open_lantern_score) || 0;
        return sa !== sb ? dir * (sa - sb) : a.display_name.localeCompare(b.display_name);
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
      if (state.epaTierFilter === "watchlist" && !state.payerMix.length) {
        tbody.innerHTML = `<tr><td colspan="7" style="padding:20px"><div class="mix-empty"><span>Your Practice Watchlist is empty. Click <strong>+ Track</strong> on any payer row to pin it here, or load a starter mix.</span><button type="button" class="btn btn-outline btn-sm" id="btn-epa-load-sample-mix">Load Top 5 National</button></div></td></tr>`;
        const sampleBtn = $("#btn-epa-load-sample-mix");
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
      if (state.uniTier === "onyx_pa" && !o.ox_pa) return false;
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

  }

  /* View 3 Drawer 2: Intermediary Hubs & Delegated UM Vendor Landscape */
  function renderResearchHubsAndUm() {
    const hubsEl = $("#research-hubs-landscape");
    const umGrid = $("#research-um-grid");
    const hintEl = $("#hubs-um-hint");
    if (!hubsEl || !umGrid || !state.data) return;

    const hubsSum = state.data.hubs_summary || {};
    const av = (hubsSum.hubs || []).find((h) => h.hub_id === "availity") || null;
    const ox = (hubsSum.hubs || []).find((h) => h.hub_id === "onyx-safhir") || null;
    const partners = hubsSum.partner_gated_intermediaries || [];

    if (av || ox) {
      const avPayers = (av && av.payers) || [];
      const paCnt = avPayers.filter((p) => p.prior_auth).length;
      const prvCnt = avPayers.filter((p) => p.provider_access).length;
      const p2pCnt = avPayers.filter((p) => p.payer_to_payer).length;
      const oxPayers = (ox && ox.payers) || [];
      const oxSum = (ox && ox.summary) || {};
      hubsEl.innerHTML = `
        <div class="hub-meta-strip">
          <div class="hub-meta-cell">
            <div class="hub-meta-label">Availity Gateway (${avPayers.length} Plans)</div>
            <div class="hub-meta-val">${paCnt} PA · ${prvCnt} Prov · ${p2pCnt} P2P · IP: ${esc((av && av.production_ip_status) || "TBD")}</div>
          </div>
          <div class="hub-meta-cell">
            <div class="hub-meta-label">Availity Companion Guide</div>
            <div class="hub-meta-val">v${esc((av && av.companion_guide_version) || "—")} · <a href="${esc((av && av.payer_list_url) || "#")}" target="_blank" rel="noopener">Payer List &nearr;</a></div>
          </div>
          <div class="hub-meta-cell">
            <div class="hub-meta-label">OnyxOS / Safhir (${oxPayers.length} Prod Active)</div>
            <div class="hub-meta-val">${oxSum.prior_auth_count || 0} active ePA · ${oxSum.matched_medicaid_ffs_epa || 0} State Medicaid · ${oxSum.matched_deep_audited_epa || 0} Top 100</div>
          </div>
          <div class="hub-meta-cell">
            <div class="hub-meta-label">OnyxOS / Safhir Roster</div>
            <div class="hub-meta-val">OAuth 2.0 / JWKS · <a href="${esc((ox && ox.payer_list_url) || "https://developer.safhir.io/portal/data-providers/list")}" target="_blank" rel="noopener">Data Providers &nearr;</a></div>
          </div>
        </div>
        <div class="hub-partners-grid spaced-top-sm">
          ${partners
            .map(
              (pt) => `
            <div class="hub-partner-card">
              <div class="blindspot-kicker">${esc(pt.visibility_posture || "Partner-Gated")}</div>
              <h4>${esc(pt.hub_name || pt.name || "")}</h4>
              <p>${esc(pt.summary || pt.notes || "")}</p>
              ${pt.portal_url ? `<a class="signal-link" href="${esc(pt.portal_url)}" target="_blank" rel="noopener">Source &nearr;</a>` : ""}
            </div>`
            )
            .join("")}
        </div>
      `;
    }

    const vendorDefs = [
      { key: "evicore", name: "EviCore (Evernorth)", scope: "Imaging, Cardiology, Radiation Oncology, MSK & Medical Oncology" },
      { key: "carelon", name: "Carelon Medical Benefits Management", scope: "Radiology, Cardiology, Sleep, Oncology & Post-Acute Care" },
      { key: "evolent", name: "Evolent / National Imaging Associates (NIA)", scope: "Advanced Imaging, Cardiac, MSK & Oncology Specialty UM" },
      { key: "turningpoint", name: "TurningPoint Healthcare Solutions", scope: "Musculoskeletal, Orthopedic, Spine & Cardiac Surgery" },
      { key: "cohere", name: "Cohere Health", scope: "Musculoskeletal, Cardiology & Digital Prior Auth Orchestration" },
      { key: "optum", name: "Optum Specialty UM / Behavioral", scope: "Behavioral Health, Physical Therapy, Chiropractic & Specialty Care" },
    ];
    const payers = state.data.payers || [];
    const cards = vendorDefs
      .map((vd) => {
        const matches = payers.filter((p) => {
          const txt = String(((p.epa_depth || {}).delegated_um_carveouts) || "").toLowerCase();
          if (vd.key === "evolent") return txt.includes("evolent") || txt.includes("nia");
          return txt.includes(vd.key);
        });
        return { ...vd, count: matches.length, sample: matches.slice(0, 4).map((m) => m.display_name) };
      })
      .filter((v) => v.count > 0)
      .sort((a, b) => b.count - a.count);

    if (hintEl) {
      hintEl.textContent = `${av ? (av.payers || []).length : 0} Availity Payers · ${partners.length} Partner Hubs · ${cards.length} UM Vendors`;
    }

    umGrid.innerHTML = cards
      .map(
        (v) => `
      <button type="button" class="um-vendor-card" data-um-query="${esc(v.name.split(" ")[0])}">
        <div class="um-vendor-head">
          <strong>${esc(v.name)}</strong>
          <span class="badge badge-a2">${v.count} ${v.count === 1 ? "plan" : "plans"}</span>
        </div>
        <p class="um-vendor-scope">${esc(v.scope)}</p>
        <div class="um-vendor-sample">${esc(v.sample.join(", "))}${v.count > 4 ? ` +${v.count - 4} more` : ""}</div>
        <span class="kpi-action-cue">Filter in All Payers →</span>
      </button>`
      )
      .join("");

    umGrid.querySelectorAll("[data-um-query]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const q = btn.dataset.umQuery;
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
        state.epaTierFilter = "ALL";
        state.postureFilter = "ALL";
        state.epaSearch = q;
        const searchEl = $("#epa-search");
        if (searchEl) searchEl.value = q;
        $$("#epa-tier-filters .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.epaTier === "ALL"));
        const postureSel = $("#posture-select");
        if (postureSel) postureSel.value = "ALL";
        switchView("payers");
        renderEpaView();
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    });
  }

  /* Modals */
  function openModal(title, htmlContent, eyebrow = "") {
    const eb = $("#modal-eyebrow");
    if (eb) {
      eb.textContent = eyebrow || "";
      eb.hidden = !eyebrow;
    }
    $("#modal-title").textContent = title;
    $("#modal-body").innerHTML = htmlContent;
    $("#modal-backdrop").hidden = false;
  }

  function closeModal() {
    $("#modal-backdrop").hidden = true;
  }

  function openAboutModal() {
    const slug = (state.data && state.data.repo_slug) || "muhammadc/open-lantern-payers";
    const rebuildPrompt = `Build "Open Lantern for Payers" — an open-source, zero-PHI tracker for US health plan CMS-0057-F electronic prior authorization (CRD, DTR, PAS) readiness and live FHIR Plan-Net telemetry, inspired by ONC Lantern.

1. Data & Live Probing Pipeline (Python):
   - Audit 100 major US health plans (~88% of regulated MA + Medicaid MCO lives) across public developer portals, live FHIR R4 Plan-Net /metadata & search endpoints, SMART-on-FHIR discovery, and delegated UM carve-outs (Carelon, EviCore, Evolent, Cohere).
   - Scrape Availity's live CMS-0057-F Payer List and track 9 additional clearinghouses & multi-payer hubs (BCBSA Hub, Optum Real, Cohere, Waystar, Experian Health, CoverMyMeds Medical, TriZetto/SSI/Inovalon, Rhyme/1upHealth/Opala/MCG, and Bilateral EHR Networks) without inflating FHIR scores with legacy EDI 278 lists.
   - Build a 477-parent-org CMS-0057-F registry with 1,672+ plan aliases, 56 Medicaid FFS agencies, 37 CMS SMA endpoints, and PY2027 QHP MR URLs, scored via a deterministic 100-point rubric and archived with SHA-256 .meta.json sidecars + DuckDB/Parquet exports.

2. Static Web Explorer (HTML/CSS/JS + GitHub Pages):
   - Use Newsreader + Plus Jakarta Sans + JetBrains Mono, #FAFAFA light default + #0B0F19 dark toggle, and a nautical lantern mark.
   - View 1 (ePA Readiness): Hero + live telemetry beacon SVG, 4 clickable KPI cards, 3-milestone regulatory timeline, interactive 51-tile US Market Lookup map (NJ default, zero hover bounce), 3-mode Telemetry Snapshot (ePA | Intermediary Hubs | Plan-Net), Top Payers table, and Signal Feed.
   - View 2 (All Payers): Searchable/sortable 100-payer ledger with Watchlist filter chip, inline Watchlist bar + CSV export, plus Full 477-org Universe toggle with 100-point Report Card slide-over drawer.
   - View 3 (Research & Data): News & Surveys, Intermediary Hubs & Delegated UM Landscape, 100-point Rubric & SHA-256 Provenance, and CC BY 4.0 Open Exports + DuckDB SQL.`;

    openModal(
      "Open Lantern for Payers",
      `
        <div class="about-stack">
          <div class="about-card">
            <div class="about-card-label">Author</div>
            <div class="about-card-value">
              Made by Muhammad C &middot; <a href="https://x.com/muhammadc" target="_blank" rel="noopener">x.com/muhammadc &nearr;</a>
            </div>
          </div>

          <div class="about-card">
            <div class="about-card-label">Source Code</div>
            <div class="about-card-value">
              <a href="https://github.com/${esc(slug)}" target="_blank" rel="noopener">github.com/${esc(slug)} &nearr;</a>
            </div>
          </div>

          <div class="about-card">
            <div class="about-card-label">License</div>
            <div class="about-card-value">
              <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener">CC BY 4.0 &middot; Creative Commons Attribution 4.0 &nearr;</a>
            </div>
          </div>

          <div class="about-card">
            <div class="about-card-label">Built With</div>
            <div class="about-card-value">Google Antigravity</div>
          </div>

          <div class="about-card">
            <div class="about-card-label">References</div>
            <div class="about-card-value">
              <button type="button" class="about-link-btn" id="about-references-btn">Learn More &amp; Authoritative Sources &rarr;</button>
            </div>
          </div>

          <details class="about-details" id="about-prompt-details">
            <summary>&lt;/&gt; Prompt &amp; Edits Used to Make This</summary>
            <div class="about-details-body">
              <div class="about-prompt-head">
                <span>Example prompt to rebuild this tool</span>
                <button type="button" class="btn btn-outline btn-sm" id="btn-copy-rebuild-prompt">Copy Prompt</button>
              </div>
              <pre class="about-prompt-pre" id="about-rebuild-prompt">${esc(rebuildPrompt)}</pre>
            </div>
          </details>
        </div>

        <div class="about-footer-cta">
          <button type="button" class="btn btn-outline btn-sm" id="about-explore-btn">Explore Local Payers &rarr;</button>
        </div>
      `,
      "About"
    );

    const refBtn = $("#about-references-btn");
    if (refBtn) {
      refBtn.addEventListener("click", () => {
        closeModal();
        switchView("research");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    const expBtn = $("#about-explore-btn");
    if (expBtn) {
      expBtn.addEventListener("click", () => {
        closeModal();
        switchView("readiness");
        const target = $("#find-my-payer");
        if (target) target.scrollIntoView({ behavior: "smooth" });
      });
    }

    const copyBtn = $("#btn-copy-rebuild-prompt");
    if (copyBtn) {
      copyBtn.addEventListener("click", () => {
        if (navigator.clipboard) {
          navigator.clipboard.writeText(rebuildPrompt).catch(() => {});
        }
        copyBtn.textContent = "Copied";
        setTimeout(() => {
          copyBtn.textContent = "Copy Prompt";
        }, 1600);
      });
    }
  }

  function openCorrectRecordModal(target = null) {
    const isDeep = Boolean(target && target.payer_id);
    const isOrg = Boolean(target && !target.payer_id && target.id);
    const prefillId = isDeep ? target.payer_id : isOrg ? target.id : "";
    const prefillName = isDeep ? target.display_name : isOrg ? target.name : "";
    const prefillUrl = isDeep
      ? target.plannet_base_url || target.developer_portal_url || ""
      : isOrg
        ? target.fhir_url || target.portal_url || ""
        : "";
    const prefillDetails = isDeep
      ? `Observed posture: ${target.access_posture} (${target.access_posture_label})\nObserved /metadata status: ${target.metadata_http_status ?? "none"}\nObserved search status: ${target.smoke_http_status ?? "none"}\n\nPlease describe the updated public Plan-Net or CMS-0057-F endpoint:`
      : isOrg
        ? `CMS-0057-F Universe Org: ${target.name} (Rank #${target.r}, Score ${target.score}/100)\nPrograms: ${(target.progs || []).join(", ")}\n\nPlease share the payer's public Plan-Net or CMS-0057-F developer portal URL:`
        : "";

    const endpoint =
      (state.config && state.config.brand && state.config.brand.correctRecordEndpoint) || "";
    const fallbackUrl = buildCorrectRecordUrl(target);
    const subject = prefillName ? esc(prefillName) : "any health plan or NPI record";

    openModal(
      "Correct the Record — Telemetry Triage",
      `
        <p style="margin-top:0">Open Lantern for Payers publishes strictly verifiable primary-source HTTP/FHIR telemetry. Submit an updated Plan-Net base URL, CMS-0057-F ePA portal link, or access posture correction below — <strong>no GitHub account required</strong>.</p>
        <div class="dossier-url" style="margin:10px 0">Target: <strong>${subject}</strong></div>
        <form class="ctr-form" id="ctr-form" novalidate>
          <input type="text" id="ctr-website" class="ctr-honeypot" tabindex="-1" autocomplete="off" aria-hidden="true" />
          <div class="ctr-field">
            <label class="ctr-label" for="ctr-payer-id">Health Plan / Payer ID or NPI</label>
            <input type="text" id="ctr-payer-id" class="ctr-input" required maxlength="160" placeholder="e.g., aetna, florida-blue, or 10-digit NPI" value="${esc(prefillId)}" />
          </div>
          <div class="ctr-field">
            <label class="ctr-label" for="ctr-type">Type of Update / Correction</label>
            <select id="ctr-type" class="input-select" required>
              <option value="CMS-0057-F ePA Portal / Hub Update">CMS-0057-F ePA Portal / Hub Update</option>
              <option value="Updated public Plan-Net FHIR Base URL">Updated public Plan-Net FHIR Base URL</option>
              <option value="New CMS-4208-F2 Bulk FHIR Publish URL">New CMS-4208-F2 Bulk FHIR Publish URL</option>
              <option value="Authentication / Access Posture Change">Authentication / Access Posture Change</option>
              <option value="Add New Health Plan to Cohort">Add New Health Plan to Cohort</option>
              <option value="County Testbed / NPI Reconciliation Question">County Testbed / NPI Reconciliation Question</option>
            </select>
          </div>
          <div class="ctr-field">
            <label class="ctr-label" for="ctr-url">Primary-Source Verification URL</label>
            <input type="url" id="ctr-url" class="ctr-input" required maxlength="500" placeholder="https://..." value="${esc(prefillUrl)}" />
          </div>
          <div class="ctr-field">
            <label class="ctr-label" for="ctr-details">Technical Details / Observed Response</label>
            <textarea id="ctr-details" class="ctr-textarea" required maxlength="4000" placeholder="curl -sS -H 'Accept: application/fhir+json' https://.../metadata">${esc(prefillDetails)}</textarea>
          </div>
          <div class="ctr-field">
            <label class="ctr-label" for="ctr-contact">Contact Email or Handle <span class="ctr-label-opt">(Optional, for follow-up)</span></label>
            <input type="text" id="ctr-contact" class="ctr-input" maxlength="160" placeholder="e.g., engineering@payer.com" />
          </div>
          <div id="ctr-status" class="ctr-status" hidden></div>
          <div class="ctr-actions">
            <button type="submit" class="btn btn-primary" id="ctr-submit-btn">Submit Correction &rarr;</button>
            <a class="btn btn-ghost btn-sm" id="ctr-github-fallback" href="${esc(fallbackUrl)}" target="_blank" rel="noopener">Or submit via GitHub Issues &rarr;</a>
          </div>
        </form>
      `
    );

    const form = $("#ctr-form");
    const statusEl = $("#ctr-status");
    const submitBtn = $("#ctr-submit-btn");
    const ghLink = $("#ctr-github-fallback");
    if (!form) return;

    const getFormPayload = () => ({
      payer_or_npi: ($("#ctr-payer-id") && $("#ctr-payer-id").value.trim()) || "",
      display_name: prefillName,
      correction_type: ($("#ctr-type") && $("#ctr-type").value) || "",
      primary_url: ($("#ctr-url") && $("#ctr-url").value.trim()) || "",
      details: ($("#ctr-details") && $("#ctr-details").value.trim()) || "",
      contact: ($("#ctr-contact") && $("#ctr-contact").value.trim()) || "",
      website: ($("#ctr-website") && $("#ctr-website").value) || "",
    });

    const syncGithubLink = () => {
      if (ghLink) ghLink.href = buildCorrectRecordUrl(target, getFormPayload());
    };
    form.addEventListener("input", syncGithubLink);
    form.addEventListener("change", syncGithubLink);

    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const payload = getFormPayload();
      syncGithubLink();

      if (!payload.payer_or_npi || !payload.primary_url || payload.details.length < 10) {
        statusEl.hidden = false;
        statusEl.className = "ctr-status is-error";
        statusEl.textContent = "Please provide a Payer ID/NPI, a valid https:// verification URL, and at least 10 characters of details.";
        return;
      }

      if (!endpoint) {
        statusEl.hidden = false;
        statusEl.className = "ctr-status is-error";
        statusEl.innerHTML = `Direct submission endpoint is not configured. Use <a href="${esc(ghLink.href)}" target="_blank" rel="noopener">GitHub Issues &rarr;</a>.`;
        return;
      }

      submitBtn.disabled = true;
      submitBtn.textContent = "Submitting…";
      statusEl.hidden = true;

      try {
        const resp = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data.ok) {
          statusEl.hidden = false;
          statusEl.className = "ctr-status is-success";
          statusEl.innerHTML = data.issue_url
            ? `<strong>Submitted!</strong> Public triage ticket created: <a href="${esc(data.issue_url)}" target="_blank" rel="noopener">Issue #${esc(data.issue_number)} &nearr;</a>`
            : `<strong>Submitted!</strong> Thank you — your telemetry correction has been recorded.`;
          submitBtn.textContent = "Submitted";
          return;
        }
        throw new Error(data.error || `HTTP ${resp.status}`);
      } catch (err) {
        statusEl.hidden = false;
        statusEl.className = "ctr-status is-error";
        statusEl.innerHTML = `
          <div><strong>Could not submit directly:</strong> ${esc(err.message)}</div>
          <div style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap">
            <a class="btn btn-outline btn-sm" href="${esc(ghLink.href)}" target="_blank" rel="noopener">Open Pre-Filled GitHub Issue &rarr;</a>
            <button type="button" class="btn btn-ghost btn-sm" id="ctr-copy-report">Copy Formatted Report</button>
          </div>
        `;
        const copyReportBtn = $("#ctr-copy-report");
        if (copyReportBtn) {
          copyReportBtn.addEventListener("click", () => {
            const md = `Health Plan / Payer ID: ${payload.payer_or_npi}\nType: ${payload.correction_type}\nVerification URL: ${payload.primary_url}\nContact: ${payload.contact || "N/A"}\n\n${payload.details}`;
            if (navigator.clipboard) navigator.clipboard.writeText(md).catch(() => {});
            copyReportBtn.textContent = "Copied";
          });
        }
        submitBtn.disabled = false;
        submitBtn.textContent = "Submit Correction →";
      }
    });
  }

  /* Open Data, 100-Point Scorecard Rubric, DuckDB SQL & Methodology */
  function renderOpenData() {
    const cfg = state.config || {};
    const h = state.data.headline;

    const resHead = $("#research-heading");
    if (resHead && cfg.sections && cfg.sections.research && cfg.sections.research.headline) {
      resHead.textContent = cfg.sections.research.headline;
    }
    const resLead = $("#research-lead");
    if (resLead && cfg.sections && cfg.sections.research && cfg.sections.research.sub) {
      resLead.textContent = cfg.sections.research.sub;
    }

    const provHint = $("#prov-count-hint");
    if (provHint) provHint.textContent = `${fmtInt(h.total_provenance_artifacts)} SHA-256 Artifacts`;

    const rubricBody = $("#scorecard-rubric-tbody");
    if (rubricBody && state.data.scorecard_rubric) {
      const totalPts = state.data.scorecard_rubric.reduce((acc, c) => acc + (c.max_pts || 0), 0);
      rubricBody.innerHTML =
        state.data.scorecard_rubric
          .map(
            (c) => `
          <tr>
            <td><span class="badge badge-a0">${esc(c.cat)}</span></td>
            <td class="payer-name-cell">${esc(c.label)}</td>
            <td class="num mono">${c.max_pts} pts</td>
          </tr>`
          )
          .join("") +
        `<tr>
          <td></td>
          <td><strong>Total Deterministic Open Lantern Score</strong></td>
          <td class="num mono"><strong>${totalPts} pts</strong></td>
        </tr>`;
    }

    const sqlCode = $("#duckdb-sql-code");
    if (sqlCode && cfg.methodology && cfg.methodology.duckdbSql) {
      sqlCode.textContent = cfg.methodology.duckdbSql;
    }

    const pipeEl = $("#methodology-pipeline");
    if (pipeEl) {
      pipeEl.innerHTML = `
        <h4>How Data Is Collected, Classified &amp; Recorded</h4>
        <p class="muted-caption" style="margin:0">
          Open Lantern for Payers collects primary-source public data via automated, open-source Python scripts running every Monday at 06:00 UTC on GitHub Actions. No private login credentials, NDA-gated specs, or PHI are ever used.
        </p>

        <div class="methodology-sources-grid">
          <div class="methodology-source-box">
            <h5>1. Primary Data Sources Collected</h5>
            <ul class="clean-list">
              <li><strong>Federal Registries:</strong> CMS Medicare Advantage contract enrollment, Medicaid.gov MCO enrollment, 56 State/Territory Medicaid FFS agencies, CMS's State Medicaid Agency (SMA) Endpoint Directory (37 live SMA FHIR URLs), and PY2027 FFM QHP machine-readable index files (477 regulated parent orgs &amp; 1,672+ plan aliases).</li>
              <li><strong>Live Unauthenticated FHIR Probes:</strong> Direct weekly HTTP/FHIR requests (<code>OpenLanternPayers/1.0</code> User-Agent) against 100 major health plans' <code>/metadata</code> CapabilityStatements, unauthenticated Plan-Net searches, pagination links, and <code>/.well-known/smart-configuration</code> discovery endpoints.</li>
              <li><strong>Developer Portals &amp; Intermediary Hubs:</strong> Automated HTML text capture of all 100 public developer portals, weekly live scraping of both open CMS-0057-F FHIR hub rosters — Availity's Payer List &amp; Companion Guide (<code>api.availity.com</code>) and OnyxOS / Safhir's Data Providers roster (<code>developer.safhir.io</code>) — plus the CMS Health Tech Ecosystem ePA Early Adopter cohort and verified bilateral EHR launches (including <a href="https://www.epic.com/epic/post/payers-providers-and-epic-launch-real-time-prior-authorization-checks/" target="_blank" rel="noopener">Epic's Aug 2026 CRD launch &nearr;</a>).</li>
              <li><strong>Not Used in Data (External Reference Only):</strong> <a href="https://confluence.hl7.org/pages/viewpage.action?pageId=161057767&amp;spaceKey=DVP&amp;title=Da%2BVinci%2BIn%2BAction%2BInteractive%2B-%2BImplementations%2BTo%2BDate" target="_blank" rel="noopener">HL7 Da Vinci In Action Interactive — Implementations To Date (Confluence) &nearr;</a> — linked for reference only; its content is <strong>not used</strong> in Open Lantern datasets or scores because it requires a login (WAF-gated Confluence) and relies on voluntary self-reported cell shading rather than verifiable public FHIR endpoints.</li>
            </ul>
          </div>
          <div class="methodology-source-box">
            <h5>2. Why a "Live" Payer May Not Count Under "Open Portal Specs"</h5>
            <ul class="clean-list">
              <li><strong>Public Portal FHIR ePA Specs (e.g., CareSource, Blue Cross NC):</strong> Reserved strictly for payers publishing verifiable Da Vinci CRD, DTR, or PAS technical documentation directly on their own public developer portal without requiring partner credentials.</li>
              <li><strong>Hub / EHR / Early Adopter (e.g., Humana, Cambia/Regence, UHC, Aetna, Wellmark, SCAN, Point32Health):</strong> Tracks plans with confirmed live bilateral EHR deployments (such as Humana + athenahealth/Availity, or UHC/Aetna/Network Health on Epic CRD), Availity CMS-0057-F PA Hub listings (such as Cambia/Regence, HCSC, Horizon), OnyxOS / Safhir active ePA hub listings (such as Wellmark, SCAN Health, Point32Health, NHPRI, MedStar), or CMS Early Adopter pledges where standalone open specs are not published on the payer's own portal.</li>
              <li><strong>Strict Guardrails:</strong> Partner-gated portals behind logins are never crawled with credentials; legacy EDI X12 278 clearinghouse payer lists (Waystar, Experian Health, TriZetto, SSI, Inovalon) are cataloged separately and never counted toward CMS-0057-F FHIR scores; undocumented capabilities remain <em>Undisclosed Publicly</em> until a verifiable public URL is published or submitted via <em>Correct the Record</em>.</li>
            </ul>
          </div>
        </div>

        <div class="pipeline-steps-grid">
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 01 · Federal Universe</div>
            <h5>CMS Registry Assembly</h5>
            <p>Ingests CMS MA enrollment, Medicaid.gov MCO enrollment, 56 Medicaid FFS agencies, CMS's SMA Endpoint Directory, and PY2027 QHP machine-readable URLs into 477 parent orgs and 1,672+ plan aliases.</p>
            <span class="pipeline-step-script">build_payer_universe.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 02 · Live FHIR Probes</div>
            <h5>Unauthenticated Endpoint Testing</h5>
            <p>Runs concurrency-bounded async HTTP/FHIR probes against <code>/metadata</code>, live Plan-Net search &amp; pagination, <code>/.well-known/smart-configuration</code>, 37 SMA endpoints, and QHP JSON indexes, recording HTTP status, latency (ms), FHIR R4 version, and resource count.</p>
            <span class="pipeline-step-script">probe_plannet.py · probe_universe_endpoints.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 03 · Clearinghouse Hubs</div>
            <h5>Intermediary &amp; Hub Scraping</h5>
            <p>Scrapes both open CMS-0057-F hub rosters — Availity's Payer List &amp; Companion Guide and OnyxOS / Safhir's production-active Data Providers directory — links listed plans to the 477-org registry, and catalogs 9 partner-gated hubs and legacy EDI 278 clearinghouses separately.</p>
            <span class="pipeline-step-script">ingest_intermediary_hubs.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 04 · Portal Audits</div>
            <h5>SHA-256 Diff-Cached Text Scan</h5>
            <p>Fetches all 100 developer portals, strips HTML to visible text, hashes normalized content into <code>portal_hash_cache.json</code> to skip unchanged pages, and runs deterministic regex screening for CRD, DTR, PAS, <code>Claim/$submit</code>, hubs, and delegated UM vendors.</p>
            <span class="pipeline-step-script">audit_payer_portals.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 05 · Cryptographic Log</div>
            <h5>SHA-256 Sidecars &amp; History</h5>
            <p>Writes a <code>.meta.json</code> sidecar (source URL, UTC timestamp, HTTP status, byte size, SHA-256 digest) for every raw probe and export, appends weekly deltas to <code>probe_timeseries.jsonl</code>, and deploys via GitHub Pages.</p>
            <span class="pipeline-step-script">refresh_web_dataset.py · weekly_probe.yml</span>
          </div>
        </div>
      `;
    }

    const methGrid = $("#methodology-grid");
    if (methGrid && cfg.methodology) {
      const postureList = (cfg.methodology.postureRubric || [])
        .map((r) => `<li><strong>${esc(r.code)} (${esc(r.label)}):</strong> ${esc(r.desc)}</li>`)
        .join("");
      methGrid.innerHTML = `
        <div class="methodology-col">
          <h4>Plan-Net Access Posture (A0–A3)</h4>
          <ul class="clean-list">${postureList}</ul>
        </div>
        <div class="methodology-col">
          <h4>CMS-0057-F Workflow &amp; Hub Verification</h4>
          <ul class="clean-list">
            <li><strong>Public Portal Specs:</strong> Verifiable CRD, DTR, or PAS endpoint docs published directly on the payer's developer portal.</li>
            <li><strong>Hub / EHR / Early Adopter:</strong> Live-scraped Availity CMS-0057-F PA Hub listing, confirmed EHR CRD/PAS rollout, or CMS Early Adopter roster.</li>
            <li><strong>Delegated UM Carve-Outs:</strong> Documented specialty prior-auth delegation (EviCore, Carelon, Evolent/NIA, TurningPoint).</li>
          </ul>
        </div>
        <div class="methodology-col">
          <h4>Scope &amp; Provenance</h4>
          <ul class="clean-list">
            <li>Inspired by <a href="https://lantern.healthit.gov/" target="_blank" rel="noopener">ONC Lantern &nearr;</a>, bringing open, primary-source FHIR telemetry to US health plans.</li>
            <li>Zero PHI; every weekly endpoint probe, hub scrape, and CMS registry snapshot carries a SHA-256 provenance manifest.</li>
            <li>Licensed under Creative Commons Attribution 4.0 International (CC BY 4.0).</li>
          </ul>
        </div>
      `;
    }

    $("#exports-tbody").innerHTML = (state.data.open_exports || [])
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

    $("#provenance-tbody").innerHTML = (state.data.provenance_manifest || [])
      .map(
        (p) => `
      <tr>
        <td class="mono">${esc(p.artifact_path)}</td>
        <td class="mono">${esc(p.fetched_at_utc)}</td>
        <td class="num mono">${p.http_status ?? "—"}</td>
        <td class="mono" title="${esc(p.sha256)}">${esc((p.sha256 || "").slice(0, 16))}…</td>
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

    const badgeCls = article.excludedFromData ? "badge-a0" : signalBadgeClass(article.category);
    const linkLabel = article.excludedFromData ? "External Ref (Login Required) &nearr;" : "Source &nearr;";

    return `
      <article class="signal-card" data-signal-id="${esc(article.id)}">
        <div class="signal-meta">
          <span class="badge ${badgeCls}">${esc(article.categoryLabel)}</span>
          <span class="signal-date">${esc(article.dateLabel)}</span>
        </div>
        <div class="signal-source">${esc(article.source)}</div>
        <h3 class="signal-title">
          <a href="${esc(article.url)}" target="_blank" rel="noopener">${esc(article.title)} &nearr;</a>
        </h3>
        <p class="signal-summary">${esc(article.summary)}</p>
        <div class="signal-footer">
          <div class="signal-payer-chips">${chipsHtml}${extraCount}</div>
          <a class="signal-link" href="${esc(article.url)}" target="_blank" rel="noopener">${linkLabel}</a>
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
    const excludedCount = articles.filter((a) => a.excludedFromData).length;
    const primaryCount = articles.length - excludedCount;
    const newsHint = $("#news-count-hint");
    if (newsHint) {
      newsHint.textContent = excludedCount
        ? `${primaryCount} Primary Sources · ${excludedCount} Excluded Ref`
        : `${primaryCount} Primary Sources`;
    }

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

    // All Payers filters & sorting
    $$("#epa-tier-filters .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        $$("#epa-tier-filters .seg-btn").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        state.epaTierFilter = btn.dataset.epaTier;
        renderEpaView();
        renderPayerMix();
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

    const payersFilterMixBtn = $("#btn-payers-filter-watchlist");
    if (payersFilterMixBtn) {
      payersFilterMixBtn.addEventListener("click", () => {
        const next = state.epaTierFilter === "watchlist" ? "ALL" : "watchlist";
        state.epaTierFilter = next;
        $$("#epa-tier-filters .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.epaTier === next));
        renderEpaView();
        renderPayerMix();
      });
    }

    const payersExportMixBtn = $("#btn-payers-export-mix");
    if (payersExportMixBtn) payersExportMixBtn.addEventListener("click", exportPayerMixCsv);

    const payersClearMixBtn = $("#btn-payers-clear-mix");
    if (payersClearMixBtn) {
      payersClearMixBtn.addEventListener("click", () => {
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

    const footerAbout = $("#footer-about-btn");
    if (footerAbout) {
      footerAbout.addEventListener("click", () => openAboutModal());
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
        const methDrawer = $("#research-methodology-drawer");
        if (methDrawer) {
          methDrawer.open = true;
          methDrawer.scrollIntoView({ behavior: "smooth" });
        } else {
          window.scrollTo({ top: 0, behavior: "smooth" });
        }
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

    document.addEventListener("click", (e) => {
      const btn = e.target && e.target.closest ? e.target.closest("[data-explain-score]") : null;
      if (btn) {
        e.preventDefault();
        e.stopPropagation();
        openScoreExplainerModal();
      }
    });

    const snapBtn = $("#header-snapshot-label");
    if (snapBtn) {
      snapBtn.addEventListener("click", () => {
        switchView("changes");
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    $$("#changes-range-toggle .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.changesRange = btn.dataset.changesRange || "7";
        state.changesFrom = null;
        state.changesTo = null;
        renderChangesView();
      });
    });

    $$("#changes-chart-tabs .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.changesTrendMode = btn.dataset.trendMode || "plannet";
        $$("#changes-chart-tabs .seg-btn").forEach((b) => {
          const isMatch = b === btn;
          b.classList.toggle("active", isMatch);
          b.setAttribute("aria-selected", String(isMatch));
        });
        renderChangesTrendChart();
      });
    });

    $$("#changes-cat-filters .seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.changesCat = btn.dataset.changeCat || "ALL";
        $$("#changes-cat-filters .seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        renderChangesView();
      });
    });

    const chgSearch = $("#changes-search");
    if (chgSearch) {
      chgSearch.addEventListener("input", (e) => {
        state.changesSearch = e.target.value;
        renderChangesView();
      });
    }

    const chgHideFlap = $("#changes-hide-flapping");
    if (chgHideFlap) {
      chgHideFlap.addEventListener("change", (e) => {
        state.changesHideFlapping = Boolean(e.target.checked);
        renderChangesView();
      });
    }

    const chgWlOnly = $("#changes-watchlist-only");
    if (chgWlOnly) {
      chgWlOnly.addEventListener("change", (e) => {
        state.changesScope = e.target.checked ? "watchlist" : "all";
        renderChangesView();
      });
    }

    const chgExportBtn = $("#btn-changes-export-csv");
    if (chgExportBtn) {
      chgExportBtn.addEventListener("click", exportChangesCsv);
    }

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

  /* ==========================================================================
     CHANGES OVER TIME (LAZY HISTORY, CLIENT DIFF ENGINE, SVG TRENDS & DOSSIER)
     ========================================================================== */

  const POSTURE_ORDER = { A3: 3, A2: 2, A1: 1, A0: 0 };
  const POSTURE_NAMES = {
    A3: "A3 Open",
    A2: "A2 Quirk",
    A1: "A1 Metadata",
    A0: "A0 Gated",
  };
  const EPA_ORDER = {
    fhir_documented: 3,
    preview_documented: 2,
    hub_announced: 1,
    delegated_only: 0,
    undisclosed: 0,
  };
  const EPA_NAMES = {
    fhir_documented: "FHIR ePA Docs",
    preview_documented: "Portal Preview",
    hub_announced: "Hub / EHR Signal",
    delegated_only: "Delegated UM",
    undisclosed: "Undisclosed",
  };

  function parseRunDateMs(runId) {
    const t = Date.parse(`${runId}T00:00:00Z`);
    return Number.isNaN(t) ? 0 : t;
  }

  function fmtShortRunDate(runId, includeYear) {
    const ms = parseRunDateMs(runId);
    if (!ms) return runId || "";
    const d = new Date(ms);
    return d.toLocaleDateString("en-US", {
      month: "short",
      day: "numeric",
      ...(includeYear ? { year: "numeric" } : {}),
      timeZone: "UTC",
    });
  }

  function resolveChangesWindow(runs, range) {
    if (!runs || !runs.length) {
      return { fromId: null, toId: null, windowRuns: [], spanDays: 0, historySpanDays: 0, requestedDays: null };
    }
    const lastRun = runs[runs.length - 1];
    const firstRun = runs[0];
    const lastMs = parseRunDateMs(lastRun.run_id);
    const firstMs = parseRunDateMs(firstRun.run_id);
    const historySpanDays = Math.max(0, Math.round((lastMs - firstMs) / 86400000));

    if (range === "custom" && state.changesFrom && state.changesTo) {
      const idxA = runs.findIndex((r) => r.run_id === state.changesFrom);
      const idxB = runs.findIndex((r) => r.run_id === state.changesTo);
      if (idxA >= 0 && idxB >= 0) {
        const lo = Math.min(idxA, idxB);
        const hi = Math.max(idxA, idxB);
        const wRuns = runs.slice(lo, hi + 1);
        const spanDays = Math.max(
          0,
          Math.round((parseRunDateMs(runs[hi].run_id) - parseRunDateMs(runs[lo].run_id)) / 86400000)
        );
        return {
          fromId: runs[lo].run_id,
          toId: runs[hi].run_id,
          windowRuns: wRuns,
          spanDays,
          historySpanDays,
          requestedDays: null,
        };
      }
    }

    if (range === "all" || runs.length === 1) {
      return {
        fromId: firstRun.run_id,
        toId: lastRun.run_id,
        windowRuns: runs,
        spanDays: historySpanDays,
        historySpanDays,
        requestedDays: null,
      };
    }

    const days = Number(range) || 7;
    const cutoffMs = lastMs - days * 86400000;
    let wRuns = runs.filter((r) => parseRunDateMs(r.run_id) >= cutoffMs);
    if (wRuns.length < 2 && runs.length >= 2) {
      wRuns = runs.slice(-2);
    }
    const fromRun = wRuns[0];
    const spanDays = Math.max(0, Math.round((lastMs - parseRunDateMs(fromRun.run_id)) / 86400000));
    return {
      fromId: fromRun.run_id,
      toId: lastRun.run_id,
      windowRuns: wRuns,
      spanDays,
      historySpanDays,
      requestedDays: days,
    };
  }

  function loadHistoryData() {
    if (state.history) return Promise.resolve(state.history);
    if (state.historyPromise) return state.historyPromise;
    state.historyPromise = fetch("data/history.json", { cache: "no-store" })
      .then((resp) => {
        if (!resp.ok) throw new Error(`History HTTP ${resp.status}`);
        return resp.json();
      })
      .then((json) => {
        state.history = json;
        const runs = json.runs || [];
        if (state.changesRange === "custom") {
          if (!json.snapshots[state.changesFrom] || !json.snapshots[state.changesTo]) {
            state.changesRange = "7";
            state.changesFrom = null;
            state.changesTo = null;
          }
        }
        const win = resolveChangesWindow(runs, state.changesRange);
        state.changesFrom = win.fromId;
        state.changesTo = win.toId;
        return json;
      })
      .catch((err) => {
        state.historyPromise = null;
        throw err;
      });
    return state.historyPromise;
  }

  function ensureHistoryAndRender() {
    const countEl = $("#changes-result-count");
    if (!state.history && countEl) {
      countEl.textContent = "Loading longitudinal run history…";
    }
    loadHistoryData()
      .then(() => {
        renderChangesView();
      })
      .catch((err) => {
        if (countEl) countEl.textContent = `Could not load change history: ${err.message}`;
      });
  }

  function lookupEntityName(payerId, orgId) {
    if (payerId && state.data && state.data.payers) {
      const p = state.data.payers.find((x) => x.payer_id === payerId);
      if (p) return { name: p.display_name, sub: p.segment || p.parent_org || "", payer: p, org: null };
    }
    if (orgId && state.data && state.data.payer_universe) {
      const o = state.data.payer_universe.find((x) => x.id === orgId);
      if (o) return { name: o.name, sub: (o.progs || []).join(" · "), payer: null, org: o };
    }
    const id = payerId || orgId || "Unknown";
    return { name: id, sub: "", payer: null, org: null };
  }

  function computeClientRunDiff(fromId, toId) {
    const hist = state.history;
    if (!hist || !hist.snapshots || !hist.snapshots[fromId] || !hist.snapshots[toId]) {
      return null;
    }
    const snapA = hist.snapshots[fromId];
    const snapB = hist.snapshots[toId];
    const runMetaA = (hist.runs || []).find((r) => r.run_id === fromId) || {};
    const runMetaB = (hist.runs || []).find((r) => r.run_id === toId) || {};
    const payersA = snapA.payers || {};
    const payersB = snapB.payers || {};
    const dimsA = new Set(snapA.tracked_dimensions || ["plannet"]);
    const dimsB = new Set(snapB.tracked_dimensions || ["plannet"]);
    const sharedDims = new Set([...dimsA].filter((d) => dimsB.has(d)));
    const flappingMap = hist.flapping_payers || {};

    const idsA = Object.keys(payersA);
    const idsB = Object.keys(payersB);
    const setA = new Set(idsA);
    const setB = new Set(idsB);
    const commonIds = idsB.filter((id) => setA.has(id)).sort();
    const addedIds = idsB.filter((id) => !setA.has(id)).sort();
    const removedIds = idsA.filter((id) => !setB.has(id)).sort();

    const events = [];
    const scoreDeltas = [];

    commonIds.forEach((pid) => {
      const a = payersA[pid];
      const b = payersB[pid];
      const flap = flappingMap[pid] || null;
      const isFlap = Boolean(flap);

      if (sharedDims.has("epa") && a.epa !== b.epa) {
        const ra = EPA_ORDER[a.epa] || 0;
        const rb = EPA_ORDER[b.epa] || 0;
        events.push({
          payer_id: pid,
          category: "compliance",
          kind: "epa_tier",
          signalLabel: rb > ra ? "ePA Docs ↑" : "ePA Docs ↓",
          direction: rb > ra ? "up" : rb < ra ? "down" : "neutral",
          beforeText: EPA_NAMES[a.epa] || a.epa || "—",
          afterText: EPA_NAMES[b.epa] || b.epa || "—",
          evidence: "Public CMS-0057-F portal disclosure tier updated.",
          flapping: false,
        });
      }

      if (sharedDims.has("score")) {
        if (a.smart != null && b.smart != null && Boolean(a.smart) !== Boolean(b.smart)) {
          events.push({
            payer_id: pid,
            category: "compliance",
            kind: "smart_config",
            signalLabel: b.smart ? "SMART-on-FHIR ↑" : "SMART-on-FHIR ↓",
            direction: b.smart ? "up" : "down",
            beforeText: a.smart ? "Valid" : "None",
            afterText: b.smart ? "Valid" : "None",
            evidence: "/.well-known/smart-configuration live discovery probe.",
            flapping: false,
          });
        }
        if (a.ehr != null && b.ehr != null && Boolean(a.ehr) !== Boolean(b.ehr)) {
          events.push({
            payer_id: pid,
            category: "compliance",
            kind: "live_ehr",
            signalLabel: b.ehr ? "Live EHR Signal ↑" : "Live EHR Signal ↓",
            direction: b.ehr ? "up" : "down",
            beforeText: a.ehr ? "Active" : "None",
            afterText: b.ehr ? "Active" : "None",
            evidence: "Verified direct EHR / Da Vinci ePA rollout disclosure.",
            flapping: false,
          });
        }
      }

      if (sharedDims.has("hubs")) {
        [
          ["av_pa", "Availity PA Hub"],
          ["ox_pa", "OnyxOS / Safhir ePA"],
        ].forEach(([k, hubLbl]) => {
          if (Boolean(a[k]) !== Boolean(b[k])) {
            const added = Boolean(b[k]);
            events.push({
              payer_id: pid,
              category: "compliance",
              subCategory: "hubs",
              kind: k,
              signalLabel: added ? `${hubLbl} +` : `${hubLbl} −`,
              direction: added ? "up" : "down",
              beforeText: added ? "Not listed" : "Listed",
              afterText: added ? "Listed" : "Removed",
              evidence: `Live ${hubLbl} CMS-0057-F roster scrape.`,
              flapping: false,
            });
          }
        });
      }

      if (sharedDims.has("score") && a.score != null && b.score != null) {
        const delta = Number(b.score) - Number(a.score);
        scoreDeltas.push(delta);
        if (delta !== 0) {
          events.push({
            payer_id: pid,
            category: "score",
            kind: "readiness_score",
            signalLabel: delta > 0 ? "Score ↑" : "Score ↓",
            direction: delta > 0 ? "up" : "down",
            beforeText: `${a.score}/100`,
            afterText: `${b.score}/100`,
            deltaText: `${delta > 0 ? "+" : ""}${delta}`,
            evidence: `Open Lantern 100-pt readiness scorecard (${a.checks || "—"} → ${b.checks || "—"}).`,
            flapping: isFlap,
            flips: flap ? flap.flips : 0,
          });
        }
      }

      if (sharedDims.has("plannet")) {
        const pa = a.posture || "A0";
        const pb = b.posture || "A0";
        if (pa !== pb) {
          const isUp = (POSTURE_ORDER[pb] || 0) > (POSTURE_ORDER[pa] || 0);
          const httpPart =
            a.http !== b.http ? `HTTP ${a.http ?? "none"} → ${b.http ?? "none"}` : `HTTP ${b.http ?? "none"}`;
          const resPart = `${a.res ?? 0} → ${b.res ?? 0}/8 Plan-Net resources`;
          const flapNote = isFlap ? ` · ${flap.flips} posture flips in recent runs` : "";
          events.push({
            payer_id: pid,
            category: "endpoint",
            kind: "posture",
            signalLabel: isFlap ? "Flapping ~" : isUp ? "Plan-Net ↑" : "Plan-Net ↓",
            direction: isUp ? "up" : "down",
            beforeText: POSTURE_NAMES[pa] || pa,
            afterText: POSTURE_NAMES[pb] || pb,
            evidence: `${httpPart} · ${resPart}${flapNote}`,
            flapping: isFlap,
            flips: flap ? flap.flips : 0,
          });
        } else if (Number(a.res || 0) !== Number(b.res || 0)) {
          const isUp = Number(b.res || 0) > Number(a.res || 0);
          events.push({
            payer_id: pid,
            category: "endpoint",
            kind: "plannet_resources",
            signalLabel: isUp ? "Resources ↑" : "Resources ↓",
            direction: isUp ? "up" : "down",
            beforeText: `${a.res || 0}/8 res`,
            afterText: `${b.res || 0}/8 res`,
            evidence: `FHIR Plan-Net CapabilityStatement declared resource count changed.`,
            flapping: isFlap,
            flips: flap ? flap.flips : 0,
          });
        }
      }

      if (sharedDims.has("portal_hash") && a.portal_sha && b.portal_sha && a.portal_sha !== b.portal_sha) {
        const cats = (b.portal_cats || []).join(", ");
        events.push({
          payer_id: pid,
          category: "portal",
          kind: "portal_sha",
          signalLabel: "Portal Diff",
          direction: "neutral",
          beforeText: String(a.portal_sha).slice(0, 8),
          afterText: String(b.portal_sha).slice(0, 8),
          evidence: cats
            ? `Developer portal text SHA-256 changed · keywords: ${cats}`
            : "Developer portal visible text SHA-256 hash changed.",
          flapping: false,
        });
      }
    });

    // Universe-wide hub roster adds/removes for non-deep-audited orgs
    if (sharedDims.has("hubs") && snapA.hub_rosters && snapB.hub_rosters) {
      [
        ["availity_pa", "Availity PA Hub"],
        ["onyx_epa", "OnyxOS / Safhir ePA"],
      ].forEach(([hubKey, hubLbl]) => {
        const hA = new Set(snapA.hub_rosters[hubKey] || []);
        const hB = new Set(snapB.hub_rosters[hubKey] || []);
        [...hB].filter((oid) => !hA.has(oid) && !payersB[oid]).sort().forEach((oid) => {
          events.push({
            org_id: oid,
            category: "compliance",
            subCategory: "hubs",
            kind: hubKey,
            signalLabel: `${hubLbl} +`,
            direction: "up",
            beforeText: "Not listed",
            afterText: "Listed",
            evidence: `Added to live ${hubLbl} CMS-0057-F roster (477-org universe).`,
            flapping: false,
          });
        });
        [...hA].filter((oid) => !hB.has(oid) && !payersA[oid]).sort().forEach((oid) => {
          events.push({
            org_id: oid,
            category: "compliance",
            subCategory: "hubs",
            kind: hubKey,
            signalLabel: `${hubLbl} −`,
            direction: "down",
            beforeText: "Listed",
            afterText: "Removed",
            evidence: `Removed from live ${hubLbl} CMS-0057-F roster (477-org universe).`,
            flapping: false,
          });
        });
      });
    }

    // Cohort added/removed events (kept in dedicated cohort category)
    addedIds.forEach((pid) => {
      const b = payersB[pid];
      events.push({
        payer_id: pid,
        category: "cohort",
        kind: "cohort_added",
        signalLabel: "Added to Cohort",
        direction: "neutral",
        beforeText: "Not tracked",
        afterText: POSTURE_NAMES[b.posture] || b.posture || "Tracked",
        evidence: "Newly added to Open Lantern deep-audited cohort (excluded from same-cohort deltas).",
        flapping: false,
      });
    });
    removedIds.forEach((pid) => {
      events.push({
        payer_id: pid,
        category: "cohort",
        kind: "cohort_removed",
        signalLabel: "Removed",
        direction: "neutral",
        beforeText: "Tracked",
        afterText: "Not in run",
        evidence: "Removed from tracked cohort in comparison run.",
        flapping: false,
      });
    });

    // Sort: compliance/hubs first, then non-flapping endpoints, scores, portals, flapping, cohort
    const catRank = (e) => {
      if (e.category === "compliance") return 0;
      if (e.category === "score" && !e.flapping) return 1;
      if (e.category === "endpoint" && !e.flapping) return 2;
      if (e.category === "portal") return 3;
      if (e.flapping) return 4;
      return 5;
    };
    events.sort((x, y) => {
      const d = catRank(x) - catRank(y);
      if (d !== 0) return d;
      return String(x.payer_id || x.org_id || "").localeCompare(String(y.payer_id || y.org_id || ""));
    });

    const meanScoreDelta = scoreDeltas.length
      ? Number((scoreDeltas.reduce((acc, v) => acc + v, 0) / scoreDeltas.length).toFixed(2))
      : null;

    return {
      fromId,
      toId,
      runMetaA,
      runMetaB,
      sharedDims: [...sharedDims],
      commonCount: commonIds.length,
      addedCount: addedIds.length,
      removedCount: removedIds.length,
      meanScoreDelta,
      events,
    };
  }

  function renderChangesView() {
    const hist = state.history;
    if (!hist || !hist.runs || !hist.runs.length) return;
    const runs = hist.runs;

    // 1. Resolve selected range window (7, 14, 21, 28, all, or custom inspect)
    const win = resolveChangesWindow(runs, state.changesRange);
    state.changesFrom = win.fromId;
    state.changesTo = win.toId;

    $$("#changes-range-toggle .seg-btn").forEach((btn) => {
      const isMatch = btn.dataset.changesRange === state.changesRange;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-pressed", String(isMatch));
    });

    const captionEl = $("#changes-range-caption");
    if (captionEl && win.fromId && win.toId) {
      const sameYear = win.fromId.slice(0, 4) === win.toId.slice(0, 4);
      const fromLbl = fmtShortRunDate(win.fromId, !sameYear);
      const toLbl = fmtShortRunDate(win.toId, true);
      const runCountTxt = `${win.windowRuns.length} run${win.windowRuns.length === 1 ? "" : "s"}`;
      const customTag = state.changesRange === "custom" ? "Custom · " : "";
      captionEl.textContent = `${customTag}${fromLbl} → ${toLbl} · ${runCountTxt}`;
    }

    // Sync Watchlist checkbox & label
    const wlChk = $("#changes-watchlist-only");
    if (wlChk) wlChk.checked = state.changesScope === "watchlist";
    const wlLabel = $("#changes-watchlist-label");
    if (wlLabel) {
      wlLabel.textContent = state.payerMix.length ? `Watchlist only (${state.payerMix.length})` : "Watchlist only";
    }

    const diff = computeClientRunDiff(state.changesFrom, state.changesTo);
    if (!diff) return;

    // Apply Watchlist scope first for summary, KPIs & feed
    const wlSet = new Set(state.payerMix);
    const scopedEvents =
      state.changesScope === "watchlist"
        ? diff.events.filter((e) => e.payer_id && wlSet.has(e.payer_id))
        : diff.events;

    const sameCohortEvents = scopedEvents.filter((e) => e.category !== "cohort");
    const complianceMoves = sameCohortEvents.filter((e) => e.category === "compliance" && e.subCategory !== "hubs");
    const hubMoves = sameCohortEvents.filter((e) => e.subCategory === "hubs");
    const scoreMoves = sameCohortEvents.filter((e) => e.category === "score");
    const readinessEvents = sameCohortEvents.filter((e) => e.category === "compliance" || e.category === "score");
    const endpointEvents = sameCohortEvents.filter((e) => e.category === "endpoint");
    const endpointUp = endpointEvents.filter((e) => e.direction === "up" && !e.flapping);
    const endpointDown = endpointEvents.filter((e) => e.direction === "down" && !e.flapping);
    const flappingEvents = sameCohortEvents.filter((e) => e.flapping);
    const portalEvents = sameCohortEvents.filter((e) => e.category === "portal");
    const cohortEvents = scopedEvents.filter((e) => e.category === "cohort");

    // 2. Plain-English Summary Sentence
    const summaryEl = $("#changes-summary");
    if (summaryEl) {
      const stableEndpoints = endpointUp.length + endpointDown.length;
      const stableReadiness = complianceMoves.length + hubMoves.length + scoreMoves.filter((e) => !e.flapping).length;
      const scopeNoun =
        state.changesScope === "watchlist"
          ? `${state.payerMix.length} watchlisted payer${state.payerMix.length === 1 ? "" : "s"}`
          : `${diff.commonCount} common payer${diff.commonCount === 1 ? "" : "s"}`;
      const parts = [];
      if (stableReadiness > 0) {
        parts.push(`<strong>${stableReadiness} readiness update${stableReadiness === 1 ? "" : "s"}</strong>`);
      }
      if (endpointUp.length > 0) {
        parts.push(`<strong>${endpointUp.length} endpoint${endpointUp.length === 1 ? "" : "s"} improved</strong>`);
      }
      if (endpointDown.length > 0) {
        parts.push(`<strong>${endpointDown.length} endpoint${endpointDown.length === 1 ? "" : "s"} regressed</strong>`);
      }
      if (portalEvents.length > 0) {
        parts.push(`<strong>${portalEvents.length} portal text change${portalEvents.length === 1 ? "" : "s"}</strong>`);
      }
      const flapClause =
        flappingEvents.length > 0
          ? `${parts.length ? ", plus " : ""}<strong>${flappingEvents.length} unstable endpoint${flappingEvents.length === 1 ? "" : "s"}</strong> fluctuating between runs`
          : "";

      if (parts.length || flapClause) {
        const joined =
          parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0] || "";
        summaryEl.innerHTML = `${joined ? `${joined}${flapClause}` : flapClause.replace(/^, plus /, "")} across ${esc(scopeNoun)} (${esc(fmtShortRunDate(diff.fromId))} &rarr; ${esc(fmtShortRunDate(diff.toId))}).`;
      } else {
        summaryEl.innerHTML = `<strong>No changes detected</strong> across ${esc(scopeNoun)} between ${esc(fmtShortRunDate(diff.fromId))} and ${esc(fmtShortRunDate(diff.toId))}.`;
      }
    }

    // 3. Render 4 Focused KPI Cards
    const kpiStrip = $("#changes-kpi-strip");
    if (kpiStrip) {
      const hasFullDims = diff.sharedDims.includes("score");
      const latestMeanScore =
        diff.runMetaB && diff.runMetaB.aggregates && diff.runMetaB.aggregates.mean_score != null
          ? diff.runMetaB.aggregates.mean_score
          : null;

      const readinessTotal = complianceMoves.length + hubMoves.length + scoreMoves.filter((e) => !e.flapping).length;
      const readinessTone = readinessTotal > 0 ? "tone-ok" : "";
      const readinessMuted = readinessTotal === 0 ? "is-muted" : "";
      const readinessSub = hasFullDims
        ? `${complianceMoves.length} ePA/SMART · ${hubMoves.length} hub · ${scoreMoves.length} score`
        : "Tracked once two full runs exist";

      const epTone =
        endpointDown.length > 0 ? "tone-alert" : endpointUp.length > 0 ? "tone-ok" : "";
      const epMuted = endpointUp.length === 0 && endpointDown.length === 0 ? "is-muted" : "";

      const scoreVal = hasFullDims
        ? `${diff.meanScoreDelta > 0 ? "+" : ""}${diff.meanScoreDelta ?? 0} pts`
        : latestMeanScore != null
          ? `${latestMeanScore}`
          : "—";
      const scoreTone = hasFullDims
        ? diff.meanScoreDelta > 0
          ? "tone-ok"
          : diff.meanScoreDelta < 0
            ? "tone-alert"
            : ""
        : "";
      const scoreMuted = hasFullDims && (diff.meanScoreDelta ?? 0) === 0 ? "is-muted" : "";
      const scoreLabel = hasFullDims ? "Net Readiness Score" : "Avg. Readiness Score";
      const scoreSub = hasFullDims
        ? `${scoreMoves.filter((e) => e.direction === "up").length} up · ${scoreMoves.filter((e) => e.direction === "down").length} down (${diff.commonCount} common)`
        : "Out of 100 · score diffs start with 2 full runs";

      const flapTone = flappingEvents.length > 0 ? "tone-warn" : "";
      const flapMuted = flappingEvents.length === 0 ? "is-muted" : "";

      kpiStrip.innerHTML = `
        <div class="changes-kpi-card ${readinessTone} ${readinessMuted}">
          <div class="changes-kpi-label">Readiness Moves</div>
          <div class="changes-kpi-value ${readinessTone}">${readinessTotal}</div>
          <div class="changes-kpi-sub">${esc(readinessSub)}</div>
        </div>
        <div class="changes-kpi-card ${epTone} ${epMuted}">
          <div class="changes-kpi-label">Stable Endpoints</div>
          <div class="changes-kpi-value ${epTone}">${endpointUp.length} &uarr; &middot; ${endpointDown.length} &darr;</div>
          <div class="changes-kpi-sub">Plan-Net posture moves across ${diff.commonCount} payers</div>
        </div>
        <div class="changes-kpi-card ${scoreTone} ${scoreMuted}">
          <div class="changes-kpi-label">${esc(scoreLabel)}</div>
          <div class="changes-kpi-value ${scoreTone}">${esc(scoreVal)}</div>
          <div class="changes-kpi-sub">${esc(scoreSub)}</div>
        </div>
        <div class="changes-kpi-card ${flapTone} ${flapMuted}">
          <div class="changes-kpi-label">Unstable Endpoints</div>
          <div class="changes-kpi-value ${flapTone}">${flappingEvents.length}</div>
          <div class="changes-kpi-sub">Flipped &ge;2&times; recently (WAF or transient outage)</div>
        </div>
      `;
    }

    // 4. Quiet Context Notes (history length, cohort growth, partial baseline)
    const banner = $("#changes-context-banner");
    if (banner) {
      const notes = [];
      if (win.requestedDays && win.historySpanDays < win.requestedDays) {
        notes.push(
          `Showing all <strong>${runs.length} recorded runs</strong> (${win.historySpanDays} day${win.historySpanDays === 1 ? "" : "s"} of history so far — shorter than the ${win.requestedDays}-day window).`
        );
      }
      if (diff.addedCount > 0 || diff.removedCount > 0) {
        notes.push(
          `<strong>Cohort expanded (${diff.addedCount > 0 ? `+${diff.addedCount}` : ""}${diff.addedCount && diff.removedCount ? ", " : ""}${diff.removedCount > 0 ? `-${diff.removedCount}` : ""}):</strong> headline counts compare the <strong>${diff.commonCount} common payers</strong> present in both runs; new additions are under <em>New payers</em>.`
        );
      }
      if (!diff.sharedDims.includes("score")) {
        const firstFull = runs.find((r) => (r.tracked_dimensions || []).includes("score"));
        notes.push(
          `<strong>Plan-Net baseline:</strong> ${esc(diff.fromId)} predates full-schema capture; score, ePA, hub, and portal diffs begin with two full runs (first full run: ${esc(firstFull ? firstFull.run_id : diff.toId)}).`
        );
      }
      if (notes.length) {
        banner.innerHTML = notes.map((n) => `<li>${n}</li>`).join("");
        banner.hidden = false;
      } else {
        banner.hidden = true;
      }
    }

    // 5. Update category filter chip counts
    const chipCounts = {
      ALL: sameCohortEvents.length,
      readiness: readinessEvents.length,
      endpoint: endpointEvents.length,
      portal: portalEvents.length,
      cohort: cohortEvents.length,
    };
    const chipLabels = {
      ALL: "All",
      readiness: "Readiness",
      endpoint: "Endpoints",
      portal: "Portals",
      cohort: "New payers",
    };
    $$("#changes-cat-filters .seg-btn").forEach((btn) => {
      const k = btn.dataset.changeCat;
      if (k && chipLabels[k]) {
        const cnt = chipCounts[k] || 0;
        btn.textContent = cnt > 0 || k === "ALL" ? `${chipLabels[k]} (${cnt})` : chipLabels[k];
      }
    });

    // 6. Filter change rows for table
    const feedHeading = $("#changes-feed-heading");
    if (feedHeading) {
      feedHeading.textContent = `Every change (${fmtShortRunDate(diff.fromId)} → ${fmtShortRunDate(diff.toId)})`;
    }

    const q = (state.changesSearch || "").trim().toLowerCase();
    let filtered = state.changesCat === "cohort" ? cohortEvents : sameCohortEvents;
    if (state.changesCat === "readiness") {
      filtered = readinessEvents;
    } else if (state.changesCat === "endpoint") {
      filtered = endpointEvents;
    } else if (state.changesCat === "portal") {
      filtered = portalEvents;
    }

    if (state.changesHideFlapping) {
      filtered = filtered.filter((e) => !e.flapping);
    }

    if (q) {
      filtered = filtered.filter((e) => {
        const ent = lookupEntityName(e.payer_id, e.org_id);
        const hay = `${ent.name} ${ent.sub} ${e.payer_id || ""} ${e.signalLabel} ${e.beforeText} ${e.afterText} ${e.evidence}`.toLowerCase();
        return hay.includes(q);
      });
    }

    const resultCountEl = $("#changes-result-count");
    if (resultCountEl) {
      const scopeTxt = state.changesScope === "watchlist" ? " in Watchlist" : "";
      resultCountEl.textContent = `Showing ${filtered.length} change${filtered.length === 1 ? "" : "s"}${scopeTxt}`;
    }

    // 7. Render Table or Intentional Empty State
    const tbody = $("#changes-tbody");
    const tableWrap = $("#changes-table-wrap");
    const emptyEl = $("#changes-empty-state");

    if (!filtered.length) {
      if (tableWrap) tableWrap.hidden = true;
      if (emptyEl) {
        const isWlEmpty = state.changesScope === "watchlist" && state.payerMix.length === 0;
        const hasActiveFilters =
          state.changesCat !== "ALL" || Boolean(q) || state.changesHideFlapping || state.changesScope === "watchlist";
        const title = isWlEmpty
          ? "Your Watchlist is empty"
          : diff.fromId === diff.toId
            ? "Only one run in this window"
            : "No changes match these filters";
        const sub = isWlEmpty
          ? "Pin your local payers (+ Track) from Market Lookup or All 100 Payers to monitor their changes here."
          : `Nothing changed for this view between ${fmtShortRunDate(diff.fromId)} and ${fmtShortRunDate(diff.toId)}.`;
        emptyEl.innerHTML = `
          <h3 class="changes-empty-title">${esc(title)}</h3>
          <p class="changes-empty-sub">${esc(sub)}</p>
          <div class="changes-empty-actions">
            ${
              isWlEmpty
                ? `<button type="button" class="btn btn-primary btn-sm" id="btn-chg-switch-all">Show all payers</button>`
                : `${state.changesRange !== "all" ? `<button type="button" class="btn btn-outline btn-sm" id="btn-chg-widen-range">View all time</button>` : ""}
                   ${hasActiveFilters ? `<button type="button" class="btn btn-ghost btn-sm" id="btn-chg-reset-filters">Reset filters</button>` : ""}`
            }
          </div>
        `;
        emptyEl.hidden = false;
        const swAll = $("#btn-chg-switch-all");
        if (swAll) {
          swAll.addEventListener("click", () => {
            state.changesScope = "all";
            if ($("#changes-watchlist-only")) $("#changes-watchlist-only").checked = false;
            renderChangesView();
          });
        }
        const widenBtn = $("#btn-chg-widen-range");
        if (widenBtn) {
          widenBtn.addEventListener("click", () => {
            state.changesRange = "all";
            state.changesFrom = null;
            state.changesTo = null;
            renderChangesView();
          });
        }
        const resetBtn = $("#btn-chg-reset-filters");
        if (resetBtn) {
          resetBtn.addEventListener("click", () => {
            state.changesCat = "ALL";
            state.changesSearch = "";
            state.changesHideFlapping = false;
            state.changesScope = "all";
            $$("#changes-cat-filters .seg-btn").forEach((b) =>
              b.classList.toggle("active", b.dataset.changeCat === "ALL")
            );
            if ($("#changes-search")) $("#changes-search").value = "";
            if ($("#changes-hide-flapping")) $("#changes-hide-flapping").checked = false;
            if ($("#changes-watchlist-only")) $("#changes-watchlist-only").checked = false;
            renderChangesView();
          });
        }
      }
    } else {
      if (emptyEl) emptyEl.hidden = true;
      if (tableWrap) tableWrap.hidden = false;
      if (tbody) {
        tbody.innerHTML = filtered
          .map((ev) => {
            const ent = lookupEntityName(ev.payer_id, ev.org_id);
            const sigClass = ev.flapping
              ? "sig-flapping"
              : ev.direction === "up"
                ? "sig-up"
                : ev.direction === "down"
                  ? "sig-down"
                  : "sig-info";
            const afterClass = ev.flapping
              ? "is-warn"
              : ev.direction === "up"
                ? "is-up"
                : ev.direction === "down"
                  ? "is-down"
                  : "";
            const deltaChip = ev.deltaText
              ? `<span class="chg-delta-chip ${ev.direction === "up" ? "is-up" : "is-down"}">${esc(ev.deltaText)}</span>`
              : "";
            const clickable = ent.payer || ent.org ? "clickable" : "";
            const rowCls = [clickable, ev.flapping ? "chg-row-flapping" : ""].filter(Boolean).join(" ");
            return `
              <tr class="${rowCls}" data-chg-payer="${esc(ev.payer_id || "")}" data-chg-org="${esc(ev.org_id || "")}">
                <td>
                  <div class="payer-name-cell">
                    <strong>${esc(ent.name)}</strong>
                    ${ent.sub ? `<div class="payer-seg-sub">${esc(ent.sub)}</div>` : ""}
                  </div>
                </td>
                <td><span class="chg-signal-pill ${sigClass}">${esc(ev.signalLabel)}</span></td>
                <td>
                  <span class="chg-transition">
                    <span class="chg-val-before">${esc(ev.beforeText)}</span>
                    <span class="chg-val-arrow" aria-hidden="true">&rarr;</span>
                    <span class="chg-val-after ${afterClass}">${esc(ev.afterText)}</span>
                    ${deltaChip}
                  </span>
                </td>
                <td class="chg-evidence-cell">${esc(ev.evidence)}</td>
              </tr>
            `;
          })
          .join("");

        tbody.querySelectorAll("tr.clickable").forEach((tr) => {
          tr.addEventListener("click", () => {
            const pid = tr.dataset.chgPayer;
            const oid = tr.dataset.chgOrg;
            const ent = lookupEntityName(pid, oid);
            if (ent.payer) openPayerDrawer(ent.payer);
            else if (ent.org) openUniverseReportCardDrawer(ent.org);
          });
        });
      }
    }

    // 8. Render Macro Trend Chart & Run Archive
    renderChangesTrendChart(win);
    renderChangesArchive();
  }

  function renderChangesTrendChart(winOverride) {
    const hist = state.history;
    const wrap = $("#changes-svg-chart");
    const legendEl = $("#changes-chart-legend");
    const titleEl = $("#changes-chart-title");
    const subEl = $("#changes-chart-subtitle");
    if (!hist || !hist.runs || !hist.runs.length || !wrap) return;

    const win = winOverride || resolveChangesWindow(hist.runs, state.changesRange);
    const runs = state.changesRange === "all" || state.changesRange === "custom" ? hist.runs : win.windowRuns;
    const mode = state.changesTrendMode || "plannet";

    let series = [];
    if (mode === "plannet") {
      if (titleEl) titleEl.textContent = "Open directory endpoints over time";
      if (subEl) subEl.textContent = "Open Plan-Net (A3 + A2) and metadata-only (A1) endpoints per run. Click any point to inspect that run.";
      series = [
        {
          id: "open",
          label: "Open Plan-Net (A3 + A2)",
          color: "var(--chart-primary)",
          getVal: (r) => (r.aggregates && r.aggregates.open_plannet) ?? 0,
        },
        {
          id: "a1",
          label: "Metadata Only (A1)",
          color: "var(--lantern)",
          getVal: (r) => (r.aggregates && r.aggregates.posture && r.aggregates.posture.A1) ?? 0,
        },
      ];
    } else if (mode === "readiness") {
      if (titleEl) titleEl.textContent = "ePA disclosures, hub signals & readiness score";
      if (subEl) subEl.textContent = "Full-schema metrics captured on v2 runs. Hover any point for details.";
      series = [
        {
          id: "hub_ehr",
          label: "Hub / EHR / Early Adopter",
          color: "var(--chart-primary)",
          getVal: (r) => (r.aggregates && r.aggregates.hub_ehr_signal != null ? r.aggregates.hub_ehr_signal : null),
        },
        {
          id: "mean_score",
          label: "Mean Score (0–100)",
          color: "var(--lantern)",
          getVal: (r) => (r.aggregates && r.aggregates.mean_score != null ? r.aggregates.mean_score : null),
        },
        {
          id: "docs",
          label: "Public Docs + Preview",
          color: "var(--ok-ink)",
          getVal: (r) =>
            r.aggregates && r.aggregates.fhir_docs != null
              ? (r.aggregates.fhir_docs || 0) + (r.aggregates.preview_docs || 0)
              : null,
        },
      ];
    } else {
      if (titleEl) titleEl.textContent = "Intermediary hub PA rosters & SMA probes";
      if (subEl) subEl.textContent = "Live-scraped Availity PA Hub & OnyxOS/Safhir rosters plus SMA FHIR checks.";
      series = [
        {
          id: "onyx",
          label: "OnyxOS / Safhir ePA",
          color: "var(--chart-primary)",
          getVal: (r) => (r.aggregates && r.aggregates.onyx_epa != null ? r.aggregates.onyx_epa : null),
        },
        {
          id: "availity",
          label: "Availity PA Hub",
          color: "var(--lantern)",
          getVal: (r) => (r.aggregates && r.aggregates.availity_pa != null ? r.aggregates.availity_pa : null),
        },
        {
          id: "sma",
          label: "SMA Valid FHIR",
          color: "var(--ok-ink)",
          getVal: (r) => (r.aggregates && r.aggregates.sma_valid_fhir != null ? r.aggregates.sma_valid_fhir : null),
        },
      ];
    }

    if (legendEl) {
      legendEl.innerHTML = series
        .map(
          (s) =>
            `<span class="legend-item"><span class="legend-swatch" style="background:${s.color}"></span> ${esc(s.label)}</span>`
        )
        .join("");
    }

    const W = 820;
    const H = 224;
    const padL = 42;
    const padR = 32;
    const padT = 28;
    const padB = 34;
    const plotW = W - padL - padR;
    const plotH = H - padT - padB;

    const allVals = [];
    series.forEach((s) =>
      runs.forEach((r) => {
        const v = s.getVal(r);
        if (v != null) allVals.push(v);
      })
    );
    const maxVal = Math.max(10, Math.ceil((Math.max(0, ...allVals) * 1.22) / 5) * 5);

    const xFor = (i) => (runs.length <= 1 ? padL + plotW / 2 : padL + (i / (runs.length - 1)) * plotW);
    const yFor = (v) => padT + plotH - (v / maxVal) * plotH;

    // Horizontal grid lines
    const yTicks = [0, Math.round(maxVal / 2), maxVal];
    const gridSvg = yTicks
      .map((tv) => {
        const y = yFor(tv);
        return `
          <line x1="${padL}" y1="${y}" x2="${W - padR}" y2="${y}" stroke="var(--chart-grid)" stroke-width="1" />
          <text x="${padL - 8}" y="${y + 4}" text-anchor="end" fill="var(--ink-tertiary)" font-family="var(--font-mono)" font-size="11">${tv}</text>
        `;
      })
      .join("");

    // Methodology / cohort expansion annotations
    const noteSvg = runs
      .map((r, i) => {
        if (!r.methodology_note) return "";
        const x = xFor(i);
        return `
          <line x1="${x}" y1="${padT - 8}" x2="${x}" y2="${H - padB}" stroke="var(--border-strong)" stroke-width="1.2" stroke-dasharray="4 3" />
          <text x="${x + 5}" y="${padT - 10}" fill="var(--ink-secondary)" font-family="var(--font-sans)" font-size="10.5" font-weight="600">Cohort &rarr; ${(r.aggregates && r.aggregates.deep_payers) || ""}</text>
        `;
      })
      .join("");

    // Highlight custom compare band only when inspecting a custom slice inside all runs
    let bandSvg = "";
    if (state.changesRange === "custom") {
      const idxFrom = runs.findIndex((r) => r.run_id === state.changesFrom);
      const idxTo = runs.findIndex((r) => r.run_id === state.changesTo);
      if (idxFrom >= 0 && idxTo >= 0 && idxFrom !== idxTo) {
        const bx1 = Math.min(xFor(idxFrom), xFor(idxTo));
        const bx2 = Math.max(xFor(idxFrom), xFor(idxTo));
        bandSvg = `<rect x="${bx1}" y="${padT}" width="${Math.max(2, bx2 - bx1)}" height="${plotH}" fill="var(--accent-soft)" opacity="0.55" />`;
      }
    }

    const showDirectLabels = runs.length <= 8;

    // Series area (primary), polylines & clickable dots
    const seriesSvg = series
      .map((s, sIdx) => {
        const pts = runs
          .map((r, i) => ({ r, i, v: s.getVal(r) }))
          .filter((pt) => pt.v != null);
        if (!pts.length) return "";
        const pathD =
          pts.length >= 2
            ? pts.map((pt, k) => `${k === 0 ? "M" : "L"}${xFor(pt.i).toFixed(1)},${yFor(pt.v).toFixed(1)}`).join(" ")
            : "";
        let areaSvg = "";
        if (sIdx === 0 && pts.length >= 2) {
          const firstX = xFor(pts[0].i).toFixed(1);
          const lastX = xFor(pts[pts.length - 1].i).toFixed(1);
          const baseY = (padT + plotH).toFixed(1);
          areaSvg = `<path d="${pathD} L${lastX},${baseY} L${firstX},${baseY} Z" fill="url(#chg-area-grad)" />`;
        }
        const dots = pts
          .map((pt, ptIdx) => {
            const cx = xFor(pt.i).toFixed(1);
            const cy = yFor(pt.v).toFixed(1);
            const isEnd = ptIdx === pts.length - 1;
            const tipTitle = `${fmtShortRunDate(pt.r.run_id, true)} · ${s.label}`;
            const tipBody = `Value: ${pt.v} · Cohort: ${(pt.r.aggregates && pt.r.aggregates.deep_payers) || 0} payers (click to inspect run)`;
            const labelSvg =
              showDirectLabels || isEnd
                ? `<text x="${cx}" y="${(Number(cy) - 9).toFixed(1)}" text-anchor="middle" fill="${s.color}" font-family="var(--font-mono)" font-size="10.5" font-weight="600">${pt.v}</text>`
                : "";
            return `
              <circle cx="${cx}" cy="${cy}" r="${isEnd ? 5 : 3.8}" fill="${s.color}" stroke="var(--surface)" stroke-width="2"
                class="trend-point-hit" tabindex="0" data-run-click="${esc(pt.r.run_id)}"
                data-tip-title="${esc(tipTitle)}" data-tip-body="${esc(tipBody)}" />
              ${labelSvg}
            `;
          })
          .join("");
        return `
          ${areaSvg}
          ${pathD ? `<path d="${pathD}" fill="none" stroke="${s.color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />` : ""}
          ${dots}
        `;
      })
      .join("");

    // X-axis run labels (avoid crowding if many runs)
    const step = runs.length > 10 ? Math.ceil(runs.length / 8) : 1;
    const xLabelsSvg = runs
      .map((r, i) => {
        if (i !== 0 && i !== runs.length - 1 && i % step !== 0) return "";
        const x = xFor(i);
        const isSel = r.run_id === state.changesFrom || r.run_id === state.changesTo;
        return `
          <text x="${x}" y="${H - 10}" text-anchor="middle" fill="${isSel ? "var(--ink)" : "var(--ink-tertiary)"}"
            font-family="var(--font-mono)" font-size="11" font-weight="${isSel ? "600" : "400"}">${esc(fmtShortRunDate(r.run_id))}</text>
        `;
      })
      .join("");

    wrap.innerHTML = `
      <svg viewBox="0 0 ${W} ${H}" width="100%" role="img" aria-label="Longitudinal telemetry trend chart">
        <defs>
          <linearGradient id="chg-area-grad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--chart-primary)" stop-opacity="0.14" />
            <stop offset="100%" stop-color="var(--chart-primary)" stop-opacity="0.01" />
          </linearGradient>
        </defs>
        ${bandSvg}
        ${gridSvg}
        ${noteSvg}
        ${seriesSvg}
        ${xLabelsSvg}
      </svg>
    `;

    bindSvgTooltips(wrap);
    wrap.querySelectorAll("[data-run-click]").forEach((el) => {
      el.addEventListener("click", () => {
        const clickedId = el.dataset.runClick;
        const allRuns = hist.runs;
        const idx = allRuns.findIndex((r) => r.run_id === clickedId);
        if (idx > 0) {
          state.changesRange = "custom";
          state.changesFrom = allRuns[idx - 1].run_id;
          state.changesTo = clickedId;
          renderChangesView();
        }
      });
    });
  }

  function renderChangesArchive() {
    const hist = state.history;
    const tbody = $("#changes-archive-tbody");
    const titleEl = $("#changes-archive-title");
    if (!hist || !hist.runs || !tbody) return;
    const runs = hist.runs;
    if (titleEl) {
      titleEl.textContent = `Run Archive & Downloadable History (${runs.length} recorded run${runs.length === 1 ? "" : "s"})`;
    }

    tbody.innerHTML = [...runs]
      .reverse()
      .map((r, revIdx) => {
        const origIdx = runs.length - 1 - revIdx;
        const agg = r.aggregates || {};
        const chg = r.changes_from_prev;
        const chgSummary = chg
          ? `${chg.total_events} total (${chg.high_signal} high-signal${chg.flapping ? `, ${chg.flapping} flapping` : ""})`
          : "Baseline run";
        const noteText =
          r.methodology_note ||
          (r.schema_version >= 2 ? "Full snapshot (Plan-Net, Score, ePA, Hubs, Portals)" : "Plan-Net probe backfill");
        const canInspect = origIdx > 0;
        const prevId = canInspect ? runs[origIdx - 1].run_id : "";
        return `
          <tr>
            <td><code>${esc(r.run_id)}</code></td>
            <td><code>${esc((r.snapshot_utc || "").replace("T", " ").replace("Z", ""))}</code></td>
            <td class="num">${fmtInt(agg.deep_payers)}</td>
            <td class="num">${fmtInt(agg.open_plannet)}</td>
            <td class="num">${esc(chgSummary)}</td>
            <td class="chg-evidence-cell">${esc(noteText)}</td>
            <td class="num">
              ${
                canInspect
                  ? `<button type="button" class="btn btn-outline btn-sm" data-inspect-from="${esc(prevId)}" data-inspect-to="${esc(r.run_id)}">Inspect</button>`
                  : `<span class="muted-caption">—</span>`
              }
            </td>
          </tr>
        `;
      })
      .join("");

    tbody.querySelectorAll("[data-inspect-to]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.changesRange = "custom";
        state.changesFrom = btn.dataset.inspectFrom;
        state.changesTo = btn.dataset.inspectTo;
        renderChangesView();
        const topRow = $("#changes-top-row");
        if (topRow) topRow.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    });
  }

  function exportChangesCsv() {
    if (!state.history) return;
    const diff = computeClientRunDiff(state.changesFrom, state.changesTo);
    if (!diff) return;
    const rows = [["from_run", "to_run", "payer_or_org_id", "name", "category", "signal", "direction", "before", "after", "flapping", "evidence"]];
    diff.events.forEach((ev) => {
      const ent = lookupEntityName(ev.payer_id, ev.org_id);
      rows.push([
        diff.fromId,
        diff.toId,
        ev.payer_id || ev.org_id || "",
        ent.name,
        ev.category,
        ev.signalLabel,
        ev.direction,
        ev.beforeText,
        ev.afterText,
        ev.flapping ? "true" : "false",
        ev.evidence,
      ]);
    });
    const csv = rows
      .map((r) => r.map((v) => `"${String(v == null ? "" : v).replace(/"/g, '""')}"`).join(","))
      .join("\n");
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `open-lantern-changes-${diff.fromId}-to-${diff.toId}.csv`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  function renderDossierRunHistory(payerId, displayName) {
    const slot = $("#drawer-run-history-slot");
    if (!slot || !payerId) return;
    loadHistoryData()
      .then((hist) => {
        const curSlot = $("#drawer-run-history-slot");
        if (!curSlot || !hist || !hist.runs) return;
        const recent = hist.runs.slice(-8);
        const chips = [];
        recent.forEach((r) => {
          const snap = hist.snapshots && hist.snapshots[r.run_id];
          const rec = snap && snap.payers && snap.payers[payerId];
          if (!rec) return;
          chips.push(`
            <div class="dossier-run-chip">
              <span class="dossier-run-date">${esc(r.run_id.slice(5))}</span>
              <span class="dossier-run-vals">
                ${postureBadge(rec.posture || "A0")}
                ${rec.score != null ? `<span>${rec.score}</span>` : ""}
              </span>
            </div>
          `);
        });
        if (!chips.length) return;
        const flap = hist.flapping_payers && hist.flapping_payers[payerId];
        curSlot.innerHTML = `
          <div class="dossier-history-box">
            <div class="dossier-history-head">
              <span class="dossier-history-title">
                Recent Run History (${chips.length} run${chips.length === 1 ? "" : "s"})${flap ? ` · <span class="chg-signal-pill sig-flapping">Flapping (${flap.flips} flips)</span>` : ""}
              </span>
              <button type="button" class="btn btn-ghost btn-sm" id="btn-dossier-view-changes">View in Changes &rarr;</button>
            </div>
            <div class="dossier-history-strip">${chips.join("")}</div>
          </div>
        `;
        const jumpBtn = $("#btn-dossier-view-changes");
        if (jumpBtn) {
          jumpBtn.addEventListener("click", () => {
            closePayerDrawer();
            state.changesSearch = displayName || payerId;
            const sEl = $("#changes-search");
            if (sEl) sEl.value = state.changesSearch;
            switchView("changes");
            window.scrollTo({ top: 0, behavior: "smooth" });
          });
        }
      })
      .catch(() => {});
  }

  /* Scroll Progress & Section Entrance */
  function initParallaxScroll() {
    const progressEl = $("#epa-scroll-progress");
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
    const updateProgress = () => {
      ticking = false;
      const docH = Math.max(1, document.documentElement.scrollHeight - window.innerHeight);
      const pct = Math.min(100, Math.max(0, (window.scrollY / docH) * 100));
      if (progressEl) progressEl.style.width = `${pct.toFixed(1)}%`;
    };

    const onScroll = () => {
      if (!ticking) {
        ticking = true;
        window.requestAnimationFrame(updateProgress);
      }
    };

    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
    updateProgress();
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
      renderResearchHubsAndUm();
      renderMatrix();
      renderEpaView();
      renderUniverseView();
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
