"""Builder: compila un DesignDoc v3 (AUTORÍA de la IA) en un proyecto Godot 4.

Este módulo NO contiene ningún juego prediseñado. Contiene COMPONENTES
TÉCNICOS genéricos y herramientas de generación:

- Controlador de personaje con el MODO DE MOVIMIENTO que la IA elige
  (side_scroll / top_down / auto_run), acciones de entrada de su diseño,
  salto/doble salto, vida, respawn y disparo si su diseño los pide.
- Comportamientos genéricos de entidad (patrulla, persecución, tirador,
  coleccionable, botiquín, obstáculo, meta) con parámetros del diseño.
- Nodos 'trigger'/'prop' con el GDScript AUTORAL de la IA tal cual (puzles,
  puertas, interruptores: autoría real, validada por el motor real).
- Generadores de nivel como HERRAMIENTAS (side_scroll, auto_run, arena,
  explicit con rects literales del autor); el diseño decide cuál, con qué
  parámetros y dónde va cada entidad ('positions' literales si las da).
- Arte procedural POR FORMA y paleta del diseño (nada de packs por género).
- SFX por receta técnica o parámetros explícitos del diseño.
- HUD y controles táctiles EXACTAMENTE con las acciones del diseño (en Android
  todo movimiento/salto/disparo/interacción recibe botón táctil SIEMPRE: si el
  autor no fijó posición, el builder asigna la estándar).
- Driver de playtest GENERADO desde el plan de pruebas de la IA (playtest.steps)
  MÁS DOS INVARIANTES DURAS siempre: (1) al arrancar, sin tocar nada, la partida
  no está ganada ni perdida (anti "Victoria instantánea"); (2) pulsar la acción
  de movimiento mueve al jugador de verdad (anti "solo imágenes sin control").
- Sin logo de Godot al arrancar: boot splash desactivado en project.godot; el
  primer frame ya viste el color de fondo del diseño.

Regla de honestidad: capabilities_applied registra SOLO lo que realmente
entró en la escena. Nada se anuncia si no se construyó.
"""

from __future__ import annotations

import json
import random
import re
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw

from . import audio_gen, models
from .config import VERSION

TILE = 32
GROUND_H = 72

TP_DIR = Path(__file__).parent / "templates"     # project.godot.tpl, export_presets, readme, shader


# =============================================================== SceneWriter

class SceneWriter:
    """Escritor de .tscn Godot 4 (format 3) con contabilidad de load_steps.

    Los paths de parent se dan desde la raíz ("Main/Player") y se convierten
    al formato real de .tscn (la raíz no tiene padre; sus hijos usan ".").
    """

    def __init__(self) -> None:
        self.ext: list[str] = []
        self.sub: list[str] = []
        self.nodes: list[str] = []
        self._root_name: str | None = None

    def _rel_parent(self, parent: str) -> str:
        root = self._root_name
        if root:
            if parent == root:
                return "."
            if parent.startswith(root + "/"):
                return parent[len(root) + 1:]
        return parent

    def ext_res(self, kind: str, path: str, res_id: str) -> str:
        for line in self.ext:
            if f'id="{res_id}"' in line:
                return res_id                 # idempotente: nunca duplica
        self.ext.append(f'[ext_resource type="{kind}" path="{path}" id="{res_id}"]')
        return res_id

    def sub_res(self, kind: str, body: str, res_id: str) -> str:
        if any(f'id="{res_id}"' in line for line in self.sub):
            return res_id
        self.sub.append(f'[sub_resource type="{kind}" id="{res_id}"]\n{body}')
        return res_id

    def node(self, name: str, ntype: str, parent: str = "",
             props: list[str] | None = None, groups: list[str] | None = None,
             instance: str | None = None) -> None:
        if not parent and self._root_name is None:
            self._root_name = name
        head = f'\n[node name="{name}"'
        if instance:
            head += f' parent="{self._rel_parent(parent)}" instance=ExtResource("{instance}")'
        else:
            head += f' type="{ntype}"'
            if parent:
                head += f' parent="{self._rel_parent(parent)}"'
        if groups:
            glist = "[" + ", ".join(f'"{g}"' for g in groups) + "]"
            head += f" groups={glist}"
        head += "]"
        self.nodes.append(head)
        for p in (props or []):
            self.nodes.append(p)

    def render(self) -> str:
        load_steps = len(self.ext) + len(self.sub) + 1
        header = f"[gd_scene load_steps={load_steps} format=3]\n"
        body = ("\n".join(self.ext) + "\n\n" + "\n".join(self.sub) + "\n"
                + "\n".join(self.nodes) + "\n")
        return header + "\n" + body


def _n(v) -> str:
    if isinstance(v, float):
        return str(int(v)) if float(v).is_integer() else f"{float(v):.2f}".rstrip("0").rstrip(".")
    return str(v)


def _v2(x, y) -> str:
    return f"Vector2({_n(x)}, {_n(y)})"


def _safe_id(entity_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", entity_id)


def _gd_value(v) -> str:
    """Serializa un valor Python a literal GDScript (True->true, etc.)."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (int, float)):
        return _n(v)
    return json.dumps(v, ensure_ascii=False)


# =============================================================== arte procedural

def _hex(c: str) -> tuple[int, int, int, int]:
    c = c.lstrip("#")
    if len(c) == 6:
        return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), 255)
    return (255, 0, 255, 255)


def _mix(c1: tuple, c2: tuple, t: float) -> tuple:
    return tuple(int(a + (b - a) * t) for a, b in zip(c1[:3], c2[:3])) + (255,)


def _shade(c: tuple, f: float) -> tuple:
    return (max(0, min(255, int(c[0] * f))), max(0, min(255, int(c[1] * f))),
            max(0, min(255, int(c[2] * f))), 255)


def _draw_shape(img: Image.Image, shape: str, color: tuple, accent: tuple) -> None:
    """Renderiza una FORMA genérica sobre img (tamaño ya decidido)."""
    import math
    w, h = img.size
    d = ImageDraw.Draw(img)
    cx, cy = w / 2, h / 2
    if shape == "character":
        d.rounded_rectangle([w * 0.22, h * 0.12, w * 0.78, h * 0.88], radius=w // 5, fill=color)
        d.rectangle([w * 0.22, h * 0.34, w * 0.78, h * 0.42], fill=accent)
        eye = _shade(color, 2.2)
        d.ellipse([w * 0.36, h * 0.22, w * 0.46, h * 0.32], fill=eye)
        d.ellipse([w * 0.56, h * 0.22, w * 0.66, h * 0.32], fill=eye)
    elif shape == "blob":
        d.ellipse([w * 0.15, h * 0.25, w * 0.85, h * 0.85], fill=color)
        eye = _shade(color, 2.2)
        d.ellipse([w * 0.35, h * 0.4, w * 0.45, h * 0.5], fill=eye)
        d.ellipse([w * 0.55, h * 0.4, w * 0.65, h * 0.5], fill=eye)
    elif shape == "bat":
        d.polygon([(w * 0.1, h * 0.35), (w * 0.45, h * 0.55), (w * 0.1, h * 0.75)], fill=color)
        d.polygon([(w * 0.9, h * 0.35), (w * 0.55, h * 0.55), (w * 0.9, h * 0.75)], fill=color)
        d.ellipse([w * 0.4, h * 0.35, w * 0.6, h * 0.72], fill=color)
        d.ellipse([w * 0.44, h * 0.42, w * 0.5, h * 0.5], fill=accent)
        d.ellipse([w * 0.52, h * 0.42, w * 0.58, h * 0.5], fill=accent)
    elif shape == "star":
        pts = []
        for i in range(10):
            r = (h * 0.48) if i % 2 == 0 else (h * 0.22)
            ang = -math.pi / 2 + i * math.pi / 5
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        d.polygon(pts, fill=color)
    elif shape == "coin":
        d.ellipse([w * 0.15, h * 0.15, w * 0.85, h * 0.85], fill=color)
        d.ellipse([w * 0.3, h * 0.3, w * 0.7, h * 0.7], outline=_shade(color, 0.6), width=2)
    elif shape == "circle":
        d.ellipse([w * 0.12, h * 0.12, w * 0.88, h * 0.88], fill=color)
    elif shape == "square":
        d.rounded_rectangle([w * 0.12, h * 0.12, w * 0.88, h * 0.88], radius=w // 8, fill=color)
    elif shape == "triangle":
        d.polygon([(cx, h * 0.12), (w * 0.12, h * 0.88), (w * 0.88, h * 0.88)], fill=color)
    elif shape == "diamond":
        d.polygon([(cx, h * 0.1), (w * 0.85, cy), (cx, h * 0.9), (w * 0.15, cy)], fill=color)
    elif shape == "ghost":
        d.pieslice([w * 0.15, h * 0.1, w * 0.85, h * 0.75], 180, 360, fill=color)
        d.rectangle([w * 0.15, h * 0.42, w * 0.85, h * 0.8], fill=color)
        d.polygon([(w * 0.15, h * 0.8), (w * 0.3, h * 0.7), (w * 0.45, h * 0.8),
                   (w * 0.6, h * 0.7), (w * 0.85, h * 0.8), (w * 0.85, h * 0.9),
                   (w * 0.15, h * 0.9)], fill=color)
        d.ellipse([w * 0.32, h * 0.3, w * 0.44, h * 0.44], fill=accent)
        d.ellipse([w * 0.56, h * 0.3, w * 0.68, h * 0.44], fill=accent)
    elif shape == "heart":
        d.polygon([(cx, h * 0.85), (w * 0.12, h * 0.4), (w * 0.25, h * 0.18),
                   (cx, h * 0.32), (w * 0.75, h * 0.18), (w * 0.88, h * 0.4)], fill=color)
    elif shape == "key":
        d.ellipse([w * 0.12, h * 0.12, w * 0.55, h * 0.55], outline=color, width=max(3, w // 12))
        d.rectangle([w * 0.5, h * 0.42, w * 0.62, h * 0.9], fill=color)
        d.rectangle([w * 0.62, h * 0.62, w * 0.85, h * 0.7], fill=color)
    elif shape == "chest":
        d.rounded_rectangle([w * 0.1, h * 0.35, w * 0.9, h * 0.9], radius=w // 10, fill=color)
        d.pieslice([w * 0.1, h * 0.12, w * 0.9, h * 0.7], 180, 360, fill=_shade(color, 0.8))
        d.rectangle([w * 0.45, h * 0.45, w * 0.55, h * 0.62], fill=accent)
    elif shape == "door":
        d.rounded_rectangle([w * 0.2, h * 0.08, w * 0.8, h * 0.92], radius=w // 6, fill=color)
        d.ellipse([w * 0.62, h * 0.45, w * 0.72, h * 0.55], fill=accent)
    elif shape == "switch":
        d.rounded_rectangle([w * 0.15, h * 0.55, w * 0.85, h * 0.9], radius=w // 8, fill=_shade(color, 0.7))
        d.rounded_rectangle([w * 0.3, h * 0.2, w * 0.7, h * 0.6], radius=w // 8, fill=accent)
    elif shape == "spike":
        d.polygon([(w * 0.1, h * 0.9), (w * 0.5, h * 0.1), (w * 0.9, h * 0.9)], fill=color)
    elif shape == "rock":
        d.ellipse([w * 0.1, h * 0.3, w * 0.9, h * 0.95], fill=color)
        d.ellipse([w * 0.3, h * 0.2, w * 0.75, h * 0.6], fill=_shade(color, 1.15))
    elif shape == "tree":
        d.rectangle([w * 0.42, h * 0.55, w * 0.58, h * 0.95], fill=_shade(color, 0.6))
        d.ellipse([w * 0.12, h * 0.1, w * 0.88, h * 0.65], fill=color)
    elif shape == "finish":
        d.rectangle([w * 0.42, h * 0.1, w * 0.5, h * 0.95], fill=_shade(color, 0.5))
        d.polygon([(w * 0.5, h * 0.12), (w * 0.9, h * 0.28), (w * 0.5, h * 0.45)], fill=color)
    elif shape == "bullet":
        d.ellipse([w * 0.2, h * 0.2, w * 0.8, h * 0.8], fill=color)
    elif shape == "health":
        d.rectangle([w * 0.4, h * 0.12, w * 0.6, h * 0.88], fill=color)
        d.rectangle([w * 0.12, h * 0.4, w * 0.88, h * 0.6], fill=color)
    else:  # círculo por defecto
        d.ellipse([w * 0.12, h * 0.12, w * 0.88, h * 0.88], fill=color)


def render_entity_sprite(shape: str, size: tuple[int, int], color: tuple,
                         accent: tuple) -> Image.Image:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    if shape != "invisible":
        _draw_shape(img, shape, color, accent)
    return img


def render_all_assets(design: dict, layout: dict, out_dir: Path, log=print) -> dict:
    """Todas las texturas: mundo + una por entidad, según el arte del diseño."""
    out_dir.mkdir(parents=True, exist_ok=True)
    pal = design["_palette"]
    view_w = design["view"]["width"]
    view_h = design["view"]["height"]
    assets: dict[str, str] = {}

    def save(img: Image.Image, name: str) -> None:
        img.save(out_dir / name)
        assets[name.rsplit(".", 1)[0]] = name

    top, bottom = _hex(pal["bg_top"]), _hex(pal["bg_bottom"])
    bg = Image.new("RGBA", (view_w, view_h))
    d = ImageDraw.Draw(bg)
    for y in range(view_h):
        d.line([(0, y), (view_w, y)], fill=_mix(top, bottom, y / max(1, view_h - 1)))
    rng = random.Random(int(design["meta"]["seed"]) + 7)
    sil = _hex(pal["silhouette"])
    for i in range(6):
        hx = rng.randint(0, max(1, view_w - 160))
        hw = rng.randint(120, 260)
        hh = rng.randint(int(view_h * 0.18), int(view_h * 0.4))
        d.polygon([(hx, view_h), (hx + hw // 2, view_h - hh), (hx + hw, view_h)],
                  fill=_shade(sil, 0.9 + 0.04 * i))
    save(bg, "bg.png")

    parallax_shapes = [l.get("shape") for l in (design.get("parallax") or [])]
    if "sky" in parallax_shapes:
        save(bg.copy(), "sky.png")
    if "hills" in parallax_shapes:
        hills = Image.new("RGBA", (view_w, max(1, view_h // 2)), (0, 0, 0, 0))
        dh = ImageDraw.Draw(hills)
        col = _shade(sil, 1.25)
        for _ in range(7):
            hx = rng.randint(-80, max(1, view_w - 200))
            hw = rng.randint(180, 380)
            hh = rng.randint(40, max(41, view_h // 3))
            dh.polygon([(hx, view_h // 2), (hx + hw // 2, view_h // 2 - hh),
                        (hx + hw, view_h // 2)], fill=col)
        save(hills, "hills.png")

    pf, pf_top, pf_edge = _hex(pal["platform"]), _hex(pal["platform_top"]), _hex(pal["platform_edge"])
    plat = Image.new("RGBA", (TILE * 4, TILE * 2), (0, 0, 0, 0))
    dp = ImageDraw.Draw(plat)
    dp.rectangle([0, 0, TILE * 4, TILE * 2], fill=pf)
    dp.rectangle([0, 0, TILE * 4, TILE // 2], fill=pf_top)
    dp.rectangle([0, TILE * 2 - 3, TILE * 4, TILE * 2], fill=pf_edge)
    for gx in range(0, TILE * 4, TILE):
        dp.line([(gx, 0), (gx, TILE * 2)], fill=_shade(pf, 0.85))
    save(plat, "floor.png")

    wall = Image.new("RGBA", (TILE, TILE), (0, 0, 0, 0))
    dw = ImageDraw.Draw(wall)
    dw.rectangle([0, 0, TILE, TILE], fill=_shade(pf, 0.9))
    dw.rectangle([0, 0, TILE, 3], fill=pf_edge)
    save(wall, "wall.png")

    tb = Image.new("RGBA", (96, 96), (0, 0, 0, 0))
    dtb = ImageDraw.Draw(tb)
    acc = _hex(pal["accent"])
    dtb.ellipse([4, 4, 92, 92], outline=acc, width=5)
    dtb.ellipse([18, 18, 78, 78], fill=_mix(acc, (10, 10, 20, 255), 0.55))
    save(tb, "touch_button.png")

    icon = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    _draw_shape(icon, "star", _hex(pal["primary"]), _hex(pal["accent"]))
    save(icon, "icon.png")

    fin = Image.new("RGBA", (48, 96), (0, 0, 0, 0))
    _draw_shape(fin, "finish", _hex(pal["primary"]), _hex(pal["accent"]))
    save(fin, "finish.png")

    for ent in design["entities"]:
        art = ent.get("art") or {}
        shape = art.get("shape") or "circle"
        if shape == "invisible":
            continue
        role_color = {
            "collectible": "primary", "pickup": "primary", "enemy": "danger",
            "obstacle": "danger", "finish": "primary", "trigger": "accent",
            "prop": "platform",
        }.get(ent["role"], "accent")
        color = _hex(pal.get(art.get("color_role") or role_color, pal["accent"]))
        accent = _hex(pal.get(art.get("accent_role") or "accent", pal["accent"]))
        size = art.get("size") or [44, 44]
        # Defensa técnica (no creativa): tamaño mínimo 4x4 y máximo 512 — un
        # sprite de 0px no puede existir y nunca debe tirar abajo el pipeline.
        w = max(4, min(512, int(size[0]) if size[0] else 44))
        h = max(4, min(512, int(size[1]) if size[1] else 44))
        img = render_entity_sprite(shape, (w, h), color, accent)
        name = f"ent_{_safe_id(ent['id'])}.png"
        img.save(out_dir / name)
        assets[_safe_id(ent["id"])] = name

    log(f"  {len(assets)} sprites generados según el arte del diseño")
    return assets


def generate_sfx_for_design(design: dict, out_dir: Path, log=print) -> dict[str, str]:
    """Genera los WAV que pide el diseño (receta técnica o parámetros propios)."""
    sfx_spec = (design.get("audio") or {}).get("sfx") or {}
    made: dict[str, str] = {}
    if not sfx_spec:
        return made
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, spec in sfx_spec.items():
        params = audio_gen.recipe(spec) if isinstance(spec, str) else spec
        path = out_dir / f"sfx_{_safe_id(name)}.wav"
        audio_gen.tone_params(path, params)
        made[name] = path.name
    log(f"  SFX generados según el diseño: {', '.join(sorted(made))}")
    return made


# =============================================================== generadores de nivel

def compute_level(design: dict) -> dict:
    """Geometría y colocaciones SEGÚN el layout que el diseño eligió.

    Herramienta técnica: el diseño decide el tipo, los parámetros y (si quiere)
    las posiciones literales de cada entidad. El generador solo reparte las
    posiciones que el autor no fijó.
    """
    seed = int(design["meta"]["seed"])
    rng = random.Random(seed)
    view_w = design["view"]["width"]
    view_h = design["view"]["height"]
    lay = design.get("level") or {}
    kind = lay.get("layout")
    params = lay.get("params") or {}

    out: dict = {"kind": kind, "world_h": view_h, "segments": [], "platforms": [],
                 "walls": [], "obstacles": [], "spawns": [], "finish": None,
                 "placement": {}, "player_spawn": (view_w / 2, view_h - GROUND_H - 24),
                 "kill_y": view_h + 260, "world_w": view_w, "camera_limits": {},
                 "top_at": None}

    def place(eid: str, x: float, y: float) -> None:
        out["placement"].setdefault(eid, []).append((float(x), float(y)))

    def top_of(x: float, platforms: list) -> float:
        for (px, py, pw) in platforms:
            if px <= x <= px + pw:
                return py
        return view_h - GROUND_H

    ground_y = view_h - GROUND_H

    if kind == "side_scroll":
        width_tiles = max(30, min(160, int(params.get("width_tiles") or 42)))
        world_w = width_tiles * TILE
        n_gaps = max(0, min(6, int(params.get("gaps") or 0)))
        n_plat = max(1, min(14, int(params.get("platform_count") or 6)))
        gap_w = TILE * 3
        cols = max(1, width_tiles // 8)
        gap_cols = set(rng.sample(range(4, max(5, cols - 4)), n_gaps)) if cols > 8 and n_gaps else set()
        x, col = 0, 0
        while col < cols:
            seg_w = 8 * TILE
            if col in gap_cols and x + seg_w + gap_w < world_w - TILE * 4:
                x += seg_w + gap_w
            out["segments"].append((x, x + seg_w, ground_y))
            col += 1
            x += seg_w
        out["world_w"] = max(view_w, x)
        platforms = []
        for _ in range(n_plat):
            pw = rng.randint(3, 6) * TILE
            px = rng.randint(TILE * 4, max(TILE * 5, int(out["world_w"]) - TILE * 8))
            py = ground_y - rng.randint(3, 5) * TILE
            platforms.append((px, py, pw))
        out["platforms"] = platforms
        out["player_spawn"] = (TILE * 2, ground_y - 60)
        out["kill_y"] = ground_y + 240
        out["camera_limits"] = {"left": 0, "top": 0, "right": int(out["world_w"]), "bottom": view_h}
        out["anchors"] = [px + pw / 2 for (px, py, pw) in platforms] or [view_w / 2]
        out["top_at"] = lambda ax: top_of(ax, platforms)
        if design["rules"]["win"]["type"] == "reach_finish":
            out["finish"] = (out["world_w"] - TILE * 2, ground_y - 40)

    elif kind == "auto_run":
        width_tiles = max(60, min(400, int(params.get("width_tiles") or 220)))
        world_w = width_tiles * TILE
        out["segments"].append((0, world_w, ground_y))
        out["player_spawn"] = (TILE * 2, ground_y - 60)
        out["finish"] = (world_w - TILE * 3, ground_y - 40)
        out["camera_limits"] = {"left": 0, "top": 0, "right": int(world_w), "bottom": view_h}

    elif kind == "arena":
        wall = max(TILE, min(96, int(params.get("wall") or 32)))
        out["walls"] = [
            (view_w / 2, wall / 2, view_w, wall),
            (view_w / 2, view_h - wall / 2, view_w, wall),
            (wall / 2, view_h / 2, wall, view_h),
            (view_w - wall / 2, view_h / 2, wall, view_h),
        ]
        n_obs = max(0, min(10, int(params.get("obstacles") or 3)))
        for _ in range(n_obs):
            bw = rng.randint(2, 4) * TILE
            bh = rng.randint(2, 3) * TILE
            bx = rng.randint(int(wall + bw), max(int(wall + bw) + 1, int(view_w - wall - bw)))
            by = rng.randint(int(wall + bh), max(int(wall + bh) + 1, int(ground_y - bh)))
            out["obstacles"].append((bx, by, bw, bh))
        n_sp = max(2, min(10, int(params.get("spawn_points") or 6)))
        for i in range(n_sp):
            side = i % 4
            if side == 0:
                out["spawns"].append((view_w * 0.2 + i * 30, wall + 40))
            elif side == 1:
                out["spawns"].append((view_w * 0.8 - i * 30, wall + 40))
            elif side == 2:
                out["spawns"].append((wall + 40, view_h * 0.5 + i * 20))
            else:
                out["spawns"].append((view_w - wall - 40, view_h * 0.5 - i * 20))
        out["player_spawn"] = (view_w / 2, view_h / 2)
        out["camera_limits"] = {"left": 0, "top": 0, "right": view_w, "bottom": view_h}

    elif kind == "explicit":
        out["platforms"] = [(p[0], p[1], p[2]) for p in (lay.get("platforms") or [])]
        out["walls"] = [(w0[0], w0[1], w0[2], w0[3]) for w0 in (lay.get("walls") or [])]
        out["spawns"] = [(s[0], s[1]) for s in (lay.get("spawns") or [])]
        fin = lay.get("finish")
        if fin:
            out["finish"] = (fin[0], fin[1])
        if lay.get("player_spawn"):
            out["player_spawn"] = (lay["player_spawn"][0], lay["player_spawn"][1])
        maxx = [p[0] + p[2] for p in out["platforms"]] + [w0[0] + w0[2] for w0 in out["walls"]]
        out["world_w"] = max(view_w, int(max(maxx + [view_w]) + 64))
        out["camera_limits"] = {"left": 0, "top": 0, "right": out["world_w"], "bottom": view_h}

    # ---- reparto de las posiciones que el autor no fijó
    for ent in design["entities"]:
        eid = ent["id"]
        pos = ent.get("positions")
        if pos:
            out["placement"][eid] = [(float(p[0]), float(p[1])) for p in pos]
            continue
        cnt = int(ent.get("count") or 0)
        if cnt <= 0 or ent["role"] in ("prop", "trigger") or ent.get("logic") == "gdscript":
            continue        # las estructuras del autor VAN donde él dice (validación lo exige)
        role = ent["role"]
        behavior = ent.get("behavior")
        if kind == "arena" and role == "enemy" \
                and (design["rules"]["win"].get("params") or {}).get("enemy_id") == eid:
            continue        # en arena, el enemigo del spawner de oleadas no se pre-coloca
        if kind == "side_scroll":
            anchors = out.get("anchors") or [view_w / 2]
            for i in range(cnt):
                ax = anchors[i % len(anchors)] + rng.randint(-40, 40)
                ty = out["top_at"](ax) if out["top_at"] else ground_y
                if role == "collectible":
                    place(eid, ax, ty - 42)
                elif role == "enemy":
                    place(eid, ax, ty - 60)
                elif role == "pickup":
                    place(eid, ax, ty - 48)
                elif role == "obstacle":
                    place(eid, ax, ground_y - 24)
                elif role == "finish":
                    place(eid, out["world_w"] - TILE * 2, ground_y - 40)
                else:
                    place(eid, ax, ty - 44)
        elif kind == "auto_run":
            span = max(1, out["world_w"] - TILE * 6)
            for i in range(cnt):
                x = TILE * 4 + (i + rng.random() * 0.5) * (span / max(1, cnt + 4))
                if role == "collectible":
                    place(eid, x, ground_y - 90 - rng.randint(0, 3) * TILE)
                elif role == "obstacle":
                    place(eid, x, ground_y - 28)
                elif role == "enemy":
                    place(eid, x, ground_y - 60)
                elif role == "pickup":
                    place(eid, x, ground_y - 70)
                else:
                    place(eid, x, ground_y - 50)
        elif kind == "arena":
            wall = max(TILE, min(96, int(params.get("wall") or 32)))
            for _ in range(cnt):
                x = rng.randint(wall + 60, max(wall + 61, view_w - wall - 60))
                y = rng.randint(wall + 60, max(wall + 61, int(ground_y - 60)))
                place(eid, x, y)
        else:  # explicit: reparto sobre las plataformas del autor
            plat_list = out["platforms"] or []
            for i in range(cnt):
                if plat_list:
                    px, py, pw = plat_list[i % len(plat_list)]
                    place(eid, px + pw / 2 + rng.randint(-30, 30), py - 44)
                else:
                    place(eid, rng.randint(80, max(90, view_w - 80)),
                          rng.randint(80, max(90, int(ground_y - 60))))
    return out


# =============================================================== scripts GDScript

def _action_by_role(design: dict) -> dict[str, str]:
    out = {}
    for a in (design.get("input") or {}).get("actions") or []:
        out[a["role"]] = a["name"]
    return out


def _input_actions_gd(design: dict) -> str:
    """Bloque GDScript que registra las acciones del AUTOR en el InputMap.

    keys: nombres KEY_* de Godot (KEY_LEFT...) o acciones ya existentes (ui_*).
    """
    lines = [
        "const ACTIONS := [",
    ]
    for a in (design.get("input") or {}).get("actions") or []:
        keys = []
        for k in a.get("keys") or []:
            if k.startswith("ui_"):
                keys.append(f'["action", "{k}"]')
            else:
                keys.append(f'["key", {k}]')
        lines.append(f"\t[{a['name']!r}, [{', '.join(keys)}]],")
    lines.append("]")
    lines.append("")
    lines.append("func _register_actions() -> void:")
    lines.append("\tfor a in ACTIONS:")
    lines.append("\t\tif not InputMap.has_action(a[0]):")
    lines.append("\t\t\tInputMap.add_action(a[0])")
    lines.append("\t\tfor spec in a[1]:")
    lines.append("\t\t\tvar ev := InputEventKey.new()")
    lines.append("\t\t\tif spec[0] == \"action\":")
    lines.append("\t\t\t\tcontinue")
    lines.append("\t\t\tev.physical_keycode = spec[1] as Key")
    lines.append("\t\t\tif not InputMap.action_has_event(a[0], ev):")
    lines.append("\t\t\t\tInputMap.action_add_event(a[0], ev)")
    lines.append("")
    return "\n".join(lines)


def _player_script(design: dict, layout: dict) -> str:
    """Controlador de personaje GENÉRICO con el modo de movimiento del diseño."""
    p = design["player"]
    mode = p["movement"]
    acts = _action_by_role(design)
    left = acts.get("move_left", "")
    right = acts.get("move_right", "")
    up = acts.get("move_up", "")
    down = acts.get("move_down", "")
    jump = acts.get("jump", "")
    fire = acts.get("fire", "")
    hp = int(p.get("hp") or 0)
    mode_respawn = mode in ("side_scroll", "auto_run")
    kill_y = layout["kill_y"] if mode_respawn else -1
    fire_cfg = p.get("fire") or {}
    has_fire = bool(fire)
    speed = _n(float(p.get("speed") or 300))
    parts: list[str] = []
    a = parts.append
    a("extends CharacterBody2D")
    a("")
    a("# Componente GENÉRICO de jugador compilado desde el DesignDoc de la IA.")
    a(f"# Modo de movimiento: {mode}. Acciones usadas: "
      f"{', '.join(x for x in (left, right, up, down, jump, fire) if x)}")
    a("")
    a(f"const SPEED := {speed}")
    if mode_respawn:
        a(f"const JUMP_VELOCITY := {_n(float(p.get('jump_velocity') or -520))}")
        a(f"const GRAVITY := {_n(float(p.get('gravity') or 1300))}")
        a(f"const MAX_JUMPS := {int(p.get('max_jumps') or 1)}")
        a(f"const KILL_Y := {_n(kill_y)}")
    a("const INVULN_TIME := 0.8")
    if hp:
        a(f"const MAX_HP := {hp}")
    if has_fire:
        a(f"const FIRE_COOLDOWN := {_n(float(fire_cfg.get('cooldown') or 0.45))}")
        a(f"const BULLET_SPEED := {_n(float(fire_cfg.get('bullet_speed') or 640))}")
        a('const BulletScene := preload("res://scenes/bullet.tscn")')
    a("")
    a("var _jumps_left := 0")
    a("var _invuln := 0.0")
    a("var _facing := 1.0")
    if has_fire:
        a("var _cooldown := 0.0")
    if hp:
        a("var hp: int = MAX_HP")
    a("var spawn_point: Vector2")
    a("")
    a(_input_actions_gd(design))
    a("")
    a("func _ready() -> void:")
    a("\t_register_actions()")
    a('\tadd_to_group("player")')
    a("\tspawn_point = global_position")
    a("")
    a("func _physics_process(delta: float) -> void:")
    a("\tif _invuln > 0.0:")
    a("\t\t_invuln -= delta")
    if has_fire:
        a("\t_cooldown -= delta")
    if mode == "side_scroll":
        a("\tif not is_on_floor():")
        a("\t\tvelocity.y += GRAVITY * delta")
        a("\telse:")
        a("\t\t_jumps_left = MAX_JUMPS")
        if jump:
            a(f"\tif Input.is_action_just_pressed({jump!r}) and _jumps_left > 0:")
            a("\t\tvelocity.y = JUMP_VELOCITY")
            a("\t\t_jumps_left -= 1")
            a('\t\tget_tree().call_group("sfx", "play", "jump")')
        a("\tvar dir := 0.0")
        if left:
            a(f"\tif Input.is_action_pressed({left!r}):")
            a("\t\tdir -= 1.0")
        if right:
            a(f"\tif Input.is_action_pressed({right!r}):")
            a("\t\tdir += 1.0")
        a("\tif dir != 0.0:")
        a("\t\tvelocity.x = dir * SPEED")
        a("\t\t_facing = dir")
        a("\telse:")
        a("\t\tvelocity.x = move_toward(velocity.x, 0.0, SPEED)")
        a("\tif global_position.y > KILL_Y:")
        a("\t\t_die()")
        a("\t\treturn")
    elif mode == "top_down":
        a("\tvar dir := Vector2.ZERO")
        if left:
            a(f"\tif Input.is_action_pressed({left!r}):")
            a("\t\tdir.x -= 1.0")
        if right:
            a(f"\tif Input.is_action_pressed({right!r}):")
            a("\t\tdir.x += 1.0")
        if up:
            a(f"\tif Input.is_action_pressed({up!r}):")
            a("\t\tdir.y -= 1.0")
        if down:
            a(f"\tif Input.is_action_pressed({down!r}):")
            a("\t\tdir.y += 1.0")
        a("\tif dir.length() > 0.1:")
        a("\t\tvelocity = dir.normalized() * SPEED")
        a("\t\tif absf(dir.x) > 0.1:")
        a("\t\t\t_facing = signf(dir.x)")
        a("\telse:")
        a("\t\tvelocity = Vector2.ZERO")
    else:  # auto_run
        a("\tif not is_on_floor():")
        a("\t\tvelocity.y += GRAVITY * delta")
        a("\telse:")
        a("\t\t_jumps_left = MAX_JUMPS")
        if jump:
            a(f"\tif Input.is_action_just_pressed({jump!r}) and _jumps_left > 0:")
            a("\t\tvelocity.y = JUMP_VELOCITY")
            a("\t\t_jumps_left -= 1")
            a('\t\tget_tree().call_group("sfx", "play", "jump")')
        a("\tvelocity.x = SPEED")
        a("\t_facing = 1.0")
    if has_fire:
        if fire:
            a(f"\tif Input.is_action_pressed({fire!r}) and _cooldown <= 0.0:")
            a("\t\t_shoot()")
            a("\t\t_cooldown = FIRE_COOLDOWN")
    a("\tmove_and_slide()")
    a("")
    a("func hurt(amount: int = 1) -> void:")
    a("\tif _invuln > 0.0:")
    a("\t\treturn")
    a("\t_invuln = INVULN_TIME")
    a('\tget_tree().call_group("sfx", "play", "hurt")')
    if hp:
        a("\thp -= amount")
        a('\tget_tree().call_group("game", "player_hp_changed", hp)')
        a("\tif hp <= 0:")
        a("\t\t_die()")
        a("\telse:")
        a("\t\t_respawn()" if mode_respawn else "\t\tpass")
    else:
        a("\t_die()")
    a("")
    if hp:
        a("func heal(amount: int = 1) -> void:")
        a("\thp = mini(hp + amount, MAX_HP)")
        a('\tget_tree().call_group("game", "player_hp_changed", hp)')
        a("")
    a("func _die() -> void:")
    a('\tget_tree().call_group("game", "player_died")')
    if mode_respawn:
        a('\tcall_deferred("_respawn")')
    a("")
    if mode_respawn:
        a("func _respawn() -> void:")
        a("\tglobal_position = spawn_point")
        a("\tvelocity = Vector2.ZERO")
        a("")
    if has_fire:
        a("func _shoot() -> void:")
        a("\tvar b := BulletScene.instantiate()")
        a("\tvar dirv := Vector2(_facing, 0)")
        a('\tfor e in get_tree().get_nodes_in_group("enemy"):')
        a("\t\tvar en := e as Node2D")
        a("\t\tif en != null:")
        a("\t\t\tdirv = (en.global_position - global_position).normalized()")
        a("\t\t\tbreak")
        a("\tb.direction = dirv")
        a("\tb.speed = BULLET_SPEED")
        a("\tb.global_position = global_position + dirv * 34.0")
        a("\tget_parent().add_child(b)")
        a('\tget_tree().call_group("sfx", "play", "shoot")')
        a("")
    return "\n".join(parts) + "\n"


def _game_controller_script(design: dict, layout: dict) -> str:
    rules = design["rules"]
    win = rules["win"]["type"]
    lose = rules["lose"]
    lives = int(rules.get("lives") or 3)
    total_collect = max(1, sum(int(e.get("count") or 0) for e in design["entities"]
                               if e["role"] == "collectible"))
    wp = rules["win"].get("params") or {}
    waves_total = max(1, int(wp.get("count") or 3))
    finish_x = _n(layout["finish"][0]) if layout.get("finish") else "0"
    hud = set(design.get("hud") or [])
    save_enabled = "save_data" in (design.get("capabilities") or [])
    parts: list[str] = []
    a = parts.append
    a("extends Node2D")
    a("")
    a("# Controlador GENÉRICO de partida compilado desde el DesignDoc de la IA:")
    a(f"# victoria={win}, derrota={lose}, HUD={sorted(hud)}.")
    a("")
    a(f'const WIN_TYPE := "{win}"')
    a(f"const TOTAL_COLLECT := {total_collect}")
    a(f"const WAVES_TOTAL := {waves_total}")
    a(f"const FINISH_X := {finish_x}")
    a(f'const LOSE_TYPE := "{lose}"')
    a(f"const LIVES_MAX := {lives}")
    a(f"const SAVE_ENABLED := {'true' if save_enabled else 'false'}")
    a(f'const SAVE_KEY := "{_safe_id(design["title"])[:32]}"')
    a("var score := 0")
    a("var lives := LIVES_MAX")
    a("var wave := 0")
    a("var enemies_alive := 0")
    a("var waves_left := WAVES_TOTAL")
    a("var game_over := false")
    a("var _best := 0.0")
    label_for = {"score": "ScoreLabel", "lives": "LivesLabel", "hp": "HPLabel",
                 "distance": "DistLabel", "wave": "WaveLabel"}
    for h in ("score", "lives", "hp", "distance", "wave"):
        if h in hud:
            a(f"@onready var {h}_label: Label = $HUD/{label_for[h]}")
    a("@onready var win_label: Label = $HUD/WinLabel")
    a("@onready var lose_label: Label = $HUD/LoseLabel")
    a("")
    a("func _ready() -> void:")
    a('\tadd_to_group("game")')
    a('\tadd_to_group("sfx")')
    a("\twin_label.visible = false")
    a("\tlose_label.visible = false")
    a("\tif SAVE_ENABLED:")
    a("\t\t_load_best()")
    a("\t_update_hud()")
    a("")
    a("func _process(_delta: float) -> void:")
    a("\tif game_over:")
    a("\t\treturn")
    if "distance" in hud:
        a('\tvar players := get_tree().get_nodes_in_group("player")')
        a("\tif players.size() > 0:")
        a("\t\tvar pl := players[0] as Node2D")
        a("\t\tif pl != null:")
        a('\t\t\tdistance_label.text = "Distancia: %d m" % int(pl.global_position.x / 40.0)')
    # La llegada por coordenada X solo es válida para movimiento horizontal.
    # En top_down/explicit la meta se activa por la señal body_entered del nodo
    # finish; comparar solo X provocaba victoria instantánea al compartir X
    # entre el spawn y la salida.
    has_finish_entity = any(e.get("role") == "finish" for e in design["entities"])
    movement = (design.get("player") or {}).get("movement")
    if win == "reach_finish" and movement in ("side_scroll", "auto_run") and not has_finish_entity:
        a('\tvar ps := get_tree().get_nodes_in_group("player")')
        a("\tif ps.size() > 0:")
        a("\t\tvar p2 := ps[0] as Node2D")
        a("\t\tif p2 != null and p2.global_position.x >= FINISH_X:")
        a("\t\t\twin()")
    a("")
    a("func play(sfx_name: String) -> void:")
    a('\tvar s := get_node_or_null("Sfx_" + sfx_name)')
    a("\tif s != null:")
    a("\t\ts.play()")
    a("")
    a("func add_score(amount: int = 1) -> void:")
    a("\tif game_over:")
    a("\t\treturn")
    a("\tscore += amount")
    a("\t_update_hud()")
    a('\tif WIN_TYPE == "collect_all" and score >= TOTAL_COLLECT:')
    a("\t\twin()")
    a("")
    a("func player_died() -> void:")
    a("\tif game_over:")
    a("\t\treturn")
    a('\tif LOSE_TYPE == "hp_zero":')
    a("\t\treturn          # la vida la lleva el jugador (hp), no las vidas")
    a("\tlives -= 1")
    a("\t_update_hud()")
    a("\tif lives <= 0:")
    a("\t\tlose()")
    a("")
    a("func player_hp_changed(current_hp: int) -> void:")
    a("\tif game_over:")
    a("\t\treturn")
    if "hp" in hud:
        a('\thp_label.text = "Vida: %d" % current_hp')
    a('\tif LOSE_TYPE == "hp_zero" and current_hp <= 0:')
    a("\t\tlose()")
    a("")
    a("func enemy_killed() -> void:")
    a("\tif game_over:")
    a("\t\treturn")
    a("\tenemies_alive = maxi(enemies_alive - 1, 0)")
    a('\tif WIN_TYPE == "survive_waves" and waves_left <= 0 and enemies_alive <= 0:')
    a("\t\twin()")
    a("")
    a("func wave_launched(n: int, count: int) -> void:")
    a("\twave = n")
    a("\twaves_left = WAVES_TOTAL - n")
    a("\tenemies_alive = count")
    a("\t_update_hud()")
    a("")
    a("func pickup_taken() -> void:")
    a('\tget_tree().call_group("sfx", "play", "pickup")')
    a("")
    a("func win() -> void:")
    a("\tif game_over:")
    a("\t\treturn")
    a("\tgame_over = true")
    a("\twin_label.visible = true")
    a('\tget_tree().call_group("sfx", "play", "win")')
    a("\t_save_best()")
    a("")
    a("func lose() -> void:")
    a("\tif game_over:")
    a("\t\treturn")
    a("\tgame_over = true")
    a("\tlose_label.visible = true")
    a('\tget_tree().call_group("sfx", "play", "lose")')
    a("\t_save_best()")
    a("")
    a("func _update_hud() -> void:")
    if "score" in hud:
        a('\tscore_label.text = "Puntos: %d" % score')
    if "lives" in hud:
        a('\tlives_label.text = "Vidas: %d" % lives')
    if "wave" in hud:
        a('\twave_label.text = "Oleada %d" % wave')
    if "hp" in hud:
        a('\tvar hs := get_tree().get_nodes_in_group("player")')
        a("\tif hs.size() > 0 and \"hp\" in hs[0]:")
        a('\t\thp_label.text = "Vida: %d" % int(hs[0].hp)')
    a("")
    a("func _load_best() -> void:")
    a("\tvar f := ConfigFile.new()")
    a("\tif f.load(\"user://hipergames_record.cfg\") == OK:")
    a("\t\t_best = float(f.get_value(\"design\", SAVE_KEY, 0.0))")
    a("")
    a("func _save_best() -> void:")
    a("\tif not SAVE_ENABLED or score <= _best:")
    a("\t\treturn")
    a("\t_best = float(score)")
    a("\tvar f := ConfigFile.new()")
    a("\tf.set_value(\"design\", SAVE_KEY, _best)")
    a('\tf.save("user://hipergames_record.cfg")')
    a("")
    return "\n".join(parts) + "\n"


def _entity_script(ent: dict) -> str | None:
    """Script del COMPONENTE genérico según rol/comportamiento, con parámetros."""
    eid = _safe_id(ent["id"])
    params = ent.get("params") or {}
    role = ent["role"]
    behavior = ent.get("behavior") or "none"
    damage = int(params.get("damage") or 1)
    if role == "collectible":
        value = int(params.get("value") or 1)
        sfx = ent.get("sfx") or "collect"
        return "\n".join([
            "extends Area2D",
            "",
            f"# Componente coleccionable (valor {value}) — parámetros del DesignDoc.",
            "",
            "func _ready() -> void:",
            '\tadd_to_group("collectible")',
            "\tbody_entered.connect(_on_body)",
            "",
            "func _on_body(body: Node) -> void:",
            '\tif body.is_in_group("player"):',
            f'\t\tget_tree().call_group("sfx", "play", {sfx!r})',
            f"\t\tget_tree().call_group(\"game\", \"add_score\", {value})",
            "\t\tqueue_free()",
            "",
        ]) + "\n"
    if role == "pickup":
        heal = int(params.get("heal") or 1)
        return "\n".join([
            "extends Area2D",
            "",
            f"# Componente botiquín (+{heal} vida).",
            "",
            "func _ready() -> void:",
            '\tadd_to_group("pickup")',
            "\tbody_entered.connect(_on_body)",
            "",
            "func _on_body(body: Node) -> void:",
            '\tif body.is_in_group("player") and body.has_method("heal"):',
            f"\t\tbody.heal({heal})",
            '\t\tget_tree().call_group("game", "pickup_taken")',
            "\t\tqueue_free()",
            "",
        ]) + "\n"
    if role == "obstacle":
        return "\n".join([
            "extends Area2D",
            "",
            f"# Componente obstáculo ({damage} daño, desaparece al golpear).",
            "",
            "func _ready() -> void:",
            '\tadd_to_group("obstacle")',
            "\tbody_entered.connect(_on_body)",
            "",
            "func _on_body(body: Node) -> void:",
            '\tif body.is_in_group("player") and body.has_method("hurt"):',
            f"\t\tbody.hurt({damage})",
            "\t\tqueue_free()",
            "",
        ]) + "\n"
    if role == "finish":
        return "\n".join([
            "extends Area2D",
            "",
            "# Componente meta: al alcanzarla, la partida se gana.",
            "",
            "func _ready() -> void:",
            '\tadd_to_group("finish")',
            "\tbody_entered.connect(_on_body)",
            "",
            "func _on_body(body: Node) -> void:",
            '\tif body.is_in_group("player"):',
            '\t\tget_tree().call_group("game", "win")',
            "",
        ]) + "\n"
    if role == "enemy":
        if behavior == "patrol":
            speed = _n(float(params.get("speed") or 70))
            rng_p = _n(float(params.get("move_range") or 120))
            return "\n".join([
                "extends Area2D",
                "",
                "# Componente de enemigo PATRULLA (movimiento sinusoidal horizontal).",
                f"const SPEED := {speed}",
                f"const MOVE_RANGE := {rng_p}",
                f"const DAMAGE := {damage}",
                "",
                "var _origin: Vector2",
                "var _time := 0.0",
                "",
                "func _ready() -> void:",
                '\tadd_to_group("enemy")',
                "\t_origin = global_position",
                "\tbody_entered.connect(_on_body)",
                "",
                "func _process(delta: float) -> void:",
                "\t_time += delta",
                "\tvar omega := SPEED / maxf(MOVE_RANGE, 1.0)",
                "\tglobal_position.x = _origin.x + sin(_time * omega) * MOVE_RANGE",
                "",
                "func _on_body(body: Node) -> void:",
                '\tif body.is_in_group("player") and body.has_method("hurt"):',
                f"\t\tbody.hurt({damage})",
                "",
                "func take_damage(_amount: int) -> void:",
                '\tget_tree().call_group("game", "enemy_killed")',
                "\tqueue_free()",
                "",
            ]) + "\n"
        if behavior == "chase":
            speed = _n(float(params.get("speed") or 110))
            return "\n".join([
                "extends CharacterBody2D",
                "",
                f"# Componente de enemigo PERSECUTOR (velocidad {speed}).",
                f"const SPEED := {speed}",
                f"const DAMAGE := {damage}",
                "",
                "func _ready() -> void:",
                '\tadd_to_group("enemy")',
                '\tvar hurt := get_node_or_null("HurtBox")',
                "\tif hurt != null:",
                "\t\thurt.body_entered.connect(_on_touch)",
                "",
                "func _physics_process(_delta: float) -> void:",
                '\tvar players := get_tree().get_nodes_in_group("player")',
                "\tif players.size() == 0:",
                "\t\treturn",
                "\tvar target := players[0] as Node2D",
                "\tif target == null:",
                "\t\treturn",
                "\tvelocity = (target.global_position - global_position).normalized() * SPEED",
                "\tmove_and_slide()",
                "",
                "func _on_touch(body: Node) -> void:",
                '\tif body.is_in_group("player") and body.has_method("hurt"):',
                f"\t\tbody.hurt({damage})",
                "",
                "func take_damage(_amount: int) -> void:",
                '\tget_tree().call_group("game", "enemy_killed")',
                "\tqueue_free()",
                "",
            ]) + "\n"
        if behavior == "shoot":
            speed = _n(float(params.get("speed") or 60))
            cool = _n(float(params.get("fire_cooldown") or 2.2))
            bspeed = _n(float(params.get("bullet_speed") or 300))
            scene = f"res://scenes/bullet_{eid}.tscn"
            return "\n".join([
                "extends CharacterBody2D",
                "",
                "# Componente de enemigo TIRADOR (mantiene distancia y dispara).",
                f"const SPEED := {speed}",
                f"const FIRE_COOLDOWN := {cool}",
                f"const BULLET_SPEED := {bspeed}",
                f"const DAMAGE := {damage}",
                f'const BulletScene := preload("{scene}")',
                "const SAFE_DISTANCE := 260.0",
                "",
                "var _cooldown := FIRE_COOLDOWN",
                "",
                "func _physics_process(delta: float) -> void:",
                '\tvar players := get_tree().get_nodes_in_group("player")',
                "\tif players.size() == 0:",
                "\t\treturn",
                "\tvar target := players[0] as Node2D",
                "\tif target == null:",
                "\t\treturn",
                "\tvar to_target := target.global_position - global_position",
                "\tif to_target.length() > SAFE_DISTANCE:",
                "\t\tvelocity = to_target.normalized() * SPEED",
                "\telse:",
                "\t\tvelocity = to_target.normalized().orthogonal() * SPEED * 0.6",
                "\t_cooldown -= delta",
                "\tif _cooldown <= 0.0:",
                "\t\t_shoot(to_target.normalized())",
                "\t\t_cooldown = FIRE_COOLDOWN",
                "\tmove_and_slide()",
                "",
                "func _shoot(dir: Vector2) -> void:",
                "\tvar b := BulletScene.instantiate()",
                "\tb.direction = dir",
                "\tb.damage = DAMAGE",
                "\tb.global_position = global_position + dir * 22.0",
                "\tget_parent().add_child(b)",
                '\tget_tree().call_group("sfx", "play", "shoot")',
                "",
                "func take_damage(_amount: int) -> void:",
                '\tget_tree().call_group("game", "enemy_killed")',
                "\tqueue_free()",
                "",
            ]) + "\n"
    return None


def _waves_spawner_script(design: dict, enemy_scene_path: str) -> str:
    wp = (design["rules"]["win"].get("params") or {})
    count = max(1, min(12, int(wp.get("count") or 3)))
    base = max(1, min(8, int(wp.get("base") or 2)))
    interval = _n(float(wp.get("interval") or 1.0))
    grow = max(0, min(4, int(wp.get("grow") or 1)))
    return "\n".join([
        "extends Node2D",
        "",
        "# Componente generador de OLEADAS (parámetros del DesignDoc).",
        f'const EnemyScene := preload("{enemy_scene_path}")',
        f"const WAVES := {count}",
        f"const BASE_PER_WAVE := {base}",
        f"const GROWTH := {grow}",
        f"const INTERVAL := {interval}",
        "",
        "var _wave := 0",
        "",
        "func _ready() -> void:",
        '\tadd_to_group("waves")',
        "\t_launch_next_wave.call_deferred()",
        "",
        "func _launch_next_wave() -> void:",
        "\tif _wave >= WAVES:",
        "\t\treturn",
        "\t_wave += 1",
        "\tvar n := BASE_PER_WAVE + (_wave - 1) * GROWTH",
        '\tget_tree().call_group("game", "wave_launched", _wave, n)',
        "\t_spawn_wave.call_deferred(n)",
        "",
        "func _spawn_wave(n: int) -> void:",
        '\tvar points := get_tree().get_nodes_in_group("spawn_point")',
        "\tif points.size() == 0:",
        "\t\treturn",
        "\tfor i in range(n):",
        "\t\tawait get_tree().create_timer(INTERVAL).timeout",
        "\t\tif not is_inside_tree():",
        "\t\t\treturn",
        "\t\tvar p := points[i % points.size()] as Node2D",
        "\t\tif p == null:",
        "\t\t\tcontinue",
        "\t\tvar e := EnemyScene.instantiate()",
        "\t\te.global_position = p.global_position",
        "\t\tget_parent().add_child(e)",
        "",
    ]) + "\n"


def _playtest_probe(design: dict) -> dict | None:
    """Sonda dura de CONTROL: qué acción pulsar y qué desplazamiento exigir.

    Es una INVARIANTE técnica (no creativa): el jugador debe desplazarse de
    verdad con input real. side_scroll/top_down pulsan la acción de movimiento
    horizontal; auto_run avanza solo (se exige avance sin pulsar nada).
    """
    mode = (design.get("player") or {}).get("movement")
    acts = _action_by_role(design)
    if mode == "auto_run":
        return {"mode": "auto"}
    if mode in ("side_scroll", "top_down"):
        right = acts.get("move_right")
        left = acts.get("move_left")
        if right:
            return {"mode": "press", "action": right, "dir": 1}
        if left:
            return {"mode": "press", "action": left, "dir": -1}
        if mode == "top_down" and (acts.get("move_up") or acts.get("move_down")):
            return None          # top_down con solo eje vertical: la sonda de eje la cubre la IA
    return None


def _playtest_driver_script(design: dict) -> str:
    """Driver de playtest GENERADO desde el plan de pruebas de la IA.

    Además de los pasos del autor, el driver SIEMPRE ejecuta dos invariantes
    DURAS de jugabilidad (no negociables, independientes de lo que planee la
    IA — son las que impiden que un juego roto vuelva a pasar la verificación):

      1. INVARIANTE DE ARRANQUE: tras 45 frames SIN tocar nada, la partida
         sigue en juego (game_over == false) y las etiquetas de VICTORIA y
         DERROTA están ocultas. Mata el bug "abro el juego y ya está ganado".
      2. SONDA DE CONTROL: se pulsa la acción de movimiento REAL del diseño
         (Input.action_press) y el jugador DEBE desplazarse; en auto_run debe
         avanzar solo. Mata el bug "solo imágenes, no hay control".
    """
    steps = (design.get("playtest") or {}).get("steps") or []
    probe = _playtest_probe(design)
    code: list[str] = []
    a = code.append
    a("extends SceneTree")
    a("")
    a("# Driver de playtest GENERADO desde el plan de pruebas del DesignDoc.")
    a("# Invariantes duras de arranque + sonda de control + pasos de la IA.")
    a("# Éxito = quit(0); cualquier expectativa rota = quit(1).")
    a("")
    a("var _scene: Node = null")
    a("")
    a("func _initialize() -> void:")
    a("\t_run.call_deferred()")
    a("")
    a("func _run() -> void:")
    a('\tvar packed: PackedScene = load("res://scenes/main.tscn")')
    a("\tif packed == null:")
    a('\t\t_fail("no se pudo cargar res://scenes/main.tscn")')
    a("\t\treturn")
    a("\t_scene = packed.instantiate()")
    a("\tpacked = null")
    a("\troot.add_child(_scene)")
    a("\tawait physics_frame")
    a("\tawait physics_frame")
    a('\tvar player := _scene.get_node_or_null("Player") as Node2D')
    a("\tif player == null:")
    a('\t\t_fail("no hay nodo Player")')
    a("\t\treturn")
    # ---------- INVARIANTE DE ARRANQUE (dura, siempre) ----------
    a("\tfor i in range(45):")
    a("\t\tawait physics_frame")
    a("\tvar game_n := get_nodes_in_group(\"game\")")
    a("\tif game_n.size() == 0:")
    a('\t\t_fail("no hay nodo del grupo \'game\' (controlador de partida)")')
    a("\t\treturn")
    a("\tif bool(game_n[0].game_over):")
    a('\t\t_fail("INVARIANTE DE ARRANQUE ROTA: game_over=true sin que el jugador hiciera NADA '
    '(victoria/derrota instantánea)")')
    a("\t\treturn")
    a('\tvar wl := _scene.get_node_or_null("HUD/WinLabel") as Label')
    a("\tif wl == null:")
    a('\t\t_fail("falta HUD/WinLabel en la escena")')
    a("\t\treturn")
    a("\tif wl.visible:")
    a('\t\t_fail("INVARIANTE DE ARRANQUE ROTA: la VICTORIA ya es visible al arrancar (sin jugar)")')
    a("\t\treturn")
    a('\tvar ll := _scene.get_node_or_null("HUD/LoseLabel") as Label')
    a("\tif ll == null:")
    a('\t\t_fail("falta HUD/LoseLabel en la escena")')
    a("\t\treturn")
    a("\tif ll.visible:")
    a('\t\t_fail("INVARIANTE DE ARRANQUE ROTA: la DERROTA ya es visible al arrancar (sin jugar)")')
    a("\t\treturn")
    # ---------- SONDA DE CONTROL (dura, siempre) ----------
    # No consume el nivel: tras probar el control, el jugador vuelve EXACTAMENTE
    # a su punto de partida y velocidad cero, para que los pasos del autor
    # empiecen donde él los diseñó.
    if probe and probe["mode"] == "press":
        act = probe["action"]
        sign = "-" if probe["dir"] < 0 else ""
        a(f"\t# sonda de control: pulsar '{act}' y EXIGIR desplazamiento real")
        a("\tvar probe_home := player.global_position")
        a("\tvar px0 := player.global_position.x")
        a(f"\tInput.action_press({act!r})")
        a("\tfor i in range(36):")
        a("\t\tawait physics_frame")
        a(f"\tInput.action_release({act!r})")
        a(f"\tif player.global_position.x - px0 {sign}< 40.0:")
        a(f'\t\t_fail("SONDA DE CONTROL ROTA: pulsar \'{act}\' NO mueve al jugador '
        '(solo imágenes, sin control)")')
        a("\t\treturn")
        a("\tplayer.global_position = probe_home")
        a("\tplayer.velocity = Vector2.ZERO")
        a("\tfor i in range(6):")
        a("\t\tawait physics_frame")
    elif probe and probe["mode"] == "auto":
        a("\t# Aísla la sonda de control de los obstáculos del nivel: aquí se mide")
        a("\t# el movimiento automático, no la capacidad de esquivar ni sobrevivir.")
        a('\tfor hazard in get_nodes_in_group("obstacle"):')
        a("\t\tif hazard is Area2D:")
        a("\t\t\thazard.monitoring = false")
        a('\tfor enemy in get_nodes_in_group("enemy"):')
        a("\t\tif enemy is Area2D:")
        a("\t\t\tenemy.monitoring = false")
        a("\tvar px0 := player.global_position.x")
        a("\tfor i in range(40):")
        a("\t\tawait physics_frame")
        a("\tif player.global_position.x - px0 < 60.0:")
        a('\t\t_fail("SONDA DE CONTROL ROTA: el jugador auto_run no avanza")')
        a("\t\treturn")
        a("\tplayer.global_position.x = px0")
        a("\tplayer.velocity = Vector2.ZERO")
        a("\tfor i in range(6):")
        a("\t\tawait physics_frame")
    else:
        a("\t# (sonda de control vertical la cubre el plan de pruebas del autor)")
    a("\tvar x0 := 0.0")
    a("\tvar y0 := 0.0")
    a("\tvar tps: Array = []")
    a("\tvar t_node: Node2D = null")
    step_idx = 0
    for st in steps:
        step_idx += 1
        a(f"\t# paso {step_idx}: {json.dumps(st, ensure_ascii=False)[:110]}")
        exp = st.get("expect") or {}
        if any(k in exp for k in ("player_moved_x_gt", "player_moved_x_lt", "player_rise_gt",
                                  "player_not_moving")):
            a("\tx0 = player.global_position.x")
            a("\ty0 = player.global_position.y")
        press = st.get("press")
        if press:
            frames = max(1, min(120, int(st.get("frames") or 10)))
            a(f"\tInput.action_press({press!r})")
            a(f"\tfor i in range({frames}):")
            a("\t\tawait physics_frame")
            a(f"\tInput.action_release({press!r})")
        tp = st.get("teleport_player")
        if tp:
            idx = int(st.get("index") or 0)
            a(f"\ttps = get_nodes_in_group({tp!r})")
            a("\tif tps.size() == 0:")
            a(f'\t\t_fail("teleport: el grupo {tp} está vacío")')
            a("\t\treturn")
            a(f"\tt_node = tps[min({idx}, tps.size() - 1)] as Node2D")
            a("\tif t_node == null:")
            a(f'\t\t_fail("teleport: nodo {tp} no es Node2D")')
            a("\t\treturn")
            a("\tplayer.global_position = t_node.global_position")
            a("\tfor i in range(8):")
            a("\t\tawait physics_frame")
        if not press and not tp:
            wf = max(1, min(180, int(st.get("wait_frames") or 12)))
            a(f"\tfor i in range({wf}):")
            a("\t\tawait physics_frame")
        conds: list[str] = []
        for key, val in exp.items():
            if key == "player_moved_x_gt":
                conds.append(f"player.global_position.x - x0 > {_n(float(val))}")
            elif key == "player_moved_x_lt":
                conds.append(f"player.global_position.x - x0 < -{_n(float(val))}")
            elif key == "player_y_lt":
                conds.append(f"player.global_position.y < {_n(float(val))}")
            elif key == "player_rise_gt":
                conds.append(f"player.global_position.y - y0 < -{_n(float(val))}")
            elif key == "player_x_gt":
                conds.append(f"player.global_position.x > {_n(float(val))}")
            elif key == "player_x_lt":
                conds.append(f"player.global_position.x < {_n(float(val))}")
            elif key == "player_not_moving":
                if val:
                    conds.append("absf(player.global_position.x - x0) < 2.0")
            elif key == "group_at_least":
                conds.append(f"get_nodes_in_group({_gd_value(val[0])}).size() >= {int(val[1])}")
            elif key == "score_gt":
                conds.append(f"_game_score() > {int(val)}")
            elif key == "win_visible":
                conds.append(f"_hud_visible(\"HUD/WinLabel\") == {_gd_value(bool(val))}")
            elif key == "lose_visible":
                conds.append(f"_hud_visible(\"HUD/LoseLabel\") == {_gd_value(bool(val))}")
            elif key == "game_over":
                conds.append(f"_game_over() == {_gd_value(bool(val))}")
            elif key == "node_property":
                conds.append(f"_prop_is({_gd_value(val[0])}, {_gd_value(val[1])}, {_gd_value(val[2])})")
            elif key == "node_absent":
                for path in val:
                    conds.append(f"_scene.get_node_or_null(NodePath({_gd_value(path)})) == null")
        if conds:
            a("\tif not (" + " and ".join(conds) + "):")
            a(f'\t\t_fail("expectativa del paso {step_idx} no cumplida")')
            a("\t\treturn")
        a("")
    a("\t_teardown()")
    a("\tfor i in range(10):")
    a("\t\tawait process_frame")
    a(f'\tprint("PLAYTEST OK: invariantes duras + {step_idx} pasos del plan cumplidos")')
    a("\tquit(0)")
    a("")
    a("func _game_score() -> float:")
    a('\tvar g := get_nodes_in_group("game")')
    a("\tif g.size() == 0:")
    a("\t\treturn -1.0")
    a("\treturn float(g[0].score)")
    a("")
    a("func _game_over() -> bool:")
    a('\tvar g := get_nodes_in_group("game")')
    a("\tif g.size() == 0:")
    a("\t\treturn false")
    a("\treturn bool(g[0].game_over)")
    a("")
    a("func _hud_visible(path: String) -> bool:")
    a("\tvar l := _scene.get_node_or_null(NodePath(path)) as Label")
    a("\tif l == null:")
    a("\t\treturn false")
    a("\treturn l.visible")
    a("")
    a("func _prop_is(path: String, prop: String, expected) -> bool:")
    a("\tvar n := _scene.get_node_or_null(NodePath(path))")
    a("\tif n == null:")
    a("\t\treturn false")
    a("\tif not prop in n:")
    a("\t\treturn false")
    a("\treturn n.get(prop) == expected")
    a("")
    a("func _fail(reason: String) -> void:")
    a("\t_teardown()")
    a('\tprinterr("PLAYTEST FAIL: " + reason)')
    a("\tquit(1)")
    a("")
    a("func _teardown() -> void:")
    a("\tif _scene != null:")
    a('\t\tfor s in _scene.find_children("*", "AudioStreamPlayer", true, false):')
    a("\t\t\ts.stop()")
    a("\t\troot.remove_child(_scene)")
    a("\t\t_scene.free()")
    a("\t\t_scene = null")
    a("")
    return "\n".join(code) + "\n"


def _sanitize_gd(ai_code: str) -> str:
    return ai_code.replace("\r\n", "\n").rstrip() + "\n"


# =============================================================== escenas auxiliares

def _write_bullet_scene(project_dir: Path, name: str, is_player: bool,
                        art: dict, pal: dict) -> None:
    """Escena de proyectil genérica (jugador o enemigo) según el diseño."""
    (project_dir / "scripts").mkdir(parents=True, exist_ok=True)
    (project_dir / "assets").mkdir(parents=True, exist_ok=True)
    color_role = "accent" if is_player else "danger"
    img = render_entity_sprite(art.get("shape") or "bullet", (16, 16),
                               _hex(pal.get(color_role, pal["accent"])), _hex(pal["primary"]))
    img.save(project_dir / "assets" / f"{name}.png")
    if is_player:
        body = "\n".join([
            "extends Area2D",
            "",
            "# Componente proyectil del jugador (velocidad del DesignDoc).",
            "var direction := Vector2.RIGHT",
            "var speed := 640.0",
            "",
            "func _ready() -> void:",
            '\tadd_to_group("bullet")',
            "\tbody_entered.connect(_on_body)",
            "",
            "func _physics_process(delta: float) -> void:",
            "\tposition += direction * speed * delta",
            "",
            "func _on_body(body: Node) -> void:",
            '\tif body.is_in_group("enemy") and body.has_method("take_damage"):',
            "\t\tbody.take_damage(1)",
            "\t\tqueue_free()",
            "",
        ]) + "\n"
    else:
        body = "\n".join([
            "extends Area2D",
            "",
            "# Componente proyectil ENEMIGO (daño del DesignDoc).",
            "var direction := Vector2.DOWN",
            "var speed := 300.0",
            "var damage := 1",
            "",
            "func _ready() -> void:",
            '\tadd_to_group("enemy_bullet")',
            "\tbody_entered.connect(_on_body)",
            "",
            "func _physics_process(delta: float) -> void:",
            "\tposition += direction * speed * delta",
            "",
            "func _on_body(body: Node) -> void:",
            '\tif body.is_in_group("player") and body.has_method("hurt"):',
            "\t\tbody.hurt(damage)",
            "\t\tqueue_free()",
            "",
        ]) + "\n"
    (project_dir / "scripts" / f"{name}.gd").write_text(body, encoding="utf-8")
    w = SceneWriter()
    s = w.ext_res("Script", f"res://scripts/{name}.gd", "s1")
    t = w.ext_res("Texture2D", f"res://assets/{name}.png", "t1")
    c = w.sub_res("CircleShape2D", "radius = 6.0", "c1")
    w.node("Bullet", "Area2D", "", [f'script = ExtResource("{s}")'])
    w.node("Sprite2D", "Sprite2D", "Bullet", [f'texture = ExtResource("{t}")'])
    w.node("CollisionShape2D", "CollisionShape2D", "Bullet", [f'shape = SubResource("{c}")'])
    (project_dir / "scenes").mkdir(parents=True, exist_ok=True)
    (project_dir / "scenes" / f"{name}.tscn").write_text(w.render(), encoding="utf-8")


def _write_enemy_scene(project_dir: Path, ent: dict, texture_file: str | None) -> None:
    """Sub-escena de enemigo chase/shoot (CharacterBody2D + HurtBox)."""
    eid = _safe_id(ent["id"])
    w = SceneWriter()
    s = w.ext_res("Script", f"res://scripts/{eid}.gd", "s1")
    body_c = w.sub_res("CircleShape2D", "radius = 18.0", "c_body")
    hurt_c = w.sub_res("CircleShape2D", "radius = 26.0", "c_hurt")
    w.node("Enemy", "CharacterBody2D", "", [f'script = ExtResource("{s}")'],
           groups=[ent["id"], "enemy"])
    if texture_file:
        t = w.ext_res("Texture2D", f"res://assets/{texture_file}", "t1")
        w.node("Sprite2D", "Sprite2D", "Enemy", [f'texture = ExtResource("{t}")'])
    w.node("CollisionShape2D", "CollisionShape2D", "Enemy", [f'shape = SubResource("{body_c}")'])
    w.node("HurtBox", "Area2D", "Enemy")
    w.node("CollisionShape2D", "CollisionShape2D", "Enemy/HurtBox",
           [f'shape = SubResource("{hurt_c}")'])
    (project_dir / "scenes").mkdir(parents=True, exist_ok=True)
    (project_dir / "scenes" / f"enemy_{eid}.tscn").write_text(w.render(), encoding="utf-8")


# =============================================================== ensamblado

def _write_project_files(project_dir: Path, design: dict, tscn: str) -> None:
    (project_dir / "scenes").mkdir(parents=True, exist_ok=True)
    (project_dir / "scripts").mkdir(parents=True, exist_ok=True)
    pal = design["_palette"]
    splash_rgb = _hex(pal["bg_top"])
    (project_dir / "project.godot").write_text(
        (TP_DIR / "project.godot.tpl").read_text(encoding="utf-8")
        .replace("{{ title }}", design["title"].replace('"', "'"))
        .replace("{{ view_w }}", str(design["view"]["width"]))
        .replace("{{ view_h }}", str(design["view"]["height"]))
        .replace("{{ splash_bg }}",
                 f"Color({splash_rgb[0] / 255:.3f}, {splash_rgb[1] / 255:.3f}, "
                 f"{splash_rgb[2] / 255:.3f}, 1)"), encoding="utf-8")
    (project_dir / "export_presets.cfg").write_text(
        (TP_DIR / "export_presets.cfg.tpl").read_text(encoding="utf-8"), encoding="utf-8")
    (project_dir / "scenes" / "main.tscn").write_text(tscn, encoding="utf-8")
    (project_dir / "design_doc.json").write_text(
        json.dumps({k: v for k, v in design.items() if k != "_palette"},
                   indent=2, ensure_ascii=False), encoding="utf-8")
    meta = design["meta"]
    readme = (TP_DIR / "project_readme.md.tpl").read_text(encoding="utf-8")
    for key, val in {
        "title": design["title"], "generator": meta["generator"],
        "experience": design.get("experience") or "-", "summary": design.get("summary") or "-",
        "entities": ", ".join(e["id"] for e in design["entities"]),
        "win": design["rules"]["win"]["type"], "seed": str(meta["seed"]),
        "created_at": meta["created_at"], "prompt": meta["prompt"][:300],
        "version": VERSION,
    }.items():
        readme = readme.replace("{{ " + key + " }}", val)
    (project_dir / "README.md").write_text(readme, encoding="utf-8")


def build_project(design: dict, project_dir: Path, log=print) -> dict:
    """Compila el DesignDoc en un proyecto Godot 4. Devuelve el informe honesto
    de capacidades realmente aplicadas."""
    project_dir.mkdir(parents=True, exist_ok=True)
    design["_palette"] = models.PALETTES[design["visual"]["palette_name"]]

    layout = compute_level(design)
    caps_req = list(design.get("capabilities") or [])
    caps_applied = ["physics_2d", "camera_effects", "ui_menus"]
    if any(e["role"] == "enemy" for e in design["entities"]):
        caps_applied.append("enemies_ai")
    if "save_data" in caps_req:
        caps_applied.append("save_data")   # el controlador guarda récord (ConfigFile)
    log(f"Compilando '{design['title']}' (experiencia: {design.get('experience') or 'libre'}; "
        f"layout={layout['kind']}, {len(design['entities'])} entidades definidas por el autor)")
    log(f"Capacidades Godot aplicadas: {', '.join(caps_applied)}")

    # ---- assets + audio
    assets = render_all_assets(design, layout, project_dir / "assets", log)
    sfx_made: dict[str, str] = {}
    if "audio" in caps_req:
        sfx_made = generate_sfx_for_design(design, project_dir / "audio", log)
        if sfx_made:
            caps_applied.append("audio")

    # ---- scripts
    scripts_dir = project_dir / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    (scripts_dir / "player.gd").write_text(_player_script(design, layout), encoding="utf-8")
    (scripts_dir / "game_controller.gd").write_text(
        _game_controller_script(design, layout), encoding="utf-8")
    (project_dir / "tests").mkdir(parents=True, exist_ok=True)
    (project_dir / "tests" / "playtest.gd").write_text(
        _playtest_driver_script(design), encoding="utf-8")

    # ---- sub-escenas de enemigos complejos + balas
    sub_scene_paths: dict[str, str] = {}
    for ent in design["entities"]:
        if ent["role"] == "enemy" and ent.get("behavior") in ("chase", "shoot"):
            eid = _safe_id(ent["id"])
            (scripts_dir / f"{eid}.gd").write_text(_entity_script(ent), encoding="utf-8")
            _write_enemy_scene(project_dir, ent, assets.get(eid))
            sub_scene_paths[ent["id"]] = f"res://scenes/enemy_{eid}.tscn"
        elif ent["role"] == "enemy" and ent.get("behavior") == "shoot":
            pass
    for ent in design["entities"]:
        if ent["role"] == "enemy" and ent.get("behavior") == "shoot":
            _write_bullet_scene(project_dir, f"bullet_{_safe_id(ent['id'])}", False,
                                ent.get("art") or {}, design["_palette"])
    if any(a.get("role") == "fire" for a in (design.get("input") or {}).get("actions") or []):
        _write_bullet_scene(project_dir, "bullet", True, {"shape": "bullet"}, design["_palette"])

    # scripts de entidades simples (componente genérico o GDScript autoral)
    entity_script_path: dict[str, str] = {}
    for ent in design["entities"]:
        eid = _safe_id(ent["id"])
        if ent["role"] == "enemy" and ent.get("behavior") in ("chase", "shoot"):
            continue                       # vive en su sub-escena
        if ent.get("logic") == "gdscript":
            (scripts_dir / f"{eid}.gd").write_text(_sanitize_gd(ent.get("gdscript") or ""),
                                                   encoding="utf-8")
            entity_script_path[ent["id"]] = f"res://scripts/{eid}.gd"
        else:
            body = _entity_script(ent)
            if body:
                (scripts_dir / f"{eid}.gd").write_text(body, encoding="utf-8")
                entity_script_path[ent["id"]] = f"res://scripts/{eid}.gd"

    spawner_entity_id = None
    if design["rules"]["win"]["type"] == "survive_waves":
        wp = design["rules"]["win"].get("params") or {}
        spawner_entity_id = wp.get("enemy_id")
        spawner_ent = next((e for e in design["entities"]
                            if e["id"] == spawner_entity_id and e["role"] == "enemy"), None)
        if spawner_ent is None:
            raise ValueError("survive_waves necesita rules.win.params.enemy_id de un enemigo real")
        sp = sub_scene_paths.get(spawner_entity_id) or f"res://scenes/enemy_{_safe_id(spawner_entity_id)}.tscn"
        (scripts_dir / "waves_spawner.gd").write_text(
            _waves_spawner_script(design, sp), encoding="utf-8")

    # ================================================= escena principal
    view_w = design["view"]["width"]
    view_h = design["view"]["height"]
    pal = design["_palette"]
    w = SceneWriter()

    s_main = w.ext_res("Script", "res://scripts/game_controller.gd", "s_game")
    s_player = w.ext_res("Script", "res://scripts/player.gd", "s_player")

    w.node("Main", "Node2D", "", [f'script = ExtResource("{s_main}")'])

    # fondo (parallax del diseño o lienzo base)
    if design.get("parallax") and "parallax_2d" in caps_req:
        caps_applied.append("parallax_2d")
        w.node("Parallax", "ParallaxBackground", "Main")
        for i, layer in enumerate(design["parallax"]):
            shp = layer.get("shape") or "sky"
            file = "sky" if shp == "sky" else "hills"
            if file not in assets:
                continue
            tpath = w.ext_res("Texture2D", f"res://assets/{file}.png", f"t_par_{i}")
            ms = layer.get("motion_scale") or [0.25, 1.0]
            w.node(f"Layer{i}", "ParallaxLayer", "Parallax",
                   [f"motion_scale = {_v2(ms[0], ms[1])}",
                    f"motion_mirroring = {_v2(view_w, 0)}"])
            w.node(f"Sprite{i}", "Sprite2D", f"Parallax/Layer{i}",
                   [f'texture = ExtResource("{tpath}")', "centered = false",
                    f"position = {_v2(0, 0 if shp == 'sky' else view_h // 2 - view_h // 6)}"])
    else:
        t_bg = w.ext_res("Texture2D", "res://assets/bg.png", "t_bg")
        w.node("Bg", "Sprite2D", "Main",
               [f'texture = ExtResource("{t_bg}")', "centered = false", f"position = {_v2(0, 0)}"])

    # geometría del mundo
    t_floor = w.ext_res("Texture2D", "res://assets/floor.png", "t_floor")
    t_wall = w.ext_res("Texture2D", "res://assets/wall.png", "t_wall")

    def static_rect(name: str, x: float, y: float, sw: float, sh: float, tex: str) -> None:
        sid = w.sub_res("RectangleShape2D", f"size = {_v2(sw, sh)}", f"sh_{name}")
        w.node(name, "StaticBody2D", "Main", [f"position = {_v2(x, y)}"])
        w.node("Sprite2D", "Sprite2D", f"Main/{name}",
               [f'texture = ExtResource("{tex}")', "texture_repeat = 2",
                "region_enabled = true", f"region_rect = Rect2(0, 0, {sw}, {sh})"])
        w.node("CollisionShape2D", "CollisionShape2D", f"Main/{name}",
               [f'shape = SubResource("{sid}")'])

    for i, (x0, x1, gy) in enumerate(layout["segments"]):
        static_rect(f"Ground{i}", (x0 + x1) / 2, gy + GROUND_H / 2, x1 - x0, GROUND_H, t_floor)
    for i, (px, py, pw) in enumerate(layout["platforms"]):
        static_rect(f"Platform{i}", px + pw / 2, py + GROUND_H / 2, pw, GROUND_H, t_floor)
    for i, (cx, cy, cwid, chg) in enumerate(layout["walls"]):
        static_rect(f"Wall{i}", cx, cy, cwid, chg, t_wall)
    for i, (bx, by, bw2, bh2) in enumerate(layout["obstacles"]):
        static_rect(f"Box{i}", bx, by, bw2, bh2, t_wall)

    # ---- entidades (todas con las posiciones del diseño o del reparto)
    ent_texture: dict[str, str] = {}
    for ent in design["entities"]:
        eid = _safe_id(ent["id"])
        if eid in assets:
            ent_texture[ent["id"]] = w.ext_res("Texture2D",
                                               f"res://assets/{assets[eid]}", f"t_{eid}")

    def art_size(ent: dict, default: tuple[float, float]) -> tuple[float, float]:
        size = (ent.get("art") or {}).get("size")
        if not size:
            return default
        # clamp técnico: colisionadores nunca de 0 px
        return (max(4.0, min(512.0, float(size[0]) or default[0])),
                max(4.0, min(512.0, float(size[1]) or default[1])))

    def add_area_entity(ent: dict, groups: list[str], default_size: tuple[float, float]) -> None:
        eid = _safe_id(ent["id"])
        script_path = entity_script_path.get(ent["id"])
        sid = w.ext_res("Script", script_path, f"s_{eid}") if script_path else None
        size = art_size(ent, default_size)
        spots = layout["placement"].get(ent["id"], [])
        for i, (x, y) in enumerate(spots):
            name = eid if len(spots) == 1 else f"{eid}{i}"
            props = [f"position = {_v2(x, y)}"]
            if sid:
                props.append(f'script = ExtResource("{sid}")')
            w.node(name, "Area2D", "Main", props, groups=[ent["id"]] + groups)
            if ent["id"] in ent_texture:
                w.node("Sprite2D", "Sprite2D", f"Main/{name}",
                       [f'texture = ExtResource("{ent_texture[ent["id"]]}")'])
            csh = w.sub_res("RectangleShape2D", f"size = {_v2(size[0], size[1])}",
                            f"sh_{eid}_{i}")
            w.node("CollisionShape2D", "CollisionShape2D", f"Main/{name}",
                   [f'shape = SubResource("{csh}")'])

    win_params = design["rules"]["win"].get("params") or {}
    for ent in design["entities"]:
        role = ent["role"]
        if role == "enemy" and ent.get("behavior") in ("chase", "shoot"):
            if design["rules"]["win"]["type"] == "survive_waves" \
                    and win_params.get("enemy_id") == ent["id"]:
                continue               # los genera el spawner de oleadas
            sid = w.ext_res("PackedScene", sub_scene_paths[ent["id"]],
                            f"sc_{_safe_id(ent['id'])}")
            for i, (x, y) in enumerate(layout["placement"].get(ent["id"], [])):
                eid = _safe_id(ent["id"])
                name = eid if len(layout["placement"].get(ent["id"], [])) == 1 else f"{eid}{i}"
                w.node(name, "Enemy", "Main", [f"position = {_v2(x, y)}"],
                       instance=sid)
            continue
        if role == "enemy" and ent.get("behavior") == "patrol":
            if design["rules"]["win"]["type"] == "survive_waves" \
                    and win_params.get("enemy_id") == ent["id"]:
                continue
            add_area_entity(ent, ["enemy"], (44, 36))
        elif role == "collectible":
            add_area_entity(ent, ["collectible"], (40, 40))
        elif role == "pickup":
            add_area_entity(ent, ["pickup"], (36, 36))
        elif role == "obstacle":
            add_area_entity(ent, ["obstacle"], (48, 40))
        elif role == "finish":
            add_area_entity(ent, ["finish"], (40, 80))
        elif role == "trigger":
            add_area_entity(ent, ["trigger"], (40, 40))
        elif role == "prop":
            eid = _safe_id(ent["id"])
            script_path = entity_script_path.get(ent["id"])
            sid = w.ext_res("Script", script_path, f"s_{eid}") if script_path else None
            size = art_size(ent, (64, 96))
            spots = layout["placement"].get(ent["id"], [])
            for i, (x, y) in enumerate(spots):
                name = eid if len(spots) == 1 else f"{eid}{i}"
                props = [f"position = {_v2(x, y)}"]
                if sid:
                    props.append(f'script = ExtResource("{sid}")')
                w.node(name, "StaticBody2D", "Main", props, groups=[ent["id"]])
                if ent["id"] in ent_texture:
                    w.node("Sprite2D", "Sprite2D", f"Main/{name}",
                           [f'texture = ExtResource("{ent_texture[ent["id"]]}")'])
                csh = w.sub_res("RectangleShape2D", f"size = {_v2(size[0], size[1])}",
                                f"sh_{eid}_{i}")
                w.node("CollisionShape2D", "CollisionShape2D", f"Main/{name}",
                       [f'shape = SubResource("{csh}")'])

    # ---- spawner de oleadas + puntos de aparición
    if spawner_entity_id:
        sid = w.ext_res("Script", "res://scripts/waves_spawner.gd", "s_waves")
        w.node("WavesSpawner", "Node2D", "Main", [f'script = ExtResource("{sid}")'])
    for i, (sx, sy) in enumerate(layout["spawns"]):
        w.node(f"SpawnPoint{i}", "Marker2D", "Main",
               [f"position = {_v2(sx, sy)}"], groups=["spawn_point"])

    # ---- meta si el diseño la pidió y no trae entidad finish propia
    if layout.get("finish") and not any(e["role"] == "finish" for e in design["entities"]):
        if "finish" not in scripts_dir_list(scripts_dir):
            (scripts_dir / "finish.gd").write_text(
                _entity_script({"id": "finish", "role": "finish"}) or "", encoding="utf-8")
        sid = w.ext_res("Script", "res://scripts/finish.gd", "s_finish")
        t_fin = w.ext_res("Texture2D", "res://assets/finish.png", "t_finish")
        w.node("Finish", "Area2D", "Main",
               [f"position = {_v2(*layout['finish'])}", f'script = ExtResource("{sid}")'],
               groups=["finish"])
        w.node("Sprite2D", "Sprite2D", "Main/Finish", [f'texture = ExtResource("{t_fin}")'])
        csh = w.sub_res("RectangleShape2D", "size = Vector2(40, 80)", "sh_finish")
        w.node("CollisionShape2D", "CollisionShape2D", "Main/Finish",
               [f'shape = SubResource("{csh}")'])

    # ---- jugador + cámara
    player_sub = w.sub_res("RectangleShape2D", "size = Vector2(30, 44)", "sh_player")
    cam = layout["camera_limits"]
    cam_props = [f"limit_left = {cam.get('left', 0)}", f"limit_top = {cam.get('top', 0)}",
                 f"limit_right = {cam.get('right', view_w)}",
                 f"limit_bottom = {cam.get('bottom', view_h)}",
                 "position_smoothing_enabled = true"]
    w.groups_node = w.node     # compatibilidad interna
    w.node("Player", "CharacterBody2D", "Main",
           [f"position = {_v2(*layout['player_spawn'])}",
            f'script = ExtResource("{s_player}")'], groups=["player"])
    player_sprite_props: list[str] = []
    if "player" in assets:
        t_pl = w.ext_res("Texture2D", f"res://assets/{assets['player']}", "t_player")
        player_sprite_props.append(f'texture = ExtResource("{t_pl}")')
    if "shaders_2d" in caps_req:
        caps_applied.append("shaders_2d")
        (project_dir / "shaders").mkdir(exist_ok=True)
        (project_dir / "shaders" / "aura.gdshader").write_text(
            (TP_DIR / "aura.gdshader").read_text(encoding="utf-8"), encoding="utf-8")
        sh = w.ext_res("Shader", "res://shaders/aura.gdshader", "sh_aura")
        acc = _hex(pal["accent"])
        mat = w.sub_res("ShaderMaterial",
                        f'shader = ExtResource("{sh}")\n'
                        f"shader_parameter/tint_color = Color({acc[0] / 255:.2f}, "
                        f"{acc[1] / 255:.2f}, {acc[2] / 255:.2f}, 1)\n"
                        "shader_parameter/pulse_strength = 0.5", "mat_aura")
        player_sprite_props.append(f'material = SubResource("{mat}")')
    if player_sprite_props:
        w.node("Sprite2D", "Sprite2D", "Main/Player", player_sprite_props)
    w.node("CollisionShape2D", "CollisionShape2D", "Main/Player",
           [f'shape = SubResource("{player_sub}")'])
    if "particles_2d" in caps_req:
        caps_applied.append("particles_2d")
        w.node("Dust", "CPUParticles2D", "Main/Player",
               ["emitting = false", "amount = 10", "lifetime = 0.3",
                f"position = {_v2(-6, 22)}", "direction = Vector2(-1, 0)",
                "spread = 35.0", "initial_velocity_min = 30.0",
                "initial_velocity_max = 70.0", "gravity = Vector2(0, -30)",
                "scale_amount_min = 1.0", "scale_amount_max = 2.5",
                "color = Color(0.8, 0.8, 0.85, 0.7)"])
    if "lights_2d" in caps_req:
        caps_applied.append("lights_2d")
        g = w.sub_res("Gradient",
                      "offsets = PackedFloat32Array(0, 0.7, 1)\n"
                      "colors = PackedColorArray(1, 1, 1, 1, 1, 1, 1, 0.55, 0, 0, 0, 0)",
                      "g_light")
        gt = w.sub_res("GradientTexture2D",
                       f'gradient = SubResource("{g}")\nfill = 1\n'
                       "fill_from = Vector2(0.5, 0.5)\nfill_to = Vector2(1, 0.5)\n"
                       "width = 256\nheight = 256", "gt_light")
        w.node("Light", "PointLight2D", "Main/Player",
               [f'texture = SubResource("{gt}")', "energy = 1.2", "texture_scale = 2.6"])
        w.node("Darkness", "CanvasModulate", "Main",
               [f"color = Color({0.35:.2f}, {0.38:.2f}, {0.52:.2f}, 1)"])
    w.node("Camera2D", "Camera2D", "Main/Player", cam_props)

    # ---- HUD
    w.node("HUD", "CanvasLayer", "Main")
    y = 14.0
    label_for = {"score": ("ScoreLabel", "Puntos: 0"),
                 "lives": ("LivesLabel", f"Vidas: {int(design['rules'].get('lives') or 3)}"),
                 "hp": ("HPLabel", "Vida"), "distance": ("DistLabel", "Distancia: 0 m"),
                 "wave": ("WaveLabel", "Oleada 0")}
    for item in design.get("hud") or []:
        lb = label_for[item]
        w.node(lb[0], "Label", "HUD", _hud_props(lb[1], 26, y))
        y += 36
    w.node("WinLabel", "Label", "HUD", _hud_props("¡Victoria!", 48, 0, centered=True,
                                                  color="1, 0.85, 0.3, 1", visible=False))
    w.node("LoseLabel", "Label", "HUD", _hud_props("Game Over", 48, 0, centered=True,
                                                   color="1, 0.4, 0.4, 1", visible=False))

    # ---- controles táctiles de las ACCIONES del diseño (UNA sola capa)
    # Usabilidad Android (decisión TÉCNICA, no creativa): en el teléfono no hay
    # teclado. Toda acción de movimiento/salto/disparo/interacción recibe su
    # botón táctil SIEMPRE; si el autor no fijó posición, se asigna la estándar
    # (mando virtual a la izquierda, acción a la derecha). Además cada botón
    # lleva su CircleShape2D para un área de toque fiable (no solo el píxel del
    # sprite).
    _touch_roles_default = {
        "move_left": (0.055, 0.778), "move_right": (0.162, 0.778),
        "move_up": (0.109, 0.594), "move_down": (0.109, 0.889),
        "jump": (0.859, 0.800), "fire": (0.922, 0.633),
        "interact": (0.797, 0.800),
    }
    actions_list = (design.get("input") or {}).get("actions") or []
    touch_actions = [a_ for a_ in actions_list
                     if a_.get("touch") or a_.get("role") in _touch_roles_default]
    if touch_actions:
        t_tex = w.ext_res("Texture2D", "res://assets/touch_button.png", "t_touch")
        sh_touch = w.sub_res("CircleShape2D", "radius = 48.0", "sh_touch")
        w.node("TouchControls", "CanvasLayer", "Main")
        for a_ in touch_actions:
            pos = (a_.get("touch") or {}).get("pos")
            if not pos:
                fx, fy = _touch_roles_default.get(a_.get("role") or "", (0.075, 0.80))
                pos = [view_w * fx, view_h * fy]
            w.node(f"B_{_safe_id(a_['name'])}", "TouchScreenButton", "TouchControls",
                   [f'texture = ExtResource("{t_tex}")', f'action = "{a_["name"]}"',
                    "visibility_mode = 1", f"position = {_v2(pos[0], pos[1])}",
                    f"scale = {_v2(0.9, 0.9)}", f'shape = SubResource("{sh_touch}")',
                    "shape_centered = true"])

    # ---- SFX
    for name, fname in sfx_made.items():
        wname = w.ext_res("AudioStream", f"res://audio/{fname}", f"w_{_safe_id(name)}")
        w.node(f"Sfx_{_safe_id(name)}", "AudioStreamPlayer", "Main",
               [f'stream = ExtResource("{wname}")', "volume_db = -6.0"])

    _write_project_files(project_dir, design, w.render())
    log(f"Escena principal escrita ({len(design['entities'])} tipos de entidad del diseño)")

    caps_applied = list(dict.fromkeys(caps_applied))
    design["capabilities_applied"] = caps_applied
    return {"capabilities_applied": caps_applied}


def scripts_dir_list(scripts_dir: Path) -> list[str]:
    return [p.name for p in scripts_dir.glob("*.gd")]


def _hud_props(text: str, size: int, y: float, centered: bool = False,
               color: str | None = None, visible: bool = True) -> list[str]:
    x = 16.0
    props = [f"offset_left = {_n(x)}", f"offset_top = {_n(y)}",
             f"offset_right = {_n(x + 520)}", f"offset_bottom = {_n(y + size + 14)}",
             f"theme_override_font_sizes/font_size = {size}", f'text = "{text}"']
    if not visible:
        props.append("visible = false")
    if color:
        props.append(f"theme_override_colors/font_color = Color({color})")
    if centered:
        props += ["anchors_preset = 8", "anchor_left = 0.5", "anchor_top = 0.5",
                  "anchor_right = 0.5", "anchor_bottom = 0.5",
                  "offset_left = -260.0", "offset_top = -70.0",
                  "offset_right = 260.0", "offset_bottom = 50.0",
                  "grow_horizontal = 2", "grow_vertical = 2",
                  "horizontal_alignment = 1"]
    return props


# =============================================================== zip

def zip_project(project_dir: Path, out_dir: Path, job_id: str) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{job_id}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(project_dir.rglob("*")):
            if p.is_file() and ".godot" not in p.parts:
                zf.write(p, p.relative_to(project_dir))
    return zip_path
