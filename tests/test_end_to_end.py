"""Real end-to-end verification for ManualForge Studio against the built-in authenticated Demo App."""

from __future__ import annotations

import socket
import threading
import time
import zipfile
from io import BytesIO

import httpx
import pytest
import uvicorn
from docx import Document
from PIL import Image

from app.main import app
from app.storage import delete_project


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_server():
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 15
    while time.time() < deadline:
        try:
            r = httpx.get(f"{base_url}/api/health", timeout=2)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.2)
    yield base_url
    server.should_exit = True
    thread.join(timeout=5)


def test_full_crawl_login_bilingual_filters_and_exports(live_server: str):
    client = httpx.Client(base_url=live_server, timeout=60.0)
    assert client.get("/").status_code == 200

    # 1. Create project giving ONLY the login URL + credentials (verifies login from URL & full software crawl)
    payload = {
        "name": "E2E NexusERP Test",
        "crawl_config": {
            "target_url": f"{live_server}/demo-app/login",
            "auto_max_pages": True,
            "auto_max_depth": True,
            "auto_max_interactive": True,
            "max_pages": 60,
            "max_depth": 6,
            "explore_tabs": True,
            "explore_modals": True,
            "headless": True,
            "wait_after_load_ms": 300,
        },
        "login_config": {
            "mode": "auto_detect",
            "username": "admin",
            "password": "admin123",
            "capture_login_screen": True,
            "wait_after_login_ms": 500,
        },
        "manual_config": {
            "language_mode": "bilingual_side",
            "screenshot_mode": "annotated",
            "software_name": "NexusERP Demo",
            "software_name_bn": "নেক্সাস ইআরপি ডেমো",
        },
    }
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 200
    proj_id = resp.json()["id"]

    try:
        # 2. Run real Playwright crawl through login panel
        start_resp = client.post(f"/api/projects/{proj_id}/crawl/start")
        assert start_resp.status_code == 200

        proj = None
        deadline = time.time() + 90
        while time.time() < deadline:
            r = client.get(f"/api/projects/{proj_id}")
            assert r.status_code == 200
            proj = r.json()
            if proj["crawl_status"] in ("completed", "failed"):
                break
            time.sleep(0.8)

        assert proj is not None
        assert proj["crawl_status"] == "completed", f"Crawl logs: {proj.get('crawl_log')}"
        pages = proj["pages"]
        assert len(pages) >= 6, f"Expected >=6 captured screens (login + app modules + tab/modal), got {len(pages)}"

        # Verify login screen and authenticated modules were captured with bilingual docs & screenshots
        urls = [p["url"] for p in pages]
        states = [p["state_label"] for p in pages]
        assert any("/demo-app/login" in u for u in urls), f"Login screen missing: {urls}"
        assert any("/demo-app/dashboard" in u for u in urls), f"Dashboard missing: {urls}"
        assert any("/demo-app/customers" in u for u in urls), f"Customers missing: {urls}"
        assert any("/demo-app/invoices/new" in u for u in urls), f"Create Invoice missing: {urls}"
        assert any("/demo-app/admin/users" in u for u in urls), f"Collapsed Admin Panel route missing: {urls}"
        assert not any("/demo-app/blank" in u for u in urls), f"Blank page should have been skipped: {urls}"
        assert any("Tab:" in s or "Modal:" in s for s in states), f"Interactive tab/modal missing: {states}"

        for p in pages:
            assert p["doc"] is not None
            assert p["doc"]["title_en"]
            assert p["doc"]["title_bn"]
            assert len(p["doc"]["steps_en"]) > 0
            assert len(p["doc"]["steps_bn"]) > 0
            annot_name = p["screenshot_annotated_rel"].split("/")[-1]
            clean_name = p["screenshot_clean_rel"].split("/")[-1]
            annot_resp = client.get(f"/api/projects/{proj_id}/screenshots/{annot_name}")
            assert annot_resp.status_code == 200
            with Image.open(BytesIO(annot_resp.content)) as im:
                assert im.width >= 2000 and im.width > im.height * 0.8, f"Expected ultra-sharp HiDPI diagram, got: {im.size}"
            clean_resp = client.get(f"/api/projects/{proj_id}/screenshots/{clean_name}")
            assert clean_resp.status_code == 200
            with Image.open(BytesIO(clean_resp.content)) as cim:
                assert cim.width >= 2800, f"Expected 2x Retina clean screenshot (>=2800px), got: {cim.size}"

        # 2b. Test adding a custom tall UI + Description screen (verifies A4 one-page compaction)
        buf = BytesIO()
        Image.new("RGB", (1000, 2200), (240, 245, 255)).save(buf, format="PNG")
        buf.seek(0)
        cust_resp = client.post(
            f"/api/projects/{proj_id}/pages/add-custom",
            data={
                "title_en": "Custom Voucher Entry",
                "title_bn": "কাস্টম ভাউচার এন্ট্রি",
                "summary_en": "Enter voucher details and submit.",
                "summary_bn": "ভাউচারের তথ্য প্রদান করে সংরক্ষণ করুন।",
                "steps_en": "Open voucher\nSave voucher",
                "steps_bn": "ভাউচার খুলুন\nসংরক্ষণ করুন",
            },
            files={"screenshot": ("voucher.png", buf, "image/png")},
        )
        assert cust_resp.status_code == 200
        custom_page_id = cust_resp.json()["id"]
        pages.append(cust_resp.json())

        # 3. Test filters: Bangla-only mode, Summary mode, Markup Style, & Item-level filter
        first_id = pages[0]["id"]
        client.patch(
            f"/api/projects/{proj_id}/pages/{first_id}",
            json={"included": False, "included_element_indices": [1, 2]},
        )
        cfg_update = proj["manual_config"]
        cfg_update["language_mode"] = "bn"
        cfg_update["detail_level"] = "summary"
        cfg_update["image_size_mode"] = "half_page"
        cfg_update["image_first_layout"] = True
        cfg_update["one_ui_per_page"] = True
        cfg_update["markup_style"] = "round_badges"
        cfg_update["selected_element_types"] = ["button", "input"]
        cfg_update["include_glossary"] = False
        client.put(f"/api/projects/{proj_id}/config", json={"manual_config": cfg_update})

        reannot = client.post(f"/api/projects/{proj_id}/reannotate")
        assert reannot.status_code == 200
        assert reannot.json()["rendered"] >= 6

        bn_preview = client.get(f"/api/projects/{proj_id}/preview")
        assert bn_preview.status_code == 200
        assert "নেক্সাস ইআরপি ডেমো" in bn_preview.text
        assert "সূচিপত্র" in bn_preview.text
        assert "Table of Contents / সূচিপত্র" not in bn_preview.text
        assert "half-page-shot" in bn_preview.text
        assert "one-ui-page" in bn_preview.text
        assert "কাস্টম ভাউচার এন্ট্রি" in bn_preview.text
        assert "সংক্ষিপ্ত ব্যবহারবিধি" in bn_preview.text
        assert "০১" in bn_preview.text
        assert "Glossary of Terms" not in bn_preview.text

        # Restore bilingual side-by-side, Detailed Professional mode, Full-page image, Round+Arrow+Comment markup & all included
        client.post(f"/api/projects/{proj_id}/pages/bulk-filter", json={"included_ids": [p["id"] for p in pages]})
        cfg_update["language_mode"] = "bilingual_side"
        cfg_update["detail_level"] = "detailed"
        cfg_update["image_size_mode"] = "full_page"
        cfg_update["one_ui_per_page"] = False
        cfg_update["markup_style"] = "round_arrow_comment"
        cfg_update["selected_element_types"] = []
        cfg_update["include_glossary"] = True
        client.put(f"/api/projects/{proj_id}/config", json={"manual_config": cfg_update})
        client.post(f"/api/projects/{proj_id}/reannotate")

        # 4. Verify all 4 export formats
        html_exp = client.get(f"/api/projects/{proj_id}/export/html")
        assert html_exp.status_code == 200
        assert "NexusERP Demo" in html_exp.text and "বাংলা" in html_exp.text

        pdf_exp = client.get(f"/api/projects/{proj_id}/export/pdf")
        assert pdf_exp.status_code == 200
        assert pdf_exp.content.startswith(b"%PDF-")
        assert len(pdf_exp.content) > 10_000

        docx_exp = client.get(f"/api/projects/{proj_id}/export/docx")
        assert docx_exp.status_code == 200
        doc = Document(BytesIO(docx_exp.content))
        full_doc_text = "\n".join(p.text for p in doc.paragraphs)
        assert "NexusERP Demo" in full_doc_text
        assert "নেক্সাস ইআরপি ডেমো" in full_doc_text
        # Verify Word running header & footer with PAGE/NUMPAGES XML fields
        sec = doc.sections[0]
        hdr_text = "\n".join(p.text for p in sec.header.paragraphs)
        ftr_xml = sec.footer._element.xml
        assert "NexusERP Demo" in hdr_text
        assert "PAGE" in ftr_xml and "NUMPAGES" in ftr_xml

        md_exp = client.get(f"/api/projects/{proj_id}/export/markdown")
        assert md_exp.status_code == 200
        with zipfile.ZipFile(BytesIO(md_exp.content)) as zf:
            names = zf.namelist()
            assert "USER_MANUAL.md" in names
            assert any(n.startswith("assets/") and n.endswith(".png") for n in names)
    finally:
        delete_project(proj_id)


def test_custom_max_pages_limit(live_server: str):
    client = httpx.Client(base_url=live_server, timeout=60.0)
    payload = {
        "name": "Custom Limit Test",
        "crawl_config": {
            "target_url": f"{live_server}/demo-app/login",
            "auto_max_pages": False,
            "max_pages": 3,
            "auto_max_depth": False,
            "max_depth": 1,
            "auto_max_interactive": False,
            "max_interactive_per_page": 1,
            "headless": True,
            "wait_after_load_ms": 200,
        },
        "login_config": {
            "mode": "auto_detect",
            "username": "admin",
            "password": "admin123",
            "capture_login_screen": True,
            "wait_after_login_ms": 400,
        },
    }
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 200
    proj_id = resp.json()["id"]
    try:
        client.post(f"/api/projects/{proj_id}/crawl/start")
        proj = None
        deadline = time.time() + 60
        while time.time() < deadline:
            proj = client.get(f"/api/projects/{proj_id}").json()
            if proj["crawl_status"] in ("completed", "failed"):
                break
            time.sleep(0.6)
        assert proj is not None
        assert proj["crawl_status"] == "completed"
        assert len(proj["pages"]) == 3
    finally:
        delete_project(proj_id)


def test_captcha_detection_prompts_interactive_mode(live_server: str):
    client = httpx.Client(base_url=live_server, timeout=60.0)
    payload = {
        "name": "CAPTCHA Detection Test",
        "crawl_config": {
            "target_url": f"{live_server}/demo-app/captcha-login",
            "headless": True,
            "wait_after_load_ms": 200,
        },
        "login_config": {
            "mode": "auto_detect",
            "username": "admin",
            "password": "admin123",
            "capture_login_screen": True,
        },
    }
    resp = client.post("/api/projects", json=payload)
    assert resp.status_code == 200
    proj_id = resp.json()["id"]
    try:
        client.post(f"/api/projects/{proj_id}/crawl/start")
        proj = None
        deadline = time.time() + 45
        while time.time() < deadline:
            proj = client.get(f"/api/projects/{proj_id}").json()
            if proj["crawl_status"] in ("completed", "failed"):
                break
            time.sleep(0.5)
        assert proj is not None
        assert proj["crawl_status"] == "failed"
        assert any("CAPTCHA_REQUIRED" in line for line in proj.get("crawl_log", []))
    finally:
        delete_project(proj_id)
