"""Catálogo de capacidades de Godot 4 para el generador 1.0.

Es la FUENTE ÚNICA DE VERDAD sobre qué puede usar la IA. La IA no inventa
nombres de clases del motor: elige IDs de este catálogo, y el validador
rechaza cualquier ID desconocido o no aplicable al género elegido (con el
motivo en claro, para que la IA lo corrija).

Política de honestidad (heredada de 0.3.x): el proyecto registra en
`capabilities_applied` lo que REALMENTE entró en la escena construida.
Nunca se anuncia una capacidad que el proyecto no usa.

Estados:
  core      -> el builder lo aplica siempre (columna vertebral de todo juego)
  aplicable -> el builder lo implementa si el diseño lo selecciona
  planned   -> existe en Godot y está en la hoja de ruta; TODAVÍA no lo
               implementa el builder; el validador lo rechaza explicándolo
"""

from __future__ import annotations

# ---------------------------------------------------------------- capacidades
# id: {categoria, titulo, godot (clases reales del motor), estado, detalle}

CAPACITIES: dict[str, dict] = {
    # ---- 2D: núcleo (aplicadas por todos los arquetipos)
    "physics_2d": {
        "categoria": "2d", "estado": "core",
        "titulo": "Física y colisiones 2D",
        "godot": ["CharacterBody2D", "StaticBody2D", "Area2D", "CollisionShape2D"],
        "detalle": "Cuerpos, colisionadores y detección de contactos del género.",
    },
    "camera_effects": {
        "categoria": "2d", "estado": "core",
        "titulo": "Cámara 2D",
        "godot": ["Camera2D"],
        "detalle": "Seguimiento del jugador, límites del nivel y suavizado de posición."
    },
    "ui_menus": {
        "categoria": "sistemas", "estado": "core",
        "titulo": "HUD y controles táctiles",
        "godot": ["CanvasLayer", "Label", "TouchScreenButton"],
        "detalle": "Indicadores de partida y botones táctiles para las acciones declaradas por el diseño. No incluye menús de navegación."
    },

    # ---- 2D: aplicables si la IA las selecciona
    "lights_2d": {
        "categoria": "2d", "estado": "aplicable",
        "titulo": "Iluminación 2D y sombras",
        "godot": ["PointLight2D", "CanvasModulate", "GradientTexture2D"],
        "detalle": "Oscurecimiento global y luz radial fija alrededor del jugador."
    },
    "particles_2d": {
        "categoria": "2d", "estado": "planned",
        "titulo": "Partículas 2D",
        "godot": ["CPUParticles2D"],
        "detalle": "No disponible: el constructor actual solo crea un emisor inactivo y no implementa sus eventos de emisión."
    },
    "shaders_2d": {
        "categoria": "2d", "estado": "aplicable",
        "titulo": "Shaders y materiales 2D",
        "godot": ["Shader", "ShaderMaterial"],
        "detalle": "Shader canvas_item propio (aura/pulso) sobre el sprite indicado.",
    },
    "audio": {
        "categoria": "sistemas", "estado": "aplicable",
        "titulo": "Audio y efectos de sonido",
        "godot": ["AudioStreamPlayer", "AudioStreamWAV"],
        "detalle": "SFX generados proceduralmente (salto, disparo, impacto, moneda...).",
    },
    "save_data": {
        "categoria": "sistemas", "estado": "planned",
        "titulo": "Guardado y carga de partida",
        "godot": ["ConfigFile"],
        "detalle": "No disponible como sistema general: el código heredado solo guardaba un mejor score en casos limitados; todavía no persiste progreso, inventario ni estado de partida."
    },
    "parallax_2d": {
        "categoria": "2d", "estado": "aplicable",
        "titulo": "Fondos con parallax",
        "godot": ["ParallaxBackground", "ParallaxLayer"],
        "detalle": "Capas de fondo con profundidad que se mueven con la cámara.",
    },
    "animation_2d": {
        "categoria": "2d", "estado": "planned",
        "titulo": "Animaciones",
        "godot": ["AnimationPlayer", "Animation", "AnimationLibrary"],
        "detalle": "No disponible: el constructor todavía no crea ni conecta AnimationPlayer o bibliotecas de animación."
    },

    # ---- enemigos IA de comportamiento (biblioteca verificada por género)
    "enemies_ai": {
        "categoria": "sistemas", "estado": "core",
        "titulo": "IA de enemigos",
        "godot": ["CharacterBody2D", "Area2D"],
        "detalle": "Comportamientos verificados del género: patrulla, persecución, tirador.",
    },

    # ---- planificadas (rechazadas con explicación hasta que un arquetipo las use)
    "navigation_2d": {
        "categoria": "sistemas", "estado": "planned",
        "titulo": "Navegación 2D",
        "godot": ["NavigationRegion2D", "NavigationAgent2D"],
        "detalle": "Rutas evitando obstáculos. Planificada (sin arquetipo que la use aún).",
    },
    "tilemaps_2d": {
        "categoria": "2d", "estado": "planned",
        "titulo": "TileMaps y escenarios",
        "godot": ["TileMapLayer", "TileSet"],
        "detalle": "Escenografía por tiles. Planificada (el nivel actual se genera por cuerpos).",
    },
    "audio_spatial": {
        "categoria": "sistemas", "estado": "planned",
        "titulo": "Audio espacial",
        "godot": ["AudioStreamPlayer2D", "AudioStreamPlayer3D"],
        "detalle": "Sonido posicional. Planificada.",
    },
    "dialogues": {
        "categoria": "sistemas", "estado": "planned",
        "titulo": "Diálogos y misiones",
        "godot": ["Control"],
        "detalle": "Sistema de conversaciones/misiones. Planificada.",
    },
    "inventory": {
        "categoria": "sistemas", "estado": "planned",
        "titulo": "Inventarios",
        "godot": ["Control", "Resource"],
        "detalle": "Objetos, equipamiento. Planificada.",
    },
    "vehicles": {
        "categoria": "sistemas", "estado": "planned",
        "titulo": "Vehículos y simulación",
        "godot": ["VehicleBody3D", "RigidBody2D"],
        "detalle": "Simulación de conducción. Planificada.",
    },
    "physics_3d": {
        "categoria": "3d", "estado": "planned",
        "titulo": "Física 3D",
        "godot": ["RigidBody3D", "StaticBody3D", "CharacterBody3D"],
        "detalle": "Cuerpos rígidos 3D. Planificada hasta el primer arquetipo 3D.",
    },
    "meshes_3d": {
        "categoria": "3d", "estado": "planned",
        "titulo": "Modelos y escenas 3D",
        "godot": ["MeshInstance3D", "Mesh", "StandardMaterial3D"],
        "detalle": "Mallas y materiales 3D. Planificada.",
    },
    "lights_3d": {
        "categoria": "3d", "estado": "planned",
        "titulo": "Iluminación 3D y sombras",
        "godot": ["DirectionalLight3D", "OmniLight3D", "WorldEnvironment"],
        "detalle": "Iluminación dinámica 3D. Planificada.",
    },
    "skeletons_3d": {
        "categoria": "3d", "estado": "planned",
        "titulo": "Animación con esqueletos 3D",
        "godot": ["Skeleton3D", "AnimationTree"],
        "detalle": "Personajes articulados. Planificada.",
    },
    "shaders_3d": {
        "categoria": "3d", "estado": "planned",
        "titulo": "Shaders 3D y efectos",
        "godot": ["ShaderMaterial", "WorldEnvironment"],
        "detalle": "Post-procesado y materiales 3D. Planificada.",
    },
}

CORE_IDS = [k for k, v in CAPACITIES.items() if v["estado"] == "core"]
APPLICABLE_IDS = [k for k, v in CAPACITIES.items() if v["estado"] == "aplicable"]
PLANNED_IDS = [k for k, v in CAPACITIES.items() if v["estado"] == "planned"]


def usable_ids() -> list[str]:
    """Capacidades que un diseño puede pedir: core + aplicables (sin géneros)."""
    return CORE_IDS + APPLICABLE_IDS


def public_catalog() -> dict:
    """Catálogo para la app y para el prompt de la IA (sin detalles internos)."""
    out = {"core": [], "aplicable": [], "planned": []}
    for cid, cap in CAPACITIES.items():
        out[cap["estado"]].append({
            "id": cid, "titulo": cap["titulo"], "categoria": cap["categoria"],
            "godot": cap["godot"], "detalle": cap["detalle"],
        })
    return out
