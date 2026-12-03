"""Playwright-based smart browser automation, login handler, and UI crawler."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urljoin, urlparse

from PIL import Image, ImageChops, ImageStat
Image.MAX_IMAGE_PIXELS = None
from playwright.async_api import Browser, BrowserContext, Page, async_playwright

from .annotator import annotate_screenshot
from .models import (
    ActionButtonInfo,
    BoundingBox,
    CrawlConfig,
    FormFieldInfo,
    LoginConfig,
    LoginMode,
    PageCapture,
    PageCategory,
    TableInfo,
    UIElementInfo,
)

# JavaScript executed inside the target page to extract structured UI/DOM intelligence
DOM_EXTRACTOR_JS = r"""
() => {
  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden' || parseFloat(style.opacity) === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width > 4 && rect.height > 4;
  };

  const cleanText = (txt) => (txt || '').replace(/\s+/g, ' ').trim();

  const getLabel = (el) => {
    if (!el) return '';
    const aria = el.getAttribute('aria-label');
    if (aria) return cleanText(aria);
    if (el.id) {
      const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (lbl) return cleanText(lbl.innerText);
    }
    const parentLabel = el.closest('label');
    if (parentLabel) {
      const clone = parentLabel.cloneNode(true);
      clone.querySelectorAll('input,select,textarea').forEach(n => n.remove());
      const t = cleanText(clone.innerText);
      if (t) return t;
    }
    const prev = el.previousElementSibling;
    if (prev && ['LABEL', 'SPAN', 'DIV', 'STRONG'].includes(prev.tagName) && cleanText(prev.innerText).length < 60) {
      return cleanText(prev.innerText);
    }
    return cleanText(el.getAttribute('placeholder') || el.getAttribute('name') || el.getAttribute('title') || '');
  };

  const buildSelector = (el) => {
    if (el.id) return `#${el.id}`;
    const name = el.getAttribute('name');
    if (name) return `${el.tagName.toLowerCase()}[name="${name}"]`;
    const cls = (typeof el.className === 'string' ? el.className : '').trim().split(/\s+/).filter(Boolean).slice(0, 2).join('.');
    return cls ? `${el.tagName.toLowerCase()}.${cls}` : el.tagName.toLowerCase();
  };

  const absRect = (el) => {
    const r = el.getBoundingClientRect();
    return {
      x: Math.max(0, r.left + window.scrollX),
      y: Math.max(0, r.top + window.scrollY),
      width: r.width,
      height: r.height
    };
  };

  const pageTitle = cleanText(document.title);
  const h1El = document.querySelector('h1');
  const h1Title = h1El && isVisible(h1El) ? cleanText(h1El.innerText) : '';

  const headings = Array.from(document.querySelectorAll('h1, h2, h3'))
    .filter(isVisible)
    .map(h => cleanText(h.innerText))
    .filter(Boolean)
    .slice(0, 12);

  const breadcrumbs = Array.from(document.querySelectorAll('[aria-label*="breadcrumb" i] a, [aria-label*="breadcrumb" i] li, .breadcrumb a, .breadcrumb li'))
    .filter(isVisible)
    .map(el => cleanText(el.innerText))
    .filter(Boolean)
    .slice(0, 8);

  const navItems = Array.from(document.querySelectorAll('nav a, aside a, .sidebar a, [role="navigation"] a, header a'))
    .filter(isVisible)
    .map(a => cleanText(a.innerText))
    .filter(t => t && t.length <= 45)
    .filter((v, i, arr) => arr.indexOf(v) === i)
    .slice(0, 25);

  const tabsDetected = Array.from(document.querySelectorAll('[role="tab"], .nav-tabs a, .nav-tabs button, .tab-btn, [data-tab]'))
    .filter(isVisible)
    .map(t => cleanText(t.innerText))
    .filter(Boolean)
    .slice(0, 12);

  const alertsDetected = Array.from(document.querySelectorAll('[role="alert"], .alert, .toast, .banner, .notice'))
    .filter(isVisible)
    .map(a => cleanText(a.innerText))
    .filter(t => t && t.length < 220)
    .slice(0, 5);

  // Form fields
  const formFields = [];
  const seenFields = new Set();
  document.querySelectorAll('input, select, textarea').forEach(el => {
    if (!isVisible(el)) return;
    const type = (el.getAttribute('type') || el.tagName.toLowerCase()).toLowerCase();
    if (['hidden', 'submit', 'button', 'reset', 'image'].includes(type)) return;
    const label = getLabel(el) || el.getAttribute('name') || type;
    const name = el.getAttribute('name') || el.id || label;
    const key = `${name}:${type}:${label}`;
    if (seenFields.has(key)) return;
    seenFields.add(key);

    let options = [];
    if (el.tagName === 'SELECT') {
      options = Array.from(el.options).map(o => cleanText(o.text)).filter(Boolean).slice(0, 15);
    }

    const hints = [];
    if (el.required) hints.push('Required');
    if (el.minLength > 0) hints.push(`Min length: ${el.minLength}`);
    if (el.maxLength > 0 && el.maxLength < 10000) hints.push(`Max length: ${el.maxLength}`);
    if (el.min) hints.push(`Min: ${el.min}`);
    if (el.max) hints.push(`Max: ${el.max}`);
    if (el.pattern) hints.push('Pattern validated');

    formFields.push({
      name: name,
      label: label.slice(0, 80),
      field_type: type,
      placeholder: cleanText(el.getAttribute('placeholder') || ''),
      required: Boolean(el.required || el.getAttribute('aria-required') === 'true'),
      options: options,
      validation_hint: hints.join(', ')
    });
  });

  // Tables
  const tables = [];
  document.querySelectorAll('table, [role="grid"]').forEach((tbl, idx) => {
    if (!isVisible(tbl)) return;
    const headers = Array.from(tbl.querySelectorAll('thead th, tr:first-child th, [role="columnheader"]'))
      .map(th => cleanText(th.innerText))
      .filter(Boolean)
      .slice(0, 20);
    const rows = tbl.querySelectorAll('tbody tr, [role="row"]').length;
    const container = tbl.closest('section, .card, .panel, main, div') || document.body;
    const hasSearch = Boolean(container.querySelector('input[type="search"], input[placeholder*="search" i], input[placeholder*="filter" i]'));
    const hasPagination = Boolean(container.querySelector('.pagination, [aria-label*="pagination" i], button[aria-label*="next" i]'));
    const caption = tbl.querySelector('caption');
    const prevHeading = container.querySelector('h1, h2, h3, h4, .card-title');
    tables.push({
      title: cleanText(caption ? caption.innerText : (prevHeading ? prevHeading.innerText : `Data Table ${idx + 1}`)).slice(0, 80),
      headers: headers,
      row_count: rows,
      has_search_or_filter: hasSearch,
      has_pagination: hasPagination
    });
  });

  // Buttons
  const buttons = [];
  const seenBtns = new Set();
  document.querySelectorAll('button, [role="button"], input[type="submit"], a.btn, a.button').forEach(btn => {
    if (!isVisible(btn)) return;
    const label = cleanText(btn.innerText || btn.value || btn.getAttribute('aria-label') || btn.getAttribute('title') || '');
    if (!label || label.length > 60 || seenBtns.has(label.toLowerCase())) return;
    seenBtns.add(label.toLowerCase());
    const cls = (typeof btn.className === 'string' ? btn.className : '').toLowerCase();
    let variant = 'secondary';
    if (cls.includes('danger') || cls.includes('delete') || /delete|remove|logout|cancel/i.test(label)) {
      variant = 'danger';
    } else if (cls.includes('primary') || btn.type === 'submit' || /save|submit|create|add|login|sign in|confirm|update|export/i.test(label)) {
      variant = 'primary';
    }
    buttons.push({ label, variant });
  });

  // Key UI Elements with bounding boxes for numbered callouts
  const uiElements = [];
  const usedBoxes = [];
  const addElem = (el, elementType, label, isPrimary = false, required = false, placeholder = '') => {
    if (uiElements.length >= 20) return;
    if (!isVisible(el)) return;
    const box = absRect(el);
    if (box.width < 12 || box.height < 12) return;
    // Skip near-duplicate boxes
    const dup = usedBoxes.some(b => Math.abs(b.x - box.x) < 12 && Math.abs(b.y - box.y) < 12);
    if (dup) return;
    usedBoxes.push(box);
    uiElements.push({
      index: uiElements.length + 1,
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute('role') || el.tagName.toLowerCase(),
      label: cleanText(label).slice(0, 65) || elementType,
      element_type: elementType,
      selector: buildSelector(el),
      placeholder: cleanText(placeholder).slice(0, 60),
      required: required,
      bbox: box,
      is_primary: isPrimary
    });
  };

  // Priority order: sidebar/nav, search, primary inputs, selects, tabs, primary buttons, tables
  const navContainer = document.querySelector('nav, aside, .sidebar, [role="navigation"]');
  if (navContainer && isVisible(navContainer)) {
    addElem(navContainer, 'navigation', 'Main Navigation Menu', true);
  }
  document.querySelectorAll('input[type="search"], input[placeholder*="search" i]').forEach(el => {
    addElem(el, 'search', getLabel(el) || 'Search Box', true, false, el.placeholder || '');
  });
  document.querySelectorAll('input:not([type="hidden"]):not([type="submit"]):not([type="button"]), textarea').forEach(el => {
    const t = (el.getAttribute('type') || 'text').toLowerCase();
    if (t === 'search') return;
    addElem(el, 'input', getLabel(el) || `${t} field`, false, Boolean(el.required), el.placeholder || '');
  });
  document.querySelectorAll('select').forEach(el => {
    addElem(el, 'select', getLabel(el) || 'Dropdown Selector', false, Boolean(el.required));
  });
  document.querySelectorAll('[role="tab"], .nav-tabs a, .tab-btn').forEach(el => {
    addElem(el, 'tab', cleanText(el.innerText) || 'Tab', false);
  });
  document.querySelectorAll('button, [role="button"], input[type="submit"], a.btn').forEach(el => {
    const lbl = cleanText(el.innerText || el.value || el.getAttribute('aria-label') || '');
    if (lbl && lbl.length <= 50) {
      const isPrim = /save|submit|create|add|login|sign in|search|filter|export|confirm|update/i.test(lbl);
      addElem(el, 'button', lbl, isPrim);
    }
  });
  document.querySelectorAll('table, [role="grid"]').forEach((el, idx) => {
    addElem(el, 'table', `Data Table ${idx + 1}`, true);
  });

  // Discover all internal links for crawling (including data-url / routerlink / hidden sidebar submenus)
  const links = [];
  document.querySelectorAll('a[href], [data-url], [data-href], [routerlink]').forEach(a => {
    const href = a.getAttribute('href') || a.getAttribute('data-url') || a.getAttribute('data-href') || a.getAttribute('routerlink');
    if (!href) return;
    const resolved = a.href || href;
    const text = cleanText(a.innerText || a.getAttribute('aria-label') || a.getAttribute('title') || '');
    links.push({
      href: resolved,
      raw_href: href,
      text: text.slice(0, 80),
      in_nav: Boolean(a.closest('nav, aside, .sidebar, header, [role="navigation"]'))
    });
  });

  const hasPasswordInput = Boolean(document.querySelector('input[type="password"]'));
  const bodySnippet = cleanText(document.body ? document.body.innerText : '').slice(0, 600);

  return {
    pageTitle,
    h1Title,
    headings,
    breadcrumbs,
    navItems,
    tabsDetected,
    alertsDetected,
    formFields: formFields.slice(0, 40),
    tables: tables.slice(0, 10),
    buttons: buttons.slice(0, 25),
    uiElements,
    links,
    hasPasswordInput,
    bodySnippet,
    viewportCssWidth: document.documentElement.clientWidth || window.innerWidth || 1440
  };
}
"""


def _classify_page(url: str, data: Dict[str, Any]) -> Tuple[PageCategory, str]:
    text = " ".join([
        url.lower(),
        (data.get("pageTitle") or "").lower(),
        (data.get("h1Title") or "").lower(),
        " ".join(data.get("headings") or []).lower(),
    ])
    if data.get("hasPasswordInput") or any(k in text for k in ["login", "sign in", "signin", "auth", "লগইন"]):
        return PageCategory.LOGIN_AUTH, "Authentication & Access"
    if any(k in text for k in ["dashboard", "overview", "home", "analytics", "summary", "ড্যাশবোর্ড"]):
        return PageCategory.DASHBOARD, "Overview & Analytics"
    if any(k in text for k in ["report", "chart", "export", "statement", "ledger", "রিপোর্ট"]):
        return PageCategory.REPORT_ANALYTICS, "Reports & Analytics"
    if any(k in text for k in ["setting", "config", "role", "permission", "admin", "system", "সেটিংস"]):
        return PageCategory.SETTINGS_ADMIN, "System Administration"
    if any(k in text for k in ["profile", "account", "password", "প্রোফাইল"]):
        return PageCategory.PROFILE_ACCOUNT, "Account & Profile"
    if any(k in text for k in ["create", "new", "add", "edit", "form", "compose", "তৈরি", "নতুন"]) or len(data.get("formFields", [])) >= 4:
        return PageCategory.FORM_ENTRY, "Data Entry & Forms"
    if len(data.get("tables", [])) >= 1 or any(k in text for k in ["list", "directory", "manage", "orders", "users", "customers", "products", "invoices"]):
        return PageCategory.DATA_TABLE, "Records & Management"
    if any(k in text for k in ["detail", "view", "preview"]):
        return PageCategory.DETAIL_VIEW, "Detail Views"
    return PageCategory.GENERAL, "Core Modules"


def _compute_dom_signature(path: str, data: Dict[str, Any]) -> str:
    # Normalize numeric/UUID route IDs (e.g. /details/1/, /details/2/) so identical detail templates are captured once
    norm_path = re.sub(r"/\d+(?=/|$)", "/{id}", path or "/")
    norm_path = re.sub(r"/[0-9a-f]{8,}(?=/|$)", "/{uuid}", norm_path, flags=re.IGNORECASE)
    sig_parts = [
        norm_path,
        data.get("h1Title", ""),
        "|".join(data.get("headings", [])[:5]),
        "|".join(f.get("name", "") for f in data.get("formFields", [])[:10]),
        "|".join(",".join(t.get("headers", [])) for t in data.get("tables", [])[:3]),
        "|".join(el.get("label", "") for el in data.get("uiElements", [])[:15]),
    ]
    return hashlib.sha1("||".join(sig_parts).encode("utf-8", errors="ignore")).hexdigest()[:16]


def _canon_url(url: str) -> str:
    """Normalize URL by stripping non-SPA hash anchors (#import, #section) and trailing slash."""
    clean = url.split("#")[0] if "#/" not in url else url
    return clean.rstrip("/")


def _screenshots_are_visually_identical(img_a: Path, img_b: Path, threshold: float = 2.4) -> bool:
    """Return True if the main viewport fold of two screenshots is visually near-identical."""
    if not img_a.exists() or not img_b.exists():
        return False
    try:
        with Image.open(img_a) as a, Image.open(img_b) as b:
            wa, ha = a.size
            wb, hb = b.size
            a_fold = a.crop((0, 0, wa, min(ha, max(1, int(wa * 0.9)))))
            b_fold = b.crop((0, 0, wb, min(hb, max(1, int(wb * 0.9)))))
            ga = a_fold.convert("L").resize((64, 48))
            gb = b_fold.convert("L").resize((64, 48))
            diff = ImageChops.difference(ga, gb)
            mean_diff = ImageStat.Stat(diff).mean[0]
            return mean_diff < threshold
    except Exception:
        return False


def _prioritize_new_elements(sub_cap: PageCapture, parent_cap: PageCapture) -> None:
    """Focus sub-state callouts (Dropdown/Menu/Tab/Modal) on newly revealed functions rather than repeating base nav items."""
    parent_keys = {
        (el.label.strip().lower(), el.element_type)
        for el in parent_cap.ui_elements
        if el.included
    }
    new_elems = [
        el for el in sub_cap.ui_elements
        if (el.label.strip().lower(), el.element_type) not in parent_keys
    ]
    if new_elems:
        new_ids = {id(el) for el in new_elems}
        for el in sub_cap.ui_elements:
            el.included = id(el) in new_ids
        seq = 1
        for el in sub_cap.ui_elements:
            if el.included:
                el.index = seq
                seq += 1


def _matches_patterns(url: str, patterns: List[str]) -> bool:
    for pat in patterns:
        p = pat.strip()
        if not p:
            continue
        if p.startswith("re:"):
            try:
                if re.search(p[3:], url, re.IGNORECASE):
                    return True
            except re.error:
                continue
        elif "*" in p:
            regex = re.escape(p).replace(r"\*", ".*")
            if re.search(regex, url, re.IGNORECASE):
                return True
        elif p.lower() in url.lower():
            return True
    return False


class CrawlSessionManager:
    """Manages active crawl jobs and interactive login handoffs."""

    def __init__(self) -> None:
        self._login_events: Dict[str, asyncio.Event] = {}
        self._cancel_flags: Dict[str, bool] = {}

    def create_login_waiter(self, project_id: str) -> asyncio.Event:
        ev = asyncio.Event()
        self._login_events[project_id] = ev
        return ev

    def signal_login_complete(self, project_id: str) -> bool:
        ev = self._login_events.get(project_id)
        if ev:
            ev.set()
            return True
        return False

    def request_cancel(self, project_id: str) -> None:
        self._cancel_flags[project_id] = True
        self.signal_login_complete(project_id)

    def is_cancelled(self, project_id: str) -> bool:
        return self._cancel_flags.get(project_id, False)

    def clear(self, project_id: str) -> None:
        self._login_events.pop(project_id, None)
        self._cancel_flags.pop(project_id, None)


crawl_manager = CrawlSessionManager()


async def launch_browser_with_fallback(playwright, channel: str = "auto", headless: bool = True) -> Browser:
    channels = []
    if channel == "auto":
        channels = ["chrome", "msedge", None]
    elif channel in ("chrome", "msedge"):
        channels = [channel, None]
    else:
        channels = [None]

    last_err = None
    for ch in channels:
        try:
            kwargs: Dict[str, Any] = {
                "headless": headless,
                "args": ["--disable-blink-features=AutomationControlled"],
            }
            if ch:
                kwargs["channel"] = ch
            return await playwright.chromium.launch(**kwargs)
        except Exception as e:
            last_err = e
            continue
    raise RuntimeError(f"Could not launch Chromium/Chrome/Edge browser: {last_err}")


async def _wait_for_meaningful_render(page: Page, timeout_ms: int = 3500) -> None:
    """Wait until the page has rendered visible text or UI controls so blank loading frames are avoided."""
    try:
        await page.wait_for_function(
            """() => {
                if (!document.body) return false;
                const txt = (document.body.innerText || '').trim();
                const controls = document.querySelectorAll('input, select, textarea, table, button, h1, h2, nav, main').length;
                return txt.length > 15 || controls >= 2;
            }""",
            timeout=timeout_ms,
        )
    except Exception:
        pass


def _is_blank_capture(raw_dom: Dict[str, Any], image_path: Path) -> bool:
    """Detect blank DOM, 404/502/500 error routes, or solid-color blank screenshot pages."""
    title_l = f"{raw_dom.get('pageTitle', '')} {raw_dom.get('h1Title', '')}".strip().lower()
    if any(
        err in title_l
        for err in (
            "page not found", "404 not found", "error 404", "404 error",
            "502 bad gateway", "500 internal server error", "503 service", "403 forbidden",
        )
    ):
        return True
    body_txt = (raw_dom.get("bodySnippet") or "").strip()
    has_ui = bool(raw_dom.get("uiElements") or raw_dom.get("formFields") or raw_dom.get("tables") or raw_dom.get("buttons"))
    if len(body_txt) < 10 and not has_ui:
        return True
    if image_path.exists():
        try:
            with Image.open(image_path) as im:
                gray = im.convert("L").resize((320, 200))
                stddev = ImageStat.Stat(gray).stddev[0]
                if stddev < 2.2:
                    return True
        except Exception:
            pass
    return False


def _has_meaningful_new_ui(sub_cap: PageCapture, parent_cap: PageCapture) -> bool:
    """Return True if a dropdown/tab/modal reveals newly uncovered UI elements or fields/tables."""
    parent_keys = {(el.label.strip().lower(), el.element_type) for el in parent_cap.ui_elements if el.included}
    new_ui = [el for el in sub_cap.ui_elements if (el.label.strip().lower(), el.element_type) not in parent_keys]
    p_fields = {f.name for f in parent_cap.form_fields}
    new_fields = [f for f in sub_cap.form_fields if f.name not in p_fields]
    p_tables = {",".join(t.headers[:6]) for t in parent_cap.tables}
    new_tables = [t for t in sub_cap.tables if ",".join(t.headers[:6]) not in p_tables]
    min_new = 1 if ("Dropdown" in sub_cap.state_label or "Menu" in sub_cap.state_label) else 2
    return bool(new_fields or new_tables or len(new_ui) >= min_new)


async def _hide_overlays(page: Page) -> None:
    try:
        await page.evaluate("""() => {
            const sels = [
                '[id*="cookie" i]', '[class*="cookie" i]',
                '[id*="consent" i]', '[class*="consent" i]'
            ];
            sels.forEach(s => {
                document.querySelectorAll(s).forEach(el => {
                    const r = el.getBoundingClientRect();
                    if (r.height < 260) el.style.display = 'none';
                });
            });
        }""")
    except Exception:
        pass


async def _expand_admin_menus(page: Page, danger_keywords: List[str]) -> None:
    """Safely expand collapsed sidebar/admin treeview menus so nested module links are discovered."""
    try:
        toggles = page.locator(
            'aside [aria-expanded="false"], nav [aria-expanded="false"], '
            '.sidebar .has-treeview > a, .sidebar li > a[href="#"], '
            'aside details:not([open]) > summary, .ant-menu-submenu-title, .el-sub-menu__title'
        )
        cnt = min(await toggles.count(), 18)
        for i in range(cnt):
            try:
                el = toggles.nth(i)
                txt = ((await el.inner_text()) or "").strip().lower()
                if any(dk.lower() in txt for dk in danger_keywords):
                    continue
                await el.click(timeout=1200)
                await page.wait_for_timeout(120)
            except Exception:
                continue
    except Exception:
        pass


async def _perform_login(
    page: Page,
    login_cfg: LoginConfig,
    crawl_cfg: CrawlConfig,
    project_id: str,
    screenshots_dir: Path,
    log_cb: Callable[[str], None],
    on_waiting_login: Callable[[], None],
    annotate: bool = True,
) -> Optional[PageCapture]:
    """Handle authentication according to LoginConfig and optionally capture the login screen."""
    login_target = login_cfg.login_url or crawl_cfg.target_url
    log_cb(f"Navigating to login/entry URL: {login_target}")
    await page.goto(login_target, wait_until="domcontentloaded", timeout=35000)
    await _wait_for_meaningful_render(page, timeout_ms=3500)
    await page.wait_for_timeout(crawl_cfg.wait_after_load_ms)

    # If credentials are provided and no password/login input is visible yet, check for a Login/Sign-In trigger link or button
    if (
        login_cfg.mode in (LoginMode.AUTO_DETECT, LoginMode.CUSTOM_SELECTORS)
        and (login_cfg.username or login_cfg.password)
        and await page.locator('input[type="password"]:visible').count() == 0
    ):
        for trig_sel in [
            'a[href*="login" i]:visible',
            'a[href*="signin" i]:visible',
            'a:has-text("Login"):visible',
            'a:has-text("Sign in"):visible',
            'a:has-text("Sign In"):visible',
            'button:has-text("Login"):visible',
            'button:has-text("Sign in"):visible',
            'button:has-text("Sign In"):visible',
        ]:
            trig = page.locator(trig_sel).first
            if await trig.count() > 0:
                log_cb("Found Login trigger on landing page; opening login panel...")
                try:
                    await trig.click(timeout=3000)
                    await page.wait_for_timeout(900)
                    await _wait_for_meaningful_render(page, timeout_ms=3000)
                except Exception:
                    pass
                break

    login_capture: Optional[PageCapture] = None
    if login_cfg.capture_login_screen and login_cfg.mode != LoginMode.NONE:
        has_pw = await page.locator('input[type="password"]').count() > 0
        if has_pw or login_cfg.login_url:
            login_capture = await _capture_page_state(
                page=page,
                page_id="page_000_login",
                order_index=0,
                depth=0,
                state_label="Login Panel",
                screenshots_dir=screenshots_dir,
                full_page=crawl_cfg.full_page_screenshot,
                hide_banners=crawl_cfg.hide_cookie_banners,
                annotate=annotate,
            )
            login_capture.category = PageCategory.LOGIN_AUTH
            login_capture.module_group = "Authentication & Access"
            log_cb("Captured Login Panel screenshot & UI structure.")

    if login_cfg.mode in (LoginMode.NONE, LoginMode.CONNECTED_BROWSER):
        log_cb("Using active browser session directly (no form submission).")
        return login_capture

    if login_cfg.mode == LoginMode.INTERACTIVE_MANUAL:
        # Pre-fill username/password if user provided them (user completes any CAPTCHA/2FA & submits manually)
        try:
            if login_cfg.username:
                for sel in (
                    'input[type="email"]:visible',
                    'input[name*="user" i]:visible',
                    'input[name*="email" i]:visible',
                    'input[type="text"]:not([placeholder*="search" i]):visible',
                ):
                    loc = page.locator(sel).first
                    if await loc.count() > 0:
                        await loc.fill(login_cfg.username)
                        break
            if login_cfg.password:
                pw = page.locator('input[type="password"]:visible').first
                if await pw.count() > 0:
                    await pw.fill(login_cfg.password)
        except Exception:
            pass
        log_cb("Interactive Manual Login active: waiting for user to sign in inside the visible browser window...")
        on_waiting_login()
        ev = crawl_manager.create_login_waiter(project_id)
        await ev.wait()
        if crawl_manager.is_cancelled(project_id):
            raise RuntimeError("Crawl cancelled while waiting for manual login.")
        await page.wait_for_timeout(1200)
        log_cb(f"User confirmed login complete. Current URL: {page.url}")
        return login_capture

    # Automated login (AUTO_DETECT or CUSTOM_SELECTORS)
    if not login_cfg.username and not login_cfg.password:
        log_cb("No credentials provided; skipping form submission and continuing with current session.")
        return login_capture

    # Detect CAPTCHA / anti-bot challenge before attempting automated form submission
    captcha_sel = (
        'iframe[src*="recaptcha" i], .g-recaptcha, iframe[src*="hcaptcha" i], '
        '.h-captcha, .cf-turnstile, iframe[src*="turnstile" i], [data-sitekey]'
    )
    if await page.locator(captcha_sel).count() > 0:
        raise RuntimeError(
            "CAPTCHA_REQUIRED: Login panel is protected by CAPTCHA/human verification. "
            "Use 'Open Browser & Log In Manually' (Interactive Mode) to sign in directly in the visible browser, "
            "or 'Attach to Already Logged-In Chrome/Edge'."
        )

    # Support login forms rendered inside an iframe if none exist in top document
    auth_root: Any = page
    if await page.locator('input[type="password"]:visible').count() == 0:
        for fr in page.frames:
            try:
                if await fr.locator('input[type="password"]:visible').count() > 0:
                    auth_root = fr
                    log_cb("Detected login form inside an iframe.")
                    break
            except Exception:
                continue

    async def _find_pw_loc():
        if login_cfg.mode == LoginMode.CUSTOM_SELECTORS and login_cfg.password_selector:
            return auth_root.locator(login_cfg.password_selector).first
        loc = auth_root.locator('input[type="password"]:visible').first
        return loc if await loc.count() > 0 else None

    async def _find_user_loc(pw_loc_ref):
        if login_cfg.mode == LoginMode.CUSTOM_SELECTORS and login_cfg.username_selector:
            return auth_root.locator(login_cfg.username_selector).first

        # Prefer searching inside the form containing the password input (avoids header search bars)
        scopes = []
        if pw_loc_ref is not None:
            pw_form = pw_loc_ref.locator("xpath=ancestor::form[1]")
            if await pw_form.count() > 0:
                scopes.append(pw_form)
        scopes.append(auth_root)

        user_selectors = [
            'input[type="email"]:visible',
            'input[name*="email" i]:visible',
            'input[name*="user" i]:visible',
            'input[id*="user" i]:visible',
            'input[id*="email" i]:visible',
            'input[name*="login" i]:visible',
            'input[name*="phone" i]:visible',
            'input[name*="mobile" i]:visible',
            'input[type="text"]:not([placeholder*="search" i]):not([name*="search" i]):visible',
            'input:not([type]):not([placeholder*="search" i]):visible',
        ]
        for scope in scopes:
            for sel in user_selectors:
                loc = scope.locator(sel).first
                if await loc.count() > 0:
                    return loc
        return None

    async def _find_submit_loc(pw_loc_ref, user_loc_ref):
        if login_cfg.mode == LoginMode.CUSTOM_SELECTORS and login_cfg.submit_selector:
            return auth_root.locator(login_cfg.submit_selector).first

        scopes = []
        anchor = pw_loc_ref or user_loc_ref
        if anchor is not None:
            enc_form = anchor.locator("xpath=ancestor::form[1]")
            if await enc_form.count() > 0:
                scopes.append(enc_form)
        scopes.append(auth_root)

        submit_selectors = [
            'button[type="submit"]:visible',
            'input[type="submit"]:visible',
            'button:has-text("Sign in"):visible',
            'button:has-text("Sign In"):visible',
            'button:has-text("Login"):visible',
            'button:has-text("Log in"):visible',
            'button:has-text("Log In"):visible',
            'button:has-text("Submit"):visible',
            'button:has-text("Continue"):visible',
            'button:has-text("Next"):visible',
            'button:has-text("প্রবেশ"):visible',
            'button:not([type="button"]):visible',
        ]
        for scope in scopes:
            for sel in submit_selectors:
                loc = scope.locator(sel).first
                if await loc.count() > 0:
                    return loc
        return None

    try:
        url_before_login = page.url
        pw_loc = await _find_pw_loc()
        user_loc = await _find_user_loc(pw_loc)
        submit_loc = await _find_submit_loc(pw_loc, user_loc)

        if user_loc and login_cfg.username:
            await user_loc.click()
            await user_loc.fill("")
            await user_loc.fill(login_cfg.username)
            await user_loc.dispatch_event("input")
            await user_loc.dispatch_event("change")
            await user_loc.dispatch_event("blur")

        # Handle 2-step login (username/email first -> Next -> password appears)
        if pw_loc is None and user_loc and login_cfg.password:
            if submit_loc:
                log_cb("2-step login detected: submitting username first...")
                await submit_loc.click()
            else:
                await user_loc.press("Enter")
            try:
                await auth_root.wait_for_selector('input[type="password"]:visible', timeout=6000)
            except Exception:
                pass
            pw_loc = await _find_pw_loc()
            submit_loc = await _find_submit_loc(pw_loc, user_loc)

        if pw_loc and login_cfg.password:
            await pw_loc.click()
            await pw_loc.fill("")
            await pw_loc.fill(login_cfg.password)
            await pw_loc.dispatch_event("input")
            await pw_loc.dispatch_event("change")
            await pw_loc.dispatch_event("blur")

        if submit_loc:
            log_cb("Submitting login credentials...")
            await submit_loc.click()
        elif pw_loc:
            log_cb("Pressing Enter in password field to submit login...")
            await pw_loc.press("Enter")
        else:
            log_cb("Warning: Could not find login form fields on the page.")

        # Wait for URL change or login form disappearance
        for _ in range(12):
            await page.wait_for_timeout(450)
            still_has_pw = await auth_root.locator('input[type="password"]:visible').count() > 0
            if page.url != url_before_login or not still_has_pw:
                break

        # Backup Enter key submit if form stayed put
        if pw_loc and page.url == url_before_login and await auth_root.locator('input[type="password"]:visible').count() > 0:
            try:
                await pw_loc.press("Enter")
                await page.wait_for_timeout(1000)
            except Exception:
                pass

        await page.wait_for_timeout(max(600, login_cfg.wait_after_login_ms // 2))
        try:
            await page.wait_for_load_state("networkidle", timeout=6000)
        except Exception:
            pass

        if login_cfg.success_indicator:
            try:
                await page.wait_for_selector(login_cfg.success_indicator, timeout=6000)
            except Exception:
                log_cb(f"Warning: Success indicator '{login_cfg.success_indicator}' not detected after login.")

        still_pw_after = await auth_root.locator('input[type="password"]:visible').count() > 0
        if still_pw_after and page.url == url_before_login:
            log_cb("Warning: Login form still visible after submit. Verify credentials, Custom Selectors, or use Interactive Browser Login.")
        else:
            log_cb(f"Authenticated successfully. Landed on: {page.url}")
    except Exception as exc:
        log_cb(f"Login warning: {exc}")

    return login_capture


async def _capture_page_state(
    page: Page,
    page_id: str,
    order_index: int,
    depth: int,
    state_label: str,
    screenshots_dir: Path,
    full_page: bool,
    hide_banners: bool,
    parent_page_id: Optional[str] = None,
    pre_extracted_data: Optional[Dict[str, Any]] = None,
    annotate: bool = True,
) -> PageCapture:
    if hide_banners:
        await _hide_overlays(page)

    data = pre_extracted_data if pre_extracted_data is not None else await page.evaluate(DOM_EXTRACTOR_JS)
    parsed = urlparse(page.url)
    path = parsed.path or "/"
    if parsed.fragment and parsed.fragment.startswith("/"):
        path = f"{path}#{parsed.fragment}"

    clean_filename = f"{page_id}_clean.png"
    annot_filename = f"{page_id}_annotated.png"
    clean_path = screenshots_dir / clean_filename
    annot_path = screenshots_dir / annot_filename

    await page.screenshot(path=str(clean_path), full_page=full_page)

    ui_elements: List[UIElementInfo] = []
    for raw_el in data.get("uiElements", []):
        bbox_raw = raw_el.get("bbox")
        bbox = BoundingBox(**bbox_raw) if bbox_raw else None
        ui_elements.append(
            UIElementInfo(
                index=raw_el["index"],
                tag=raw_el["tag"],
                role=raw_el["role"],
                label=raw_el["label"],
                element_type=raw_el["element_type"],
                selector=raw_el.get("selector", ""),
                placeholder=raw_el.get("placeholder", ""),
                required=raw_el.get("required", False),
                bbox=bbox,
                is_primary=raw_el.get("is_primary", False),
            )
        )

    css_w = int(data.get("viewportCssWidth") or 1440)
    if annotate:
        with Image.open(clean_path) as _im:
            dpr_scale = _im.width / max(1, css_w)
        annotate_screenshot(clean_path, annot_path, ui_elements, scale=dpr_scale)

    form_fields = [FormFieldInfo(**f) for f in data.get("formFields", [])]
    tables = [TableInfo(**t) for t in data.get("tables", [])]
    buttons = [ActionButtonInfo(**b) for b in data.get("buttons", [])]

    category, module_group = _classify_page(page.url, data)
    sig = _compute_dom_signature(path, data)

    return PageCapture(
        id=page_id,
        order_index=order_index,
        included=True,
        url=page.url,
        path=path,
        page_title=data.get("pageTitle") or path,
        h1_title=data.get("h1Title") or "",
        breadcrumbs=data.get("breadcrumbs") or [],
        category=category,
        module_group=module_group,
        depth=depth,
        state_label=state_label,
        parent_page_id=parent_page_id,
        screenshot_clean_rel=f"screenshots/{clean_filename}",
        screenshot_annotated_rel=f"screenshots/{annot_filename}",
        viewport_css_width=css_w,
        dom_signature=sig,
        nav_items=data.get("navItems") or [],
        headings=data.get("headings") or [],
        tabs_detected=data.get("tabsDetected") or [],
        alerts_detected=data.get("alertsDetected") or [],
        ui_elements=ui_elements,
        form_fields=form_fields,
        tables=tables,
        buttons=buttons,
    )


async def run_smart_crawl(
    project_id: str,
    crawl_cfg: CrawlConfig,
    login_cfg: LoginConfig,
    project_dir: Path,
    log_cb: Callable[[str], None],
    progress_cb: Callable[[PageCapture], None],
    on_waiting_login: Callable[[], None],
    annotate_during_crawl: bool = True,
) -> List[PageCapture]:
    """Execute full authenticated crawl, interactive sub-state capture, and screenshot annotation."""
    screenshots_dir = project_dir / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    storage_state_file = project_dir / "storage_state.json"

    headless = crawl_cfg.headless
    if login_cfg.mode == LoginMode.INTERACTIVE_MANUAL:
        headless = False  # Visible browser required for manual login/OTP/CAPTCHA

    captured_pages: List[PageCapture] = []
    seen_urls: Set[str] = set()
    seen_signatures: Set[str] = set()
    seen_menu_triggers: Set[str] = set()

    base_parsed = urlparse(crawl_cfg.target_url)
    base_host = base_parsed.netloc.lower()
    root_host = base_host[4:] if base_host.startswith("www.") else base_host
    allowed_hosts: Set[str] = {base_host, root_host}

    def is_url_allowed(candidate_url: str) -> bool:
        p = urlparse(candidate_url)
        if p.scheme not in ("http", "https"):
            return False
        host = p.netloc.lower()
        if crawl_cfg.same_origin_only:
            if crawl_cfg.allow_subdomains:
                if not any(host == h or host.endswith("." + h) for h in allowed_hosts if h):
                    return False
            elif host not in allowed_hosts:
                return False
        if crawl_cfg.exclude_patterns and _matches_patterns(candidate_url, crawl_cfg.exclude_patterns):
            return False
        if crawl_cfg.include_patterns and not _matches_patterns(candidate_url, crawl_cfg.include_patterns):
            return False
        return True

    is_cdp = login_cfg.mode == LoginMode.CONNECTED_BROWSER
    extra_start_urls: List[str] = []

    async with async_playwright() as pw:
        if is_cdp:
            log_cb(f"Attaching to already-logged-in browser at {login_cfg.cdp_endpoint} ...")
            browser = await pw.chromium.connect_over_cdp(login_cfg.cdp_endpoint)
        else:
            browser = await launch_browser_with_fallback(pw, channel=crawl_cfg.browser_channel, headless=headless)
        created_context = False
        created_page = False
        try:
            if is_cdp and browser.contexts:
                context = browser.contexts[0]
                matching_pages = [p for p in context.pages if base_host in (urlparse(p.url).netloc or "").lower()]
                for mp in matching_pages:
                    if is_url_allowed(mp.url):
                        extra_start_urls.append(mp.url)
                if matching_pages:
                    page = matching_pages[0]
                    log_cb(f"Attached to existing logged-in tab: {page.url}")
                else:
                    page = await context.new_page()
                    created_page = True
            else:
                ctx_kwargs: Dict[str, Any] = {
                    "viewport": {"width": crawl_cfg.viewport_width, "height": crawl_cfg.viewport_height},
                    "device_scale_factor": crawl_cfg.device_scale_factor,
                    "ignore_https_errors": crawl_cfg.ignore_https_errors,
                }
                if login_cfg.extra_headers:
                    ctx_kwargs["extra_http_headers"] = login_cfg.extra_headers
                if login_cfg.storage_state_path and Path(login_cfg.storage_state_path).exists():
                    ctx_kwargs["storage_state"] = login_cfg.storage_state_path
                elif login_cfg.reuse_saved_session and storage_state_file.exists():
                    ctx_kwargs["storage_state"] = str(storage_state_file)
                    log_cb("Loaded previously saved authenticated browser session.")

                context = await browser.new_context(**ctx_kwargs)
                created_context = True

                if login_cfg.cookies_json:
                    try:
                        cookies = json.loads(login_cfg.cookies_json)
                        if isinstance(cookies, list):
                            await context.add_cookies(cookies)
                    except Exception as exc:
                        log_cb(f"Warning: invalid cookies JSON ignored ({exc})")

                page = await context.new_page()
                created_page = True

            # Step 1: Login & optional login screen capture
            if is_cdp:
                await page.bring_to_front()
                await page.set_viewport_size({"width": crawl_cfg.viewport_width, "height": crawl_cfg.viewport_height})
                login_cap = None
            else:
                login_cap = await _perform_login(
                    page=page,
                    login_cfg=login_cfg,
                    crawl_cfg=crawl_cfg,
                    project_id=project_id,
                    screenshots_dir=screenshots_dir,
                    log_cb=log_cb,
                    on_waiting_login=on_waiting_login,
                    annotate=annotate_during_crawl,
                )
            if login_cap:
                captured_pages.append(login_cap)
                seen_signatures.add(login_cap.dom_signature)
                progress_cb(login_cap)

            # If user logged in interactively and SSO/login opened a new tab, follow the active http tab
            if login_cfg.mode == LoginMode.INTERACTIVE_MANUAL:
                http_tabs = [p for p in context.pages if p.url.startswith("http")]
                if http_tabs:
                    page = http_tabs[-1]

            # Allow post-login host/tenant subdomain (e.g. tenant.example.com) automatically
            post_host = urlparse(page.url).netloc.lower()
            if post_host:
                allowed_hosts.add(post_host)
                if post_host.startswith("www."):
                    allowed_hosts.add(post_host[4:])

            # Save authenticated storage state only when not still stuck on a password login form
            try:
                still_on_login = await page.locator('input[type="password"]:visible').count() > 0
                if not still_on_login:
                    await context.storage_state(path=str(storage_state_file))
            except Exception:
                pass

            # Step 2: BFS Queue starting from post-login landing URL & target_url
            if (
                login_cfg.login_url
                and page.url.rstrip("/") != login_cfg.login_url.rstrip("/")
                and any(k in login_cfg.login_url.lower() for k in ("/login", "/signin", "sign-in", "auth"))
            ):
                seen_urls.add(login_cfg.login_url.rstrip("/"))
            # Also if target_url itself was the login page and login redirected away, avoid revisiting login URL
            if page.url.rstrip("/") != crawl_cfg.target_url.rstrip("/") and any(
                k in crawl_cfg.target_url.lower() for k in ("/login", "/signin", "sign-in")
            ):
                seen_urls.add(crawl_cfg.target_url.rstrip("/"))

            queue: List[Tuple[str, int]] = []
            start_urls = [page.url, crawl_cfg.target_url, *extra_start_urls]
            for u in start_urls:
                norm = _canon_url(u)
                if is_url_allowed(u) and norm not in seen_urls:
                    queue.append((u, 0))

            page_counter = len(captured_pages)
            effective_max_pages = 300 if crawl_cfg.auto_max_pages else crawl_cfg.max_pages
            effective_max_depth = 15 if crawl_cfg.auto_max_depth else crawl_cfg.max_depth
            limit_lbl = "Auto" if crawl_cfg.auto_max_pages else str(effective_max_pages)
            if crawl_cfg.auto_max_pages or crawl_cfg.auto_max_depth:
                log_cb(
                    f"Auto discovery config: screens={'Auto' if crawl_cfg.auto_max_pages else effective_max_pages}, "
                    f"depth={'Auto' if crawl_cfg.auto_max_depth else effective_max_depth}."
                )

            while queue and len(captured_pages) < effective_max_pages:
                if crawl_manager.is_cancelled(project_id):
                    log_cb("Crawl stopped by user.")
                    break

                current_url, depth = queue.pop(0)
                norm_url = _canon_url(current_url)
                if norm_url in seen_urls:
                    continue
                seen_urls.add(norm_url)

                if depth > effective_max_depth:
                    continue

                log_cb(f"[{len(captured_pages)+1}/{limit_lbl}] Visiting (depth {depth}): {current_url}")
                try:
                    await page.goto(current_url, wait_until="domcontentloaded", timeout=25000)
                    await _wait_for_meaningful_render(page, timeout_ms=2200)
                    await page.wait_for_timeout(min(crawl_cfg.wait_after_load_ms, 250))
                    try:
                        await page.wait_for_load_state("networkidle", timeout=450)
                    except Exception:
                        pass
                except Exception as exc:
                    log_cb(f"Skipped {current_url}: {exc}")
                    continue

                raw_dom = await page.evaluate(DOM_EXTRACTOR_JS)
                cur_path = urlparse(page.url).path or "/"
                sig_check = _compute_dom_signature(cur_path, raw_dom)
                if crawl_cfg.deduplicate_similar and sig_check in seen_signatures:
                    log_cb(f"  ↳ Skipped duplicate layout at {page.url}")
                else:
                    page_counter += 1
                    pid = f"page_{page_counter:03d}"
                    cap = await _capture_page_state(
                        page=page,
                        page_id=pid,
                        order_index=len(captured_pages),
                        depth=depth,
                        state_label="Default View",
                        screenshots_dir=screenshots_dir,
                        full_page=crawl_cfg.full_page_screenshot,
                        hide_banners=crawl_cfg.hide_cookie_banners,
                        pre_extracted_data=raw_dom,
                        annotate=annotate_during_crawl,
                    )
                    clean_file = screenshots_dir / f"{pid}_clean.png"
                    if _is_blank_capture(raw_dom, clean_file):
                        clean_file.unlink(missing_ok=True)
                        (screenshots_dir / f"{pid}_annotated.png").unlink(missing_ok=True)
                        log_cb(f"  ↳ Skipped blank/empty page at {page.url}")
                        continue

                    seen_signatures.add(cap.dom_signature)
                    captured_pages.append(cap)
                    progress_cb(cap)
                    child_shots: List[Path] = [clean_file]

                    # Step 2a-0: Expand dropdown / collapsed side-menu bars cleanly and capture full-phase next image for unseen menus
                    menu_locs = page.locator(
                        'aside [aria-expanded="false"]:visible, nav [aria-expanded="false"]:visible, '
                        '.sidebar .has-treeview > a:visible, .sidebar li > a[href="#"]:visible, '
                        'aside details:not([open]) > summary:visible, .ant-menu-submenu-title:visible, '
                        '.el-sub-menu__title:visible, button.dropdown-toggle:visible, [data-bs-toggle="dropdown"]:visible'
                    )
                    menu_cap_lim = 12 if crawl_cfg.auto_max_interactive else max(crawl_cfg.max_interactive_per_page, 1)
                    menu_cnt = min(await menu_locs.count(), menu_cap_lim)
                    for mi in range(menu_cnt):
                        if crawl_manager.is_cancelled(project_id):
                            break
                        try:
                            m_el = menu_locs.nth(mi)
                            m_txt = re.sub(r"\s+", " ", (await m_el.inner_text()) or "").strip()
                            if not m_txt or len(m_txt) > 45:
                                continue
                            if any(dk.lower() in m_txt.lower() for dk in crawl_cfg.danger_keywords):
                                continue
                            await m_el.scroll_into_view_if_needed()
                            await m_el.click(timeout=1800)
                            await page.wait_for_timeout(200)

                            menu_key = m_txt.lower()
                            if menu_key not in seen_menu_triggers and len(captured_pages) < effective_max_pages:
                                seen_menu_triggers.add(menu_key)
                                m_dom = await page.evaluate(DOM_EXTRACTOR_JS)
                                m_sig = _compute_dom_signature(cur_path, m_dom)
                                if m_sig not in seen_signatures:
                                    page_counter += 1
                                    mpid = f"page_{page_counter:03d}_menu"
                                    mcap = await _capture_page_state(
                                        page=page,
                                        page_id=mpid,
                                        order_index=len(captured_pages),
                                        depth=depth,
                                        state_label=f"Dropdown / Side Menu: {m_txt}",
                                        screenshots_dir=screenshots_dir,
                                        full_page=crawl_cfg.full_page_screenshot,
                                        hide_banners=crawl_cfg.hide_cookie_banners,
                                        parent_page_id=cap.id,
                                        pre_extracted_data=m_dom,
                                        annotate=False,
                                    )
                                    m_clean = screenshots_dir / f"{mpid}_clean.png"
                                    if any(_screenshots_are_visually_identical(prev, m_clean) for prev in child_shots) or not _has_meaningful_new_ui(mcap, cap):
                                        m_clean.unlink(missing_ok=True)
                                        (screenshots_dir / f"{mpid}_annotated.png").unlink(missing_ok=True)
                                    else:
                                        _prioritize_new_elements(mcap, cap)
                                        if annotate_during_crawl:
                                            annotate_screenshot(m_clean, screenshots_dir / f"{mpid}_annotated.png", mcap.ui_elements)
                                        mcap.dom_signature = m_sig
                                        seen_signatures.add(m_sig)
                                        child_shots.append(m_clean)
                                        captured_pages.append(mcap)
                                        progress_cb(mcap)
                                        log_cb(f"  ↳ Captured full-phase menu/dropdown view: {m_txt}")
                        except Exception:
                            continue

                    # Refresh DOM after menu expansion so all newly revealed admin/sidebar links get enqueued
                    raw_dom = await page.evaluate(DOM_EXTRACTOR_JS)

                    # Step 2a: Safe interactive tab exploration on this page
                    if crawl_cfg.explore_tabs and len(captured_pages) < effective_max_pages:
                        tab_locs = page.locator('[role="tab"]:visible, .nav-tabs a:visible, .tab-btn:visible, [data-tab]:visible')
                        total_tabs = await tab_locs.count()
                        tab_cap = 25 if crawl_cfg.auto_max_interactive else crawl_cfg.max_interactive_per_page
                        tab_count = min(total_tabs, tab_cap)
                        for ti in range(tab_count):
                            if len(captured_pages) >= effective_max_pages or crawl_manager.is_cancelled(project_id):
                                break
                            try:
                                tab_el = tab_locs.nth(ti)
                                tab_name = (await tab_el.inner_text()).strip()
                                if not tab_name or any(dk.lower() in tab_name.lower() for dk in crawl_cfg.danger_keywords):
                                    continue
                                await tab_el.click(timeout=3000)
                                await page.wait_for_timeout(260)
                                tab_dom = await page.evaluate(DOM_EXTRACTOR_JS)
                                tab_sig = _compute_dom_signature(cap.path, tab_dom)
                                if tab_sig not in seen_signatures:
                                    page_counter += 1
                                    tpid = f"page_{page_counter:03d}_tab"
                                    tcap = await _capture_page_state(
                                        page=page,
                                        page_id=tpid,
                                        order_index=len(captured_pages),
                                        depth=depth,
                                        state_label=f"Tab: {tab_name}",
                                        screenshots_dir=screenshots_dir,
                                        full_page=crawl_cfg.full_page_screenshot,
                                        hide_banners=crawl_cfg.hide_cookie_banners,
                                        parent_page_id=cap.id,
                                        pre_extracted_data=tab_dom,
                                        annotate=False,
                                    )
                                    t_clean = screenshots_dir / f"{tpid}_clean.png"
                                    if any(_screenshots_are_visually_identical(prev, t_clean) for prev in child_shots) or not _has_meaningful_new_ui(tcap, cap):
                                        t_clean.unlink(missing_ok=True)
                                        (screenshots_dir / f"{tpid}_annotated.png").unlink(missing_ok=True)
                                    else:
                                        _prioritize_new_elements(tcap, cap)
                                        if annotate_during_crawl:
                                            annotate_screenshot(t_clean, screenshots_dir / f"{tpid}_annotated.png", tcap.ui_elements)
                                        tcap.dom_signature = tab_sig
                                        seen_signatures.add(tab_sig)
                                        child_shots.append(t_clean)
                                        captured_pages.append(tcap)
                                        progress_cb(tcap)
                                        log_cb(f"  ↳ Captured tab view: {tab_name}")
                            except Exception:
                                continue

                    # Step 2b: Safe modal/drawer trigger exploration (Add / Create / Filter / Details)
                    if crawl_cfg.explore_modals and len(captured_pages) < effective_max_pages:
                        safe_triggers = page.locator(
                            'button:visible, [role="button"]:visible, a.btn[href="#"]:visible'
                        )
                        btn_count = min(await safe_triggers.count(), 25 if crawl_cfg.auto_max_interactive else 14)
                        modal_cap = 8 if crawl_cfg.auto_max_interactive else crawl_cfg.max_interactive_per_page
                        modals_captured = 0
                        for bi in range(btn_count):
                            if modals_captured >= modal_cap or len(captured_pages) >= effective_max_pages:
                                break
                            try:
                                btn = safe_triggers.nth(bi)
                                if await btn.get_attribute("aria-expanded") is not None:
                                    continue
                                btext = (await btn.inner_text()).strip()
                                if not btext or len(btext) > 35:
                                    continue
                                low = btext.lower()
                                if any(dk.lower() in low for dk in crawl_cfg.danger_keywords):
                                    continue
                                if not any(kw in low for kw in ["add", "new", "create", "modal", "filter", "import", "settings", "নতুন", "যোগ"]):
                                    continue
                                before_modals = await page.locator('[role="dialog"]:visible, .modal.show:visible, .modal:visible, [data-modal="open"]:visible').count()
                                url_before = page.url
                                await btn.click(timeout=2500)
                                await page.wait_for_timeout(320)
                                after_modals = await page.locator('[role="dialog"]:visible, .modal.show:visible, .modal:visible, [data-modal="open"]:visible').count()
                                if after_modals > before_modals:
                                    m_dom = await page.evaluate(DOM_EXTRACTOR_JS)
                                    m_sig = _compute_dom_signature(cap.path, m_dom)
                                    if m_sig not in seen_signatures:
                                        page_counter += 1
                                        mpid = f"page_{page_counter:03d}_modal"
                                        mcap = await _capture_page_state(
                                            page=page,
                                            page_id=mpid,
                                            order_index=len(captured_pages),
                                            depth=depth,
                                            state_label=f"Action / Modal: {btext}",
                                            screenshots_dir=screenshots_dir,
                                            full_page=crawl_cfg.full_page_screenshot,
                                            hide_banners=crawl_cfg.hide_cookie_banners,
                                            parent_page_id=cap.id,
                                            pre_extracted_data=m_dom,
                                            annotate=False,
                                        )
                                        m_clean = screenshots_dir / f"{mpid}_clean.png"
                                        if any(_screenshots_are_visually_identical(prev, m_clean) for prev in child_shots) or not _has_meaningful_new_ui(mcap, cap):
                                            m_clean.unlink(missing_ok=True)
                                            (screenshots_dir / f"{mpid}_annotated.png").unlink(missing_ok=True)
                                        else:
                                            _prioritize_new_elements(mcap, cap)
                                            if annotate_during_crawl:
                                                annotate_screenshot(m_clean, screenshots_dir / f"{mpid}_annotated.png", mcap.ui_elements)
                                            mcap.dom_signature = m_sig
                                            seen_signatures.add(m_sig)
                                            child_shots.append(m_clean)
                                            captured_pages.append(mcap)
                                            progress_cb(mcap)
                                            modals_captured += 1
                                            log_cb(f"  ↳ Captured modal/action view: {btext}")
                                    await page.keyboard.press("Escape")
                                    await page.wait_for_timeout(250)
                                if page.url != url_before:
                                    await page.goto(url_before, wait_until="domcontentloaded", timeout=15000)
                                    await page.wait_for_timeout(400)
                            except Exception:
                                continue

                # Step 2c: Safe SPA sidebar/nav button exploration (for React/Vue/Livewire admin panels without hrefs)
                if crawl_cfg.explore_tabs and depth == 0 and len(captured_pages) < effective_max_pages:
                    spa_navs = page.locator('aside button:visible:not([aria-expanded]), .sidebar button:visible:not([aria-expanded]), nav button:visible:not([aria-expanded]), aside a[href="#"]:visible, .sidebar a[href="#"]:visible')
                    spa_cap = 40 if crawl_cfg.auto_max_interactive else max(crawl_cfg.max_interactive_per_page, 0)
                    spa_cnt = min(await spa_navs.count(), spa_cap)
                    base_cap = captured_pages[-1] if captured_pages else None
                    base_clean = (screenshots_dir / f"{base_cap.id}_clean.png") if base_cap else None
                    for si in range(spa_cnt):
                        if len(captured_pages) >= effective_max_pages or crawl_manager.is_cancelled(project_id):
                            break
                        try:
                            s_el = spa_navs.nth(si)
                            s_lbl = (await s_el.inner_text()).strip()
                            if not s_lbl or len(s_lbl) > 40:
                                continue
                            if any(dk.lower() in s_lbl.lower() for dk in crawl_cfg.danger_keywords):
                                continue
                            await s_el.click(timeout=2500)
                            await page.wait_for_timeout(550)
                            s_dom = await page.evaluate(DOM_EXTRACTOR_JS)
                            s_sig = _compute_dom_signature(urlparse(page.url).path or "/", s_dom)
                            if s_sig not in seen_signatures:
                                page_counter += 1
                                spid = f"page_{page_counter:03d}_menu"
                                scap = await _capture_page_state(
                                    page=page,
                                    page_id=spid,
                                    order_index=len(captured_pages),
                                    depth=depth + 1,
                                    state_label=f"Menu: {s_lbl}",
                                    screenshots_dir=screenshots_dir,
                                    full_page=crawl_cfg.full_page_screenshot,
                                    hide_banners=crawl_cfg.hide_cookie_banners,
                                    parent_page_id=base_cap.id if base_cap else None,
                                    pre_extracted_data=s_dom,
                                    annotate=False,
                                )
                                s_clean = screenshots_dir / f"{spid}_clean.png"
                                if base_clean and _screenshots_are_visually_identical(base_clean, s_clean):
                                    s_clean.unlink(missing_ok=True)
                                    (screenshots_dir / f"{spid}_annotated.png").unlink(missing_ok=True)
                                else:
                                    if base_cap:
                                        _prioritize_new_elements(scap, base_cap)
                                        if annotate_during_crawl:
                                            annotate_screenshot(s_clean, screenshots_dir / f"{spid}_annotated.png", scap.ui_elements)
                                    scap.dom_signature = s_sig
                                    seen_signatures.add(s_sig)
                                    captured_pages.append(scap)
                                    progress_cb(scap)
                                    log_cb(f"  ↳ Captured SPA menu screen: {s_lbl}")
                        except Exception:
                            continue

                # Enqueue discovered internal links (prioritize nav links first)
                if depth < effective_max_depth:
                    links = raw_dom.get("links", [])
                    links_sorted = sorted(links, key=lambda l: (0 if l.get("in_nav") else 1))
                    for lnk in links_sorted:
                        href = lnk.get("href", "")
                        if not href:
                            continue
                        full_href = urljoin(page.url, href)
                        norm_child = _canon_url(full_href)
                        if norm_child in seen_urls:
                            continue
                        if is_url_allowed(full_href):
                            if not any(_canon_url(q_url) == norm_child for q_url, _ in queue):
                                queue.append((full_href, depth + 1))

            if created_context:
                await context.close()
            elif created_page and is_cdp:
                await page.close()
        finally:
            if not is_cdp:
                await browser.close()
            crawl_manager.clear(project_id)

    return captured_pages


async def run_with_proactor_loop(coro_factory: Callable[[], Any]):
    """Run an async Playwright coroutine on a ProactorEventLoop on Windows if the host loop lacks subprocess support."""
    loop = asyncio.get_running_loop()
    if sys.platform == "win32" and isinstance(loop, asyncio.SelectorEventLoop):
        def _runner():
            proactor = asyncio.ProactorEventLoop()
            asyncio.set_event_loop(proactor)
            try:
                return proactor.run_until_complete(coro_factory())
            finally:
                proactor.close()
        return await asyncio.to_thread(_runner)
    return await coro_factory()


async def render_html_to_pdf(
    html_content: str,
    pdf_path: Path,
    page_size: str = "A4",
    header_left: str = "Software User Manual",
    header_right: str = "",
    footer_left: str = "ManualForge Studio",
    page_label: str = "Page",
) -> Path:
    """Render styled HTML (with full Bangla + English font support) to crisp PDF via temp file navigation."""
    import html as _html
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_html = pdf_path.with_name(f"._{pdf_path.stem}_render.html")
    tmp_html.write_text(html_content, encoding="utf-8")

    hl = _html.escape(header_left)
    hr = _html.escape(header_right)
    fl = _html.escape(footer_left)
    pl = _html.escape(page_label)

    async def _do_pdf() -> Path:
        async with async_playwright() as pw:
            browser = await launch_browser_with_fallback(pw, channel="auto", headless=True)
            try:
                page = await browser.new_page()
                await page.goto(tmp_html.resolve().as_uri(), wait_until="domcontentloaded", timeout=180000)
                await page.evaluate(
                    """() => Promise.all(Array.from(document.images).map(img =>
                        img.complete ? null : new Promise(res => { img.onload = res; img.onerror = res; })
                    ))"""
                )
                await page.wait_for_timeout(400)
                await page.pdf(
                    path=str(pdf_path),
                    format=page_size if page_size in ("A4", "Letter") else "A4",
                    print_background=True,
                    margin={"top": "18mm", "right": "14mm", "bottom": "18mm", "left": "14mm"},
                    display_header_footer=True,
                    header_template=(
                        '<div style="font-family:\'Nirmala UI\',\'Segoe UI\',sans-serif;font-size:8.5px;'
                        'color:#475569;width:100%;display:flex;justify-content:space-between;align-items:center;'
                        'border-bottom:1px solid #cbd5e1;padding:0 14mm 4px;margin:0;">'
                        f'<span style="font-weight:700;color:#1e293b;">{hl}</span>'
                        f'<span>{hr}</span>'
                        '</div>'
                    ),
                    footer_template=(
                        '<div style="font-family:\'Nirmala UI\',\'Segoe UI\',sans-serif;font-size:8.5px;'
                        'color:#475569;width:100%;display:flex;justify-content:space-between;align-items:center;'
                        'border-top:1px solid #cbd5e1;padding:4px 14mm 0;margin:0;">'
                        f'<span>{fl}</span>'
                        f'<span style="font-weight:700;color:#1e293b;">{pl} <span class="pageNumber"></span> / <span class="totalPages"></span></span>'
                        '</div>'
                    ),
                )
                return pdf_path
            finally:
                await browser.close()

    try:
        return await run_with_proactor_loop(_do_pdf)
    finally:
        try:
            tmp_html.unlink(missing_ok=True)
        except Exception:
            pass


async def render_split_manual_to_pdf(
    front_html: str,
    body_html: str,
    pdf_path: Path,
    toc_targets: List[Tuple[str, str, str]],
    page_size: str = "A4",
    header_left: str = "Software User Manual",
    header_right: str = "",
    footer_left: str = "ManualForge Studio",
    page_label: str = "Page",
    use_bn_digits: bool = False,
) -> Path:
    """Render Cover + Separate TOC (no page numbers) and Main Contents (Page 1..N) and inject exact TOC page numbers."""
    import html as _html
    import pymupdf

    if not front_html.strip():
        return await render_html_to_pdf(
            body_html,
            pdf_path,
            page_size=page_size,
            header_left=header_left,
            header_right=header_right,
            footer_left=footer_left,
            page_label=page_label,
        )

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_body_html = pdf_path.with_name(f"._{pdf_path.stem}_body.html")
    tmp_front_html = pdf_path.with_name(f"._{pdf_path.stem}_front.html")
    tmp_body_pdf = pdf_path.with_name(f"._{pdf_path.stem}_body.pdf")
    tmp_front_pdf = pdf_path.with_name(f"._{pdf_path.stem}_front.pdf")
    tmp_body_html.write_text(body_html, encoding="utf-8")

    hl = _html.escape(header_left)
    hr = _html.escape(header_right)
    fl = _html.escape(footer_left)
    pl = _html.escape(page_label)
    fmt = page_size if page_size in ("A4", "Letter") else "A4"
    bn_trans = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")

    async def _do_split_pdf() -> Path:
        async with async_playwright() as pw:
            browser = await launch_browser_with_fallback(pw, channel="auto", headless=True)
            try:
                page = await browser.new_page()
                await page.goto(tmp_body_html.resolve().as_uri(), wait_until="domcontentloaded", timeout=180000)
                await page.evaluate(
                    """async () => {
                        await Promise.all(Array.from(document.images).map(img =>
                            img.complete ? null : new Promise(res => { img.onload = res; img.onerror = res; })
                        ));
                        if (document.fonts && document.fonts.ready) { await document.fonts.ready; }
                    }"""
                )
                await page.wait_for_timeout(30)
                await page.pdf(
                    path=str(tmp_body_pdf),
                    format=fmt,
                    print_background=True,
                    margin={"top": "17mm", "right": "13mm", "bottom": "17mm", "left": "13mm"},
                    display_header_footer=True,
                    header_template=(
                        '<div style="font-family:\'Nirmala UI\',\'Segoe UI\',sans-serif;font-size:8.5px;'
                        'color:#475569;width:100%;display:flex;justify-content:space-between;align-items:center;'
                        'border-bottom:1px solid #cbd5e1;padding:0 13mm 4px;margin:0;">'
                        f'<span style="font-weight:700;color:#1e293b;">{hl}</span>'
                        f'<span>{hr}</span>'
                        '</div>'
                    ),
                    footer_template=(
                        '<div style="font-family:\'Nirmala UI\',\'Segoe UI\',sans-serif;font-size:8.5px;'
                        'color:#475569;width:100%;display:flex;justify-content:space-between;align-items:center;'
                        'border-top:1px solid #cbd5e1;padding:4px 13mm 0;margin:0;">'
                        f'<span>{fl}</span>'
                        f'<span style="font-weight:700;color:#1e293b;">{pl} <span class="pageNumber"></span> / <span class="totalPages"></span></span>'
                        '</div>'
                    ),
                )

                # Extract exact 1-based main-content page numbers for every chapter via PyMuPDF
                body_doc = pymupdf.open(str(tmp_body_pdf))
                try:
                    page_texts = [body_doc[i].get_text("text") for i in range(len(body_doc))]
                    total_body_pages = len(body_doc)
                    cur_idx = 0
                    resolved_map: Dict[str, int] = {}
                    for pid, num_prefix, title_snippet in toc_targets:
                        found = None
                        marker = f"{num_prefix}."
                        snip = title_snippet[:24].strip()
                        for pi in range(cur_idx, total_body_pages):
                            txt = page_texts[pi]
                            if marker in txt and (not snip or snip in txt):
                                found = pi + 1
                                cur_idx = pi
                                break
                        if found is None and snip:
                            for pi in range(cur_idx, total_body_pages):
                                if snip in page_texts[pi]:
                                    found = pi + 1
                                    cur_idx = pi
                                    break
                        if found is None:
                            found = min(total_body_pages, cur_idx + 1)
                        resolved_map[pid] = found

                    filled_front = front_html.replace('href="#sec-', 'href="https://manualforge.invalid/#sec-')
                    for pid, pnum in resolved_map.items():
                        disp = str(pnum).translate(bn_trans) if use_bn_digits else str(pnum)
                        filled_front = filled_front.replace(f"{{{{PG:{pid}}}}}", disp)
                    tmp_front_html.write_text(filled_front, encoding="utf-8")

                    await page.goto(tmp_front_html.resolve().as_uri(), wait_until="load", timeout=60000)
                    await page.pdf(
                        path=str(tmp_front_pdf),
                        format=fmt,
                        print_background=True,
                        margin={"top": "13mm", "right": "13mm", "bottom": "13mm", "left": "13mm"},
                        display_header_footer=False,
                    )

                    front_doc = pymupdf.open(str(tmp_front_pdf))
                    try:
                        front_pages_cnt = len(front_doc)
                        front_doc.insert_pdf(body_doc)
                        # Make TOC links jump cleanly into the merged main-content pages
                        for fp_idx in range(front_pages_cnt):
                            fp = front_doc[fp_idx]
                            for lnk in list(fp.get_links()):
                                uri = lnk.get("uri") or ""
                                if "#sec-" in uri:
                                    target_pid = uri.split("#sec-", 1)[1]
                                    if target_pid in resolved_map:
                                        fp.delete_link(lnk)
                                        fp.insert_link({
                                            "kind": pymupdf.LINK_GOTO,
                                            "from": lnk["from"],
                                            "page": front_pages_cnt + resolved_map[target_pid] - 1,
                                        })
                        front_doc.save(str(pdf_path), deflate=False, garbage=1)
                    finally:
                        front_doc.close()
                finally:
                    body_doc.close()
                return pdf_path
            finally:
                await browser.close()

    try:
        return await run_with_proactor_loop(_do_split_pdf)
    finally:
        for f in (tmp_body_html, tmp_front_html, tmp_body_pdf, tmp_front_pdf):
            try:
                f.unlink(missing_ok=True)
            except Exception:
                pass
