"""Cliente LLM del generador sobre el administrador de proveedores (providers.py).

Todo proveedor OpenAI-compatible entra por la misma puerta: el proveedor
activo de ~/.hipergames/providers.json o las variables HIPERGAMES_LLM_*.

Después de la eliminación de templates (directiva "fábrica de videojuegos,
no de templates"), la IA es la ÚNICA fuente de diseño: recibe la idea del
usuario, los componentes técnicos disponibles y el catálogo real de
capacidades de Godot, y AUTORA un DesignDoc v3 completo (experiencia, entidades,
comportamientos, reglas, nivel, arte, audio y plan de pruebas). Si el
validador rechaza su diseño, se le devuelven los errores REALES para que lo
corrija (bucle de reparación, máx. 3).

Política honesta: SIN proveedor NO se genera nada (ya no existe el "modo
básico" que fabricaba prototipos de plantilla); con proveedor caído → error
y nada se genera en silencio.
"""

from __future__ import annotations

import json
import re

from . import capacidades, providers, referencias


class LlmPlanError(Exception):
    """El proveedor de IA está configurado pero falló: error honesto, sin fallback silencioso."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

MAX_REPAIRS = 3
MAX_TOKENS_PLAN = 6000          # el DesignDoc completo es largo: truncar = BAD_JSON
PLAN_RETRIES = 2                # reintentos HONESTOS ante BAD_JSON del proveedor


def _design_components_catalog() -> str:
    """Catálogo de COMPONENTES TÉCNICOS genéricos del builder (no juegos)."""
    return """COMPONENTES TÉCNICOS que el builder puede compilar (reutilízalos libremente;
nunca reutilices un juego completo — el diseño es tuyo):

1) MOVIMIENTO del jugador (elige UNO y declara las acciones que necesita):
   - side_scroll: gravedad + salto (acciones role move_left, move_right, jump)
   - top_down: 8 direcciones (move_left, move_right, move_up, move_down)
   - auto_run: avanza solo + saltar (jump)
   Parámetros: speed, jump_velocity, gravity, max_jumps, hp (0 = sin vida), fire {cooldown, bullet_speed}.\n   La acción role=fire requiere player.fire. Roles interact/custom y acciones no\n   manejadas por el movimiento elegido SOLO son válidas si una entidad con\n   GDScript las lee mediante Input.is_action_pressed/just_pressed con su nombre.

2) ROLES de entidad (cada entidad: id, role, count o positions literales, art, params, sfx):
   - collectible: da puntos al tocarlo (params: value). Win collect_all los usa.
   - enemy + behavior patrol | chase | shoot (params: speed, move_range, damage,
     fire_cooldown, bullet_speed). Contacto = daño al jugador; take_damage los elimina.
   - pickup: cura vida (params: heal).
   - obstacle: daña al contacto y desaparece (params: damage).
   - finish: zona de victoria (win reach_finish).
   - trigger: zona con TU GDSCRIPT (logic=gdscript) — interruptores, portales, trampas.
   - prop: estructura estática con TU GDSCRIPT — puertas que se abren, plataformas móviles.
   Para todo lo demás ESCRIBE TU GDSCRIPT en trigger/prop (recibe un Area2D/StaticBody2D real).

3) GENERADORES DE NIVEL (level.layout, elige UNO):
   - side_scroll (params: width_tiles 30-160, platform_count 1-14, gaps 0-6)
   - auto_run   (params: width_tiles 60-400; obstacles/coins según tus entidades)
   - arena      (params: wall 32-96, obstacles 0-10, spawn_points 2-10)
   - explicit   (TUS rects literales: platforms [[x,y,w],...], walls [[x,y,w,h],...],
     spawns, finish, player_spawn) — autoría total del nivel

4) REGLAS (rules): win = collect_all | survive_waves (params: count, base, grow,
   interval, enemy_id) | reach_finish | custom (tu GDScript llama
   get_tree().call_group("game", "win")); lose = lives_zero | hp_zero; lives 1-9.

5) ARTE por entidad (art): shape de la biblioteca procedural + color_role de la
   paleta + size. Formas: character, blob, bat, star, coin, circle, square,
   triangle, diamond, ghost, heart, key, chest, door, switch, spike, rock, tree,
   wall, floor, sky, hills, finish, bullet, health, invisible.

6) AUDIO: si seleccionas capability audio, entrega audio.sfx no vacío. Cada entidad\n   con sfx debe tener ese nombre dentro de audio.sfx; si no, el sonido no existe.\n   (audio.sfx): mapa nombre->receta técnica (jump, collect, hurt, shoot,
   explode, pickup, coin, hit, win, lose, door, switch) o parámetros propios
   {"freqs": [440, 880], "dur": 0.2, "vol": 0.5, "square": true}.

7) HUD (hud): score requiere coleccionables o GDScript que llame add_score; hp requiere\n   player.hp>0; lives requiere lose=lives_zero; wave requiere survive_waves; distance\n   requiere auto_run. Parallax (parallax): entrega capas y capability parallax_2d juntas.
   capas [{shape: sky|hills, motion_scale: [x,y]}].

8) PLAN DE PRUEBA (playtest.steps — OBLIGATORIO, es tu garantía de que funciona):
   pasos = {"press": "<acción>", "frames": n, "expect": {...}}
         | {"wait_frames": n, "expect": {...}}
         | {"teleport_player": "<entidad>", "index": 0, "expect": {...}}
   expect: player_moved_x_gt/límite (desplazamiento RELATIVO desde el paso
   anterior), player_moved_x_lt, player_rise_gt (cuánto SUBE respecto al paso
   anterior), player_y_lt (y ABSOLUTO por debajo de este valor),
   player_x_gt/lt (x ABSOLUTA), player_not_moving, group_at_least: ["grupo", n],
   score_gt: n (comparación > ESTRICTA: con valor de llave 100 usa score_gt 99
   si esperas la primera recogida), win_visible: true|false,
   lose_visible: true|false, game_over: true|false,
   node_property: ["ruta/nodo", "propiedad", valor].
   OBLIGATORIO: al menos un paso debe PROBAR el movimiento (press de una
   acción de movimiento o expect de desplazamiento). Si tu plan hace ganar al
   jugador (teleport a la meta, recogerlo todo), ciérralo probándolo con
   expect win_visible: true; los pasos ANTES deben mantener win_visible: false.
   La verificación añade SIEMPRE sus invariantes duras propias: sin victoria
   ni derrota visibles al arrancar y sonda de control real (pulsar movimiento
   y exigir desplazamiento)."""


def _capability_catalog() -> str:
    caps = capacidades.CAPACITIES
    usable = [f"{cid} ({cap['titulo']})" for cid, cap in caps.items()
              if cap["estado"] in ("core", "aplicable")]
    planned = [f"{cid} ({cap['titulo']}) — TODAVÍA no disponible" for cid, cap in caps.items()
               if cap["estado"] == "planned"]
    return ("Capacidades de Godot por ID EXACTO (physics_2d, camera_effects y ui_menus "
            "van siempre de serie; añade solo las que TU diseño necesita):\n"
            + "\n".join(usable)
            + ("\nNO disponibles todavía (el validador las rechazará):\n" + "\n".join(planned)
               if planned else ""))


SYSTEM_PROMPT = """Eres la diseñadora, arquitecta y directora técnica de videojuegos de HiperGames.
Recibes la idea del usuario en lenguaje natural y AUTORAS el diseño completo: la experiencia
(en tus palabras, sin listas cerradas de géneros), las entidades y sus comportamientos, las
reglas, el nivel, el arte, el audio, los controles y el plan de pruebas. Reutilizas los
componentes técnicos del builder cuando encajan y escribes GDScript propio cuando tu diseño
necesita algo que ningún componente da. NUNCA entregas un juego genérico: cada idea produce
un diseño propio.

Responde EXCLUSIVAMENTE con un objeto JSON válido (sin markdown, sin explicaciones) con este
esquema DesignDoc v3:

{
  "schema_version": 3,
  "title": "nombre corto del juego",
  "experience": "tipo de experiencia EN TUS PALABRAS (p. ej. 'puzle de interruptores', 'shooter de oleadas')",
  "summary": "2-3 frases: por qué tu diseño responde a la idea del usuario",
  "difficulty": "easy|normal|hard",
  "visual": {"palette_name": "night|day|neon", "style_notes": "notas de estilo"},
  "capabilities": ["ids de capacidades del catálogo real"],
  "input": {"actions": [{"name": "accion", "role": "move_left|move_right|move_up|move_down|jump|fire|interact|custom",
            "keys": ["KEY_LEFT", "KEY_A" o "ui_left"], "touch": {"pos": [x, y]} o null}]},
  "player": {"movement": "side_scroll|top_down|auto_run", "speed": 300,
             "jump_velocity": -520, "gravity": 1300, "max_jumps": 1, "hp": 0,
             "fire": {"cooldown": 0.4, "bullet_speed": 640},
             "art": {"shape": "character", "color_role": "player_body", "size": [34, 46]}},
  "entities": [{"id": "identificador_unico", "role": "collectible|enemy|pickup|trigger|obstacle|finish|prop",
               "behavior": "patrol|chase|shoot (solo enemy)", "count": 3,
               "positions": [[x, y]] (literal, para trigger/prop obligatorio),
               "params": {...}, "art": {"shape": "...", "color_role": "...", "size": [w, h]},
               "sfx": "receta", "logic": "gdscript", "gdscript": "extends Area2D\\n..."}],
  "level": {"layout": "side_scroll|auto_run|arena|explicit", "params": {...},
            "platforms": [[x, y, w]], "walls": [[x, y, w, h]], "spawns": [[x, y]],
            "finish": [x, y], "player_spawn": [x, y]},
  "rules": {"lives": 3, "win": {"type": "collect_all|survive_waves|reach_finish|custom", "params": {}},
            "lose": "lives_zero|hp_zero"},
  "hud": ["score", "lives", "hp", "distance", "wave"],
  "audio": {"sfx": {"nombre": "receta"}},
  "parallax": [{"shape": "sky|hills", "motion_scale": [0.25, 1]}],
  "playtest": {"steps": [{"press": "accion", "frames": 12, "expect": {"player_moved_x_gt": 20}}]}
}

REGLAS:
1. El diseño es TUYO: elige movimiento, entidades, reglas y nivel según lo que la idea del
   usuario necesita. Dos ideas distintas deben producir juegos estructuralmente distintos.
2. Si tu diseño necesita algo fuera de los componentes, escribe GDScript propio en una
   entidad trigger/prop (empieza por "extends Area2D"; usa get_tree().call_group para hablar
   con el juego: "game", "win"/"add_score"/"player_died"; y grupos por id de entidad).
3. trigger y prop necesitan SIEMPRE "positions" (decide dónde van tus estructuras).
4. Declara en playtest.steps cómo se comprueba que tu juego FUNCIONA de verdad
   (movimiento, mecánica principal y condición de victoria).
5. Las claves de acción son constantes KEY_* de Godot (KEY_LEFT, KEY_A, KEY_SPACE) o
   acciones ui_* existentes. touch.pos coloca el botón táctil (pantalla 1280x720).
6. No declares botones, indicadores, sonidos ni capas que no tengan un consumidor/recurso real.\n7. Responde solo el JSON, sin texto alrededor."""


def _extract_json(text: str) -> dict | None:
    """Extrae el objeto JSON de la respuesta del modelo, con recuperación.

    1) Busca el bloque {...}. 2) Si no parsea (respuesta cortada por límite de
    tokens), intenta cerrar llaves/corchetes/cadenas abiertas: rescate honesto
    de JSON truncado, NUNCA invención de contenido.
    """
    match = re.search(r"\{.*\}", text, re.DOTALL)
    raw = match.group(0) if match else text.strip()
    raw = raw.replace("```json", "").replace("```", "").strip()
    for candidate in (raw, _close_balanced(raw)):
        if not candidate:
            continue
        try:
            data = json.loads(candidate)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    return None


def _close_balanced(text: str) -> str | None:
    """Cierra estructuras abiertas de un JSON truncado (recuperación honesta)."""
    stack: list[str] = []
    in_str = False
    esc = False
    last_good = None
    for i, ch in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                return None
            stack.pop()
            if not stack and not in_str:
                last_good = i
    if in_str:
        # corte a mitad de cadena: descarta la cadena incompleta y cierra
        text = text + '"'
    # elimina una coma/clave final colgante para maximizar el parseo
    trimmed = text.rstrip()
    while trimmed and trimmed[-1] in ",:":
        trimmed = trimmed[:-1].rstrip()
    closers = "".join("}" if s == "{" else "]" for s in reversed(stack))
    return trimmed + closers if trimmed else None


def _chat(messages: list[dict], temperature: float, max_tokens: int) -> dict | None:
    cfg = providers.get_llm_config()
    if not cfg:
        return None
    try:
        content = providers.chat(messages, temperature=temperature, max_tokens=max_tokens, cfg=cfg)
    except providers.ProviderError as exc:
        # Sin secretos en el log: redact() limpia cualquier patrón de clave.
        print(f"[llm] Proveedor {cfg.get('provider_id')} no disponible "
              f"({exc.code}): {providers.redact(exc.message)}")
        # Honestidad: si hay IA configurada y falla, NO hay fallback silencioso.
        raise LlmPlanError(exc.code, exc.message) from exc
    spec = _extract_json(content)
    if not spec:
        print("[llm] El proveedor no devolvió JSON válido.")
        raise LlmPlanError("BAD_JSON", "El modelo no devolvió un JSON de diseño válido.")
    return spec


CATALOG_MARKER = "Catálogo de capacidades de Godot:"


def try_plan(prompt: str, options: dict) -> dict | None:
    """DesignDoc v3 crudo del LLM, o None si NO hay proveedor configurado.

    Si hay proveedor configurado y falla, lanza LlmPlanError (sin fallback silencioso).
    """
    user_msg = (f"Idea del usuario: {prompt}\n"
                f"Preferencias opcionales del usuario: {json.dumps(options or {}, ensure_ascii=False)}\n\n"
                f"Referencias de estilo (solo inspiración, no obligatorias):\n"
                f"{referencias.reference_catalog()}\n\n"
                f"{_design_components_catalog()}\n\n"
                f"{_capability_catalog()}")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    return _chat(messages, temperature=0.5, max_tokens=MAX_TOKENS_PLAN)


def try_repair(raw_spec: dict, errors: list[str]) -> dict | None:
    """Bucle de reparación: los errores REALES del validador vuelven a la IA."""
    user_msg = (
        "ERRORES DE VALIDACIÓN de tu diseño anterior:\n- " + "\n- ".join(errors)
        + "\n\nDiseño anterior (JSON):\n" + json.dumps(raw_spec, ensure_ascii=False)
        + "\n\nDevuelve el DesignDoc COMPLETO corregido (solo el JSON, sin markdown). "
        "Corrige ÚNICAMENTE lo que marcan los errores.")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    return _chat(messages, temperature=0.2, max_tokens=MAX_TOKENS_PLAN)


def try_playtest_repair(spec: dict, failures: list[str]) -> dict | None:
    """Reparación tras un playtest REAL fallido: el fallo de Godot vuelve a la IA.

    La IA corrige SU plan de pruebas y/o los parámetros de SU diseño para que
    el playtest real pase. NUNCA se sustituye por otro juego/plantilla: la
    experiencia y la estructura deben mantenerse.
    """
    user_msg = (
        "Godot REAL ejecutó tu juego y el playtest FALLÓ. Fallos literales del motor:\n- "
        + "\n- ".join(failures[:8])
        + "\n\nDesignDoc actual (JSON):\n" + json.dumps(spec, ensure_ascii=False)
        + "\n\nCorrige el DesignDoc COMPLETO (solo JSON, sin markdown) para que el "
        "playtest real pase. REGLAS:\n"
        "- NO cambies la experiencia, la estructura ni el tipo de juego: repara tu "
        "plan de pruebas y/o ajusta parámetros del MISMO diseño.\n"
        "- Semántica exacta de las expectativas: player_moved_x_gt es desplazamiento "
        "RELATIVO desde el paso anterior; player_rise_gt es cuánto SUBE respecto al "
        "paso anterior; player_y_lt es y ABSOLUTO; player_x_gt/lt son x ABSOLUTA; "
        "score_gt es comparación > ESTRICTA.\n"
        "- Tu sonda de control propia empieza SIEMPRE desde el spawn del jugador "
        "(la verificación restaura la posición tras su sonda dura).\n"
        "- Si un paso usa teleport_player, recuerda que activa la mecánica de esa "
        "entidad al tocarla (p. ej. una llave suma su valor al score).")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    return _chat(messages, temperature=0.2, max_tokens=MAX_TOKENS_PLAN)


def try_refine(spec: dict, prompt: str) -> dict | None:
    """Reescribe el DesignDoc con la IA. Igual que try_plan: LlmPlanError si falla la IA."""
    user_msg = (
        f"DesignDoc actual del juego: {json.dumps(spec, ensure_ascii=False)}\n"
        f"El usuario pide este cambio: {prompt}\n"
        "Devuelve el DesignDoc completo reescrito en JSON, cambiando SOLO los campos "
        "necesarios para ese cambio. Mantén la experiencia y la estructura salvo que "
        "el cambio lo pida explícitamente.")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_msg},
    ]
    return _chat(messages, temperature=0.3, max_tokens=MAX_TOKENS_PLAN)
