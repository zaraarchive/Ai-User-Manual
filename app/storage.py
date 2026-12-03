"""Project storage and asset management for ManualForge Studio."""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from .models import ProjectData

BASE_DIR = Path(__file__).resolve().parent.parent
PROJECTS_DIR = BASE_DIR / "projects"
PROJECTS_DIR.mkdir(parents=True, exist_ok=True)


def get_project_dir(project_id: str) -> Path:
    safe_id = "".join(c for c in project_id if c.isalnum() or c in ("-", "_"))
    pdir = PROJECTS_DIR / safe_id
    pdir.mkdir(parents=True, exist_ok=True)
    (pdir / "screenshots").mkdir(exist_ok=True)
    (pdir / "exports").mkdir(exist_ok=True)
    return pdir


def save_project(project: ProjectData) -> Path:
    project.updated_at = datetime.now().isoformat()
    pdir = get_project_dir(project.id)
    meta_path = pdir / "project.json"
    meta_path.write_text(project.model_dump_json(indent=2), encoding="utf-8")
    return meta_path


def load_project(project_id: str) -> Optional[ProjectData]:
    safe_id = "".join(c for c in project_id if c.isalnum() or c in ("-", "_"))
    meta_path = PROJECTS_DIR / safe_id / "project.json"
    if not meta_path.exists():
        return None
    data = json.loads(meta_path.read_text(encoding="utf-8"))
    return ProjectData.model_validate(data)


def list_projects() -> List[dict]:
    results = []
    for sub in sorted(PROJECTS_DIR.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        meta_path = sub / "project.json"
        if sub.is_dir() and meta_path.exists():
            try:
                data = json.loads(meta_path.read_text(encoding="utf-8"))
                results.append({
                    "id": data.get("id", sub.name),
                    "name": data.get("name", sub.name),
                    "target_url": data.get("crawl_config", {}).get("target_url", ""),
                    "page_count": len(data.get("pages", [])),
                    "crawl_status": data.get("crawl_status", "idle"),
                    "updated_at": data.get("updated_at", ""),
                })
            except Exception:
                continue
    return results


def delete_project(project_id: str) -> bool:
    safe_id = "".join(c for c in project_id if c.isalnum() or c in ("-", "_"))
    pdir = PROJECTS_DIR / safe_id
    if pdir.exists() and pdir.is_dir():
        shutil.rmtree(pdir, ignore_errors=True)
        return True
    return False
