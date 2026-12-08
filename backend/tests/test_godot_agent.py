"""Regresión del agente de autoría directa de proyectos Godot.

Las pruebas usan una respuesta fija SOLO para comprobar el contrato de archivos,
la seguridad de rutas y el escritor. No son evidencia de creatividad de un LLM real.
"""
import json
import tempfile
import unittest
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from hipergames import godot_agent, godot_probe, providers
from hipergames.errors import LlmPlanError

FIXTURE = {
    "title": "Prueba de autoría directa",
    "summary": "Escena real con jugador y suelo.",
    "genre": "plataformas",
    "features": ["jugador CharacterBody2D", "suelo físico"],
    "controls": {"mover": "A/D"},
    "files": {
        "project.godot": 'config_version=5\n[application]\nconfig/name="Agent Test"\nrun/main_scene="res://scenes/main.tscn"\n',
        "scenes/main.tscn": '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://scripts/main.gd" id="1"]\n[node name="Main" type="Node2D"]\nscript = ExtResource("1")\n',
        "scripts/main.gd": 'extends Node2D\nfunc _ready():\n    print("AGENT_FIXTURE_READY")\n',
        "tests/playtest.gd": 'extends SceneTree\nfunc _initialize():\n    var packed = load("res://scenes/main.tscn")\n    assert(packed != null)\n    var scene = packed.instantiate()\n    assert(scene != null)\n    print("AGENT_PLAYTEST_OK")\n    scene.free()\n    quit()\n',
        "export_presets.cfg": '[preset.0]\nname="Android"\nplatform="Android"\nrunnable=true\ndedicated_server=false\ncustom_features=""\nexport_filter="all_resources"\ninclude_filter=""\nexclude_filter=""\nexport_path="export/android/agent.apk"\nencryption_include_filters=""\nencryption_exclude_filters=""\nencrypt_pck=false\nencrypt_directory=false\n[preset.0.options]\ngradle_build/use_gradle_build=false\ngradle_build/export_format=0\narch/armeabi-v7a=true\narch/arm64-v8a=true\narch/x86=false\narch/x86_64=false\nversion/code=1\nversion/name="1.0"\npackage/unique_name="org.hypergames.agent"\npackage/name="hyperGames"\npackage/signed=true\npackage/app_category=2\nscreen/immersive_mode=true\nxr_features/xr_mode=0\n',
        "README.md": "# Agent Test\n\nControles: A/D.\n"
    }
}


class GodotAgentTests(unittest.TestCase):
    def test_manifest_accepts_complete_project(self):
        files = godot_agent._safe_files(FIXTURE["files"])
        self.assertIn("project.godot", files)
        self.assertIn("tests/playtest.gd", files)

    def test_manifest_rejects_path_traversal(self):
        bad = dict(FIXTURE["files"])
        bad["../escape.gd"] = "pass"
        with self.assertRaises(LlmPlanError) as ctx:
            godot_agent._safe_files(bad)
        self.assertEqual(ctx.exception.code, "AGENT_UNSAFE_PATH")

    def test_manifest_rejects_missing_main_scene(self):
        bad = dict(FIXTURE["files"])
        bad.pop("scenes/main.tscn")
        with self.assertRaises(LlmPlanError) as ctx:
            godot_agent._safe_files(bad)
        self.assertEqual(ctx.exception.code, "AGENT_NO_MAIN")

    def test_build_writes_exact_llm_file_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "game"
            cfg = {"provider_id": "groq", "model": "openai/gpt-oss-20b",
                   "base_url": "https://api.groq.com/openai/v1", "api_key": "never-log-this"}
            with patch.object(providers, "get_llm_config", return_value=cfg), \
                 patch.object(providers, "chat", return_value=json.dumps(FIXTURE)):
                result = godot_agent.build_project("crea una aventura", {}, target, lambda _: None)
            self.assertEqual(result["generator"], "llm-godot-agent")
            self.assertEqual((target / "scenes/main.tscn").read_text(), FIXTURE["files"]["scenes/main.tscn"])
            manifest = json.loads((target / "hypergames_manifest.json").read_text())
            self.assertEqual(manifest["file_count"], len(FIXTURE["files"]))
            self.assertNotIn("never-log-this", json.dumps(manifest))

    def test_groq_key_redaction(self):
        secret = "gsk_ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
        self.assertNotIn(secret, providers.redact("failed key " + secret))
        self.assertIn("[REDACTED]", providers.redact("failed key " + secret))

    def test_groq_provider_is_available(self):
        groq = next((p for p in providers.PROVIDER_CATALOG if p["id"] == "groq"), None)
        self.assertIsNotNone(groq)
        self.assertEqual(groq["base_url"], "https://api.groq.com/openai/v1")
        self.assertEqual(groq["default_model"], "openai/gpt-oss-20b")

    def test_engine_probe_is_honest_when_godot_is_missing(self):
        with patch.object(godot_probe.verify, "find_godot", return_value=None):
            inventory = godot_probe.probe_engine()
        self.assertFalse(inventory["available"])
        self.assertEqual(inventory["classes"], [])
        self.assertIn("no está instalado", inventory["detail"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
