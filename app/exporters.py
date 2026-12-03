"""Professional multi-format manual exporters: Interactive HTML, PDF, DOCX, and Markdown ZIP."""

from __future__ import annotations

import base64
import html
import io
import re
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .annotator import select_page_display_ui
from .browser_engine import render_html_to_pdf, render_split_manual_to_pdf
from .doc_generator import generate_offline_page_doc, nfc, to_bn_digits
from .models import (
    ImageSizeMode,
    LanguageMode,
    ManualDetailLevel,
    ManualFilterConfig,
    PageCapture,
    PageCategory,
    ProjectData,
    ScreenshotMode,
    ThemePreset,
)
from .templates_catalog import (
    get_cover_design,
    get_toc_template,
    render_cover_css_and_html,
    render_toc_css_and_html,
)

THEME_PALETTES = {
    ThemePreset.CORPORATE_BLUE: {"primary": "#1d4ed8", "dark": "#0f172a", "soft": "#eff6ff", "border": "#bfdbfe"},
    ThemePreset.EXECUTIVE_SLATE: {"primary": "#334155", "dark": "#0f172a", "soft": "#f1f5f9", "border": "#cbd5e1"},
    ThemePreset.MODERN_EMERALD: {"primary": "#047857", "dark": "#064e3b", "soft": "#ecfdf5", "border": "#a7f3d0"},
    ThemePreset.MINIMAL_PRINT: {"primary": "#111827", "dark": "#000000", "soft": "#f9fafb", "border": "#d1d5db"},
}


def _thumb_signature(img_path: Optional[Path], project_dir: Optional[Path] = None) -> Optional[bytes]:
    """Fast viewport-fold 24x16 grayscale signature with disk cache so massive PNGs dedupe instantaneously."""
    if not img_path or not img_path.exists():
        return None
    try:
        st = img_path.stat()
        cache_file: Optional[Path] = None
        if project_dir is not None:
            cdir = project_dir / "screenshots" / ".export_cache"
            cdir.mkdir(parents=True, exist_ok=True)
            cache_file = cdir / f"{img_path.stem}_{st.st_mtime_ns}.thumb"
            if cache_file.exists():
                data = cache_file.read_bytes()
                if len(data) == 384:
                    return data
        from PIL import Image as PILImage
        PILImage.MAX_IMAGE_PIXELS = None
        with PILImage.open(img_path) as im:
            w, h = im.size
            fold_h = min(h, max(1, int(w * 0.9)))
            if fold_h < h:
                im = im.crop((0, 0, w, fold_h))
            sig = im.convert("L").resize((24, 16)).tobytes()
        if cache_file is not None and len(sig) == 384:
            cache_file.write_bytes(sig)
        return sig
    except Exception:
        return None


def _is_visually_close(sig_a: Optional[bytes], sig_b: Optional[bytes], threshold: float = 2.2) -> bool:
    if not sig_a or not sig_b or len(sig_a) != len(sig_b):
        return False
    mean_diff = sum(abs(a - b) for a, b in zip(sig_a, sig_b)) / len(sig_a)
    return mean_diff < threshold


def _count_new_ui_items(sub: PageCapture, parent: PageCapture) -> int:
    parent_keys = {(el.label.strip().lower(), el.element_type) for el in parent.ui_elements if el.included}
    new_ui = [el for el in sub.ui_elements if el.included and (el.label.strip().lower(), el.element_type) not in parent_keys]
    p_fields = {f.name for f in parent.form_fields}
    new_fields = sum(1 for f in sub.form_fields if f.name not in p_fields)
    return len(new_ui) + new_fields * 2


def filter_pages_for_manual(project: ProjectData, project_dir: Optional[Path] = None) -> List[PageCapture]:
    """Apply user filters + Summary uniqueness (1 mother screenshot per screen + genuinely new dropdown/slide states)."""
    cfg = project.manual_config
    q = (cfg.search_query or "").strip().lower()
    cats = set(cfg.selected_categories or [])
    is_summary = cfg.detail_level == ManualDetailLevel.SUMMARY
    page_by_id = {pg.id: pg for pg in project.pages}

    seen_mother_sigs: set = set()
    seen_mother_paths: set = set()
    seen_mother_base_routes: set = set()
    seen_mother_thumbs: List[Tuple[bytes, str, str]] = []
    included_mother_ids: set = set()
    sibling_thumbs_by_parent: Dict[str, List[bytes]] = {}
    seen_child_keys: set = set()

    selected: List[PageCapture] = []
    for p in sorted(project.pages, key=lambda x: x.order_index):
        if not p.included:
            continue
        if cats and p.category.value not in cats:
            continue
        if cfg.max_depth_filter is not None and p.depth > cfg.max_depth_filter:
            continue

        t_check = f"{p.page_title} {p.h1_title} {p.doc.title_en if p.doc else ''}".lower()
        if any(err in t_check for err in ("page not found", "404 not found", "error 404", "502 bad gateway", "500 internal server error")):
            continue

        if q:
            haystack = " ".join([
                p.page_title,
                p.h1_title,
                p.url,
                p.path,
                p.module_group,
                p.category.value,
                p.state_label,
                p.doc.title_en if p.doc else "",
                p.doc.title_bn if p.doc else "",
            ]).lower()
            if q not in haystack:
                continue

        if p.doc is None:
            p.doc = generate_offline_page_doc(p, cfg)

        if is_summary:
            raw_path = (p.path or "/").split("?")[0]
            if "#/" not in raw_path:
                raw_path = raw_path.split("#")[0]
            raw_path = raw_path.rstrip("/") or "/"
            norm_path = re.sub(r"/\d+(?=/|$)", "/{id}", raw_path)
            norm_path = re.sub(r"/[0-9a-f]{8,}(?=/|$)", "/{uuid}", norm_path, flags=re.IGNORECASE)
            shot_rel = p.screenshot_clean_rel or p.screenshot_annotated_rel
            eff_dir = project_dir
            thumb = _thumb_signature(eff_dir / shot_rel, eff_dir) if (eff_dir and shot_rel) else None
            mother_title = (p.h1_title or p.page_title or "").strip().lower()

            if not p.parent_page_id:
                # Mother screen: keep only 1 unique screenshot per distinct view/screen (collapse #hash anchors & SPA dashboard shells)
                if raw_path in seen_mother_base_routes and (p.state_label or "Default View").strip().lower() == "default view":
                    continue
                if norm_path != raw_path and (norm_path, mother_title) in seen_mother_paths:
                    continue
                if p.dom_signature and p.dom_signature in seen_mother_sigs:
                    continue
                if (norm_path, p.state_label) in seen_mother_paths:
                    continue
                if thumb:
                    is_dup_visual = False
                    for prev_thumb, prev_title, prev_norm in seen_mother_thumbs:
                        # Stricter dedupe (2.9) when screens share same title or live under /dashboard/* template routes
                        same_shell = (prev_title == mother_title) or (norm_path.startswith("/dashboard/") and prev_norm.startswith("/dashboard/"))
                        thresh = 2.9 if same_shell else 2.2
                        if _is_visually_close(thumb, prev_thumb, threshold=thresh):
                            is_dup_visual = True
                            break
                    if is_dup_visual:
                        continue
                seen_mother_base_routes.add(raw_path)
                if p.dom_signature:
                    seen_mother_sigs.add(p.dom_signature)
                seen_mother_paths.add((norm_path, mother_title))
                seen_mother_paths.add((norm_path, p.state_label))
                if thumb:
                    seen_mother_thumbs.append((thumb, mother_title, norm_path))
                    sibling_thumbs_by_parent[p.id] = [thumb]
                included_mother_ids.add(p.id)
            else:
                # Child dropdown / hidden slide / modal / tab: include ONLY if it reveals new controls & a distinct screenshot
                parent = page_by_id.get(p.parent_page_id)
                if parent and p.parent_page_id not in included_mother_ids:
                    if p.dom_signature and p.dom_signature in seen_mother_sigs:
                        continue
                if parent:
                    st_low = (p.state_label or "").lower()
                    is_dropdown_or_menu = any(k in st_low for k in ("dropdown", "menu"))
                    min_new = 1 if is_dropdown_or_menu else 2
                    if _count_new_ui_items(p, parent) < min_new:
                        continue
                    sibs = sibling_thumbs_by_parent.setdefault(p.parent_page_id, [])
                    if thumb and any(_is_visually_close(thumb, prev, threshold=2.2) for prev in sibs):
                        continue
                    child_k = (p.parent_page_id, st_low.strip())
                    if child_k in seen_child_keys:
                        continue
                    seen_child_keys.add(child_k)
                    if thumb:
                        sibs.append(thumb)

        selected.append(p)
    return selected


def _disambiguate_page_titles(pages: List[PageCapture], cfg: ManualFilterConfig) -> Dict[str, Tuple[str, str]]:
    """Return unique (title_en, title_bn) per page id so identical report/menu headings never repeat blindly."""
    counts_en: Dict[str, int] = {}
    out: Dict[str, Tuple[str, str]] = {}
    for p in pages:
        doc = p.doc or generate_offline_page_doc(p, cfg)
        base_en = doc.title_en.strip()
        counts_en[base_en.lower()] = counts_en.get(base_en.lower(), 0) + 1

    seen_en: Dict[str, int] = {}
    for p in pages:
        doc = p.doc or generate_offline_page_doc(p, cfg)
        t_en = doc.title_en.strip()
        t_bn = doc.title_bn.strip()
        key = t_en.lower()
        if counts_en.get(key, 0) > 1:
            leaf = (p.path or "/").split("?")[0].strip("/").split("/")[-1]
            leaf_clean = leaf.replace("-", " ").replace("_", " ").strip().title()
            if leaf_clean and leaf_clean.lower() not in key and len(leaf_clean) <= 28:
                cand_en = f"{t_en} ({leaf_clean})"
                cand_bn = f"{t_bn} ({leaf_clean})"
            else:
                n = seen_en.get(key, 0) + 1
                seen_en[key] = n
                cand_en = t_en if n == 1 else f"{t_en} ({n})"
                cand_bn = t_bn if n == 1 else f"{t_bn} ({to_bn_digits(n)})"
            if cand_en.lower() in seen_en:
                n2 = seen_en[cand_en.lower()] + 1
                seen_en[cand_en.lower()] = n2
                cand_en = f"{cand_en} #{n2}"
                cand_bn = f"{cand_bn} #{to_bn_digits(n2)}"
            seen_en[cand_en.lower()] = 1
            out[p.id] = (cand_en, cand_bn)
        else:
            out[p.id] = (t_en, t_bn)
    return out


def _font_stack_css(cfg: ManualFilterConfig) -> str:
    ff = (getattr(cfg, "font_family", "Inter") or "Inter").replace("'", "")
    return f"'{ff}', 'Noto Sans Bengali', 'Nirmala UI', 'Vrinda', 'Segoe UI', sans-serif"


def _hex_to_rgb(hex_str: str, default: Tuple[int, int, int] = (29, 78, 216)) -> RGBColor:
    h = (hex_str or "").lstrip("#")
    try:
        if len(h) == 6:
            return RGBColor(int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))
    except Exception:
        pass
    return RGBColor(*default)


def _get_optimized_export_image(img_path: Path, project_dir: Path, max_width: int = 1440) -> Path:
    """Create a cached, print-crisp JPEG copy for fast HTML/PDF/DOCX exports without altering original PNGs."""
    if not img_path.exists():
        return img_path
    cache_dir = project_dir / "screenshots" / ".export_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached_jpg = cache_dir / f"{img_path.stem}_{max_width}_q86.jpg"
    try:
        if cached_jpg.exists() and cached_jpg.stat().st_mtime >= img_path.stat().st_mtime:
            return cached_jpg
        from PIL import Image as PILImage
        with PILImage.open(img_path) as im:
            rgb = im.convert("RGB")
            if rgb.width > max_width:
                new_h = max(1, int(rgb.height * (max_width / rgb.width)))
                rgb = rgb.resize((max_width, new_h), PILImage.Resampling.BILINEAR)
            rgb.save(cached_jpg, format="JPEG", quality=86, subsampling="4:2:0", optimize=False)
        return cached_jpg
    except Exception:
        return img_path


def _choose_export_image_max_width(page_count: int, is_summary: bool, two_shots: bool) -> int:
    """Scale export JPEG max width by document size so UI text stays sharp with fast PDF/HTML/DOCX builds."""
    if page_count > 160:
        return 820 if (two_shots and not is_summary) else 880
    if page_count > 100:
        if two_shots and not is_summary:
            return 900
        return 980
    if page_count > 40:
        return 1080 if two_shots else 1200
    return 1440


def _active_ui_and_numbers(
    page: PageCapture,
    page_by_id: Dict[str, PageCapture],
    elem_type_filter: set,
    seen_chrome_counts: Optional[Dict[Tuple[str, str], int]] = None,
    is_summary: bool = False,
) -> Tuple[list, Dict[int, int]]:
    """Return ordered UI elements + sequential 1..N badge map matching screenshot callouts 1-to-1."""
    max_y = float((page.viewport_css_width or 1440) * 0.78)
    return select_page_display_ui(
        page=page,
        page_by_id=page_by_id,
        selected_element_types=list(elem_type_filter) if elem_type_filter else None,
        seen_chrome_counts=seen_chrome_counts,
        is_summary=is_summary,
        max_y_css=max_y,
    )


def _active_ui_for_page(
    page: PageCapture,
    page_by_id: Dict[str, PageCapture],
    elem_type_filter: set,
    seen_chrome_counts: Optional[Dict[Tuple[str, str], int]] = None,
    is_summary: bool = False,
) -> list:
    """Return unique UI elements matching screenshot callout ordering."""
    ordered, _ = _active_ui_and_numbers(page, page_by_id, elem_type_filter, seen_chrome_counts, is_summary=is_summary)
    return ordered


def _resolve_img_src(
    rel_path: str,
    project_id: str,
    project_dir: Path,
    image_src_mode: str = "data",
    max_width: int = 1440,
) -> str:
    img_path = project_dir / rel_path
    if not img_path.exists():
        return ""
    if image_src_mode == "api":
        try:
            ver = int(img_path.stat().st_mtime_ns // 1_000_000)
        except Exception:
            ver = 0
        return f"/api/projects/{project_id}/screenshots/{img_path.name}?preview=1&v={ver}"
    opt_path = _get_optimized_export_image(img_path, project_dir, max_width=max_width)
    if image_src_mode == "file":
        return opt_path.resolve().as_uri()
    mime = "image/jpeg" if opt_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
    b64 = base64.b64encode(opt_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def _prewarm_export_cache(
    pages: List[PageCapture],
    project_dir: Path,
    cfg: ManualFilterConfig,
    max_width: int,
) -> None:
    """Compress export images concurrently across threads to make large HTML/PDF/DOCX generation ~5x faster."""
    is_summary = cfg.detail_level == ManualDetailLevel.SUMMARY
    if cfg.screenshot_mode == ScreenshotMode.NONE and not is_summary:
        return
    paths: List[Path] = []
    for p in pages:
        if p.screenshot_annotated_rel:
            fp = project_dir / p.screenshot_annotated_rel
            if fp.exists():
                paths.append(fp)
        if p.screenshot_clean_rel and (
            cfg.screenshot_mode in (ScreenshotMode.CLEAN, ScreenshotMode.BOTH)
            or (is_summary and not p.screenshot_annotated_rel)
        ):
            fp = project_dir / p.screenshot_clean_rel
            if fp.exists():
                paths.append(fp)
    if len(paths) <= 2:
        for fp in paths:
            _get_optimized_export_image(fp, project_dir, max_width=max_width)
        return
    with ThreadPoolExecutor(max_workers=min(8, max(2, len(paths)))) as pool:
        list(pool.map(lambda fp: _get_optimized_export_image(fp, project_dir, max_width=max_width), paths))


def _esc(val: str) -> str:
    return html.escape(nfc(val or ""))


def _lbl(en: str, bn: str, mode: LanguageMode) -> str:
    if mode == LanguageMode.ENGLISH_ONLY:
        return _esc(en)
    if mode == LanguageMode.BANGLA_ONLY:
        return _esc(bn)
    return f"{_esc(en)} / {_esc(bn)}"


def _num_str(num: int, mode: LanguageMode, pad: int = 2) -> str:
    s = f"{num:0{pad}d}"
    return to_bn_digits(s) if mode == LanguageMode.BANGLA_ONLY else s


def _bilingual_block(
    en_html: str,
    bn_html: str,
    lang_mode: LanguageMode,
    tag_class: str = "bi-block",
) -> str:
    if lang_mode == LanguageMode.ENGLISH_ONLY:
        return f'<div class="{tag_class} lang-en">{en_html}</div>'
    if lang_mode == LanguageMode.BANGLA_ONLY:
        return f'<div class="{tag_class} lang-bn">{bn_html}</div>'
    if lang_mode == LanguageMode.BILINGUAL_SEQUENTIAL:
        return (
            f'<div class="{tag_class} seq">'
            f'<div class="lang-en"><span class="lang-pill en">EN</span>{en_html}</div>'
            f'<div class="lang-bn"><span class="lang-pill bn">বাংলা</span>{bn_html}</div>'
            f"</div>"
        )
    # BILINGUAL_SIDE_BY_SIDE
    return (
        f'<div class="{tag_class} side-by-side">'
        f'<div class="col-en lang-en"><span class="lang-pill en">English</span>{en_html}</div>'
        f'<div class="col-bn lang-bn"><span class="lang-pill bn">বাংলা</span>{bn_html}</div>'
        f"</div>"
    )


def _build_manual_sections(
    project: ProjectData,
    project_dir: Path,
    for_pdf: bool = False,
    image_src_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble reusable styled HTML sections (cover, separate TOC, main contents, CSS head)."""
    cfg = project.manual_config
    pages = filter_pages_for_manual(project, project_dir=project_dir)
    title_map = _disambiguate_page_titles(pages, cfg)
    font_stack = _font_stack_css(cfg)
    base_pt = int(getattr(cfg, "font_size_pt", 10) or 10)
    base_px = round(base_pt * 1.32, 1)
    h2_px = round(base_px * 1.38, 1)
    tbl_px = round(base_px * 0.92, 1)
    is_summary = cfg.detail_level == ManualDetailLevel.SUMMARY
    src_mode = image_src_mode or ("file" if for_pdf else "data")
    two_shots = cfg.screenshot_mode == ScreenshotMode.BOTH and not is_summary
    img_max_w = _choose_export_image_max_width(len(pages), is_summary, two_shots)
    if src_mode in ("file", "data"):
        _prewarm_export_cache(pages, project_dir, cfg, img_max_w)

    pal = THEME_PALETTES.get(cfg.theme, THEME_PALETTES[ThemePreset.CORPORATE_BLUE])
    cov_spec = get_cover_design(getattr(cfg, "cover_template", "cover_01"))
    primary = cfg.accent_color or cov_spec["primary"] or pal["primary"]
    soft = pal["soft"]
    border = pal["border"]
    dark = getattr(cfg, "heading_color", "") or pal["dark"]
    text_color = getattr(cfg, "text_color", "") or "#1e293b"

    # Group pages by module if requested
    grouped: OrderedDict[str, List[PageCapture]] = OrderedDict()
    if cfg.group_by_module:
        for p in pages:
            grouped.setdefault(p.module_group or "Core Modules", []).append(p)
    else:
        grouped["Application Screens"] = pages

    # Collect global navigation items
    all_nav_items: List[str] = []
    for p in pages:
        for n in p.nav_items:
            if n not in all_nav_items:
                all_nav_items.append(n)

    now_str = datetime.now().strftime("%Y-%m-%d %H:%M")

    # Build Cover Page (50 selectable templates)
    cover_css, cover_html = ("", "")
    if cfg.include_cover_page:
        logo_tag = f'<img src="{_esc(cfg.logo_base64)}" class="cover-logo" alt="Logo"/>' if cfg.logo_base64 else ""
        title_block = _bilingual_block(
            f"<h1>{_esc(cfg.software_name)}</h1><p class='cover-sub'>Comprehensive Software User Manual &amp; Operational Guide</p>",
            f"<h1 class='bn-font'>{_esc(cfg.software_name_bn)}</h1><p class='cover-sub bn-font'>সফটওয়্যার ব্যবহারকারী নির্দেশিকা ও পূর্ণাঙ্গ ম্যানুয়াল</p>",
            cfg.language_mode,
            "cover-titles",
        )
        screen_total_str = to_bn_digits(len(pages)) if cfg.language_mode == LanguageMode.BANGLA_ONLY else str(len(pages))
        cover_badge_txt = (
            _lbl(f"SUMMARY USER MANUAL • {cfg.version}", f"সংক্ষিপ্ত ব্যবহারকারী ম্যানুয়াল • {cfg.version}", cfg.language_mode)
            if is_summary
            else _lbl(f"OFFICIAL USER MANUAL • {cfg.version}", f"অফিসিয়াল ব্যবহারকারী ম্যানুয়াল • {cfg.version}", cfg.language_mode)
        )
        meta_items = [
            (_lbl("Organization", "প্রতিষ্ঠান", cfg.language_mode), _esc(cfg.organization)),
            (_lbl("Prepared By", "প্রস্তুতকারক", cfg.language_mode), _esc(cfg.author)),
            (_lbl("Target URL", "সফটওয়্যার ঠিকানা", cfg.language_mode), f"<code>{_esc(project.crawl_config.target_url)}</code>"),
            (_lbl("Total Documented Screens", "মোট ডকুমেন্টেড স্ক্রিন", cfg.language_mode), screen_total_str),
            (_lbl("Generated On", "তৈরির তারিখ", cfg.language_mode), now_str),
        ]
        cover_css, cover_html = render_cover_css_and_html(
            cover_id=getattr(cfg, "cover_template", "cover_01"),
            badge_txt=cover_badge_txt,
            logo_html=logo_tag,
            title_block_html=title_block,
            meta_items=meta_items,
            page_break_after=bool(pages or cfg.include_toc),
            font_css=font_stack,
            heading_color=getattr(cfg, "heading_color", ""),
        )

    # Build Separate Table of Contents (10 selectable templates, shows Page # per item)
    toc_css, toc_html = ("", "")
    toc_targets: List[Tuple[str, str, str]] = []
    if cfg.include_toc and pages:
        toc_entries: List[Dict[str, str]] = []
        sec_idx = 1
        est_page = 2 if (cfg.include_executive_overview or cfg.include_navigation_map or cfg.include_login_guide) else 1
        for mod_name, mod_pages in grouped.items():
            for p in mod_pages:
                doc = p.doc or generate_offline_page_doc(p, cfg)
                t_en, t_bn = title_map.get(p.id, (doc.title_en if doc else p.page_title, doc.title_bn if doc else p.page_title))
                label = t_en if cfg.language_mode == LanguageMode.ENGLISH_ONLY else (
                    t_bn if cfg.language_mode == LanguageMode.BANGLA_ONLY else f"{t_en} / {t_bn}"
                )
                num_str = _num_str(sec_idx, cfg.language_mode)
                num_ascii = f"{sec_idx:02d}"
                num_tok = to_bn_digits(sec_idx) if cfg.language_mode in (LanguageMode.BANGLA_ONLY, LanguageMode.BILINGUAL_SEQUENTIAL) else (
                    str(sec_idx) if cfg.language_mode == LanguageMode.ENGLISH_ONLY else num_ascii
                )
                title_snip = t_bn if cfg.language_mode == LanguageMode.BANGLA_ONLY else t_en
                toc_targets.append((p.id, num_tok, title_snip))
                pg_disp = f"{{{{PG:{p.id}}}}}" if for_pdf else (
                    to_bn_digits(est_page) if cfg.language_mode == LanguageMode.BANGLA_ONLY else str(est_page)
                )
                toc_entries.append({
                    "id": p.id,
                    "group": mod_name,
                    "num": num_str,
                    "label": label,
                    "cat": p.category.value,
                    "page_num": pg_disp,
                })
                est_page += 1 if (is_summary or cfg.one_ui_per_page) else 2
                sec_idx += 1

        toc_css, toc_html = render_toc_css_and_html(
            toc_id=getattr(cfg, "toc_template", "toc_01"),
            toc_title=_lbl("Table of Contents", "সূচিপত্র", cfg.language_mode),
            toc_subtitle=_lbl("Page", "পৃষ্ঠা", cfg.language_mode),
            entries=toc_entries,
            primary=primary,
            soft=soft,
            border=border,
            dark=dark,
            page_break_before=bool(cover_html),
            page_break_after=True,
        )

    # Executive Overview
    overview_html = ""
    if cfg.include_executive_overview:
        en_ov = (
            f"<p>This user manual provides complete step-by-step operational documentation for <strong>{_esc(cfg.software_name)}</strong> ({_esc(cfg.version)}). "
            f"It covers {len(pages)} captured user interface screens across {len(grouped)} functional module(s), including authentication, navigation, forms, data tables, and administrative controls.</p>"
            f"<ul><li><strong>Supported Browsers:</strong> Google Chrome, Microsoft Edge, Mozilla Firefox (Latest versions)</li>"
            f"<li><strong>Documentation Tone:</strong> {_esc(cfg.tone.value.replace('_', ' ').title())}</li></ul>"
        )
        bn_ov = (
            f"<p>এই ব্যবহারকারী ম্যানুয়ালটিতে <strong>{_esc(cfg.software_name_bn)}</strong> ({_esc(cfg.version)}) সফটওয়্যারের প্রতিটি স্ক্রিন ও কার্যক্রমের ধাপে ধাপে নির্দেশনা প্রদান করা হয়েছে। "
            f"এতে {to_bn_digits(len(grouped))}টি মডিউলের অধীনে মোট {to_bn_digits(len(pages))}টি ইউজার ইন্টারফেস স্ক্রিনের বিস্তারিত বিবরণ, লগইন প্রক্রিয়া, ফর্ম ফিল্ড এবং অ্যাকশন বাটনের ব্যাখ্যা অন্তর্ভুক্ত রয়েছে।</p>"
            f"<ul><li><strong>উপযোগী ব্রাউজার:</strong> গুগল ক্রোম, মাইক্রোসফট এজ অথবা মজিলা ফায়ারফক্স (সর্বশেষ সংস্করণ)</li>"
            f"<li><strong>নির্দেশনার ধরন:</strong> {_esc(cfg.tone.value.replace('_', ' ').title())}</li></ul>"
        )
        overview_html = f"""
        <section class="section-card">
          <h2>{_lbl('Executive Overview & System Requirements', 'পরিচিতি ও সিস্টেম প্রয়োজনীয়তা', cfg.language_mode)}</h2>
          {_bilingual_block(en_ov, bn_ov, cfg.language_mode)}
        </section>
        """

    # Navigation Architecture Map
    nav_html = ""
    if cfg.include_navigation_map and all_nav_items and not is_summary:
        pills = "".join(f'<span class="nav-chip">{_esc(item)}</span>' for item in all_nav_items[:30])
        en_nv = f"<p>Primary navigation menus discovered across the application:</p><div class='nav-chips'>{pills}</div>"
        bn_nv = f"<p>সফটওয়্যারটির মূল নেভিগেশন মেনুসমূহ নিচে প্রদর্শিত হলো:</p><div class='nav-chips'>{pills}</div>"
        nav_html = f"""
        <section class="section-card">
          <h2>{_lbl('Navigation Architecture', 'নেভিগেশন মেনু কাঠামো', cfg.language_mode)}</h2>
          {_bilingual_block(en_nv, bn_nv, cfg.language_mode)}
        </section>
        """

    # Login Guide summary if login page wasn't captured or as intro
    login_html = ""
    if cfg.include_login_guide and not is_summary:
        login_pages = [p for p in pages if p.category == PageCategory.LOGIN_AUTH]
        en_lg = (
            f"<p>Access <strong>{_esc(cfg.software_name)}</strong> at <code>{_esc(project.login_config.login_url or project.crawl_config.target_url)}</code>. "
            "Enter your authorized username/email and password on the login panel, complete any 2FA/OTP prompt if enabled, and click Sign In.</p>"
        )
        bn_lg = (
            f"<p><strong>{_esc(cfg.software_name_bn)}</strong>-এ প্রবেশ করতে ব্রাউজারে <code>{_esc(project.login_config.login_url or project.crawl_config.target_url)}</code> ওপেন করুন। "
            "আপনার অনুমোদিত ইউজারনেম/ইমেইল এবং পাসওয়ার্ড প্রদান করে সাইন-ইন বাটনে ক্লিক করুন (প্রয়োজনে OTP/2FA যাচাই করুন)।</p>"
        )
        if login_pages:
            en_lg += "<p><em>See detailed annotated Login Screen walkthrough in Section 01 below.</em></p>"
            bn_lg += "<p><em>নিচে ০১ নম্বর অধ্যায়ে লগইন প্যানেলের বিস্তারিত স্ক্রিনশট ও নির্দেশনা দেখুন।</em></p>"
        login_html = f"""
        <section class="section-card">
          <h2>{_lbl('Authentication & Login Guide', 'লগইন ও প্রবেশ নির্দেশিকা', cfg.language_mode)}</h2>
          {_bilingual_block(en_lg, bn_lg, cfg.language_mode)}
        </section>
        """

    # Per-Page Detailed / Summary Chapters
    elem_type_filter = set(cfg.selected_element_types or [])
    page_by_id = {pg.id: pg for pg in project.pages}
    seen_chrome_counts: Dict[Tuple[str, str], int] = {}
    chapters_html: List[str] = []
    sec_num = 1
    for mod_name, mod_pages in grouped.items():
        mod_banner = (
            f'<div class="module-divider"><span>{_lbl("Module", "মডিউল", cfg.language_mode)}: {_esc(mod_name)}</span></div>'
            if cfg.group_by_module else ""
        )

        for mod_idx, p in enumerate(mod_pages):
            doc = p.doc or generate_offline_page_doc(p, cfg)
            active_ui, disp_nums = _active_ui_and_numbers(p, page_by_id, elem_type_filter, seen_chrome_counts, is_summary=is_summary)
            active_fields = [f for f in p.form_fields if f.included]
            active_buttons = [b for b in p.buttons if b.included]
            active_tables = [t for t in p.tables if t.included]

            # Screenshots (1 crisp annotated shot first; in Summary mode always ensure screenshot is included when available)
            shots_html = ""
            num_shots = 0
            if cfg.screenshot_mode != ScreenshotMode.NONE or is_summary:
                imgs: List[str] = []
                want_annot = cfg.screenshot_mode in (ScreenshotMode.ANNOTATED, ScreenshotMode.BOTH) or (
                    is_summary and cfg.screenshot_mode != ScreenshotMode.NONE
                )
                want_clean = (cfg.screenshot_mode == ScreenshotMode.CLEAN) or (
                    cfg.screenshot_mode == ScreenshotMode.BOTH and not is_summary
                )
                lazy_attr = 'decoding="async" ' if src_mode == "api" else ""
                if want_annot and p.screenshot_annotated_rel:
                    uri = _resolve_img_src(p.screenshot_annotated_rel, project.id, project_dir, src_mode, img_max_w)
                    if uri:
                        fig_lbl = _lbl(
                            f"Figure {sec_num}: Smart Annotated UI Diagram",
                            f"চিত্র {to_bn_digits(sec_num)}: চিহ্নিত ও বর্ণনাসহ ইউজার ইন্টারফেস (UI) চিত্র",
                            cfg.language_mode,
                        )
                        imgs.append(
                            f'<figure class="shot-box"><div class="shot-stage"><img {lazy_attr}src="{uri}" alt="Annotated UI"/></div>'
                            f'<figcaption>{fig_lbl}</figcaption></figure>'
                        )
                if (want_clean or (not imgs and is_summary and cfg.screenshot_mode != ScreenshotMode.NONE)) and p.screenshot_clean_rel:
                    uri = _resolve_img_src(p.screenshot_clean_rel, project.id, project_dir, src_mode, img_max_w)
                    if uri:
                        fig_lbl_b = _lbl(
                            f"Figure {sec_num}{'B' if imgs else ''}: Screen Capture",
                            f"চিত্র {to_bn_digits(sec_num)}{'খ' if imgs else ''}: মূল স্ক্রিনশট",
                            cfg.language_mode,
                        )
                        imgs.append(
                            f'<figure class="shot-box"><div class="shot-stage"><img {lazy_attr}src="{uri}" alt="Clean UI"/></div>'
                            f'<figcaption>{fig_lbl_b}</figcaption></figure>'
                        )
                num_shots = len(imgs)
                if num_shots:
                    two_up_cls = " two-up" if (cfg.image_size_mode == ImageSizeMode.HALF_PAGE and num_shots >= 2) else ""
                    shots_html = f'<div class="shots-stack{two_up_cls}">{"".join(imgs)}</div>'

            # Purpose & Summary
            intro_block = _bilingual_block(
                f"<p><strong>Purpose:</strong> {_esc(doc.summary_en)}</p>",
                f"<p><strong>উদ্দেশ্য ও বিবরণ:</strong> {_esc(doc.summary_bn)}</p>",
                cfg.language_mode,
            )

            # Step-by-step + prerequisites (compact 1-line summary strip in Summary mode so page fits on 1 page)
            steps_block = ""
            if cfg.include_step_by_step and (doc.steps_en or doc.steps_bn):
                if is_summary:
                    en_short = " • ".join(_esc(x) for x in doc.steps_en[:2])
                    bn_short = " • ".join(_esc(x) for x in doc.steps_bn[:2])
                    if cfg.language_mode == LanguageMode.ENGLISH_ONLY and en_short:
                        steps_block = f'<div class="sum-steps-line"><strong>Key Actions:</strong> {en_short}</div>'
                    elif cfg.language_mode == LanguageMode.BANGLA_ONLY and bn_short:
                        steps_block = f'<div class="sum-steps-line bn-font"><strong>সংক্ষিপ্ত ব্যবহারবিধি:</strong> {bn_short}</div>'
                    elif en_short or bn_short:
                        steps_block = (
                            f'<div class="sum-steps-line">'
                            f'<div><strong>Key Actions:</strong> {en_short}</div>'
                            f'<div class="bn-sub"><strong>সংক্ষিপ্ত ব্যবহারবিধি:</strong> {bn_short}</div>'
                            f'</div>'
                        )
                else:
                    pre_en = "".join(f"<li>{_esc(x)}</li>" for x in doc.prerequisites_en)
                    pre_bn = "".join(f"<li>{_esc(x)}</li>" for x in doc.prerequisites_bn)
                    st_en = "".join(f"<li>{_esc(x)}</li>" for x in doc.steps_en)
                    st_bn = "".join(f"<li>{_esc(x)}</li>" for x in doc.steps_bn)
                    en_part = (
                        (f"<h4>Prerequisites</h4><ul>{pre_en}</ul>" if pre_en else "")
                        + f"<h4>Step-by-Step Instructions</h4><ol>{st_en}</ol>"
                    )
                    bn_part = (
                        (f"<h4>পূর্বশর্তসমূহ</h4><ul>{pre_bn}</ul>" if pre_bn else "")
                        + f"<h4>ধাপে ধাপে ব্যবহারের নিয়ম</h4><ol>{st_bn}</ol>"
                    )
                    steps_block = _bilingual_block(en_part, bn_part, cfg.language_mode)

            # UI Callout Legend (Always render concise numbered table in Summary too when callouts exist)
            callout_block = ""
            show_callouts = (cfg.include_ui_callout_legend or is_summary) and bool(active_ui)
            if show_callouts:
                rows = []
                for seq_i, el in enumerate(active_ui, 1):
                    num_lbl = disp_nums.get(el.index, seq_i)
                    desc = (
                        _esc(el.description_en) if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
                        _esc(el.description_bn) if cfg.language_mode == LanguageMode.BANGLA_ONLY else
                        f"<div>{_esc(el.description_en)}</div><div class='bn-sub'>{_esc(el.description_bn)}</div>"
                    )
                    rows.append(
                        f"<tr><td><span class='callout-dot'>{num_lbl}</span></td>"
                        f"<td><strong>{_esc(el.label)}</strong><br><small>{_esc(el.element_type)}</small></td>"
                        f"<td>{desc}</td></tr>"
                    )
                table_title = (
                    _lbl('Key UI Functions Reference', 'মূল স্ক্রিন ও ফাংশন পরিচিতি', cfg.language_mode)
                    if is_summary
                    else _lbl('UI Element Callout Reference', 'স্ক্রিন উপাদানের পরিচিতি', cfg.language_mode)
                )
                tbl_cls = "data-table sum-table" if is_summary else "data-table"
                callout_block = f"""
                <div class="sub-block">
                  <h4>{table_title}</h4>
                  <table class="{tbl_cls}">
                    <thead><tr><th style="width:44px">#</th><th style="width:200px">{_lbl('Function / Control', 'উপাদান ও ফাংশন', cfg.language_mode)}</th><th>{_lbl('Description', 'বিস্তারিত বিবরণ', cfg.language_mode)}</th></tr></thead>
                    <tbody>{''.join(rows)}</tbody>
                  </table>
                </div>
                """

            # Form Field Dictionary
            fields_block = ""
            if cfg.include_form_field_dictionary and active_fields and not is_summary:
                frows = []
                for f in active_fields:
                    req_badge = (
                        f'<span class="req-yes">{_lbl("Required", "আবশ্যক", cfg.language_mode)}</span>'
                        if f.required
                        else f'<span class="req-no">{_lbl("Optional", "ঐচ্ছিক", cfg.language_mode)}</span>'
                    )
                    desc = (
                        _esc(f.description_en) if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
                        _esc(f.description_bn) if cfg.language_mode == LanguageMode.BANGLA_ONLY else
                        f"<div>{_esc(f.description_en)}</div><div class='bn-sub'>{_esc(f.description_bn)}</div>"
                    )
                    frows.append(
                        f"<tr><td><strong>{_esc(f.label)}</strong><br><code>{_esc(f.name)}</code></td>"
                        f"<td>{_esc(f.field_type)}</td><td>{req_badge}</td><td>{desc}</td></tr>"
                    )
                fields_block = f"""
                <div class="sub-block">
                  <h4>{_lbl('Form Field Dictionary', 'ফর্ম ফিল্ড নির্দেশিকা', cfg.language_mode)}</h4>
                  <table class="data-table">
                    <thead><tr><th>{_lbl('Field', 'ফিল্ড', cfg.language_mode)}</th><th>{_lbl('Type', 'ধরন', cfg.language_mode)}</th><th>{_lbl('Rule', 'শর্ত', cfg.language_mode)}</th><th>{_lbl('Details', 'বিবরণ', cfg.language_mode)}</th></tr></thead>
                    <tbody>{''.join(frows)}</tbody>
                  </table>
                </div>
                """

            # Action Buttons Guide
            btns_block = ""
            if cfg.include_button_actions and active_buttons and not is_summary:
                brows = []
                for b in active_buttons:
                    desc = (
                        _esc(b.purpose_en) if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
                        _esc(b.purpose_bn) if cfg.language_mode == LanguageMode.BANGLA_ONLY else
                        f"<div>{_esc(b.purpose_en)}</div><div class='bn-sub'>{_esc(b.purpose_bn)}</div>"
                    )
                    brows.append(
                        f"<tr><td><span class='btn-pill {b.variant}'>{_esc(b.label)}</span></td>"
                        f"<td>{_esc(b.variant.title())}</td><td>{desc}</td></tr>"
                    )
                btns_block = f"""
                <div class="sub-block">
                  <h4>{_lbl('Action Buttons & Controls', 'বাটন ও কমান্ডসমূহ', cfg.language_mode)}</h4>
                  <table class="data-table">
                    <thead><tr><th>{_lbl('Button', 'বাটন', cfg.language_mode)}</th><th>{_lbl('Type', 'ধরন', cfg.language_mode)}</th><th>{_lbl('Function', 'কাজ', cfg.language_mode)}</th></tr></thead>
                    <tbody>{''.join(brows)}</tbody>
                  </table>
                </div>
                """

            # Table Guides
            tables_block = ""
            if cfg.include_table_guides and active_tables and not is_summary:
                trows = []
                for t in active_tables:
                    desc = (
                        _esc(t.description_en) if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
                        _esc(t.description_bn) if cfg.language_mode == LanguageMode.BANGLA_ONLY else
                        f"<div>{_esc(t.description_en)}</div><div class='bn-sub'>{_esc(t.description_bn)}</div>"
                    )
                    trows.append(
                        f"<tr><td><strong>{_esc(t.title)}</strong></td>"
                        f"<td>{_esc(', '.join(t.headers[:10]) or '—')}</td>"
                        f"<td>{desc}</td></tr>"
                    )
                tables_block = f"""
                <div class="sub-block">
                  <h4>{_lbl('Data Tables Reference', 'ডেটা টেবিল নির্দেশিকা', cfg.language_mode)}</h4>
                  <table class="data-table">
                    <thead><tr><th>{_lbl('Table', 'টেবিল', cfg.language_mode)}</th><th>{_lbl('Columns', 'কলাম', cfg.language_mode)}</th><th>{_lbl('Usage', 'ব্যবহারবিধি', cfg.language_mode)}</th></tr></thead>
                    <tbody>{''.join(trows)}</tbody>
                  </table>
                </div>
                """

            # Tips & Warnings
            tips_block = ""
            if cfg.include_tips_warnings and not is_summary and (doc.tips_en or doc.warnings_en):
                tips_en_li = "".join(f"<li>{_esc(x)}</li>" for x in doc.tips_en)
                tips_bn_li = "".join(f"<li>{_esc(x)}</li>" for x in doc.tips_bn)
                warn_en_li = "".join(f"<li>{_esc(x)}</li>" for x in doc.warnings_en)
                warn_bn_li = "".join(f"<li>{_esc(x)}</li>" for x in doc.warnings_bn)
                parts_callout = []
                if tips_en_li or tips_bn_li:
                    parts_callout.append(
                        '<div class="callout-box tip">'
                        f'<strong>{_lbl("Best Practices & Tips", "গুরুত্বপূর্ণ পরামর্শ ও টিপস", cfg.language_mode)}</strong>'
                        + _bilingual_block(f"<ul>{tips_en_li}</ul>", f"<ul>{tips_bn_li}</ul>", cfg.language_mode)
                        + "</div>"
                    )
                if warn_en_li or warn_bn_li:
                    parts_callout.append(
                        '<div class="callout-box warn">'
                        f'<strong>{_lbl("Warnings & Cautions", "সতর্কতা", cfg.language_mode)}</strong>'
                        + _bilingual_block(f"<ul>{warn_en_li}</ul>", f"<ul>{warn_bn_li}</ul>", cfg.language_mode)
                        + "</div>"
                    )
                tips_block = "".join(parts_callout)

            tech_meta = (
                f'<div class="tech-meta"><span>URL: <code>{_esc(p.url)}</code></span>'
                f'<span>Depth: {p.depth}</span><span>State: {_esc(p.state_label)}</span></div>'
                if (cfg.include_technical_urls and not is_summary) else ""
            )

            disp_en, disp_bn = title_map.get(p.id, (doc.title_en, doc.title_bn))
            sec_heading = (
                f"{_num_str(sec_num, cfg.language_mode)}. {_esc(disp_en)}" if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
                f"{_num_str(sec_num, cfg.language_mode)}. {_esc(disp_bn)}" if cfg.language_mode == LanguageMode.BANGLA_ONLY else
                f"{sec_num:02d}. {_esc(disp_en)} <span class='title-bn'>/ {_esc(disp_bn)}</span>"
            )

            size_cls = (
                "half-page-shot" if cfg.image_size_mode == ImageSizeMode.HALF_PAGE else
                "three-quarter-shot" if cfg.image_size_mode == ImageSizeMode.THREE_QUARTER else
                "full-page-shot"
            )
            page_break_cls = " one-ui-page" if (cfg.one_ui_per_page and sec_num > 1) else ""
            inline_mod = mod_banner if mod_idx == 0 else ""

            render_steps_below = steps_block
            if cfg.image_size_mode == ImageSizeMode.HALF_PAGE and num_shots == 1:
                if is_summary and steps_block:
                    side_text = f'<div class="half-text-col">{intro_block}{steps_block}</div>'
                    render_steps_below = ""
                else:
                    side_text = f'<div class="half-text-col">{intro_block}</div>'
                pair = f"{shots_html}{side_text}" if cfg.image_first_layout else f"{side_text}{shots_html}"
                body_flow = f'<div class="half-split">{pair}</div>'
            else:
                body_flow = (
                    f"{shots_html}{intro_block}"
                    if cfg.image_first_layout
                    else f"{intro_block}{shots_html}"
                )

            state_pill = (
                f'<span class="state-badge">{_esc(p.state_label)}</span>'
                if p.state_label and p.state_label != "Default View"
                else ""
            )
            chapters_html.append(f"""
            <article class="section-card page-chapter {size_cls}{page_break_cls}" id="sec-{_esc(p.id)}" data-module="{_esc(p.module_group)}" data-title="{_esc(doc.title_en + ' ' + doc.title_bn)}">
              {inline_mod}
              <div class="chapter-header">
                <div>
                  <div class="chapter-badges"><span class="cat-badge">{_esc(p.module_group)} &bull; {_esc(p.category.value)}</span>{state_pill}</div>
                  <h2>{sec_heading}</h2>
                </div>
              </div>
              {tech_meta}
              {body_flow}
              {callout_block}
              {render_steps_below}
              {fields_block}
              {btns_block}
              {tables_block}
              {tips_block}
            </article>
            """)
            sec_num += 1

    # Troubleshooting FAQ
    faq_html = ""
    if cfg.include_troubleshooting_faq and not is_summary:
        en_faq = """
        <ul>
          <li><strong>Cannot log in / Invalid credentials:</strong> Verify Caps Lock is off, confirm your username/email, or contact your system administrator for a password reset.</li>
          <li><strong>Form will not submit:</strong> Check all mandatory (*) fields and ensure dates, emails, or numbers follow required formatting.</li>
          <li><strong>Missing menu or restricted screen:</strong> Your user role may lack permissions for that module; request role access from an administrator.</li>
          <li><strong>Table shows no results:</strong> Clear active search keywords or date/status filters and refresh the view.</li>
        </ul>
        """
        bn_faq = """
        <ul>
          <li><strong>লগইন করতে সমস্যা হলে:</strong> Caps Lock বন্ধ আছে কিনা দেখুন, সঠিক ইউজারনেম ও পাসওয়ার্ড নিশ্চিত করুন অথবা অ্যাডমিনের সাথে যোগাযোগ করে পাসওয়ার্ড রিসেট করুন।</li>
          <li><strong>ফর্ম সাবমিট না হলে:</strong> সকল বাধ্যতামূলক (*) ফিল্ড পূরণ করা হয়েছে কিনা এবং ইমেইল/সংখ্যা/তারিখের ফরম্যাট সঠিক কিনা পরীক্ষা করুন।</li>
          <li><strong>কোনো মেনু বা স্ক্রিন না দেখা গেলে:</strong> আপনার অ্যাকাউন্টের রোল/পারমিশন সীমাবদ্ধ থাকতে পারে; সিস্টেম অ্যাডমিনের কাছে অনুমতি চান।</li>
          <li><strong>টেবিলে কোনো তথ্য না দেখালে:</strong> উপরের সার্চ বক্স বা ফিল্টার পরিষ্কার (Clear) করে পুনরায় চেষ্টা করুন।</li>
        </ul>
        """
        faq_html = f"""
        <section class="section-card">
          <h2>{_lbl('Troubleshooting & FAQ', 'সাধারণ সমস্যা ও সমাধান (FAQ)', cfg.language_mode)}</h2>
          {_bilingual_block(en_faq, bn_faq, cfg.language_mode)}
        </section>
        """

    # Glossary
    glossary_html = ""
    if cfg.include_glossary and not is_summary:
        g_items = [
            ("Dashboard", "ড্যাশবোর্ড", "Central landing screen displaying KPIs and quick links.", "মূল স্ক্রিন যেখানে গুরুত্বপূর্ণ পরিসংখ্যান ও দ্রুত মেনু থাকে।"),
            ("Required Field", "বাধ্যতামূলক ফিল্ড", "An input field that must be completed before saving.", "যে তথ্যটি পূরণ না করলে ফর্ম সংরক্ষণ করা যায় না।"),
            ("Filter", "ফিল্টার", "Control used to narrow table records by criteria.", "নির্দিষ্ট শর্ত অনুযায়ী ডেটা তালিকা ছোট করে দেখার মাধ্যম।"),
            ("Modal Dialog", "পপ-আপ ডায়ালগ", "Overlay dialog box for quick entry or confirmation.", "মূল পাতার উপরে খোলা ছোট ফর্ম বা নিশ্চিতকরণ বক্স।"),
        ]
        if cfg.language_mode == LanguageMode.ENGLISH_ONLY:
            g_rows = "".join(f"<tr><td><strong>{_esc(t_en)}</strong></td><td>{_esc(e)}</td></tr>" for t_en, _, e, _ in g_items)
            g_head = "<tr><th>Term</th><th>Definition</th></tr>"
        elif cfg.language_mode == LanguageMode.BANGLA_ONLY:
            g_rows = "".join(f"<tr><td><strong>{_esc(t_bn)}</strong></td><td class='bn-font'>{_esc(b)}</td></tr>" for _, t_bn, _, b in g_items)
            g_head = "<tr><th>পরিভাষা</th><th>অর্থ ও ব্যাখ্যা</th></tr>"
        else:
            g_rows = "".join(
                f"<tr><td><strong>{_esc(t_en)} / {_esc(t_bn)}</strong></td><td>{_esc(e)}</td><td class='bn-font'>{_esc(b)}</td></tr>"
                for t_en, t_bn, e, b in g_items
            )
            g_head = "<tr><th>Term / পরিভাষা</th><th>English Meaning</th><th>বাংলা অর্থ</th></tr>"
        glossary_html = f"""
        <section class="section-card">
          <h2>{_lbl('Glossary of Terms', 'পরিভাষা কোষ', cfg.language_mode)}</h2>
          <table class="data-table">
            <thead>{g_head}</thead>
            <tbody>{g_rows}</tbody>
          </table>
        </section>
        """

    watermark_css = (
        f'.watermark {{ position: fixed; top: 45%; left: 50%; transform: translate(-50%, -50%) rotate(-32deg); '
        f'font-size: 64px; font-weight: 800; color: rgba(100,116,139,0.08); pointer-events: none; z-index: 9999; white-space: nowrap; }}'
        if cfg.watermark_text else ""
    )
    watermark_div = f'<div class="watermark">{_esc(cfg.watermark_text)}</div>' if cfg.watermark_text else ""

    interactive_toolbar = "" if for_pdf else """
    <div class="viewer-toolbar no-print">
      <div class="tb-left">
        <strong>ManualForge Viewer</strong>
        <input id="manualSearch" type="search" placeholder="Filter manual sections / ম্যানুয়াল খুঁজুন..." oninput="filterManual()"/>
      </div>
      <div class="tb-right">
        <button onclick="setLangFilter('all')" class="tb-btn active" id="btnAll">All / উভয়</button>
        <button onclick="setLangFilter('en')" class="tb-btn" id="btnEn">English</button>
        <button onclick="setLangFilter('bn')" class="tb-btn" id="btnBn">বাংলা</button>
        <button onclick="window.print()" class="tb-btn primary">Print / Save PDF</button>
      </div>
    </div>
    <script>
      function filterManual() {
        const q = document.getElementById('manualSearch').value.toLowerCase();
        document.querySelectorAll('.page-chapter').forEach(el => {
          const txt = (el.dataset.title + ' ' + el.innerText).toLowerCase();
          el.style.display = txt.includes(q) ? '' : 'none';
        });
      }
      function setLangFilter(mode) {
        document.querySelectorAll('.tb-btn').forEach(b => b.classList.remove('active'));
        if (mode === 'all') document.getElementById('btnAll').classList.add('active');
        if (mode === 'en') document.getElementById('btnEn').classList.add('active');
        if (mode === 'bn') document.getElementById('btnBn').classList.add('active');
        document.querySelectorAll('.lang-en').forEach(e => e.style.display = (mode === 'bn') ? 'none' : '');
        document.querySelectorAll('.lang-bn').forEach(e => e.style.display = (mode === 'en') ? 'none' : '');
      }
    </script>
    """

    font_links = "" if for_pdf else (
        '<link rel="preconnect" href="https://fonts.googleapis.com"/>\n'
        '<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&family=Noto+Sans+Bengali:wght@400;500;600;700&display=swap" rel="stylesheet"/>'
    )

    head_html = f"""<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1.0"/>
<title>{_esc(cfg.software_name)} — User Manual</title>
{font_links}
<style>
  :root {{
    --primary: {primary};
    --soft: {soft};
    --border: {border};
    --dark: {dark};
  }}
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0;
    font-family: {font_stack};
    color: {text_color};
    background: {'#ffffff' if for_pdf else '#f1f5f9'};
    line-height: 1.5;
    font-size: {base_px}px;
  }}
  .bn-font, .lang-bn, .bn-sub {{
    font-family: 'Noto Sans Bengali', 'Nirmala UI', 'Vrinda', {font_stack};
    line-height: 1.55;
  }}
  .manual-container {{
    max-width: {'100%' if for_pdf else '1080px'};
    margin: {'0 auto' if for_pdf else '24px auto 60px'};
    padding: {'0 4px' if for_pdf else '0 20px'};
  }}
  .viewer-toolbar {{
    position: sticky; top: 0; z-index: 100;
    background: #0f172a; color: #fff;
    padding: 10px 22px; display: flex; flex-wrap: wrap; gap: 12px;
    justify-content: space-between; align-items: center;
    box-shadow: 0 2px 10px rgba(0,0,0,.15);
  }}
  .tb-left, .tb-right {{ display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }}
  #manualSearch {{
    padding: 6px 12px; border-radius: 6px; border: 1px solid #334155;
    background: #1e293b; color: #fff; min-width: 240px;
  }}
  .tb-btn {{
    padding: 6px 12px; border-radius: 6px; border: 1px solid #475569;
    background: #1e293b; color: #e2e8f0; cursor: pointer; font-weight: 600; font-size: 12px;
  }}
  .tb-btn.active {{ background: var(--primary); border-color: var(--primary); color: #fff; }}
  .tb-btn.primary {{ background: #10b981; border-color: #10b981; color: #06281e; }}

  {cover_css}
  {toc_css}

  .section-card {{
    background: #fff; border: 1px solid #e2e8f0; border-radius: 10px;
    padding: 14px 18px; margin-bottom: 12px;
    box-shadow: {'none' if for_pdf else '0 2px 8px rgba(15,23,42,.04)'};
    break-inside: auto;
  }}
  .page-chapter {{ page-break-inside: auto; break-inside: auto; }}
  .module-divider {{ margin: 0 0 8px; text-align: left; break-after: avoid; page-break-after: avoid; }}
  h2 {{
    margin: 0 0 8px; font-size: {h2_px}px; color: var(--dark);
    border-bottom: 2px solid var(--soft); padding-bottom: 6px;
  }}
  .title-bn {{ font-weight: 600; color: var(--primary); font-size: 16px; }}
  h4 {{ margin: 8px 0 4px; font-size: 13px; color: var(--dark); }}

  .module-divider span {{
    background: var(--primary); color: #fff; padding: 4px 14px;
    border-radius: 999px; font-weight: 700; font-size: 12px;
  }}
  .chapter-header {{
    border-left: 4px solid var(--primary); padding-left: 10px; margin-bottom: 8px;
    break-after: avoid; page-break-after: avoid;
  }}
  .chapter-header h2 {{
    margin: 2px 0 0; font-size: 18px; color: var(--dark); letter-spacing: -0.01em; border-bottom: none; padding-bottom: 0;
  }}
  .chapter-badges {{
    display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 2px;
  }}
  .cat-badge {{
    display: inline-block; background: var(--soft); color: var(--primary);
    border: 1px solid var(--border); padding: 1px 8px; border-radius: 999px;
    font-size: 10.5px; font-weight: 700;
  }}
  .state-badge {{
    display: inline-block; background: #fef3c7; color: #92400e;
    border: 1px solid #fcd34d; padding: 1px 8px; border-radius: 999px;
    font-size: 10.5px; font-weight: 700;
  }}
  .tech-meta {{
    display: flex; flex-wrap: wrap; gap: 12px; font-size: 11.5px; color: #475569;
    background: #f8fafc; padding: 5px 10px; border-radius: 6px; margin-bottom: 8px;
  }}
  .bi-block.side-by-side {{
    display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin: 8px 0;
  }}
  .bi-block.side-by-side > div {{
    background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px 11px;
  }}
  .bi-block.side-by-side p, .bi-block.seq p {{ margin: 0 0 4px; }}
  .bi-block.side-by-side p:last-child, .bi-block.seq p:last-child {{ margin-bottom: 0; }}
  .bi-block.side-by-side ol, .bi-block.side-by-side ul {{ margin: 4px 0 0; padding-left: 18px; }}
  .bi-block.seq > div {{
    background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 8px 11px; margin-bottom: 8px;
  }}
  .lang-pill {{
    display: inline-block; font-size: 9.5px; font-weight: 800; text-transform: uppercase;
    padding: 1px 6px; border-radius: 4px; margin-bottom: 4px; margin-right: 6px;
  }}
  .lang-pill.en {{ background: #dbeafe; color: #1e40af; }}
  .lang-pill.bn {{ background: #dcfce7; color: #166534; }}

  .shots-stack {{
    display: flex; flex-direction: column; gap: 10px; margin: 8px 0;
  }}
  .shots-stack.two-up {{
    display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; align-items: start;
  }}
  .half-split {{
    display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 14px; align-items: start; margin: 8px 0;
  }}
  .half-split .shots-stack {{
    margin: 0;
  }}
  .half-text-col > *:first-child {{
    margin-top: 0;
  }}
  .shot-box {{
    margin: 0 auto; width: 100%; border: 1px solid #cbd5e1; border-radius: 10px; overflow: hidden;
    background: #ffffff; box-shadow: 0 3px 10px rgba(15,23,42,.05);
    break-inside: avoid !important; page-break-inside: avoid !important;
  }}
  .shot-stage {{
    background: #f1f5f9; padding: {'4px' if for_pdf else '6px'}; display: flex; justify-content: center; align-items: center;
  }}
  .shot-stage img {{
    width: auto; max-width: 100%; height: auto;
    max-height: {('134mm' if cfg.page_size == 'Letter' else '148mm') if for_pdf else 'none'};
    object-fit: contain; display: block; border-radius: 6px;
    image-rendering: high-quality;
  }}
  .full-page-shot .shot-box {{
    width: 100%; max-width: 100%; margin: 0;
  }}
  .full-page-shot .shot-stage img {{
    width: {'auto' if for_pdf else '100%'};
    max-width: 100%;
    height: auto;
    max-height: {(('86mm' if cfg.page_size == 'Letter' else '92mm') if is_summary else ('134mm' if cfg.page_size == 'Letter' else '148mm')) if for_pdf else 'none'};
  }}
  .three-quarter-shot .shot-box {{
    width: 75%; max-width: 75%; margin: 0 auto;
  }}
  .three-quarter-shot .shot-stage img {{
    width: {'auto' if for_pdf else '100%'};
    max-width: 100%;
    height: auto;
    max-height: {(('84mm' if cfg.page_size == 'Letter' else '90mm') if is_summary else ('124mm' if cfg.page_size == 'Letter' else '136mm')) if for_pdf else 'none'};
  }}
  .half-page-shot .shot-box {{
    width: 100%; max-width: 100%; margin: 0;
  }}
  .half-page-shot .shot-stage img {{
    width: {'auto' if for_pdf else '100%'};
    max-width: 100%;
    height: auto;
    max-height: {(('78mm' if cfg.page_size == 'Letter' else '84mm') if is_summary else ('104mm' if cfg.page_size == 'Letter' else '114mm')) if for_pdf else '620px'};
  }}
  @media (max-width: 720px) {{
    .half-split, .shots-stack.two-up {{ grid-template-columns: 1fr; }}
  }}
  .one-ui-page {{
    page-break-before: {'always' if for_pdf else 'auto'};
    break-before: {'page' if for_pdf else 'auto'};
  }}
  @media print {{
    .one-ui-page {{ page-break-before: always; break-before: page; }}
  }}
  .shot-box figcaption {{
    padding: 6px 10px; font-size: 11.5px; color: #334155; font-weight: 600;
    border-top: 1px solid #e2e8f0; background: #f8fafc;
  }}

  .sub-block {{ margin-top: 8px; }}
  .sub-block h4 {{ margin: 0 0 4px; font-size: 12.5px; color: var(--dark); }}
  .sum-steps-line {{
    margin-top: 6px; padding: 5px 9px; border-radius: 6px; background: #f8fafc;
    border-left: 3px solid var(--primary); font-size: 11.5px; line-height: 1.35;
  }}
  .data-table {{ width: 100%; border-collapse: collapse; margin-top: 4px; font-size: {tbl_px}px; line-height: 1.36; border-radius: 6px; overflow: hidden; }}
  .data-table.sum-table {{ font-size: 11px; line-height: 1.28; }}
  .data-table.sum-table th, .data-table.sum-table td {{ padding: 3px 6px; }}
  .data-table th {{
    background: var(--soft); color: var(--dark); text-align: left;
    padding: 6px 8px; border: 1px solid #cbd5e1; font-weight: 700; font-size: 12px;
  }}
  .data-table td {{
    padding: 5px 8px; border: 1px solid #e2e8f0; vertical-align: top;
  }}
  .data-table td p {{ margin: 0; }}
  .data-table tbody tr:nth-child(even) {{
    background: #f8fafc;
  }}
  .bn-sub {{ color: #0f766e; margin-top: 2px; font-size: 11.5px; line-height: 1.42; }}
  .callout-dot {{
    display: inline-flex; align-items: center; justify-content: center;
    width: 22px; height: 22px; border-radius: 50%; background: var(--primary);
    color: #fff; font-weight: 700; font-size: 11.5px;
  }}
  .req-yes {{ color: #b91c1c; font-weight: 700; font-size: 11px; }}
  .req-no {{ color: #475569; font-size: 11px; }}
  .btn-pill {{
    display: inline-block; padding: 2px 8px; border-radius: 5px; font-weight: 600; font-size: 11.5px;
    background: #e2e8f0; color: #0f172a;
  }}
  .btn-pill.primary {{ background: var(--primary); color: #fff; }}
  .btn-pill.danger {{ background: #fee2e2; color: #991b1b; }}

  .nav-chips {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }}
  .nav-chip {{ background: var(--soft); border: 1px solid var(--border); color: var(--dark); padding: 3px 9px; border-radius: 999px; font-size: 11.5px; font-weight: 600; }}

  .callout-box {{
    margin-top: 10px; padding: 9px 12px; border-radius: 8px; border-left: 4px solid;
  }}
  .callout-box.tip {{ background: #ecfdf5; border-color: #10b981; }}
  .callout-box.warn {{ background: #fffbeb; border-color: #f59e0b; }}
  .callout-box ul {{ margin: 4px 0 0; padding-left: 18px; }}

  {watermark_css}

  @media print {{
    .no-print {{ display: none !important; }}
    body {{ background: #fff; }}
    .manual-container {{ margin: 0; padding: 0; max-width: 100%; }}
    .section-card {{ box-shadow: none; border-color: #cbd5e1; padding: 11px 14px; margin-bottom: 10px; }}
    .chapter-header {{ break-after: avoid; page-break-after: avoid; }}
    .shot-box {{ break-inside: avoid !important; page-break-inside: avoid !important; }}
    .half-split {{ display: grid !important; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) !important; gap: 12px !important; }}
    .shots-stack.two-up {{ display: grid !important; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) !important; gap: 10px !important; }}
    .full-page-shot .shot-stage img {{ max-height: {(('86mm' if cfg.page_size == 'Letter' else '92mm') if is_summary else ('134mm' if cfg.page_size == 'Letter' else '148mm'))} !important; width: auto !important; max-width: 100% !important; }}
    .three-quarter-shot .shot-box {{ width: 75% !important; max-width: 75% !important; margin: 0 auto !important; }}
    .three-quarter-shot .shot-stage img {{ max-height: {(('84mm' if cfg.page_size == 'Letter' else '90mm') if is_summary else ('124mm' if cfg.page_size == 'Letter' else '136mm'))} !important; width: auto !important; max-width: 100% !important; }}
    .half-page-shot .shot-stage img {{ max-height: {(('78mm' if cfg.page_size == 'Letter' else '84mm') if is_summary else ('104mm' if cfg.page_size == 'Letter' else '114mm'))} !important; width: auto !important; max-width: 100% !important; }}
    .data-table th, .data-table td {{ padding: 4px 7px !important; }}
  }}
</style>
</head>"""

    body_inner = "".join([
        overview_html,
        nav_html,
        login_html,
        "".join(chapters_html),
        faq_html,
        glossary_html,
    ])
    return {
        "head_html": head_html,
        "watermark_div": watermark_div,
        "interactive_toolbar": interactive_toolbar,
        "cover_html": cover_html,
        "toc_html": toc_html,
        "body_inner": body_inner,
        "toc_targets": toc_targets,
    }


def build_manual_html(
    project: ProjectData,
    project_dir: Path,
    for_pdf: bool = False,
    image_src_mode: Optional[str] = None,
) -> str:
    """Render a complete, print-ready & interactive bilingual HTML user manual."""
    parts = _build_manual_sections(project, project_dir, for_pdf=for_pdf, image_src_mode=image_src_mode)
    return f"""<!DOCTYPE html>
<html lang="en">
{parts['head_html']}
<body>
  {parts['watermark_div']}
  {parts['interactive_toolbar']}
  <main class="manual-container">
    {parts['cover_html']}
    {parts['toc_html']}
    {parts['body_inner']}
  </main>
</body>
</html>
"""


async def export_manual_pdf(project: ProjectData, project_dir: Path, out_path: Path) -> Path:
    cfg = project.manual_config
    parts = _build_manual_sections(project, project_dir, for_pdf=True, image_src_mode="file")
    front_inner = f"{parts['cover_html']}{parts['toc_html']}"
    front_doc_html = (
        f"<!DOCTYPE html><html lang='en'>{parts['head_html']}"
        f"<body><main class='manual-container'>{front_inner}</main></body></html>"
        if front_inner.strip() else ""
    )
    body_doc_html = (
        f"<!DOCTYPE html><html lang='en'>{parts['head_html']}"
        f"<body>{parts['watermark_div']}<main class='manual-container'>{parts['body_inner']}</main></body></html>"
    )

    title_hdr = (
        f"{cfg.software_name_bn} ({cfg.version})"
        if cfg.language_mode == LanguageMode.BANGLA_ONLY
        else f"{cfg.software_name} ({cfg.version})"
    )
    right_hdr = html.unescape(_lbl("User Manual", "ব্যবহারকারী নির্দেশিকা", cfg.language_mode))
    footer_left = f"{cfg.organization} • {cfg.author}"
    page_lbl = html.unescape(_lbl("Page", "পৃষ্ঠা", cfg.language_mode))
    return await render_split_manual_to_pdf(
        front_html=front_doc_html,
        body_html=body_doc_html,
        pdf_path=out_path,
        toc_targets=parts["toc_targets"],
        page_size=cfg.page_size,
        header_left=title_hdr,
        header_right=right_hdr,
        footer_left=footer_left,
        page_label=page_lbl,
        use_bn_digits=cfg.language_mode == LanguageMode.BANGLA_ONLY,
    )


def export_manual_html(project: ProjectData, project_dir: Path, out_path: Path) -> Path:
    html_str = build_manual_html(project, project_dir, for_pdf=False)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_str, encoding="utf-8")
    return out_path


def _append_docx_field(paragraph, field_name: str, default_text: str = "") -> None:
    """Append a native Word XML field (e.g. PAGE, NUMPAGES, PAGEREF) with optional fallback display text."""
    run = paragraph.add_run()
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(100, 116, 139)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_name} "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    if default_text:
        t_el = OxmlElement("w:t")
        t_el.text = default_text
        run._r.append(t_el)
    run._r.append(fld_end)


def _set_cell_shading(cell, fill_hex: str) -> None:
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex.lstrip("#").upper())
    cell._tc.get_or_add_tcPr().append(shd)


def _set_docx_section_dims(sec, cfg: ManualFilterConfig) -> Tuple[float, float]:
    if cfg.page_size == "A4":
        sec.page_width = Inches(8.27)
        sec.page_height = Inches(11.69)
        usable_w, full_max_h = 6.97, 6.2
    else:
        sec.page_width = Inches(8.5)
        sec.page_height = Inches(11.0)
        usable_w, full_max_h = 7.2, 5.7
    sec.top_margin = Inches(0.65)
    sec.bottom_margin = Inches(0.65)
    sec.left_margin = Inches(0.65)
    sec.right_margin = Inches(0.65)
    return usable_w, full_max_h


def _configure_docx_header_footer(sec, cfg: ManualFilterConfig, hdr_title: str) -> None:
    hdr_p = sec.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if not hdr_p.text:
        hdr_run = hdr_p.add_run(f"{hdr_title}  |  {cfg.organization}")
        hdr_run.font.size = Pt(9)
        hdr_run.font.color.rgb = RGBColor(100, 116, 139)

    ftr_p = sec.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    if not ftr_p.runs:
        ftr_left = ftr_p.add_run(
            f"{cfg.organization} — {html.unescape(_lbl('User Manual', 'ব্যবহারকারী ম্যানুয়াল', cfg.language_mode))}     |     "
            f"{html.unescape(_lbl('Page', 'পৃষ্ঠা', cfg.language_mode))} "
        )
        ftr_left.font.size = Pt(9)
        ftr_left.font.color.rgb = RGBColor(100, 116, 139)
        _append_docx_field(ftr_p, "PAGE")
        ftr_mid = ftr_p.add_run(" / ")
        ftr_mid.font.size = Pt(9)
        ftr_mid.font.color.rgb = RGBColor(100, 116, 139)
        _append_docx_field(ftr_p, "NUMPAGES")


def _compact_docx_table(tbl) -> None:
    """Apply tight cell padding and compact paragraph spacing so description tables have no unnecessary gaps."""
    tbl_pr = tbl._tbl.tblPr
    tbl_mar = OxmlElement("w:tblCellMar")
    for side, val in (("top", "36"), ("bottom", "36"), ("left", "90"), ("right", "90")):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), val)
        node.set(qn("w:type"), "dxa")
        tbl_mar.append(node)
    tbl_pr.append(tbl_mar)
    for row in tbl.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                p.paragraph_format.space_before = Pt(0)
                p.paragraph_format.space_after = Pt(1)
                p.paragraph_format.line_spacing = 1.08


def _add_docx_bookmark(paragraph, bm_id: int, bm_name: str) -> None:
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bm_id))
    start.set(qn("w:name"), bm_name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bm_id))
    paragraph._p.insert(0, start)
    paragraph._p.append(end)


def _append_docx_auto_toc_sdt(
    doc: Document,
    toc_heading_text: str,
    toc_subtitle: str,
    toc_entries: List[Tuple[str, str, str]],
    usable_w_in: float,
    toc_spec: Dict[str, str],
    cov_rgb: RGBColor,
) -> None:
    """Create a genuine Microsoft Word Automatic Table of Contents (<w:sdt> + TOC \\o '1-2' \\h \\z \\u).

    Pre-populates clickable dot-leader TOC 1 entries with live PAGEREF page numbers for instant display,
    while allowing MS Word's native 'Update Table' / F9 to regenerate automatically if pages are edited or deleted.
    """
    sdt = OxmlElement("w:sdt")
    sdt_pr = OxmlElement("w:sdtPr")
    doc_part_obj = OxmlElement("w:docPartObj")
    gallery = OxmlElement("w:docPartGallery")
    gallery.set(qn("w:val"), "Table of Contents")
    unique = OxmlElement("w:docPartUnique")
    doc_part_obj.append(gallery)
    doc_part_obj.append(unique)
    sdt_pr.append(doc_part_obj)
    sdt.append(sdt_pr)

    sdt_content = OxmlElement("w:sdtContent")
    sdt.append(sdt_content)

    # 1. TOC Title & Subtitle (avoid Heading 1 so Word TOC does not include itself recursively)
    p_hdr = doc.add_paragraph()
    p_hdr.paragraph_format.space_before = Pt(2)
    p_hdr.paragraph_format.space_after = Pt(2)
    r_hdr = p_hdr.add_run(toc_heading_text)
    r_hdr.bold = True
    r_hdr.font.size = Pt(18)
    r_hdr.font.color.rgb = cov_rgb

    p_sub = doc.add_paragraph()
    p_sub.paragraph_format.space_before = Pt(0)
    p_sub.paragraph_format.space_after = Pt(8)
    r_sub = p_sub.add_run(f"{toc_subtitle}  •  Automatic Word Table of Contents (F9 / Update Table)")
    r_sub.font.size = Pt(8.5)
    r_sub.font.color.rgb = RGBColor(100, 116, 139)

    sdt_content.append(p_hdr._p)
    sdt_content.append(p_sub._p)

    # 2. Field Begin + instrText (TOC \o "1-2" \h \z \u) + Separate + pre-populated dot-leader entries
    tab_pos_dxa = str(int(usable_w_in * 1440))
    primary_rgb = _hex_to_rgb(toc_spec.get("primary", "#1d4ed8"))

    for idx_e, (lbl_txt, bm_name, est_pg_str) in enumerate(toc_entries):
        p_item = doc.add_paragraph()
        try:
            p_item.style = "TOC 1"
        except Exception:
            pass
        p_item.paragraph_format.space_before = Pt(1.5)
        p_item.paragraph_format.space_after = Pt(2.5)
        p_item.paragraph_format.line_spacing = 1.15
        pPr = p_item._p.get_or_add_pPr()
        tabs = OxmlElement("w:tabs")
        tab = OxmlElement("w:tab")
        tab.set(qn("w:val"), "right")
        tab.set(qn("w:leader"), "dot")
        tab.set(qn("w:pos"), tab_pos_dxa)
        tabs.append(tab)
        pPr.append(tabs)

        if idx_e == 0:
            r_begin = p_item.add_run()
            fb = OxmlElement("w:fldChar")
            fb.set(qn("w:fldCharType"), "begin")
            fb.set(qn("w:dirty"), "true")
            instr = OxmlElement("w:instrText")
            instr.set(qn("xml:space"), "preserve")
            instr.text = ' TOC \\o "1-2" \\h \\z \\u '
            fs = OxmlElement("w:fldChar")
            fs.set(qn("w:fldCharType"), "separate")
            r_begin._r.append(fb)
            r_begin._r.append(instr)
            r_begin._r.append(fs)

        # Hyperlink wrapper pointing to chapter bookmark
        hl = OxmlElement("w:hyperlink")
        hl.set(qn("w:anchor"), bm_name)
        hl.set(qn("w:history"), "1")

        r_txt_el = OxmlElement("w:r")
        rPr_t = OxmlElement("w:rPr")
        r_color = OxmlElement("w:color")
        r_color.set(qn("w:val"), "1E293B")
        r_sz = OxmlElement("w:sz")
        r_sz.set(qn("w:val"), "20")
        rPr_t.append(r_color)
        rPr_t.append(r_sz)
        t_node = OxmlElement("w:t")
        t_node.set(qn("xml:space"), "preserve")
        t_node.text = lbl_txt
        r_txt_el.append(rPr_t)
        r_txt_el.append(t_node)
        hl.append(r_txt_el)

        r_tab_el = OxmlElement("w:r")
        r_tab_el.append(OxmlElement("w:tab"))
        hl.append(r_tab_el)

        # Live PAGEREF inside hyperlink
        for part_el in ("begin", "instr", "sep", "val", "end"):
            r_p = OxmlElement("w:r")
            rPr_p = OxmlElement("w:rPr")
            p_clr = OxmlElement("w:color")
            p_clr.set(qn("w:val"), "%02X%02X%02X" % (primary_rgb[0], primary_rgb[1], primary_rgb[2]))
            p_b = OxmlElement("w:b")
            p_sz = OxmlElement("w:sz")
            p_sz.set(qn("w:val"), "20")
            rPr_p.append(p_clr)
            rPr_p.append(p_b)
            rPr_p.append(p_sz)
            r_p.append(rPr_p)
            if part_el == "begin":
                fc = OxmlElement("w:fldChar")
                fc.set(qn("w:fldCharType"), "begin")
                r_p.append(fc)
            elif part_el == "instr":
                it = OxmlElement("w:instrText")
                it.set(qn("xml:space"), "preserve")
                it.text = f" PAGEREF {bm_name} \\h "
                r_p.append(it)
            elif part_el == "sep":
                fc = OxmlElement("w:fldChar")
                fc.set(qn("w:fldCharType"), "separate")
                r_p.append(fc)
            elif part_el == "val":
                tn = OxmlElement("w:t")
                tn.text = est_pg_str
                r_p.append(tn)
            else:
                fc = OxmlElement("w:fldChar")
                fc.set(qn("w:fldCharType"), "end")
                r_p.append(fc)
            hl.append(r_p)

        p_item._p.append(hl)
        sdt_content.append(p_item._p)

    # 3. Closing fldChar inside a trailing compact paragraph in sdtContent
    p_end = doc.add_paragraph()
    p_end.paragraph_format.space_before = Pt(0)
    p_end.paragraph_format.space_after = Pt(0)
    r_end = p_end.add_run()
    f_end = OxmlElement("w:fldChar")
    f_end.set(qn("w:fldCharType"), "end")
    r_end._r.append(f_end)
    sdt_content.append(p_end._p)

    # Place complete <w:sdt> cleanly in document body before section properties
    anchor = doc.add_paragraph()
    anchor._p.addprevious(sdt)
    anchor._p.getparent().remove(anchor._p)


def export_manual_docx(project: ProjectData, project_dir: Path, out_path: Path) -> Path:
    """Export a clean, structured Microsoft Word (.docx) manual with MS-Word-style Covers, separate TOC, and page-numbered Main Contents."""
    cfg = project.manual_config
    pages = filter_pages_for_manual(project, project_dir=project_dir)
    title_map = _disambiguate_page_titles(pages, cfg)
    is_summary = cfg.detail_level == ManualDetailLevel.SUMMARY
    two_shots = cfg.screenshot_mode == ScreenshotMode.BOTH and not is_summary
    img_max_w = _choose_export_image_max_width(len(pages), is_summary, two_shots)
    _prewarm_export_cache(pages, project_dir, cfg, img_max_w)

    doc = Document()
    # Prompt Word to update TOC/PAGEREF fields automatically when opened
    upd_el = OxmlElement("w:updateFields")
    upd_el.set(qn("w:val"), "true")
    doc.settings.element.append(upd_el)

    cov_spec = get_cover_design(getattr(cfg, "cover_template", "cover_01"))
    cov_rgb = _hex_to_rgb(cfg.accent_color or cov_spec["primary"])
    head_rgb = _hex_to_rgb(getattr(cfg, "heading_color", "") or cov_spec["dark"], default=(15, 23, 42))
    body_rgb = _hex_to_rgb(getattr(cfg, "text_color", "") or "#1e293b", default=(30, 41, 59))
    base_pt = int(getattr(cfg, "font_size_pt", 10) or 10)
    latin_font = getattr(cfg, "font_family", "Inter") or "Inter"
    if latin_font == "Inter":
        latin_font = "Calibri"

    section0 = doc.sections[0]
    usable_w_in, full_max_h_in = _set_docx_section_dims(section0, cfg)
    section0.different_first_page_header_footer = bool(cfg.include_cover_page)

    hdr_title = (
        f"{nfc(cfg.software_name_bn)} ({cfg.version})"
        if cfg.language_mode == LanguageMode.BANGLA_ONLY
        else f"{cfg.software_name} ({cfg.version})"
    )
    _configure_docx_header_footer(section0, cfg, hdr_title)

    # Base font supporting chosen Latin UI font + Bangla Unicode complex script (cs)
    normal_style = doc.styles["Normal"]
    normal_style.font.name = latin_font
    normal_style.font.size = Pt(base_pt)
    normal_style.font.color.rgb = body_rgb
    normal_style.paragraph_format.space_before = Pt(0)
    normal_style.paragraph_format.space_after = Pt(4)
    normal_style.paragraph_format.line_spacing = 1.15
    rpr = normal_style.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is not None:
        rfonts.set(qn("w:ascii"), latin_font)
        rfonts.set(qn("w:hAnsi"), latin_font)
        rfonts.set(qn("w:cs"), "Nirmala UI")

    for h_lvl in ("Heading 1", "Heading 2"):
        if h_lvl in doc.styles:
            hs = doc.styles[h_lvl]
            hs.font.color.rgb = head_rgb if h_lvl == "Heading 1" else cov_rgb
            hs.font.size = Pt(base_pt + (6 if h_lvl == "Heading 1" else 2))

    # Section 1: Genuinely Varied MS-Word-Style Cover Pages (no page number)
    if cfg.include_cover_page:
        arch = cov_spec["archetype"]
        badge_lbl = html.unescape(
            _lbl(f"SUMMARY USER MANUAL • {cfg.version}", f"সংক্ষিপ্ত ব্যবহারকারী ম্যানুয়াল • {cfg.version}", cfg.language_mode)
            if is_summary
            else _lbl(f"OFFICIAL USER MANUAL • {cfg.version}", f"অফিসিয়াল ব্যবহারকারী ম্যানুয়াল • {cfg.version}", cfg.language_mode)
        )
        meta_txt = (
            f"{html.unescape(_lbl('Organization', 'প্রতিষ্ঠান', cfg.language_mode))}: {cfg.organization}\n"
            f"{html.unescape(_lbl('Prepared By', 'প্রস্তুতকারক', cfg.language_mode))}: {cfg.author}\n"
            f"URL: {project.crawl_config.target_url}\n"
            f"{html.unescape(_lbl('Documented Screens', 'মোট স্ক্রিন', cfg.language_mode))}: "
            f"{to_bn_digits(len(pages)) if cfg.language_mode == LanguageMode.BANGLA_ONLY else len(pages)}"
        )

        def _style_cell_box(cell, fill_hex: Optional[str], border_hex: str, sides: Tuple[str, ...], sz: str = "24", val: str = "single", pad_dxa: Tuple[int, int, int, int] = (480, 480, 360, 360)):
            if fill_hex:
                _set_cell_shading(cell, fill_hex)
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_borders = OxmlElement("w:tcBorders")
            for edge in ("top", "left", "bottom", "right"):
                b_el = OxmlElement(f"w:{edge}")
                if edge in sides:
                    b_el.set(qn("w:val"), val)
                    b_el.set(qn("w:sz"), sz)
                    b_el.set(qn("w:color"), border_hex.lstrip("#").upper())
                else:
                    b_el.set(qn("w:val"), "none")
                tc_borders.append(b_el)
            tc_pr.append(tc_borders)
            tc_mar = OxmlElement("w:tcMar")
            for s_side, s_val in zip(("top", "bottom", "left", "right"), pad_dxa):
                m_el = OxmlElement(f"w:{s_side}")
                m_el.set(qn("w:w"), str(s_val))
                m_el.set(qn("w:type"), "dxa")
                tc_mar.append(m_el)
            tc_pr.append(tc_mar)

        def _populate_titles(par, t_rgb: RGBColor, b_rgb: RGBColor, badge_rgb: RGBColor, align=WD_ALIGN_PARAGRAPH.LEFT):
            par.alignment = align
            rb = par.add_run(f"{badge_lbl}  |  {cov_spec['name']}\n\n")
            rb.bold = True
            rb.font.size = Pt(9.5)
            rb.font.color.rgb = badge_rgb
            if cfg.language_mode != LanguageMode.BANGLA_ONLY:
                re_run = par.add_run(f"{cfg.software_name}\n")
                re_run.bold = True
                re_run.font.size = Pt(28)
                re_run.font.color.rgb = t_rgb
            if cfg.language_mode != LanguageMode.ENGLISH_ONLY:
                rb_run = par.add_run(f"{nfc(cfg.software_name_bn)}\n")
                rb_run.bold = True
                rb_run.font.size = Pt(21)
                rb_run.font.color.rgb = b_rgb

        if arch == "split_band":
            # Integral Vertical Spine: dark left column + light wide right title canvas
            cov_tbl = doc.add_table(rows=1, cols=2)
            cov_tbl.autofit = False
            w_left = round(usable_w_in * 0.32, 2)
            w_right = round(usable_w_in - w_left, 2)
            c_left, c_right = cov_tbl.rows[0].cells[0], cov_tbl.rows[0].cells[1]
            cov_tbl.columns[0].width, cov_tbl.columns[1].width = Inches(w_left), Inches(w_right)
            c_left.width, c_right.width = Inches(w_left), Inches(w_right)
            _style_cell_box(c_left, cov_spec["dark"], cov_spec["accent"], ("right",), sz="36", pad_dxa=(720, 720, 260, 260))
            _style_cell_box(c_right, "#ffffff", cov_spec["primary"], ("top", "bottom"), sz="12", pad_dxa=(720, 720, 360, 260))
            pl = c_left.paragraphs[0]
            rl1 = pl.add_run(f"{badge_lbl}\n\n")
            rl1.bold = True
            rl1.font.size = Pt(9.5)
            rl1.font.color.rgb = _hex_to_rgb(cov_spec["accent"])
            rl2 = pl.add_run(meta_txt)
            rl2.font.size = Pt(9.5)
            rl2.font.color.rgb = RGBColor(248, 250, 252)
            _populate_titles(c_right.paragraphs[0], _hex_to_rgb(cov_spec["dark"]), cov_rgb, cov_rgb)
        elif arch in ("top_banner", "diagonal_ribbon"):
            # Banded Header Block: Solid colored top block with white titles + lower soft metadata panel
            cov_tbl = doc.add_table(rows=2, cols=1)
            cov_tbl.autofit = False
            c_top, c_bot = cov_tbl.rows[0].cells[0], cov_tbl.rows[1].cells[0]
            cov_tbl.columns[0].width = Inches(usable_w_in)
            c_top.width, c_bot.width = Inches(usable_w_in), Inches(usable_w_in)
            _style_cell_box(c_top, cov_spec["primary"] if arch == "top_banner" else cov_spec["dark"], cov_spec["accent"], ("bottom",), sz="36", pad_dxa=(640, 540, 440, 440))
            _style_cell_box(c_bot, cov_spec["soft"], cov_spec["primary"], ("left", "bottom"), sz="18", pad_dxa=(420, 480, 440, 440))
            _populate_titles(c_top.paragraphs[0], RGBColor(255, 255, 255), RGBColor(226, 232, 240), _hex_to_rgb(cov_spec["accent"]))
            pm = c_bot.paragraphs[0]
            rm = pm.add_run(meta_txt)
            rm.font.size = Pt(10.5)
            rm.font.color.rgb = _hex_to_rgb(cov_spec["dark"])
        elif arch == "minimal_swiss":
            # Swiss Monograph: White clean canvas, bold top & bottom rule, clean horizontal typography
            cov_tbl = doc.add_table(rows=1, cols=1)
            cov_tbl.autofit = False
            cov_cell = cov_tbl.rows[0].cells[0]
            cov_tbl.columns[0].width, cov_cell.width = Inches(usable_w_in), Inches(usable_w_in)
            _style_cell_box(cov_cell, "#ffffff", cov_spec["primary"], ("top", "bottom"), sz="48", pad_dxa=(760, 720, 320, 320))
            _populate_titles(cov_cell.paragraphs[0], _hex_to_rgb(cov_spec["dark"]), cov_rgb, cov_rgb)
            pm = cov_cell.add_paragraph()
            pm.paragraph_format.space_before = Pt(24)
            rm = pm.add_run(meta_txt)
            rm.font.size = Pt(10)
            rm.font.color.rgb = RGBColor(51, 65, 85)
        elif arch == "classic_folio":
            # Double-bordered Centered Monograph
            cov_tbl = doc.add_table(rows=1, cols=1)
            cov_tbl.autofit = False
            cov_cell = cov_tbl.rows[0].cells[0]
            cov_tbl.columns[0].width, cov_cell.width = Inches(usable_w_in), Inches(usable_w_in)
            _style_cell_box(cov_cell, "#fffdf8", cov_spec["primary"], ("top", "left", "bottom", "right"), sz="36", val="double", pad_dxa=(780, 780, 480, 480))
            _populate_titles(cov_cell.paragraphs[0], _hex_to_rgb(cov_spec["dark"]), cov_rgb, cov_rgb, align=WD_ALIGN_PARAGRAPH.CENTER)
            pm = cov_cell.add_paragraph()
            pm.alignment = WD_ALIGN_PARAGRAPH.CENTER
            pm.paragraph_format.space_before = Pt(22)
            rm = pm.add_run(meta_txt)
            rm.font.size = Pt(10.5)
            rm.font.color.rgb = _hex_to_rgb(cov_spec["dark"])
        elif arch == "corner_crest":
            # Top Ribbon Flag + Centered Showcase Title + Solid Dark Footer Metadata Panel
            cov_tbl = doc.add_table(rows=3, cols=1)
            cov_tbl.autofit = False
            r_flag, r_body, r_foot = cov_tbl.rows[0].cells[0], cov_tbl.rows[1].cells[0], cov_tbl.rows[2].cells[0]
            cov_tbl.columns[0].width = Inches(usable_w_in)
            for c_row in (r_flag, r_body, r_foot):
                c_row.width = Inches(usable_w_in)
            _style_cell_box(r_flag, cov_spec["primary"], cov_spec["accent"], ("bottom",), sz="24", pad_dxa=(200, 200, 320, 320))
            _style_cell_box(r_body, "#ffffff", cov_spec["primary"], (), sz="0", pad_dxa=(760, 760, 420, 420))
            _style_cell_box(r_foot, cov_spec["dark"], cov_spec["accent"], ("top",), sz="36", pad_dxa=(320, 360, 360, 360))
            pf = r_flag.paragraphs[0]
            rf = pf.add_run(f"{badge_lbl}  •  {cov_spec['name']}")
            rf.bold = True
            rf.font.size = Pt(10)
            rf.font.color.rgb = RGBColor(255, 255, 255)
            _populate_titles(r_body.paragraphs[0], _hex_to_rgb(cov_spec["dark"]), cov_rgb, cov_rgb, align=WD_ALIGN_PARAGRAPH.CENTER)
            pm = r_foot.paragraphs[0]
            rm = pm.add_run(meta_txt)
            rm.font.size = Pt(10)
            rm.font.color.rgb = RGBColor(248, 250, 252)
        elif arch == "card_spotlight":
            # Mosaic Spotlight: Left elevated white hero card + Right vertical accent pillar
            cov_tbl = doc.add_table(rows=1, cols=2)
            cov_tbl.autofit = False
            w_main = round(usable_w_in * 0.84, 2)
            w_side = round(usable_w_in - w_main, 2)
            c_main, c_side = cov_tbl.rows[0].cells[0], cov_tbl.rows[0].cells[1]
            cov_tbl.columns[0].width, cov_tbl.columns[1].width = Inches(w_main), Inches(w_side)
            c_main.width, c_side.width = Inches(w_main), Inches(w_side)
            _style_cell_box(c_main, "#ffffff", cov_spec["primary"], ("top", "left", "bottom"), sz="24", pad_dxa=(700, 680, 420, 340))
            _style_cell_box(c_side, cov_spec["primary"], cov_spec["accent"], ("left",), sz="36", pad_dxa=(700, 680, 120, 120))
            _populate_titles(c_main.paragraphs[0], _hex_to_rgb(cov_spec["dark"]), cov_rgb, cov_rgb)
            pm = c_main.add_paragraph()
            pm.paragraph_format.space_before = Pt(22)
            rm = pm.add_run(meta_txt)
            rm.font.size = Pt(10)
            rm.font.color.rgb = RGBColor(51, 65, 85)
            ps = c_side.paragraphs[0]
            rs = ps.add_run(cfg.version)
            rs.bold = True
            rs.font.size = Pt(11)
            rs.font.color.rgb = RGBColor(255, 255, 255)
        elif arch == "arch_frame":
            # Facet Framed Editorial Card: Accent Outer Frame + Centered Crisp Title & Soft Metadata Footer
            cov_tbl = doc.add_table(rows=2, cols=1)
            cov_tbl.autofit = False
            c_top, c_bot = cov_tbl.rows[0].cells[0], cov_tbl.rows[1].cells[0]
            cov_tbl.columns[0].width = Inches(usable_w_in)
            c_top.width, c_bot.width = Inches(usable_w_in), Inches(usable_w_in)
            _style_cell_box(c_top, "#ffffff", cov_spec["primary"], ("top", "left", "right"), sz="30", pad_dxa=(780, 660, 460, 460))
            _style_cell_box(c_bot, cov_spec["soft"], cov_spec["primary"], ("bottom", "left", "right"), sz="24", pad_dxa=(340, 380, 460, 460))
            _populate_titles(c_top.paragraphs[0], _hex_to_rgb(cov_spec["dark"]), cov_rgb, cov_rgb)
            pm = c_bot.paragraphs[0]
            rm = pm.add_run(meta_txt)
            rm.font.size = Pt(10.5)
            rm.font.color.rgb = _hex_to_rgb(cov_spec["dark"])
        else:
            # hero_gradient (Ion Modern Geometric Hero) & dark_obsidian (Boardroom Executive)
            cov_tbl = doc.add_table(rows=2, cols=1)
            cov_tbl.autofit = False
            c_hero, c_meta = cov_tbl.rows[0].cells[0], cov_tbl.rows[1].cells[0]
            cov_tbl.columns[0].width = Inches(usable_w_in)
            c_hero.width, c_meta.width = Inches(usable_w_in), Inches(usable_w_in)
            hero_bg = cov_spec["dark"] if arch == "dark_obsidian" else cov_spec["primary"]
            hero_sides = ("left",) if arch == "dark_obsidian" else ("top", "bottom")
            _style_cell_box(c_hero, hero_bg, cov_spec["accent"], hero_sides, sz="42", pad_dxa=(760, 640, 460, 460))
            _style_cell_box(c_meta, cov_spec["dark"], cov_spec["primary"], ("top",), sz="24", pad_dxa=(340, 420, 460, 460))
            _populate_titles(c_hero.paragraphs[0], RGBColor(255, 255, 255), _hex_to_rgb(cov_spec["accent"]), RGBColor(226, 232, 240))
            pm = c_meta.paragraphs[0]
            rm = pm.add_run(meta_txt)
            rm.font.size = Pt(10.5)
            rm.font.color.rgb = RGBColor(248, 250, 252)

    # Section 2: Completely Separate Microsoft Word Automatic Table of Contents (<w:sdt> + native TOC field)
    if cfg.include_toc and pages:
        toc_sec = doc.add_section(WD_SECTION.NEW_PAGE) if cfg.include_cover_page else section0
        _set_docx_section_dims(toc_sec, cfg)
        toc_sec.different_first_page_header_footer = False
        toc_sec.header.is_linked_to_previous = False
        toc_sec.footer.is_linked_to_previous = False
        for hp in list(toc_sec.header.paragraphs):
            hp.text = ""
        for fp in list(toc_sec.footer.paragraphs):
            fp.text = ""

        toc_spec = get_toc_template(getattr(cfg, "toc_template", "toc_01"))
        toc_entries: List[Tuple[str, str, str]] = []
        est_pg = 1
        if cfg.include_executive_overview:
            eo_lbl = html.unescape(_lbl("Executive Overview", "পরিচিতি ও সারসংক্ষেপ", cfg.language_mode))
            eo_pg_str = to_bn_digits(1) if cfg.language_mode == LanguageMode.BANGLA_ONLY else "1"
            toc_entries.append((eo_lbl, "_Toc_exec_overview", eo_pg_str))
            est_pg = 2
        for idx_t, pg_t in enumerate(pages, start=1):
            pdoc_t = pg_t.doc or generate_offline_page_doc(pg_t, cfg)
            dt_en, dt_bn = title_map.get(pg_t.id, (pdoc_t.title_en, pdoc_t.title_bn))
            num_t = _num_str(idx_t, cfg.language_mode)
            t_lbl = (
                f"{num_t}. {dt_en}" if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
                f"{num_t}. {dt_bn}" if cfg.language_mode == LanguageMode.BANGLA_ONLY else
                f"{idx_t:02d}. {dt_en} / {dt_bn}"
            )
            est_disp = to_bn_digits(est_pg) if cfg.language_mode == LanguageMode.BANGLA_ONLY else str(est_pg)
            toc_entries.append((t_lbl, f"_Toc_sec_{idx_t}", est_disp))
            est_pg += 1 if (is_summary or cfg.one_ui_per_page) else 2

        _append_docx_auto_toc_sdt(
            doc=doc,
            toc_heading_text=html.unescape(_lbl("Table of Contents", "সূচিপত্র", cfg.language_mode)),
            toc_subtitle=toc_spec["name"],
            toc_entries=toc_entries,
            usable_w_in=usable_w_in,
            toc_spec=toc_spec,
            cov_rgb=cov_rgb,
        )

    # Section 3: Main Contents start cleanly on fresh Page 1 AFTER TOC
    if cfg.include_cover_page or (cfg.include_toc and pages):
        main_sec = doc.add_section(WD_SECTION.NEW_PAGE)
        _set_docx_section_dims(main_sec, cfg)
        main_sec.different_first_page_header_footer = False
        main_sec.header.is_linked_to_previous = False
        main_sec.footer.is_linked_to_previous = False
        _configure_docx_header_footer(main_sec, cfg, hdr_title)
        pg_num_type = OxmlElement("w:pgNumType")
        pg_num_type.set(qn("w:start"), "1")
        main_sec._sectPr.append(pg_num_type)

    if cfg.include_executive_overview:
        h_eo = doc.add_heading(html.unescape(_lbl("Executive Overview", "পরিচিতি ও সারসংক্ষেপ", cfg.language_mode)), level=1)
        _add_docx_bookmark(h_eo, 9999, "_Toc_exec_overview")
        if cfg.language_mode != LanguageMode.BANGLA_ONLY:
            doc.add_paragraph(
                f"This manual documents {cfg.software_name} ({cfg.version}) across {len(pages)} user interface screens, "
                "covering authentication, step-by-step operations, form fields, tables, and action buttons."
            )
        if cfg.language_mode != LanguageMode.ENGLISH_ONLY:
            doc.add_paragraph(
                f"এই ব্যবহারকারী ম্যানুয়ালে {cfg.software_name_bn} ({cfg.version}) সফটওয়্যারের মোট {len(pages)}টি স্ক্রিনের "
                "লগইন প্যানেল, ধাপে ধাপে ব্যবহারবিধি, ফর্ম ফিল্ড ও বাটনের বিস্তারিত বিবরণ দেওয়া হয়েছে।"
            )

    def _make_borderless_layout_row(col_widths: List[float]):
        """Create a 1x2 borderless Word layout table that does not tear across pages."""
        ltbl = doc.add_table(rows=1, cols=len(col_widths))
        ltbl.autofit = False
        tbl_pr = ltbl._tbl.tblPr
        borders = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            el_b = OxmlElement(f"w:{edge}")
            el_b.set(qn("w:val"), "none")
            borders.append(el_b)
        tbl_pr.append(borders)
        row = ltbl.rows[0]
        tr_pr = row._tr.get_or_add_trPr()
        tr_pr.append(OxmlElement("w:cantSplit"))
        for c_idx, w_in in enumerate(col_widths):
            ltbl.columns[c_idx].width = Inches(w_in)
            row.cells[c_idx].width = Inches(w_in)
        return row.cells

    is_summary = cfg.detail_level == ManualDetailLevel.SUMMARY
    is_half = cfg.image_size_mode == ImageSizeMode.HALF_PAGE
    is_three_quarter = cfg.image_size_mode == ImageSizeMode.THREE_QUARTER
    elem_type_filter = set(cfg.selected_element_types or [])
    page_by_id = {pg.id: pg for pg in project.pages}
    half_col_w = usable_w_in / 2.0
    if is_half:
        max_w_in, max_h_in = half_col_w - 0.22, 4.4
    elif is_three_quarter:
        max_w_in = round(usable_w_in * 0.75, 2)
        max_h_in = 5.6 if cfg.page_size == "A4" else 5.2
    else:
        max_w_in, max_h_in = usable_w_in - 0.1, full_max_h_in
    two_shots = cfg.screenshot_mode == ScreenshotMode.BOTH and not is_summary
    img_max_w = _choose_export_image_max_width(len(pages), is_summary, two_shots)

    from PIL import Image as PILImage
    seen_chrome_counts: Dict[Tuple[str, str], int] = {}

    for idx, page in enumerate(pages, start=1):
        if cfg.one_ui_per_page and idx > 1:
            doc.add_page_break()
        pdoc = page.doc or generate_offline_page_doc(page, cfg)
        active_ui, disp_nums = _active_ui_and_numbers(page, page_by_id, elem_type_filter, seen_chrome_counts, is_summary=is_summary)
        active_fields = [f for f in page.form_fields if f.included]
        num_label = _num_str(idx, cfg.language_mode)
        d_en, d_bn = title_map.get(page.id, (pdoc.title_en, pdoc.title_bn))
        heading_txt = (
            f"{num_label}. {d_en}" if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
            f"{num_label}. {d_bn}" if cfg.language_mode == LanguageMode.BANGLA_ONLY else
            f"{idx:02d}. {d_en} / {d_bn}"
        )
        h_node = doc.add_heading(heading_txt, level=1)
        h_node.paragraph_format.keep_with_next = True
        _add_docx_bookmark(h_node, idx, f"_Toc_sec_{idx}")
        if cfg.include_technical_urls and not is_summary:
            meta_p = doc.add_paragraph(f"URL: {page.url}  |  Category: {page.category.value}  |  State: {page.state_label}")
            meta_p.runs[0].font.size = Pt(9)

        img_entries: List[Tuple[Path, str]] = []
        if cfg.screenshot_mode != ScreenshotMode.NONE or is_summary:
            rels: List[Tuple[str, str]] = []
            want_annot = cfg.screenshot_mode in (ScreenshotMode.ANNOTATED, ScreenshotMode.BOTH) or (
                is_summary and cfg.screenshot_mode != ScreenshotMode.NONE
            )
            if want_annot and page.screenshot_annotated_rel:
                cap_a = html.unescape(_lbl(f"Figure {idx}: Smart Annotated UI", f"চিত্র {to_bn_digits(idx)}: চিহ্নিত UI", cfg.language_mode))
                rels.append((page.screenshot_annotated_rel, cap_a))
            want_clean = (cfg.screenshot_mode == ScreenshotMode.CLEAN) or (cfg.screenshot_mode == ScreenshotMode.BOTH and not is_summary)
            if (want_clean or (not rels and is_summary and cfg.screenshot_mode != ScreenshotMode.NONE)) and page.screenshot_clean_rel:
                cap_b = html.unescape(_lbl(f"Figure {idx}{'B' if rels else ''}: Screen Capture", f"চিত্র {to_bn_digits(idx)}{'খ' if rels else ''}: মূল স্ক্রিনশট", cfg.language_mode))
                rels.append((page.screenshot_clean_rel, cap_b))
            for rel, cap in rels:
                img_file = project_dir / rel
                if img_file.exists():
                    img_entries.append((_get_optimized_export_image(img_file, project_dir, max_width=img_max_w), cap))

        def _render_pic(container, opt_file: Path, caption: str, first_para=None) -> None:
            try:
                with PILImage.open(opt_file) as im:
                    w_px, h_px = im.size
                scale = min(max_w_in / max(1, w_px), max_h_in / max(1, h_px))
                p_img = first_para if first_para is not None else container.add_paragraph()
                p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p_img.paragraph_format.keep_with_next = True
                p_img.add_run().add_picture(str(opt_file), width=Inches(w_px * scale))
                p_cap = container.add_paragraph()
                p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                rc = p_cap.add_run(caption)
                rc.italic = True
                rc.font.size = Pt(8.5)
                rc.font.color.rgb = RGBColor(100, 116, 139)
            except Exception:
                pass

        def _render_intro(container, first_para=None, include_compact_steps: bool = False) -> None:
            p0 = first_para
            if cfg.language_mode != LanguageMode.BANGLA_ONLY:
                p_en = p0 if p0 is not None else container.add_paragraph()
                p0 = None
                p_en.add_run(pdoc.summary_en)
            if cfg.language_mode != LanguageMode.ENGLISH_ONLY:
                p_bn = p0 if p0 is not None else container.add_paragraph()
                p0 = None
                p_bn.add_run(pdoc.summary_bn)
            if include_compact_steps and cfg.include_step_by_step:
                if cfg.language_mode != LanguageMode.BANGLA_ONLY and pdoc.steps_en:
                    p_h = container.add_paragraph()
                    rh = p_h.add_run("Key Actions")
                    rh.bold = True
                    rh.font.size = Pt(10)
                    for s_idx, s in enumerate(pdoc.steps_en[:3], 1):
                        container.add_paragraph(f"{s_idx}. {s}")
                if cfg.language_mode != LanguageMode.ENGLISH_ONLY and pdoc.steps_bn:
                    p_hb = container.add_paragraph()
                    rhb = p_hb.add_run("সংক্ষিপ্ত ব্যবহারবিধি")
                    rhb.bold = True
                    rhb.font.size = Pt(10)
                    for s_idx, s in enumerate(pdoc.steps_bn[:3], 1):
                        container.add_paragraph(f"{to_bn_digits(s_idx)}. {s}")

        steps_rendered_inline = False
        if is_half and len(img_entries) == 1:
            cells = _make_borderless_layout_row([half_col_w, half_col_w])
            img_cell, txt_cell = (cells[0], cells[1]) if cfg.image_first_layout else (cells[1], cells[0])
            _render_pic(img_cell, img_entries[0][0], img_entries[0][1], first_para=img_cell.paragraphs[0])
            _render_intro(txt_cell, first_para=txt_cell.paragraphs[0], include_compact_steps=is_summary)
            steps_rendered_inline = is_summary and cfg.include_step_by_step
        elif is_half and len(img_entries) >= 2:
            def _add_two_up_pics():
                cells = _make_borderless_layout_row([half_col_w, half_col_w])
                _render_pic(cells[0], img_entries[0][0], img_entries[0][1], first_para=cells[0].paragraphs[0])
                _render_pic(cells[1], img_entries[1][0], img_entries[1][1], first_para=cells[1].paragraphs[0])
            if cfg.image_first_layout:
                _add_two_up_pics()
                _render_intro(doc)
            else:
                _render_intro(doc)
                _add_two_up_pics()
        else:
            def _add_full_pics():
                for opt_f, cap_t in img_entries:
                    _render_pic(doc, opt_f, cap_t)
            if cfg.image_first_layout:
                _add_full_pics()
                _render_intro(doc)
            else:
                _render_intro(doc)
                _add_full_pics()

        # Steps (compact single-line summary when in Summary mode)
        if cfg.include_step_by_step and not steps_rendered_inline:
            if is_summary:
                en_short = " | ".join(pdoc.steps_en[:2])
                bn_short = " | ".join(pdoc.steps_bn[:2])
                if cfg.language_mode != LanguageMode.BANGLA_ONLY and en_short:
                    sp_en = doc.add_paragraph()
                    r_k = sp_en.add_run("Key Actions: ")
                    r_k.bold = True
                    sp_en.add_run(en_short)
                if cfg.language_mode != LanguageMode.ENGLISH_ONLY and bn_short:
                    sp_bn = doc.add_paragraph()
                    r_kb = sp_bn.add_run("সংক্ষিপ্ত ব্যবহারবিধি: ")
                    r_kb.bold = True
                    sp_bn.add_run(bn_short)
            else:
                if cfg.language_mode != LanguageMode.BANGLA_ONLY and pdoc.steps_en:
                    doc.add_heading("Step-by-Step Instructions", level=2)
                    for s in pdoc.steps_en:
                        doc.add_paragraph(s, style="List Number")
                if cfg.language_mode != LanguageMode.ENGLISH_ONLY and pdoc.steps_bn:
                    doc.add_heading("ধাপে ধাপে ব্যবহারের নিয়ম", level=2)
                    for s in pdoc.steps_bn:
                        doc.add_paragraph(s, style="List Number")

        # UI Callouts table (included in Summary mode too so circled points are described below)
        if (cfg.include_ui_callout_legend or is_summary) and active_ui:
            tbl_heading = (
                _lbl("Key UI Functions Reference", "মূল স্ক্রিন ও ফাংশন পরিচিতি", cfg.language_mode)
                if is_summary
                else _lbl("UI Element Callouts", "স্ক্রিন উপাদানের পরিচিতি", cfg.language_mode)
            )
            doc.add_heading(html.unescape(tbl_heading), level=2)
            tbl = doc.add_table(rows=1, cols=3)
            tbl.style = "Table Grid"
            hdr = tbl.rows[0].cells
            hdr[0].text = "#"
            hdr[1].text = html.unescape(_lbl("Function / Element", "উপাদান ও ফাংশন", cfg.language_mode))
            hdr[2].text = html.unescape(_lbl("Description", "বিবরণ", cfg.language_mode))
            for seq_i, el in enumerate(active_ui, 1):
                num_lbl = disp_nums.get(el.index, seq_i)
                row = tbl.add_row().cells
                row[0].text = to_bn_digits(num_lbl) if cfg.language_mode == LanguageMode.BANGLA_ONLY else str(num_lbl)
                row[1].text = f"{el.label} ({el.element_type})"
                if cfg.language_mode == LanguageMode.ENGLISH_ONLY:
                    row[2].text = el.description_en
                elif cfg.language_mode == LanguageMode.BANGLA_ONLY:
                    row[2].text = el.description_bn
                else:
                    row[2].text = f"{el.description_en}\n{el.description_bn}"
            _compact_docx_table(tbl)

        # Form Fields table
        if cfg.include_form_field_dictionary and active_fields and not is_summary:
            doc.add_heading(html.unescape(_lbl("Form Fields", "ফর্ম ফিল্ড নির্দেশিকা", cfg.language_mode)), level=2)
            ftbl = doc.add_table(rows=1, cols=4)
            ftbl.style = "Table Grid"
            fh = ftbl.rows[0].cells
            fh[0].text = html.unescape(_lbl("Field", "ফিল্ড", cfg.language_mode))
            fh[1].text = html.unescape(_lbl("Type", "ধরন", cfg.language_mode))
            fh[2].text = html.unescape(_lbl("Required", "আবশ্যক", cfg.language_mode))
            fh[3].text = html.unescape(_lbl("Description", "বিবরণ", cfg.language_mode))
            for f in active_fields:
                r = ftbl.add_row().cells
                r[0].text = f.label
                r[1].text = f.field_type
                r[2].text = "Yes" if f.required else "No"
                r[3].text = (
                    f.description_en if cfg.language_mode == LanguageMode.ENGLISH_ONLY else
                    f.description_bn if cfg.language_mode == LanguageMode.BANGLA_ONLY else
                    f"{f.description_en}\n{f.description_bn}"
                )
            _compact_docx_table(ftbl)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(out_path))
    return out_path


def export_manual_markdown_zip(project: ProjectData, project_dir: Path, out_path: Path) -> Path:
    """Export Markdown manual + screenshots packaged into a portable ZIP archive."""
    cfg = project.manual_config
    pages = filter_pages_for_manual(project, project_dir=project_dir)
    title_map = _disambiguate_page_titles(pages, cfg)
    lines: List[str] = [
        f"# {cfg.software_name} ({cfg.version}) — User Manual",
        f"## {cfg.software_name_bn}",
        "",
        f"- **Organization:** {cfg.organization}",
        f"- **Author:** {cfg.author}",
        f"- **Target URL:** `{project.crawl_config.target_url}`",
        f"- **Documented Screens:** {len(pages)}",
        "",
        "---",
        "",
    ]

    assets_to_pack: List[Tuple[Path, str]] = []

    for idx, p in enumerate(pages, start=1):
        pdoc = p.doc or generate_offline_page_doc(p, cfg)
        d_en, d_bn = title_map.get(p.id, (pdoc.title_en, pdoc.title_bn))
        lines.append(f"## {idx:02d}. {d_en} / {d_bn}")
        if cfg.include_technical_urls:
            lines.append(f"- **URL:** `{p.url}` | **Category:** {p.category.value} | **State:** {p.state_label}")
        lines.append("")
        if cfg.language_mode != LanguageMode.BANGLA_ONLY:
            lines.append(f"**English Overview:** {pdoc.summary_en}\n")
        if cfg.language_mode != LanguageMode.ENGLISH_ONLY:
            lines.append(f"**বাংলা বিবরণ:** {pdoc.summary_bn}\n")

        if cfg.screenshot_mode != ScreenshotMode.NONE:
            rel = (
                p.screenshot_annotated_rel
                if cfg.screenshot_mode in (ScreenshotMode.ANNOTATED, ScreenshotMode.BOTH)
                else p.screenshot_clean_rel
            )
            if rel and (project_dir / rel).exists():
                arc_name = f"assets/{Path(rel).name}"
                assets_to_pack.append((project_dir / rel, arc_name))
                lines.append(f"![{pdoc.title_en}]({arc_name})\n")

        if cfg.include_step_by_step:
            if cfg.language_mode != LanguageMode.BANGLA_ONLY and pdoc.steps_en:
                lines.append("### Steps (English)")
                for s_i, s in enumerate(pdoc.steps_en, 1):
                    lines.append(f"{s_i}. {s}")
                lines.append("")
            if cfg.language_mode != LanguageMode.ENGLISH_ONLY and pdoc.steps_bn:
                lines.append("### ধাপে ধাপে নিয়ম (বাংলা)")
                for s_i, s in enumerate(pdoc.steps_bn, 1):
                    lines.append(f"{s_i}. {s}")
                lines.append("")

        lines.append("---\n")

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("USER_MANUAL.md", "\n".join(lines).encode("utf-8"))
        for src, arc in assets_to_pack:
            # PNG/JPG assets are already compressed; store without wasting CPU on re-deflating
            zf.write(src, arcname=arc, compress_type=zipfile.ZIP_STORED)
    return out_path
