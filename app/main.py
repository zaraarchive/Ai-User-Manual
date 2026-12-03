"""FastAPI backend server for ManualForge Studio."""

from __future__ import annotations

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel

from .annotator import render_annotated_diagrams_batch
from .browser_engine import crawl_manager, run_smart_crawl
from .demo_app import demo_router
from .doc_generator import generate_docs_for_pages, generate_offline_page_doc, nfc
from .exporters import (
    _get_optimized_export_image,
    build_manual_html,
    export_manual_docx,
    export_manual_html,
    export_manual_markdown_zip,
    export_manual_pdf,
    filter_pages_for_manual,
)
from .models import (
    CrawlConfig,
    LoginConfig,
    ManualDetailLevel,
    ManualFilterConfig,
    PageCapture,
    PageCategory,
    PageDocContent,
    ProjectData,
)
from .storage import (
    delete_project,
    get_project_dir,
    list_projects,
    load_project,
    save_project,
)

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="ManualForge Studio", version="1.0.0")
app.include_router(demo_router)

# Track running asyncio tasks per project
_running_tasks: Dict[str, asyncio.Task] = {}


class CreateProjectRequest(BaseModel):
    name: str
    crawl_config: CrawlConfig
    login_config: LoginConfig = LoginConfig()
    manual_config: ManualFilterConfig = ManualFilterConfig()


class UpdatePageRequest(BaseModel):
    included: Optional[bool] = None
    order_index: Optional[int] = None
    module_group: Optional[str] = None
    title_en: Optional[str] = None
    title_bn: Optional[str] = None
    summary_en: Optional[str] = None
    summary_bn: Optional[str] = None
    steps_en: Optional[List[str]] = None
    steps_bn: Optional[List[str]] = None
    included_element_indices: Optional[List[int]] = None
    included_field_names: Optional[List[str]] = None
    included_button_labels: Optional[List[str]] = None
    included_table_titles: Optional[List[str]] = None


class RegenerateDocsRequest(BaseModel):
    use_ai: bool = False
    api_key: Optional[str] = None
    model_name: str = "gemini-2.5-flash"


@app.get("/api/health")
async def health():
    return {"status": "ok", "service": "ManualForge Studio"}


@app.get("/api/templates")
async def api_list_templates():
    from .templates_catalog import COVER_DESIGNS, TOC_TEMPLATES
    return {
        "covers": list(COVER_DESIGNS.values()),
        "tocs": list(TOC_TEMPLATES.values()),
    }


@app.get("/api/templates/preview/{kind}/{template_id}", response_class=HTMLResponse)
async def api_preview_template(
    kind: str,
    template_id: str,
    software_name: str = "Enterprise Software",
    software_name_bn: str = "এন্টারপ্রাইজ সফটওয়্যার",
    organization: str = "Your Organization",
    author: str = "Documentation Team",
    version: str = "v1.0",
    accent_color: str = "",
    font_family: str = "Inter",
):
    from .templates_catalog import render_template_preview_html
    if kind not in ("cover", "toc"):
        raise HTTPException(status_code=400, detail="Template kind must be 'cover' or 'toc'")
    html_str = render_template_preview_html(
        kind=kind,
        template_id=template_id,
        software_name=software_name,
        software_name_bn=software_name_bn,
        organization=organization,
        author=author,
        version=version,
        accent_color=accent_color,
        font_family=font_family,
    )
    return HTMLResponse(html_str, headers=_NO_STORE_HEADERS)


@app.get("/api/projects")
async def api_list_projects():
    return {"projects": list_projects()}


@app.post("/api/projects")
async def api_create_project(req: CreateProjectRequest):
    pid = f"proj_{uuid.uuid4().hex[:10]}"
    proj = ProjectData(
        id=pid,
        name=req.name,
        crawl_config=req.crawl_config,
        login_config=req.login_config,
        manual_config=req.manual_config,
    )
    save_project(proj)
    return proj.model_dump()


@app.get("/api/projects/{project_id}")
async def api_get_project(project_id: str):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    return proj.model_dump()


@app.delete("/api/projects/{project_id}")
async def api_delete_project(project_id: str):
    crawl_manager.request_cancel(project_id)
    if not delete_project(project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    return {"deleted": True}


@app.put("/api/projects/{project_id}/config")
async def api_update_config(
    project_id: str,
    crawl_config: Optional[CrawlConfig] = Body(default=None),
    login_config: Optional[LoginConfig] = Body(default=None),
    manual_config: Optional[ManualFilterConfig] = Body(default=None),
    name: Optional[str] = Body(default=None),
):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    if name is not None:
        proj.name = name
    if crawl_config is not None:
        proj.crawl_config = crawl_config
    if login_config is not None:
        proj.login_config = login_config
    if manual_config is not None:
        proj.manual_config = manual_config
    save_project(proj)
    return proj.model_dump()


@app.post("/api/projects/{project_id}/crawl/start")
async def api_start_crawl(project_id: str):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    existing = _running_tasks.get(project_id)
    if existing and not existing.done():
        return {"status": "already_running", "project_id": project_id}

    proj.crawl_status = "running"
    proj.crawl_log = ["Starting smart browser crawler..."]
    proj.pages = []
    save_project(proj)

    async def _worker():
        pdir = get_project_dir(project_id)
        live_proj = load_project(project_id) or proj
        last_flush = 0.0

        def _flush(force: bool = False) -> None:
            nonlocal last_flush
            now = time.monotonic()
            if force or (now - last_flush) >= 1.8:
                save_project(live_proj)
                last_flush = now

        try:
            def log_cb(msg: str) -> None:
                if live_proj.crawl_status == "waiting_login" and "waiting for user" not in msg.lower():
                    live_proj.crawl_status = "running"
                live_proj.crawl_log.append(msg)
                if len(live_proj.crawl_log) > 150:
                    live_proj.crawl_log = live_proj.crawl_log[-150:]
                _flush(force=False)

            def progress_cb(cap: PageCapture) -> None:
                cap.doc = generate_offline_page_doc(cap, live_proj.manual_config)
                live_proj.pages.append(cap)
                _flush(force=(len(live_proj.pages) % 5 == 0))

            def on_waiting_login() -> None:
                live_proj.crawl_status = "waiting_login"
                _flush(force=True)

            pages = await run_smart_crawl(
                project_id=project_id,
                crawl_cfg=live_proj.crawl_config,
                login_cfg=live_proj.login_config,
                project_dir=pdir,
                log_cb=log_cb,
                progress_cb=progress_cb,
                on_waiting_login=on_waiting_login,
                annotate_during_crawl=False,
            )

            # Reload user edits made to manual_config while crawl ran, preserving newly captured pages
            latest = load_project(project_id)
            if latest:
                live_proj.manual_config = latest.manual_config
                live_proj.name = latest.name

            use_ai = bool(live_proj.crawl_config.gemini_api_key)
            if use_ai:
                await asyncio.to_thread(
                    generate_docs_for_pages,
                    live_proj.pages,
                    live_proj.manual_config,
                    project_dir=pdir,
                    use_ai=True,
                    api_key=live_proj.crawl_config.gemini_api_key,
                    model_name=live_proj.crawl_config.gemini_model,
                )
            else:
                for pg in live_proj.pages:
                    if pg.doc is None:
                        pg.doc = generate_offline_page_doc(pg, live_proj.manual_config)

            live_proj.crawl_log.append("Rendering smart UI callout diagrams...")
            _flush(force=True)
            await render_annotated_diagrams_batch(live_proj.pages, pdir, live_proj.manual_config)
            live_proj.crawl_status = "completed"
            live_proj.crawl_log.append(f"Crawl completed! Captured {len(live_proj.pages)} screens with smart callout diagrams.")
            live_proj.stats = {
                "total_pages": len(pages),
                "total_fields": sum(len(x.form_fields) for x in live_proj.pages),
                "total_tables": sum(len(x.tables) for x in live_proj.pages),
                "total_buttons": sum(len(x.buttons) for x in live_proj.pages),
            }
            _flush(force=True)
        except Exception as exc:
            live_proj.crawl_status = "failed"
            live_proj.crawl_log.append(f"Error: {exc}")
            _flush(force=True)

    _running_tasks[project_id] = asyncio.create_task(_worker())
    return {"status": "started", "project_id": project_id}


@app.post("/api/projects/{project_id}/crawl/confirm-login")
async def api_confirm_manual_login(project_id: str):
    ok = crawl_manager.signal_login_complete(project_id)
    proj = load_project(project_id)
    if proj and ok:
        proj.crawl_status = "running"
        proj.crawl_log.append("Manual login confirmed by user. Resuming crawl...")
        save_project(proj)
    return {"confirmed": ok}


@app.post("/api/projects/{project_id}/crawl/stop")
async def api_stop_crawl(project_id: str):
    crawl_manager.request_cancel(project_id)
    return {"stopping": True}


@app.post("/api/projects/{project_id}/docs/regenerate")
async def api_regenerate_docs(project_id: str, req: RegenerateDocsRequest):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    pdir = get_project_dir(project_id)
    generate_docs_for_pages(
        proj.pages,
        proj.manual_config,
        project_dir=pdir,
        use_ai=req.use_ai,
        api_key=req.api_key or proj.crawl_config.gemini_api_key,
        model_name=req.model_name or proj.crawl_config.gemini_model,
    )
    save_project(proj)
    return proj.model_dump()


_NO_STORE_HEADERS = {"Cache-Control": "no-store, no-cache, must-revalidate", "Pragma": "no-cache"}


def _clear_export_sigs(pdir: Path) -> None:
    """Invalidate cached export signatures so TOC, PDF, Word, and HTML regenerate cleanly."""
    exports_dir = pdir / "exports"
    if exports_dir.exists():
        for sigf in exports_dir.glob("*.sig"):
            sigf.unlink(missing_ok=True)


@app.post("/api/projects/{project_id}/reannotate")
async def api_reannotate_project(project_id: str):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    pdir = get_project_dir(project_id)
    target_pages = (
        filter_pages_for_manual(proj, pdir)
        if proj.manual_config.detail_level == ManualDetailLevel.SUMMARY
        else proj.pages
    ) or proj.pages
    rendered = await render_annotated_diagrams_batch(target_pages, pdir, proj.manual_config)
    _clear_export_sigs(pdir)
    save_project(proj)
    return {"rendered": rendered, "markup_style": proj.manual_config.markup_style.value}


@app.post("/api/projects/{project_id}/rerender")
async def api_rerender_whole_manual(project_id: str, regenerate_docs: bool = False):
    """Re-render active diagrams, clear cached exports, and optionally regenerate docs cleanly after design/writeup edits."""
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    pdir = get_project_dir(project_id)
    if regenerate_docs:
        await asyncio.to_thread(generate_docs_for_pages, proj.pages, proj.manual_config, pdir, False)
    else:
        for pg in proj.pages:
            if pg.doc is None:
                pg.doc = generate_offline_page_doc(pg, proj.manual_config)
    target_pages = (
        filter_pages_for_manual(proj, pdir)
        if proj.manual_config.detail_level == ManualDetailLevel.SUMMARY
        else proj.pages
    ) or proj.pages
    rendered = await render_annotated_diagrams_batch(target_pages, pdir, proj.manual_config)
    _clear_export_sigs(pdir)
    save_project(proj)
    return {"rendered": rendered, "page_count": len(proj.pages), "project": proj.model_dump()}


@app.patch("/api/projects/{project_id}/pages/{page_id}")
async def api_update_page(project_id: str, page_id: str, req: UpdatePageRequest):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    target = next((p for p in proj.pages if p.id == page_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Page not found")

    if req.included is not None:
        target.included = req.included
    if req.order_index is not None:
        target.order_index = req.order_index
    if req.module_group is not None:
        target.module_group = req.module_group

    if target.doc is None:
        target.doc = generate_offline_page_doc(target, proj.manual_config)

    if req.title_en is not None:
        target.doc.title_en = req.title_en
    if req.title_bn is not None:
        target.doc.title_bn = req.title_bn
    if req.summary_en is not None:
        target.doc.summary_en = req.summary_en
    if req.summary_bn is not None:
        target.doc.summary_bn = req.summary_bn
    if req.steps_en is not None:
        target.doc.steps_en = req.steps_en
    if req.steps_bn is not None:
        target.doc.steps_bn = req.steps_bn
    if req.included_element_indices is not None:
        idx_set = set(req.included_element_indices)
        for el in target.ui_elements:
            el.included = el.index in idx_set
    if req.included_field_names is not None:
        f_set = set(req.included_field_names)
        for f in target.form_fields:
            f.included = f.name in f_set
    if req.included_button_labels is not None:
        b_set = set(req.included_button_labels)
        for b in target.buttons:
            b.included = b.label in b_set
    if req.included_table_titles is not None:
        t_set = set(req.included_table_titles)
        for t in target.tables:
            t.included = t.title in t_set

    pdir = get_project_dir(project_id)
    _clear_export_sigs(pdir)
    save_project(proj)
    return target.model_dump()


@app.delete("/api/projects/{project_id}/pages/{page_id}")
async def api_delete_page(project_id: str, page_id: str):
    """Delete an individual captured screen from the project so TOC & manual auto-update immediately."""
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    before = len(proj.pages)
    proj.pages = [p for p in proj.pages if p.id != page_id]
    if len(proj.pages) == before:
        raise HTTPException(status_code=404, detail="Page not found")
    for idx, p in enumerate(proj.pages):
        p.order_index = idx
    pdir = get_project_dir(project_id)
    _clear_export_sigs(pdir)
    save_project(proj)
    return {"deleted": page_id, "pages": [p.model_dump() for p in proj.pages]}


@app.post("/api/projects/{project_id}/pages/add-custom")
async def api_add_custom_ui(
    project_id: str,
    title_en: str = Form(...),
    title_bn: str = Form(""),
    summary_en: str = Form(""),
    summary_bn: str = Form(""),
    steps_en: str = Form(""),
    steps_bn: str = Form(""),
    module_group: str = Form("Custom UI Screens"),
    category: str = Form("General Module"),
    screenshot: UploadFile = File(...),
):
    """Add a single custom UI screenshot + its English/Bangla description directly to the manual."""
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    pdir = get_project_dir(project_id)
    shots_dir = pdir / "screenshots"
    shots_dir.mkdir(parents=True, exist_ok=True)

    pid = f"custom_{uuid.uuid4().hex[:8]}"
    clean_name = f"{pid}_clean.png"
    annot_name = f"{pid}_annotated.png"
    clean_path = shots_dir / clean_name
    annot_path = shots_dir / annot_name

    raw_bytes = await screenshot.read()
    from io import BytesIO
    with Image.open(BytesIO(raw_bytes)) as im:
        rgb = im.convert("RGB")
        css_w = rgb.width
        rgb.save(clean_path, format="PNG")
        rgb.save(annot_path, format="PNG")

    try:
        cat_enum = PageCategory(category)
    except ValueError:
        cat_enum = PageCategory.GENERAL

    st_en_list = [s.strip() for s in steps_en.splitlines() if s.strip()]
    st_bn_list = [nfc(s.strip()) for s in steps_bn.splitlines() if s.strip()]

    cap = PageCapture(
        id=pid,
        order_index=len(proj.pages),
        included=True,
        url=proj.crawl_config.target_url or "custom://ui",
        path=f"/{pid}",
        page_title=title_en,
        h1_title=title_en,
        category=cat_enum,
        module_group=module_group or "Custom UI Screens",
        depth=0,
        state_label="Custom UI",
        screenshot_clean_rel=f"screenshots/{clean_name}",
        screenshot_annotated_rel=f"screenshots/{annot_name}",
        viewport_css_width=css_w,
        doc=PageDocContent(
            title_en=title_en,
            title_bn=nfc(title_bn or title_en),
            summary_en=summary_en or f"User interface guide for {title_en}.",
            summary_bn=nfc(summary_bn or f"'{title_bn or title_en}' স্ক্রিনের ব্যবহারবিধি ও বিস্তারিত বিবরণ।"),
            purpose_en=summary_en or title_en,
            purpose_bn=nfc(summary_bn or title_bn or title_en),
            steps_en=st_en_list,
            steps_bn=st_bn_list,
        ),
    )
    proj.pages.append(cap)
    _clear_export_sigs(pdir)
    save_project(proj)
    return cap.model_dump()


@app.post("/api/projects/{project_id}/pages/bulk-filter")
async def api_bulk_filter_pages(
    project_id: str,
    included_ids: Optional[List[str]] = Body(default=None),
    ordered_ids: Optional[List[str]] = Body(default=None),
):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")

    if included_ids is not None:
        inc_set = set(included_ids)
        for p in proj.pages:
            p.included = p.id in inc_set

    if ordered_ids is not None:
        order_map = {pid: idx for idx, pid in enumerate(ordered_ids)}
        for p in proj.pages:
            if p.id in order_map:
                p.order_index = order_map[p.id]
        proj.pages.sort(key=lambda x: x.order_index)

    _clear_export_sigs(get_project_dir(project_id))
    save_project(proj)
    return {"pages": [p.model_dump() for p in proj.pages]}


@app.get("/api/projects/{project_id}/screenshots/{filename}")
async def api_get_screenshot(project_id: str, filename: str, preview: bool = False):
    pdir = get_project_dir(project_id)
    safe_name = Path(filename).name
    fpath = pdir / "screenshots" / safe_name
    if not fpath.exists() and safe_name.endswith("_annotated.png"):
        fallback = pdir / "screenshots" / safe_name.replace("_annotated.png", "_clean.png")
        if fallback.exists():
            fpath = fallback
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Screenshot not found")
    if preview:
        opt = await asyncio.to_thread(_get_optimized_export_image, fpath, pdir, 1280)
        return FileResponse(opt, headers=_NO_STORE_HEADERS)
    return FileResponse(fpath, headers=_NO_STORE_HEADERS)


@app.get("/api/projects/{project_id}/preview", response_class=HTMLResponse)
async def api_preview_manual(project_id: str):
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    pdir = get_project_dir(project_id)
    html_str = await asyncio.to_thread(build_manual_html, proj, pdir, False, "api")
    return HTMLResponse(html_str, headers=_NO_STORE_HEADERS)


_EXPORT_SPECS: Dict[str, Tuple[str, str]] = {
    "html": ("Manual.html", "text/html"),
    "pdf": ("Manual.pdf", "application/pdf"),
    "docx": ("Manual.docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "markdown": ("Manual_Markdown.zip", "application/zip"),
}


async def _generate_export_file(project_id: str, fmt: str) -> Tuple[Path, str]:
    import hashlib
    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    fmt_low = fmt.lower()
    if fmt_low not in _EXPORT_SPECS:
        raise HTTPException(status_code=400, detail=f"Unsupported export format: {fmt}")

    pdir = get_project_dir(project_id)
    exports_dir = pdir / "exports"
    safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in proj.manual_config.software_name) or "UserManual"
    suffix, media_type = _EXPORT_SPECS[fmt_low]
    out = exports_dir / f"{safe_name}_{suffix}"
    sig_file = exports_dir / f".{out.name}.sig"

    sig_payload = "|".join([
        proj.updated_at or "",
        fmt_low,
        proj.manual_config.model_dump_json(),
        str(len(proj.pages)),
        ",".join(f"{p.id}:{int(p.included)}:{p.order_index}" for p in proj.pages),
    ])
    sig_hash = hashlib.sha256(sig_payload.encode("utf-8")).hexdigest()

    if out.exists() and out.stat().st_size > 0 and sig_file.exists():
        try:
            if sig_file.read_text(encoding="utf-8").strip() == sig_hash:
                return out, media_type
        except Exception:
            pass

    try:
        if fmt_low == "html":
            await asyncio.to_thread(export_manual_html, proj, pdir, out)
        elif fmt_low == "pdf":
            await export_manual_pdf(proj, pdir, out)
        elif fmt_low == "docx":
            await asyncio.to_thread(export_manual_docx, proj, pdir, out)
        elif fmt_low == "markdown":
            await asyncio.to_thread(export_manual_markdown_zip, proj, pdir, out)
    except Exception as exc:
        err_msg = f"{type(exc).__name__}{': ' + str(exc) if str(exc) else ''}"
        raise HTTPException(status_code=500, detail=f"{fmt_low.upper()} export failed: {err_msg}")

    try:
        exports_dir.mkdir(parents=True, exist_ok=True)
        sig_file.write_text(sig_hash, encoding="utf-8")
    except Exception:
        pass
    return out, media_type


@app.post("/api/projects/{project_id}/export/{fmt}/prepare")
async def api_prepare_export_manual(project_id: str, fmt: str):
    out, _ = await _generate_export_file(project_id, fmt)
    ver = int(time.time() * 1000)
    return {
        "ok": True,
        "filename": out.name,
        "size_bytes": out.stat().st_size,
        "download_url": f"/api/projects/{project_id}/exports/{out.name}?v={ver}",
    }


@app.get("/api/projects/{project_id}/exports/{filename}")
async def api_download_prepared_export(project_id: str, filename: str):
    pdir = get_project_dir(project_id)
    fpath = pdir / "exports" / Path(filename).name
    if not fpath.exists():
        raise HTTPException(status_code=404, detail="Export file not found")
    ext = fpath.suffix.lower()
    media = (
        "text/html" if ext == ".html" else
        "application/pdf" if ext == ".pdf" else
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document" if ext == ".docx" else
        "application/zip"
    )
    return FileResponse(fpath, filename=fpath.name, media_type=media, headers=_NO_STORE_HEADERS)


@app.get("/api/projects/{project_id}/export/{fmt}")
async def api_export_manual(project_id: str, fmt: str):
    out, media_type = await _generate_export_file(project_id, fmt)
    return FileResponse(out, filename=out.name, media_type=media_type, headers=_NO_STORE_HEADERS)


@app.get("/api/projects/{project_id}/download-bundle")
async def api_download_project_bundle(project_id: str):
    """Package the entire project (project.json + screenshots) as a portable ZIP saved to the user's computer."""
    import zipfile

    proj = load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="Project not found")
    pdir = get_project_dir(project_id)
    safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in (proj.name or proj.id)) or proj.id
    out_zip = pdir / "exports" / f"{safe_name}.mfproj.zip"

    def _build_bundle() -> Path:
        out_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            meta_file = pdir / "project.json"
            if meta_file.exists():
                zf.write(meta_file, arcname="project.json")
            state_file = pdir / "storage_state.json"
            if state_file.exists():
                zf.write(state_file, arcname="storage_state.json")
            shots_dir = pdir / "screenshots"
            if shots_dir.exists():
                for fp in shots_dir.iterdir():
                    if fp.is_file() and not fp.name.startswith(".diag_tmp"):
                        zf.write(fp, arcname=f"screenshots/{fp.name}", compress_type=zipfile.ZIP_STORED)
        return out_zip

    built = await asyncio.to_thread(_build_bundle)
    return FileResponse(built, filename=built.name, media_type="application/zip", headers=_NO_STORE_HEADERS)


@app.post("/api/projects/import-bundle")
async def api_import_project_bundle(bundle: UploadFile = File(...)):
    """Import a saved .mfproj.zip / .zip bundle or standalone .json project file from the user's computer."""
    import json
    import zipfile
    from io import BytesIO

    raw = await bundle.read()
    fname_lower = (bundle.filename or "").lower()

    if fname_lower.endswith(".json") or raw.lstrip().startswith(b"{"):
        try:
            proj_raw = json.loads(raw.decode("utf-8"))
            new_id = f"proj_{uuid.uuid4().hex[:10]}"
            proj_raw["id"] = new_id
            proj = ProjectData.model_validate(proj_raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid project JSON file: {exc}")
        get_project_dir(new_id)
        save_project(proj)
        return proj.model_dump()

    try:
        zf = zipfile.ZipFile(BytesIO(raw), "r")
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid project file (expected .mfproj.zip, .zip, or .json)")

    with zf:
        norm_members = {m.replace("\\", "/"): m for m in zf.namelist()}
        proj_member = None
        prefix = ""
        for norm, orig in norm_members.items():
            if norm == "project.json" or norm.endswith("/project.json"):
                proj_member = orig
                prefix = norm[: -len("project.json")]
                break
        if not proj_member:
            raise HTTPException(status_code=400, detail="Bundle is missing project.json")
        try:
            proj_raw = json.loads(zf.read(proj_member).decode("utf-8"))
            new_id = f"proj_{uuid.uuid4().hex[:10]}"
            proj_raw["id"] = new_id
            proj = ProjectData.model_validate(proj_raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid project metadata: {exc}")

        pdir = get_project_dir(new_id)
        shots_dir = pdir / "screenshots"
        shots_dir.mkdir(parents=True, exist_ok=True)
        for norm, orig in norm_members.items():
            rel = norm[len(prefix):] if prefix and norm.startswith(prefix) else norm
            if rel.startswith("screenshots/") and not norm.endswith("/"):
                sname = Path(rel).name
                if sname and not sname.startswith("."):
                    (shots_dir / sname).write_bytes(zf.read(orig))
            elif rel == "storage_state.json":
                (pdir / "storage_state.json").write_bytes(zf.read(orig))
        save_project(proj)
    return proj.model_dump()


# Serve Studio frontend
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
async def studio_index():
    idx = STATIC_DIR / "index.html"
    return HTMLResponse(idx.read_text(encoding="utf-8"), headers=_NO_STORE_HEADERS)
