const PAGE_CATEGORIES = [
  "Login & Authentication",
  "Dashboard & Overview",
  "Forms & Data Entry",
  "Lists & Data Tables",
  "Reports & Analytics",
  "Settings & Administration",
  "Profile & Account",
  "Detail & Record View",
  "General Module"
];

let currentProject = null;
let selectedPageId = null;
let pollTimer = null;
let crawlElapsedTimer = null;
let crawlStartedAt = null;
let crawlSessionActive = false;
let filterSaveTimer = null;
let coverCatalog = [];
let tocCatalog = [];
let tplPickerState = { kind: "cover", candidateId: "cover_01" };
const DEFAULT_DOC_TITLE = "ManualForge Studio — Smart Bilingual (EN + বাংলা) User Manual Builder";

function _fmtElapsed(ms) {
  const sec = Math.max(0, Math.floor(ms / 1000));
  const m = String(Math.floor(sec / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function showToast(msg) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._t);
  el._t = setTimeout(() => el.classList.add("hidden"), 3200);
}

function mountSharedDesignStudio(targetMountId) {
  const studio = document.getElementById("sharedDesignStudio");
  const target = document.getElementById(targetMountId);
  if (studio && target && studio.parentElement !== target) {
    target.appendChild(studio);
    // Re-sync scaled preview iframes cleanly after DOM reparenting
    ["coverMiniPreviewFrame", "tocMiniPreviewFrame"].forEach(id => {
      document.getElementById(id)?.removeAttribute("data-src");
    });
    updateTemplateMiniPreviews();
  }
}

function switchTab(tabId, btn) {
  document.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".step-tab").forEach(b => b.classList.remove("active"));
  document.getElementById(tabId).classList.add("active");
  if (btn) btn.classList.add("active");
  if (tabId === "tab-crawl") {
    mountSharedDesignStudio("step2DesignMount");
  } else if (tabId === "tab-manual") {
    mountSharedDesignStudio("step4DesignMount");
    updateTemplateMiniPreviews();
    if (currentProject) refreshPreview();
  }
}

function toggleLoginFields() {
  const mode = document.getElementById("loginMode").value;
  document.getElementById("interactiveHint").classList.toggle("hidden", mode !== "interactive_manual");
  document.getElementById("cdpHint").classList.toggle("hidden", mode !== "connected_browser");
  document.getElementById("customSelectorGroup").classList.toggle("hidden", mode !== "custom_selectors");
  document.getElementById("credsGroup").classList.toggle("hidden", mode === "none" || mode === "connected_browser");
}

function toggleMaxPagesMode() {
  const mode = document.getElementById("maxPagesMode").value;
  document.getElementById("maxPagesWrap").classList.toggle("hidden", mode === "auto");
}

function toggleMaxDepthMode() {
  const mode = document.getElementById("maxDepthMode").value;
  document.getElementById("maxDepthWrap").classList.toggle("hidden", mode === "auto");
}

function toggleMaxInteractiveMode() {
  const mode = document.getElementById("maxInteractiveMode").value;
  document.getElementById("maxInteractiveWrap").classList.toggle("hidden", mode === "auto");
}

function applyViewportPreset() {
  const presets = {
    desktop: [1440, 900],
    laptop: [1280, 800],
    tablet: [768, 1024],
    mobile: [390, 844]
  };
  const p = document.getElementById("viewportPreset").value;
  if (presets[p]) {
    document.getElementById("vpWidth").value = presets[p][0];
    document.getElementById("vpHeight").value = presets[p][1];
  }
}

const ELEMENT_TYPE_OPTIONS = [
  ["navigation", "Navigation Menus"],
  ["search", "Search & Filter Bars"],
  ["input", "Text / Date / Number Inputs"],
  ["select", "Dropdown Selectors"],
  ["button", "Action Buttons"],
  ["table", "Data Tables"],
  ["tab", "Section Tabs"]
];

function setStudioTheme(theme) {
  document.documentElement.setAttribute("data-studio-theme", theme || "scientific_light");
  localStorage.setItem("mf_studio_theme", theme || "scientific_light");
  const sel = document.getElementById("studioThemeSelect");
  if (sel && sel.value !== theme) sel.value = theme;
}

function initCategoryFilters() {
  const sel = document.getElementById("screenCatFilter");
  const box = document.getElementById("manCatCheckboxes");
  PAGE_CATEGORIES.forEach(cat => {
    const opt = document.createElement("option");
    opt.value = cat;
    opt.textContent = cat;
    sel.appendChild(opt);

    const lbl = document.createElement("label");
    lbl.className = "chk";
    lbl.innerHTML = `<input type="checkbox" class="man-cat-chk" value="${cat}" onchange="applyManualFiltersDebounced()" /> ${cat}`;
    box.appendChild(lbl);
  });

  const elemBox = document.getElementById("manElemTypeCheckboxes");
  ELEMENT_TYPE_OPTIONS.forEach(([val, text]) => {
    const lbl = document.createElement("label");
    lbl.className = "chk";
    lbl.innerHTML = `<input type="checkbox" class="man-elem-chk" value="${val}" onchange="applyManualFiltersAndReannotate()" /> ${text}`;
    elemBox.appendChild(lbl);
  });
}

function gatherConfigsFromForm() {
  const parseLines = (id) =>
    document.getElementById(id).value.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
  const parseComma = (id) =>
    document.getElementById(id).value.split(",").map(s => s.trim()).filter(Boolean);

  let extraHeaders = {};
  const hdrRaw = document.getElementById("extraHeadersJson").value.trim();
  if (hdrRaw) {
    try { extraHeaders = JSON.parse(hdrRaw); } catch (_) {}
  }

  const selectedCats = Array.from(document.querySelectorAll(".man-cat-chk:checked")).map(c => c.value);
  const selectedElemTypes = Array.from(document.querySelectorAll(".man-elem-chk:checked")).map(c => c.value);
  const depthVal = document.getElementById("manDepthFilter").value;

  return {
    name: document.getElementById("projName").value.trim() || "Untitled Manual",
    crawl_config: {
      target_url: document.getElementById("targetUrl").value.trim(),
      auto_max_pages: document.getElementById("maxPagesMode").value === "auto",
      max_pages: parseInt(document.getElementById("maxPages").value || "60", 10),
      auto_max_depth: document.getElementById("maxDepthMode").value === "auto",
      max_depth: parseInt(document.getElementById("maxDepth").value || "6", 10),
      same_origin_only: document.getElementById("sameOriginOnly").checked,
      allow_subdomains: document.getElementById("allowSubdomains").checked,
      include_patterns: parseLines("includePatterns"),
      exclude_patterns: parseLines("excludePatterns"),
      danger_keywords: parseComma("dangerKeywords"),
      viewport_preset: document.getElementById("viewportPreset").value,
      viewport_width: parseInt(document.getElementById("vpWidth").value || "1440", 10),
      viewport_height: parseInt(document.getElementById("vpHeight").value || "900", 10),
      device_scale_factor: parseFloat(document.getElementById("deviceScaleFactor").value || "2.0"),
      full_page_screenshot: document.getElementById("fullPageShot").checked,
      wait_after_load_ms: parseInt(document.getElementById("waitLoadMs").value || "900", 10),
      explore_tabs: document.getElementById("exploreTabs").checked,
      explore_modals: document.getElementById("exploreModals").checked,
      deduplicate_similar: document.getElementById("dedupSimilar").checked,
      hide_cookie_banners: document.getElementById("hideBanners").checked,
      auto_max_interactive: document.getElementById("maxInteractiveMode").value === "auto",
      max_interactive_per_page: parseInt(document.getElementById("maxInteractive").value || "6", 10),
      browser_channel: document.getElementById("browserChannel").value,
      headless: document.getElementById("headlessMode").checked,
      gemini_api_key: document.getElementById("geminiKey").value.trim() || null,
      gemini_model: document.getElementById("geminiModel").value.trim() || "gemini-2.5-flash"
    },
    login_config: {
      mode: document.getElementById("loginMode").value,
      login_url: document.getElementById("loginUrl").value.trim() || null,
      username: document.getElementById("loginUser").value || null,
      password: document.getElementById("loginPass").value || null,
      username_selector: document.getElementById("selUser").value.trim() || null,
      password_selector: document.getElementById("selPass").value.trim() || null,
      submit_selector: document.getElementById("selSubmit").value.trim() || null,
      success_indicator: document.getElementById("selSuccess").value.trim() || null,
      extra_headers: extraHeaders,
      cookies_json: document.getElementById("cookiesJson").value.trim() || null,
      cdp_endpoint: document.getElementById("cdpEndpoint").value.trim() || "http://127.0.0.1:9222",
      reuse_saved_session: document.getElementById("reuseSavedSession").checked,
      capture_login_screen: document.getElementById("captureLoginScreen").checked
    },
    manual_config: {
      language_mode: document.getElementById("manLangMode").value,
      screenshot_mode: document.getElementById("manShotMode").value,
      markup_style: document.getElementById("manMarkupStyle").value,
      detail_level: document.getElementById("manDetailLevel").value,
      image_size_mode: document.getElementById("manImageSize").value,
      image_first_layout: document.getElementById("manImageFirst").checked,
      one_ui_per_page: document.getElementById("manOneUiPerPage").checked,
      tone: document.getElementById("manTone").value,
      theme: document.getElementById("manTheme").value,
      cover_template: document.getElementById("manCoverTemplate").value || "cover_01",
      toc_template: document.getElementById("manTocTemplate").value || "toc_01",
      page_size: document.getElementById("manPageSize").value,
      software_name: document.getElementById("softNameEn").value.trim() || "Target Software",
      software_name_bn: document.getElementById("softNameBn").value.trim() || "টার্গেট সফটওয়্যার",
      version: document.getElementById("softVersion").value.trim() || "v1.0",
      organization: document.getElementById("softOrg").value.trim() || "Organization",
      author: document.getElementById("manAuthor").value.trim() || "Documentation Team",
      accent_color: document.getElementById("manColor").value,
      heading_color: document.getElementById("manHeadingColor")?.value || "",
      text_color: document.getElementById("manTextColor")?.value || "#1e293b",
      font_family: document.getElementById("manFontFamily")?.value || "Inter",
      font_size_pt: parseInt(document.getElementById("manFontSize")?.value || "10", 10),
      watermark_text: document.getElementById("manWatermark").value.trim(),
      include_cover_page: document.getElementById("incCover").checked,
      include_toc: document.getElementById("incToc").checked,
      include_executive_overview: document.getElementById("incOverview").checked,
      include_login_guide: document.getElementById("incLoginGuide").checked,
      include_navigation_map: document.getElementById("incNavMap").checked,
      include_step_by_step: document.getElementById("incSteps").checked,
      include_ui_callout_legend: document.getElementById("incCallouts").checked,
      include_form_field_dictionary: document.getElementById("incFields").checked,
      include_button_actions: document.getElementById("incButtons").checked,
      include_table_guides: document.getElementById("incTables").checked,
      include_tips_warnings: document.getElementById("incTips").checked,
      include_troubleshooting_faq: document.getElementById("incFaq").checked,
      include_glossary: document.getElementById("incGlossary").checked,
      include_technical_urls: document.getElementById("incTechUrls").checked,
      group_by_module: document.getElementById("incGroupMod").checked,
      selected_categories: selectedCats,
      selected_element_types: selectedElemTypes,
      search_query: document.getElementById("manSearchQuery").value.trim(),
      max_depth_filter: depthVal === "" ? null : parseInt(depthVal, 10)
    }
  };
}

function populateFormFromProject(proj) {
  currentProject = proj;
  const c = proj.crawl_config;
  const l = proj.login_config;
  const m = proj.manual_config;

  document.getElementById("projName").value = proj.name || "";
  document.getElementById("targetUrl").value = c.target_url || "";
  document.getElementById("softNameEn").value = m.software_name || "";
  document.getElementById("softNameBn").value = m.software_name_bn || "";
  document.getElementById("softVersion").value = m.version || "v1.0";
  document.getElementById("softOrg").value = m.organization || "";

  document.getElementById("loginMode").value = l.mode || "auto_detect";
  document.getElementById("loginUrl").value = l.login_url || "";
  document.getElementById("loginUser").value = l.username || "";
  document.getElementById("loginPass").value = l.password || "";
  document.getElementById("selUser").value = l.username_selector || "";
  document.getElementById("selPass").value = l.password_selector || "";
  document.getElementById("selSubmit").value = l.submit_selector || "";
  document.getElementById("selSuccess").value = l.success_indicator || "";
  document.getElementById("captureLoginScreen").checked = l.capture_login_screen !== false;
  document.getElementById("reuseSavedSession").checked = Boolean(l.reuse_saved_session);
  document.getElementById("cdpEndpoint").value = l.cdp_endpoint || "http://127.0.0.1:9222";
  document.getElementById("cookiesJson").value = l.cookies_json || "";
  document.getElementById("extraHeadersJson").value = Object.keys(l.extra_headers || {}).length ? JSON.stringify(l.extra_headers) : "";
  toggleLoginFields();

  document.getElementById("maxPagesMode").value = c.auto_max_pages === false ? "custom" : "auto";
  document.getElementById("maxPages").value = c.max_pages;
  toggleMaxPagesMode();
  document.getElementById("maxDepthMode").value = c.auto_max_depth === false ? "custom" : "auto";
  document.getElementById("maxDepth").value = c.max_depth;
  toggleMaxDepthMode();
  document.getElementById("waitLoadMs").value = c.wait_after_load_ms;
  document.getElementById("sameOriginOnly").checked = c.same_origin_only;
  document.getElementById("allowSubdomains").checked = c.allow_subdomains;
  document.getElementById("dedupSimilar").checked = c.deduplicate_similar;
  document.getElementById("hideBanners").checked = c.hide_cookie_banners;
  document.getElementById("includePatterns").value = (c.include_patterns || []).join("\n");
  document.getElementById("excludePatterns").value = (c.exclude_patterns || []).join("\n");
  document.getElementById("dangerKeywords").value = (c.danger_keywords || []).join(", ");
  document.getElementById("viewportPreset").value = c.viewport_preset || "desktop";
  document.getElementById("vpWidth").value = c.viewport_width;
  document.getElementById("vpHeight").value = c.viewport_height;
  document.getElementById("deviceScaleFactor").value = String(c.device_scale_factor || 2.0);
  document.getElementById("browserChannel").value = c.browser_channel || "auto";
  document.getElementById("maxInteractiveMode").value = c.auto_max_interactive === false ? "custom" : "auto";
  document.getElementById("maxInteractive").value = c.max_interactive_per_page;
  toggleMaxInteractiveMode();
  document.getElementById("fullPageShot").checked = c.full_page_screenshot;
  document.getElementById("exploreTabs").checked = c.explore_tabs;
  document.getElementById("exploreModals").checked = c.explore_modals;
  document.getElementById("headlessMode").checked = c.headless;
  document.getElementById("geminiKey").value = c.gemini_api_key || "";
  document.getElementById("geminiModel").value = c.gemini_model || "gemini-2.5-flash";

  document.getElementById("manLangMode").value = m.language_mode;
  document.getElementById("manShotMode").value = m.screenshot_mode;
  document.getElementById("manMarkupStyle").value = m.markup_style || "round_arrow_comment";
  document.getElementById("manDetailLevel").value = m.detail_level || "detailed";
  document.getElementById("manImageSize").value = m.image_size_mode || "full_page";
  document.getElementById("manImageFirst").checked = m.image_first_layout !== false;
  document.getElementById("manOneUiPerPage").checked = Boolean(m.one_ui_per_page);
  document.getElementById("manTone").value = m.tone;
  document.getElementById("manTheme").value = m.theme;
  document.getElementById("manCoverTemplate").value = m.cover_template || "cover_01";
  document.getElementById("manTocTemplate").value = m.toc_template || "toc_01";
  document.getElementById("manPageSize").value = m.page_size;
  document.getElementById("manAuthor").value = m.author;
  document.getElementById("manColor").value = m.accent_color;
  if (document.getElementById("manHeadingColor")) document.getElementById("manHeadingColor").value = m.heading_color || "#0f172a";
  if (document.getElementById("manTextColor")) document.getElementById("manTextColor").value = m.text_color || "#1e293b";
  if (document.getElementById("manFontFamily")) document.getElementById("manFontFamily").value = m.font_family || "Inter";
  if (document.getElementById("manFontSize")) document.getElementById("manFontSize").value = String(m.font_size_pt || 10);
  document.getElementById("manWatermark").value = m.watermark_text || "";
  document.getElementById("manSearchQuery").value = m.search_query || "";
  document.getElementById("manDepthFilter").value = m.max_depth_filter == null ? "" : String(m.max_depth_filter);

  document.getElementById("incCover").checked = m.include_cover_page;
  document.getElementById("incToc").checked = m.include_toc;
  document.getElementById("incOverview").checked = m.include_executive_overview;
  document.getElementById("incLoginGuide").checked = m.include_login_guide;
  document.getElementById("incNavMap").checked = m.include_navigation_map;
  document.getElementById("incSteps").checked = m.include_step_by_step;
  document.getElementById("incCallouts").checked = m.include_ui_callout_legend;
  document.getElementById("incFields").checked = m.include_form_field_dictionary;
  document.getElementById("incButtons").checked = m.include_button_actions;
  document.getElementById("incTables").checked = m.include_table_guides;
  document.getElementById("incTips").checked = m.include_tips_warnings;
  document.getElementById("incFaq").checked = m.include_troubleshooting_faq;
  document.getElementById("incGlossary").checked = m.include_glossary;
  document.getElementById("incTechUrls").checked = m.include_technical_urls;
  document.getElementById("incGroupMod").checked = m.group_by_module;

  const selSet = new Set(m.selected_categories || []);
  document.querySelectorAll(".man-cat-chk").forEach(chk => {
    chk.checked = selSet.has(chk.value);
  });
  const elemSet = new Set(m.selected_element_types || []);
  document.querySelectorAll(".man-elem-chk").forEach(chk => {
    chk.checked = elemSet.has(chk.value);
  });

  updateCrawlUIState();
  renderScreensList();
  syncSegmentedPills();
  updateTemplateMiniPreviews();
}

async function refreshProjectDropdown() {
  const res = await fetch("/api/projects");
  const data = await res.json();
  const sel = document.getElementById("projectSelect");
  sel.innerHTML = '<option value="">-- Select Saved Project --</option>';
  (data.projects || []).forEach(p => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = `${p.name} (${p.page_count} screens)`;
    if (currentProject && currentProject.id === p.id) opt.selected = true;
    sel.appendChild(opt);
  });
}

async function initTemplateCatalogs() {
  const covSel = document.getElementById("manCoverTemplate");
  const tocSel = document.getElementById("manTocTemplate");
  let covers = [];
  let tocs = [];
  try {
    const res = await fetch("/api/templates");
    if (res.ok) {
      const data = await res.json();
      covers = data.covers || [];
      tocs = data.tocs || [];
    }
  } catch (_) {}

  if (!covers.length) {
    for (let i = 1; i <= 50; i++) {
      const id = `cover_${String(i).padStart(2, "0")}`;
      covers.push({
        id,
        name: `${String(i).padStart(2, "0")}. Executive Cover Design #${i}`,
        archetype: "hero_gradient",
        palette: "Cobalt",
        primary: "#1d4ed8",
        dark: "#0f172a",
        accent: "#38bdf8",
        soft: "#eff6ff"
      });
    }
  }
  if (!tocs.length) {
    for (let i = 1; i <= 10; i++) {
      const id = `toc_${String(i).padStart(2, "0")}`;
      tocs.push({ id, name: `${String(i).padStart(2, "0")}. Table of Contents Style #${i}`, variant: "dotted" });
    }
  }

  coverCatalog = covers;
  tocCatalog = tocs;

  const prevCov = currentProject?.manual_config?.cover_template || covSel.value || "cover_01";
  const prevToc = currentProject?.manual_config?.toc_template || tocSel.value || "toc_01";

  const _fillSel = (el, items, val) => {
    if (!el) return;
    el.innerHTML = "";
    items.forEach(item => {
      const opt = document.createElement("option");
      opt.value = item.id;
      opt.textContent = item.name;
      el.appendChild(opt);
    });
    el.value = val;
  };
  _fillSel(covSel, covers, prevCov);
  _fillSel(tocSel, tocs, prevToc);
  updateTemplateMiniPreviews();
}

function buildTemplatePreviewUrl(kind, templateId) {
  const qs = new URLSearchParams({
    software_name: (document.getElementById("softNameEn")?.value || "Enterprise Software").trim(),
    software_name_bn: (document.getElementById("softNameBn")?.value || "এন্টারপ্রাইজ সফটওয়্যার").trim(),
    organization: (document.getElementById("softOrg")?.value || "Your Organization").trim(),
    author: (document.getElementById("manAuthor")?.value || "Documentation Team").trim(),
    version: (document.getElementById("softVersion")?.value || "v1.0").trim(),
    accent_color: document.getElementById("manColor")?.value || "#1d4ed8",
    font_family: document.getElementById("manFontFamily")?.value || "Inter"
  });
  return `/api/templates/preview/${encodeURIComponent(kind)}/${encodeURIComponent(templateId)}?${qs.toString()}`;
}

function updateTemplateMiniPreviews() {
  const covSel = document.getElementById("manCoverTemplate");
  const tocSel = document.getElementById("manTocTemplate");
  const covFrame = document.getElementById("coverMiniPreviewFrame");
  const tocFrame = document.getElementById("tocMiniPreviewFrame");
  if (!covSel || !tocSel || !covFrame || !tocFrame) return;

  const covId = covSel.value || "cover_01";
  const tocId = tocSel.value || "toc_01";
  const covItem = coverCatalog.find(c => c.id === covId);
  const tocItem = tocCatalog.find(t => t.id === tocId);

  const covNameEl = document.getElementById("coverMiniName");
  const tocNameEl = document.getElementById("tocMiniName");
  if (covNameEl) covNameEl.textContent = covItem ? covItem.name : covId;
  if (tocNameEl) tocNameEl.textContent = tocItem ? tocItem.name : tocId;

  const covUrl = buildTemplatePreviewUrl("cover", covId);
  const tocUrl = buildTemplatePreviewUrl("toc", tocId);
  if (covFrame.getAttribute("data-src") !== covUrl) {
    covFrame.setAttribute("data-src", covUrl);
    covFrame.src = covUrl;
  }
  if (tocFrame.getAttribute("data-src") !== tocUrl) {
    tocFrame.setAttribute("data-src", tocUrl);
    tocFrame.src = tocUrl;
  }
}

async function onCoverOrTocDropdownChange() {
  updateTemplateMiniPreviews();
  if (!currentProject) return;
  clearTimeout(filterSaveTimer);
  await saveCurrentConfig();
  refreshPreview();
  showToast("Updated cover / TOC template selection.");
}

function _coverSwatchVisualHtml(c) {
  const p = c.primary || "#1d4ed8";
  const d = c.dark || "#0f172a";
  const a = c.accent || "#38bdf8";
  const s = c.soft || "#eff6ff";
  const arch = c.archetype || "hero_gradient";

  let bg = `linear-gradient(135deg, ${p}, ${d})`;
  let fg = "#ffffff";
  let extra = "";

  if (arch === "split_band") {
    bg = "#ffffff";
    fg = d;
    extra = `<div style="position:absolute;left:0;top:0;bottom:0;width:30%;background:${d};border-right:3px solid ${a};"></div>`
      + `<div style="margin-left:36%;margin-top:14px;width:54%;height:8px;border-radius:3px;background:${d};"></div>`
      + `<div style="margin-left:36%;width:38%;height:4px;border-radius:2px;background:${p};"></div>`;
  } else if (arch === "arch_frame") {
    bg = "#ffffff";
    fg = d;
    extra = `<div style="position:absolute;left:0;top:0;width:0;height:0;border-top:34px solid ${p};border-right:48px solid transparent;"></div>`
      + `<div style="position:absolute;right:0;bottom:0;width:0;height:0;border-bottom:34px solid ${d};border-left:48px solid transparent;"></div>`
      + `<div style="position:relative;z-index:1;margin:auto;width:72%;height:7px;border-radius:3px;background:${d};"></div>`
      + `<div style="position:relative;z-index:1;margin:0 auto 10px;width:50%;height:12px;border-radius:3px;background:${s};border-top:2px solid ${p};"></div>`;
  } else if (arch === "minimal_swiss") {
    bg = "#ffffff";
    fg = d;
    extra = `<div style="position:absolute;left:0;right:0;top:0;height:5px;background:${p};"></div>`
      + `<div style="margin-top:10px;border-left:3px solid ${p};padding-left:6px;">`
      + `<div style="width:74%;height:8px;background:${d};border-radius:2px;margin-bottom:4px;"></div>`
      + `<div style="width:46%;height:4px;background:${a};border-radius:2px;"></div></div>`
      + `<div style="height:2px;background:${d};width:100%;"></div>`;
  } else if (arch === "diagonal_ribbon") {
    bg = "#ffffff";
    extra = `<div style="position:absolute;left:-10%;right:-10%;top:-12px;height:58px;background:${d};transform:rotate(-8deg);border-bottom:5px solid ${p};"></div>`
      + `<div style="position:relative;z-index:1;width:68%;height:7px;border-radius:3px;background:#fff;margin-top:6px;"></div>`
      + `<div style="position:relative;z-index:1;width:82%;height:14px;border-radius:4px;background:${s};border-left:3px solid ${p};margin-top:auto;"></div>`;
  } else if (arch === "dark_obsidian") {
    bg = d;
    extra = `<div style="position:absolute;left:0;top:0;bottom:0;width:5px;background:${p};"></div>`
      + `<div style="position:relative;z-index:1;width:36px;height:7px;border-radius:999px;background:${p};"></div>`
      + `<div style="position:relative;z-index:1;width:74%;height:7px;border-radius:3px;background:#fff;border-left:3px solid ${a};"></div>`
      + `<div style="position:relative;z-index:1;display:flex;gap:4px;"><span style="flex:1;height:14px;border-radius:3px;background:rgba(255,255,255,0.08);border:1px solid ${a}55;"></span>`
      + `<span style="flex:1;height:14px;border-radius:3px;background:rgba(255,255,255,0.08);border:1px solid ${a}55;"></span></div>`;
  } else if (arch === "corner_crest") {
    bg = "#ffffff";
    fg = d;
    extra = `<div style="position:absolute;left:0;top:7px;width:54%;height:12px;background:${p};"></div>`
      + `<div style="position:relative;z-index:1;margin:26px auto 0;width:68%;height:7px;border-radius:2px;background:${d};"></div>`
      + `<div style="position:absolute;left:0;right:0;bottom:0;height:20px;background:${d};border-top:2px solid ${a};"></div>`;
  } else if (arch === "top_banner") {
    bg = "#ffffff";
    fg = d;
    extra = `<div style="position:absolute;left:0;right:0;top:0;height:42px;background:${p};border-bottom:3px solid ${d};"></div>`
      + `<div style="position:relative;z-index:1;width:68%;height:8px;border-radius:3px;background:#fff;margin-top:6px;"></div>`
      + `<div style="position:relative;z-index:1;width:88%;height:16px;border-radius:4px;background:${s};border-left:3px solid ${p};"></div>`;
  } else if (arch === "card_spotlight") {
    bg = s;
    fg = d;
    extra = `<div style="position:absolute;right:0;top:0;bottom:0;width:20%;background:linear-gradient(180deg,${d} 33%,${p} 33% 66%,${a} 66%);"></div>`
      + `<div style="position:relative;z-index:1;width:74%;height:68px;margin:auto 0;background:#fff;border-radius:5px;border-top:4px solid ${p};padding:6px;box-shadow:0 2px 6px rgba(0,0,0,0.08);">`
      + `<div style="width:76%;height:6px;background:${d};border-radius:2px;margin-bottom:5px;"></div>`
      + `<div style="width:52%;height:4px;background:${p};border-radius:2px;"></div></div>`;
  } else if (arch === "classic_folio") {
    bg = "#fffdf8";
    fg = d;
    extra = `<div style="position:absolute;inset:4px;border:2px solid ${p};"></div>`
      + `<div style="position:absolute;inset:7px;border:1px solid ${d};"></div>`
      + `<div style="position:relative;z-index:1;margin:14px auto 0;width:44%;height:3px;background:${a};"></div>`
      + `<div style="position:relative;z-index:1;margin:0 auto;width:70%;height:7px;background:${d};border-radius:2px;"></div>`
      + `<div style="position:relative;z-index:1;margin:0 auto 8px;width:54%;height:12px;background:${s};border-top:2px solid ${p};"></div>`;
  } else {
    extra = `<div style="position:absolute;right:-8px;top:-8px;width:42px;height:42px;background:rgba(255,255,255,0.14);transform:rotate(25deg);"></div>`
      + `<div style="width:38%;height:8px;border-radius:999px;background:rgba(255,255,255,0.28);"></div>`
      + `<div style="width:78%;height:8px;border-radius:3px;background:#fff;"></div>`
      + `<div style="display:flex;gap:4px;"><span style="flex:1;height:14px;border-radius:3px;background:rgba(15,23,42,0.34);"></span>`
      + `<span style="flex:1;height:14px;border-radius:3px;background:rgba(15,23,42,0.34);"></span></div>`;
  }

  return `<div class="tpl-swatch-thumb" style="background:${bg};color:${fg};">${extra}</div>`;
}

function _tocSwatchVisualHtml(t) {
  const accent = document.getElementById("manColor")?.value || "#1d4ed8";
  const id = t.id || "toc_01";
  let headerBg = accent;
  let cardStyle = "background:#fff;";
  let rowStyle = "dotted";

  if (id === "toc_02") rowStyle = "grid";
  else if (id === "toc_03") rowStyle = "timeline";
  else if (id === "toc_04") rowStyle = "table";
  else if (id === "toc_05") headerBg = "#0f172a";
  else if (id === "toc_06") { headerBg = "#1e293b"; rowStyle = "double"; }
  else if (id === "toc_08") { cardStyle = "background:#f8fafc;"; rowStyle = "mono"; }
  else if (id === "toc_10") { headerBg = `linear-gradient(120deg,${accent},#7c3aed)`; }

  let rowsHtml = "";
  if (rowStyle === "grid") {
    rowsHtml = `<div style="display:grid;grid-template-columns:1fr 1fr;gap:4px;">`
      + `<div style="height:14px;border-radius:3px;border-left:3px solid ${accent};background:#f1f5f9;"></div>`
      + `<div style="height:14px;border-radius:3px;border-left:3px solid ${accent};background:#f1f5f9;"></div>`
      + `<div style="height:14px;border-radius:3px;border-left:3px solid ${accent};background:#f1f5f9;"></div>`
      + `<div style="height:14px;border-radius:3px;border-left:3px solid ${accent};background:#f1f5f9;"></div></div>`;
  } else if (rowStyle === "table") {
    rowsHtml = `<div style="display:flex;flex-direction:column;gap:3px;">`
      + `<div style="height:10px;background:${accent}22;border-radius:2px;"></div>`
      + `<div style="height:9px;background:#f1f5f9;border-radius:2px;"></div>`
      + `<div style="height:9px;background:#fff;border:1px solid #e2e8f0;border-radius:2px;"></div>`
      + `<div style="height:9px;background:#f1f5f9;border-radius:2px;"></div></div>`;
  } else if (rowStyle === "timeline") {
    rowsHtml = `<div style="border-left:2px solid ${accent};padding-left:6px;display:flex;flex-direction:column;gap:5px;">`
      + `<div style="height:7px;width:85%;background:#cbd5e1;border-radius:2px;"></div>`
      + `<div style="height:7px;width:72%;background:#cbd5e1;border-radius:2px;"></div>`
      + `<div style="height:7px;width:80%;background:#cbd5e1;border-radius:2px;"></div></div>`;
  } else {
    rowsHtml = `<div style="display:flex;flex-direction:column;gap:5px;">`
      + `<div style="display:flex;align-items:center;gap:4px;"><span style="width:12px;height:7px;border-radius:2px;background:${accent};"></span><span style="flex:1;border-bottom:1px dotted #94a3b8;height:4px;"></span><span style="width:10px;height:6px;background:#cbd5e1;"></span></div>`
      + `<div style="display:flex;align-items:center;gap:4px;"><span style="width:12px;height:7px;border-radius:2px;background:${accent};"></span><span style="flex:1;border-bottom:1px dotted #94a3b8;height:4px;"></span><span style="width:10px;height:6px;background:#cbd5e1;"></span></div>`
      + `<div style="display:flex;align-items:center;gap:4px;"><span style="width:12px;height:7px;border-radius:2px;background:${accent};"></span><span style="flex:1;border-bottom:1px dotted #94a3b8;height:4px;"></span><span style="width:10px;height:6px;background:#cbd5e1;"></span></div></div>`;
  }

  return `<div class="tpl-swatch-thumb" style="${cardStyle}padding:7px;gap:6px;">`
    + `<div style="height:14px;border-radius:3px;background:${headerBg};opacity:.92;"></div>`
    + rowsHtml + `</div>`;
}

function openTemplatePicker(kind) {
  const isCover = kind === "cover";
  const currentId = isCover
    ? (document.getElementById("manCoverTemplate")?.value || "cover_01")
    : (document.getElementById("manTocTemplate")?.value || "toc_01");

  tplPickerState = { kind: isCover ? "cover" : "toc", candidateId: currentId };
  document.getElementById("tplModalTitle").textContent = isCover
    ? "Preview Cover Page Designs (50 Templates)"
    : "Preview Table of Contents Styles (10 Templates)";
  document.getElementById("tplModalSub").textContent = isCover
    ? "Click any cover card on the left to inspect its live design before confirming selection."
    : "Click any Table of Contents style on the left to inspect its live layout before confirming.";

  const searchEl = document.getElementById("tplSearchInput");
  if (searchEl) searchEl.value = "";

  renderTemplatePickerGrid();
  selectTemplateCandidate(currentId);
  document.getElementById("tplPreviewModal").classList.remove("hidden");
}

function renderTemplatePickerGrid() {
  const grid = document.getElementById("tplGalleryGrid");
  if (!grid) return;
  const isCover = tplPickerState.kind === "cover";
  const items = isCover ? coverCatalog : tocCatalog;
  const q = (document.getElementById("tplSearchInput")?.value || "").trim().toLowerCase();
  const savedId = isCover
    ? document.getElementById("manCoverTemplate")?.value
    : document.getElementById("manTocTemplate")?.value;

  const filtered = items.filter(item => {
    if (!q) return true;
    const hay = `${item.id} ${item.name} ${item.palette || ""} ${item.archetype || ""} ${item.variant || ""}`.toLowerCase();
    return hay.includes(q);
  });

  if (!filtered.length) {
    grid.innerHTML = `<div style="grid-column:1/-1;padding:18px;color:var(--muted);text-align:center;">No templates matched "${escapeHtml(q)}".</div>`;
    return;
  }

  grid.innerHTML = filtered.map(item => {
    const isCand = item.id === tplPickerState.candidateId;
    const isSaved = item.id === savedId;
    const thumb = isCover ? _coverSwatchVisualHtml(item) : _tocSwatchVisualHtml(item);
    const numTxt = escapeHtml(item.id.replace("_", " #").toUpperCase());
    const badge = isSaved ? `<span class="tpl-swatch-badge">Current</span>` : (item.palette ? `<span class="tpl-swatch-badge">${escapeHtml(item.palette)}</span>` : "");
    const subTxt = isCover ? (item.archetype || "").replace(/_/g, " ") : (item.variant || "TOC layout").replace(/_/g, " ");
    return `
      <button type="button" class="tpl-swatch-card ${isCand ? "is-candidate" : ""}" data-tpl-id="${escapeAttr(item.id)}" onclick="selectTemplateCandidate('${escapeAttr(item.id)}')">
        ${thumb}
        <div class="tpl-swatch-meta">
          <span class="tpl-swatch-num">${numTxt}</span>
          ${badge}
        </div>
        <div class="tpl-swatch-title">${escapeHtml(item.name)}</div>
        <div class="tpl-swatch-sub">${escapeHtml(subTxt)}</div>
      </button>
    `;
  }).join("");
}

function selectTemplateCandidate(templateId) {
  tplPickerState.candidateId = templateId;
  const isCover = tplPickerState.kind === "cover";
  const items = isCover ? coverCatalog : tocCatalog;
  const item = items.find(x => x.id === templateId);
  const label = item ? item.name : templateId;

  document.querySelectorAll("#tplGalleryGrid .tpl-swatch-card").forEach(el => {
    el.classList.toggle("is-candidate", el.getAttribute("data-tpl-id") === templateId);
  });

  const titleEl = document.getElementById("tplLiveTitle");
  const footerEl = document.getElementById("tplFooterCandidateName");
  const frameEl = document.getElementById("tplModalPreviewFrame");
  if (titleEl) titleEl.textContent = label;
  if (footerEl) footerEl.textContent = label;
  if (frameEl) frameEl.src = buildTemplatePreviewUrl(tplPickerState.kind, templateId);
}

async function confirmTemplateSelection() {
  const isCover = tplPickerState.kind === "cover";
  const chosenId = tplPickerState.candidateId;
  const sel = document.getElementById(isCover ? "manCoverTemplate" : "manTocTemplate");
  if (sel) sel.value = chosenId;

  closeTemplatePicker();
  updateTemplateMiniPreviews();

  const items = isCover ? coverCatalog : tocCatalog;
  const item = items.find(x => x.id === chosenId);
  showToast(`Applied ${isCover ? "Cover Design" : "TOC Style"}: ${item ? item.name : chosenId}`);

  if (currentProject) {
    clearTimeout(filterSaveTimer);
    await saveCurrentConfig();
    refreshPreview();
  }
}

function closeTemplatePicker() {
  const modal = document.getElementById("tplPreviewModal");
  if (modal) modal.classList.add("hidden");
}

document.addEventListener("keydown", e => {
  if (e.key === "Escape") {
    const modal = document.getElementById("tplPreviewModal");
    if (modal && !modal.classList.contains("hidden")) closeTemplatePicker();
    const delModal = document.getElementById("deleteProjectModal");
    if (delModal && !delModal.classList.contains("hidden")) closeDeleteProjectModal();
  }
});
document.addEventListener("click", e => {
  const modal = document.getElementById("tplPreviewModal");
  if (e.target === modal) closeTemplatePicker();
  const delModal = document.getElementById("deleteProjectModal");
  if (e.target === delModal) closeDeleteProjectModal();
});

document.addEventListener("DOMContentLoaded", async () => {
  const savedTheme = localStorage.getItem("mf_studio_theme") || "scientific_light";
  setStudioTheme(savedTheme);
  initCategoryFilters();
  mountSharedDesignStudio("step2DesignMount");
  await initTemplateCatalogs();
  await refreshProjectDropdown();
  document.getElementById("projectSelect").addEventListener("change", async (e) => {
    if (!e.target.value) return;
    const res = await fetch(`/api/projects/${e.target.value}`);
    if (res.ok) {
      populateFormFromProject(await res.json());
      if (document.getElementById("tab-manual")?.classList.contains("active")) {
        refreshPreview();
      }
      showToast("Project loaded");
    }
  });
});

function newBlankProject() {
  currentProject = null;
  selectedPageId = null;
  document.getElementById("projName").value = "New Software Manual";
  document.getElementById("targetUrl").value = "";
  document.getElementById("loginUrl").value = "";
  document.getElementById("loginUser").value = "";
  document.getElementById("loginPass").value = "";
  document.getElementById("screensList").innerHTML = "";
  document.getElementById("screenCountBadge").textContent = "0";
  showToast("Started fresh project configuration");
}

function loadDemoPreset() {
  const origin = window.location.origin;
  currentProject = null;
  document.getElementById("projName").value = "NexusERP Demo Manual";
  document.getElementById("targetUrl").value = `${origin}/demo-app/dashboard`;
  document.getElementById("softNameEn").value = "NexusERP Business Suite";
  document.getElementById("softNameBn").value = "নেক্সাস ইআরপি বিজনেস স্যুইট";
  document.getElementById("softVersion").value = "v2.4";
  document.getElementById("softOrg").value = "Nexus Systems Ltd";
  document.getElementById("loginMode").value = "auto_detect";
  document.getElementById("loginUrl").value = `${origin}/demo-app/login`;
  document.getElementById("loginUser").value = "admin";
  document.getElementById("loginPass").value = "admin123";
  toggleLoginFields();
  showToast("Built-in Demo Software loaded! Click 'Launch Browser & Capture Screens' or Save.");
}

async function saveCurrentConfig() {
  const payload = gatherConfigsFromForm();
  if (!payload.crawl_config.target_url && payload.login_config.login_url) {
    payload.crawl_config.target_url = payload.login_config.login_url;
    document.getElementById("targetUrl").value = payload.login_config.login_url;
  }
  if (!payload.crawl_config.target_url) {
    showToast("Please enter your Software URL or Login URL first.");
    return null;
  }
  let res;
  if (currentProject && currentProject.id) {
    res = await fetch(`/api/projects/${currentProject.id}/config`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
  } else {
    res = await fetch("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
  }
  if (!res.ok) {
    showToast("Failed to save project");
    return null;
  }
  const proj = await res.json();
  currentProject = proj;
  await refreshProjectDropdown();
  showToast("Project saved!");
  return proj;
}

async function saveAndGoCrawl() {
  await saveCurrentConfig();
  switchTab("tab-crawl", document.querySelectorAll(".step-tab")[1]);
}

async function startCrawlFlow() {
  const proj = await saveCurrentConfig();
  if (!proj) return;
  crawlStartedAt = Date.now();
  crawlSessionActive = true;
  clearInterval(crawlElapsedTimer);
  crawlElapsedTimer = setInterval(() => {
    const elBadge = document.getElementById("crawlElapsedBadge");
    if (elBadge && crawlStartedAt) elBadge.textContent = _fmtElapsed(Date.now() - crawlStartedAt);
  }, 1000);
  switchTab("tab-screens", document.querySelectorAll(".step-tab")[2]);
  proj.crawl_status = "running";
  currentProject = proj;
  updateCrawlUIState();
  await fetch(`/api/projects/${proj.id}/crawl/start`, { method: "POST" });
  startPollingProject(proj.id);
}

function startPollingProject(pid) {
  clearInterval(pollTimer);
  const tick = async () => {
    const res = await fetch(`/api/projects/${pid}`);
    if (!res.ok) return;
    const proj = await res.json();
    populateFormFromProject(proj);
    if (proj.crawl_status === "completed" || proj.crawl_status === "failed") {
      clearInterval(pollTimer);
      clearInterval(crawlElapsedTimer);
      await refreshProjectDropdown();
      showToast(
        proj.crawl_status === "completed"
          ? `Capture Complete! ${(proj.pages || []).length} screens captured.`
          : "Crawl stopped with error"
      );
    }
  };
  tick();
  pollTimer = setInterval(tick, 1400);
}

async function confirmManualLogin() {
  if (!currentProject) return;
  await fetch(`/api/projects/${currentProject.id}/crawl/confirm-login`, { method: "POST" });
  showToast("Resuming crawl with authenticated session...");
}

async function switchToInteractiveAndRetry() {
  document.getElementById("loginMode").value = "interactive_manual";
  toggleLoginFields();
  showToast("Opening visible browser — please sign in, then click 'I'm Logged In — Continue Crawl'!");
  await startCrawlFlow();
}

async function stopCrawlFlow() {
  if (!currentProject) return;
  await fetch(`/api/projects/${currentProject.id}/crawl/stop`, { method: "POST" });
  showToast("Stopping crawler...");
}

function updateCrawlUIState() {
  if (!currentProject) return;
  const st = currentProject.crawl_status || "idle";
  const isBusy = st === "running" || st === "waiting_login";
  const pages = currentProject.pages || [];
  const incCount = pages.filter(p => p.included).length;

  const dot = document.getElementById("crawlStatusDot");
  dot.className = `status-dot ${st}`;
  const labels = {
    idle: "Idle — Ready to crawl",
    running: "Crawling & Capturing Ongoing...",
    waiting_login: "Action Required: Complete Login in Browser Window, then click Continue!",
    completed: "Completed — Capture Finished & Ready for Manual",
    failed: "Crawl Failed or Cancelled"
  };
  document.getElementById("crawlStatusLabel").textContent = labels[st] || st;
  document.getElementById("btnConfirmLogin").classList.toggle("hidden", st !== "waiting_login");

  const barCard = document.getElementById("crawlBarCard");
  if (barCard) {
    barCard.classList.toggle("is-running", isBusy);
    barCard.classList.toggle("is-completed", st === "completed" && pages.length > 0);
  }
  document.getElementById("crawlActiveSpinner")?.classList.toggle("hidden", st !== "running");
  document.getElementById("crawlProgressWrap")?.classList.toggle("hidden", !isBusy);
  document.getElementById("crawlElapsedBadge")?.classList.toggle("hidden", !isBusy && !crawlStartedAt);
  if (isBusy && crawlStartedAt) {
    const elBadge = document.getElementById("crawlElapsedBadge");
    if (elBadge) elBadge.textContent = _fmtElapsed(Date.now() - crawlStartedAt);
  }

  const lastLog = (currentProject.crawl_log || []).slice(-1)[0] || "";
  const curActEl = document.getElementById("crawlCurrentAction");
  if (curActEl) {
    curActEl.textContent = lastLog;
    curActEl.classList.toggle("hidden", !isBusy || !lastLog);
  }

  const completeBanner = document.getElementById("crawlCompleteBanner");
  if (completeBanner) {
    const showDone = st === "completed" && pages.length > 0;
    completeBanner.classList.toggle("hidden", !showDone);
    if (showDone) {
      document.getElementById("crawlCompleteSummary").textContent =
        `${pages.length} screens captured (${incCount} included in TOC & manual).`;
    }
  }

  // Persistent Global Topbar Status Pill & Browser Tab Title
  const pill = document.getElementById("topbarCrawlPill");
  const pillTxt = document.getElementById("topbarCrawlText");
  const pillSpin = document.getElementById("topbarCrawlSpinner");
  if (pill && pillTxt) {
    if (isBusy) {
      pill.classList.remove("hidden", "is-done", "is-failed");
      if (pillSpin) pillSpin.classList.remove("hidden");
      pillTxt.textContent = st === "waiting_login"
        ? `Login Needed (${pages.length})`
        : `Crawling Ongoing (${pages.length})`;
      document.title = `[Crawling (${pages.length})...] ManualForge Studio`;
    } else if (st === "completed" && crawlSessionActive) {
      pill.classList.remove("hidden", "is-failed");
      pill.classList.add("is-done");
      if (pillSpin) pillSpin.classList.add("hidden");
      pillTxt.textContent = `Capture Complete (${pages.length})`;
      document.title = `[Done: ${pages.length} screens] ManualForge Studio`;
    } else if (st === "failed" && crawlSessionActive) {
      pill.classList.remove("hidden", "is-done");
      pill.classList.add("is-failed");
      if (pillSpin) pillSpin.classList.add("hidden");
      pillTxt.textContent = "Crawl Stopped / Error";
      document.title = "[Stopped] ManualForge Studio";
    } else {
      pill.classList.add("hidden");
      document.title = DEFAULT_DOC_TITLE;
    }
  }

  const logDet = document.getElementById("crawlLogDetails");
  if (logDet) logDet.open = isBusy;

  const logsText = (currentProject.crawl_log || []).join("\n");
  const needsManual = logsText.includes("CAPTCHA_REQUIRED") || logsText.includes("Login form still visible");
  document.getElementById("btnSwitchInteractive").classList.toggle("hidden", !needsManual || st === "waiting_login");
  document.getElementById("captchaAlertBanner").classList.toggle("hidden", !needsManual || st === "waiting_login");
  if (needsManual) {
    document.getElementById("captchaAlertText").textContent = logsText.includes("CAPTCHA_REQUIRED")
      ? "This login page is protected by a CAPTCHA/human verification. Click 'Open Visible Browser & Log In Manually' so you can sign in yourself and then capture the whole software."
      : "Automated login stayed on the login page. Click 'Open Visible Browser & Log In Manually' to sign in directly or check your username/password.";
  }

  document.getElementById("screenCountBadge").textContent = String(pages.length);
  document.getElementById("crawlStatsLine").textContent = `${pages.length} captured screens (${incCount} included in manual)`;
  document.getElementById("crawlLogBox").textContent = (currentProject.crawl_log || []).join("\n") || "Waiting...";

  // Scientific Telemetry Strip
  const totalCallouts = pages.reduce((acc, p) => acc + (p.ui_elements || []).filter(e => e.included !== false).length, 0);
  const totalFields = pages.reduce((acc, p) => acc + (p.form_fields || []).length, 0);
  const totalReqFields = pages.reduce((acc, p) => acc + (p.form_fields || []).filter(f => f.required).length, 0);
  const totalButtons = pages.reduce((acc, p) => acc + (p.buttons || []).length, 0);
  const totalTables = pages.reduce((acc, p) => acc + (p.tables || []).length, 0);
  const reqCov = totalFields > 0 ? Math.round((totalReqFields / totalFields) * 100) : 100;

  document.getElementById("telScreens").textContent = String(pages.length);
  document.getElementById("telCallouts").textContent = String(totalCallouts);
  document.getElementById("telFields").textContent = String(totalFields);
  document.getElementById("telButtons").textContent = String(totalButtons);
  document.getElementById("telTables").textContent = String(totalTables);
  document.getElementById("telCoverage").textContent = `${reqCov}%`;
}

function renderScreensList() {
  const list = document.getElementById("screensList");
  if (!currentProject || !currentProject.pages) {
    list.innerHTML = "";
    return;
  }
  const q = (document.getElementById("screenSearch").value || "").toLowerCase();
  const cat = document.getElementById("screenCatFilter").value;

  const filtered = currentProject.pages.filter(p => {
    if (cat && p.category !== cat) return false;
    if (q) {
      const text = `${p.page_title} ${p.h1_title} ${p.url} ${p.category} ${p.state_label} ${p.doc?.title_en || ""} ${p.doc?.title_bn || ""}`.toLowerCase();
      if (!text.includes(q)) return false;
    }
    return true;
  });

  list.innerHTML = "";
  filtered.forEach((p, idx) => {
    const title = p.doc?.title_en || p.h1_title || p.page_title || p.path;
    const thumbFile = (p.screenshot_annotated_rel || p.screenshot_clean_rel || "").split("/").pop();
    const shotUrl = thumbFile ? `/api/projects/${currentProject.id}/screenshots/${thumbFile}?preview=1` : "";
    const item = document.createElement("div");
    item.className = `screen-item ${p.included ? "" : "excluded"} ${selectedPageId === p.id ? "active" : ""}`;
    item.onclick = () => selectScreenInspector(p.id);

    item.innerHTML = `
      <input type="checkbox" ${p.included ? "checked" : ""} onclick="event.stopPropagation(); togglePageIncluded('${p.id}', this.checked)" title="Include in Manual" />
      <img class="screen-thumb" loading="lazy" decoding="async" src="${shotUrl}" alt="" />
      <div class="screen-meta">
        <div class="screen-title">${idx + 1}. ${escapeHtml(title)}</div>
        <div class="screen-sub">${escapeHtml(p.doc?.title_bn || "")}</div>
        <div class="screen-sub">${escapeHtml(p.category)} • ${escapeHtml(p.state_label)}</div>
      </div>
      <div class="screen-controls" onclick="event.stopPropagation()">
        <button class="mini-btn" onclick="movePage('${p.id}', -1)" title="Move Up">&uarr;</button>
        <button class="mini-btn" onclick="movePage('${p.id}', 1)" title="Move Down">&darr;</button>
        <button class="mini-btn danger-del" onclick="deleteCapturedPage('${p.id}')" title="Delete Screen (Auto-Updates TOC)">&times;</button>
      </div>
    `;
    list.appendChild(item);
  });

  if (selectedPageId) {
    renderInspectorContent(selectedPageId);
  }
}

function selectScreenInspector(pid) {
  selectedPageId = pid;
  renderScreensList();
}

function renderInspectorContent(pid) {
  const box = document.getElementById("screenInspector");
  const p = (currentProject?.pages || []).find(x => x.id === pid);
  if (!p) return;
  const annotFile = (p.screenshot_annotated_rel || "").split("/").pop();
  const cleanFile = (p.screenshot_clean_rel || "").split("/").pop();
  const d = p.doc || {};
  const cacheBust = Date.now();

  const uiChips = (p.ui_elements || []).map(el => `
    <label class="fn-chip">
      <input type="checkbox" class="insp-el-chk" value="${el.index}" ${el.included !== false ? "checked" : ""} />
      <span><strong>#${el.index}</strong> ${escapeHtml(el.label)} <small class="muted">(${escapeHtml(el.element_type)})</small></span>
    </label>
  `).join("");

  const fieldChips = (p.form_fields || []).map(f => `
    <label class="fn-chip">
      <input type="checkbox" class="insp-fld-chk" value="${escapeAttr(f.name)}" ${f.included !== false ? "checked" : ""} />
      <span>${escapeHtml(f.label)} <small class="muted">(${escapeHtml(f.field_type)})</small></span>
    </label>
  `).join("");

  const btnChips = (p.buttons || []).map(b => `
    <label class="fn-chip">
      <input type="checkbox" class="insp-btn-chk" value="${escapeAttr(b.label)}" ${b.included !== false ? "checked" : ""} />
      <span>Btn: ${escapeHtml(b.label)}</span>
    </label>
  `).join("");

  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
      <strong>${escapeHtml(p.url)}</strong>
      <span class="pill">${p.ui_elements.length} callouts • ${p.form_fields.length} fields • ${p.tables.length} tables</span>
    </div>
    <div class="insp-shots">
      <div class="insp-shot-frame">
        <div class="muted"><strong>Annotated Diagram (Round + Arrow + Function Comment Box)</strong></div>
        ${annotFile ? `<img src="/api/projects/${currentProject.id}/screenshots/${annotFile}?preview=1&t=${cacheBust}" alt="Annotated" />` : `<div class="muted" style="padding:20px;">No annotated diagram</div>`}
      </div>
      <div class="insp-shot-frame">
        <div class="muted"><strong>Clean Screen Capture</strong></div>
        ${cleanFile ? `<img src="/api/projects/${currentProject.id}/screenshots/${cleanFile}?preview=1&t=${cacheBust}" alt="Clean" />` : `<div class="muted" style="padding:20px;">No clean capture</div>`}
      </div>
    </div>

    <div class="fn-picker-box">
      <div class="fn-picker-head">
        <strong>Select Functions &amp; UI Items to Mark Up &amp; Document on This Screen</strong>
        <div>
          <button class="btn sm ghost" onclick="toggleAllInspectorItems(true)">Select All Items</button>
          <button class="btn sm ghost" onclick="toggleAllInspectorItems(false)">Deselect All</button>
        </div>
      </div>
      <div class="fn-checklist">${uiChips || '<span class="muted">No callout items detected</span>'}</div>
      ${fieldChips ? `<div class="muted" style="margin-top:8px;"><strong>Form Fields:</strong></div><div class="fn-checklist">${fieldChips}</div>` : ""}
      ${btnChips ? `<div class="muted" style="margin-top:8px;"><strong>Action Buttons:</strong></div><div class="fn-checklist">${btnChips}</div>` : ""}
    </div>

    <div class="grid-3-sm">
      <label>Module Group
        <input id="editModGroup" type="text" value="${escapeAttr(p.module_group || "")}" />
      </label>
      <label>English Title
        <input id="editTitleEn" type="text" value="${escapeAttr(d.title_en || "")}" />
      </label>
      <label>Bangla Title (বাংলা শিরোনাম)
        <input id="editTitleBn" type="text" value="${escapeAttr(d.title_bn || "")}" />
      </label>
    </div>
    <div class="grid-2-sm">
      <label>English Summary
        <textarea id="editSumEn" rows="3">${escapeHtml(d.summary_en || "")}</textarea>
      </label>
      <label>Bangla Summary (বাংলা বিবরণ)
        <textarea id="editSumBn" rows="3">${escapeHtml(d.summary_bn || "")}</textarea>
      </label>
    </div>
    <div class="grid-2-sm">
      <label>Steps (English, one per line)
        <textarea id="editStepsEn" rows="4">${escapeHtml((d.steps_en || []).join("\n"))}</textarea>
      </label>
      <label>Steps (বাংলা, প্রতি লাইনে একটি ধাপ)
        <textarea id="editStepsBn" rows="4">${escapeHtml((d.steps_bn || []).join("\n"))}</textarea>
      </label>
    </div>
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
      <button class="btn danger" onclick="deleteCapturedPage('${p.id}')">Delete Screen (Auto-Updates TOC)</button>
      <div style="display:flex;gap:8px;">
        <button class="btn accent-outline" onclick="savePageEdits('${p.id}', true)">Save &amp; Re-Render Markup Diagram</button>
        <button class="btn primary" onclick="savePageEdits('${p.id}', false)">Save Screen Content</button>
      </div>
    </div>
  `;
}

function toggleAllInspectorItems(checked) {
  document.querySelectorAll(".insp-el-chk, .insp-fld-chk, .insp-btn-chk").forEach(c => {
    c.checked = checked;
  });
}

async function savePageEdits(pid, andReannotate = false) {
  if (!currentProject) return;
  const body = {
    module_group: document.getElementById("editModGroup").value,
    title_en: document.getElementById("editTitleEn").value,
    title_bn: document.getElementById("editTitleBn").value,
    summary_en: document.getElementById("editSumEn").value,
    summary_bn: document.getElementById("editSumBn").value,
    steps_en: document.getElementById("editStepsEn").value.split(/\r?\n/).filter(Boolean),
    steps_bn: document.getElementById("editStepsBn").value.split(/\r?\n/).filter(Boolean),
    included_element_indices: Array.from(document.querySelectorAll(".insp-el-chk:checked")).map(c => parseInt(c.value, 10)),
    included_field_names: Array.from(document.querySelectorAll(".insp-fld-chk:checked")).map(c => c.value),
    included_button_labels: Array.from(document.querySelectorAll(".insp-btn-chk:checked")).map(c => c.value)
  };
  const res = await fetch(`/api/projects/${currentProject.id}/pages/${pid}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body)
  });
  if (res.ok) {
    const updated = await res.json();
    const idx = currentProject.pages.findIndex(x => x.id === pid);
    if (idx >= 0) currentProject.pages[idx] = updated;
    if (andReannotate) {
      await reannotateImagesNow();
    }
    updateCrawlUIState();
    renderScreensList();
    refreshPreview();
    showToast("Screen content & selected items saved — TOC & preview updated!");
  }
}

async function deleteCapturedPage(pid) {
  if (!currentProject) return;
  const p = (currentProject.pages || []).find(x => x.id === pid);
  const lbl = p ? (p.doc?.title_en || p.h1_title || p.page_title || pid) : pid;
  if (!window.confirm(`Delete captured screen "${lbl}"?\n\nThe Table of Contents and manual sections will update automatically.`)) {
    return;
  }
  const res = await fetch(`/api/projects/${currentProject.id}/pages/${pid}`, { method: "DELETE" });
  if (res.ok) {
    const data = await res.json();
    currentProject.pages = data.pages || [];
    if (selectedPageId === pid) {
      selectedPageId = currentProject.pages[0]?.id || null;
      const box = document.getElementById("screenInspector");
      if (box && !selectedPageId) box.innerHTML = `<div class="empty-state">Select a screen to inspect or edit.</div>`;
    }
    updateCrawlUIState();
    renderScreensList();
    refreshPreview();
    showToast(`Deleted "${lbl}" — Table of Contents automatically updated!`);
  } else {
    showToast("Failed to delete screen.");
  }
}

async function togglePageIncluded(pid, included) {
  if (!currentProject) return;
  await fetch(`/api/projects/${currentProject.id}/pages/${pid}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ included })
  });
  const p = currentProject.pages.find(x => x.id === pid);
  if (p) p.included = included;
  updateCrawlUIState();
  renderScreensList();
  syncSegmentedPills();
  updateTemplateMiniPreviews();
  refreshPreview();
}

async function bulkToggleScreens(includeAll) {
  if (!currentProject) return;
  const ids = includeAll ? currentProject.pages.map(p => p.id) : [];
  const res = await fetch(`/api/projects/${currentProject.id}/pages/bulk-filter`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ included_ids: ids })
  });
  if (res.ok) {
    const data = await res.json();
    currentProject.pages = data.pages;
    updateCrawlUIState();
    renderScreensList();
    refreshPreview();
  }
}

async function movePage(pid, delta) {
  if (!currentProject) return;
  const pages = currentProject.pages;
  const idx = pages.findIndex(p => p.id === pid);
  const targetIdx = idx + delta;
  if (idx < 0 || targetIdx < 0 || targetIdx >= pages.length) return;
  [pages[idx], pages[targetIdx]] = [pages[targetIdx], pages[idx]];
  const orderedIds = pages.map(p => p.id);
  const res = await fetch(`/api/projects/${currentProject.id}/pages/bulk-filter`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ordered_ids: orderedIds })
  });
  if (res.ok) {
    const data = await res.json();
    currentProject.pages = data.pages;
    renderScreensList();
    refreshPreview();
  }
}

function syncSegmentedPills() {
  document.querySelectorAll(".seg-pills[data-seg-for]").forEach(group => {
    const selId = group.getAttribute("data-seg-for");
    const sel = document.getElementById(selId);
    const val = sel ? sel.value : "";
    group.querySelectorAll(".seg-btn").forEach(btn => {
      btn.classList.toggle("active", btn.getAttribute("data-val") === val);
    });
  });
}

function pickSegOption(selectId, value) {
  const sel = document.getElementById(selectId);
  if (!sel) return;
  sel.value = value;
  syncSegmentedPills();
  sel.dispatchEvent(new Event("change", { bubbles: true }));
}

async function onDetailLevelChange() {
  syncSegmentedPills();
  const lvl = document.getElementById("manDetailLevel").value;
  const isDetailed = lvl === "detailed";
  document.getElementById("incCover").checked = true;
  document.getElementById("incToc").checked = true;
  document.getElementById("incOverview").checked = isDetailed;
  document.getElementById("incLoginGuide").checked = isDetailed;
  document.getElementById("incNavMap").checked = isDetailed;
  document.getElementById("incSteps").checked = isDetailed;
  document.getElementById("incCallouts").checked = true;
  document.getElementById("incFields").checked = isDetailed;
  document.getElementById("incButtons").checked = isDetailed;
  document.getElementById("incTables").checked = isDetailed;
  document.getElementById("incTips").checked = isDetailed;
  document.getElementById("incFaq").checked = isDetailed;
  document.getElementById("incGlossary").checked = isDetailed;
  document.getElementById("incTechUrls").checked = isDetailed;
  if (currentProject) {
    clearTimeout(filterSaveTimer);
    await saveCurrentConfig();
    refreshPreview();
    showToast(isDetailed ? "Switched to Detailed User Manual" : "Switched to Concise Summary Manual (Cover + TOC + Image + Function Table)");
  }
}

async function onImageSizeChange() {
  syncSegmentedPills();
  const mode = document.getElementById("manImageSize").value;
  if (currentProject) {
    clearTimeout(filterSaveTimer);
    await saveCurrentConfig();
    refreshPreview();
    const labelMap = {
      full_page: "Switched to 100% Full-Page Showcase",
      three_quarter: "Switched to 75% Balanced Showcase",
      half_page: "Switched to 50% Compact View"
    };
    showToast(labelMap[mode] || "Updated image presentation size");
  }
}

function applyManualFiltersDebounced() {
  clearTimeout(filterSaveTimer);
  filterSaveTimer = setTimeout(async () => {
    if (!currentProject) return;
    await saveCurrentConfig();
    updateTemplateMiniPreviews();
    refreshPreview();
  }, 350);
}

async function rerenderWholeManual(switchToPreviewTab = false) {
  if (!currentProject) {
    showToast("Save or select a project first.");
    return;
  }
  await saveCurrentConfig();
  showToast("Re-rendering entire manual (diagrams, styles, typography & writeups)...");
  const res = await fetch(`/api/projects/${currentProject.id}/rerender`, { method: "POST" });
  if (res.ok) {
    const data = await res.json();
    if (data.project) populateFormFromProject(data.project);
    if (switchToPreviewTab) {
      switchTab("tab-manual", document.querySelectorAll(".step-tab")[3]);
    } else {
      refreshPreview();
    }
    showToast(`Entire manual re-rendered across ${data.rendered || 0} diagrams!`);
  } else {
    showToast("Failed to re-render manual.");
  }
}

async function downloadProjectToComputer() {
  const saved = await saveCurrentConfig();
  const pid = saved?.id || currentProject?.id;
  if (!pid) {
    showToast("Select a project or enter Target URL before exporting.");
    return;
  }
  showToast("Exporting project & screenshots (.mfproj.zip) to your computer...");
  const a = document.createElement("a");
  a.href = `/api/projects/${pid}/download-bundle?t=${Date.now()}`;
  a.download = "";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function triggerImportBundle() {
  document.getElementById("importBundleInput")?.click();
}

async function handleImportBundleFile(inputEl) {
  const file = inputEl?.files?.[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("bundle", file);
  showToast("Uploading & loading project from computer...");
  try {
    const res = await fetch("/api/projects/import-bundle", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      showToast(`Upload failed: ${err.detail || res.statusText}`);
      return;
    }
    const proj = await res.json();
    populateFormFromProject(proj);
    await refreshProjectDropdown();
    if (document.getElementById("tab-manual")?.classList.contains("active")) {
      refreshPreview();
    } else if ((proj.pages || []).length > 0 && document.getElementById("tab-target")?.classList.contains("active")) {
      switchTab("tab-screens", document.querySelectorAll(".step-tab")[2]);
    }
    showToast(`Project imported: ${proj.name} (${(proj.pages || []).length} screens)`);
  } finally {
    inputEl.value = "";
  }
}

function openDeleteProjectModal() {
  const selId = currentProject?.id || document.getElementById("projectSelect")?.value;
  if (!selId) {
    showToast("Select a saved project first to delete.");
    return;
  }
  const pName = currentProject?.name || document.getElementById("projectSelect")?.selectedOptions?.[0]?.textContent || selId;
  document.getElementById("delModalTitle").textContent = "Delete Project?";
  document.getElementById("delModalText").textContent = `Do you want to delete project "${pName}"?`;
  document.getElementById("delModalWarn").classList.add("hidden");
  document.getElementById("delStep1Actions").classList.remove("hidden");
  document.getElementById("delStep2Actions").classList.add("hidden");
  document.getElementById("deleteProjectModal").setAttribute("data-delete-id", selId);
  document.getElementById("deleteProjectModal").classList.remove("hidden");
}

function advanceDeleteStep() {
  document.getElementById("delModalTitle").textContent = "Final Confirmation";
  document.getElementById("delModalWarn").classList.remove("hidden");
  document.getElementById("delStep1Actions").classList.add("hidden");
  document.getElementById("delStep2Actions").classList.remove("hidden");
}

function closeDeleteProjectModal() {
  document.getElementById("deleteProjectModal")?.classList.add("hidden");
}

async function confirmFinalDeleteProject() {
  const modal = document.getElementById("deleteProjectModal");
  const delId = modal?.getAttribute("data-delete-id");
  if (!delId) return;
  closeDeleteProjectModal();
  const res = await fetch(`/api/projects/${delId}`, { method: "DELETE" });
  if (res.ok) {
    if (currentProject && currentProject.id === delId) {
      newBlankProject();
      document.getElementById("manualPreviewFrame").src = "about:blank";
    }
    await refreshProjectDropdown();
    showToast("Project permanently deleted.");
  } else {
    showToast("Failed to delete project.");
  }
}

async function applyManualFiltersAndReannotate() {
  if (!currentProject) return;
  await saveCurrentConfig();
  await reannotateImagesNow();
  refreshPreview();
}

async function reannotateImagesNow() {
  if (!currentProject) return;
  await saveCurrentConfig();
  showToast("Rendering marked-up UI diagrams...");
  const res = await fetch(`/api/projects/${currentProject.id}/reannotate`, { method: "POST" });
  if (res.ok) {
    refreshPreview();
    showToast("Diagrams updated with selected markup & functions!");
  }
}

async function regenerateDocs(useAi) {
  if (!currentProject) return;
  await saveCurrentConfig();
  showToast(useAi ? "Enhancing documentation with Gemini AI..." : "Rebuilding bilingual documentation...");
  const res = await fetch(`/api/projects/${currentProject.id}/docs/regenerate`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      use_ai: useAi,
      api_key: document.getElementById("geminiKey").value.trim() || null,
      model_name: document.getElementById("geminiModel").value.trim() || "gemini-2.5-flash"
    })
  });
  if (res.ok) {
    populateFormFromProject(await res.json());
    refreshPreview();
    showToast("Documentation rebuilt!");
  }
}

function refreshPreview() {
  if (!currentProject) return;
  document.getElementById("manualPreviewFrame").src = `/api/projects/${currentProject.id}/preview?t=${Date.now()}`;
}

let _exportInFlight = false;

async function downloadExport(fmt) {
  if (!currentProject) {
    showToast("Save and crawl a project first.");
    return;
  }
  if (_exportInFlight) {
    showToast("Another export is currently generating. Please wait...");
    return;
  }
  _exportInFlight = true;
  try {
    await saveCurrentConfig();
    showToast(`Preparing ${fmt.toUpperCase()} export... Large manuals may take a moment.`);
    const res = await fetch(`/api/projects/${currentProject.id}/export/${fmt}/prepare`, { method: "POST" });
    if (!res.ok) {
      let msg = `${res.status} ${res.statusText}`;
      try {
        const errJson = await res.json();
        if (errJson && errJson.detail) msg = errJson.detail;
      } catch (_) {}
      showToast(`Export failed: ${msg}`);
      return;
    }

    const data = await res.json();
    const a = document.createElement("a");
    a.href = data.download_url;
    a.download = data.filename || "";
    document.body.appendChild(a);
    a.click();
    a.remove();
    const mb = data.size_bytes ? ` (${(data.size_bytes / (1024 * 1024)).toFixed(1)} MB)` : "";
    showToast(`${fmt.toUpperCase()} ready: ${data.filename}${mb}`);
  } catch (err) {
    showToast(`Download error: ${err?.message || err}`);
  } finally {
    _exportInFlight = false;
  }
}

function toggleCustomUiForm() {
  document.getElementById("customUiBox").classList.toggle("hidden");
}

async function submitCustomUi() {
  const proj = await saveCurrentConfig();
  if (!proj) return;
  const titleEn = document.getElementById("custTitleEn").value.trim();
  const fileEl = document.getElementById("custFile");
  if (!titleEn || !fileEl.files || !fileEl.files[0]) {
    showToast("Please enter a UI Title and select a screenshot image.");
    return;
  }
  const fd = new FormData();
  fd.append("title_en", titleEn);
  fd.append("title_bn", document.getElementById("custTitleBn").value.trim());
  fd.append("summary_en", document.getElementById("custSumEn").value.trim());
  fd.append("summary_bn", document.getElementById("custSumBn").value.trim());
  fd.append("steps_en", document.getElementById("custStepsEn").value.trim());
  fd.append("steps_bn", document.getElementById("custStepsBn").value.trim());
  fd.append("screenshot", fileEl.files[0]);

  const res = await fetch(`/api/projects/${proj.id}/pages/add-custom`, {
    method: "POST",
    body: fd
  });
  if (res.ok) {
    const added = await res.json();
    currentProject.pages.push(added);
    selectedPageId = added.id;
    document.getElementById("customUiBox").classList.add("hidden");
    document.getElementById("custTitleEn").value = "";
    document.getElementById("custTitleBn").value = "";
    document.getElementById("custSumEn").value = "";
    document.getElementById("custSumBn").value = "";
    document.getElementById("custStepsEn").value = "";
    document.getElementById("custStepsBn").value = "";
    fileEl.value = "";
    updateCrawlUIState();
    renderScreensList();
    showToast("Added UI screen & description to manual!");
  } else {
    showToast("Failed to add custom UI screen.");
  }
}

function escapeHtml(s) {
  return String(s || "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function escapeAttr(s) {
  return escapeHtml(s);
}
