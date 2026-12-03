"""Smart UI screenshot annotator supporting Round Badges, Directional Arrows,
Comment Callout Boxes, and Well-Shaped Diagram Framing.

Uses Playwright SVG/HTML rendering for crisp vector arrows, rounded highlights,
and flawless Bangla + English Unicode comment boxes, with a fast Pillow fallback.
"""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont
Image.MAX_IMAGE_PIXELS = None
from playwright.async_api import Browser

from .models import (
    DetailLevel,
    LanguageMode,
    ManualFilterConfig,
    MarkupStyle,
    PageCapture,
    UIElementInfo,
)

CATEGORY_COLORS_HEX: Dict[str, str] = {
    "navigation": "#2563eb",
    "button": "#dc2626",
    "input": "#059669",
    "select": "#7c3aed",
    "search": "#d97706",
    "table": "#0891b2",
    "tab": "#db2777",
    "alert": "#ea580c",
    "link": "#4f46e5",
    "card": "#475569",
}

CATEGORY_COLORS_RGB: Dict[str, Tuple[int, int, int]] = {
    "navigation": (37, 99, 235),
    "button": (220, 38, 38),
    "input": (5, 150, 105),
    "select": (124, 58, 237),
    "search": (217, 119, 6),
    "table": (8, 145, 178),
    "tab": (219, 39, 119),
    "alert": (234, 88, 12),
    "link": (79, 70, 229),
    "card": (71, 85, 105),
}


def _load_font(size: int = 15) -> ImageFont.ImageFont:
    for path in ("C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/arial.ttf"):
        try:
            return ImageFont.truetype(path, size=size)
        except Exception:
            continue
    return ImageFont.load_default()


def _filter_elements(elements: List[UIElementInfo], selected_types: Optional[List[str]] = None) -> List[UIElementInfo]:
    type_set = set(selected_types or [])
    result = []
    for el in elements:
        if not el.included:
            continue
        if type_set and el.element_type not in type_set:
            continue
        result.append(el)
    return result


def select_page_display_ui(
    page: PageCapture,
    page_by_id: Optional[Dict[str, PageCapture]] = None,
    selected_element_types: Optional[List[str]] = None,
    seen_chrome_counts: Optional[Dict[Tuple[str, str], int]] = None,
    is_summary: bool = False,
    max_y_css: Optional[float] = None,
) -> Tuple[List[UIElementInfo], Dict[int, int]]:
    """Return deduplicated display UI elements ordered top-to-bottom plus sequential 1..N map keyed by id(el)/el.index.

    Keeping one canonical ordering guarantees every numbered badge on screenshots matches the manual table 1-to-1.
    """
    filtered = _filter_elements(page.ui_elements, selected_element_types)
    seen_local: set = set()
    active_ui: List[UIElementInfo] = []
    for el in filtered:
        k = (el.label.strip().lower(), el.element_type)
        if k in seen_local:
            continue
        seen_local.add(k)
        active_ui.append(el)

    if page.parent_page_id and page_by_id and page.parent_page_id in page_by_id:
        parent = page_by_id[page.parent_page_id]
        parent_keys = {
            (el.label.strip().lower(), el.element_type)
            for el in parent.ui_elements
            if el.included
        }
        diff_ui = [
            el for el in active_ui
            if (el.label.strip().lower(), el.element_type) not in parent_keys
        ]
        if diff_ui:
            active_ui = diff_ui

    if seen_chrome_counts is not None:
        if is_summary and active_ui:
            unique_ui = [
                el for el in active_ui
                if not (
                    el.element_type == "navigation"
                    and seen_chrome_counts.get((el.label.strip().lower(), el.element_type), 0) >= 1
                )
            ]
            active_ui_out = unique_ui if unique_ui else active_ui
        else:
            active_ui_out = active_ui
        for el in active_ui:
            if el.element_type in ("navigation", "link"):
                k = (el.label.strip().lower(), el.element_type)
                seen_chrome_counts[k] = seen_chrome_counts.get(k, 0) + 1
        active_ui = active_ui_out

    # Sort on-viewport elements first (top-to-bottom, left-to-right), then off-viewport/no-bbox elements
    def _sort_key(el: UIElementInfo) -> Tuple[int, float, float, int]:
        has_box = el.bbox is not None and el.bbox.width > 4 and el.bbox.height > 4
        if not has_box:
            return (2, 1e9, 1e9, el.index)
        y = float(el.bbox.y)
        x = float(el.bbox.x)
        on_fold = 0 if (max_y_css is None or y < max_y_css - 10) else 1
        return (on_fold, y, x, el.index)

    ordered = sorted(active_ui, key=_sort_key)
    disp_nums = {el.index: seq for seq, el in enumerate(ordered, 1)}
    return ordered, disp_nums


def _place_non_overlapping_badge(
    ex: float,
    ey: float,
    ew: float,
    eh: float,
    frame_w: float,
    frame_h: float,
    occupied: List[Tuple[float, float, float, float]],
    radius: float = 13.5,
) -> Tuple[float, float]:
    """Choose a crisp non-overlapping circular badge anchor just outside/on the corner of a target element."""
    pad = radius + 3.0
    candidates = [
        (ex - 4, ey - 4),
        (ex + ew + 4, ey - 4),
        (ex - 14, ey + eh * 0.5),
        (ex - 4, ey + eh + 4),
        (ex + ew + 4, ey + eh + 4),
        (ex + ew * 0.5, ey - 12),
        (ex + 12, ey + 12),
    ]
    for cx_raw, cy_raw in candidates:
        cx = max(pad, min(frame_w - pad, cx_raw))
        cy = max(pad, min(frame_h - pad, cy_raw))
        rect = (cx - radius - 2, cy - radius - 2, cx + radius + 2, cy + radius + 2)
        if not any(
            not (rect[2] < ox1 or rect[0] > ox2 or rect[3] < oy1 or rect[1] > oy2)
            for ox1, oy1, ox2, oy2 in occupied
        ):
            occupied.append(rect)
            return cx, cy
    cx = max(pad, min(frame_w - pad, ex))
    cy = max(pad, min(frame_h - pad, ey))
    occupied.append((cx - radius - 2, cy - radius - 2, cx + radius + 2, cy + radius + 2))
    return cx, cy


def annotate_screenshot(
    clean_path: Path,
    annotated_path: Path,
    ui_elements: List[UIElementInfo],
    scale: float = 1.0,
    markup_style: MarkupStyle = MarkupStyle.ROUND_CIRCLES_INSIDE,
    selected_element_types: Optional[List[str]] = None,
    crop_tall: bool = False,
    ordered_elements: Optional[List[UIElementInfo]] = None,
    display_numbers: Optional[Dict[int, int]] = None,
) -> bool:
    """Fast Pillow diagram renderer: draws smart round circles/halos, leader ticks, and numbered badges inside the image."""
    if not clean_path.exists():
        return False

    img = Image.open(clean_path).convert("RGBA")
    if crop_tall:
        max_crop_h = int(img.width * 0.78)
        if img.height > max_crop_h:
            img = img.crop((0, 0, img.width, max_crop_h))
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    badge_radius = max(14, int(14 * scale)) if scale > 1.2 else 14
    font = _load_font(max(13, int(13 * max(1.0, scale * 0.85))))

    img_w, img_h = img.size
    occupied: List[Tuple[float, float, float, float]] = []
    use_box = markup_style == MarkupStyle.HIGHLIGHT_BOX
    is_circles_inside = markup_style == MarkupStyle.ROUND_CIRCLES_INSIDE

    elems_to_draw = ordered_elements if ordered_elements is not None else _filter_elements(ui_elements, selected_element_types)
    drawn = 0
    for elem in elems_to_draw:
        if drawn >= 24:
            break
        if not elem.bbox:
            continue
        x1 = max(2, min(img_w - 4, int(elem.bbox.x * scale)))
        y1 = max(2, min(img_h - 4, int(elem.bbox.y * scale)))
        x2 = max(x1 + 4, min(img_w - 2, int((elem.bbox.x + elem.bbox.width) * scale)))
        y2 = max(y1 + 4, min(img_h - 2, int((elem.bbox.y + elem.bbox.height) * scale)))
        ew, eh = x2 - x1, y2 - y1
        if ew < 8 or eh < 8 or y1 > img_h - 8:
            continue
        drawn += 1

        disp_num = display_numbers.get(elem.index, elem.index) if display_numbers is not None else elem.index
        color = CATEGORY_COLORS_RGB.get(elem.element_type, (37, 99, 235))
        stroke_w = max(3, int(3 * scale * 0.85))
        halo_w = stroke_w + 2
        if not use_box and ew < int(150 * scale) and eh < int(95 * scale):
            ecx, ecy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            rad = max(ew, eh) / 2.0 + 8 * scale
            draw.ellipse([ecx - rad - 2, ecy - rad - 2, ecx + rad + 2, ecy + rad + 2], outline=(255, 255, 255, 230), width=halo_w)
            draw.ellipse([ecx - rad, ecy - rad, ecx + rad, ecy + rad], fill=(*color, 26), outline=(*color, 240), width=stroke_w)
        else:
            radius_px = int((4 if use_box else 18) * max(1.0, scale * 0.8))
            draw.rounded_rectangle([x1 - 4, y1 - 4, x2 + 4, y2 + 4], radius=radius_px, fill=(*color, 22), outline=(*color, 235), width=stroke_w)

        cx, cy = _place_non_overlapping_badge(x1, y1, ew, eh, img_w, img_h, occupied, radius=badge_radius)
        if is_circles_inside:
            tx = max(x1, min(x2, cx))
            ty = max(y1, min(y2, cy))
            draw.line([(cx, cy), (tx, ty)], fill=(*color, 210), width=max(2, int(2 * scale * 0.8)))
        draw.ellipse([cx - badge_radius - 3, cy - badge_radius - 3, cx + badge_radius + 3, cy + badge_radius + 3], fill=(255, 255, 255, 250), outline=(*color, 255), width=max(2, int(2 * scale * 0.7)))
        draw.ellipse([cx - badge_radius, cy - badge_radius, cx + badge_radius, cy + badge_radius], fill=(*color, 255))
        num_text = str(disp_num)
        tb = draw.textbbox((0, 0), num_text, font=font)
        draw.text((cx - (tb[2] - tb[0]) / 2, cy - (tb[3] - tb[1]) / 2 - 1), num_text, fill=(255, 255, 255, 255), font=font)

    combined = Image.alpha_composite(img, overlay).convert("RGB")
    annotated_path.parent.mkdir(parents=True, exist_ok=True)
    combined.save(annotated_path, format="PNG", compress_level=1)
    return True


def _short_comment(el: UIElementInfo, lang_mode: LanguageMode) -> str:
    en = el.description_en or f"{el.label} ({el.element_type})"
    bn = el.description_bn or el.label
    if len(en) > 105:
        en = en[:102].rstrip() + "..."
    if len(bn) > 115:
        bn = bn[:112].rstrip() + "..."
    if lang_mode == LanguageMode.ENGLISH_ONLY:
        return f"<div class='c-en'>{html.escape(en)}</div>"
    if lang_mode == LanguageMode.BANGLA_ONLY:
        return f"<div class='c-bn'>{html.escape(bn)}</div>"
    return f"<div class='c-en'>{html.escape(en)}</div><div class='c-bn'>{html.escape(bn)}</div>"


def build_diagram_html(
    clean_path: Path,
    page_capture: PageCapture,
    markup_style: MarkupStyle,
    lang_mode: LanguageMode,
    selected_element_types: Optional[List[str]] = None,
    ordered_elements: Optional[List[UIElementInfo]] = None,
    display_numbers: Optional[Dict[int, int]] = None,
) -> Optional[str]:
    """Generate a perfectly shaped HTML+SVG diagram with Round rings, Arrows, and Comment Boxes."""
    if not clean_path.exists():
        return None

    with Image.open(clean_path) as im:
        orig_w, orig_h = im.size

    # Frame tall captures cleanly via .shot-frame CSS clipping — no slow PIL crop/Base64 copy needed
    max_crop_h = int(orig_w * 0.78)
    cropped = orig_h > max_crop_h
    disp_orig_h = min(orig_h, max_crop_h)
    clean_uri = clean_path.resolve().as_uri()

    # Target display width for the UI frame inside the diagram (HiDPI CSS-aligned)
    css_w = page_capture.viewport_css_width or orig_w
    dpr = orig_w / max(1, css_w)
    css_disp_h = disp_orig_h / max(0.5, dpr)

    frame_w = 1360
    scale = frame_w / max(1, css_w)
    frame_h = max(360, int(disp_orig_h * (frame_w / max(1, orig_w))))

    show_comments = markup_style in (MarkupStyle.ROUND_ARROW_COMMENT, MarkupStyle.ARROW_COMMENT)
    show_round = markup_style in (
        MarkupStyle.ROUND_CIRCLES_INSIDE,
        MarkupStyle.ROUND_ARROW_COMMENT,
        MarkupStyle.ROUND_BADGES,
    )
    is_circles_inside = markup_style == MarkupStyle.ROUND_CIRCLES_INSIDE
    show_arrows = markup_style in (MarkupStyle.ROUND_ARROW_COMMENT, MarkupStyle.ARROW_COMMENT)
    show_box = markup_style == MarkupStyle.HIGHLIGHT_BOX

    max_callouts = 22 if not show_comments else 16
    base_elems = ordered_elements if ordered_elements is not None else _filter_elements(page_capture.ui_elements, selected_element_types)
    active_elems = [
        el for el in base_elems
        if el.bbox and el.bbox.width > 4 and el.bbox.height > 4 and (el.bbox.y < css_disp_h - 10)
    ][:max_callouts]

    callout_col_w = 435 if (show_comments and active_elems) else 0
    gap_w = 64 if (show_comments and active_elems) else 0
    pad = 10 if is_circles_inside else 22
    total_w = pad + frame_w + gap_w + callout_col_w + pad

    # Keep sequential order aligned 1..N with the callout table (already sorted when ordered_elements is provided)
    cards_html: List[str] = []
    sorted_elems = (
        active_elems
        if ordered_elements is not None
        else sorted(active_elems, key=lambda e: (e.bbox.y if e.bbox else 0, e.bbox.x if e.bbox else 0, e.index))
    )
    if display_numbers is None:
        display_numbers = {el.index: seq for seq, el in enumerate(sorted_elems, 1)}

    is_bi = lang_mode in (LanguageMode.BILINGUAL_SIDE_BY_SIDE, LanguageMode.BILINGUAL_SEQUENTIAL)
    n_cards = len(sorted_elems)
    if is_bi:
        card_h_est = 72 if n_cards <= 7 else (62 if n_cards <= 11 else 54)
    else:
        card_h_est = 54 if n_cards <= 8 else (46 if n_cards <= 12 else 40)
    card_gap = 7 if n_cards <= 11 else 5
    total_cards_h = n_cards * (card_h_est + card_gap) if show_comments else 0
    canvas_body_h = max(frame_h, total_cards_h + 6)

    svg_shapes: List[str] = []
    svg_defs: List[str] = []
    occupied_badges: List[Tuple[float, float, float, float]] = []

    for idx_pos, el in enumerate(sorted_elems):
        color = CATEGORY_COLORS_HEX.get(el.element_type, "#2563eb")
        b = el.bbox
        ex = max(4, min(frame_w - 8, b.x * scale))
        ey = max(4, min(frame_h - 8, b.y * scale))
        ew = max(18, min(frame_w - ex - 4, b.width * scale))
        eh = max(18, min(frame_h - ey - 4, b.height * scale))
        ecx = ex + ew / 2
        ecy = ey + eh / 2

        marker_id = f"arr_{el.index}"
        svg_defs.append(
            f'<marker id="{marker_id}" markerWidth="11" markerHeight="11" refX="8" refY="4" orient="auto">'
            f'<path d="M 0 0.5 L 9.5 4 L 0 7.5 L 2 4 Z" fill="{color}"/></marker>'
        )

        # Draw smart highlight around UI element
        if show_round:
            if is_circles_inside and ew < 150 and eh < 95:
                r = max(ew, eh) / 2 + 8
                svg_shapes.append(
                    f'<circle cx="{ecx:.1f}" cy="{ecy:.1f}" r="{r:.1f}" fill="none" stroke="#ffffff" stroke-width="5.5" opacity="0.9"/>'
                    f'<circle cx="{ecx:.1f}" cy="{ecy:.1f}" r="{r:.1f}" fill="{color}1a" stroke="{color}" stroke-width="3"/>'
                )
            elif ew < 95 and eh < 70:
                r = max(ew, eh) / 2 + 7
                svg_shapes.append(
                    f'<circle cx="{ecx:.1f}" cy="{ecy:.1f}" r="{r:.1f}" fill="none" stroke="#ffffff" stroke-width="4.5" opacity="0.85"/>'
                    f'<circle cx="{ecx:.1f}" cy="{ecy:.1f}" r="{r:.1f}" fill="{color}18" stroke="{color}" stroke-width="2.6"/>'
                )
            else:
                rx_rad = 18 if is_circles_inside else 14
                svg_shapes.append(
                    f'<rect x="{ex - 4:.1f}" y="{ey - 4:.1f}" width="{ew + 8:.1f}" height="{eh + 8:.1f}" '
                    f'rx="{rx_rad}" ry="{rx_rad}" fill="none" stroke="#ffffff" stroke-width="5" opacity="0.85"/>'
                    f'<rect x="{ex - 4:.1f}" y="{ey - 4:.1f}" width="{ew + 8:.1f}" height="{eh + 8:.1f}" '
                    f'rx="{rx_rad}" ry="{rx_rad}" fill="{color}14" stroke="{color}" stroke-width="2.8"/>'
                )
        elif show_box:
            svg_shapes.append(
                f'<rect x="{ex:.1f}" y="{ey:.1f}" width="{ew:.1f}" height="{eh:.1f}" '
                f'rx="5" ry="5" fill="{color}18" stroke="{color}" stroke-width="2.8"/>'
            )
        elif show_arrows:
            svg_shapes.append(
                f'<rect x="{ex - 3:.1f}" y="{ey - 3:.1f}" width="{ew + 6:.1f}" height="{eh + 6:.1f}" '
                f'rx="8" ry="8" fill="{color}12" stroke="{color}" stroke-width="2.4" stroke-dasharray="5 3"/>'
                f'<circle cx="{ex + ew:.1f}" cy="{ecy:.1f}" r="6.5" fill="{color}" stroke="#fff" stroke-width="2.4"/>'
            )

        disp_num = display_numbers.get(el.index, el.index)

        # Collision-free numbered round circle badge anchored smartly near element
        if show_round or show_box or show_arrows:
            badge_r = 14.0 if is_circles_inside else 13.0
            bx, by = _place_non_overlapping_badge(ex, ey, ew, eh, frame_w, frame_h, occupied_badges, radius=badge_r)
            if is_circles_inside:
                tx = max(ex, min(ex + ew, bx))
                ty = max(ey, min(ey + eh, by))
                svg_shapes.append(
                    f'<line x1="{bx:.1f}" y1="{by:.1f}" x2="{tx:.1f}" y2="{ty:.1f}" stroke="{color}" stroke-width="2" opacity="0.8"/>'
                )
            svg_shapes.append(
                f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{badge_r + 2.2:.1f}" fill="#ffffff" stroke="{color}" stroke-width="2.4"/>'
                f'<circle cx="{bx:.1f}" cy="{by:.1f}" r="{badge_r:.1f}" fill="{color}"/>'
                f'<text x="{bx:.1f}" y="{by + 4.5:.1f}" text-anchor="middle" fill="#ffffff" '
                f'font-size="12.5" font-weight="800" font-family="Inter, Segoe UI, sans-serif">{disp_num}</text>'
            )

        if show_comments:
            card_top = idx_pos * (card_h_est + card_gap)
            target_y = card_top + card_h_est * 0.48
            target_x = frame_w + gap_w - 6
            start_x = min(frame_w - 2, ex + ew + 4)
            start_y = ecy
            c1x = start_x + (target_x - start_x) * 0.45
            c2x = start_x + (target_x - start_x) * 0.65
            d_path = f"M {start_x:.1f} {start_y:.1f} C {c1x:.1f} {start_y:.1f}, {c2x:.1f} {target_y:.1f}, {target_x:.1f} {target_y:.1f}"
            svg_shapes.append(
                f'<path d="{d_path}" fill="none" stroke="#ffffff" stroke-width="5.2" stroke-linecap="round" opacity="0.88"/>'
                f'<path d="{d_path}" fill="none" stroke="{color}" stroke-width="2.5" stroke-linecap="round" marker-end="url(#{marker_id})" opacity="0.96"/>'
            )
            cards_html.append(f"""
            <div class="comment-card" style="height:{card_h_est}px; border-left: 5px solid {color};">
              <div class="cc-head">
                <span class="cc-badge" style="background:{color};">{disp_num}</span>
                <span class="cc-title">{html.escape(el.label)}</span>
                <span class="cc-type">{html.escape(el.element_type)}</span>
              </div>
              <div class="cc-body">{_short_comment(el, lang_mode)}</div>
            </div>
            """)

    cards_col_html = f'<div class="callout-col">{"".join(cards_html)}</div>' if (show_comments and active_elems) else ""
    crop_note = "<div class='crop-pill'>Viewport Focus Frame</div>" if cropped else ""
    diag_hdr_html = "" if is_circles_inside else (
        f'<div class="diag-header"><span>{html.escape(page_capture.h1_title or page_capture.page_title)} • '
        f'{html.escape(page_capture.state_label)}</span>{crop_note}</div>'
    )

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8"/>
<style>
  * {{ box-sizing: border-box; }}
  body {{
    margin: 0; padding: 0; background: transparent;
    font-family: 'Inter', 'Noto Sans Bengali', 'Nirmala UI', 'Vrinda', sans-serif;
  }}
  #diagramRoot {{
    width: {total_w}px;
    padding: {pad}px;
    background: linear-gradient(135deg, #f8fafc 0%, #eef2ff 100%);
    border: 1px solid #cbd5e1;
    border-radius: 16px;
    position: relative;
  }}
  .diag-header {{
    display: flex; justify-content: space-between; align-items: center;
    margin-bottom: 12px; font-size: 12px; color: #475569; font-weight: 700;
  }}
  .crop-pill {{
    background: #e0e7ff; color: #3730a3; padding: 2px 9px; border-radius: 999px; font-size: 11px;
  }}
  .stage {{
    position: relative;
    display: flex;
    align-items: flex-start;
    min-height: {canvas_body_h}px;
  }}
  .shot-frame {{
    width: {frame_w}px;
    height: {frame_h}px;
    border-radius: 12px;
    overflow: hidden;
    border: 1px solid #94a3b8;
    box-shadow: 0 10px 26px rgba(15, 23, 42, 0.12);
    background: #fff;
    flex-shrink: 0;
  }}
  .shot-frame img {{
    width: 100%; height: 100%; object-fit: cover; object-position: top left; display: block;
  }}
  .overlay-svg {{
    position: absolute;
    left: 0; top: 0;
    width: {frame_w + gap_w}px;
    height: {canvas_body_h}px;
    pointer-events: none;
    overflow: visible;
  }}
  .callout-col {{
    margin-left: {gap_w}px;
    width: {callout_col_w}px;
    display: flex;
    flex-direction: column;
    gap: {card_gap}px;
    flex-shrink: 0;
  }}
  .comment-card {{
    background: rgba(255, 255, 255, 0.96);
    border: 1px solid #cbd5e1;
    border-radius: 11px;
    padding: 7px 11px;
    box-shadow: 0 4px 14px rgba(15, 23, 42, 0.08);
    overflow: hidden;
    display: flex;
    flex-direction: column;
    justify-content: center;
  }}
  .cc-head {{ display: flex; align-items: center; gap: 7px; margin-bottom: 3px; }}
  .cc-badge {{
    width: 20px; height: 20px; border-radius: 50%; color: #fff;
    display: inline-flex; align-items: center; justify-content: center;
    font-size: 11px; font-weight: 800; flex-shrink: 0;
  }}
  .cc-title {{ font-weight: 700; font-size: 12px; color: #0f172a; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; flex: 1; }}
  .cc-type {{ font-size: 10px; text-transform: uppercase; color: #64748b; background: #f1f5f9; padding: 1px 6px; border-radius: 4px; }}
  .cc-body {{ font-size: 11px; line-height: 1.42; color: #334155; }}
  .c-bn {{ color: #0f766e; font-family: 'Noto Sans Bengali', 'Nirmala UI', sans-serif; margin-top: 2px; }}
</style>
</head>
<body>
  <div id="diagramRoot">
    {diag_hdr_html}
    <div class="stage">
      <div class="shot-frame">
        <img src="{clean_uri}" alt="UI"/>
      </div>
      <svg class="overlay-svg" viewBox="0 0 {frame_w + gap_w} {canvas_body_h}">
        <defs>{"".join(svg_defs)}</defs>
        {"".join(svg_shapes)}
      </svg>
      {cards_col_html}
    </div>
  </div>
</body>
</html>"""


async def render_annotated_diagrams_batch(
    pages: List[PageCapture],
    project_dir: Path,
    cfg: ManualFilterConfig,
    browser: Optional[Browser] = None,
) -> int:
    """Render high-DPI vector annotated PNGs rapidly across threads (non-comment modes) or Playwright tabs."""
    import asyncio
    from concurrent.futures import ThreadPoolExecutor
    from .browser_engine import launch_browser_with_fallback, run_with_proactor_loop
    from playwright.async_api import async_playwright

    work_items = [
        p for p in sorted(pages, key=lambda x: x.order_index)
        if p.screenshot_clean_rel and (project_dir / p.screenshot_clean_rel).exists()
    ]
    if not work_items:
        return 0

    is_summary = getattr(cfg, "detail_level", DetailLevel.DETAILED) == DetailLevel.SUMMARY
    page_by_id = {p.id: p for p in pages}
    seen_chrome_counts: Dict[Tuple[str, str], int] = {}
    display_plan: Dict[str, Tuple[List[UIElementInfo], Dict[int, int]]] = {}
    for p in work_items:
        max_y = float((p.viewport_css_width or 1440) * 0.78)
        display_plan[p.id] = select_page_display_ui(
            page=p,
            page_by_id=page_by_id,
            selected_element_types=cfg.selected_element_types,
            seen_chrome_counts=seen_chrome_counts if p.included else None,
            is_summary=is_summary,
            max_y_css=max_y,
        )

    # Fast native multi-threaded renderer for shapes-only modes (no side comment boxes/SVG arrows)
    if cfg.markup_style in (
        MarkupStyle.ROUND_CIRCLES_INSIDE,
        MarkupStyle.ROUND_BADGES,
        MarkupStyle.HIGHLIGHT_BOX,
    ):
        def _render_one_fast(p: PageCapture) -> int:
            clean_path = project_dir / p.screenshot_clean_rel
            annot_rel = p.screenshot_annotated_rel or f"screenshots/{p.id}_annotated.png"
            annot_path = project_dir / annot_rel
            with Image.open(clean_path) as im:
                css_w = p.viewport_css_width or im.width
                scale = im.width / max(1, css_w)
                if im.width < 2000:
                    scale = max(scale, 1.0)
            ordered_ui, disp_nums = display_plan.get(p.id, (None, None))
            ok = annotate_screenshot(
                clean_path=clean_path,
                annotated_path=annot_path,
                ui_elements=p.ui_elements,
                scale=scale,
                markup_style=cfg.markup_style,
                selected_element_types=cfg.selected_element_types,
                crop_tall=True,
                ordered_elements=ordered_ui,
                display_numbers=disp_nums,
            )
            if ok:
                p.screenshot_annotated_rel = annot_rel
                return 1
            return 0

        def _run_pool() -> int:
            with ThreadPoolExecutor(max_workers=min(6, max(1, len(work_items)))) as pool:
                return sum(pool.map(_render_one_fast, work_items))

        return await asyncio.to_thread(_run_pool)

    async def _run_batch(active_browser: Optional[Browser]) -> int:
        own_pw = None
        own_browser = None
        try:
            if active_browser is None:
                own_pw = await async_playwright().start()
                own_browser = await launch_browser_with_fallback(own_pw, channel="auto", headless=True)
                target_browser = own_browser
            else:
                target_browser = active_browser

            num_workers = min(6, max(1, len(work_items)))
            queue: asyncio.Queue[PageCapture] = asyncio.Queue()
            for item in work_items:
                queue.put_nowait(item)

            async def _worker(worker_idx: int) -> int:
                done_cnt = 0
                diag_page = await target_browser.new_page(viewport={"width": 1960, "height": 1400}, device_scale_factor=1.6)
                tmp_html = project_dir / "screenshots" / f".diag_tmp_{worker_idx}.html"
                tmp_html.parent.mkdir(parents=True, exist_ok=True)
                try:
                    while not queue.empty():
                        try:
                            p = queue.get_nowait()
                        except asyncio.QueueEmpty:
                            break
                        clean_path = project_dir / p.screenshot_clean_rel
                        annot_rel = p.screenshot_annotated_rel or f"screenshots/{p.id}_annotated.png"
                        annot_path = project_dir / annot_rel
                        ordered_ui, disp_nums = display_plan.get(p.id, (None, None))
                        html_str = build_diagram_html(
                            clean_path=clean_path,
                            page_capture=p,
                            markup_style=cfg.markup_style,
                            lang_mode=cfg.language_mode,
                            selected_element_types=cfg.selected_element_types,
                            ordered_elements=ordered_ui,
                            display_numbers=disp_nums,
                        )
                        if not html_str:
                            continue
                        tmp_html.write_text(html_str, encoding="utf-8")
                        await diag_page.goto(tmp_html.resolve().as_uri(), wait_until="load")
                        root_loc = diag_page.locator("#diagramRoot")
                        annot_path.parent.mkdir(parents=True, exist_ok=True)
                        await root_loc.screenshot(path=str(annot_path))
                        p.screenshot_annotated_rel = annot_rel
                        done_cnt += 1
                finally:
                    await diag_page.close()
                    tmp_html.unlink(missing_ok=True)
                return done_cnt

            counts = await asyncio.gather(*[_worker(wi) for wi in range(num_workers)])
            return sum(counts)
        finally:
            if own_browser is not None:
                await own_browser.close()
            if own_pw is not None:
                await own_pw.stop()

    if browser is None:
        return await run_with_proactor_loop(lambda: _run_batch(None))
    return await _run_batch(browser)
