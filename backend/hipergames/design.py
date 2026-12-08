"""DesignDoc v3: el documento de DISEÑO que la IA autora y el builder compila.

Cambio fundamental (directiva "fábrica de videojuegos, no de templates"):

- YA NO existen géneros cerrados ni juegos prediseñados: la IA define la
  experiencia, las entidades, los comportamientos, los niveles, las reglas,
  el arte, el audio y el PLAN DE PRUEBA en un documento libre (schema_version 3).
- El backend NO rellena decisiones de diseño: si falta una (entidades vacías,
  sin regla de victoria, sin acciones de entrada...), el validador lo rechaza
  y el error vuelve a la IA. Los únicos valores por defecto son técnicos
  (tamaño de la vista, semilla, timestamps), nunca creativos.
- Lo reutilizable son COMPONENTES TÉCNICOS genéricos (controlador de personaje
  con modo de movimiento elegido por la IA, coleccionable, enemigo con
  comportamiento patrol/chase/shoot, proyectil, botiquín, disparador de
  oleadas, HUD, controles táctiles, generadores de nivel, sprites procedurales
  por forma, recetas de SFX). Un juego completo jamás vive en el backend.
- Para cualquier cosa fuera de la biblioteca de componentes, la IA escribe
  GDScript propio por entidad (entity.logic = "gdscript"): autoría real,
  validada con el motor real.
"""

from __future__ import annotations

import time
from typing import Any

from . import capacidades

SCHEMA_VERSION = 3

MOVEMENTS = ("side_scroll", "top_down", "auto_run")
ENTITY_ROLES = ("collectible", "enemy", "pickup", "trigger", "obstacle", "finish", "prop")
ENEMY_BEHAVIORS = ("patrol", "chase", "shoot", "none")
WIN_TYPES = ("collect_all", "survive_waves", "reach_finish", "custom")
LOSE_TYPES = ("lives_zero", "hp_zero")
LAYOUTS = ("side_scroll", "auto_run", "arena", "explicit")
HUD_ITEMS = ("score", "lives", "hp", "distance", "wave")
PALETTE_NAMES = ("night", "day", "neon")
ACTION_ROLES = ("move_left", "move_right", "move_up", "move_down", "jump", "fire",
                "interact", "custom")
# Roles de acción que cada modo de movimiento NECESITA (el autor declara el resto)
REQUIRED_ACTION_ROLES = {
    "side_scroll": {"move_left", "move_right", "jump"},
    "top_down": {"move_left", "move_right", "move_up", "move_down"},
    "auto_run": {"jump"},
}

# Formas de arte disponibles (builder.artgen): el catálogo lo publica la IA.
ART_SHAPES = (
    "character", "blob", "bat", "star", "coin", "circle", "square", "triangle",
    "diamond", "ghost", "heart", "key", "chest", "door", "switch", "spike",
    "rock", "tree", "wall", "floor", "sky", "hills", "finish", "bullet", "health",
    "invisible",
)

# Recetas genéricas de SFX (audio_gen): nombres técnicos, no juegos.
SFX_RECIPES = ("jump", "collect", "hurt", "shoot", "explode", "pickup", "coin",
               "hit", "win", "door", "switch", "lose")

# Palabras prohibidas en GDScript autoral (nada de ejecutar procesos, red ni
# rutas del sistema desde un juego): sandbox mínimo honesto.
GD_BANNED = ("OS.", "subprocess", "shell(", "Exec(", "Popen")


class DesignError(Exception):
    """El diseño de la IA es inválido: lista de errores REALES para reparar."""


def _err_list(errors: list[str]) -> DesignError:
    return DesignError("DISEÑO_INVALIDO: " + " | ".join(errors[:12]))


def _sfx_spec_ok(spec: Any) -> bool:
    if isinstance(spec, str):
        return spec in SFX_RECIPES
    if isinstance(spec, dict):
        return bool(spec.get("freqs")) and 0.01 <= float(spec.get("dur", 0)) <= 3.0
    return False


def normalize(raw: dict, prompt: str, options: dict, generator: str, seed: int) -> dict:
    """Normaliza el JSON crudo de la IA a DesignDoc v3.

    SOLO añade valores técnicos (meta, semilla, vista por defecto). Las
    decisiones de diseño NO se inventan aquí: si faltan, el validador lo
    rechaza y el error vuelve a la IA.
    """
    d: dict = dict(raw or {})
    d["schema_version"] = SCHEMA_VERSION
    visual = dict(d.get("visual") or {})
    pal = visual.get("palette_name") or options.get("palette")
    if pal not in PALETTE_NAMES:
        pal = "night"
    visual["palette_name"] = pal
    visual["style_notes"] = str(visual.get("style_notes") or "")[:300]
    d["visual"] = visual
    view = dict(d.get("view") or {})
    view["width"] = max(640, min(1920, int(view.get("width") or 1280)))
    view["height"] = max(360, min(1200, int(view.get("height") or 720)))
    d["view"] = view
    d["title"] = str(d.get("title") or "Sin título")[:48]
    d["experience"] = str(d.get("experience") or "")[:80]
    d["summary"] = str(d.get("summary") or "")[:400]
    d["difficulty"] = d.get("difficulty") if d.get("difficulty") in ("easy", "normal", "hard") else "normal"
    d["meta"] = {
        "prompt": prompt,
        "generator": generator,
        "seed": int(seed),
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "version": int((raw or {}).get("meta", {}).get("version") or 1),
    }
    return d


def validate(d: dict) -> list[str]:
    """Valida el DesignDoc. Lista vacía = válido. Errores REALES y concretos."""
    e: list[str] = []

    # --- decisiones de diseño obligatorias del AUTOR (la IA) ---
    if not d.get("title"):
        e.append("falta 'title' (nombra tu juego)")
    if not d.get("summary"):
        e.append("falta 'summary' (explica en 2-3 frases cómo responde tu diseño a la idea)")
    if not d.get("experience"):
        e.append("falta 'experience' (describe el tipo de experiencia en tus palabras, sin géneros cerrados)")
    actions = (d.get("input") or {}).get("actions") or []
    if not actions:
        e.append("input.actions vacío: define las acciones de entrada del jugador")
    names = [a.get("name") for a in actions]
    if len(names) != len(set(names)):
        e.append("input.actions con nombres repetidos")
    roles_seen: set[str] = set()
    for a in actions:
        if not a.get("name") or not isinstance(a.get("name"), str):
            e.append("acción de entrada sin 'name'")
            continue
        if not a.get("keys") or not all(isinstance(k, str) and k for k in a["keys"]):
            e.append(f"acción '{a.get('name')}' sin teclas 'keys' (usa acciones Godot: ui_left, ui_accept, letras...)")
        if a.get("role") not in ACTION_ROLES:
            e.append(f"acción '{a.get('name')}': role inválido ({a.get('role')!r}); usa {ACTION_ROLES}")
        else:
            roles_seen.add(a["role"])
    required = REQUIRED_ACTION_ROLES.get((d.get("player") or {}).get("movement"), set())
    missing = required - roles_seen
    if missing:
        e.append(f"faltan acciones con role {sorted(missing)} para el movimiento "
                 f"'{(d.get('player') or {}).get('movement')}' — decláralas en input.actions")

    player = d.get("player") or {}
    if player.get("movement") not in MOVEMENTS:
        e.append(f"player.movement inválido ({player.get('movement')!r}): "
                 f"usa uno de {MOVEMENTS} según cómo se mueve TU jugador")
    speed = player.get("speed")
    if not isinstance(speed, (int, float)) or not 40 <= float(speed) <= 700:
        e.append(f"player.speed fuera de rango razonable (40-700): {speed!r}")
    if player.get("movement") in ("side_scroll", "auto_run"):
        jv = player.get("jump_velocity")
        if not isinstance(jv, (int, float)) or not -1200 <= float(jv) <= -80:
            e.append(f"player.jump_velocity inválida para movimiento con salto ({jv!r}: negativa, -80..-1200)")
        g = player.get("gravity")
        if not isinstance(g, (int, float)) or not 400 <= float(g) <= 3000:
            e.append(f"player.gravity fuera de rango (400-3000): {g!r}")

    entities = d.get("entities") or []
    if not entities:
        e.append("entities vacío: diseña al menos una entidad (enemigo, coleccionable, "
                 "interruptor, obstáculo...) — el backend NO inventa entidades por ti")
    ids = [x.get("id") for x in entities]
    if len(ids) != len(set(ids)):
        e.append("entities con 'id' repetidos")
    for x in entities:
        eid = x.get("id") or "(sin id)"
        if not x.get("id") or not isinstance(x.get("id"), str):
            e.append(f"entidad sin 'id'")
            continue
        if x.get("role") not in ENTITY_ROLES:
            e.append(f"entidad '{eid}': role inválido ({x.get('role')!r}); usa {ENTITY_ROLES}")
            continue
        cnt = x.get("count", 1)
        if not isinstance(cnt, int) or not 0 <= cnt <= 80:
            e.append(f"entidad '{eid}': count fuera de rango (0-80): {cnt!r}")
        if x["role"] == "enemy" and x.get("behavior") not in ENEMY_BEHAVIORS:
            e.append(f"enemigo '{eid}': behavior inválido ({x.get('behavior')!r}); usa {ENEMY_BEHAVIORS}")
        if x["role"] == "enemy" and x.get("behavior") == "none":
            e.append(f"enemigo '{eid}' con behavior 'none': usa el rol 'obstacle' para algo "
                     "que solo daña al contacto, o dale un comportamiento real")
        if x.get("logic") == "gdscript" and x["role"] not in ("trigger", "prop", "collectible"):
            e.append(f"entidad '{eid}': logic=gdscript está disponible en roles trigger/prop/"
                     "collectible (los comportamientos de enemy/pickup son componentes)")
        if x["role"] in ("trigger", "prop") and not x.get("positions"):
            e.append(f"entidad '{eid}': los roles trigger/prop son ESTRUCTURAS TUYAS y "
                     "necesitan 'positions' [[x, y], ...] — el backend no decide dónde "
                     "van tus interruptores o puertas")
        art = x.get("art") or {}
        if art.get("shape") not in ART_SHAPES:
            e.append(f"entidad '{eid}': art.shape desconocida ({art.get('shape')!r}); "
                     f"formas disponibles: {ART_SHAPES}")
        size = art.get("size")
        if art.get("shape") != "invisible" and size is not None and (
                not isinstance(size, list) or len(size) != 2
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                           and 4 <= float(v) <= 512 for v in size)):
            e.append(f"entidad '{eid}': art.size inválido ({size!r}): usa [ancho, alto] "
                     "en píxeles, 4 a 512 (o no pongas size; para shape invisible el "
                     "tamaño se ignora)")
        if x.get("logic") == "gdscript":
            gd = x.get("gdscript") or ""
            if len(gd.strip()) < 10:
                e.append(f"entidad '{eid}': logic=gdscript pero 'gdscript' está vacío")
            if not gd.strip().startswith("extends "):
                e.append(f"entidad '{eid}': tu GDScript debe empezar por 'extends Area2D' (o el nodo base)")
            for banned in GD_BANNED:
                if banned in gd:
                    e.append(f"entidad '{eid}': el GDScript autoral no puede usar '{banned}' "
                             "(los juegos no ejecutan procesos ni acceden al sistema)")

    # Cada acción declarada debe tener un consumidor real. El controlador del
    # jugador solo implementa las acciones del modo elegido; el resto necesita
    # GDScript autoral que lea explícitamente esa acción.
    built_in_actions = {
        "side_scroll": {"move_left", "move_right", "jump"},
        "top_down": {"move_left", "move_right", "move_up", "move_down"},
        "auto_run": {"jump"},
    }.get(player.get("movement"), set())
    gd_sources = [str(x.get("gdscript") or "") for x in entities
                  if x.get("logic") == "gdscript"]
    for action in actions:
        role = action.get("role")
        name = action.get("name")
        if role in built_in_actions:
            continue
        if role == "fire" and player.get("fire"):
            continue
        if role == "fire" and not player.get("fire"):
            e.append(f"acción '{name}' con role=fire sin player.fire: el botón no dispara nada")
            continue
        consumed = any(
            name and name in source and "Input." in source
            and ("is_action_pressed" in source or "is_action_just_pressed" in source)
            for source in gd_sources)
        if not consumed:
            e.append(f"acción '{name}' (role={role}) sin controlador: el modo "
                     f"'{player.get('movement')}' no la implementa; añade GDScript que la lea "
                     "con Input.is_action_pressed/just_pressed o elimina el botón")
    if player.get("fire") and "fire" not in roles_seen:
        e.append("player.fire está configurado pero falta input.actions con role=fire")

    hud_items = set(d.get("hud") or [])
    win_type = ((d.get("rules") or {}).get("win") or {}).get("type")
    lose_type = (d.get("rules") or {}).get("lose")
    if "hp" in hud_items and not int(player.get("hp") or 0):
        e.append("hud.hp no tiene dato real: define player.hp > 0 o elimina el indicador")
    if "lives" in hud_items and lose_type == "hp_zero":
        e.append("hud.lives no cambia con lose=hp_zero; usa hud.hp o cambia la condición de derrota")
    if "wave" in hud_items and win_type != "survive_waves":
        e.append("hud.wave no tiene oleadas reales: requiere rules.win.type=survive_waves")
    if "distance" in hud_items and player.get("movement") != "auto_run":
        e.append("hud.distance solo se calcula para movimiento auto_run")
    if "score" in hud_items and not (
            any(x.get("role") == "collectible" for x in entities)
            or any("add_score" in source for source in gd_sources)):
        e.append("hud.score no tiene una fuente de puntuación: añade coleccionables "
                 "o GDScript que llame a add_score(), o elimina el indicador")

    level = d.get("level") or {}
    if level.get("layout") not in LAYOUTS:
        e.append(f"level.layout inválido ({level.get('layout')!r}); usa {LAYOUTS} "
                 "(o 'explicit' con rects tuyos)")
    if level.get("layout") == "explicit":
        if not level.get("platforms") and not level.get("walls"):
            e.append("level.layout='explicit': entrega tus rects (platforms/walls) — "
                     "el backend no inventa el nivel")
    # Invariante anti-"Victoria instantánea" (bug real 0.3.x): si la meta queda
    # sobre el spawn del jugador, el Area2D de finish dispara al primer frame y
    # el juego se gana sin jugar. Con layout generado el builder la coloca lejos;
    # en explicit la posición es TUYA y debe cumplir la misma garantía.
    if level.get("layout") == "explicit" and level.get("finish") and level.get("player_spawn"):
        fx, fy = float(level["finish"][0]), float(level["finish"][1])
        sx, sy = float(level["player_spawn"][0]), float(level["player_spawn"][1])
        if ((fx - sx) ** 2 + (fy - sy) ** 2) ** 0.5 < 120:
            e.append("level.finish está a menos de 120px de level.player_spawn: al arrancar "
                     "el jugador tocaría la meta y ganaría AL INSTANTE (bug 'Victoria "
                     "instantánea'). Coloca la meta lejos del spawn")

    rules = d.get("rules") or {}
    win = rules.get("win") or {}
    if win.get("type") not in WIN_TYPES:
        e.append(f"rules.win.type inválido ({win.get('type')!r}); usa {WIN_TYPES}")
    if rules.get("lose") not in LOSE_TYPES:
        e.append(f"rules.lose inválido ({rules.get('lose')!r}); usa {LOSE_TYPES}")
    wtype = win.get("type")
    if wtype == "collect_all" and not any(x.get("role") == "collectible" for x in entities):
        e.append("win=collect_all pero no hay ninguna entidad role=collectible")
    if wtype == "survive_waves" and not any(x.get("role") == "enemy" for x in entities):
        e.append("win=survive_waves pero no hay ninguna entidad role=enemy que generar")
    if wtype == "reach_finish" and level.get("layout") not in ("auto_run", "explicit", "side_scroll"):
        e.append("win=reach_finish requiere level.layout auto_run/side_scroll/explicit")
    if wtype == "custom" and not any(x.get("logic") == "gdscript" for x in entities):
        e.append("win=custom: escribe tu GDScript de victoria en una entidad (logic=gdscript) "
                 "que llame a get_tree().call_group('game', 'win')")
    lives = rules.get("lives", 3)
    if not isinstance(lives, int) or not 1 <= lives <= 9:
        e.append(f"rules.lives fuera de rango (1-9): {lives!r}")
    lose = rules.get("lose")
    if lose == "hp_zero" and not player.get("hp"):
        e.append("lose=hp_zero pero player.hp no está definido (0 = sin vida)")

    for h in (d.get("hud") or []):
        if h not in HUD_ITEMS:
            e.append(f"hud item inválido ({h!r}); usa {HUD_ITEMS}")

    caps = d.get("capabilities") or []
    usable = set(capacidades.usable_ids())
    bad = [c for c in caps if c not in usable]
    if bad:
        e.append(f"capacidades no disponibles en el catálogo real: {bad}")

    audio = (d.get("audio") or {}).get("sfx") or {}
    if ("audio" in set(d.get("capabilities") or [])) != bool(audio):
        e.append("capability audio y audio.sfx deben declararse juntos: sin recetas no se genera sonido")
    for sname, sspec in audio.items():
        if not _sfx_spec_ok(sspec):
            e.append(f"audio.sfx['{sname}'] inválido: usa una receta {SFX_RECIPES} "
                     "o {'freqs':[...], 'dur': s}")
    for ent in entities:
        sfx_name = ent.get("sfx")
        if sfx_name and (sfx_name not in audio or "audio" not in set(d.get("capabilities") or [])):
            e.append(f"entidad '{ent.get('id')}': sfx='{sfx_name}' no tiene AudioStream real; "
                     "añádelo a audio.sfx y selecciona capability audio, o elimina sfx")

    parallax_layers = d.get("parallax") or []
    if bool(parallax_layers) != ("parallax_2d" in set(d.get("capabilities") or [])):
        e.append("parallax_2d y parallax deben declararse juntos; de lo contrario no se construyen capas")
    for layer in parallax_layers:
        if (layer or {}).get("shape") not in ("sky", "hills"):
            e.append(f"parallax: shape solo sky|hills ({(layer or {}).get('shape')!r})")

    # --- el plan de prueba es AUTORÍA de la IA y se valida ---
    steps = (d.get("playtest") or {}).get("steps") or []
    if not steps:
        e.append("playtest.steps vacío: diseña CÓMO se comprueba que tu juego funciona "
                 "(pulsaciones, esperas y expectativas) — sin plan no hay playtest")
    move_roles = {"move_left", "move_right", "move_up", "move_down", "jump"}
    movement_keys = {"player_moved_x_gt", "player_moved_x_lt", "player_y_lt",
                     "player_rise_gt", "player_x_gt", "player_x_lt"}
    has_press_move = any((st or {}).get("press") in
                         {a.get("name") for a in actions
                          if a.get("role") in move_roles} for st in steps)
    has_move_proof = any(movement_keys & set((st or {}).get("expect") or {}) for st in steps)
    if steps and not (has_press_move or has_move_proof):
        e.append("playtest.steps NO demuestra el movimiento: añade un paso que pulse una "
                 "acción de movimiento (move_left/right/up/down o jump) y/o espere "
                 "player_moved_x_gt / player_y_lt — el plan debe PROBAR que el jugador "
                 "se mueve de verdad (además, la verificación añade su propia sonda "
                 "dura de control)")
    if ((d.get("player") or {}).get("movement") == "auto_run"
            and not any(movement_keys & set((st or {}).get("expect") or {}) for st in steps)):
        e.append("playtest.steps: en auto_run el jugador avanza solo; añade un paso con "
                 "expect player_moved_x_gt para demostrar el avance")
    for st in steps:
        if not isinstance(st, dict):
            e.append(f"playtest.step mal formado (debe ser objeto): {st!r}")
            continue
        act = st.get("press")
        if act is not None and act not in names:
            e.append(f"playtest.step press '{act}' no está en input.actions")
        tp = st.get("teleport_player")
        if tp is not None and tp not in ids:
            e.append(f"playtest.step teleport_player '{tp}' no es ninguna entidad ({ids})")
        if "index" in st and not isinstance(st.get("index"), int):
            e.append("playtest.step 'index' debe ser entero (posición del nodo en su grupo)")
        exp = st.get("expect") or {}
        for key in exp:
            if key not in ("player_moved_x_gt", "player_moved_x_lt", "player_y_lt",
                           "player_rise_gt", "player_x_gt", "player_x_lt",
                           "group_at_least", "score_gt", "node_property",
                           "player_not_moving", "node_absent", "win_visible",
                           "lose_visible", "game_over"):
                e.append(f"playtest.expect clave desconocida: '{key}'")
        for boolkey in ("win_visible", "lose_visible", "game_over"):
            if boolkey in exp and not isinstance(exp[boolkey], bool):
                e.append(f"playtest.expect.{boolkey} debe ser true/false")
        if "group_at_least" in exp:
            g = exp["group_at_least"]
            if not (isinstance(g, list) and len(g) == 2 and isinstance(g[1], int)):
                e.append("expect.group_at_least debe ser [grupo, mínimo]")
            elif isinstance(g[0], str) and g[0] not in ids + ["player", "enemy", "collectible",
                                                             "pickup", "trigger", "obstacle",
                                                             "finish", "bullet"]:
                e.append(f"expect.group_at_least: grupo desconocido '{g[0]}'")
        if "node_absent" in (st.get("expect") or {}):
            na = st["expect"]["node_absent"]
            if not (isinstance(na, list) and na and all(isinstance(x, str) for x in na)):
                e.append("expect.node_absent debe ser una lista de rutas de nodo")
    return e


def public_design(d: dict) -> dict:
    """Versión para el cliente: el diseño completo (sin secretos porque no hay)."""
    return d
