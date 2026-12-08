"""SFX procedurales (WAV PCM 16-bit mono) con la librería estándar: sin
dependencias nuevas y sin assets externos. El builder genera los efectos que
el DesignDoc de la IA declara (capacidad `audio` seleccionada).

IMPORTANTE (hallazgo con Godot 4.7.2 real): el importador del motor hace
seek() más allá del final del archivo cuando el chunk RIFF `data` tiene
TAMAÑO IMPAR (un WAV de 8 bits puede serlo: 1 byte por muestra) y produce
ERROR: Condition "p_position > length" is true (file_access_memory.cpp).
Con PCM de 16 bits el tamaño del chunk data SIEMPRE es par y el problema
desaparece; además se redondea el número de frames a par por robustez.
"""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path

RATE = 22050


def _tone(path: Path, freqs: list[float], dur: float, vol: float = 0.5,
          decay: bool = True, square: bool = False) -> None:
    frames = int(RATE * dur)
    frames += frames % 2                    # chunk data par (bug del importador)
    samples: list[int] = []
    for i in range(frames):
        t = i / RATE
        v = 0.0
        for f in freqs:
            if square:
                v += 1.0 if math.sin(2 * math.pi * f * t) >= 0 else -1.0
            else:
                v += math.sin(2 * math.pi * f * t)
        v = v / len(freqs)
        env = (1.0 - t / dur) if decay else 1.0
        s = int(max(-1.0, min(1.0, v * vol * env)) * 32000)
        samples.append(s)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(f"<{len(samples)}h", *samples))


RECIPES: dict[str, dict] = {
    "jump":    {"freqs": [330.0, 494.0], "dur": 0.18, "vol": 0.5, "square": True},
    "collect": {"freqs": [784.0, 1046.0], "dur": 0.16, "vol": 0.5},
    "hurt":    {"freqs": [196.0, 155.0], "dur": 0.22, "vol": 0.55, "square": True},
    "shoot":   {"freqs": [880.0], "dur": 0.09, "vol": 0.42, "square": True},
    "explode": {"freqs": [110.0, 82.0], "dur": 0.25, "vol": 0.6, "square": True},
    "pickup":  {"freqs": [659.0, 880.0], "dur": 0.14, "vol": 0.5},
    "coin":    {"freqs": [988.0, 1319.0], "dur": 0.12, "vol": 0.5},
    "hit":     {"freqs": [147.0, 98.0], "dur": 0.24, "vol": 0.6, "square": True},
    "win":     {"freqs": [523.0, 659.0, 784.0], "dur": 0.4, "vol": 0.5, "decay": False},
    "lose":    {"freqs": [220.0, 165.0], "dur": 0.5, "vol": 0.55, "square": True},
    "door":    {"freqs": [120.0, 240.0], "dur": 0.35, "vol": 0.5},
    "switch":  {"freqs": [1046.0, 1318.0], "dur": 0.1, "vol": 0.45},
}


def recipe(name: str) -> dict:
    """Receta técnica genérica de SFX (el diseño las referencia por nombre)."""
    if name not in RECIPES:
        raise ValueError(f"receta SFX desconocida: {name} (disponibles: {sorted(RECIPES)})")
    return dict(RECIPES[name])


def tone_params(path: Path, params: dict) -> None:
    """Genera un WAV con parámetros explícitos (del diseño) o de una receta."""
    _tone(path, params.get("freqs", [440.0]), float(params.get("dur", 0.15)),
          float(params.get("vol", 0.5)), bool(params.get("decay", True)),
          bool(params.get("square", False)))


