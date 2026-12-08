"""Proveedor LLM de fixture para probar solo el contrato de archivos del agente.

Nunca representa creatividad ni se usa en producción. Devuelve un manifiesto fijo
para que las suites puedan probar el ciclo jobs -> escritor -> Godot/fake Godot.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ.get("HIPERGAMES_TEST_MOCK_PORT", "9911"))

AGENT_PROJECT = {
    "title": "Fixture de agente",
    "summary": "Proyecto Godot mínimo con escena, script y playtest.",
    "genre": "fixture de integración",
    "features": ["escena principal", "script GDScript", "playtest"],
    "controls": {"mover": "A/D"},
    "files": {
        "project.godot": 'config_version=5\n[application]\nconfig/name="Agent Fixture"\nrun/main_scene="res://scenes/main.tscn"\n',
        "scenes/main.tscn": '[gd_scene load_steps=2 format=3]\n[ext_resource type="Script" path="res://scripts/main.gd" id="1"]\n[node name="Main" type="Node2D"]\nscript = ExtResource("1")\n',
        "scripts/main.gd": 'extends Node2D\nfunc _ready() -> void:\n    print("AGENT_FIXTURE_READY")\n',
        "tests/playtest.gd": 'extends SceneTree\nfunc _initialize() -> void:\n    var packed = load("res://scenes/main.tscn")\n    assert(packed != null)\n    var scene = packed.instantiate()\n    assert(scene != null)\n    print("AGENT_PLAYTEST_OK")\n    scene.free()\n    quit()\n',
        "export_presets.cfg": '[preset.0]\nname="Android"\nplatform="Android"\nrunnable=true\ndedicated_server=false\ncustom_features=""\nexport_filter="all_resources"\ninclude_filter=""\nexclude_filter=""\nexport_path="export/android/agent.apk"\nencryption_include_filters=""\nencryption_exclude_filters=""\nencrypt_pck=false\nencrypt_directory=false\n[preset.0.options]\ngradle_build/use_gradle_build=false\ngradle_build/export_format=0\narch/armeabi-v7a=true\narch/arm64-v8a=true\narch/x86=false\narch/x86_64=false\nversion/code=1\nversion/name="1.0"\npackage/unique_name="org.hypergames.agent"\npackage/name="hyperGames"\npackage/signed=true\npackage/app_category=2\nscreen/immersive_mode=true\nxr_features/xr_mode=0\n',
        "README.md": "# Agent Fixture\n\nControles: A/D.\n"
    }
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self):
        auth = self.headers.get("Authorization", "")
        return auth.startswith("Bearer sk-MOCK") or auth.startswith("Bearer sk-TEST")

    def do_GET(self):
        if self.path == "/v1/models":
            if not self._auth_ok():
                return self._send(401, {"error": {"message": "bad key"}})
            return self._send(200, {"data": [{"id": "mock-large"}, {"id": "mock-small"}]})
        return self._send(404, {"error": {"message": "not found"}})

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self._send(404, {"error": {"message": "not found"}})
        if not self._auth_ok():
            return self._send(401, {"error": {"message": "invalid key"}})
        length = int(self.headers.get("Content-Length", 0))
        request = json.loads(self.rfile.read(length) or b"{}")
        messages = request.get("messages", [])
        if not any(m.get("role") == "system" and "Godot Project Engineer" in m.get("content", "")
                   for m in messages):
            return self._send(400, {"error": {"message": "legacy DesignDoc prompts are retired"}})
        model = request.get("model", "mock-large")
        return self._send(200, {
            "id": "chatcmpl-agent-fixture",
            "model": model,
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": json.dumps(AGENT_PROJECT)},
                "finish_reason": "stop"
            }]
        })


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
