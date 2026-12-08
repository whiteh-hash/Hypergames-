"""Modelos de datos: petición de generación y paletas.

El DesignDoc v3 (design.py) es el contrato del pipeline; aquí solo viven los
modelos de petición HTTP, las paletas de color y utilidades de identificación.
Los géneros cerrados y el DesignBrief v1 de 0.2.x fueron eliminados junto con
los arquetipos prefabricados.
"""

from __future__ import annotations

import time
import uuid
from typing import Any

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)
    options: dict[str, Any] = Field(default_factory=dict)


class RefineRequest(BaseModel):
    prompt: str = Field(min_length=2, max_length=500)


PALETTES: dict[str, dict[str, str]] = {
    "night": {
        "bg_top": "#0b1026", "bg_bottom": "#1b2a4a", "silhouette": "#0a0e1e",
        "primary": "#ffd24a", "accent": "#ff5d5d",
        "player_body": "#2d2f45", "player_accent": "#ff5d5d",
        "danger": "#8b5cf6", "danger_alt": "#c084fc",
        "platform": "#3a4668", "platform_top": "#566998", "platform_edge": "#232c47",
    },
    "day": {
        "bg_top": "#7ec8ff", "bg_bottom": "#cfeeff", "silhouette": "#3f6f8f",
        "primary": "#ffb300", "accent": "#ff7043",
        "player_body": "#37474f", "player_accent": "#ff7043",
        "danger": "#8d6e63", "danger_alt": "#a1887f",
        "platform": "#8d6e63", "platform_top": "#66bb6a", "platform_edge": "#5d4037",
    },
    "neon": {
        "bg_top": "#12002e", "bg_bottom": "#2a0a5e", "silhouette": "#0d0122",
        "primary": "#00ffd0", "accent": "#ff2bd6",
        "player_body": "#1c1c3c", "player_accent": "#00ffd0",
        "danger": "#ff2bd6", "danger_alt": "#ff8a5c",
        "platform": "#2b1a5e", "platform_top": "#00ffd0", "platform_edge": "#180a3a",
    },
}


def new_job_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
