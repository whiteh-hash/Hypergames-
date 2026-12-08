"""Servidor LLM simulado OpenAI-compatible para las pruebas del backend.

Puerto: HIPERGAMES_TEST_MOCK_PORT (por defecto 9911), solo en 127.0.0.1.
  GET  /v1/models                 -> lista de modelos ficticios
  POST /v1/chat/completions       -> DesignDoc v3 (plan, refino o reparación)
Autenticación Bearer: acepta cualquier clave que empiece por sk-MOCK o sk-TEST.

0.6.0 (sin templates): el mock representa lo que la IA REAL debe hacer — autorar
un DesignDoc COMPLETO por idea. Incluye cuatro diseños estructuralmente
distintos (plataformas de recolección, arena de oleadas, runner con meta y un
PUZLE de interruptores que NO corresponde a ningún arquetipo antiguo: puertas y
palancas con GDScript autoral). El bucle de reparación y el refino simulan la
conversación con errores reales.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ.get("HIPERGAMES_TEST_MOCK_PORT", "9911"))

# --------------------------------------------------------------- diseño: recolección lateral
DESIGN_TEMPLE = {
    "schema_version": 3,
    "title": "Templo de las Estrellas",
    "experience": "aventura de plataformas con recolección y vigilancia nocturna",
    "summary": ("Plataformas con huecos mortales: recoge las 10 estrellas del templo "
                "esquivando murciélagos que patrullan. Ganas al recolectarlo todo."),
    "difficulty": "normal",
    "visual": {"palette_name": "night", "style_notes": "nocturno, dorados sobre azul"},
    "capabilities": ["audio"],
    "input": {"actions": [
        {"name": "ir_izquierda", "role": "move_left", "keys": ["KEY_A", "KEY_LEFT"],
         "touch": {"pos": [60.0, 620.0]}},
        {"name": "ir_derecha", "role": "move_right", "keys": ["KEY_D", "KEY_RIGHT"],
         "touch": {"pos": [200.0, 620.0]}},
        {"name": "saltar", "role": "jump", "keys": ["KEY_SPACE", "KEY_W"],
         "touch": {"pos": [1140.0, 620.0]}},
    ]},
    "player": {"movement": "side_scroll", "speed": 320, "jump_velocity": -520,
               "gravity": 1300, "max_jumps": 1, "hp": 0,
               "art": {"shape": "character", "color_role": "player_body", "size": [34, 46]}},
    "entities": [
        {"id": "estrella", "role": "collectible", "count": 10,
         "params": {"value": 1}, "art": {"shape": "star", "color_role": "primary",
                                         "size": [36, 36]}, "sfx": "collect"},
        {"id": "murcielago", "role": "enemy", "behavior": "patrol", "count": 3,
         "params": {"speed": 70, "move_range": 120, "damage": 1},
         "art": {"shape": "bat", "color_role": "danger", "size": [44, 36]}, "sfx": "hurt"},
    ],
    "level": {"layout": "side_scroll", "params": {"width_tiles": 42, "platform_count": 8,
                                                  "gaps": 1}},
    "rules": {"lives": 3, "win": {"type": "collect_all"}, "lose": "lives_zero"},
    "hud": ["score", "lives"],
    "audio": {"sfx": {"collect": "collect", "hurt": "hurt", "jump": "jump",
                      "win": "win", "lose": "lose"}},
    "parallax": [],
    "playtest": {"steps": [
        {"press": "ir_izquierda", "frames": 30, "expect": {"player_moved_x_lt": 20}},
        {"press": "saltar", "frames": 12, "expect": {"player_rise_gt": 10}},
        {"teleport_player": "estrella", "index": 0, "expect": {"score_gt": 0}},
    ]},
}

# --------------------------------------------------------------- diseño: arena de oleadas
DESIGN_ARENA = {
    "schema_version": 3,
    "title": "Nebulosa Infinita",
    "experience": "shooter de supervivencia por oleadas visto desde arriba",
    "summary": ("Arena cerrada con niebla: sobrevive a 3 oleadas crecientes de "
                "perseguidores y tiradores. Botiquines y disparo automático al enemigo "
                "más cercano."),
    "difficulty": "normal",
    "visual": {"palette_name": "neon", "style_notes": "neón magenta sobre violeta"},
    "capabilities": ["lights_2d", "audio"],
    "input": {"actions": [
        {"name": "izquierda", "role": "move_left", "keys": ["KEY_A"], "touch": {"pos": [60.0, 600.0]}},
        {"name": "derecha", "role": "move_right", "keys": ["KEY_D"], "touch": {"pos": [200.0, 600.0]}},
        {"name": "arriba", "role": "move_up", "keys": ["KEY_W"], "touch": {"pos": [130.0, 520.0]}},
        {"name": "abajo", "role": "move_down", "keys": ["KEY_S"], "touch": {"pos": [130.0, 680.0]}},
        {"name": "disparar", "role": "fire", "keys": ["KEY_J"], "touch": {"pos": [1150.0, 620.0]}},
    ]},
    "player": {"movement": "top_down", "speed": 300, "hp": 4,
               "fire": {"cooldown": 0.4, "bullet_speed": 640},
               "art": {"shape": "character", "color_role": "player_body", "size": [40, 40]}},
    "entities": [
        {"id": "perseguidor", "role": "enemy", "behavior": "chase", "count": 0,
         "params": {"speed": 120, "damage": 1},
         "art": {"shape": "blob", "color_role": "danger", "size": [40, 40]}, "sfx": "hurt"},
        {"id": "tirador", "role": "enemy", "behavior": "shoot", "count": 1,
         "params": {"speed": 60, "fire_cooldown": 2.2, "bullet_speed": 300, "damage": 1},
         "art": {"shape": "triangle", "color_role": "danger_alt", "size": [40, 40]}},
        {"id": "botiquin", "role": "pickup", "count": 2, "params": {"heal": 1},
         "art": {"shape": "health", "color_role": "primary", "size": [32, 32]}, "sfx": "pickup"},
    ],
    "level": {"layout": "arena", "params": {"wall": 32, "obstacles": 3, "spawn_points": 6}},
    "rules": {"lives": 3, "lose": "hp_zero",
              "win": {"type": "survive_waves", "params": {"count": 3, "base": 2, "grow": 1,
                                                          "interval": 0.6,
                                                          "enemy_id": "perseguidor"}}},
    "hud": ["hp", "wave"],
    "audio": {"sfx": {"shoot": "shoot", "hurt": "hurt", "pickup": "pickup", "win": "win",
                      "lose": "lose"}},
    "parallax": [],
    "playtest": {"steps": [
        {"press": "izquierda", "frames": 30, "expect": {"player_moved_x_lt": 20}},
        {"press": "disparar", "frames": 4, "expect": {"group_at_least": ["bullet", 1]}},
        {"wait_frames": 130, "expect": {"group_at_least": ["enemy", 1]}},
    ]},
}

# --------------------------------------------------------------- diseño: runner con meta
DESIGN_RUNNER = {
    "schema_version": 3,
    "title": "Corrida del Desierto",
    "experience": "carrera de reflejos con avance automático y meta final",
    "summary": ("Corre solo por el desierto, salta los cactus (doble salto disponible), "
                "recoge monedas y llega a la bandera de meta."),
    "difficulty": "normal",
    "visual": {"palette_name": "day", "style_notes": "arenas cálidas, cielo claro"},
    "capabilities": ["parallax_2d", "audio"],
    "input": {"actions": [
        {"name": "saltar", "role": "jump", "keys": ["KEY_SPACE"], "touch": {"pos": [1140.0, 620.0]}},
    ]},
    "player": {"movement": "auto_run", "speed": 360, "jump_velocity": -560,
               "gravity": 1300, "max_jumps": 2, "hp": 0,
               "art": {"shape": "character", "color_role": "player_body", "size": [34, 46]}},
    "entities": [
        {"id": "moneda", "role": "collectible", "count": 18,
         "params": {"value": 1}, "art": {"shape": "coin", "color_role": "primary",
                                         "size": [32, 32]}, "sfx": "coin"},
        {"id": "cactus", "role": "obstacle", "count": 12, "params": {"damage": 1},
         "art": {"shape": "spike", "color_role": "danger", "size": [40, 48]}, "sfx": "hurt"},
    ],
    "level": {"layout": "auto_run", "params": {"width_tiles": 200}},
    "rules": {"lives": 3, "win": {"type": "reach_finish"}, "lose": "lives_zero"},
    "hud": ["score", "distance"],
    "audio": {"sfx": {"coin": "coin", "hurt": "hurt", "jump": "jump", "win": "win",
                      "lose": "lose"}},
    "parallax": [{"shape": "sky", "motion_scale": [0.0, 1.0]},
                 {"shape": "hills", "motion_scale": [0.25, 1.0]}],
    "playtest": {"steps": [
        {"wait_frames": 40, "expect": {"player_moved_x_gt": 20}},
        {"press": "saltar", "frames": 10, "expect": {"player_rise_gt": 8}},
    ]},
}

# --------------------------------------------------------------- diseño: PUZLE (sin arquetipo)
# No es plataformas, ni arena de oleadas, ni runner: puzle de palancas con
# GDScript AUTORAL (palanca estática contando activaciones, puerta que se abre).
DESIGN_PUZZLE = {
    "schema_version": 3,
    "title": "Cripta de los Interruptores",
    "experience": "puzle de palancas: activa dos interruptores para abrir la puerta y escapar",
    "summary": ("Cripta con dos estancias: en la inferior hay dos palancas antiguas; la "
                "puerta de piedra que bloquea el paso se abre solo cuando ambas están "
                "accionadas. Sube y alcanza la salida para escapar."),
    "difficulty": "normal",
    "visual": {"palette_name": "night", "style_notes": "piedra fría, palancas doradas"},
    "capabilities": ["lights_2d", "audio"],
    "input": {"actions": [
        {"name": "mover_izq", "role": "move_left", "keys": ["KEY_A", "KEY_LEFT"], "touch": {"pos": [60.0, 600.0]}},
        {"name": "mover_der", "role": "move_right", "keys": ["KEY_D", "KEY_RIGHT"], "touch": {"pos": [200.0, 600.0]}},
        {"name": "mover_arriba", "role": "move_up", "keys": ["KEY_W", "KEY_UP"], "touch": {"pos": [130.0, 520.0]}},
        {"name": "mover_abajo", "role": "move_down", "keys": ["KEY_S", "KEY_DOWN"], "touch": {"pos": [130.0, 680.0]}},
    ]},
    "player": {"movement": "top_down", "speed": 260, "hp": 0,
               "art": {"shape": "character", "color_role": "player_body", "size": [38, 38]}},
    "entities": [
        {"id": "palanca", "role": "trigger", "count": 2,
         "positions": [[240.0, 640.0], [1040.0, 640.0]],
         "art": {"shape": "switch", "color_role": "primary", "size": [48, 48]},
         "sfx": "switch",
         "logic": "gdscript",
         "gdscript": ("extends Area2D\n"
                      "\n"
                      "static var palancas_activadas := 0\n"
                      "var activada := false\n"
                      "\n"
                      "func _ready() -> void:\n"
                      "\tbody_entered.connect(_tocar)\n"
                      "\n"
                      "func _tocar(body: Node) -> void:\n"
                      "\tif body.is_in_group(\"player\") and not activada:\n"
                      "\t\tactivada = true\n"
                      "\t\tpalancas_activadas += 1\n"
                      "\t\tget_tree().call_group(\"sfx\", \"play\", \"switch\")\n"
                      "\t\tif palancas_activadas >= 2:\n"
                      "\t\t\tget_tree().call_group(\"puerta\", \"abrir\")\n")},
        {"id": "puerta", "role": "prop", "count": 1,
         "positions": [[640.0, 544.0]],
         "art": {"shape": "door", "color_role": "platform", "size": [360, 44]},
         "sfx": "door",
         "logic": "gdscript",
         "gdscript": ("extends StaticBody2D\n"
                      "\n"
                      "func abrir() -> void:\n"
                      "\tget_tree().call_group(\"sfx\", \"play\", \"door\")\n"
                      "\tqueue_free()\n")},
        {"id": "salida", "role": "finish", "count": 1,
         "positions": [[640.0, 120.0]],
         "art": {"shape": "finish", "color_role": "primary", "size": [48, 88]}},
    ],
    "level": {"layout": "explicit",
              "walls": [[640, 18, 1280, 36], [640, 702, 1280, 36], [18, 360, 36, 720],
                        [1262, 360, 36, 720], [240, 544, 480, 36], [1040, 544, 480, 36]],
              "player_spawn": [640.0, 640.0],
              "finish": [640.0, 120.0]},
    "rules": {"lives": 3, "win": {"type": "reach_finish"}, "lose": "lives_zero"},
    "hud": [],
    "audio": {"sfx": {"switch": "switch", "door": "door", "win": "win", "lose": "lose"}},
    "parallax": [],
    "playtest": {"steps": [
        {"press": "mover_der", "frames": 25, "expect": {"player_moved_x_gt": 20}},
        {"teleport_player": "palanca", "index": 0},
        {"teleport_player": "palanca", "index": 1, "expect": {"node_absent": ["puerta"]}},
        {"teleport_player": "salida", "expect": {"node_property": ["HUD/WinLabel", "visible", True]}},
    ]},
}

# propuesta INVÁLIDA a propósito (para probar el bucle de reparación): capacidades
# planificadas + sin regla de victoria + trigger sin posiciones
DESIGN_BAD = dict(DESIGN_ARENA)
DESIGN_BAD = json.loads(json.dumps(DESIGN_ARENA))     # copia profunda
DESIGN_BAD["capabilities"] = ["physics_3d", "dialogues", "lights_2d"]
DESIGN_BAD["rules"]["win"]["type"] = "custom"
DESIGN_BAD["entities"] = [e for e in DESIGN_BAD["entities"] if e["role"] != "enemy"]
DESIGN_FIXED = json.loads(json.dumps(DESIGN_ARENA))

# refino: más enemigos en el diseño del templo (parche del DesignDoc completo)
DESIGN_REFINED = json.loads(json.dumps(DESIGN_TEMPLE))
DESIGN_REFINED["entities"][1]["count"] = 6
DESIGN_REFINED["meta"] = {"version": 2}


# Manifiesto de archivos para probar la nueva ruta del agente directo.
# Es un fixture de contrato, NO una generación creativa ni un LLM real.
AGENT_PROJECT = {
    "title": "Fixture de agente",
    "summary": "Proyecto Godot mínimo con escena, script y playtest.",
    "genre": "fixture de integración",
    "features": ["escena principal", "script GDScript", "playtest"],
    "controls": {"mover": "A/D"},
    "files": {
        "project.godot": 'config_version=5\\n[application]\\nconfig/name="Agent Fixture"\\nrun/main_scene="res://scenes/main.tscn"\\n',
        "scenes/main.tscn": '[gd_scene load_steps=2 format=3]\\n[ext_resource type="Script" path="res://scripts/main.gd" id="1"]\\n[node name="Main" type="Node2D"]\\nscript = ExtResource("1")\\n',
        "scripts/main.gd": 'extends Node2D\\nfunc _ready() -> void:\\n    print("AGENT_FIXTURE_READY")\\n',
        "tests/playtest.gd": 'extends SceneTree\\nfunc _initialize() -> void:\\n    var packed = load("res://scenes/main.tscn")\\n    assert(packed != null)\\n    var scene = packed.instantiate()\\n    assert(scene != null)\\n    print("AGENT_PLAYTEST_OK")\\n    scene.free()\\n    quit()\\n',
        "README.md": "# Agent Fixture\\n\\nControles: A/D.\\n"
    }
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # silencio en consola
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
            return self._send(200, {"data": [{"id": "mock-large"}, {"id": "mock-small"}, {"id": "catalog-only"}]})
        return self._send(404, {"error": {"message": "not found"}})

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self._send(404, {"error": {"message": "not found"}})
        if not self._auth_ok():
            return self._send(401, {"error": {"message": "API key invalida"}})
        length = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(length) or b"{}")
        model = req.get("model", "?")
        if model == "catalog-only":
            return self._send(404, {"error": {"message": "model not enabled for chat"}})
        messages = req.get("messages", [])
        user = next((m["content"] for m in messages if m.get("role") == "user"), "")
        direct_agent = any(m.get("role") == "system" and "Godot Project Engineer" in m.get("content", "")
                           for m in messages)
        doc = AGENT_PROJECT if direct_agent else self._route(user)
        return self._send(200, {
            "id": "chatcmpl-mock", "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant",
                        "content": json.dumps(doc)}, "finish_reason": "stop"}],
        })

    def _route(self, user):
        # orden fijo: refino -> reparación -> inválido -> por idea
        # OJO: el mensaje incluye los catálogos; la idea es SOLO la línea
        # entre "Idea del usuario:" y "Preferencias opcionales".
        idea = user
        if "Idea del usuario: " in user:
            idea = user.split("Idea del usuario: ", 1)[1].split("\nPreferencias", 1)[0]
        if "El usuario pide este cambio" in user:
            return DESIGN_REFINED
        if "ERRORES DE VALIDACIÓN" in user:
            return DESIGN_FIXED
        if "zzfailcaps" in idea:
            return DESIGN_BAD
        if "cripta" in idea or "interruptor" in idea or "puzle" in idea or "puerta" in idea:
            return DESIGN_PUZZLE
        if "arena" in idea or "oleada" in idea or "nebulosa" in idea:
            return DESIGN_ARENA
        if "runner" in idea or "corre" in idea or "desierto" in idea:
            return DESIGN_RUNNER
        return DESIGN_TEMPLE


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
