/* Open Lantern for Payers — Editorial Interactive Explorer (Zero Runtime Dependencies) */

(function () {
  "use strict";

  const state = {
    config: null,
    data: null,
    researchFeed: null,
    usMapGeo: null,
    activeView: "readiness",
    overviewChartMode: "epa",
    topPayerFilter: "all",
    newsCategory: "ALL",
    newsSearch: "",
    showAllSignals: false,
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
    stateSortCol: "default",
    stateSortDir: "desc",
    typeaheadQuery: "",
    typeaheadIndex: -1,
    payerMix: [],
    expCounty: "ALL",
    expTier: "ALL",
    expIssue: "ALL",
    expSearch: "",
    dossierOpen: false,
    dossierSlug: null,
    dossierKind: null,
    dossierReturn: null,
    indexes: null,
    renderedViews: {
      epa: false,
      universe: false,
      matrix: false,
      research: false,
    },
    rafIds: {
      epaSearch: 0,
      uniSearch: 0,
      newsSearch: 0,
    },
  };

  function cancelRaf(key) {
    if (state.rafIds[key]) {
      window.cancelAnimationFrame(state.rafIds[key]);
      state.rafIds[key] = 0;
    }
  }

  function scheduleRaf(key, fn) {
    cancelRaf(key);
    state.rafIds[key] = window.requestAnimationFrame(() => {
      state.rafIds[key] = 0;
      fn();
    });
  }

  const DEFAULT_PAGE_TITLE = "Open Lantern for Payers | CMS-0057-F ePA Readiness & FHIR Telemetry";

  function detectSiteRootPath(pathname) {
    const raw = String(pathname || "/");
    const payerMatch = raw.match(/^(.*?)\/payer\/[^/]+\/?$/);
    if (payerMatch) {
      return `${payerMatch[1]}/`;
    }
    if (raw.endsWith("/index.html")) {
      return raw.slice(0, -"index.html".length);
    }
    return raw.endsWith("/") ? raw : `${raw}/`;
  }

  const SITE_ROOT = detectSiteRootPath(window.location.pathname);

  function siteAssetUrl(relPath) {
    const clean = String(relPath || "").replace(/^\/+/, "");
    return `${SITE_ROOT}${clean}`;
  }

  function extractPayerSlugFromLocation(loc = window.location) {
    const pathname = String((loc && loc.pathname) || "/");
    const match = pathname.match(/\/payer\/([^/]+)\/?$/);
    if (match && match[1]) {
      try {
        return decodeURIComponent(match[1]);
      } catch (_) {
        return match[1];
      }
    }
    const params = new URLSearchParams((loc && loc.search) || "");
    return params.get("payer");
  }

  function buildPayerRelativePath(slug) {
    return `${SITE_ROOT}payer/${encodeURIComponent(slug)}/`;
  }

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  // Static /changes/ nav link (emitted hidden until the build gate opens): resolve against the
  // site root so SPA pushState navigation to /payer/<slug>/ never breaks the relative href.
  const changesNavLink = document.getElementById("tab-changes");
  if (changesNavLink) {
    changesNavLink.setAttribute("href", siteAssetUrl("changes/"));
  }

  function esc(val) {
    return String(val == null ? "" : val)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function safeHttpUrl(raw) {
    if (!raw) return "#";
    try {
      const u = new URL(String(raw).trim(), window.location.href);
      if (u.protocol === "https:" || u.protocol === "http:") return u.href;
    } catch {
      /* invalid URL */
    }
    return "#";
  }

  function csvCell(v) {
    let s = String(v == null ? "" : v);
    if (s && /^[=+\-@\t\r]/.test(s)) s = "'" + s;
    return `"${s.replace(/"/g, '""')}"`;
  }

  function fmtInt(n) {
    return n == null ? "—" : Number(n).toLocaleString("en-US");
  }

  function tpl(str, vars) {
    return String(str || "").replace(/\{(\w+)\}/g, (m, k) =>
      vars[k] != null ? String(vars[k]) : m
    );
  }

  function getUsStates() {
    return (state.config && state.config.usStates) || [];
  }

  function getUsStatesAlpha() {
    return [...getUsStates()].sort((a, b) => a[1].localeCompare(b[1]));
  }

  function postureBadge(code) {
    if (code === "U") {
      return `<span class="badge badge-u" title="Plan-Net API: Not Cataloged (base URL not yet indexed by Open Lantern)">Not Cataloged</span>`;
    }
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
  function focusResearchSignal(signalId) {
    if (!signalId) return;
    const drawer = $("#research-news-drawer");
    if (drawer) drawer.open = true;

    let needsRender = false;
    if (state.newsCategory !== "ALL") {
      state.newsCategory = "ALL";
      $$("#news-category-filters [data-news-cat]").forEach((b) => {
        b.classList.toggle("active", b.dataset.newsCat === "ALL");
      });
      needsRender = true;
    }
    if (state.newsSearch) {
      state.newsSearch = "";
      const searchInp = $("#news-search-input");
      if (searchInp) searchInp.value = "";
      needsRender = true;
    }
    if (!state.showAllSignals) {
      state.showAllSignals = true;
      needsRender = true;
    }
    if (needsRender) renderResearchSignalsList();

    const targetCard = document.getElementById(`signal-${signalId}`);
    if (targetCard) {
      $$("#research-signals-list .signal-card.signal-card-highlight").forEach((el) => {
        el.classList.remove("signal-card-highlight");
      });
      targetCard.classList.add("signal-card-highlight");
      window.requestAnimationFrame(() => {
        targetCard.scrollIntoView({ behavior: "smooth", block: "center" });
      });
    }
  }

  function switchView(viewName, pushHash = true) {
    const rawView = String(viewName || "");
    let researchSignalId = null;
    if (rawView.startsWith("research/")) {
      const slug = rawView.slice("research/".length).trim();
      if (slug) {
        try {
          researchSignalId = decodeURIComponent(slug);
        } catch (_) {
          researchSignalId = slug;
        }
      }
    }

    const aliasMap = {
      epa: "payers",
      plannet: "payers",
      scorecard: "payers",
      matrix: "payers",
      counties: "research",
      explorer: "research",
      opendata: "research",
      mcp: "research",
      "mcp-access": "research",
      "find-my-payer": "readiness",
    };
    const normalized = researchSignalId ? "research" : aliasMap[rawView] || rawView;
    const valid = ["readiness", "payers", "research"];
    const target = valid.includes(normalized) ? normalized : "readiness";

    const wasDossierOpen = state.dossierOpen;
    if (wasDossierOpen) {
      state.dossierOpen = false;
      state.dossierSlug = null;
      state.dossierKind = null;
      state.dossierReturn = null;
      document.title = DEFAULT_PAGE_TITLE;
    }

    state.activeView = target;
    ensureViewRendered(target);
    if (rawView === "matrix") {
      const matTable = $("#resource-matrix-table");
      const matDetails = matTable && matTable.closest ? matTable.closest("details") : null;
      if (matDetails) matDetails.open = true;
      ensureMatrixRendered();
    }

    $$(".nav-tab[data-view]").forEach((btn) => {
      const isMatch = btn.dataset.view === target;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-selected", String(isMatch));
    });

    $$(".view-panel").forEach((panel) => {
      const isMatch = panel.id === `view-${target}`;
      panel.hidden = !isMatch;
      panel.classList.toggle("active", isMatch);
    });

    if (rawView === "mcp-access" || rawView === "mcp") {
      const drawer = $("#research-exports-drawer");
      if (drawer) drawer.open = true;
      const mcpEl = $("#mcp-access");
      if (mcpEl) {
        window.requestAnimationFrame(() => {
          mcpEl.scrollIntoView({ behavior: "smooth", block: "start" });
        });
      }
    } else if (researchSignalId) {
      focusResearchSignal(researchSignalId);
    }

    const targetHash = researchSignalId ? `#research/${encodeURIComponent(researchSignalId)}` : `#${target}`;
    const url = new URL(window.location.href);
    const hadPayerRoute = Boolean(extractPayerSlugFromLocation(url));
    if (hadPayerRoute) {
      url.searchParams.delete("payer");
      const nextHref = SITE_ROOT + (url.search || "") + (pushHash ? targetHash : "");
      history.pushState({ view: target }, "", nextHref);
    } else if (pushHash && window.location.hash !== targetHash) {
      history.replaceState(null, "", url.pathname + (url.search || "") + targetHash);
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
    return `<span class="ribbon-days">In effect (${fmtInt(elapsedDays)} ${elapsedDays === 1 ? "day" : "days"}) ·</span>`;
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
          ? `<a class="ribbon-link" href="${esc(safeHttpUrl(primaryLink.url))}" target="_blank" rel="noopener">Rule &nearr;</a>`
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
                .map((lnk) => `<a href="${esc(safeHttpUrl(lnk.url))}" target="_blank" rel="noopener">${esc(lnk.label)} &nearr;</a>`)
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

  function computeHubSignalUncached(payerId, payer) {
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
    const resolvedPayer =
      payer ||
      (state.indexes && state.indexes.payerById.get(payerId)) ||
      ((state.data && state.data.payers) || []).find((x) => x.payer_id === payerId);
    if (resolvedPayer && resolvedPayer.live_ehr_signal) {
      return {
        channel: "live_ehr",
        shortLabel: String(resolvedPayer.live_ehr_signal),
        partner: String(resolvedPayer.live_ehr_signal),
        note: `Verified live EHR ePA rollout signal from dataset: ${resolvedPayer.live_ehr_signal}.`,
      };
    }
    if (resolvedPayer && resolvedPayer.cms_early_adopter) {
      return {
        channel: "cms_early_adopter",
        shortLabel: "CMS Early Adopter",
        partner: "CMS Early Adopter",
        note: "Listed in CMS Interoperability / Prior Authorization Early Adopter cohort.",
      };
    }
    return null;
  }

  function buildDataIndexes() {
    if (!state.data) return;
    const payerById = new Map();
    const payerByOrgId = new Map();
    const orgById = new Map();
    const orgByPid = new Map();
    const availityByPayerId = new Map();
    const onyxByPayerId = new Map();
    const hubSignalById = new Map();

    for (const p of state.data.payers || []) {
      if (p.payer_id) payerById.set(p.payer_id, p);
      if (p.org_id && !payerByOrgId.has(p.org_id)) payerByOrgId.set(p.org_id, p);
      if (Array.isArray(p.intermediary_hubs)) {
        const av = p.intermediary_hubs.find((h) => h.hub_id === "availity");
        if (av) availityByPayerId.set(p.payer_id, av);
        const ox = p.intermediary_hubs.find((h) => h.hub_id === "onyx-safhir");
        if (ox) onyxByPayerId.set(p.payer_id, ox);
      }
    }

    for (const o of state.data.payer_universe || []) {
      if (o.id) orgById.set(o.id, o);
      if (o.pid && !orgByPid.has(o.pid)) orgByPid.set(o.pid, o);
      o._nameLower = String(o.name || "").toLowerCase();
      o._idLower = String(o.id || "").toLowerCase();
      o._aliasesLower = (o.aliases || []).map((a) => String(a).toLowerCase());
      o._uniSearchHay = `${o.name} ${o.id} ${(o.aliases || []).join(" ")} ${(o.progs || []).join(" ")} ${(o.states || []).join(" ")} ${o.sig || ""} ${o.cal || ""}`.toLowerCase();
    }

    state.indexes = {
      payerById,
      payerByOrgId,
      orgById,
      orgByPid,
      availityByPayerId,
      onyxByPayerId,
      hubSignalById,
    };

    for (const p of state.data.payers || []) {
      const epa = p.epa_depth || {};
      const sig = computeHubSignalUncached(p.payer_id, p);
      hubSignalById.set(p.payer_id, sig);
      const aliases = [...(epa.aliases || []), ...(p.plan_aliases || [])];
      p._aliases = aliases;
      p._aliasesLower = aliases.map((a) => String(a).toLowerCase());
      p._displayLower = String(p.display_name || "").toLowerCase();
      p._parentLower = String(p.parent_org || "").toLowerCase();
      p._idLower = String(p.payer_id || "").toLowerCase();
      p._umLower = String(epa.delegated_um_carveouts || "").toLowerCase();
      p._fpLower = String(epa.footprint_label || "").toLowerCase();
      const hubTxt = sig ? `${sig.shortLabel} ${sig.partner} ${sig.note}` : "";
      p._epaSearchHay = `${p.display_name} ${p.parent_org} ${(epa.aliases || []).join(" ")} ${(epa.states || []).join(" ")} ${hubTxt} ${epa.delegated_um_carveouts || ""} ${epa.evidence_notes || ""} ${epa.disclosure_tier_label || ""}`.toLowerCase();
    }
  }

  function renderFooterMeta() {
    if (!state.data || !state.data.headline) return;
    const h = state.data.headline;
    const snapIso = state.data.telemetry_snapshot_utc || state.data.generated_at_utc;
    const dt = snapIso ? snapIso.replace("T", " ").replace("Z", " UTC") : "—";
    const footerMeta = $("#footer-meta");
    if (footerMeta) {
      footerMeta.innerHTML = `<strong>Open Lantern for Payers</strong> · Snapshot ${esc(dt)} · ${h.total_payers_audited} US Health Plans · ${h.total_provenance_artifacts} SHA-256 Artifacts · CC BY 4.0`;
    }
  }

  function ensureMatrixRendered() {
    if (!state.data || state.renderedViews.matrix) return;
    renderMatrix();
  }

  function ensureViewRendered(view) {
    if (!state.data) return;
    if (view === "payers") {
      if (!state.renderedViews.epa) renderEpaView();
      if (state.payersScope === "universe" && !state.renderedViews.universe) renderUniverseView();
    } else if (view === "research") {
      if (!state.renderedViews.research) {
        state.renderedViews.research = true;
        renderResearchKpiStrip();
        renderResearchHubsAndUm();
        renderOpenData();
      }
    }
  }

  function getLiveAvailityHub(payerId) {
    if (state.indexes) return state.indexes.availityByPayerId.get(payerId) || null;
    const p = ((state.data && state.data.payers) || []).find((x) => x.payer_id === payerId);
    if (!p || !Array.isArray(p.intermediary_hubs)) return null;
    return p.intermediary_hubs.find((h) => h.hub_id === "availity") || null;
  }

  function getLiveOnyxHub(payerId) {
    if (state.indexes) return state.indexes.onyxByPayerId.get(payerId) || null;
    const p = ((state.data && state.data.payers) || []).find((x) => x.payer_id === payerId);
    if (!p || !Array.isArray(p.intermediary_hubs)) return null;
    return p.intermediary_hubs.find((h) => h.hub_id === "onyx-safhir") || null;
  }

  function getHubSignal(payerId) {
    if (state.indexes && state.indexes.hubSignalById.has(payerId)) {
      return state.indexes.hubSignalById.get(payerId);
    }
    return computeHubSignalUncached(payerId, null);
  }

  function getHubAnnouncedPayers() {
    const payers = (state.data && state.data.payers) || [];
    return payers.filter((p) => {
      const tier = (p.epa_depth || {}).disclosure_tier;
      const sig = getHubSignal(p.payer_id);
      return tier !== "fhir_documented" && tier !== "preview_documented" && Boolean(sig) && sig.channel !== "payer_bulletin";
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
    const universeTotal = uniSum.total_parent_orgs || (state.data.payer_universe || []).length || 387;
    const deepSharePct = uniSum.deep_audited_enrollment_share_pct != null ? uniSum.deep_audited_enrollment_share_pct : 92.4;
    const deepEnrollment =
      uniSum.deep_audited_enrollment != null
        ? Number(uniSum.deep_audited_enrollment)
        : ((state.data.payers || []).reduce((acc, p) => acc + (Number(p.regulated_enrollment) || 0), 0));
    const deepLivesM = (deepEnrollment / 1e6).toFixed(1);

    const vars = {
      fhirDocs: sum.fhir_docs_published,
      undisclosedCount: Math.max(0, h.total_payers_audited - (sum.fhir_docs_published + (sum.preview_coming_soon || 0) + hubCount)),
      hubCount,
      totalPayers: h.total_payers_audited,
      universeTotal: fmtInt(universeTotal),
      deepSharePct,
      deepLivesM,
      cptCount: sum.machine_readable_cpt_disclosed,
      openApi: h.open_data_payers,
    };

    const heroH1 = $("#hero-heading");
    if (heroH1 && cfg.hero && cfg.hero.headlineTemplate) {
      const renderedHeadline = esc(tpl(cfg.hero.headlineTemplate, vars));
      heroH1.innerHTML = renderedHeadline.replace(
        /(\d+\s+are unannounced\.)/,
        '<span class="hero-callout-pill">$1</span>'
      );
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
    const snapUtc = (state.data.telemetry_snapshot_utc || state.data.generated_at_utc || "");
    if (snapLabel && snapUtc) {
      snapLabel.textContent = `Snapshot ${snapUtc.slice(0, 10)}`;
      const rebuiltUtc = state.data.dataset_rebuilt_at_utc;
      snapLabel.title =
        rebuiltUtc && rebuiltUtc !== snapUtc
          ? `Live telemetry snapshot: ${snapUtc.replace("T", " ").replace("Z", " UTC")} (dataset rebuilt ${rebuiltUtc.slice(0, 10)})`
          : `Live telemetry snapshot: ${snapUtc.replace("T", " ").replace("Z", " UTC")}`;
    }

    const beaconEl = $("#hero-beacon-visual");
    if (beaconEl) {
      const tot = Math.max(1, h.total_payers_audited || 100);
      const docCount = sum.fhir_docs_published || 0;
      const prevCount = sum.preview_coming_soon || 0;
      const activeSignalCount = docCount + prevCount + hubCount;
      const undisclosedCount = Math.max(0, tot - activeSignalCount);
      const aliasTotal = uniSum.total_plan_aliases || 1568;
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
          id: "undisclosed",
          val: vars.undisclosedCount,
          max: sum.total_payers || 100,
          denom: `/${sum.total_payers}`,
          tone: "navy",
          label: (kpiMeta["undisclosed"] || {}).label || "Unannounced Payers",
          context: (kpiMeta["undisclosed"] || {}).context || "Plans with no public FHIR ePA spec, preview, hub routing, or EHR pilot disclosed.",
          cue: "View undisclosed →",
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
        $$("#payers-scope-tabs .seg-btn").forEach((b) => {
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
          else if (id === "undisclosed") openFilteredPayers("undisclosed", "ALL");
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
        { key: "crd", label: "CRD (CDS Hooks)" },
        { key: "dtr", label: "DTR ($questionnaire-package)" },
        { key: "pas_submit", label: "PAS Submit (Claim/$submit)" },
        { key: "pas_updates_push", label: "PAS Subscription ($inquire)" },
      ];

      const plotX = 228;
      const plotW = 432;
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
          data-tip-body="Listed as Preview / Coming Soon on payer portal: ${esc(prevPayers.map((p) => p.display_name).join(", "))}" />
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
          const docs = payers.filter((p) => {
            const s = ((p.epa_depth || {}).workflows || {})[wf.key];
            return s === "documented_ig" || s === "documented_auth_gated";
          });
          const prev = payers.filter((p) => {
            const s = ((p.epa_depth || {}).workflows || {})[wf.key];
            return s === "inquire_only" || s === "preview_hub" || s === "coming_soon" || s === "partial_deferred";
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
        <svg viewBox="0 0 ${svgW} ${svgH}" width="100%" role="img" aria-label="CMS-0057-F readiness tiers and workflow disclosure bar chart across ${total} payers">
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
            <a href="${esc(safeHttpUrl(av.payer_list_url))}" target="_blank" rel="noopener">Availity List &nearr;</a> ·
            <a href="${esc(safeHttpUrl(av.env_urls_page))}" target="_blank" rel="noopener">Guide URLs &nearr;</a>
            &nbsp;|&nbsp;
            <strong>OnyxOS / Safhir</strong> (${oxTotal} production active orgs, ${oxSum.prior_auth_count || 0} active ePA incl. Wellmark, SCAN, Point32Health, NHPRI, MedStar &amp; ${oxSum.matched_medicaid_ffs_epa || 0} State Medicaid agencies; OAuth 2.0 / JWKS onboarding).
            ${ox && ox.payer_list_url ? `<a href="${esc(safeHttpUrl(ox.payer_list_url))}" target="_blank" rel="noopener">OnyxOS Roster &nearr;</a>` : ""}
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
                <a class="signal-link" href="${esc(safeHttpUrl(pg.portal_url))}" target="_blank" rel="noopener">Source &nearr;</a>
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
        <span class="chart-legend-item"><span class="chart-swatch" style="background:var(--chart-muted)"></span> Portal-Gated (A0)</span>
        <span class="chart-legend-item"><span class="chart-swatch" style="background:#cbd5e1"></span> Not Cataloged (U)</span>
      `;
    }

    const postureDefs = [
      { code: "A3", label: "A3 · Open Anonymous", color: "var(--chart-primary)", desc: "Valid FHIR R4 /metadata + live unauthenticated bundles" },
      { code: "A2", label: "A2 · Open Data w/ Quirk", color: "#60a5fa", desc: "Live unauthenticated bundles, while /metadata returns 400/404" },
      { code: "A1", label: "A1 · Metadata Only", color: "var(--chart-secondary)", desc: "Public /metadata HTTP 200, resource search gated or failing" },
      { code: "A0", label: "A0 · Portal-Gated / Unavail", color: "var(--chart-muted)", desc: "Known Plan-Net URL confirmed auth-gated (401/403), 5xx, or unreachable" },
      { code: "U", label: "U · Not Cataloged", color: "#cbd5e1", desc: "Plan-Net FHIR base URL not yet indexed by Open Lantern" },
    ];

    const plotX = 215;
    const plotW = 465;
    const rightLabelX = plotX + plotW + 14;
    const rowH = 42;
    const topPad = 24;
    const svgW = 820;
    const svgH = topPad + postureDefs.length * rowH + 26;
    const maxCnt = Math.max(20, ...postureDefs.map((pd) => payers.filter((p) => p.access_posture === pd.code).length));
    const axisMax = Math.ceil(maxCnt / 20) * 20;
    const step = axisMax / 4;
    const ticks = [0, step, step * 2, step * 3, axisMax];

    const gridLines = ticks
      .map((t) => {
        const x = plotX + (t / axisMax) * plotW;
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
        const w = Math.max(4, (count / axisMax) * plotW);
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
      <svg viewBox="0 0 ${svgW} ${svgH}" width="100%" role="img" aria-label="Live FHIR Plan-Net access posture breakdown across ${total} health plans">
        ${gridLines}
        ${rowsSvg}
      </svg>`;
    bindSvgTooltips(wrap);
  }

  /* Badges, Harvey Balls & Shared Cell Renderers */
  function wfBadge(status) {
    const map = {
      documented_ig: ["Docs Pub.", "wf-doc", "Explicitly documented in public developer portal (registration required for tokens)"],
      documented_auth_gated: ["Auth-Gated Docs", "wf-doc", "Official specs verified on parent/clearinghouse portal; gateway requires OAuth2 Bearer token before /metadata"],
      inquire_only: ["Polling Only", "wf-preview", "$inquire / Case Search polling documented; FHIR Subscription push notifications absent"],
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
    const docsCount = vals.filter((s) => s === "documented_ig" || s === "documented_auth_gated").length;
    const previewCount = vals.filter((s) => s === "inquire_only" || s === "preview_hub" || s === "coming_soon" || s === "partial_deferred").length;
    return docsCount * 10 + previewCount;
  }

  function wfMiniStrip(wf) {
    const w = wf || {};
    const vals = [w.crd, w.dtr, w.pas_submit, w.pas_updates_push];
    const docsCount = vals.filter((s) => s === "documented_ig" || s === "documented_auth_gated").length;
    const previewCount = vals.filter((s) => s === "inquire_only" || s === "preview_hub" || s === "coming_soon" || s === "partial_deferred").length;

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
        : s === "documented_auth_gated"
        ? "Published (Auth-Gated)"
        : s === "inquire_only"
        ? "Polling Only ($inquire)"
        : s === "preview_hub"
        ? "Preview"
        : s === "coming_soon"
        ? "Coming Soon"
        : s === "partial_deferred"
        ? "Deferred"
        : "Undisclosed";
    const tip = `CRD: ${fmtOne(w.crd)} · DTR: ${fmtOne(w.dtr)} · PAS Submit: ${fmtOne(w.pas_submit)} · PAS Subscription: ${fmtOne(w.pas_updates_push)}`;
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
    if (tier === "fhir_documented") {
      const cptTxt = hasMachineReadableCptList(epa) ? "Docs · CPT List" : "Docs · No CPT List";
      return `<span class="wf-badge wf-doc">${cptTxt}</span>`;
    }
    if (tier === "preview_documented") return `<span class="wf-badge wf-preview">Preview Only</span>`;
    const hub = payerId ? getHubSignal(payerId) : null;
    if (hub) {
      return `<span class="wf-badge wf-rx" title="${esc(hub.note)}">${esc(hub.shortLabel)}</span>`;
    }
    return `<span class="wf-badge wf-none">Undisclosed</span>`;
  }

  const FALLBACK_OPERATIONAL_STATUSES = {
    verified_fhir: { label: "Verified FHIR", badge_class: "badge-a3" },
    epa_documented: { label: "FHIR ePA Docs", badge_class: "wf-doc" },
    hub_signal: { label: "Hub / EHR Signal", badge_class: "wf-rx" },
    metadata_qhp: { label: "Metadata / QHP Live", badge_class: "badge-a2" },
    portal_gated: { label: "Portal-Gated", badge_class: "badge-a1" },
    unmapped: { label: "Plan-Net API: Not Cataloged", badge_class: "badge-u" },
    registry_only: { label: "Registry Only", badge_class: "badge-a0" },
  };

  const FALLBACK_SCORE_WEIGHTS = {
    epa_workflow_keys: ["crd", "dtr", "pas_submit", "pas_updates_push"],
    epa_workflow_points: {
      crd: { documented_ig: 12, documented_auth_gated: 8, preview_hub: 3, coming_soon: 1, partial_deferred: 1 },
      dtr: { documented_ig: 12, documented_auth_gated: 8, preview_hub: 3, coming_soon: 1, partial_deferred: 1 },
      pas_submit: { documented_ig: 14, documented_auth_gated: 10, preview_hub: 4, coming_soon: 1, partial_deferred: 1 },
      pas_updates_push: { documented_ig: 7, documented_auth_gated: 5, inquire_only: 4, preview_hub: 2, coming_soon: 1, partial_deferred: 1 },
    },
    epa_auth_gated_deduction: 0,
    epa_unscoped_caveat_deduction: 4,
    epa_documented_floor: 10,
    live_ehr_signal: 18,
    open_pa_hub: 12,
    cms_early_adopter: 3,
    hub_ehr_cap: 25,
    hub_ehr_pass_threshold: 18,
    sma_valid_capability: 15,
    qhp_or_http_200: 6,
    dedicated_portal: 5,
    subpage_portal: 3,
    fallback_portal: 2,
    legal_fallback_portal: 1,
    tier_high: 60,
    tier_mid: 30,
  };

  function getOperationalStatusMap() {
    return (
      (state.data && state.data.domain_schema && state.data.domain_schema.operational_statuses) ||
      FALLBACK_OPERATIONAL_STATUSES
    );
  }

  function getScoreWeights() {
    return (
      (state.data && state.data.domain_schema && state.data.domain_schema.score_weights) ||
      FALLBACK_SCORE_WEIGHTS
    );
  }

  function statusBadgeHtml(status) {
    const map = getOperationalStatusMap();
    const spec = map[status] || map.registry_only || FALLBACK_OPERATIONAL_STATUSES.registry_only;
    return `<span class="badge ${esc(spec.badge_class)}">${esc(spec.label)}</span>`;
  }

  function scoreBadgeHtml(score) {
    const s = Math.max(0, Math.min(100, Number(score) || 0));
    const w = getScoreWeights();
    const cls = s >= w.tier_high ? "badge-a3" : s >= w.tier_mid ? "wf-rx" : s > 0 ? "badge-a2" : "badge-a0";
    return `<span class="badge ${cls}" title="Open Lantern Readiness Score: ${s}/100">${s}/100</span>`;
  }

  function scoreCellHtml(score) {
    const s = Math.max(0, Math.min(100, Number(score) || 0));
    const w = getScoreWeights();
    const tierCls = s >= w.tier_high ? "tier-high" : s >= w.tier_mid ? "tier-mid" : s > 0 ? "tier-low" : "tier-zero";
    return `
      <span class="score-cell" title="Open Lantern 100-point Readiness Score: ${s}/100">
        <span class="score-num">${s}<span style="color:var(--ink-tertiary);font-weight:400">/100</span></span>
        <span class="score-bar-track"><span class="score-bar-fill ${tierCls}" style="width:${s}%"></span></span>
      </span>`;
  }

  function computeScoreBreakdown(deep = null, org = null) {
    const w = getScoreWeights();
    const postureSpecs = (state.data && state.data.domain_schema && state.data.domain_schema.postures) || {};
    const rubric = (state.data && state.data.scorecard_rubric) || [
      { id: "epa_portal", cat: "CMS-0057-F", label: "Da Vinci FHIR ePA Workflow Specs (CRD / DTR / PAS)", max_pts: 45 },
      { id: "epa_external", cat: "CMS-0057-F", label: "Live EHR & Open PA Hub Execution", max_pts: 25 },
      { id: "fhir_live", cat: "FHIR API", label: "Live Public FHIR Baseline — Plan-Net", max_pts: 15 },
      { id: "dev_smart", cat: "Portal & Scope", label: "Portal Quality & Scope Transparency", max_pts: 15 },
    ];
    const ch = String((org && org.checks) || (deep && deep.scorecard_checks) || "UUUU");

    // 1. Da Vinci FHIR ePA Workflow Specs (45 pts)
    const epaDepth = deep && deep.epa_depth ? deep.epa_depth : null;
    const wf = (epaDepth && epaDepth.workflows) || {};
    const wfKeys = w.epa_workflow_keys || ["crd", "dtr", "pas_submit", "pas_updates_push"];
    const wfPtsMap = w.epa_workflow_points || FALLBACK_SCORE_WEIGHTS.epa_workflow_points;
    const docCount = wfKeys.filter((k) => wf[k] === "documented_ig" || wf[k] === "documented_auth_gated").length;
    const hasAuthGated = wfKeys.some((k) => wf[k] === "documented_auth_gated");
    const specCaveats = new Set((epaDepth && epaDepth.spec_caveats) || []);
    const hasUnscopedCaveat =
      specCaveats.has("commercial_bundle_unscoped_lob") ||
      specCaveats.has("x12_wrapper_ambiguity") ||
      specCaveats.has("lob_scope_exclusion");
    const caveatDed = Number(w.epa_unscoped_caveat_deduction ?? 4);
    const docFloor = Number(w.epa_documented_floor ?? 10);

    let rawPts1 = 0;
    const wfParts = [];
    wfKeys.forEach((k) => {
      const val = String(wf[k] || "");
      const m = wfPtsMap[k] || {};
      const pVal = Number(m[val] || 0);
      if (pVal > 0) {
        rawPts1 += pVal;
        const shortName = k === "pas_submit" ? "PAS Submit" : k === "pas_updates_push" ? "PAS Updates" : k.toUpperCase();
        wfParts.push(`${shortName} +${pVal}`);
      }
    });
    let pts1 = rawPts1;
    let reason1 = "No public CRD / DTR / PAS specs found on developer portal.";
    if (docCount > 0) {
      if (hasUnscopedCaveat) rawPts1 -= caveatDed;
      pts1 = Math.min(45, Math.max(docFloor, rawPts1));
      reason1 = `Per-workflow Da Vinci IG points (${wfParts.join(", ")})${hasAuthGated ? " — auth-gated weights applied" : ""}${hasUnscopedCaveat ? ` − ${caveatDed} LOB/X12 caveat` : ""} = ${pts1}/45.`;
    } else if (rawPts1 > 0) {
      pts1 = Math.min(45, rawPts1);
      reason1 = `Preview / coming-soon / partial ePA workflow docs (${wfParts.join(", ")}) = ${pts1}/45.`;
    }
    if (deep && deep.score_epa_specs != null) pts1 = Number(deep.score_epa_specs);
    else if (org && org.s_epa != null) pts1 = Number(org.s_epa);

    // 2. Live EHR & Open PA Hub Execution (additive & capped at hub_ehr_cap = 25)
    let liveEhr = null;
    let avPa = false;
    let oxPa = false;
    let ea = false;
    if (org) {
      liveEhr = org.ehr || null;
      avPa = Boolean(org.av_pa);
      oxPa = Boolean(org.ox_pa);
      ea = Boolean(org.ea);
    } else if (deep) {
      liveEhr = deep.live_ehr_signal || null;
      const hubs = Array.isArray(deep.intermediary_hubs) ? deep.intermediary_hubs : [];
      const av = hubs.find((h) => h.hub_id === "availity");
      const ox = hubs.find((h) => h.hub_id === "onyx-safhir");
      avPa = Boolean(av && av.prior_auth);
      oxPa = Boolean(ox && ox.prior_auth);
      ea = Boolean(deep.cms_early_adopter);
    }
    let pts2 = 0;
    const parts2 = [];
    if (liveEhr) {
      pts2 += w.live_ehr_signal;
      parts2.push(`Live EHR rollout (${liveEhr}, +${w.live_ehr_signal})`);
    }
    if (avPa || oxPa) {
      pts2 += w.open_pa_hub;
      const hubNames = [avPa ? "Availity" : null, oxPa ? "OnyxOS / Safhir" : null].filter(Boolean).join(" & ");
      parts2.push(`Open PA Hub (${hubNames}, +${w.open_pa_hub})`);
    }
    if (ea) {
      pts2 += w.cms_early_adopter;
      parts2.push(`CMS Early Adopter (+${w.cms_early_adopter})`);
    }
    const rawPts2 = pts2;
    pts2 = Math.min(w.hub_ehr_cap, pts2);
    if (deep && deep.score_hub_ehr != null) pts2 = Number(deep.score_hub_ehr);
    else if (org && org.s_hub != null) pts2 = Number(org.s_hub);
    const reason2 = parts2.length
      ? `${parts2.join(" · ")}${rawPts2 > w.hub_ehr_cap ? ` — capped at ${w.hub_ehr_cap} pts` : ""}.`
      : "No live EHR rollout, open PA hub listing, or CMS Early Adopter signal (non-PA P2P-only hub listings = 0 pts).";

    // 3. Live Public FHIR Baseline — Plan-Net (15 pts)
    const c3 = ch[2] || "U";
    const posture = deep && deep.access_posture ? deep.access_posture : null;
    let pts3 = 0;
    let reason3 =
      posture === "U"
        ? "Plan-Net API: Not Cataloged (base URL not yet indexed by Open Lantern)."
        : posture === "A0"
        ? "Known Plan-Net endpoint confirmed portal-gated (401/403), 5xx, or unreachable (A0)."
        : "No verified unauthenticated public FHIR baseline endpoint.";
    if (deep) {
      if (posture === "A3") {
        pts3 = (postureSpecs.A3 && postureSpecs.A3.points) ?? 15;
        reason3 = "Live FHIR R4 /metadata and open unauthenticated Plan-Net search verified (A3).";
      } else if (posture === "A2") {
        pts3 = (postureSpecs.A2 && postureSpecs.A2.points) ?? 10;
        reason3 = "Live unauthenticated FHIR search Bundles returned HTTP 200 with a /metadata quirk (A2).";
      } else if (posture === "A1") {
        pts3 = (postureSpecs.A1 && postureSpecs.A1.points) ?? 6;
        reason3 = "Public /metadata HTTP 200 without open unauthenticated search (A1).";
      }
    } else if (c3 === "P") {
      pts3 = w.sma_valid_capability;
      reason3 = "Live FHIR R4 CapabilityStatement verified via CMS SMA directory.";
    } else if (c3 === "H") {
      pts3 = w.qhp_or_http_200;
      reason3 = "Public /metadata or QHP machine-readable JSON returned HTTP 200.";
    }
    if (deep && deep.score_fhir_baseline != null) pts3 = Number(deep.score_fhir_baseline);
    else if (org && org.s_fhir != null) pts3 = Number(org.s_fhir);

    // 4. Portal Quality & Scope Transparency (15 pts = Portal 0..5 + UM Carve-Outs 0..5 + LOB/CPT Scope 0..5)
    const smart = Boolean((org && org.smart) || (deep && deep.smart_config_valid));
    const smartNote = smart ? " (SMART-on-FHIR discovery HTTP 200 — unscored telemetry.)" : "";
    let pts4 = 0;
    if (deep && deep.score_dev_portal != null) pts4 = Number(deep.score_dev_portal);
    else if (org && org.s_dev != null) pts4 = Number(org.s_dev);
    const reason4 = deep
      ? `Portal discovery (0–5) + delegated UM carve-out clarity (0–5) + LOB & machine-readable CPT scope (0–5) = ${pts4}/15.${smartNote}`
      : `Portal discovery URL quality (0–5) for registry-tracked organization = ${pts4}/15.${smartNote}`;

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
    const deepCount = (state.data && state.data.payers ? state.data.payers.length : 116);
    const uniCount = (state.data && state.data.payer_universe ? state.data.payer_universe.length : 387);
    const html = `
      <div class="about-stack">
        <div class="about-card">
          <h4>Deterministic 100-Point Readiness Rubric (45 / 25 / 15 / 15)</h4>
          <p>
            Every deeply audited payer (${deepCount}) and regulated CMS-0057-F parent organization (${fmtInt(uniCount)}) is scored automatically on the same 4 criteria:
            <strong>70 points</strong> for CMS-0057-F Da Vinci ePA specs &amp; live EHR/hub execution plus <strong>30 points</strong> for live public FHIR baseline, portal quality, delegated UM clarity, and LOB/CPT scope transparency.
          </p>
          <div class="score-modal-tiers" aria-label="Score color tiers">
            <span class="score-modal-tier-item"><span class="badge badge-a3">60–100</span> Strong public readiness</span>
            <span class="score-modal-tier-item"><span class="badge wf-rx">30–59</span> Active ePA / hub rollout</span>
            <span class="score-modal-tier-item"><span class="badge badge-a2">1–29</span> Baseline or early signal</span>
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
                <td><span class="payer-seg-sub">CMS-0057-F</span><div class="payer-name-cell">Da Vinci FHIR ePA Workflow Specs</div></td>
                <td class="num mono"><strong>45</strong></td>
                <td class="payer-seg-sub">Per-workflow IG points: <strong>CRD</strong> 12 (auth-gated 8, preview 3, soon/partial 1) · <strong>DTR</strong> 12 (8, 3, 1) · <strong>PAS Submit</strong> 14 (10, 4, 1) · <strong>PAS Updates/Push</strong> 7 (5, inquire-only 4, preview 2, soon/partial 1). Unscoped LOB/X12 caveat subtracts 4 (floored at 10 when documented).</td>
              </tr>
              <tr>
                <td><span class="payer-seg-sub">CMS-0057-F</span><div class="payer-name-cell">Live EHR &amp; Open PA Hub Execution</div></td>
                <td class="num mono"><strong>25</strong></td>
                <td class="payer-seg-sub">Additive, capped at 25: <strong>+18 pts</strong> confirmed live EHR production ePA launch · <strong>+12 pts</strong> open CMS-0057-F PA Hub (Availity or OnyxOS/Safhir; non-PA P2P-only = 0) · <strong>+3 pts</strong> CMS Early Adopter cohort.</td>
              </tr>
              <tr>
                <td><span class="payer-seg-sub">FHIR API</span><div class="payer-name-cell">Live Public FHIR Baseline — Plan-Net</div></td>
                <td class="num mono"><strong>15</strong></td>
                <td class="payer-seg-sub"><strong>15 pts</strong> <code>A3</code> open anonymous (or verified SMA CapabilityStatement) · <strong>10 pts</strong> <code>A2</code> open w/ quirk · <strong>6 pts</strong> <code>A1</code> metadata-only / QHP JSON · <strong>0 pts</strong> <code>A0</code> confirmed portal-gated or <code>U</code> Not Cataloged.</td>
              </tr>
              <tr>
                <td><span class="payer-seg-sub">Portal &amp; Scope</span><div class="payer-name-cell">Portal Quality &amp; Scope Transparency</div></td>
                <td class="num mono"><strong>15</strong></td>
                <td class="payer-seg-sub"><strong>Portal Discovery (0–5):</strong> 5 dedicated dev/API host · 3 interoperability/api subpage · 2 registry fallback · 1 legal/privacy page · 0 bare homepage. <strong>Delegated UM Clarity (0–5):</strong> 5 FHIR-mapped · 3 named/clear · 2 noted but unmapped · 0 undisclosed. <strong>LOB &amp; CPT Scope (0–5):</strong> +2 machine-readable CPT list · +3 clear LOB scope (+1 if caveated). <em>Plan-Net SMART discovery is unscored telemetry (0 pts).</em></td>
              </tr>
            </tbody>
          </table>
        </div>

        <div class="about-card">
          <h4>Plan-Net Posture (A0–A3 &amp; U) vs. Operational Status</h4>
          <p>
            <strong>A0–A3 &amp; U</strong> separate verified Plan-Net behavior from unindexed endpoints:
            <code>A3</code> (Open Anonymous), <code>A2</code> (Open w/ Quirk), <code>A1</code> (Metadata Only), <code>A0</code> (Confirmed Portal-Gated / Unavailable on a known URL), and <code>U</code> (Not Cataloged — base URL not yet indexed by Open Lantern).
            Plans publishing open FHIR ePA specs or previews (<code>fhir_documented</code> / <code>preview_documented</code>) are never downgraded to <em>Portal-Gated</em> solely because their Plan-Net URL is not cataloged yet.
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
          <div class="payer-seg-sub">75 pts CMS-0057-F ePA &amp; Scope · 25 pts FHIR Baseline &amp; Portal (45/25/15/15 rubric)</div>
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

  /* Deterministic CMS-0057-F ePA Verdict Helpers */
  function formatShortList(items = [], maxVisible = 2, overflowUnit = "other") {
    const clean = [...new Set(items.filter(Boolean).map((s) => String(s).trim()))];
    if (clean.length === 0) return "";
    if (clean.length === 1) return clean[0];
    if (clean.length === 2) return `${clean[0]} and ${clean[1]}`;
    if (clean.length <= maxVisible) {
      return `${clean.slice(0, -1).join(", ")}, and ${clean[clean.length - 1]}`;
    }
    const remainder = clean.length - maxVisible;
    const suffix =
      overflowUnit === "other"
        ? remainder === 1
          ? "1 other"
          : `${remainder} others`
        : remainder === 1
        ? `1 other ${overflowUnit}`
        : `${remainder} other ${overflowUnit}s`;
    return `${clean.slice(0, maxVisible).join(", ")}, and ${suffix}`;
  }

  function joinClauses(clauses = []) {
    const clean = clauses.map((s) => String(s || "").trim()).filter(Boolean);
    if (clean.length === 0) return "";
    if (clean.length === 1) return clean[0];
    if (clean.length === 2) return `${clean[0]} and ${clean[1]}`;
    return `${clean.slice(0, -1).join(", ")}, and ${clean[clean.length - 1]}`;
  }

  function formatCarveoutSubject(umVendors = []) {
    const clean = [...new Set((umVendors || []).filter(Boolean).map((s) => String(s).trim()))];
    if (!clean.length) return "";
    const formatted = formatShortList(clean, 3, "vendor");
    return clean.length > 3 ? `specialty carve-outs (${formatted})` : `${formatted} carve-outs`;
  }

  function buildEpaVerdict({
    isDeepAudited = true,
    portalTier = "undisclosed",
    workflowCount = 0,
    hubNames = [],
    ehrSignals = [],
    liveEhr = "",
    cmsEarlyAdopter = false,
    umVendors = [],
    umUnifiedOnFhir = false,
    hasCptList = false,
    secondaryDomain = null,
    hasAuthGated = false,
    hasInquireOnly = false,
    specCaveats = [],
    hasVerifiedFhir = false,
  }) {
    const hubs = formatShortList(hubNames);

    if (!isDeepAudited) {
      if (hasVerifiedFhir && hubs) {
        return `Listed in the CMS-0057-F regulated directory with a live FHIR R4 Provider Directory and ${hubs} PA hub routing; standalone ePA portal workflows have not been deep-audited.`;
      }
      if (hubs) {
        return `Listed in the CMS-0057-F regulated directory with active ${hubs} PA hub routing; standalone developer portal ePA workflows have not been deep-audited.`;
      }
      if (hasVerifiedFhir) {
        return "Listed in the CMS-0057-F regulated directory with a live public FHIR R4 Provider Directory; standalone ePA workflows have not been deep-audited.";
      }
      return "Listed in the CMS-0057-F regulated directory; public developer portal and FHIR ePA workflows have not been deep-audited.";
    }

    const legacyEhrList = Array.isArray(ehrSignals) ? ehrSignals.map((s) => String(s || "").trim()).filter(Boolean) : [];
    const resolvedLiveEhr =
      String(liveEhr || "").trim() ||
      formatShortList(legacyEhrList.filter((s) => s.toLowerCase() !== "cms early adopter"));
    const resolvedEarlyAdopter =
      Boolean(cmsEarlyAdopter) || legacyEhrList.some((s) => s.toLowerCase() === "cms early adopter");

    const umList = umUnifiedOnFhir ? [] : Array.isArray(umVendors) ? umVendors : [];
    const um = formatShortList(umList, 3, "vendor");
    const carveoutSubject = formatCarveoutSubject(umList);
    const count = Math.max(0, Math.min(4, Number(workflowCount) || 0));
    const caveats = new Set(Array.isArray(specCaveats) ? specCaveats : []);
    const isAuthGated = Boolean(hasAuthGated) || caveats.has("auth_gated_gateway");

    if (portalTier === "open_specs") {
      if (isAuthGated) {
        const portalLoc = secondaryDomain ? ` on ${secondaryDomain} (auth-gated gateway)` : " (auth-gated gateway)";
        const countLabel = count === 4 ? "all 4" : `${count} of 4`;
        let channelTxt = "";
        if (resolvedLiveEhr && hubs) {
          channelTxt = ` alongside ${resolvedLiveEhr}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""} and ${hubs} hub routing`;
        } else if (resolvedLiveEhr) {
          channelTxt = ` alongside ${resolvedLiveEhr}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
        } else if (hubs) {
          channelTxt = ` with ${hubs} hub routing${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
        } else if (resolvedEarlyAdopter) {
          channelTxt = " with a CMS Early Adopter pledge";
        }
        if (umUnifiedOnFhir) {
          channelTxt += channelTxt.includes(" with ")
            ? " and delegated medical UM unified on FHIR"
            : " with delegated medical UM unified on FHIR";
        }

        const caveatParts = [];
        if (hasInquireOnly) {
          caveatParts.push("polling-only $inquire is used (no push Subscription)");
        }
        if (caveats.has("commercial_bundle_unscoped_lob")) {
          caveatParts.push("commercial v1 bundles lack a contract-level regulated LOB matrix");
        }
        if (caveats.has("lob_scope_exclusion")) {
          caveatParts.push("explicit LOB exclusions apply");
        }
        if (caveats.has("x12_wrapper_ambiguity")) {
          caveatParts.push("PAS V1 docs conflict with FHIR Bundle specs over X12 278/217 wrappers");
        }
        if (caveats.has("non_standard_payload_or_path")) {
          caveatParts.push("custom non-Da-Vinci REST paths are used");
        }
        if (carveoutSubject) {
          caveatParts.push(
            caveats.has("lob_scope_exclusion")
              ? `${carveoutSubject} remain separate`
              : `${carveoutSubject} apply`
          );
        }
        if (!caveatParts.length && !hasCptList) {
          caveatParts.push("no machine-readable CPT list is published yet");
        }
        const suffix = caveatParts.length ? `, though ${joinClauses(caveatParts)}` : "";
        return `Verified FHIR ePA specs cover ${countLabel} Da Vinci workflows${portalLoc}${channelTxt}${suffix}.`;
      }

      const loc = secondaryDomain ? ` on ${secondaryDomain}` : "";
      let lead =
        count === 4
          ? `Open FHIR ePA specs are published for all 4 Da Vinci workflows${loc}`
          : `Open FHIR ePA specs are published for ${count} of 4 Da Vinci workflows${loc}`;

      let usedWith = false;
      if (resolvedLiveEhr && hubs) {
        lead += ` alongside ${resolvedLiveEhr}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""} and ${hubs} hub routing`;
      } else if (resolvedLiveEhr) {
        lead += ` alongside ${resolvedLiveEhr}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
      } else if (hubs) {
        lead += ` with ${hubs} hub routing${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
        usedWith = true;
      } else if (resolvedEarlyAdopter) {
        lead += " alongside a CMS Early Adopter pledge";
      }

      if (umUnifiedOnFhir) {
        lead += usedWith
          ? " and delegated medical UM unified on FHIR"
          : " with delegated medical UM unified on FHIR";
      }

      const openCaveats = [];
      if (hasInquireOnly) {
        openCaveats.push("polling-only $inquire is used (no push Subscription)");
      }
      if (carveoutSubject) {
        openCaveats.push(`${carveoutSubject} still apply`);
      }
      if (count < 4) {
        openCaveats.push("remaining workflows are not yet published");
      } else if (!resolvedLiveEhr && !hubs) {
        if (!carveoutSubject && !hasCptList) {
          openCaveats.push("no public EHR rollout or machine-readable CPT list is disclosed yet");
        } else {
          openCaveats.push("no public EHR rollout is disclosed yet");
        }
      } else if (!carveoutSubject && !hasCptList) {
        openCaveats.push("no machine-readable CPT list is published yet");
      }

      if (!openCaveats.length) {
        return hasCptList ? `${lead}, including a machine-readable CPT list.` : `${lead}.`;
      }
      return `${lead}, though ${joinClauses(openCaveats)}.`;
    }

    if (portalTier === "preview") {
      let channelPhrase = "";
      if (resolvedLiveEhr && hubs) {
        channelPhrase = ` alongside ${resolvedLiveEhr}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""} and ${hubs} hub activity`;
      } else if (resolvedLiveEhr) {
        channelPhrase = ` alongside ${resolvedLiveEhr}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
      } else if (hubs) {
        channelPhrase = ` alongside ${hubs} hub activity${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
      } else if (resolvedEarlyAdopter) {
        channelPhrase = " alongside a CMS Early Adopter pledge";
      }

      if (channelPhrase && carveoutSubject) {
        return `Portal previews upcoming FHIR ePA support${channelPhrase}, but full public specs remain unpublished and ${carveoutSubject} apply.`;
      }
      if (channelPhrase) {
        return `Portal previews upcoming FHIR ePA support${channelPhrase}, though full public specs are not yet published.`;
      }
      if (carveoutSubject) {
        return `Portal previews upcoming FHIR ePA support, but full public specs are not yet published and ${carveoutSubject} apply.`;
      }
      return "Portal previews upcoming FHIR ePA support, but full public Da Vinci specs and live EHR or hub signals are not yet disclosed.";
    }

    if (hubs || resolvedLiveEhr || resolvedEarlyAdopter) {
      if (resolvedLiveEhr && hubs) {
        const lead = `Bilateral EHR and hub signals are active via ${resolvedLiveEhr} and ${hubs}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
        if (carveoutSubject) {
          return `${lead}, while public portal specs remain undisclosed and ${carveoutSubject} may still bypass FHIR workflows.`;
        }
        return hasCptList
          ? `${lead}, while public developer portal specs remain undisclosed.`
          : `${lead}, while public developer portal specs and machine-readable CPT lists remain undisclosed.`;
      }
      if (resolvedLiveEhr) {
        const lead = `Bilateral EHR rollout is active via ${resolvedLiveEhr}${resolvedEarlyAdopter ? " (CMS Early Adopter)" : ""}`;
        if (carveoutSubject) {
          return `${lead}, while public developer portal specs remain undisclosed and ${carveoutSubject} may still bypass FHIR workflows.`;
        }
        return hasCptList
          ? `${lead}, while public developer portal specs remain undisclosed.`
          : `${lead}, while public developer portal specs and machine-readable CPT lists remain undisclosed.`;
      }
      if (hubs) {
        const lead = `No public portal specs are published yet, though ePA activity appears via ${hubs}${resolvedEarlyAdopter ? " alongside a CMS Early Adopter pledge" : ""}`;
        if (carveoutSubject) {
          return `${lead}; ${carveoutSubject} may still bypass FHIR workflows.`;
        }
        return hasCptList
          ? `${lead}.`
          : `${lead}; machine-readable CPT lists also remain undisclosed.`;
      }
      const lead = "Payer holds a CMS Early Adopter pledge, while public developer portal specs and live EHR or hub signals remain undisclosed";
      return carveoutSubject ? `${lead} and ${carveoutSubject} apply.` : `${lead}.`;
    }

    if (um) {
      return `No public FHIR ePA specs, intermediary hub listings, or EHR rollout signals have been disclosed, and specialty PA remains fragmented under ${um}.`;
    }
    return "No public FHIR ePA specs, intermediary hub listings, or EHR rollout signals have been disclosed ahead of the CMS-0057-F deadline.";
  }

  const DA_VINCI_WORKFLOWS = [
    { key: "crd", title: "1. CRD", subtitle: "Coverage Requirements" },
    { key: "dtr", title: "2. DTR", subtitle: "Documentation Rules" },
    { key: "pas_submit", title: "3. PAS Submit", subtitle: "Prior Auth Request" },
    { key: "pas_updates_push", title: "4. PAS Subscription", subtitle: "Status Updates & $inquire" },
  ];

  const NON_DELEGATED_UM_LABELS = new Set([
    "undisclosed",
    "integrated um",
    "integrated group um",
    "unified on fhir",
    "unified on fhir (excl. dental)",
    "portal only",
    "connect portal",
    "jiva portal",
    "prism",
    "edifecs gateway",
    "availity",
    "availity hub",
    "availity / portal",
    "availity / regional",
    "availity icr",
    "carelon criteria (select)",
    "dual portal split",
    "state plan matrices",
    "state carve-outs",
    "regional specialty um",
    "multi-brand state um",
    "cvs caremark (rx)",
  ]);

  function extractLivePaHubs(p) {
    const hubs = Array.isArray(p && p.intermediary_hubs) ? p.intermediary_hubs : [];
    const paHubs = [];
    hubs.forEach((h) => {
      if (!h || !h.prior_auth) return;
      const name =
        h.hub_id === "availity"
          ? "Availity PA"
          : h.hub_id === "onyx-safhir"
          ? "OnyxOS / Safhir"
          : h.hub_name || h.hub_id;
      paHubs.push({ id: h.hub_id, name, hub: h });
    });
    if (!paHubs.length && p && p.payer_id) {
      const sig = getHubSignal(p.payer_id);
      if (sig && sig.channel === "intermediary_hub") {
        paHubs.push({ id: "announced", name: sig.partner || "Intermediary Hub", hub: null });
      }
    }
    return paHubs;
  }

  function extractLiveEhrName(p) {
    if (!p || !p.live_ehr_signal) return "";
    const clean = String(p.live_ehr_signal).replace(/\s*\([^)]*\)\s*$/, "").trim();
    return clean || String(p.live_ehr_signal).trim();
  }

  function extractEhrSignals(p) {
    const out = [];
    const live = extractLiveEhrName(p);
    if (live) out.push(live);
    if (p && p.cms_early_adopter) {
      out.push("CMS Early Adopter");
    }
    return out;
  }

  function extractUmVendors(epa) {
    if (!epa || epa.delegated_um_mapped_on_fhir === true) return [];
    const list = Array.isArray(epa.delegated_um_short) ? epa.delegated_um_short : [];
    return list.filter((item) => {
      const norm = String(item || "").trim().toLowerCase();
      return norm && !NON_DELEGATED_UM_LABELS.has(norm) && !norm.startsWith("unified on fhir");
    });
  }

  function hasMachineReadableCptList(epa) {
    if (!epa) return false;
    if (epa.machine_readable_cpt_disclosed === true) return true;
    const txt = String(epa.specialty_procedure_disclosure || "").trim();
    if (!txt) return false;
    if (/undisclosed|no\s+.*fhir|not\s+mapped|only|pdf/i.test(txt)) return false;
    return /machine-readable|json|csv|fhir/i.test(txt);
  }

  function mapPayerToVerdictInput(p) {
    const epa = (p && p.epa_depth) || {};
    const wf = epa.workflows || {};
    const tier = epa.disclosure_tier;
    const portalTier =
      tier === "fhir_documented"
        ? "open_specs"
        : tier === "preview_documented"
        ? "preview"
        : "undisclosed";
    const workflowCount = DA_VINCI_WORKFLOWS.filter(
      (w) => wf[w.key] === "documented_ig" || wf[w.key] === "documented_auth_gated"
    ).length;
    const specCaveats = Array.isArray(epa.spec_caveats) ? epa.spec_caveats : [];
    const hasAuthGated =
      DA_VINCI_WORKFLOWS.some((w) => wf[w.key] === "documented_auth_gated") ||
      specCaveats.includes("auth_gated_gateway");
    const hasInquireOnly = wf.pas_updates_push === "inquire_only";
    const secondaryDomain = epa.secondary_spec_domain || null;
    const hubNames = extractLivePaHubs(p).map((h) => h.name);
    const liveEhr = extractLiveEhrName(p);
    const cmsEarlyAdopter = Boolean(p && p.cms_early_adopter);
    const ehrSignals = extractEhrSignals(p);
    const umUnifiedOnFhir = epa.delegated_um_mapped_on_fhir === true;
    const umVendors = extractUmVendors(epa);
    const hasCptList = hasMachineReadableCptList(epa);
    return {
      isDeepAudited: true,
      portalTier,
      workflowCount,
      hubNames,
      ehrSignals,
      liveEhr,
      cmsEarlyAdopter,
      umVendors,
      umUnifiedOnFhir,
      hasCptList,
      secondaryDomain,
      hasAuthGated,
      hasInquireOnly,
      specCaveats,
    };
  }

  function formatAuditDate(isoStr) {
    if (!isoStr) return "—";
    const m = String(isoStr).match(/^(\d{4})-(\d{2})-(\d{2})/);
    if (!m) return String(isoStr);
    const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
    const yr = Number(m[1]);
    const mo = Number(m[2]) - 1;
    const dy = Number(m[3]);
    if (mo < 0 || mo > 11) return String(isoStr).slice(0, 10);
    return `${months[mo]} ${dy}, ${yr}`;
  }

  function formatDeadlineShort(calStr) {
    const s = String(calStr || "").trim();
    if (!s) return "Jan 1, 2027";
    if (/^Jan 1, 2027/i.test(s)) return "Jan 1, 2027";
    if (/^2027 Rating Period/i.test(s)) return "2027 Rating Period";
    return s;
  }

  function formatPlanNetStatusShort(p) {
    const code = p && p.access_posture ? p.access_posture : "U";
    if (code === "A3") return "Verified (A3)";
    if (code === "A2") return "Open w/ Quirk (A2)";
    if (code === "A1") return "Metadata Only (A1)";
    if (code === "A0") return "Portal-Gated (A0)";
    return "Not Cataloged (U)";
  }

  function copyTextWithFeedback(text, btn, defaultLabel, copiedLabel = "Copied ✓") {
    const applyFeedback = () => {
      if (!btn) return;
      btn.textContent = copiedLabel;
      btn.classList.add("is-copied");
      clearTimeout(btn._copyTimer);
      btn._copyTimer = setTimeout(() => {
        btn.textContent = defaultLabel;
        btn.classList.remove("is-copied");
      }, 1800);
    };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(applyFeedback).catch(() => {
        fallbackCopyText(text);
        applyFeedback();
      });
    } else {
      fallbackCopyText(text);
      applyFeedback();
    }
  }

  function fallbackCopyText(text) {
    try {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.left = "-9999px";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    } catch (_) {}
  }

  function buildCanonicalPayerUrl(slug) {
    const url = new URL(buildPayerRelativePath(slug), window.location.origin);
    return url.toString();
  }

  function computeReturnLabel(view, payersScope) {
    const deepCount = (state.data && state.data.payers ? state.data.payers.length : 116);
    const uniCount = (state.data && state.data.payer_universe ? state.data.payer_universe.length : 387);
    if (view === "readiness") return "← Back to ePA Readiness";
    if (view === "research") return "← Back to Research & Data";
    if (payersScope === "universe") return `← Back to All ${fmtInt(uniCount)} Organizations`;
    return `← Back to All ${deepCount} Payers`;
  }

  function resolvePayerById(rawId) {
    if (!rawId || !state.data) return null;
    const id = String(rawId).trim();
    if (!id) return null;
    if (state.indexes) {
      const directDeep = state.indexes.payerById.get(id) || state.indexes.payerByOrgId.get(id);
      if (directDeep) return { kind: "deep", payer: directDeep };
      const matchedOrg = state.indexes.orgById.get(id) || state.indexes.orgByPid.get(id);
      if (matchedOrg) {
        if (matchedOrg.pid) {
          const linkedDeep = state.indexes.payerById.get(matchedOrg.pid);
          if (linkedDeep) return { kind: "deep", payer: linkedDeep };
        }
        return { kind: "registry", org: matchedOrg };
      }
      return null;
    }
    const payers = state.data.payers || [];
    const universe = state.data.payer_universe || [];
    const directDeep = payers.find((p) => p.payer_id === id || p.org_id === id);
    if (directDeep) return { kind: "deep", payer: directDeep };
    const matchedOrg = universe.find((u) => u.id === id || u.pid === id);
    if (matchedOrg) {
      if (matchedOrg.pid) {
        const linkedDeep = payers.find((p) => p.payer_id === matchedOrg.pid);
        if (linkedDeep) return { kind: "deep", payer: linkedDeep };
      }
      return { kind: "registry", org: matchedOrg };
    }
    return null;
  }

  function enterDossierShell(slug, kind, titleName, opts = {}) {
    if (!state.dossierOpen) {
      const returnView = opts.defaultReturnView || state.activeView || "payers";
      const returnScope = opts.defaultReturnScope || state.payersScope || "audited";
      const scrollY = opts.initialLoad ? 0 : window.scrollY;
      state.dossierReturn = {
        view: returnView,
        payersScope: returnScope,
        scrollY,
        label: computeReturnLabel(returnView, returnScope),
      };
    }

    state.dossierOpen = true;
    state.dossierSlug = slug;
    state.dossierKind = kind;
    document.title = `${titleName} | Open Lantern for Payers`;

    if (!opts.fromPopstate && !opts.inPlace) {
      const nextHref = buildPayerRelativePath(slug);
      if (opts.replaceUrl) {
        history.replaceState({ dossier: slug }, "", nextHref);
      } else {
        history.pushState({ dossier: slug }, "", nextHref);
      }
    }

    const highlightView = (state.dossierReturn && state.dossierReturn.view) || "payers";
    $$(".nav-tab[data-view]").forEach((btn) => {
      const isMatch = btn.dataset.view === highlightView;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-selected", String(isMatch));
    });

    $$(".view-panel").forEach((panel) => {
      const isDossier = panel.id === "view-dossier";
      panel.hidden = !isDossier;
      panel.classList.toggle("active", isDossier);
    });

    if (!opts.inPlace) {
      window.scrollTo({ top: 0, behavior: "instant" });
    }
  }

  function formatAmpersandList(items = []) {
    const clean = [...new Set((items || []).map((s) => String(s || "").trim()).filter(Boolean))];
    if (clean.length === 0) return "";
    if (clean.length === 1) return clean[0];
    if (clean.length === 2) return `${clean[0]} & ${clean[1]}`;
    return `${clean.slice(0, -1).join(", ")} & ${clean[clean.length - 1]}`;
  }

  function formatCompactUmPill(vendors = []) {
    if (!vendors || !vendors.length) return { label: "None Disclosed", compacted: false };
    const stripParens = (s) =>
      String(s || "")
        .replace(/\s*\([^)]*\)\s*/g, " ")
        .replace(/\s+/g, " ")
        .trim();
    if (vendors.length === 1) {
      const raw = String(vendors[0]).trim();
      if (raw.length <= 18) return { label: raw, compacted: false };
      const stripped = stripParens(raw);
      if (stripped && stripped.length <= 18) return { label: stripped, compacted: true };
      return { label: "1 Vendor", compacted: true };
    }
    const firstClean = stripParens(vendors[0]);
    const extra = vendors.length - 1;
    const candidate = `${firstClean} +${extra}`;
    if (firstClean && candidate.length <= 18) {
      return { label: candidate, compacted: true };
    }
    return { label: `${vendors.length} Vendors`, compacted: true };
  }

  function renderHeaderAliasesHtml(rawAliases, displayName) {
    const normStr = (s) =>
      String(s || "")
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, " ")
        .trim();
    const dnNorm = normStr(displayName);
    const dnTokens = new Set(dnNorm.split(" ").filter(Boolean));
    const dnCompact = dnNorm.replace(/\s+/g, "");
    const seenCompact = new Set();
    const unique = [];

    (rawAliases || []).forEach((raw) => {
      const trimmed = String(raw || "").trim();
      if (!trimmed) return;
      const an = normStr(trimmed);
      if (!an) return;
      const anCompact = an.replace(/\s+/g, "");
      if (seenCompact.has(anCompact)) return;
      const containedInTitle =
        an === dnNorm ||
        dnTokens.has(an) ||
        (an.length >= 3 && ` ${dnNorm} `.includes(` ${an} `)) ||
        (anCompact.length >= 6 && dnCompact.includes(anCompact));
      if (containedInTitle) return;
      seenCompact.add(anCompact);
      unique.push(trimmed);
    });

    if (!unique.length) return "";
    const maxInline = 4;
    const visible = unique.slice(0, maxInline).join(" · ");
    const remaining = unique.length - maxInline;
    if (remaining <= 0) {
      return `<div class="dossier-aliases-line" title="${esc(unique.join(", "))}"><span class="dossier-aliases-prefix">Also known as:</span> ${esc(visible)}</div>`;
    }
    return `
      <div class="dossier-aliases-wrap">
        <div class="dossier-aliases-line" title="${esc(unique.join(", "))}">
          <span class="dossier-aliases-prefix">Also known as:</span> ${esc(visible)}
          <button type="button" class="dossier-aliases-more" id="dossier-aliases-toggle" aria-expanded="false" aria-controls="dossier-aliases-full">+${remaining} more</button>
        </div>
        <div class="dossier-aliases-full" id="dossier-aliases-full" hidden>
          ${unique.map((al) => `<span class="dossier-alias-chip">${esc(al)}</span>`).join("")}
        </div>
      </div>`;
  }

  /* Centered Editorial Payer Dossier (Deep Audited) */
  function openPayerDrawer(p, opts = {}) {
    if (!p) return;
    const shell = $("#dossier-shell");
    if (!shell) return;

    enterDossierShell(p.payer_id, "deep", p.display_name, opts);

    const epa = p.epa_depth || {};
    const wf = epa.workflows || {};
    const tracked = state.payerMix.includes(p.payer_id);
    const issueUrl = buildCorrectRecordUrl(p);
    const matchedUni = ((state.data && state.data.payer_universe) || []).find((u) => u.pid === p.payer_id) || null;

    const verdictInput = mapPayerToVerdictInput(p);
    const verdictText = buildEpaVerdict(verdictInput);
    const livePaHubs = extractLivePaHubs(p);
    const allLiveHubs = Array.isArray(p.intermediary_hubs) ? p.intermediary_hubs : [];
    const nonPaHubs = allLiveHubs.filter((h) => !h.prior_auth);
    const hubSignal = getHubSignal(p.payer_id);
    const umVendors = verdictInput.umVendors;
    const hasCptList = verdictInput.hasCptList;

    const sc = Number(p.open_lantern_score ?? (matchedUni ? matchedUni.score : 0)) || 0;
    const tierCls = sc >= 60 ? "tier-high" : sc >= 30 ? "tier-mid" : sc > 0 ? "tier-low" : "tier-zero";
    const scoreBreakdown = computeScoreBreakdown(p, matchedUni);

    // Header subtitle: State(s) · Regulated lives · Segment / Programs
    const footprintStr =
      epa.footprint_label ||
      ((epa.states || []).length ? epa.states.join(", ") : "United States");
    const livesStr =
      p.regulated_enrollment > 0
        ? `${fmtInt(p.regulated_enrollment)} regulated lives`
        : p.enrollment_basis || "";
    const mandatedLobs = Array.isArray(epa.mandated_lobs) ? epa.mandated_lobs : [];
    const programStr = mandatedLobs.length
      ? formatAmpersandList(mandatedLobs)
      : p.segment || "";
    const subtitleParts = [footprintStr, livesStr, programStr].filter(Boolean);

    const aliasesHtml = renderHeaderAliasesHtml(
      (epa.aliases && epa.aliases.length ? epa.aliases : p.plan_aliases) || [],
      p.display_name
    );

    // Section 1 right-column KPI values
    const deadlineShort = formatDeadlineShort(p.compliance_calendar);
    const deadlineFull = p.compliance_calendar || "Jan 1, 2027";
    const publicSpecsVal =
      verdictInput.portalTier === "open_specs"
        ? `${verdictInput.workflowCount} / 4 Workflows`
        : verdictInput.portalTier === "preview"
        ? "Portal Preview"
        : "Undisclosed";
    const hubKpiVal = livePaHubs.length
      ? livePaHubs.map((h) => h.name).join(" · ")
      : "None Found";

    // Section 2: Da Vinci FHIR ePA Workflows source pill (strictly portal documentation state)
    const wfSourceLabel =
      verdictInput.portalTier === "open_specs"
        ? verdictInput.secondaryDomain
          ? `API Portal (${verdictInput.secondaryDomain})`
          : "Public Developer Portal"
        : verdictInput.portalTier === "preview"
        ? "Portal Preview"
        : "No Public Portal Specs";

    const epaIgVersions = (epa && typeof epa.epa_ig_versions === "object" && epa.epa_ig_versions) || {};
    const wfShortLabels = {
      crd: "CRD",
      dtr: "DTR",
      pas_submit: "PAS",
      pas_updates_push: "PAS Sub",
    };
    const disclosedIgParts = Object.entries(epaIgVersions)
      .filter(([, ver]) => ver)
      .map(([k, ver]) => `${wfShortLabels[k] || k} ${ver}`);
    const disclosedIgSummary = disclosedIgParts.length ? disclosedIgParts.join(" · ") : "";

    const workflowBoxesHtml = DA_VINCI_WORKFLOWS.map((item) => {
      const st = wf[item.key];
      const igVer = epaIgVersions[item.key];
      const boxTitle = igVer ? ` title="Disclosed IG version: ${esc(igVer)}"` : "";
      let pillLabel = "Undisclosed";
      let pillTone = "tone-neutral";
      if (st === "documented_ig") {
        pillLabel = "Open Spec ✓";
        pillTone = "tone-ok";
      } else if (st === "documented_auth_gated") {
        pillLabel = "Published (Auth-Gated)";
        pillTone = "tone-ok";
      } else if (st === "inquire_only") {
        pillLabel = "Polling Only ($inquire)";
        pillTone = "tone-warn";
      } else if (st === "preview_hub") {
        pillLabel = "Preview";
        pillTone = "tone-warn";
      } else if (st === "coming_soon") {
        pillLabel = "Coming Soon";
        pillTone = "tone-warn";
      } else if (st === "partial_deferred") {
        pillLabel = "Partial";
        pillTone = "tone-warn";
      }
      return `
        <div class="dossier-wf-box"${boxTitle}>
          <div class="dossier-wf-name">${esc(item.title)}</div>
          <div class="dossier-wf-sub">${esc(item.subtitle)}</div>
          <div class="dossier-wf-foot">
            <span class="dossier-pill ${pillTone}">${esc(pillLabel)}</span>
          </div>
        </div>`;
    }).join("");

    // Section 3 Left Card — How to Connect
    const directPortalPill =
      verdictInput.portalTier === "open_specs"
        ? verdictInput.hasAuthGated
          ? {
              label: "Auth-Gated",
              tone: "tone-warn",
              sub: verdictInput.secondaryDomain
                ? `Published on ${verdictInput.secondaryDomain} (OAuth2 Bearer required before /metadata)`
                : "Da Vinci FHIR docs published behind OAuth2 Bearer gateway",
            }
          : {
              label: "Published",
              tone: "tone-ok",
              sub: [
                verdictInput.secondaryDomain
                  ? `Standalone Da Vinci FHIR docs on ${verdictInput.secondaryDomain}`
                  : "Standalone Da Vinci FHIR docs",
                disclosedIgSummary,
              ]
                .filter(Boolean)
                .join(" · "),
            }
        : verdictInput.portalTier === "preview"
        ? {
            label: "Preview",
            tone: "tone-warn",
            sub: disclosedIgSummary
              ? `Preview or coming soon on developer portal · ${disclosedIgSummary}`
              : "Preview or coming soon on developer portal",
          }
        : { label: "Undisclosed", tone: "tone-neutral", sub: "No standalone Da Vinci FHIR docs published" };

    let hubConnect = {
      label: "No Signal",
      tone: "tone-neutral",
      sub: "Not listed on Availity PA or OnyxOS",
    };
    if (livePaHubs.length) {
      const label = livePaHubs.map((h) => h.name).join(" · ");
      const subParts = livePaHubs.map((h) => {
        if (h.id === "availity") return "Availity CMS-0057-F PA roster (rolling H1 2027)";
        if (h.id === "onyx-safhir") return "OnyxOS / Safhir active ePA roster";
        return h.name;
      });
      hubConnect = {
        label,
        tone: "tone-ok",
        sub: subParts.join("; "),
      };
    } else if (nonPaHubs.length) {
      const nonPaNames = formatAmpersandList(
        nonPaHubs.map((h) =>
          h.hub_id === "availity"
            ? "Availity"
            : h.hub_id === "onyx-safhir"
            ? "OnyxOS / Safhir"
            : h.hub_name || h.hub_id
        )
      );
      hubConnect = {
        label: "No PA Signal",
        tone: "tone-neutral",
        sub: `Listed on ${nonPaNames} for Provider/P2P only (no PA)`,
      };
    }

    let ehrConnect = {
      label: "None Found",
      tone: "tone-neutral",
      sub: "No public EHR rollout or early adopter signal",
    };
    if (p.live_ehr_signal) {
      const shortEhr = String(p.live_ehr_signal).replace(/\s*\([^)]*\)\s*$/, "").trim();
      ehrConnect = {
        label: shortEhr,
        tone: "tone-ok",
        sub: `${p.live_ehr_signal}${p.cms_early_adopter ? " · CMS Early Adopter" : ""}`,
      };
    } else if (p.cms_early_adopter) {
      ehrConnect = {
        label: "Early Adopter",
        tone: "tone-warn",
        sub: "CMS Health Tech Ecosystem ePA Early Adopter",
      };
    } else if (hubSignal && hubSignal.channel === "payer_bulletin") {
      ehrConnect = {
        label: "Bulletin",
        tone: "tone-warn",
        sub: `${hubSignal.partner || "Provider bulletin"} — specs pending`,
      };
    }

    // Section 3 Right Card — Where ePA Breaks Down
    const compactUm = formatCompactUmPill(umVendors);
    const umRow = verdictInput.umUnifiedOnFhir
      ? {
          label: "Unified on FHIR",
          tone: "tone-ok",
          sub:
            epa.delegated_um_carveouts ||
            "Delegated medical and specialty UM unified behind payer FHIR ePA gateway",
          title:
            epa.delegated_um_carveouts ||
            "Delegated medical and specialty UM unified behind payer FHIR ePA gateway",
        }
      : umVendors.length
      ? {
          label: compactUm.label,
          tone: "tone-warn",
          sub:
            compactUm.compacted || umVendors.length > 1
              ? `${umVendors.join(", ")} — specialty PA may bypass payer FHIR API`
              : "Specialty PA may bypass payer FHIR API",
          title: epa.delegated_um_carveouts || umVendors.join(", "),
        }
      : {
          label: "None Disclosed",
          tone: "tone-neutral",
          sub:
            epa.delegated_um_carveouts && !/^undisclosed/i.test(epa.delegated_um_carveouts)
              ? epa.delegated_um_carveouts
              : "No delegated specialty UM vendor disclosed",
          title: epa.delegated_um_carveouts || "",
        };

    const cptRow = hasCptList
      ? {
          label: "Published",
          tone: "tone-ok",
          sub: epa.specialty_procedure_disclosure || "Machine-readable FHIR CPT list published",
          title: epa.specialty_procedure_disclosure || "",
        }
      : {
          label: "Undisclosed",
          tone: "tone-warn",
          sub: "No FHIR PA procedure list published",
          title: epa.specialty_procedure_disclosure || "No machine-readable FHIR CPT list disclosed",
        };

    // INTENTIONAL OVERRIDE OF MOCKUP: Regulated Plan Scope (moved Plan-Net API to bottom provenance bar)
    const rawLobScope = String(epa.lob_scope_disclosure || "").trim();
    const isLobUndisclosed = !rawLobScope || /^undisclosed/i.test(rawLobScope);
    const isLobGated = /^gated/i.test(rawLobScope);
    let planScopeRow;
    if (!isLobUndisclosed && !isLobGated) {
      planScopeRow = {
        label: verdictInput.portalTier === "open_specs" ? "Disclosed" : "Preview Scope",
        tone: verdictInput.portalTier === "open_specs" ? "tone-ok" : "tone-warn",
        sub: rawLobScope,
        title: rawLobScope,
      };
    } else if (isLobGated) {
      planScopeRow = {
        label: "Gated",
        tone: "tone-warn",
        sub: rawLobScope,
        title: rawLobScope,
      };
    } else {
      planScopeRow = {
        label: "Undisclosed",
        tone: "tone-neutral",
        sub: mandatedLobs.length
          ? `Mandated: ${mandatedLobs.join(", ")} (not scoped in ePA docs)`
          : "Lines of business not disclosed in public ePA docs",
        title: rawLobScope || "Undisclosed in public ePA docs",
      };
    }
    const hasFfmQhpLob = mandatedLobs.some((l) => /ffm|qhp/i.test(l));
    if (hasFfmQhpLob && /QHP excl\./i.test(String(p.enrollment_basis || ""))) {
      planScopeRow.sub += " · Enrollment count reflects MA + Medicaid MCO; FFM QHP also in CMS-0057-F scope.";
    }

    // Bottom Provenance & Action Bar
    const auditDateStr = formatAuditDate(p.probed_at_utc || (state.data && state.data.generated_at_utc));
    const hasShaArchive = Boolean(
      p.metadata_sha256 ||
        p.smoke_sha256 ||
        allLiveHubs.some((h) => h.payer_list_sha256)
    );
    const planNetStatusShort = formatPlanNetStatusShort(p);
    const resPills = (state.data.plannet_resources || [])
      .map((r) => {
        const ok = p.resource_matrix && p.resource_matrix[r];
        return `<span class="res-pill ${ok ? "present" : "missing"}">${ok ? "✓" : "–"} ${esc(r)}</span>`;
      })
      .join("");

    const backLabel = (state.dossierReturn && state.dossierReturn.label) || computeReturnLabel("payers", "audited");

    shell.innerHTML = `
      <div class="dossier-top-nav">
        <button type="button" class="dossier-back-btn" id="dossier-back-btn">${esc(backLabel)}</button>
      </div>

      <header class="dossier-header">
        <div class="dossier-header-main">
          <h1 class="dossier-title">${esc(p.display_name)}</h1>
          <p class="dossier-subtitle">${esc(subtitleParts.join(" · "))}</p>
          ${aliasesHtml}
        </div>
        <div class="dossier-header-actions">
          <button type="button" class="btn btn-outline btn-sm dossier-copy-link-btn" id="dossier-copy-link-btn">Copy Link</button>
          <button type="button" class="btn btn-outline btn-sm track-btn ${tracked ? "tracked" : ""}" id="dossier-watchlist-btn" aria-pressed="${tracked}">
            ${tracked ? "✓ Watching" : "+ Add to Watchlist"}
          </button>
        </div>
      </header>

      <!-- SECTION 1: SINGLE VERDICT CARD -->
      <section class="surface-card dossier-verdict-card" aria-label="CMS-0057-F ePA Readiness Verdict">
        <div class="dossier-verdict-left">
          <div class="dossier-micro-label">CMS-0057-F ePA READINESS</div>
          <div class="dossier-score-display tabular">
            <span class="dossier-score-num">${sc}</span><span class="dossier-score-denom"> / 100</span>
          </div>
          <div class="dossier-score-bar" role="progressbar" aria-valuenow="${sc}" aria-valuemin="0" aria-valuemax="100" aria-label="Readiness score ${sc} out of 100">
            <span class="dossier-score-fill ${tierCls}" style="width:${sc}%"></span>
          </div>
          <button type="button" class="dossier-score-toggle" id="dossier-score-toggle" aria-expanded="false" aria-controls="dossier-score-breakdown">
            How is this scored?
          </button>
          <p class="dossier-verdict-copy">${esc(verdictText)}</p>
        </div>
        <div class="dossier-verdict-right">
          <div class="dossier-kv-row" title="${esc(deadlineFull)}">
            <span class="dossier-kv-label">CMS Deadline</span>
            <span class="dossier-kv-value tabular">${esc(deadlineShort)}</span>
          </div>
          <div class="dossier-kv-row">
            <span class="dossier-kv-label">Public ePA Specs</span>
            <span class="dossier-kv-value tabular">${esc(publicSpecsVal)}</span>
          </div>
          <div class="dossier-kv-row">
            <span class="dossier-kv-label">Intermediary Hub</span>
            <span class="dossier-kv-value">${esc(hubKpiVal)}</span>
          </div>
        </div>
      </section>

      <!-- INLINE COLLAPSIBLE 100-POINT RUBRIC BREAKDOWN (COLLAPSED BY DEFAULT) -->
      <section class="surface-card dossier-rubric-card" id="dossier-score-breakdown" hidden aria-label="100-Point Readiness Score Breakdown">
        <div class="dossier-rubric-head">
          <span class="dossier-micro-label">DETERMINISTIC 100-POINT RUBRIC BREAKDOWN</span>
          <span class="muted-caption">70 pts CMS-0057-F ePA · 30 pts FHIR Baseline &amp; Portal</span>
        </div>
        ${renderScoreBreakdownHtml(scoreBreakdown)}
      </section>

      <!-- SECTION 2: DA VINCI FHIR ePA WORKFLOWS CARD -->
      <section class="surface-card dossier-workflows-card" aria-label="Da Vinci FHIR ePA Workflows">
        <div class="dossier-card-head">
          <h2 class="dossier-card-title">Da Vinci FHIR ePA Workflows</h2>
          <span class="dossier-source-pill">${esc(wfSourceLabel)}</span>
        </div>
        <div class="dossier-wf-grid">
          ${workflowBoxesHtml}
        </div>
      </section>

      <!-- SECTION 3: TWO BALANCED SIDE-BY-SIDE CARDS -->
      <div class="dossier-two-col">
        <section class="surface-card dossier-detail-card" aria-label="How to Connect">
          <h2 class="dossier-card-title">How to Connect</h2>
          <div class="dossier-row-list">
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Direct Portal Specs</div>
                <div class="dossier-detail-sub">${esc(directPortalPill.sub)}</div>
              </div>
              <span class="dossier-pill ${directPortalPill.tone}">${esc(directPortalPill.label)}</span>
            </div>
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Intermediary Hubs</div>
                <div class="dossier-detail-sub">${esc(hubConnect.sub)}</div>
              </div>
              <span class="dossier-pill ${hubConnect.tone}">${esc(hubConnect.label)}</span>
            </div>
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">EHR &amp; CMS Signals</div>
                <div class="dossier-detail-sub">${esc(ehrConnect.sub)}</div>
              </div>
              <span class="dossier-pill ${ehrConnect.tone}">${esc(ehrConnect.label)}</span>
            </div>
          </div>
        </section>

        <section class="surface-card dossier-detail-card" aria-label="Where ePA Breaks Down">
          <h2 class="dossier-card-title">Where ePA Breaks Down</h2>
          <div class="dossier-row-list">
            <div class="dossier-detail-row" title="${esc(umRow.title)}">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Delegated UM Carve-Outs</div>
                <div class="dossier-detail-sub">${esc(umRow.sub)}</div>
              </div>
              <span class="dossier-pill dossier-pill-compact ${umRow.tone}">${esc(umRow.label)}</span>
            </div>
            <div class="dossier-detail-row" title="${esc(cptRow.title)}">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Machine-Readable CPT List</div>
                <div class="dossier-detail-sub">${esc(cptRow.sub)}</div>
              </div>
              <span class="dossier-pill ${cptRow.tone}">${esc(cptRow.label)}</span>
            </div>
            <div class="dossier-detail-row" title="${esc(planScopeRow.title)}">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Regulated Plan Scope</div>
                <div class="dossier-detail-sub">${esc(planScopeRow.sub)}</div>
              </div>
              <span class="dossier-pill ${planScopeRow.tone}">${esc(planScopeRow.label)}</span>
            </div>
            ${
              verdictInput.specCaveats && verdictInput.specCaveats.length
                ? `<div class="dossier-detail-row" title="${esc(epa.spec_caveat_notes || verdictInput.specCaveats.join(", "))}">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Spec &amp; Gateway Caveats</div>
                <div class="dossier-detail-sub">${esc(epa.spec_caveat_notes || verdictInput.specCaveats.join(" · "))}</div>
              </div>
              <span class="dossier-pill tone-warn">Caveats (${verdictInput.specCaveats.length})</span>
            </div>`
                : ""
            }
          </div>
        </section>
      </div>

      <!-- BOTTOM PROVENANCE & ACTION BAR -->
      <footer class="dossier-provenance-bar" aria-label="Audit Provenance and Actions">
        <div class="dossier-provenance-meta">
          <span>Audited ${esc(auditDateStr)}</span>
          ${hasShaArchive ? `<span aria-hidden="true">·</span><span>SHA-256 archived</span>` : ""}
          <span aria-hidden="true">·</span>
          <button type="button" class="dossier-plannet-trigger" id="dossier-plannet-toggle" aria-expanded="false" aria-controls="dossier-plannet-panel" title="${esc(p.posture_reason || p.access_posture_label || "")}">
            Plan-Net API: ${esc(planNetStatusShort)} <span class="dossier-caret" aria-hidden="true">▾</span>
          </button>
        </div>
        <div class="dossier-provenance-actions">
          ${p.developer_portal_url ? `<a class="btn btn-primary btn-sm" href="${esc(safeHttpUrl(p.developer_portal_url))}" target="_blank" rel="noopener">Developer Portal &nearr;</a>` : ""}
          ${epa.evidence_url ? `<a class="btn btn-outline btn-sm" href="${esc(safeHttpUrl(epa.evidence_url))}" target="_blank" rel="noopener">Primary Evidence &nearr;</a>` : ""}
          <button type="button" class="btn btn-outline btn-sm" id="btn-download-report-card">JSON &darr;</button>
          <a class="dossier-correct-link" href="${esc(issueUrl)}" target="_blank" rel="noopener">Correct This Payer &rarr;</a>
        </div>
      </footer>

      <!-- LIGHTWEIGHT COLLAPSIBLE PLAN-NET PROBE DETAILS (COLLAPSED BY DEFAULT) -->
      <section class="surface-card dossier-plannet-panel" id="dossier-plannet-panel" hidden aria-label="Plan-Net Directory API Telemetry">
        <div class="dossier-plannet-head">
          <div>
            <div class="dossier-micro-label">DA VINCI PDEX PLAN-NET DIRECTORY TELEMETRY</div>
            <div class="dossier-detail-sub">${esc(p.posture_reason || p.access_posture_label || "Live FHIR R4 directory probe")}</div>
          </div>
          ${postureBadge(p.access_posture)}
        </div>
        <div class="dossier-plannet-grid">
          <div class="dossier-plannet-stat">
            <span class="dossier-kv-label">/metadata HTTP</span>
            <span class="mono">${p.metadata_http_status ?? (p.access_posture === "U" ? "Not Cataloged" : "Portal-Gated")}${p.metadata_latency_ms != null ? ` (${p.metadata_latency_ms} ms)` : ""}</span>
          </div>
          <div class="dossier-plannet-stat">
            <span class="dossier-kv-label">Live Search / Pagination</span>
            <span class="mono">HTTP ${p.smoke_http_status ?? "—"} · ${esc(p.pagination_status || "—")}</span>
          </div>
          <div class="dossier-plannet-stat">
            <span class="dossier-kv-label">FHIR Server</span>
            <span class="mono">${esc(p.software_name || "Undisclosed")}${p.fhir_version ? ` (FHIR ${esc(p.fhir_version)})` : ""}</span>
          </div>
          <div class="dossier-plannet-stat">
            <span class="dossier-kv-label">SHA-256 Digest</span>
            <span class="mono">${esc(p.metadata_sha256 ? p.metadata_sha256.slice(0, 20) + "…" : "—")}</span>
          </div>
        </div>
        ${resPills ? `<div class="pill-grid">${resPills}</div>` : ""}
        <div class="dossier-url">
          <div class="url-copy-row">
            <span><strong>Base URL:</strong> ${esc(p.plannet_base_url || "Not yet cataloged")}</span>
            ${p.plannet_base_url ? `<button type="button" class="btn btn-outline btn-sm" id="btn-copy-plannet-url">Copy</button>` : ""}
          </div>
        </div>
      </section>
    `;

    const backBtn = $("#dossier-back-btn");
    if (backBtn) backBtn.addEventListener("click", () => closePayerDrawer());

    const correctLink = $("#view-dossier .dossier-correct-link");
    if (correctLink) {
      correctLink.addEventListener("click", (e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        openCorrectRecordModal(p);
      });
    }

    const copyLinkBtn = $("#dossier-copy-link-btn");
    if (copyLinkBtn) {
      copyLinkBtn.addEventListener("click", () => {
        copyTextWithFeedback(buildCanonicalPayerUrl(p.payer_id), copyLinkBtn, "Copy Link", "Copied ✓");
      });
    }

    const watchlistBtn = $("#dossier-watchlist-btn");
    if (watchlistBtn) {
      watchlistBtn.addEventListener("click", () => {
        togglePayerMix(p.payer_id);
        const nowTracked = state.payerMix.includes(p.payer_id);
        watchlistBtn.classList.toggle("tracked", nowTracked);
        watchlistBtn.setAttribute("aria-pressed", String(nowTracked));
        watchlistBtn.textContent = nowTracked ? "✓ Watching" : "+ Add to Watchlist";
      });
    }

    const scoreToggleBtn = $("#dossier-score-toggle");
    const scoreBreakdownEl = $("#dossier-score-breakdown");
    if (scoreToggleBtn && scoreBreakdownEl) {
      scoreToggleBtn.addEventListener("click", () => {
        const willShow = scoreBreakdownEl.hidden;
        scoreBreakdownEl.hidden = !willShow;
        scoreToggleBtn.setAttribute("aria-expanded", String(willShow));
        scoreToggleBtn.textContent = willShow ? "Hide score breakdown" : "How is this scored?";
      });
    }

    const aliasesToggle = $("#dossier-aliases-toggle");
    const aliasesFull = $("#dossier-aliases-full");
    if (aliasesToggle && aliasesFull) {
      const origLabel = aliasesToggle.textContent;
      aliasesToggle.addEventListener("click", () => {
        const willShow = aliasesFull.hidden;
        aliasesFull.hidden = !willShow;
        aliasesToggle.setAttribute("aria-expanded", String(willShow));
        aliasesToggle.textContent = willShow ? "Hide aliases" : origLabel;
      });
    }

    const planNetToggle = $("#dossier-plannet-toggle");
    const planNetPanel = $("#dossier-plannet-panel");
    if (planNetToggle && planNetPanel) {
      planNetToggle.addEventListener("click", () => {
        const willShow = planNetPanel.hidden;
        planNetPanel.hidden = !willShow;
        planNetToggle.setAttribute("aria-expanded", String(willShow));
        planNetToggle.classList.toggle("is-open", willShow);
      });
    }

    const copyPlanNetBtn = $("#btn-copy-plannet-url");
    if (copyPlanNetBtn && p.plannet_base_url) {
      copyPlanNetBtn.addEventListener("click", () => {
        copyTextWithFeedback(p.plannet_base_url, copyPlanNetBtn, "Copy", "Copied ✓");
      });
    }

    const dlBtn = $("#btn-download-report-card");
    if (dlBtn) {
      dlBtn.addEventListener("click", () => downloadOrgReportCardJson(matchedUni, p));
    }
  }

  /* Centered Editorial Payer Dossier (Registry-Only Organization from 387-Org Directory) */
  function openUniverseReportCardDrawer(org, opts = {}) {
    if (!org) return;
    if (org.pid) {
      const deep = (state.data.payers || []).find((x) => x.payer_id === org.pid);
      if (deep) {
        openPayerDrawer(deep, opts);
        return;
      }
    }

    const shell = $("#dossier-shell");
    if (!shell) return;

    enterDossierShell(org.id, "registry", org.name, opts);

    const issueUrl = buildCorrectRecordUrl(org);
    const regPaHubs = [];
    if (org.av_pa) regPaHubs.push("Availity PA");
    if (org.ox_pa) regPaHubs.push("OnyxOS / Safhir");
    const regNonPaHubs = [];
    if (!org.av_pa && (org.av_prv || org.av_p2p)) regNonPaHubs.push("Availity (Non-PA)");
    if (!org.ox_pa && (org.ox_prv || org.ox_p2p)) regNonPaHubs.push("OnyxOS (Non-PA)");
    const verdictText = buildEpaVerdict({
      isDeepAudited: false,
      hubNames: regPaHubs,
      hasVerifiedFhir: org.status === "verified_fhir",
    });
    const statesList = Array.isArray(org.states) ? org.states : [];
    const statesStr = statesList.length
      ? statesList.length <= 6
        ? statesList.join(", ")
        : `${statesList.slice(0, 5).join(", ")} +${statesList.length - 5} states`
      : org.ffs
      ? "State Medicaid Agency"
      : "United States";
    const livesStr =
      org.enr > 0
        ? `${fmtInt(org.enr)} regulated lives`
        : org.enr_basis || (org.ffs ? "State Medicaid FFS" : "");
    const progsList = Array.isArray(org.progs) ? org.progs : [];
    const subtitleParts = [statesStr, livesStr, formatAmpersandList(progsList)].filter(Boolean);
    const aliasesHtml = renderHeaderAliasesHtml(org.aliases || [], org.name);

    const deadlineShort = formatDeadlineShort(org.cal);
    const uniTotal = (state.data && state.data.payer_universe ? state.data.payer_universe.length : 387);
    const snapshotDate = formatAuditDate(state.data && state.data.generated_at_utc);

    // Enrollment breakdown
    const enrParts = [];
    if (org.ma > 0) enrParts.push(`MA: ${fmtInt(org.ma)}`);
    if (org.mco > 0) enrParts.push(`Medicaid MCO: ${fmtInt(org.mco)}`);
    const enrSub = enrParts.length
      ? `${enrParts.join(" · ")}${org.enr_basis && org.enr_basis.includes("QHP excl.") ? " (QHP excl.)" : ""}`
      : org.enr_basis || (org.ffs ? "State Medicaid FFS agency (not in MA/MCO count)" : "Not reported in MA/MCO enrollment files");

    // SMA & QHP signals
    let smaQhpPill = { label: "Directory Tracked", tone: "tone-neutral" };
    const smaQhpNotes = [];
    if (org.ffs) {
      smaQhpPill = { label: "SMA Registry", tone: "tone-ok" };
      smaQhpNotes.push("State Medicaid Agency (CMS FFS directory)");
    }
    if (org.qhp_ok) {
      smaQhpPill = { label: "QHP JSON Live", tone: "tone-ok" };
      smaQhpNotes.push("PY2027 QHP machine-readable index HTTP 200");
    } else if (progsList.includes("FFM QHP")) {
      smaQhpNotes.push("Listed in CMS FFM QHP directory");
    }
    if (org.smart) {
      smaQhpNotes.push("SMART-on-FHIR discovery HTTP 200");
    }
    if (!smaQhpNotes.length) {
      smaQhpNotes.push("Tracked via CMS MA / Medicaid MCO / QHP enrollment registries");
    }

    let regHubRow;
    if (regPaHubs.length) {
      regHubRow = {
        label: regPaHubs.join(" · "),
        tone: "tone-ok",
        sub: org.sig || `Active PA listing on ${regPaHubs.join(" & ")}`,
      };
    } else if (regNonPaHubs.length) {
      regHubRow = {
        label: "Non-PA Hub Only",
        tone: "tone-neutral",
        sub: `Listed on ${regNonPaHubs.join(" & ")} (no PA API listed)`,
      };
    } else {
      regHubRow = {
        label: "No Signal",
        tone: "tone-neutral",
        sub: "Not listed on Availity PA or OnyxOS rosters",
      };
    }

    // Automated FHIR / HTTP probe row
    let probeRow;
    if (org.http != null) {
      const okHttp = org.http >= 200 && org.http < 300;
      const metaParts = [
        `HTTP ${org.http}`,
        org.lat != null ? `${org.lat} ms` : null,
        org.fver ? `FHIR ${org.fver}` : null,
        org.sw || null,
        org.res > 0 ? `${org.res} resources` : null,
      ].filter(Boolean);
      probeRow = {
        label: okHttp ? `HTTP ${org.http}` : `HTTP ${org.http}`,
        tone: okHttp ? "tone-ok" : "tone-warn",
        sub: metaParts.join(" · "),
      };
    } else if (org.fhir_url) {
      probeRow = {
        label: "URL Cataloged",
        tone: "tone-neutral",
        sub: org.fhir_url,
      };
    } else {
      probeRow = {
        label: "Not Probed",
        tone: "tone-neutral",
        sub: "No public unauthenticated FHIR endpoint linked yet",
      };
    }

    // EHR / Early Adopter row
    let regEhrRow;
    if (org.ehr) {
      regEhrRow = {
        label: String(org.ehr).replace(/\s*\([^)]*\)\s*$/, "").trim(),
        tone: "tone-ok",
        sub: `${org.ehr}${org.ea ? " · CMS Early Adopter" : ""}`,
      };
    } else if (org.ea) {
      regEhrRow = {
        label: "Early Adopter",
        tone: "tone-warn",
        sub: "CMS Health Tech Ecosystem ePA Early Adopter",
      };
    } else {
      regEhrRow = {
        label: "None Found",
        tone: "tone-neutral",
        sub: "No public EHR rollout or early adopter signal",
      };
    }

    const backLabel = (state.dossierReturn && state.dossierReturn.label) || computeReturnLabel("payers", "universe");

    shell.innerHTML = `
      <div class="dossier-top-nav">
        <button type="button" class="dossier-back-btn" id="dossier-back-btn">${esc(backLabel)}</button>
      </div>

      <header class="dossier-header">
        <div class="dossier-header-main">
          <h1 class="dossier-title">${esc(org.name)}</h1>
          <p class="dossier-subtitle">${esc(subtitleParts.join(" · "))}</p>
          ${aliasesHtml}
        </div>
        <div class="dossier-header-actions">
          <button type="button" class="btn btn-outline btn-sm dossier-copy-link-btn" id="dossier-copy-link-btn">Copy Link</button>
        </div>
      </header>

      <!-- SECTION 1: REGISTRY VERDICT CARD (NO EMPTY 0/100 SCORECARD) -->
      <section class="surface-card dossier-verdict-card" aria-label="CMS-0057-F Registry Status">
        <div class="dossier-verdict-left">
          <div class="dossier-micro-label">CMS-0057-F DIRECTORY RECORD</div>
          <div class="dossier-registry-badges">
            <span class="dossier-pill tone-neutral">Registry Record (Not Deep-Audited)</span>
            ${org.sig ? `<span class="dossier-pill tone-ok">${esc(org.sig)}</span>` : ""}
          </div>
          <p class="dossier-verdict-copy">${esc(verdictText)}</p>
        </div>
        <div class="dossier-verdict-right">
          <div class="dossier-kv-row" title="${esc(org.cal || "Jan 1, 2027")}">
            <span class="dossier-kv-label">CMS Deadline</span>
            <span class="dossier-kv-value tabular">${esc(deadlineShort)}</span>
          </div>
          <div class="dossier-kv-row">
            <span class="dossier-kv-label">Directory Rank</span>
            <span class="dossier-kv-value tabular">#${fmtInt(org.r)} of ${fmtInt(uniTotal)}</span>
          </div>
          <div class="dossier-kv-row">
            <span class="dossier-kv-label">Intermediary Hub</span>
            <span class="dossier-kv-value">${esc(regPaHubs.length ? regPaHubs.join(" · ") : "None Found")}</span>
          </div>
        </div>
      </section>

      <!-- SECTION 2: TWO BALANCED SIDE-BY-SIDE CARDS (NO EMPTY WORKFLOW GRID) -->
      <div class="dossier-two-col">
        <section class="surface-card dossier-detail-card" aria-label="CMS Universe and Program Scope">
          <h2 class="dossier-card-title">CMS Universe &amp; Program Scope</h2>
          <div class="dossier-row-list">
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Regulated Programs</div>
                <div class="dossier-detail-sub">${esc(progsList.join(" · ") || "—")}</div>
              </div>
              <span class="dossier-pill tone-neutral">${esc(progsList.length ? `${progsList.length} ${progsList.length === 1 ? "Program" : "Programs"}` : "Registry")}</span>
            </div>
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Federal Enrollment</div>
                <div class="dossier-detail-sub">${esc(enrSub)}</div>
              </div>
              <span class="dossier-pill tone-neutral tabular">${esc(org.enr > 0 ? `${fmtCompactLives(org.enr)} lives` : org.ffs ? "State FFS" : "Exchange")}</span>
            </div>
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">SMA &amp; QHP Signals</div>
                <div class="dossier-detail-sub">${esc(smaQhpNotes.join(" · "))}</div>
              </div>
              <span class="dossier-pill ${smaQhpPill.tone}">${esc(smaQhpPill.label)}</span>
            </div>
          </div>
        </section>

        <section class="surface-card dossier-detail-card" aria-label="Automated Endpoint and Hub Signals">
          <h2 class="dossier-card-title">Automated Endpoint &amp; Hub Signals</h2>
          <div class="dossier-row-list">
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">Intermediary Hubs</div>
                <div class="dossier-detail-sub">${esc(regHubRow.sub)}</div>
              </div>
              <span class="dossier-pill ${regHubRow.tone}">${esc(regHubRow.label)}</span>
            </div>
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">FHIR / HTTP Probe</div>
                <div class="dossier-detail-sub">${esc(probeRow.sub)}</div>
              </div>
              <span class="dossier-pill ${probeRow.tone}">${esc(probeRow.label)}</span>
            </div>
            <div class="dossier-detail-row">
              <div class="dossier-detail-text">
                <div class="dossier-detail-name">EHR &amp; Early Adopter</div>
                <div class="dossier-detail-sub">${esc(regEhrRow.sub)}</div>
              </div>
              <span class="dossier-pill ${regEhrRow.tone}">${esc(regEhrRow.label)}</span>
            </div>
          </div>
        </section>
      </div>

      <!-- BOTTOM PROVENANCE & ACTION BAR -->
      <footer class="dossier-provenance-bar" aria-label="Registry Provenance and Actions">
        <div class="dossier-provenance-meta">
          <span>Registry snapshot ${esc(snapshotDate)}</span>
          <span aria-hidden="true">·</span>
          <span>CMS-0057-F Universe #${fmtInt(org.r)}</span>
          ${
            org.fhir_url
              ? `<span aria-hidden="true">·</span>
                 <button type="button" class="dossier-plannet-trigger" id="dossier-plannet-toggle" aria-expanded="false" aria-controls="dossier-plannet-panel">
                   FHIR Endpoint <span class="dossier-caret" aria-hidden="true">▾</span>
                 </button>`
              : ""
          }
        </div>
        <div class="dossier-provenance-actions">
          ${org.portal_url ? `<a class="btn btn-primary btn-sm" href="${esc(safeHttpUrl(org.portal_url))}" target="_blank" rel="noopener">Official Portal &nearr;</a>` : ""}
          <button type="button" class="btn btn-outline btn-sm" id="btn-download-report-card">JSON &darr;</button>
          <a class="dossier-correct-link" href="${esc(issueUrl)}" target="_blank" rel="noopener">Correct This Payer &rarr;</a>
        </div>
      </footer>

      ${
        org.fhir_url
          ? `<section class="surface-card dossier-plannet-panel" id="dossier-plannet-panel" hidden aria-label="Cataloged FHIR Endpoint">
              <div class="dossier-url">
                <div class="url-copy-row">
                  <span><strong>FHIR Base URL:</strong> ${esc(org.fhir_url)}</span>
                  <button type="button" class="btn btn-outline btn-sm" id="btn-copy-plannet-url">Copy</button>
                </div>
                ${org.sw ? `<div><strong>FHIR Platform:</strong> ${esc(org.sw)}</div>` : ""}
              </div>
            </section>`
          : ""
      }
    `;

    const backBtn = $("#dossier-back-btn");
    if (backBtn) backBtn.addEventListener("click", () => closePayerDrawer());

    const correctLink = $("#view-dossier .dossier-correct-link");
    if (correctLink) {
      correctLink.addEventListener("click", (e) => {
        if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
        e.preventDefault();
        openCorrectRecordModal(org);
      });
    }

    const copyLinkBtn = $("#dossier-copy-link-btn");
    if (copyLinkBtn) {
      copyLinkBtn.addEventListener("click", () => {
        copyTextWithFeedback(buildCanonicalPayerUrl(org.id), copyLinkBtn, "Copy Link", "Copied ✓");
      });
    }

    const aliasesToggle = $("#dossier-aliases-toggle");
    const aliasesFull = $("#dossier-aliases-full");
    if (aliasesToggle && aliasesFull) {
      const origLabel = aliasesToggle.textContent;
      aliasesToggle.addEventListener("click", () => {
        const willShow = aliasesFull.hidden;
        aliasesFull.hidden = !willShow;
        aliasesToggle.setAttribute("aria-expanded", String(willShow));
        aliasesToggle.textContent = willShow ? "Hide aliases" : origLabel;
      });
    }

    const planNetToggle = $("#dossier-plannet-toggle");
    const planNetPanel = $("#dossier-plannet-panel");
    if (planNetToggle && planNetPanel) {
      planNetToggle.addEventListener("click", () => {
        const willShow = planNetPanel.hidden;
        planNetPanel.hidden = !willShow;
        planNetToggle.setAttribute("aria-expanded", String(willShow));
        planNetToggle.classList.toggle("is-open", willShow);
      });
    }

    const copyPlanNetBtn = $("#btn-copy-plannet-url");
    if (copyPlanNetBtn && org.fhir_url) {
      copyPlanNetBtn.addEventListener("click", () => {
        copyTextWithFeedback(org.fhir_url, copyPlanNetBtn, "Copy", "Copied ✓");
      });
    }

    const dlBtn = $("#btn-download-report-card");
    if (dlBtn) {
      dlBtn.addEventListener("click", () => downloadOrgReportCardJson(org, null));
    }
  }

  function closePayerDrawer(opts = {}) {
    if (!state.dossierOpen) return;
    const ret = state.dossierReturn || { view: "payers", payersScope: "audited", scrollY: 0 };
    state.dossierOpen = false;
    state.dossierSlug = null;
    state.dossierKind = null;
    state.dossierReturn = null;

    document.title = DEFAULT_PAGE_TITLE;

    const targetView = ["readiness", "payers", "research"].includes(ret.view) ? ret.view : "payers";
    state.activeView = targetView;

    if (targetView === "payers" && ret.payersScope) {
      state.payersScope = ret.payersScope;
      $$("#payers-scope-tabs .seg-btn").forEach((b) => {
        const isMatch = b.dataset.payersScope === ret.payersScope;
        b.classList.toggle("active", isMatch);
        b.setAttribute("aria-selected", String(isMatch));
      });
      const audPanel = $("#payers-audited-panel");
      const uniPanel = $("#payers-universe-panel");
      if (audPanel) audPanel.hidden = ret.payersScope !== "audited";
      if (uniPanel) uniPanel.hidden = ret.payersScope !== "universe";
    }
    ensureViewRendered(targetView);

    $$(".nav-tab[data-view]").forEach((btn) => {
      const isMatch = btn.dataset.view === targetView;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-selected", String(isMatch));
    });

    $$(".view-panel").forEach((panel) => {
      const isMatch = panel.id === `view-${targetView}`;
      panel.hidden = !isMatch;
      panel.classList.toggle("active", isMatch);
    });

    if (!opts.fromPopstate) {
      const url = new URL(window.location.href);
      if (extractPayerSlugFromLocation(url)) {
        url.searchParams.delete("payer");
        const nextHref = SITE_ROOT + (url.search || "") + `#${targetView}`;
        history.pushState({ view: targetView }, "", nextHref);
      }
    }

    if (!opts.skipScrollRestore) {
      const targetY = Number(ret.scrollY) || 0;
      window.requestAnimationFrame(() => {
        window.scrollTo({ top: targetY, behavior: "instant" });
      });
    }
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
    if (state.renderedViews.epa) renderEpaView();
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
    const csvEsc = csvCell;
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

  /* US State Helpers & Geographic Choropleth Map (Albers USA) */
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

  function stateChoroplethTier(total) {
    if (total >= 14) return "tier-4";
    if (total >= 11) return "tier-3";
    if (total >= 8) return "tier-2";
    return "tier-1";
  }

  function updateMapCallout(hoverCode = null) {
    const el = $("#us-map-callout");
    if (!el || !state.data) return;
    const target = hoverCode || (state.selectedState !== "ALL" ? state.selectedState : null);
    if (!target) {
      el.innerHTML = `Select any state on the map below to view monitored health plans active in that market.`;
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

  const SMALL_LABEL_STATES = new Set(["WV", "SC", "IN", "ME", "LA", "MS", "AL", "KY", "VA", "TN", "AR", "HI"]);
  const MOBILE_COMPACT_STATES = ["VT", "NH", "MA", "RI", "CT", "NJ", "DE", "MD", "DC", "HI"];

  function renderUsGeoMap() {
    const mapEl = $("#us-geo-map");
    if (!mapEl || !state.data || !state.usMapGeo) return;

    const geo = state.usMapGeo;
    const geoStates = geo.states || {};
    const [pillW, pillH] = geo.calloutSize || [52, 30];
    const halfW = pillW / 2;
    const halfH = pillH / 2;

    const entries = getUsStates()
      .map(([code, name]) => {
        const g = geoStates[code];
        if (!g) return null;
        const counts = statePayerCounts(code);
        return {
          code,
          name,
          geo: g,
          counts,
          tier: stateChoroplethTier(counts.total),
          isSelected: state.selectedState === code,
        };
      })
      .filter(Boolean);

    // Update legend range dynamically
    const rangeEl = $("#us-map-scale-range");
    if (rangeEl && entries.length) {
      const totals = entries.map((e) => e.counts.total);
      rangeEl.textContent = `${Math.min(...totals)}–${Math.max(...totals)}`;
    }

    // Paint selected state last within polygon layer so its border stays crisp and unclipped
    const orderedEntries = [...entries].sort((a, b) => Number(a.isSelected) - Number(b.isSelected));

    const polygonMarkup = orderedEntries
      .map(({ code, name, geo: g, counts, tier, isSelected }) => {
        const selCls = isSelected ? " selected" : "";
        const tip = `${name} (${code}): ${counts.total} monitored payers (${counts.regional} regional, ${counts.national} national).`;
        const dcDot = code === "DC" ? `<circle class="us-dc-dot" cx="828" cy="268" r="5" />` : "";
        const hiPad =
          code === "HI"
            ? `<rect class="us-hit-pad" x="212" y="522" width="124" height="82" rx="8" />`
            : "";

        if (g.callout) {
          // Compact Northeast / Mid-Atlantic state: geographic shape synced with its callout badge
          return `<g class="us-state-poly-group ${tier}${selCls}" data-state-poly="${code}" aria-hidden="true">
            <title>${esc(tip)}</title>
            <path class="us-state-shape" d="${g.d}" />
            ${dcDot}
          </g>`;
        }

        const smCls = SMALL_LABEL_STATES.has(code) ? " label-sm" : "";
        return `<g class="us-state-group ${tier}${selCls}" data-state="${code}" role="button" tabindex="0" aria-label="${esc(tip)}" aria-pressed="${isSelected}">
          <title>${esc(tip)}</title>
          ${hiPad}
          <path class="us-state-shape" d="${g.d}" />
          <text class="us-state-label${smCls}" x="${g.lx}" y="${g.ly}">${code}</text>
        </g>`;
      })
      .join("");

    const calloutEntries = entries.filter((e) => e.geo.callout);
    const linesMarkup = calloutEntries
      .map(({ code, geo: g, isSelected }) => {
        const { px, py, ax, ay } = g.callout;
        const selCls = isSelected ? " selected" : "";
        let points;
        if (code === "VT" || code === "NH") {
          // Vertical-elbow leader from northern New England pills down to state
          points = `${px},${py + halfH} ${px},${py + halfH + 10} ${ax},${ay}`;
        } else {
          // Clean horizontal-elbow leader from state coast out to Atlantic callout column
          const elbowX = px - halfW - 14;
          points = `${ax},${ay} ${elbowX},${py} ${px - halfW},${py}`;
        }
        return `<polyline class="us-callout-line${selCls}" data-state-line="${code}" points="${points}" />`;
      })
      .join("");

    const calloutPillsMarkup = calloutEntries
      .map(({ code, name, geo: g, counts, tier, isSelected }) => {
        const { px, py } = g.callout;
        const selCls = isSelected ? " selected" : "";
        const tip = `${name} (${code}): ${counts.total} monitored payers (${counts.regional} regional, ${counts.national} national).`;
        return `<g class="us-state-group ${tier}${selCls}" data-state="${code}" role="button" tabindex="0" aria-label="${esc(tip)}" aria-pressed="${isSelected}">
          <title>${esc(tip)}</title>
          <rect class="us-callout-pill" x="${px - halfW}" y="${py - halfH}" width="${pillW}" height="${pillH}" rx="7" />
          <text class="us-callout-label" x="${px}" y="${py}">${code}</text>
        </g>`;
      })
      .join("");

    mapEl.innerHTML = `
      <svg class="us-geo-svg" viewBox="${esc(geo.viewBox || "10 12 1018 598")}" xmlns="http://www.w3.org/2000/svg" aria-hidden="false">
        <g class="us-map-insets" aria-hidden="true">
          <path class="us-map-inset-rule" d="M 18 452 L 204 452 L 204 602" />
          <path class="us-map-inset-rule" d="M 212 518 L 336 518 L 336 602" />
        </g>
        <g class="us-states-layer">${polygonMarkup}</g>
        <g class="us-leaders-layer" aria-hidden="true">${linesMarkup}</g>
        <g class="us-callouts-layer">${calloutPillsMarkup}</g>
      </svg>
    `;

    const setHoverState = (code, active) => {
      const targets = mapEl.querySelectorAll(
        `[data-state="${code}"], [data-state-poly="${code}"], [data-state-line="${code}"]`
      );
      targets.forEach((el) => el.classList.toggle("is-hovered", active));
      updateMapCallout(active ? code : null);
    };

    const bindInteractive = (el, st) => {
      el.addEventListener("mouseenter", () => setHoverState(st, true));
      el.addEventListener("mouseleave", () => setHoverState(st, false));
      el.addEventListener("focus", () => setHoverState(st, true));
      el.addEventListener("blur", () => setHoverState(st, false));
      el.addEventListener("click", () => {
        setSelectedState(state.selectedState === st ? "ALL" : st);
      });
      el.addEventListener("keydown", (e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          setSelectedState(state.selectedState === st ? "ALL" : st);
        }
      });
    };

    mapEl.querySelectorAll("[data-state]").forEach((el) => bindInteractive(el, el.dataset.state));
    mapEl.querySelectorAll("[data-state-poly]").forEach((el) => bindInteractive(el, el.dataset.statePoly));

    // Mobile quick-tap strip for compact Northeast / Mid-Atlantic states & Hawaii
    const compactEl = $("#us-mobile-compact-strip");
    if (compactEl) {
      compactEl.innerHTML = `
        <div class="us-mobile-compact-label">Quick-tap East Coast &amp; inset markets</div>
        <div class="us-mobile-compact-pills">
          ${MOBILE_COMPACT_STATES.map((code) => {
            const counts = statePayerCounts(code);
            const tier = stateChoroplethTier(counts.total);
            const isSel = state.selectedState === code;
            const tip = `${stateNameFor(code)} (${code}): ${counts.total} monitored payers.`;
            return `<button type="button" class="us-compact-pill ${tier}${isSel ? " selected" : ""}" data-compact-state="${code}" aria-label="${esc(tip)}" aria-pressed="${isSel}">${code}</button>`;
          }).join("")}
        </div>
      `;
      compactEl.querySelectorAll("[data-compact-state]").forEach((btn) => {
        const st = btn.dataset.compactState;
        btn.addEventListener("click", () => {
          setSelectedState(state.selectedState === st ? "ALL" : st);
        });
      });
    }

    updateMapCallout(null);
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
      const aliases = p._aliases || [...(epa.aliases || []), ...(p.plan_aliases || [])];
      const aliasesL = p._aliasesLower || aliases.map((a) => String(a).toLowerCase());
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
        const dn = p._displayLower != null ? p._displayLower : p.display_name.toLowerCase();
        const po = p._parentLower != null ? p._parentLower : (p.parent_org || "").toLowerCase();
        const pid = p._idLower != null ? p._idLower : p.payer_id.toLowerCase();
        let aliasStarts = null;
        let aliasHit = null;
        for (let i = 0; i < aliasesL.length; i++) {
          if (aliasesL[i].startsWith(q)) {
            aliasStarts = aliases[i];
            break;
          }
          if (!aliasHit && aliasesL[i].includes(q)) {
            aliasHit = aliases[i];
          }
        }
        if (aliasStarts) aliasHit = aliasStarts;
        const um = p._umLower != null ? p._umLower : (epa.delegated_um_carveouts || "").toLowerCase();
        const fp = p._fpLower != null ? p._fpLower : (epa.footprint_label || "").toLowerCase();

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
        const nameL = o._nameLower != null ? o._nameLower : (o.name || "").toLowerCase();
        const idL = o._idLower != null ? o._idLower : (o.id || "").toLowerCase();
        const aliases = o.aliases || [];
        const aliasesL = o._aliasesLower || aliases.map((a) => String(a).toLowerCase());
        let aliasStarts = null;
        let aliasHit = null;
        for (let i = 0; i < aliasesL.length; i++) {
          if (aliasesL[i].startsWith(q)) {
            aliasStarts = aliases[i];
            break;
          }
          if (!aliasHit && aliasesL[i].includes(q)) {
            aliasHit = aliases[i];
          }
        }
        if (aliasStarts) aliasHit = aliasStarts;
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
    renderUsGeoMap();
    renderTopPayers();
    renderStateResults();
    renderPayerMix();
  }

  function setSelectedState(stCode) {
    state.selectedState = stCode || "ALL";
    const sel = $("#find-state-select");
    if (sel) sel.value = state.selectedState;
    renderUsGeoMap();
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

  function comparePayers(a, b, sortCol, sortDir, defaultCompare = null) {
    if (sortCol === "default" && typeof defaultCompare === "function") {
      return defaultCompare(a, b);
    }
    const postureSpecs = (state.data && state.data.domain_schema && state.data.domain_schema.postures) || {};
    const postureRank = (code) => {
      if (postureSpecs[code] && postureSpecs[code].rank != null) return postureSpecs[code].rank;
      return ({ A3: 4, A2: 3, A1: 2, A0: 1, U: 0 })[code] ?? 0;
    };
    const tierScore = (p) => {
      const tier = (p.epa_depth || {}).disclosure_tier;
      if (tier === "fhir_documented") return 400 + epaReadinessScore((p.epa_depth || {}).workflows);
      if (tier === "preview_documented") return 300 + epaReadinessScore((p.epa_depth || {}).workflows);
      if (getHubSignal(p.payer_id)) return 200;
      if (tier === "delegated_only") return 100;
      return 0;
    };
    const dir = sortDir === "asc" ? 1 : -1;

    if (sortCol === "name") {
      return dir * a.display_name.localeCompare(b.display_name);
    }
    if (sortCol === "posture") {
      const diff = postureRank(a.access_posture) - postureRank(b.access_posture);
      return diff !== 0 ? dir * diff : a.display_name.localeCompare(b.display_name);
    }
    if (sortCol === "score") {
      const sa = Number(a.open_lantern_score) || 0;
      const sb = Number(b.open_lantern_score) || 0;
      return sa !== sb ? dir * (sa - sb) : a.display_name.localeCompare(b.display_name);
    }
    if (sortCol === "latency") {
      const la = a.metadata_latency_ms != null ? a.metadata_latency_ms : 999999;
      const lb = b.metadata_latency_ms != null ? b.metadata_latency_ms : 999999;
      return dir * (la - lb) || a.display_name.localeCompare(b.display_name);
    }
    const ta = tierScore(a);
    const tb = tierScore(b);
    return ta !== tb ? dir * (ta - tb) : a.display_name.localeCompare(b.display_name);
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

    const defaultStateOrder = (a, b) =>
      (isRegionalMatch(b, st) ? 1 : 0) - (isRegionalMatch(a, st) ? 1 : 0) ||
      ((a.epa_depth || {}).top_rank || 99) - ((b.epa_depth || {}).top_rank || 99);

    const matching = state.data.payers
      .filter((p) => payerMatchesState(p, st))
      .sort((a, b) => comparePayers(a, b, state.stateSortCol, state.stateSortDir, defaultStateOrder));

    const regionalCount = matching.filter((p) => isRegionalMatch(p, st)).length;
    const nationalCount = matching.length - regionalCount;
    const qhpRow = ((state.data.federal_context || {}).qhp_mr_puf_by_state || []).find((r) => r.state === st);
    const qhpNote = qhpRow ? ` · ${fmtInt(qhpRow.unique_issuers)} ACA QHP issuers` : "";

    const sortIndFor = (col) =>
      state.stateSortCol === col ? (state.stateSortDir === "asc" ? "↑" : "↓") : "";
    const ariaSortFor = (col) =>
      state.stateSortCol === col ? (state.stateSortDir === "asc" ? "ascending" : "descending") : "none";

    wrap.innerHTML = `
      <div class="state-results-head">
        <div>
          <div class="state-results-title">${matching.length} Payers in ${esc(stateNameFor(st))} (${esc(st)})</div>
          <div class="state-results-sub">${regionalCount} regional + ${nationalCount} national${qhpNote} · Click any row for full dossier</div>
        </div>
      </div>
      <div class="state-list-scroll">
        <table class="data-table sortable-table" id="state-results-table">
          <thead>
            <tr>
              <th aria-sort="${ariaSortFor("name")}">
                <button type="button" class="sort-btn ${state.stateSortCol === "name" ? "is-sorted" : ""}" data-state-sort-col="name">Health Plan <span class="sort-ind">${sortIndFor("name")}</span></button>
              </th>
              <th aria-sort="${ariaSortFor("epa")}">
                <button type="button" class="sort-btn ${state.stateSortCol === "epa" ? "is-sorted" : ""}" data-state-sort-col="epa">Portal ePA <span class="sort-ind">${sortIndFor("epa")}</span></button>
              </th>
              <th class="num" aria-sort="${ariaSortFor("score")}">
                <button type="button" class="sort-btn sort-num ${state.stateSortCol === "score" ? "is-sorted" : ""}" data-state-sort-col="score">Score <span class="sort-ind">${sortIndFor("score")}</span></button><button type="button" class="th-info-tip score-info-btn" data-explain-score title="Explain Open Lantern Readiness Score (0–100)" aria-label="Explain Open Lantern Readiness Score">?</button>
              </th>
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
                const umVendorsShort = extractUmVendors(epa).join(", ");
                const umSubHtml =
                  epa.delegated_um_mapped_on_fhir === true
                    ? `<div class="payer-seg-sub" title="${esc(epa.delegated_um_carveouts || "Delegated medical/specialty UM unified behind payer FHIR API")}">UM Posture: Unified on FHIR</div>`
                    : umVendorsShort
                    ? `<div class="payer-seg-sub" title="Delegated Utilization Management (specialty prior-auth vendors)">PA Vendors: ${esc(umVendorsShort)}</div>`
                    : "";
                const hub = getHubSignal(p.payer_id);
                const hubSub = hub
                  ? `<div style="margin-top:4px"><span class="wf-badge wf-rx" title="${esc(hub.note)}">${esc(hub.shortLabel)}</span></div>`
                  : "";
                return `
                <tr class="clickable" data-payer-row="${esc(p.payer_id)}">
                  <td>
                    <div class="payer-name-cell">${esc(p.display_name)} ${tag}</div>
                    ${umSubHtml}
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

    wrap.querySelectorAll("[data-state-sort-col]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const col = btn.dataset.stateSortCol;
        if (state.stateSortCol === col) {
          state.stateSortDir = state.stateSortDir === "asc" ? "desc" : "asc";
        } else {
          state.stateSortCol = col;
          state.stateSortDir = col === "name" ? "asc" : "desc";
        }
        renderStateResults();
      });
    });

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

    const payersBar = $("#payers-watchlist-bar");
    if (payersBar) {
      payersBar.hidden = trackedPayers.length === 0 && state.epaTierFilter !== "watchlist";
      const cntSpan = $("#payers-watchlist-count");
      if (cntSpan) cntSpan.textContent = String(trackedPayers.length);
      const filterBtn = $("#btn-payers-filter-watchlist");
      if (filterBtn) {
        const totalAudited = (state.data && state.data.payers ? state.data.payers.length : 116);
        filterBtn.textContent = state.epaTierFilter === "watchlist" ? `Show All ${totalAudited}` : `View Watchlist (${trackedPayers.length})`;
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
          state.payerMix = ["uhc-optum", "centene", "elevance-anthem", "humana", "aetna"];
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
    cancelRaf("epaSearch");
    state.renderedViews.epa = true;

    const noteEl = $("#epa-methodology-note");
    if (noteEl) noteEl.textContent = audit.methodology_statement;

    const wfGrid = $("#epa-workflows-grid");
    if (wfGrid && !wfGrid.children.length) {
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
      } else if (state.epaTierFilter === "undisclosed") {
        if (hub || epa.disclosure_tier === "fhir_documented" || epa.disclosure_tier === "preview_documented") return false;
      } else if (state.epaTierFilter !== "ALL" && epa.disclosure_tier !== state.epaTierFilter) {
        return false;
      }
      if (state.postureFilter === "OPEN") {
        if (p.access_posture !== "A3" && p.access_posture !== "A2") return false;
      } else if (state.postureFilter !== "ALL" && p.access_posture !== state.postureFilter) {
        return false;
      }
      if (q) {
        const hay =
          p._epaSearchHay ||
          `${p.display_name} ${p.parent_org} ${(epa.aliases || []).join(" ")} ${(epa.states || []).join(" ")} ${hub ? `${hub.shortLabel} ${hub.partner} ${hub.note}` : ""} ${epa.delegated_um_carveouts || ""} ${epa.evidence_notes || ""} ${epa.disclosure_tier_label || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    filtered.sort((a, b) => comparePayers(a, b, state.epaSortCol, state.epaSortDir));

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
            state.payerMix = ["uhc-optum", "centene", "elevance-anthem", "humana", "aetna"];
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

  /* View 2B: Full CMS-0057-F Regulated US Payer Universe */
  function openRegistryOrgModal(org) {
    if (!org) return;
    const issueUrl = buildCorrectRecordUrl(org, {
      correction_type: "Deep Audit / Public Portal URL",
      details: `CMS-0057-F Universe Org: ${org.name} (Rank #${org.r})\nPrograms: ${(org.progs || []).join(", ")}\nRegulated MA + Medicaid MCO lives: ${fmtInt(org.enr)}\n\nPlease share the payer's public Plan-Net or CMS-0057-F developer portal URL:`,
    });
    const avApis = [];
    if (org.av_pa) avApis.push("Prior Auth");
    if (org.av_prv) avApis.push("Provider Access");
    if (org.av_p2p) avApis.push("Payer-to-Payer");
    const auditedCount = state.data && state.data.payers ? state.data.payers.length : 116;

    openModal(
      `${org.name} — Federal Registry Record`,
      `
        <div class="dossier-kv" style="margin-bottom:14px">
          <div class="kv-item"><div class="kv-k">Universe Rank &amp; Tier</div><div class="kv-v mono">#${org.r} · Registry Tracked (Federal)</div></div>
          <div class="kv-item"><div class="kv-k">Total Regulated Lives</div><div class="kv-v mono">${org.enr > 0 ? fmtInt(org.enr) : esc(org.enr_basis || "State FFS / Exchange")}</div></div>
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
        <p class="dossier-notes">This parent organization is tracked deterministically from CMS Monthly MA Contract Enrollment, Medicaid.gov Table 4 MCO Enrollment, CMS PY2027 QHP MR-PUF, and State Medicaid FFS agency registries. It is not yet in the ${auditedCount}-plan deep manual FHIR endpoint audit cohort.</p>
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
      "enrollment_basis",
      "programs",
      "states",
      "external_signal",
      "fhir_base_url",
      "developer_portal_url",
      "plan_aliases_sample",
    ];
    const csvEsc = csvCell;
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
          o.enr_basis || "",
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
    cancelRaf("uniSearch");
    state.renderedViews.universe = true;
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
        const hay =
          o._uniSearchHay ||
          `${o.name} ${o.id} ${(o.aliases || []).join(" ")} ${(o.progs || []).join(" ")} ${(o.states || []).join(" ")} ${o.sig || ""} ${o.cal || ""}`.toLowerCase();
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
          <a class="btn btn-outline btn-sm" href="${esc(siteAssetUrl("data/exports/cms_0057_payer_universe.parquet"))}" download>Parquet &darr;</a>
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
    state.renderedViews.matrix = true;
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
      const avDeepPaCnt = new Set(
        avPayers.filter((p) => p.prior_auth && p.matched_payer_id).map((p) => p.matched_payer_id)
      ).size;
      const prvCnt = avPayers.filter((p) => p.provider_access).length;
      const p2pCnt = avPayers.filter((p) => p.payer_to_payer).length;
      const oxPayers = (ox && ox.payers) || [];
      const oxSum = (ox && ox.summary) || {};
      const partnerScoringTreatment = (pt) => {
        const id = String(pt.hub_id || "");
        const vp = String(pt.visibility_posture || "").toLowerCase();
        if (id === "ehr-networks") {
          const ehrPts = (getScoreWeights() && getScoreWeights().live_ehr_signal) || 18;
          return `Confirmed live EHR launches scored (+${ehrPts} pts in EHR/Hub); unnamed pilots unscored`;
        }
        if (id === "bcbsa-hub") {
          return "Unscored until plan-by-plan public FHIR roster is published";
        }
        if (vp.includes("edi 278") || id === "waystar" || id === "experian-health" || id === "trizetto-ssi-inovalon") {
          return "Unscored (legacy X12 278 / portal rails, not CMS-0057-F FHIR)";
        }
        return "Unscored (partner-gated / no public CMS-0057-F payer roster)";
      };
      hubsEl.innerHTML = `
        <div class="hub-meta-strip">
          <div class="hub-meta-cell">
            <div class="hub-meta-label">Availity Gateway (${avPayers.length} Plans)</div>
            <div class="hub-meta-val">${paCnt} PA · ${avDeepPaCnt} Deep-Audited · ${prvCnt} Prov · ${p2pCnt} P2P · IP: ${esc((av && av.production_ip_status) || "TBD")}</div>
          </div>
          <div class="hub-meta-cell">
            <div class="hub-meta-label">Availity Companion Guide</div>
            <div class="hub-meta-val">v${esc((av && av.companion_guide_version) || "—")} · <a href="${esc(safeHttpUrl(av && av.payer_list_url))}" target="_blank" rel="noopener">Payer List &nearr;</a></div>
          </div>
          <div class="hub-meta-cell">
            <div class="hub-meta-label">OnyxOS / Safhir (${oxPayers.length} Prod Active)</div>
            <div class="hub-meta-val">${oxSum.prior_auth_count || 0} active ePA · ${oxSum.matched_medicaid_ffs_epa || 0} State Medicaid · ${oxSum.matched_deep_audited_epa || 0} Deep-Audited</div>
          </div>
          <div class="hub-meta-cell">
            <div class="hub-meta-label">OnyxOS / Safhir Roster</div>
            <div class="hub-meta-val">OAuth 2.0 / JWKS · <a href="${esc(safeHttpUrl((ox && ox.payer_list_url) || "https://developer.safhir.io/portal/data-providers/list"))}" target="_blank" rel="noopener">Data Providers &nearr;</a></div>
          </div>
        </div>
        <div class="table-wrap spaced-top-sm">
          <table class="data-table partner-hubs-table" id="partner-hubs-table">
            <thead>
              <tr>
                <th>Hub / Clearinghouse</th>
                <th>ePA Mechanism</th>
                <th>Public FHIR Roster</th>
                <th>Open Lantern Scoring Treatment</th>
              </tr>
            </thead>
            <tbody>
              ${partners
                .map((pt) => {
                  const hubId = pt.hub_id || String(pt.hub_name || pt.name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-");
                  const confirmedFirst = Array.isArray(pt.confirmed_payers) && pt.confirmed_payers.length ? pt.confirmed_payers[0] : "";
                  return `
              <tr data-partner-hub="${esc(hubId)}">
                <td>
                  <div class="partner-hub-name">
                    <strong>${esc(pt.hub_name || pt.name || "")}</strong>
                    ${pt.portal_url ? `<a class="signal-link partner-hub-src" href="${esc(safeHttpUrl(pt.portal_url))}" target="_blank" rel="noopener">Source &nearr;</a>` : ""}
                  </div>
                  ${pt.summary ? `<div class="payer-seg-sub partner-hub-desc">${esc(pt.summary)}</div>` : ""}
                </td>
                <td>${esc(pt.hub_type || "Partner-Gated Hub")}</td>
                <td>
                  <span class="badge badge-a0">${esc(pt.visibility_posture || "No Public Roster")}</span>
                  ${confirmedFirst ? `<div class="payer-seg-sub">${esc(confirmedFirst)}</div>` : ""}
                </td>
                <td>${esc(partnerScoringTreatment(pt))}</td>
              </tr>`;
                })
                .join("")}
            </tbody>
          </table>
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
          if (vd.key === "evolent") return /\b(evolent|nia)\b/i.test(txt);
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
        $$("#payers-scope-tabs .seg-btn").forEach((b) => {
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
    const contactEmail =
      (state.config && state.config.brand && state.config.brand.contactEmail) ||
      "info@payerlantern.org";
    const uniSum = (state.data && state.data.universe_summary && state.data.universe_summary.summary) || {};
    const deepCount = (state.data && state.data.payers ? state.data.payers.length : 116);
    const uniTotal = uniSum.total_parent_orgs || (state.data && state.data.payer_universe ? state.data.payer_universe.length : 387);
    const aliasRounded = Math.floor((uniSum.total_plan_aliases || 1500) / 100) * 100;
    const smaListed = (uniSum.live_probes && uniSum.live_probes.sma_agencies_listed) || uniSum.sma_endpoints_linked || 37;
    const rebuildPrompt = `Build "Open Lantern for Payers" — an open-source, zero-PHI tracker for US health plan CMS-0057-F electronic prior authorization (CRD, DTR, PAS) readiness and live FHIR Plan-Net telemetry, inspired by ONC Lantern.

1. Data & Multi-Surface Crawler Pipeline (Python):
   - Audit ${deepCount} major US health plans (${uniSum.deep_audited_enrollment_share_pct || 92.4}% of regulated MA + Medicaid MCO lives) across public developer portals, affiliated provider-news/bulletin websites & blogs, XML sitemaps & RSS/Atom feeds, headless Chromium thin-SPA catalogs, companion-guide/newsletter PDFs (pypdf, SHA-256 cached into a human-curated review queue), live FHIR R4 Plan-Net /metadata & search endpoints, unscored SMART-on-FHIR telemetry, and delegated UM carve-outs (Carelon, EviCore, Evolent, Cohere).
   - Scrape Availity's live CMS-0057-F Payer List and OnyxOS / Safhir's Data Providers roster, and track 9 additional clearinghouses & multi-payer hubs (BCBSA Hub, Optum Real, Cohere, Waystar, Experian Health, CoverMyMeds Medical, TriZetto/SSI/Inovalon, Rhyme/1upHealth/Opala/MCG, and Bilateral EHR Networks) without inflating FHIR scores with legacy EDI 278 lists.
   - Build a ${uniTotal}-parent-org CMS-0057-F registry (excluding Cost/PACE & SADPs) with ${aliasRounded.toLocaleString("en-US")}+ plan aliases, 56 Medicaid FFS agencies, ${smaListed} CMS SMA listed agencies, and PY2027 medical QHP MR URLs, scored via a deterministic 100-point v2 rubric (45/25/15/15) and archived with SHA-256 .meta.json sidecars, /changes/ + feed.xml, llms.txt, MCP server, and CSV/Parquet/JSON exports.

2. Static Web Explorer (HTML/CSS/JS + Cloudflare & GitHub Pages):
   - Use Newsreader + Plus Jakarta Sans + JetBrains Mono, #FAFAFA light default + #0B0F19 dark toggle, and a nautical lantern mark.
   - View 1 (ePA Readiness): Hero + live telemetry beacon SVG, 4 clickable KPI cards, 3-milestone regulatory timeline, interactive Albers USA geographic choropleth Market Lookup map (NJ default, zero hover bounce), 3-mode Telemetry Snapshot (ePA | Intermediary Hubs | Plan-Net), Top Payers table, and Signal Feed.
   - View 2 (All Payers): Searchable/sortable ${deepCount}-payer ledger with Watchlist filter chip, inline Watchlist bar + CSV export, plus Full ${uniTotal}-org Universe toggle and prerendered /payer/<slug>/ dossiers.
   - View 3 (Research & Data): News & Surveys, Intermediary Hubs & Delegated UM Landscape, 100-point Rubric & SHA-256 Provenance, and CC BY 4.0 Open Exports + Remote MCP Server.`;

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
            <div class="about-card-label">Contact Us</div>
            <div class="about-card-value">
              <a href="mailto:${esc(contactEmail)}">${esc(contactEmail)}</a>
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

    const correctionTypes =
      (state.data && state.data.domain_schema && state.data.domain_schema.correction_types) ||
      (state.config && state.config.correctionTypes) || [
        "CMS-0057-F ePA Portal / Hub Update",
        "Updated public Plan-Net FHIR Base URL",
        "New CMS-4208-F2 Bulk FHIR Publish URL",
        "Authentication / Access Posture Change",
        "Add New Health Plan to Cohort",
        "County Testbed / NPI Reconciliation Question",
        "Deep Audit / Public Portal URL",
      ];
    const correctionTypeOptionsHtml = correctionTypes
      .map((ct) => `<option value="${esc(ct)}">${esc(ct)}</option>`)
      .join("");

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
              ${correctionTypeOptionsHtml}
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
            ? `<strong>Submitted!</strong> Public triage ticket created: <a href="${esc(safeHttpUrl(data.issue_url))}" target="_blank" rel="noopener">Issue #${esc(data.issue_number)} &nearr;</a>`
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

  /* Open Data, 100-Point Scorecard Rubric & Methodology */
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

    const rubricBar = $("#rubric-weight-bar");
    const rubricBody = $("#scorecard-rubric-tbody");
    if (state.data.scorecard_rubric) {
      const rubricItems = state.data.scorecard_rubric;
      const totalPts = rubricItems.reduce((acc, c) => acc + (c.max_pts || 0), 0) || 100;
      if (rubricBar) {
        const shortLabels = {
          epa_portal: "FHIR ePA Specs",
          epa_external: "EHR & Open Hubs",
          fhir_live: "Plan-Net Baseline",
          dev_smart: "Portal & Scope",
        };
        const segCls = {
          epa_portal: "rubric-seg-epa",
          epa_external: "rubric-seg-hub",
          fhir_live: "rubric-seg-fhir",
          dev_smart: "rubric-seg-portal",
        };
        rubricBar.innerHTML = `
          <div class="rubric-bar-track" role="img" aria-label="${esc(
            rubricItems.map((c) => `${shortLabels[c.id] || c.label}: ${c.max_pts} pts`).join(", ")
          )}">
            ${rubricItems
              .map(
                (c) =>
                  `<div class="rubric-bar-seg ${segCls[c.id] || "rubric-seg-portal"}" style="flex:${c.max_pts} 1 0%" title="${esc(c.label)} (${c.max_pts} pts)"><span class="mono">${c.max_pts}</span></div>`
              )
              .join("")}
          </div>
          <div class="rubric-bar-legend">
            ${rubricItems
              .map(
                (c) =>
                  `<span class="rubric-legend-item"><span class="rubric-legend-dot ${segCls[c.id] || "rubric-seg-portal"}"></span><span>${esc(shortLabels[c.id] || c.label)}</span> <strong class="mono">${c.max_pts} pts</strong></span>`
              )
              .join("")}
          </div>
        `;
      }
      if (rubricBody) {
        rubricBody.innerHTML =
          rubricItems
            .map(
              (c) => `
          <tr>
            <td><span class="badge badge-a0">${esc(c.cat)}</span></td>
            <td class="payer-name-cell">${esc(c.label)}${c.id === "dev_smart" ? ` <span class="payer-seg-sub">(Plan-Net SMART discovery is unscored telemetry only — 0 pts)</span>` : ""}</td>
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
    }

    const pipeEl = $("#methodology-pipeline");
    if (pipeEl) {
      const totalPayers = (state.data.payers || []).length;
      const uniSum = (state.data.universe_summary && state.data.universe_summary.summary) || {};
      const lp = uniSum.live_probes || {};
      const uniTotal = uniSum.total_parent_orgs || (state.data.payer_universe || []).length || 387;
      const aliasTotal = uniSum.total_plan_aliases || 1500;
      const aliasRounded = Math.floor(aliasTotal / 100) * 100;
      const aliasDisplay = `${(aliasRounded >= 1000 ? aliasRounded : aliasTotal).toLocaleString("en-US")}+`;
      const smaListed = lp.sma_agencies_listed || uniSum.sma_endpoints_linked || 37;
      const smaValidCap = lp.sma_valid_capability_statements ?? 0;
      const smaHttp200 = lp.sma_metadata_http_200 ?? 0;
      const smaDnsFail = lp.sma_dns_failures ?? 0;
      const deepSmartProbed = lp.deep_smart_urls_probed ?? 0;
      const deepSmartSkipped = lp.deep_smart_skipped_no_url ?? 0;
      const qhpProbed = lp.qhp_mr_urls_probed ?? 0;
      const qhpValid = lp.qhp_mr_urls_valid_json ?? 0;
      const totalEvaluated = lp.total_orgs_evaluated || 0;
      const totalHttpProbed = lp.total_orgs_http_probed || 0;
      const ffsCount = uniSum.medicaid_ffs_agencies_count || 56;
      pipeEl.innerHTML = `
        <h4>How Data Is Collected, Classified &amp; Recorded</h4>
        <p class="muted-caption" style="margin:0">
          Open Lantern for Payers collects primary-source public data via automated, open-source Python scripts running every Monday morning on GitHub Actions (after overnight payer/MMIS maintenance windows close). No private login credentials, NDA-gated specs, or PHI are ever used.
        </p>

        <div class="methodology-sources-grid">
          <div class="methodology-source-box">
            <h5>1. Primary Data Sources Collected</h5>
            <ul class="clean-list">
              <li><strong>Federal Registries:</strong> Assembles CMS MA/MCO enrollment (excluding Cost/PACE), ${ffsCount} Medicaid FFS agencies, CMS's SMA Endpoint Directory (${smaListed} listed: ${smaValidCap} valid CapabilityStatements, ${smaHttp200} HTTP 200, ${smaDnsFail} DNS failures), and PY2027 QHP medical URLs into ${uniTotal} parent orgs (${aliasDisplay} aliases).</li>
              <li><strong>Live FHIR Probes:</strong> Weekly unauthenticated HTTP probes (<code>OpenLanternForPayers/0.1</code>) test ${totalPayers} Plan-Net <code>/metadata</code> and search endpoints plus ${totalHttpProbed} universe checks (${deepSmartProbed} unscored SMART checks, ${smaListed} SMA endpoints, and ${qhpValid}/${qhpProbed} valid QHP JSONs).</li>
              <li><strong>Portals, Provider News, Feeds &amp; PDFs:</strong> Multi-surface crawler scans all ${totalPayers} developer portals, mapped sister/provider-news domains &amp; blogs, XML sitemaps &amp; RSS/Atom feeds, headless Chromium thin-SPAs, and companion-guide/bulletin PDFs (<code>pypdf</code>, SHA-256 cached) into a human-curated review queue—alongside open Availity (<code>api.availity.com</code>) &amp; OnyxOS/Safhir (<code>developer.safhir.io</code>) FHIR rosters, CMS Early Adopters, and confirmed <a href="https://www.epic.com/epic/post/payers-providers-and-epic-launch-real-time-prior-authorization-checks/" target="_blank" rel="noopener">Epic CRD launches &nearr;</a>.</li>
              <li><strong>Excluded Reference (HL7 Confluence):</strong> <a href="https://confluence.hl7.org/pages/viewpage.action?pageId=161057767&amp;spaceKey=DVP&amp;title=Da%2BVinci%2BIn%2BAction%2BInteractive%2B-%2BImplementations%2BTo%2BDate" target="_blank" rel="noopener">Da Vinci Implementations Wiki &nearr;</a> is linked for transparency only and <strong>not used</strong> in data or scores because it requires a login and relies on voluntary self-reporting.</li>
              <li><strong>In Progress (CMS Preview NPD):</strong> <a href="https://directory.cms.gov/downloads" target="_blank" rel="noopener">CMS National Provider Directory Preview &nearr;</a> (Dec 10, 2026: <code>93/116</code> audited payers listed, <code>2/116</code> with ePA endpoints, zero NDH IG extensions) is examined but not used in scoring pending CMS-0062-P.</li>
            </ul>
          </div>
        </div>

        <div class="pipeline-steps-grid">
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 01 · Federal Universe</div>
            <h5>CMS Registry Assembly</h5>
            <p>Assembles CMS MA, Medicaid MCO/FFS, SMA endpoints, and PY2027 medical QHP registries into ${uniTotal} orgs (${aliasDisplay} aliases).</p>
            <span class="pipeline-step-script">build_payer_universe.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 02 · Live FHIR Probes</div>
            <h5>Unauthenticated Endpoint Testing</h5>
            <p>Runs unauthenticated async FHIR probes across ${totalPayers} Plan-Net APIs, ${smaListed} SMA endpoints, and ${qhpProbed} QHP JSON indexes.</p>
            <span class="pipeline-step-script">probe_plannet.py · probe_universe_endpoints.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 03 · Clearinghouse Hubs</div>
            <h5>Intermediary &amp; Hub Scraping</h5>
            <p>Scrapes open Availity and OnyxOS/Safhir FHIR rosters (with per-hub WAF fallback guards) and catalogs nine gated hubs.</p>
            <span class="pipeline-step-script">ingest_intermediary_hubs.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 04 · Multi-Surface Crawler</div>
            <h5>Portals, Blogs, Feeds, SPAs &amp; PDFs</h5>
            <p>Crawls portals, provider-news blogs, sitemaps, RSS/Atom feeds, Chromium SPAs, and companion-guide/bulletin PDFs into a review queue.</p>
            <span class="pipeline-step-script">audit_payer_portals.py</span>
          </div>
          <div class="pipeline-step-card">
            <div class="pipeline-step-num">Step 05 · Cryptographic Log</div>
            <h5>SHA-256 Sidecars &amp; Weekly Diffs</h5>
            <p>Writes SHA-256 <code>.meta.json</code> sidecars, appends longitudinal run snapshots, and publishes <code>/changes/</code> + <code>feed.xml</code>.</p>
            <span class="pipeline-step-script">refresh_web_dataset.py · build_changes_page.py</span>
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
          <h4>Plan-Net Access Posture (A0–A3 &amp; U)</h4>
          <ul class="clean-list">${postureList}</ul>
        </div>
        <div class="methodology-col">
          <h4>CMS-0057-F Workflow &amp; Hub Verification</h4>
          <ul class="clean-list">
            <li><strong>Public Portal Specs:</strong> Verifiable CRD, DTR, or PAS docs published on the payer's open portal.</li>
            <li><strong>Hub / EHR / Early Adopter:</strong> Open Availity or OnyxOS/Safhir PA listing, live EHR rollout, or CMS Early Adopter pledge.</li>
            <li><strong>Delegated UM Carve-Outs:</strong> Third-party specialty PA vendors (EviCore, Carelon, Evolent, TurningPoint, Optum, Cohere).</li>
          </ul>
        </div>
        <div class="methodology-col">
          <h4>Scope &amp; Provenance</h4>
          <ul class="clean-list">
            <li>Inspired by <a href="https://lantern.healthit.gov/" target="_blank" rel="noopener">ONC Lantern &nearr;</a>, bringing open FHIR telemetry to US health plans.</li>
            <li>Zero PHI; every weekly probe, hub scrape, and registry snapshot carries a SHA-256 manifest.</li>
            <li>Published under Creative Commons Attribution 4.0 International (CC BY 4.0).</li>
          </ul>
        </div>
      `;
    }

    $("#exports-tbody").innerHTML = (state.data.open_exports || [])
      .map(
        (e) => `
      <tr>
        <td class="mono"><a href="${esc(siteAssetUrl(e.path))}" download>${esc(e.filename)}</a></td>
        <td>${esc(e.format)}</td>
        <td class="num mono">${fmtInt(e.rows)}</td>
        <td class="num mono">${e.size_kb} KB</td>
      </tr>
    `
      )
      .join("");

    const mcpDeepCount = (state.data.payers || []).length || h.total_payers_audited;
    const mcpUniSum = (state.data.universe_summary && state.data.universe_summary.summary) || {};
    const mcpUniCount = mcpUniSum.total_parent_orgs || (state.data.payer_universe || []).length;
    if (mcpDeepCount) {
      $$("[data-mcp-deep-count]").forEach((el) => {
        el.textContent = String(mcpDeepCount);
      });
    }
    if (mcpUniCount) {
      $$("[data-mcp-uni-count]").forEach((el) => {
        el.textContent = String(mcpUniCount);
      });
    }

    const provRows = state.data.provenance_manifest || [];
    const provCountEl = $("#prov-row-count");
    if (provCountEl) provCountEl.textContent = String(provRows.length);
    const provTbody = $("#provenance-tbody");
    if (provTbody) {
      provTbody.innerHTML = provRows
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
    }

    const snapIso = state.data.telemetry_snapshot_utc || state.data.generated_at_utc;
    const dt = snapIso ? snapIso.replace("T", " ").replace("Z", " UTC") : "—";
    const footerMeta = $("#footer-meta");
    if (footerMeta) {
      footerMeta.innerHTML = `<strong>Open Lantern for Payers</strong> · Snapshot ${esc(dt)} · ${h.total_payers_audited} US Health Plans · ${h.total_provenance_artifacts} SHA-256 Artifacts · CC BY 4.0`;
    }
  }

  /* View 3: Research KPI Strip */
  function renderResearchKpiStrip() {
    const strip = $("#research-kpi-strip");
    if (!strip || !state.data) return;

    const sum = (state.data.epa_audit && state.data.epa_audit.summary) || {};
    const h = state.data.headline || {};
    const totalPayers = h.total_payers_audited || (state.data.payers || []).length || 116;
    const fhirDocs = sum.fhir_docs_published != null ? sum.fhir_docs_published : 4;
    const hubActiveCount = getHubAnnouncedPayers().length;

    const hubsSum = state.data.hubs_summary || {};
    const openHubs = hubsSum.hubs || [];
    const partnerHubs = hubsSum.partner_gated_intermediaries || [];
    const totalTrackedHubs = openHubs.length + partnerHubs.length;
    const av = openHubs.find((x) => x.hub_id === "availity") || null;
    const ox = openHubs.find((x) => x.hub_id === "onyx-safhir") || null;
    const avPaCount = av ? ((av.summary && av.summary.prior_auth_count) ?? (av.payers || []).filter((p) => p.prior_auth).length) : 0;
    const oxPaCount = ox ? ((ox.summary && ox.summary.prior_auth_count) ?? (ox.payers || []).filter((p) => p.prior_auth).length) : 0;

    const cards = [
      {
        id: "research-open-specs",
        label: "Open FHIR ePA Specs",
        value: `${fhirDocs} <span class="kpi-denom">of ${totalPayers}</span>`,
        context: `Deep-audited plans · +${hubActiveCount} with active hub, EHR, or CMS Early Adopter signals.`,
      },
      {
        id: "research-cms-npd",
        label: "CMS Preview NPD (Dec 2026)",
        value: `2 <span class="kpi-denom">of ${totalPayers}</span>`,
        context: "Populate FHIR ePA endpoints (UHC/Optum & Aetna); 93 of 116 listed in Preview NPD.",
      },
      {
        id: "research-open-hubs",
        label: "Open FHIR Hub Rosters",
        value: `${openHubs.length} <span class="kpi-denom">of ${totalTrackedHubs || 11}</span>`,
        context: `Tracked hubs · Availity (${avPaCount} PA) & OnyxOS/Safhir (${oxPaCount} ePA) open; ${partnerHubs.length} partner-gated.`,
      },
      {
        id: "research-wedi",
        label: "Industry Readiness (WEDI)",
        value: `10%`,
        context: "Report full readiness · 52% expect online portal reliance (WEDI Oct 2026 survey).",
      },
    ];

    strip.innerHTML = cards
      .map(
        (c) => `
      <div class="kpi-card research-kpi-card" data-research-kpi="${esc(c.id)}">
        <span class="kpi-label">${esc(c.label)}</span>
        <div class="kpi-value">${c.value}</div>
        <p class="kpi-context">${esc(c.context)}</p>
      </div>`
      )
      .join("");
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
    const uniSum = (state.data && state.data.universe_summary && state.data.universe_summary.summary) || {};
    const universeTotal = uniSum.total_parent_orgs || (state.data && state.data.payer_universe ? state.data.payer_universe.length : 387);
    const totalPayers = payers.length || 116;
    const summaryText = tpl(article.summary, { universeTotal, totalPayers });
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
    const linkLabel = article.excludedFromData
      ? (article.linkLabel ? esc(article.linkLabel) : "External Ref (Login Required) &nearr;")
      : (article.linkLabel ? esc(article.linkLabel) : "Source &nearr;");
    const idAttr = compact ? "" : ` id="signal-${esc(article.id)}"`;
    const copyBtnHtml = compact
      ? ""
      : `<button type="button" class="signal-copy-btn" data-copy-signal="${esc(article.id)}" aria-label="Copy link to ${esc(article.title)}">Copy link</button>`;

    return `
      <article class="signal-card"${idAttr} data-signal-id="${esc(article.id)}">
        <div class="signal-meta">
          <span class="badge ${badgeCls}">${esc(article.categoryLabel)}</span>
          <div class="signal-meta-right">
            <span class="signal-date">${esc(article.dateLabel)}</span>
            ${copyBtnHtml}
          </div>
        </div>
        <div class="signal-source">${esc(article.source)}</div>
        <h3 class="signal-title">
          <a href="${esc(safeHttpUrl(article.url))}" target="_blank" rel="noopener">${esc(article.title)} &nearr;</a>
        </h3>
        <p class="signal-summary">${esc(summaryText)}</p>
        <div class="signal-footer">
          <div class="signal-payer-chips">${chipsHtml}${extraCount}</div>
          <a class="signal-link" href="${esc(safeHttpUrl(article.url))}" target="_blank" rel="noopener">${linkLabel}</a>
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
    container.querySelectorAll("[data-copy-signal]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const sid = btn.dataset.copySignal;
        if (!sid) return;
        const link = `${window.location.origin}${window.location.pathname}#research/${encodeURIComponent(sid)}`;
        const flash = (label) => {
          const orig = btn.getAttribute("data-orig-label") || btn.textContent;
          btn.setAttribute("data-orig-label", orig);
          btn.textContent = label;
          btn.classList.toggle("is-copied", label === "Copied");
          window.setTimeout(() => {
            btn.textContent = orig;
            btn.classList.remove("is-copied");
          }, 1400);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(link).then(
            () => flash("Copied"),
            () => flash("Copy failed")
          );
        } else {
          try {
            const ta = document.createElement("textarea");
            ta.value = link;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
            flash("Copied");
          } catch (_) {
            flash("Copy failed");
          }
        }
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
    cancelRaf("newsSearch");
    const rf = state.researchFeed;
    const listEl = $("#research-signals-list");
    if (!rf || !listEl) return;

    const payers = (state.data && state.data.payers) || [];
    const payerNameById = new Map(payers.map((p) => [p.payer_id, p.display_name || p.payer_id]));

    const all = [...(rf.articles || [])].sort((a, b) => {
      const exDiff = (a.excludedFromData ? 1 : 0) - (b.excludedFromData ? 1 : 0);
      if (exDiff !== 0) return exDiff;
      return String(b.date).localeCompare(String(a.date));
    });
    const isAll = state.newsCategory === "ALL";
    const query = String(state.newsSearch || "").trim().toLowerCase();
    const byCat = isAll ? all : all.filter((a) => a.category === state.newsCategory);
    const filtered = !query
      ? byCat
      : byCat.filter((a) => {
          const linkedNames = (a.payerIds || []).map((id) => `${id} ${payerNameById.get(id) || ""}`).join(" ");
          const hay = [a.id, a.title, a.summary, a.source, a.categoryLabel, a.dateLabel, linkedNames]
            .join(" ")
            .toLowerCase();
          return hay.includes(query);
        });
    const shouldTruncate = isAll && !query && !state.showAllSignals && filtered.length > 6;
    const visible = shouldTruncate ? filtered.slice(0, 6) : filtered;

    const cntEl = $("#news-result-count");
    if (cntEl) {
      cntEl.textContent = query
        ? `Showing ${visible.length} matching of ${all.length} items`
        : `Showing ${visible.length} of ${all.length} primary-source items`;
    }

    if (visible.length) {
      listEl.innerHTML = visible.map((a) => renderSignalCard(a, false)).join("");
      bindSignalPayerChips(listEl);
    } else {
      listEl.innerHTML = `<p class="muted-caption signals-empty">No market signals match &ldquo;${esc(state.newsSearch.trim())}&rdquo;.</p>`;
    }

    let toggleWrap = $("#research-signals-toggle-wrap");
    if (!toggleWrap) {
      toggleWrap = document.createElement("div");
      toggleWrap.id = "research-signals-toggle-wrap";
      toggleWrap.className = "signals-toggle-wrap";
      listEl.insertAdjacentElement("afterend", toggleWrap);
    }
    if (isAll && !query && all.length > 6) {
      toggleWrap.hidden = false;
      const label = state.showAllSignals ? "Show fewer sources" : `Show all ${all.length} sources`;
      toggleWrap.innerHTML = `<button type="button" class="btn btn-outline btn-sm" id="btn-toggle-all-signals">${esc(label)}</button>`;
      const btn = $("#btn-toggle-all-signals");
      if (btn) {
        btn.addEventListener("click", () => {
          state.showAllSignals = !state.showAllSignals;
          renderResearchSignalsList();
        });
      }
    } else {
      toggleWrap.innerHTML = "";
      toggleWrap.hidden = true;
    }
  }

  /* Event Bindings */
  function bindEvents() {
    $$(".nav-tab[data-view]").forEach((btn) => {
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
        scheduleRaf("uniSearch", renderUniverseView);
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
        scheduleRaf("epaSearch", renderEpaView);
      });
    }

    const matTable = $("#resource-matrix-table");
    const matDetails = matTable && matTable.closest ? matTable.closest("details") : null;
    if (matDetails) {
      const matSum = matDetails.querySelector("summary");
      if (matSum) matSum.addEventListener("click", ensureMatrixRendered);
      matDetails.addEventListener("toggle", () => {
        if (matDetails.open) ensureMatrixRendered();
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

    const vizResearchLink = $("#viz-research-link");
    if (vizResearchLink) {
      vizResearchLink.addEventListener("click", (e) => {
        e.preventDefault();
        switchView("research");
        const drawer = $("#research-news-drawer");
        if (drawer) drawer.open = true;
        window.scrollTo({ top: 0, behavior: "smooth" });
      });
    }

    const newsSearchInput = $("#news-search-input");
    if (newsSearchInput) {
      newsSearchInput.addEventListener("input", (e) => {
        state.newsSearch = e.target.value;
        scheduleRaf("newsSearch", renderResearchSignalsList);
      });
    }

    const researchCorrectLink = $("#research-correct-link");
    if (researchCorrectLink) {
      researchCorrectLink.addEventListener("click", (e) => {
        e.preventDefault();
        openCorrectRecordModal(null);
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
              const payerObj = (state.indexes && state.indexes.payerById.get(pid)) || state.data.payers.find((x) => x.payer_id === pid);
              findInput.value = payerObj ? payerObj.display_name : "";
              state.typeaheadQuery = findInput.value;
              renderFinderTypeahead(false);
              if (payerObj) openPayerDrawer(payerObj);
            } else if (chosen.dataset.taUni) {
              const uid = chosen.dataset.taUni;
              const orgObj = (state.indexes && state.indexes.orgById.get(uid)) || (state.data.payer_universe || []).find((x) => x.id === uid);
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
        if (state.renderedViews.epa) renderEpaView();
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

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        if (!$("#modal-backdrop").hidden) closeModal();
        else if (state.dossierOpen) closePayerDrawer();
      }
    });

    window.addEventListener("popstate", () => {
      if (!state.data) return;
      const payerSlug = extractPayerSlugFromLocation();
      if (payerSlug) {
        const resolved = resolvePayerById(payerSlug);
        if (resolved) {
          if (resolved.kind === "deep") {
            openPayerDrawer(resolved.payer, { fromPopstate: true });
          } else {
            openUniverseReportCardDrawer(resolved.org, { fromPopstate: true });
          }
          return;
        }
      }
      if (state.dossierOpen) {
        closePayerDrawer({ fromPopstate: true });
      }
      const h = window.location.hash.replace("#", "");
      if (h) switchView(h, false);
    });

    window.addEventListener("hashchange", () => {
      if (extractPayerSlugFromLocation()) return;
      const h = window.location.hash.replace("#", "");
      if (h) switchView(h, false);
    });

    // Remote MCP Server client tabs + copy-to-clipboard buttons
    $$("[data-mcp-tab]").forEach((tab) => {
      tab.addEventListener("click", () => {
        const tid = tab.getAttribute("data-mcp-tab");
        $$("[data-mcp-tab]").forEach((t) => {
          const on = t === tab;
          t.classList.toggle("is-active", on);
          t.setAttribute("aria-selected", on ? "true" : "false");
        });
        $$("[data-mcp-panel]").forEach((p) => {
          p.hidden = p.getAttribute("data-mcp-panel") !== tid;
        });
      });
    });

    $$("[data-copy-target]").forEach((btnCopy) => {
      btnCopy.addEventListener("click", () => {
        const targetId = btnCopy.getAttribute("data-copy-target");
        const el = targetId ? document.getElementById(targetId) : null;
        if (!el) return;
        const txt = el.textContent || "";
        const flash = (label) => {
          const orig = btnCopy.getAttribute("data-orig-label") || btnCopy.textContent;
          btnCopy.setAttribute("data-orig-label", orig);
          btnCopy.textContent = label;
          btnCopy.classList.toggle("is-copied", label === "Copied");
          window.setTimeout(() => {
            btnCopy.textContent = orig;
            btnCopy.classList.remove("is-copied");
          }, 1400);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(
            () => flash("Copied"),
            () => flash("Copy failed")
          );
        } else {
          try {
            const ta = document.createElement("textarea");
            ta.value = txt;
            ta.style.position = "fixed";
            ta.style.opacity = "0";
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
            flash("Copied");
          } catch (e) {
            flash("Copy failed");
          }
        }
      });
    });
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
      const [cfgResp, dataResp, feedResp, geoResp] = await Promise.all([
        fetch(siteAssetUrl("site-config.json"), { cache: "default" }),
        fetch(siteAssetUrl("data/dataset.json"), { cache: "default" }),
        fetch(siteAssetUrl("research-feed.json"), { cache: "default" }),
        fetch(siteAssetUrl("us-states-map.json"), { cache: "default" }),
      ]);
      if (!cfgResp.ok) throw new Error(`Config HTTP ${cfgResp.status}`);
      if (!dataResp.ok) throw new Error(`Dataset HTTP ${dataResp.status}`);
      if (!geoResp.ok) throw new Error(`US map geometry HTTP ${geoResp.status}`);

      state.config = await cfgResp.json();
      state.data = await dataResp.json();
      state.researchFeed = feedResp.ok ? await feedResp.json() : null;
      state.usMapGeo = await geoResp.json();
      buildDataIndexes();

      if (
        typeof navigator !== "undefined" &&
        navigator.modelContext &&
        typeof navigator.modelContext.registerTool === "function"
      ) {
        try {
          navigator.modelContext.registerTool({
            name: "search_payers",
            description: "Search Open Lantern for Payers CMS-0057-F ePA readiness records across 116 deep-audited payers and 387 regulated organizations.",
            inputSchema: {
              type: "object",
              properties: {
                query: { type: "string", description: "Payer name, alias, or UM vendor keyword" },
                state: { type: "string", description: "Two-letter US state code" },
                disclosure_tier: { type: "string", description: "ePA disclosure tier (fhir_documented, preview_documented, delegated_only, undisclosed)" },
                min_score: { type: "number", description: "Minimum Open Lantern score (0-100)" },
                limit: { type: "number", description: "Maximum results to return (default 20)" },
              },
            },
            execute: async (args = {}) => {
              const q = String(args.query || "").trim().toLowerCase();
              const st = String(args.state || "").trim().toUpperCase();
              const tier = String(args.disclosure_tier || "").trim().toLowerCase();
              const rawMin = args.min_score === undefined || args.min_score === null || args.min_score === "" ? 0 : Number(args.min_score);
              const minScore = Number.isFinite(rawMin) ? Math.max(0, Math.min(100, rawMin)) : 0;
              const rawLim = args.limit === undefined || args.limit === null || args.limit === "" ? 20 : Number(args.limit);
              const limit = Number.isFinite(rawLim) ? Math.max(1, Math.min(100, Math.trunc(rawLim))) : 20;
              const rows = (state.data.payers || [])
                .filter((p) => {
                  const epa = p.epa_depth || {};
                  if (tier && String(epa.disclosure_tier || "").toLowerCase() !== tier) return false;
                  if (Number(p.open_lantern_score || 0) < minScore) return false;
                  if (st) {
                    const pStates = (epa.states || []).map((s) => String(s).toUpperCase());
                    if (!pStates.includes(st) && !pStates.includes("NATIONAL")) return false;
                  }
                  if (q) {
                    const hay = [
                      p.payer_id,
                      p.display_name,
                      p.parent_org,
                      epa.delegated_um_carveouts,
                      ...(p.plan_aliases || []),
                    ]
                      .filter(Boolean)
                      .join(" ")
                      .toLowerCase();
                    if (!hay.includes(q)) return false;
                  }
                  return true;
                })
                .slice(0, limit)
                .map((p) => ({
                  payer_id: p.payer_id,
                  display_name: p.display_name,
                  score: p.open_lantern_score,
                  score_epa_specs: p.score_epa_specs,
                  score_hub_ehr: p.score_hub_ehr,
                  score_fhir_baseline: p.score_fhir_baseline,
                  score_dev_portal: p.score_dev_portal,
                  disclosure_tier: (p.epa_depth || {}).disclosure_tier || null,
                  regulated_enrollment: p.regulated_enrollment || 0,
                }));
              return { content: [{ type: "text", text: JSON.stringify({ count: rows.length, payers: rows }) }] };
            },
          });
          navigator.modelContext.registerTool({
            name: "get_payer_dossier",
            description: "Retrieve the full CMS-0057-F ePA readiness dossier and 4-part score breakdown for a payer by payer_id, org_id, or name.",
            inputSchema: {
              type: "object",
              properties: {
                payer_id: { type: "string", description: "Canonical payer_id, org_id, or display name" },
              },
              required: ["payer_id"],
            },
            execute: async (args = {}) => {
              const target = String(args.payer_id || "").trim();
              const resolved = target ? resolvePayerById(target) : null;
              if (!resolved) {
                return { content: [{ type: "text", text: JSON.stringify({ error: `Payer not found: ${target}` }) }], isError: true };
              }
              const payload =
                resolved.kind === "deep"
                  ? { kind: "deep", payer: resolved.payer, breakdown: computeScoreBreakdown(resolved.payer, null) }
                  : { kind: "universe", org: resolved.org, breakdown: computeScoreBreakdown(null, resolved.org) };
              return { content: [{ type: "text", text: JSON.stringify(payload) }] };
            },
          });
        } catch (err) {
          // Progressive enhancement: ignore unsupported browser registration errors
        }
      }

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
      const uniSumObj = (state.data.universe_summary && state.data.universe_summary.summary) || {};
      const statusCounts = uniSumObj.status_counts;
      if (uniStatusSel && statusCounts) {
        const statusMap = getOperationalStatusMap();
        uniStatusSel.innerHTML =
          `<option value="ALL">All Statuses (${(state.data.payer_universe || []).length})</option>` +
          Object.entries(statusMap)
            .map(([k, spec]) => `<option value="${esc(k)}">${esc(spec.label)} (${statusCounts[k] || 0})</option>`)
            .join("");
      }

      const uniTotalCount = uniSumObj.total_parent_orgs || (state.data.payer_universe || []).length;
      if (uniTotalCount) {
        const btnAll = $("#universe-tier-filters [data-uni-tier='ALL']");
        if (btnAll) btnAll.textContent = `All ${fmtInt(uniTotalCount)}`;
        const btnDeep = $("#universe-tier-filters [data-uni-tier='deep_audited']");
        if (btnDeep && uniSumObj.deep_audited_count) btnDeep.textContent = `Deep Audited (${uniSumObj.deep_audited_count})`;
        const btnAv = $("#universe-tier-filters [data-uni-tier='availity_pa']");
        if (btnAv && uniSumObj.availity_prior_auth_orgs != null) btnAv.textContent = `Availity PA Hub (${uniSumObj.availity_prior_auth_orgs})`;
        const btnOx = $("#universe-tier-filters [data-uni-tier='onyx_pa']");
        if (btnOx && uniSumObj.onyx_prior_auth_orgs != null) btnOx.textContent = `OnyxOS ePA Hub (${uniSumObj.onyx_prior_auth_orgs})`;
        const aliasFloor = Math.floor((uniSumObj.total_plan_aliases || 1700) / 100) * 100;
        const uniSearchEl = $("#universe-search");
        if (uniSearchEl) uniSearchEl.placeholder = `Search ${fmtInt(uniTotalCount)} orgs & ${fmtInt(aliasFloor)}+ plan names (e.g. WellCare, Peoples Health)…`;
        const findInputEl = $("#find-payer-input");
        if (findInputEl) findInputEl.placeholder = `Search ${fmtInt(uniTotalCount)} orgs or plan names…`;
      }

      renderHeroAndKpis();
      renderComplianceCountdowns();
      renderReadinessLanding();
      renderResearchFeed();
      renderFooterMeta();

      const initialHash = window.location.hash.replace("#", "");
      if (initialHash) switchView(initialHash, false);

      const urlParams = new URLSearchParams(window.location.search);
      const initialPayerId = extractPayerSlugFromLocation();
      if (initialPayerId) {
        const resolved = resolvePayerById(initialPayerId);
        if (resolved) {
          if (resolved.kind === "deep") {
            openPayerDrawer(resolved.payer, {
              initialLoad: true,
              replaceUrl: true,
              defaultReturnView: "payers",
              defaultReturnScope: "audited",
            });
          } else {
            openUniverseReportCardDrawer(resolved.org, {
              initialLoad: true,
              replaceUrl: true,
              defaultReturnView: "payers",
              defaultReturnScope: "universe",
            });
          }
        }
      }

      if (urlParams.get("correct") === "1") {
        openCorrectRecordModal(null);
        // Drop the param so the open modal state isn't a separate crawlable/shareable URL.
        try {
          const u = new URL(window.location.href);
          u.searchParams.delete("correct");
          history.replaceState(history.state, "", u.pathname + u.search + u.hash);
        } catch (_) {}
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
