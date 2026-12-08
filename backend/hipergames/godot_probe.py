"""Inspección real de la ClassDB del motor Godot disponible en el backend."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import verify

PROBE = r'''extends SceneTree
func _initialize() -> void:
    var info := Engine.get_version_info()
    var classes: Array[String] = []
    for class_name in ClassDB.get_class_list():
        classes.append(String(class_name))
    var payload := {"version": info.get("string", ""), "classes": classes}
    print("HYPERGAMES_ENGINE_INVENTORY_BEGIN")
    print(JSON.stringify(payload))
    print("HYPERGAMES_ENGINE_INVENTORY_END")
    quit()
'''


def probe_engine(timeout: int = 20) -> dict[str, Any]:
    """Devuelve clases reales de ClassDB; si falta Godot, no inventa capacidades."""
    godot = verify.find_godot()
    if not godot:
        return {"available": False, "version": None, "classes": [],
                "detail": "Godot no está instalado en este backend; inventario ClassDB no disponible."}
    try:
        with tempfile.TemporaryDirectory(prefix="hypergames_godot_probe_") as tmp:
            root = Path(tmp)
            (root / "project.godot").write_text(
                'config_version=5\n[application]\nconfig/name="hyperGames Engine Probe"\n',
                encoding="utf-8")
            (root / "probe.gd").write_text(PROBE, encoding="utf-8")
            result = subprocess.run(
                [str(godot), "--headless", "--path", str(root), "--script", "res://probe.gd"],
                capture_output=True, text=True, timeout=timeout, check=False)
        output = (result.stdout or "") + "\n" + (result.stderr or "")
        match = re.search(
            r"HYPERGAMES_ENGINE_INVENTORY_BEGIN\s*(\{.*?\})\s*HYPERGAMES_ENGINE_INVENTORY_END",
            output, re.S)
        if result.returncode != 0 or not match:
            return {"available": False, "version": None, "classes": [],
                    "detail": f"No se pudo consultar ClassDB (exit={result.returncode}): {output[-1200:]}"}
        data = json.loads(match.group(1))
        classes = data.get("classes") or []
        classes = sorted({str(item) for item in classes})
        return {"available": True, "version": data.get("version"),
                "class_count": len(classes), "classes": classes[:900],
                "source": "Godot ClassDB", "detail": "Inventario leído del motor instalado."}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        return {"available": False, "version": None, "classes": [],
                "detail": f"Inspección ClassDB no disponible: {type(exc).__name__}: {exc}"}
