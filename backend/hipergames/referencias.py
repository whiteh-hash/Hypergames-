"""Referencias de estilo para la IA (NO plantillas de generación).

Después de la eliminación de los arquetipos prefabricados (directiva "fábrica
de videojuegos, no de templates"), este catálogo SOLO sirve como inspiración
descriptiva: la IA puede leerlo para entender qué tipo de experiencias ya se
han construido, pero NADA de este módulo entra en la generación. No hay
ensambladores, ni layouts, ni sprites, ni escenas asociadas: un diseño que no
encaje en estas descripciones es igual de válido — el límite lo pone el
DesignDoc que la IA autora y el catálogo de componentes técnicos del builder.
"""

from __future__ import annotations

REFERENCIAS: dict[str, dict] = {
    "saltar_y_recoger": {
        "nombre": "Plataformas 2D (referencia)",
        "descripcion": ("Vista lateral con gravedad, salto, plataformas, huecos, "
                        "coleccionables y enemigos de patrulla."),
        "ejemplos_de": "movimiento side_scroll, niveles por segmentos",
    },
    "esquivar_y_disparar": {
        "nombre": "Arena superior (referencia)",
        "descripcion": ("Arena cerrada vista desde arriba: movimiento en 8 direcciones, "
                        "disparo, oleadas de enemigos y botiquines."),
        "ejemplos_de": "movimiento top_down, oleadas con spawner",
    },
    "correr_y_saltar": {
        "nombre": "Runner lateral (referencia)",
        "descripcion": ("El personaje avanza solo: saltar (doble salto opcional) para "
                        "esquivar obstáculos y recoger hasta la meta."),
        "ejemplos_de": "movimiento auto_run, meta final, parallax",
    },
}


def public_references() -> list[dict]:
    return [{"id": k, "nombre": v["nombre"], "descripcion": v["descripcion"],
             "ejemplos_de": v["ejemplos_de"]} for k, v in REFERENCIAS.items()]


def reference_catalog() -> str:
    lines = []
    for k, v in REFERENCIAS.items():
        lines.append(f"- {k}: {v['descripcion']} (útil para: {v['ejemplos_de']})")
    return "\n".join(lines)
