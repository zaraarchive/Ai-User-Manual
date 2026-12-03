"""Catalog of 50 Cover Page Designs and 10 Table of Contents (TOC) Templates for ManualForge Studio."""

from __future__ import annotations

import html
import unicodedata
from typing import Dict, List, Optional, Tuple

# 10 distinct MS-Word-inspired Cover Layout Archetypes x 5 curated palettes = 50 unique Cover Designs
COVER_ARCHETYPES: List[Tuple[str, str]] = [
    ("hero_gradient", "Ion Geometric Hero"),
    ("split_band", "Integral Vertical Spine"),
    ("arch_frame", "Facet Corner Geometry"),
    ("minimal_swiss", "Whisp Swiss Monograph"),
    ("diagonal_ribbon", "Slice Diagonal Sash"),
    ("dark_obsidian", "Boardroom Dark Grid"),
    ("corner_crest", "Austin Ribbon Crest"),
    ("top_banner", "Banded Header Block"),
    ("card_spotlight", "Mosaic Spotlight Split"),
    ("classic_folio", "Sideline Double Folio"),
]

COVER_PALETTES: List[Tuple[str, str, str, str, str]] = [
    # (palette_name, primary, dark, accent, soft)
    ("Royal Cobalt", "#1d4ed8", "#0f172a", "#38bdf8", "#eff6ff"),
    ("Emerald Sovereign", "#047857", "#064e3b", "#34d399", "#ecfdf5"),
    ("Executive Slate", "#334155", "#0f172a", "#94a3b8", "#f1f5f9"),
    ("Crimson Velvet", "#be123c", "#4c0519", "#fb7185", "#fff1f2"),
    ("Amber Gold", "#b45309", "#451a03", "#fbbf24", "#fffbeb"),
]


def _build_cover_catalog() -> Dict[str, Dict[str, str]]:
    catalog: Dict[str, Dict[str, str]] = {}
    idx = 1
    for p_name, primary, dark, accent, soft in COVER_PALETTES:
        for arch_id, arch_name in COVER_ARCHETYPES:
            cid = f"cover_{idx:02d}"
            catalog[cid] = {
                "id": cid,
                "name": f"{idx:02d}. {p_name} — {arch_name}",
                "archetype": arch_id,
                "palette": p_name,
                "primary": primary,
                "dark": dark,
                "accent": accent,
                "soft": soft,
            }
            idx += 1
    return catalog


COVER_DESIGNS: Dict[str, Dict[str, str]] = _build_cover_catalog()


TOC_TEMPLATES: Dict[str, Dict[str, str]] = {
    "toc_01": {"id": "toc_01", "name": "01. Classic Dotted Leader Index", "variant": "dotted"},
    "toc_02": {"id": "toc_02", "name": "02. Executive Module Cards", "variant": "cards"},
    "toc_03": {"id": "toc_03", "name": "03. Two-Column Quick Directory", "variant": "two_col"},
    "toc_04": {"id": "toc_04", "name": "04. Minimal Swiss Hairlines", "variant": "swiss"},
    "toc_05": {"id": "toc_05", "name": "05. Striped Ledger Table", "variant": "striped"},
    "toc_06": {"id": "toc_06", "name": "06. Vertical Timeline Track", "variant": "timeline"},
    "toc_07": {"id": "toc_07", "name": "07. Compact Reference Grid", "variant": "grid_tbl"},
    "toc_08": {"id": "toc_08", "name": "08. Accent Ribbon Chapters", "variant": "ribbon"},
    "toc_09": {"id": "toc_09", "name": "09. Technical Blueprint Monospace", "variant": "blueprint"},
    "toc_10": {"id": "toc_10", "name": "10. Editorial Bold Numerals", "variant": "editorial"},
}


def get_cover_design(cover_id: str) -> Dict[str, str]:
    return COVER_DESIGNS.get(cover_id, COVER_DESIGNS["cover_01"])


def get_toc_template(toc_id: str) -> Dict[str, str]:
    return TOC_TEMPLATES.get(toc_id, TOC_TEMPLATES["toc_01"])


def _esc(val: str) -> str:
    return html.escape(unicodedata.normalize("NFC", val or ""))


def render_cover_css_and_html(
    cover_id: str,
    badge_txt: str,
    logo_html: str,
    title_block_html: str,
    meta_items: List[Tuple[str, str]],
    page_break_after: bool = True,
    font_css: str = "",
    heading_color: str = "",
) -> Tuple[str, str]:
    """Return (css_rules, cover_html) with genuinely distinct MS-Word-style architectural cover layouts."""
    spec = get_cover_design(cover_id)
    arch = spec["archetype"]
    p = spec["primary"]
    d = spec["dark"]
    a = spec["accent"]
    s = spec["soft"]
    break_rule = "always" if page_break_after else "auto"
    cov_font = f"font-family: {font_css};" if font_css else ""
    hc_low = (heading_color or "").strip().lower()
    # Default UI color picker (#0f172a) should never clobber bespoke white hero titles on dark cover archetypes
    is_custom_hc = hc_low not in ("", "#0f172a", "#1e293b", "#111827", "#000000")
    h_override = f"color: {heading_color} !important;" if is_custom_hc else ""

    meta_rows = "".join(
        f'<div class="cov-meta-row"><span class="cov-meta-k">{k}</span><span class="cov-meta-v">{v}</span></div>'
        for k, v in meta_items
    )

    # Distinct structural geometry & HTML skeleton per MS-Word-style archetype
    is_dark_hero = arch in ("hero_gradient", "dark_obsidian")
    svg_bg = ""
    extra_css = ""
    inner = ""

    if arch == "split_band":
        # Asymmetric vertical spine on the left (30% dark/primary) + bright right title canvas (70%)
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<rect x="0" y="0" width="248" height="1000" fill="{d}"/>'
            f'<rect x="248" y="0" width="12" height="1000" fill="{a}"/>'
            f'<polygon points="0,780 248,660 248,1000 0,1000" fill="{p}" opacity="0.55"/>'
            f'</svg>'
        )
        inner = f"""
          <div class="cov-split-layout">
            <aside class="cov-spine">
              <div>
                <div class="cover-badge" style="background:{p};color:#fff;">{badge_txt}</div>
                {logo_html}
              </div>
              <div class="cov-spine-meta">{meta_rows}</div>
            </aside>
            <div class="cov-main-col">
              <div class="cov-accent-bar"></div>
              {title_block_html}
              <div class="cov-edition-line">Official Software Documentation &amp; User Guide</div>
            </div>
          </div>
        """
        extra_css = f"""
          .cover-page {{ background: #ffffff; color: {d}; border: 1px solid #cbd5e1; padding: 0 !important; }}
          .cov-split-layout {{ position: relative; z-index: 2; display: grid; grid-template-columns: 31% 69%; min-height: inherit; width: 100%; }}
          .cov-spine {{ padding: 38px 24px; color: #f8fafc; display: flex; flex-direction: column; justify-content: space-between; }}
          .cov-spine-meta {{ display: flex; flex-direction: column; gap: 12px; border-top: 1px solid rgba(255,255,255,0.22); padding-top: 16px; font-size: 11.5px; }}
          .cov-spine .cov-meta-k {{ color: {a}; }}
          .cov-spine .cov-meta-v {{ color: #ffffff; }}
          .cov-main-col {{ padding: 54px 38px; display: flex; flex-direction: column; justify-content: center; gap: 16px; }}
          .cov-accent-bar {{ width: 72px; height: 7px; border-radius: 999px; background: {p}; }}
          .cov-main-col h1 {{ color: {d}; font-size: 33px !important; {h_override} }}
          .cov-edition-line {{ margin-top: 24px; padding-top: 12px; border-top: 2px solid {s}; font-size: 12px; font-weight: 700; color: {p}; text-transform: uppercase; letter-spacing: .08em; }}
        """

    elif arch == "arch_frame":
        # Facet geometric corner triangles top-left & bottom-right + inset editorial box
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<polygon points="0,0 320,0 0,240" fill="{p}"/>'
            f'<polygon points="0,0 175,0 0,135" fill="{d}"/>'
            f'<polygon points="220,0 320,0 165,115" fill="{a}" opacity="0.85"/>'
            f'<polygon points="800,1000 470,1000 800,740" fill="{p}"/>'
            f'<polygon points="800,1000 620,1000 800,850" fill="{d}"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: #ffffff; color: {d}; border: 2px solid {p}; }}
          .cover-inner {{ border: 2px solid {s}; background: rgba(255,255,255,0.92); padding: 34px; border-radius: 10px; flex: 1; display: flex; flex-direction: column; justify-content: space-between; }}
          .cover-badge {{ background: {d}; color: #fff; }}
          .cover-page h1 {{ color: {d}; {h_override} }}
          .cover-meta {{ background: {s}; padding: 16px 18px; border-radius: 10px; border-top: 3px solid {p} !important; }}
          .cov-meta-k {{ color: {p}; }}
        """

    elif arch == "minimal_swiss":
        # Clean Swiss typographic poster: oversized title at top-middle, full-width color rule, single-strip bottom footer
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<rect x="0" y="0" width="800" height="16" fill="{p}"/>'
            f'<rect x="52" y="88" width="110" height="5" fill="{a}"/>'
            f'<rect x="0" y="982" width="800" height="18" fill="{d}"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: #ffffff; color: #0f172a; border: 1px solid #e2e8f0; padding: 54px 50px !important; }}
          .cover-badge {{ background: transparent !important; color: {p} !important; border: 1.5px solid {p}; padding: 4px 12px; }}
          .cover-page h1 {{ font-size: 36px !important; font-weight: 800; letter-spacing: -0.025em; color: {d}; {h_override} }}
          .cover-titles {{ border-left: 5px solid {p}; padding-left: 20px; margin: 24px 0; }}
          .cover-meta {{ border-top: 2px solid {d} !important; padding-top: 16px; grid-template-columns: repeat(4, 1fr) !important; }}
          .cov-meta-k {{ color: {p}; }}
        """

    elif arch == "diagonal_ribbon":
        # Slice diagonal sash splitting upper dark polygon & crisp clean white lower zone
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<polygon points="0,0 800,0 800,530 0,685" fill="{d}"/>'
            f'<polygon points="0,685 800,530 800,600 0,755" fill="{p}"/>'
            f'<polygon points="0,755 800,600 800,622 0,777" fill="{a}"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: #ffffff; color: #0f172a; border: 1px solid {p}; }}
          .cover-badge {{ background: {a}; color: {d}; }}
          .cover-titles {{ color: #ffffff; margin: 22px 0 auto; max-width: 94%; }}
          .cover-titles h1 {{ color: #ffffff !important; font-size: 32px !important; }}
          .cover-titles .cover-sub {{ color: rgba(255,255,255,0.9); }}
          .cover-meta {{ margin-top: 76px; background: {s}; border: 1px solid {p}44; border-left: 5px solid {p}; border-top: none !important; padding: 18px 20px; border-radius: 10px; color: {d}; }}
          .cov-meta-k {{ color: {p}; }}
        """

    elif arch == "dark_obsidian":
        # Executive boardroom grid with subtle radial highlight & glowing border boxes
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<defs><pattern id="dotg_{cover_id}" width="32" height="32" patternUnits="userSpaceOnUse">'
            f'<circle cx="4" cy="4" r="1.4" fill="{a}" opacity="0.22"/></pattern></defs>'
            f'<rect width="800" height="1000" fill="{d}"/>'
            f'<rect width="800" height="1000" fill="url(#dotg_{cover_id})"/>'
            f'<circle cx="720" cy="140" r="240" fill="{p}" opacity="0.28"/>'
            f'<rect x="0" y="0" width="14" height="1000" fill="{p}"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: {d}; color: #f8fafc; border: 2px solid {p}; }}
          .cover-badge {{ background: {p}; color: #ffffff; }}
          .cover-titles {{ border-left: 4px solid {a}; padding-left: 20px; }}
          .cover-page h1 {{ color: #ffffff !important; }}
          .cover-meta {{ border-top: 1px solid {a}55 !important; display: grid; grid-template-columns: 1fr 1fr; gap: 10px !important; }}
          .cov-meta-row {{ background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.12); padding: 10px 12px; border-radius: 8px; }}
          .cov-meta-k {{ color: {a}; }}
          .cov-meta-v {{ color: #ffffff; }}
        """

    elif arch == "corner_crest":
        # Austin-style Ribbon Flag at top + centered title + solid full-width colored footer block
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<polygon points="0,42 360,42 330,96 0,96" fill="{p}"/>'
            f'<rect x="0" y="810" width="800" height="190" fill="{d}"/>'
            f'<rect x="0" y="802" width="800" height="8" fill="{a}"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: #ffffff; color: {d}; border: 1px solid #cbd5e1; padding: 28px 42px 32px !important; }}
          .cover-badge {{ background: {p} !important; color: #ffffff !important; margin-top: 4px; box-shadow: 0 3px 10px rgba(15,23,42,0.12); }}
          .cover-titles {{ text-align: center; margin: 56px auto; }}
          .cover-titles.side-by-side {{ text-align: left; }}
          .cover-page h1 {{ color: {d}; font-size: 33px !important; {h_override} }}
          .cover-meta {{ background: {d}; border-top: 5px solid {a} !important; color: #ffffff; padding: 18px 22px; border-radius: 10px; box-shadow: 0 6px 18px rgba(15,23,42,0.12); }}
          .cov-meta-k {{ color: {a}; }}
          .cov-meta-v {{ color: #ffffff; }}
        """

    elif arch == "top_banner":
        # Banded full-bleed colored header block (Top 42% contains Title + Badge in crisp white; lower 58% clean white metadata)
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<rect x="0" y="0" width="800" height="430" fill="{p}"/>'
            f'<polygon points="0,430 800,375 800,445 0,460" fill="{d}"/>'
            f'<rect x="0" y="458" width="800" height="7" fill="{a}"/>'
            f'</svg>'
        )
        inner = f"""
          <div class="cover-inner cov-banded-inner">
            <div class="cov-banded-hero">
              <div>
                <div class="cover-badge" style="background:rgba(255,255,255,0.22);color:#fff;">{badge_txt}</div>
                {logo_html}
              </div>
              {title_block_html}
            </div>
            <div class="cov-banded-body">
              <div class="cov-banded-note">Comprehensive Operational Guide &amp; Step-by-Step Reference</div>
              <div class="cover-meta">{meta_rows}</div>
            </div>
          </div>
        """
        extra_css = f"""
          .cover-page {{ background: #ffffff; color: {d}; border: 1px solid {p}; padding: 0 !important; }}
          .cov-banded-inner {{ min-height: inherit; display: flex; flex-direction: column; justify-content: space-between; width: 100%; }}
          .cov-banded-hero {{ padding: 42px 42px 30px; color: #ffffff; }}
          .cov-banded-hero h1 {{ color: #ffffff !important; font-size: 31px !important; }}
          .cov-banded-hero .cover-sub {{ color: rgba(255,255,255,0.9); }}
          .cov-banded-body {{ padding: 48px 42px 38px; }}
          .cov-banded-note {{ font-size: 13px; font-weight: 700; color: {p}; text-transform: uppercase; letter-spacing: .06em; margin-bottom: 14px; }}
          .cover-meta {{ margin-top: 12px !important; border-top: 2px solid {s} !important; }}
          .cov-meta-row {{ background: {s}; padding: 10px 12px; border-radius: 7px; border-left: 3px solid {p}; }}
          .cov-meta-k {{ color: {p}; }}
        """

    elif arch == "card_spotlight":
        # Mosaic Spotlight: elevated white hero card on left/center + vertical geometric color tiles on right edge
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<rect width="800" height="1000" fill="{s}"/>'
            f'<rect x="655" y="0" width="145" height="330" fill="{d}"/>'
            f'<rect x="655" y="330" width="145" height="340" fill="{p}"/>'
            f'<rect x="655" y="670" width="145" height="330" fill="{a}"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: {s}; color: {d}; border: 1px solid #cbd5e1; padding: 44px 128px 44px 36px !important; }}
          .cover-inner {{ background: #ffffff; padding: 34px; border-radius: 14px; border-top: 6px solid {p}; box-shadow: 0 14px 36px rgba(15,23,42,0.10); flex: 1; display: flex; flex-direction: column; justify-content: space-between; }}
          .cover-badge {{ background: {p}; color: #fff; }}
          .cover-page h1 {{ color: {d}; {h_override} }}
          .cover-meta {{ border-top: 2px solid {s} !important; }}
          .cov-meta-k {{ color: {p}; }}
        """

    elif arch == "classic_folio":
        # Formal Double-Bordered Folio: centered emblem/badge, horizontal ornamental bars above & below title, boxed footer table
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<rect x="22" y="22" width="756" height="956" fill="none" stroke="{p}" stroke-width="5"/>'
            f'<rect x="34" y="34" width="732" height="932" fill="none" stroke="{d}" stroke-width="1.5"/>'
            f'<rect x="220" y="180" width="360" height="4" fill="{a}"/>'
            f'<rect x="220" y="680" width="360" height="4" fill="{a}"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: #fffdf8; color: {d}; padding: 62px 58px !important; text-align: center; }}
          .cover-badge {{ background: {d}; color: #ffffff; border: 1px solid {a}; }}
          .cover-logo {{ margin: 0 auto 14px !important; }}
          .cover-titles.side-by-side {{ text-align: left; }}
          .cover-page h1 {{ color: {d}; font-size: 32px !important; {h_override} }}
          .cover-meta {{ text-align: left; background: {s}; border: 1px solid {p}55; border-top: 3px solid {p} !important; padding: 16px 20px; border-radius: 6px; }}
          .cov-meta-k {{ color: {p}; }}
        """

    else:  # hero_gradient (Ion Modern Geometric Hero)
        svg_bg = (
            f'<svg class="cov-svg" viewBox="0 0 800 1000" preserveAspectRatio="none">'
            f'<defs><linearGradient id="hg_{cover_id}" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0%" stop-color="{d}"/><stop offset="65%" stop-color="{p}"/><stop offset="100%" stop-color="{a}"/>'
            f'</linearGradient></defs>'
            f'<rect width="800" height="1000" fill="url(#hg_{cover_id})"/>'
            f'<polygon points="480,0 800,0 800,420" fill="#ffffff" opacity="0.09"/>'
            f'<polygon points="0,700 420,1000 0,1000" fill="{d}" opacity="0.32"/>'
            f'</svg>'
        )
        extra_css = f"""
          .cover-page {{ background: linear-gradient(135deg, {d}, {p}); color: #ffffff; border: none; }}
          .cover-badge {{ background: rgba(255,255,255,0.20); color: #ffffff; border: 1px solid rgba(255,255,255,0.35); }}
          .cover-page h1 {{ color: #ffffff; }}
          .cover-meta {{ background: rgba(15,23,42,0.34); border-top: 1px solid rgba(255,255,255,0.28) !important; padding: 16px 18px; border-radius: 10px; }}
          .cov-meta-k {{ color: {a}; }}
          .cov-meta-v {{ color: #ffffff; }}
        """

    if not inner:
        inner = f"""
          <div class="cover-inner">
            <div>
              <div class="cover-badge">{badge_txt}</div>
              {logo_html}
            </div>
            {title_block_html}
            <div class="cover-meta">{meta_rows}</div>
          </div>
        """

    css = f"""
      .cover-page {{
        {cov_font}
        position: relative; overflow: hidden;
        border-radius: 14px; padding: 42px 38px; margin-bottom: 18px;
        min-height: 235mm; display: flex; flex-direction: column; justify-content: space-between;
        page-break-after: {break_rule}; break-after: {break_rule};
      }}
      .cov-svg {{
        position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; z-index: 0;
      }}
      .cover-inner {{
        position: relative; z-index: 2; flex: 1; display: flex; flex-direction: column; justify-content: space-between;
      }}
      .cover-badge {{
        display: inline-block; padding: 5px 14px; border-radius: 999px;
        font-size: 11px; font-weight: 800; letter-spacing: .08em; margin-bottom: 18px;
      }}
      .cover-logo {{ max-height: 60px; margin-bottom: 16px; display: block; background: #fff; padding: 6px; border-radius: 8px; }}
      .cover-page h1 {{ margin: 0 0 8px; font-size: 31px; line-height: 1.22; }}
      .cover-sub {{ margin: 0 0 12px; opacity: 0.9; font-size: 14.5px; }}
      .cover-titles.side-by-side {{ display: grid; grid-template-columns: 1fr 1fr; gap: 20px; margin-top: 10px; }}
      .cover-titles .lang-pill {{ background: {p}; color: #fff; }}
      .cover-meta {{
        margin-top: 32px; padding-top: 18px; border-top: 1px solid #cbd5e1;
        display: grid; grid-template-columns: 1fr 1fr; gap: 8px 20px; font-size: 12.5px;
      }}
      .cov-meta-row {{ display: flex; flex-direction: column; gap: 2px; }}
      .cov-meta-k {{ font-size: 10.5px; text-transform: uppercase; letter-spacing: .05em; font-weight: 700; }}
      .cov-meta-v {{ font-weight: 600; word-break: break-word; }}
      {extra_css}
    """
    return css, f'<section class="cover-page">{svg_bg}{inner}</section>'


def render_toc_css_and_html(
    toc_id: str,
    toc_title: str,
    toc_subtitle: str,
    entries: List[Dict[str, str]],
    primary: str,
    soft: str,
    border: str,
    dark: str,
    page_break_before: bool = True,
    page_break_after: bool = True,
) -> Tuple[str, str]:
    """Return (css_rules, toc_html) for any of the 10 TOC templates. Every entry shows a Page # column."""
    spec = get_toc_template(toc_id)
    var = spec["variant"]
    pb_before = "always" if page_break_before else "auto"
    pb_after = "always" if page_break_after else "auto"

    # Build grouped vs flat rows cleanly
    grouped_rows: List[str] = []
    cur_group: Optional[str] = None
    for ent in entries:
        grp = ent["group"]
        if grp != cur_group:
            cur_group = grp
            if var not in ("grid_tbl", "striped"):
                grouped_rows.append(f'<div class="toc-group">{_esc(grp)}</div>')
        pg_lbl = _esc(ent.get("page_num", ""))
        num_lbl = _esc(ent["num"])
        title_lbl = _esc(ent["label"])
        href = f'#sec-{_esc(ent["id"])}'

        if var in ("grid_tbl", "striped"):
            grouped_rows.append(
                f'<tr><td class="toc-td-num">{num_lbl}</td>'
                f'<td><a class="toc-link" href="{href}">{title_lbl}</a><div class="toc-sub-cat">{_esc(grp)}</div></td>'
                f'<td class="toc-td-pg">{pg_lbl}</td></tr>'
            )
        else:
            grouped_rows.append(
                f'<a class="toc-item" href="{href}">'
                f'<span class="toc-num">{num_lbl}</span>'
                f'<span class="toc-title">{title_lbl}</span>'
                f'<span class="toc-dots"></span>'
                f'<span class="toc-pg">{pg_lbl}</span>'
                f'</a>'
            )

    if var in ("grid_tbl", "striped"):
        body_html = (
            f'<table class="toc-tbl">'
            f'<thead><tr><th style="width:46px">#</th><th>Section &amp; Module</th><th style="width:72px;text-align:right">Page</th></tr></thead>'
            f'<tbody>{"".join(grouped_rows)}</tbody></table>'
        )
    else:
        body_html = f'<div class="toc-list">{"".join(grouped_rows)}</div>'

    variant_css = {
        "dotted": f"""
            .toc-dots {{ flex: 1; border-bottom: 1.5px dotted #94a3b8; margin: 0 8px 4px; min-width: 18px; }}
            .toc-item {{ background: transparent; border: none; border-radius: 0; padding: 4px 2px; }}
            .toc-pg {{ font-weight: 800; color: {dark}; min-width: 28px; text-align: right; }}
        """,
        "cards": f"""
            .toc-item {{ background: #ffffff; border: 1px solid {border}; border-left: 4px solid {primary}; border-radius: 8px; padding: 6px 10px; }}
            .toc-dots {{ display: none; }}
            .toc-title {{ flex: 1; }}
            .toc-pg {{ background: {primary}; color: #fff; padding: 2px 9px; border-radius: 999px; font-weight: 700; font-size: 11px; }}
        """,
        "two_col": f"""
            .toc-list {{ display: grid; grid-template-columns: 1fr 1fr; gap: 6px 14px; }}
            .toc-group {{ grid-column: 1 / -1; }}
            .toc-dots {{ display: none; }}
            .toc-title {{ flex: 1; font-size: 12px; }}
            .toc-cat {{ display: none; }}
            .toc-pg {{ font-weight: 800; color: {primary}; }}
        """,
        "swiss": f"""
            .toc-item {{ background: transparent; border: none; border-bottom: 1px solid #cbd5e1; border-radius: 0; padding: 5px 0; }}
            .toc-dots {{ display: none; }}
            .toc-title {{ flex: 1; }}
            .toc-pg {{ font-weight: 800; color: {dark}; }}
        """,
        "striped": f"""
            .toc-tbl {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
            .toc-tbl th {{ background: {dark}; color: #fff; padding: 7px 9px; text-align: left; }}
            .toc-tbl td {{ padding: 5px 9px; border-bottom: 1px solid #e2e8f0; }}
            .toc-tbl tbody tr:nth-child(even) {{ background: {soft}; }}
            .toc-td-num {{ font-weight: 800; color: {primary}; }}
            .toc-td-pg {{ text-align: right; font-weight: 800; color: {dark}; }}
            .toc-sub-cat {{ font-size: 10.5px; color: #64748b; }}
            .toc-link {{ text-decoration: none; color: inherit; font-weight: 600; }}
        """,
        "timeline": f"""
            .toc-list {{ border-left: 3px solid {primary}; padding-left: 14px; margin-left: 8px; }}
            .toc-num {{ background: {primary}; color: #fff; border-radius: 999px; padding: 1px 7px; font-size: 11px; text-align: center; }}
            .toc-dots {{ flex: 1; border-bottom: 1px dashed #cbd5e1; margin: 0 8px 4px; }}
            .toc-pg {{ font-weight: 800; color: {primary}; }}
        """,
        "grid_tbl": f"""
            .toc-tbl {{ width: 100%; border-collapse: collapse; font-size: 12px; border: 1px solid #cbd5e1; }}
            .toc-tbl th {{ background: {soft}; color: {dark}; padding: 6px 8px; border: 1px solid #cbd5e1; text-align: left; }}
            .toc-tbl td {{ padding: 4px 8px; border: 1px solid #e2e8f0; }}
            .toc-td-num {{ font-weight: 700; color: {primary}; text-align: center; }}
            .toc-td-pg {{ text-align: right; font-weight: 700; color: {dark}; }}
            .toc-sub-cat {{ font-size: 10px; color: #64748b; }}
            .toc-link {{ text-decoration: none; color: inherit; font-weight: 600; }}
        """,
        "ribbon": f"""
            .toc-group {{ background: linear-gradient(90deg, {primary}, {dark}); color: #fff; padding: 4px 12px; border-radius: 6px; margin-top: 10px; }}
            .toc-dots {{ flex: 1; border-bottom: 1px solid #e2e8f0; margin: 0 8px 4px; }}
            .toc-pg {{ background: {soft}; color: {primary}; border: 1px solid {border}; padding: 1px 8px; border-radius: 6px; font-weight: 800; }}
        """,
        "blueprint": f"""
            .toc-section {{ font-family: 'Consolas', 'Courier New', monospace; }}
            .toc-item {{ background: #f8fafc; border: 1px dashed #94a3b8; border-radius: 4px; padding: 5px 8px; }}
            .toc-dots {{ display: none; }}
            .toc-title {{ flex: 1; }}
            .toc-pg {{ font-weight: 800; color: {primary}; }}
        """,
        "editorial": f"""
            .toc-num {{ font-size: 18px; font-weight: 800; color: {primary}; min-width: 34px; line-height: 1; }}
            .toc-item {{ padding: 7px 10px; border-bottom: 1px solid #e2e8f0; background: #fff; border-radius: 0; }}
            .toc-dots {{ display: none; }}
            .toc-title {{ flex: 1; font-size: 13.5px; font-weight: 600; }}
            .toc-pg {{ font-size: 14px; font-weight: 800; color: {dark}; }}
        """,
    }

    css = f"""
      .toc-section {{
        page-break-before: {pb_before}; break-before: {pb_before};
        page-break-after: {pb_after}; break-after: {pb_after};
      }}
      .toc-hdr {{
        display: flex; justify-content: space-between; align-items: baseline;
        border-bottom: 2px solid {primary}; padding-bottom: 8px; margin-bottom: 12px;
      }}
      .toc-hdr h2 {{ margin: 0; font-size: 21px; color: {dark}; }}
      .toc-hdr span {{ font-size: 11.5px; color: #64748b; font-weight: 600; }}
      .toc-list {{ display: flex; flex-direction: column; gap: 5px; }}
      .toc-group {{ font-weight: 700; color: {primary}; margin-top: 8px; font-size: 12.5px; text-transform: uppercase; letter-spacing: .04em; }}
      .toc-item {{
        display: flex; align-items: center; gap: 8px; text-decoration: none; color: inherit;
        padding: 5px 8px; border-radius: 6px; background: #f8fafc; border: 1px solid #e2e8f0;
      }}
      .toc-num {{ font-weight: 700; color: {primary}; min-width: 26px; }}
      .toc-title {{ font-weight: 500; }}
      .toc-cat {{ font-size: 10.5px; color: #64748b; background: #fff; padding: 1px 7px; border-radius: 999px; border: 1px solid #e2e8f0; }}
      .toc-pg {{ font-size: 12px; font-weight: 700; min-width: 24px; text-align: right; }}
      {variant_css.get(var, '')}
    """

    html_out = f"""
    <section class="section-card toc-section">
      <div class="toc-hdr">
        <h2>{toc_title}</h2>
        <span>{toc_subtitle}</span>
      </div>
      {body_html}
    </section>
    """
    return css, html_out


def render_template_preview_html(
    kind: str,
    template_id: str,
    software_name: str = "Enterprise Software",
    software_name_bn: str = "এন্টারপ্রাইজ সফটওয়্যার",
    organization: str = "Your Organization",
    author: str = "Documentation Team",
    version: str = "v1.0",
    accent_color: str = "",
    font_family: str = "Inter",
) -> str:
    """Render a standalone crisp preview HTML page for any Cover Design (50) or TOC Style (10)."""
    if kind == "cover":
        spec = get_cover_design(template_id)
        title_block = (
            f'<div class="cover-titles side-by-side">'
            f'<div><span class="lang-pill">EN</span><h1>{_esc(software_name)}</h1><p class="cover-sub">Comprehensive Software User Manual</p></div>'
            f'<div><span class="lang-pill">বাংলা</span><h1 class="bn-font">{_esc(software_name_bn)}</h1><p class="cover-sub bn-font">ব্যবহারকারী নির্দেশিকা</p></div>'
            f'</div>'
        )
        meta = [
            ("Organization / প্রতিষ্ঠান", _esc(organization)),
            ("Prepared By / প্রস্তুতকারক", _esc(author)),
            ("Documented Screens", "48"),
            ("Design", _esc(spec["name"])),
        ]
        css, body_html = render_cover_css_and_html(
            cover_id=template_id,
            badge_txt=_esc(f"OFFICIAL USER MANUAL • {version}"),
            logo_html="",
            title_block_html=title_block,
            meta_items=meta,
            page_break_after=False,
        )
        extra_css = (
            ".cover-page { min-height: 460px !important; margin: 0 !important; padding: 26px 26px !important; } "
            ".cover-page h1 { font-size: 21px !important; } "
            ".cov-main-col { padding: 24px 20px !important; } .cov-spine { padding: 22px 14px !important; } "
            ".cov-banded-hero { padding: 22px 24px 16px !important; } .cov-banded-body { padding: 22px 24px !important; }"
        )
    else:
        spec = get_toc_template(template_id)
        primary = accent_color or "#1d4ed8"
        sample_entries = [
            {"id": "s1", "group": "Authentication & Access", "num": "01", "label": "System Login Panel / লগইন প্যানেল", "cat": "", "page_num": "1"},
            {"id": "s2", "group": "Overview & Analytics", "num": "02", "label": "Executive Dashboard / মূল ড্যাশবোর্ড", "cat": "", "page_num": "2"},
            {"id": "s3", "group": "Records & Management", "num": "03", "label": "Customer Directory / গ্রাহক তালিকা", "cat": "", "page_num": "4"},
            {"id": "s4", "group": "Data Entry & Forms", "num": "04", "label": "Create New Invoice / নতুন ইনভয়েস", "cat": "", "page_num": "6"},
            {"id": "s5", "group": "System Administration", "num": "05", "label": "User Roles & Access / ব্যবহারকারী অনুমতি", "cat": "", "page_num": "8"},
        ]
        css, body_html = render_toc_css_and_html(
            toc_id=template_id,
            toc_title="Table of Contents / সূচিপত্র",
            toc_subtitle=_esc(spec["name"]),
            entries=sample_entries,
            primary=primary,
            soft="#eff6ff",
            border="#bfdbfe",
            dark="#0f172a",
            page_break_before=False,
            page_break_after=False,
        )
        extra_css = ".section-card { background: #fff; border: 1px solid #cbd5e1; border-radius: 12px; padding: 16px 20px; }"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 12px; background: #f8fafc; color: #1e293b;
    font-family: '{_esc(font_family)}', 'Noto Sans Bengali', 'Nirmala UI', 'Segoe UI', sans-serif; font-size: 12.5px;
  }}
  {css}
  {extra_css}
</style>
</head>
<body>{body_html}</body>
</html>"""
