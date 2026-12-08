"""Integración con el binario Godot real usando un manifiesto LLM fijo.

El fixture simula únicamente la respuesta del proveedor para probar el contrato.
La importación, ejecución y playtest se realizan con el motor Godot oficial real.
No prueba creatividad de un proveedor externo.
"""
import json
import tempfile
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hipergames import godot_agent, providers, verify

FIXTURE = {
    "title": "Agent Engine Integration",
    "summary": "Escena Godot con script real y prueba de carga.",
    "genre": "integración técnica",
    "features": ["escena principal", "script GDScript", "playtest de carga"],
    "controls": {},
    "files": {
        "project.godot": 'config_version=5\n[application]\nconfig/name="Agent Engine Integration"\nrun/main_scene="res://scenes/main.tscn"\n',
        "scenes/main.tscn": '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://scripts/main.gd" id="1"]\n[node name="Main" type="Node2D"]\nscript = ExtResource("1")\n[node name="World" type="Node2D" parent="."]\n',
        "scripts/main.gd": 'extends Node2D\nfunc _ready() -> void:\n    print("AGENT_ENGINE_SCENE_READY")\n',
        "tests/playtest.gd": 'extends SceneTree\nfunc _initialize() -> void:\n    var packed = load("res://scenes/main.tscn")\n    assert(packed != null)\n    var scene = packed.instantiate()\n    assert(scene.get_node_or_null("World") != null)\n    print("AGENT_PLAYTEST_OK")\n    scene.free()\n    quit()\n',
        "export_presets.cfg": '[preset.0]\nname="Android"\nplatform="Android"\nrunnable=true\ndedicated_server=false\ncustom_features=""\nexport_filter="all_resources"\ninclude_filter=""\nexclude_filter=""\nexport_path="export/android/agent.apk"\nencryption_include_filters=""\nencryption_exclude_filters=""\nencrypt_pck=false\nencrypt_directory=false\n[preset.0.options]\ngradle_build/use_gradle_build=false\ngradle_build/export_format=0\narch/armeabi-v7a=true\narch/arm64-v8a=true\narch/x86=false\narch/x86_64=false\nversion/code=1\nversion/name="1.0"\npackage/unique_name="org.hypergames.agent"\npackage/name="hyperGames"\npackage/signed=true\npackage/app_category=2\nscreen/immersive_mode=true\nxr_features/xr_mode=0\n',
        "README.md": "# Agent Engine Integration\n\nEngine integration fixture.\n"
    }
}


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="hypergames_godot_agent_") as tmp:
        project = Path(tmp) / "project"
        cfg = {"provider_id": "ci-fixture", "model": "fixture",
               "base_url": "http://127.0.0.1", "api_key": "fixture-only"}
        with patch.object(providers, "get_llm_config", return_value=cfg), \
             patch.object(providers, "chat", return_value=json.dumps(FIXTURE)):
            result = godot_agent.build_project(
                "fixture: una escena Godot con un nodo World", {}, project,
                lambda message: print("[agent]", message))
        print("[manifest]", result["generator"], result["file_count"], "archivos")
        inventory = result.get("engine_inventory") or {}
        if not inventory.get("available") or "Node2D" not in inventory.get("classes", []):
            print("REAL_GODOT_AGENT_FAILED: ClassDB real no inspeccionada")
            return 1
        print("[ClassDB]", inventory.get("version"), inventory.get("class_count"), "clases")
        report = verify.verify_project(str(project), lambda message: print("[godot]", message))
        print("[verification]", json.dumps(report, ensure_ascii=False))
        if report.get("status") not in ("ok", "ok_with_warnings"):
            print("REAL_GODOT_AGENT_FAILED")
            return 1
        if (report.get("playtest") or {}).get("status") != "ok":
            print("REAL_GODOT_AGENT_FAILED: playtest no pasó")
            return 1
        print("REAL_GODOT_AGENT_OK")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
