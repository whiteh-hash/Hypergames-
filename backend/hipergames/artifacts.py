"""Empaquetado de proyectos generados. No contiene lógica de construcción."""
from __future__ import annotations

import zipfile
from pathlib import Path


def zip_project(project_dir: Path, out_dir: Path, job_id: str) -> Path:
    """Empaqueta exactamente los archivos del proyecto, excluyendo la caché .godot."""
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{job_id}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(project_dir.rglob("*")):
            if path.is_file() and ".godot" not in path.parts and ".git" not in path.parts:
                zf.write(path, path.relative_to(project_dir))
    return zip_path
