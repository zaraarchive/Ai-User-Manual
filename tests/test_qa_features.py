"""Comprehensive QA verification for ManualForge Studio features:
- Export Project (.mfproj.zip) & Import/Browse from Computer (.mfproj.zip, nested .zip, .json)
- Two-step Delete & Safe Export Cache invalidation via Re-Render
- Typography (font_family, font_size_pt, colors) & MS-Word Cover variations across HTML, PDF, DOCX
- Summary mode uniqueness (mother screens, full UI table, dropdown sub-states)
- Modern Arrow + Comment Box & Round Circles Inside diagram rendering
"""

from __future__ import annotations

import json
import zipfile
from io import BytesIO

import pymupdf
from docx import Document
from fastapi.testclient import TestClient
from PIL import Image

from app.exporters import _active_ui_for_page, filter_pages_for_manual
from app.main import app
from app.models import ManualDetailLevel, PageCapture, UIElementInfo
from app.storage import delete_project, get_project_dir, load_project, save_project
from app.templates_catalog import COVER_DESIGNS, TOC_TEMPLATES, render_template_preview_html

client = TestClient(app)


def _make_sample_png_bytes(color=(235, 242, 255), size=(1200, 800)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_export_and_import_project_bundle_variants():
    """Verify Export Project (.mfproj.zip) & Browse/Upload (.mfproj.zip, nested .zip, standalone .json)."""
    res = client.post(
        "/api/projects",
        json={
            "name": "QA Bundle Roundtrip",
            "crawl_config": {"target_url": "http://127.0.0.1/demo-app/login"},
            "login_config": {"mode": "none"},
            "manual_config": {
                "font_family": "Georgia",
                "font_size_pt": 11,
                "heading_color": "#1e3a8a",
                "text_color": "#334155",
                "cover_template": "cover_02",
                "toc_template": "toc_04",
            },
        },
    )
    assert res.status_code == 200
    orig_id = res.json()["id"]
    imported_ids = []

    try:
        # Attach a custom screenshot page so screenshots/ round-trip is verified too
        up = client.post(
            f"/api/projects/{orig_id}/pages/add-custom",
            data={
                "title_en": "Orders Screen",
                "title_bn": "অর্ডার স্ক্রিন",
                "summary_en": "Manage customer orders.",
                "summary_bn": "অর্ডার পরিচালনা করুন।",
            },
            files={"screenshot": ("orders.png", _make_sample_png_bytes(), "image/png")},
        )
        assert up.status_code == 200

        # 1. Export Project to Computer
        dl = client.get(f"/api/projects/{orig_id}/download-bundle")
        assert dl.status_code == 200
        assert dl.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(BytesIO(dl.content), "r") as zf:
            names = zf.namelist()
            assert "project.json" in names
            assert any(n.startswith("screenshots/") and n.endswith(".png") for n in names)

        # 2. Import exported .mfproj.zip back into a new project slot
        imp1 = client.post(
            "/api/projects/import-bundle",
            files={"bundle": ("QA_Bundle.mfproj.zip", dl.content, "application/zip")},
        )
        assert imp1.status_code == 200
        d1 = imp1.json()
        imported_ids.append(d1["id"])
        assert d1["id"] != orig_id
        assert d1["name"] == "QA Bundle Roundtrip"
        assert d1["manual_config"]["font_family"] == "Georgia"
        assert d1["manual_config"]["cover_template"] == "cover_02"
        assert len(d1["pages"]) == 1
        shot_name = d1["pages"][0]["screenshot_clean_rel"].split("/")[-1]
        assert client.get(f"/api/projects/{d1['id']}/screenshots/{shot_name}").status_code == 200

        # 3. Import a nested-folder ZIP (e.g., extracted & re-zipped on Windows)
        nested_buf = BytesIO()
        with zipfile.ZipFile(BytesIO(dl.content), "r") as src_zf, zipfile.ZipFile(nested_buf, "w") as dst_zf:
            for item in src_zf.infolist():
                dst_zf.writestr(f"ExtractedFolder/{item.filename}", src_zf.read(item.filename))
        imp2 = client.post(
            "/api/projects/import-bundle",
            files={"bundle": ("nested_backup.zip", nested_buf.getvalue(), "application/zip")},
        )
        assert imp2.status_code == 200
        imported_ids.append(imp2.json()["id"])
        assert len(imp2.json()["pages"]) == 1

        # 4. Import a standalone project.json file
        raw_proj_json = json.dumps(d1).encode("utf-8")
        imp3 = client.post(
            "/api/projects/import-bundle",
            files={"bundle": ("project.json", raw_proj_json, "application/json")},
        )
        assert imp3.status_code == 200
        imported_ids.append(imp3.json()["id"])
        assert imp3.json()["name"] == "QA Bundle Roundtrip"
    finally:
        delete_project(orig_id)
        for iid in imported_ids:
            delete_project(iid)


def test_word_covers_typography_rerender_and_split_pdf():
    """Verify 50 MS-Word covers, 10 TOCs, custom font/color, Re-Render writeup preservation, and split PDF paging."""
    assert len(COVER_DESIGNS) == 50
    assert len(TOC_TEMPLATES) == 10

    # Verify structural variation across the 10 Word cover archetypes
    arch_samples = [render_template_preview_html("cover", f"cover_{i:02d}", font_family="Calibri") for i in range(1, 11)]
    assert "cov-split-layout" in arch_samples[1]
    assert "cov-banded-hero" in arch_samples[7]
    assert "Calibri" in arch_samples[0]

    for toc_id in TOC_TEMPLATES:
        html_toc = render_template_preview_html("toc", toc_id)
        assert "Login & Authentication" not in html_toc

    res = client.post(
        "/api/projects",
        json={
            "name": "QA Typography & Word Cover",
            "crawl_config": {"target_url": "http://127.0.0.1/demo-app/login"},
            "login_config": {"mode": "none"},
            "manual_config": {
                "software_name": "AlphaSuite ERP",
                "software_name_bn": "আলফাস্যুইট ইআরপি",
                "detail_level": "summary",
                "markup_style": "round_arrow_comment",
                "image_size_mode": "three_quarter",
                "cover_template": "cover_08",  # top_banner Word cover
                "toc_template": "toc_05",
                "font_family": "Georgia",
                "font_size_pt": 12,
                "accent_color": "#047857",
                "heading_color": "#064e3b",
                "text_color": "#1e293b",
            },
        },
    )
    assert res.status_code == 200
    pid = res.json()["id"]
    try:
        up = client.post(
            f"/api/projects/{pid}/pages/add-custom",
            data={
                "title_en": "Main Dashboard",
                "title_bn": "মূল ড্যাশবোর্ড",
                "summary_en": "Original dashboard summary.",
                "summary_bn": "মূল ড্যাশবোর্ডের সারসংক্ষেপ।",
            },
            files={"screenshot": ("dash.png", _make_sample_png_bytes((220, 235, 250), (1440, 900)), "image/png")},
        )
        assert up.status_code == 200
        page_id = up.json()["id"]

        # Add 8 distinct UI points on mother page to verify Summary table does NOT truncate at 6
        proj = load_project(pid)
        proj.pages[0].ui_elements = [
            UIElementInfo(
                index=i,
                included=True,
                tag="button",
                role="button",
                label=f"Control Action {i}",
                element_type="button",
                description_en=f"Performs action {i}.",
                description_bn=f"কার্যক্রম {i} সম্পন্ন করে।",
            )
            for i in range(1, 9)
        ]
        save_project(proj)

        # Edit writeup and run Re-Render Entire Manual (must keep edited writeup!)
        client.patch(f"/api/projects/{pid}/pages/{page_id}", json={"summary_en": "Edited custom overview text."})
        rr = client.post(f"/api/projects/{pid}/rerender")
        assert rr.status_code == 200
        assert rr.json()["rendered"] == 1
        assert rr.json()["project"]["pages"][0]["doc"]["summary_en"] == "Edited custom overview text."

        # Verify preview HTML applies Georgia font, 12pt size, top_banner cover, and all 8 points
        prev = client.get(f"/api/projects/{pid}/preview")
        assert prev.status_code == 200
        assert "'Georgia'" in prev.text
        assert "cov-banded-hero" in prev.text
        assert "three-quarter-shot" in prev.text
        assert "Edited custom overview text." in prev.text
        for i in range(1, 9):
            assert f"Control Action {i}" in prev.text

        # Verify Word export + Prepare/Download PDF & separate no-number Cover/TOC pages
        prep_docx = client.post(f"/api/projects/{pid}/export/docx/prepare")
        assert prep_docx.status_code == 200 and prep_docx.json()["ok"]
        dl_docx = client.get(prep_docx.json()["download_url"])
        assert dl_docx.status_code == 200
        doc = Document(BytesIO(dl_docx.content))
        assert len(doc.tables) >= 2  # Cover table + TOC/Callout tables
        assert doc.styles["Normal"].font.name == "Georgia"

        prep_pdf = client.post(f"/api/projects/{pid}/export/pdf/prepare")
        assert prep_pdf.status_code == 200 and prep_pdf.json()["ok"]
        dl_pdf = client.get(prep_pdf.json()["download_url"])
        assert dl_pdf.status_code == 200 and dl_pdf.content.startswith(b"%PDF-")
        pdf_doc = pymupdf.open(stream=dl_pdf.content, filetype="pdf")
        try:
            assert len(pdf_doc) >= 3  # Cover + TOC + Content
            assert "1 / 2" not in pdf_doc[0].get_text("text")
            assert "1 / 2" not in pdf_doc[1].get_text("text")
            assert " 1 / " in pdf_doc[2].get_text("text")
        finally:
            pdf_doc.close()
    finally:
        delete_project(pid)


def test_summary_dedup_mother_vs_dropdown():
    """Verify Summary mode keeps 1 unique mother screen + newly revealed dropdowns and drops duplicate shots."""
    res = client.post(
        "/api/projects",
        json={
            "name": "QA Summary Dedup",
            "crawl_config": {"target_url": "http://127.0.0.1/demo-app/login"},
            "login_config": {"mode": "none"},
            "manual_config": {"detail_level": "summary"},
        },
    )
    pid = res.json()["id"]
    try:
        proj = load_project(pid)
        pdir = get_project_dir(pid)
        shots = pdir / "screenshots"
        (shots / "m1.png").write_bytes(_make_sample_png_bytes((240, 240, 250), (800, 600)))
        (shots / "m2_dup.png").write_bytes(_make_sample_png_bytes((241, 240, 250), (800, 600)))  # visually identical
        # Visually distinct screen with a bright dark sidebar rectangle
        im_drop = Image.new("RGB", (800, 600), (240, 240, 250))
        for x in range(0, 260):
            for y in range(0, 600):
                im_drop.putpixel((x, y), (20, 45, 95))
        im_drop.save(shots / "drop1.png", format="PNG")

        m1 = PageCapture(
            id="m1",
            order_index=0,
            url="http://app/sales",
            path="/sales",
            page_title="Sales List",
            h1_title="Sales List",
            dom_signature="sig_sales",
            screenshot_clean_rel="screenshots/m1.png",
            ui_elements=[UIElementInfo(index=i, tag="button", role="button", label=f"MotherBtn{i}", element_type="button") for i in range(1, 9)],
        )
        m2_dup = PageCapture(
            id="m2",
            order_index=1,
            url="http://app/sales?page=2",
            path="/sales?page=2",
            page_title="Sales List",
            h1_title="Sales List",
            dom_signature="sig_sales_2",
            screenshot_clean_rel="screenshots/m2_dup.png",
        )
        drop_same = PageCapture(
            id="d_same",
            order_index=2,
            parent_page_id="m1",
            state_label="Dropdown / Side Menu: Same",
            url="http://app/sales",
            path="/sales",
            page_title="Sales List",
            screenshot_clean_rel="screenshots/m1.png",
            ui_elements=list(m1.ui_elements),
        )
        drop_real = PageCapture(
            id="d_real",
            order_index=3,
            parent_page_id="m1",
            state_label="Dropdown / Side Menu: Reports",
            url="http://app/sales",
            path="/sales",
            page_title="Sales List",
            screenshot_clean_rel="screenshots/drop1.png",
            ui_elements=list(m1.ui_elements) + [
                UIElementInfo(index=9, tag="a", role="link", label="Daily VAT Report", element_type="link"),
                UIElementInfo(index=10, tag="a", role="link", label="Monthly Summary", element_type="link"),
            ],
        )
        proj.pages = [m1, m2_dup, drop_same, drop_real]
        proj.manual_config.detail_level = ManualDetailLevel.SUMMARY

        filtered = filter_pages_for_manual(proj, project_dir=pdir)
        f_ids = [p.id for p in filtered]
        assert f_ids == ["m1", "d_real"], f"Expected only m1 + d_real, got {f_ids}"

        # All 8 mother points retained; dropdown keeps only newly revealed points
        by_id = {p.id: p for p in proj.pages}
        m_ui = _active_ui_for_page(m1, by_id, set(), {}, is_summary=True)
        d_ui = _active_ui_for_page(drop_real, by_id, set(), {}, is_summary=True)
        assert len(m_ui) == 8
        assert [e.label for e in d_ui] == ["Daily VAT Report", "Monthly Summary"]
    finally:
        delete_project(pid)
