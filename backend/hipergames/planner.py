"""Planner: idea del usuario -> DesignDoc v3 (autoría de la IA).

Después de la eliminación de templates (directiva "fábrica de videojuegos, no
de templates") el flujo es HONESTO y ÚNICO:

  1. La IA (proveedor configurado) autora el diseño completo.
  2. El validador lo rechaza con errores REALES y la IA lo corrige (máx. 3).
  3. Sin proveedor de IA NO se genera ningún juego: error claro. Ya no existe
     el "modo básico determinista" que fabricaba prototipos de plantilla
     haciéndolos pasar por juegos generados.
  4. Con la IA caída: error honesto, nada se genera en silencio (0.3.2).
"""

from __future__ import annotations

import re

from . import design, llm
from .llm import LlmPlanError

# ---------------------------------------------------------------- prompts triviales
# Saludos y pruebas de conexión NO son ideas de juego: no deben lanzar una
# generación real (requisito de honestidad v0.3.1). El endpoint /diagnostic
# es el único lugar donde se "prueba la conexión".

_GREETING_WORDS = {"hola", "holaa", "holi", "hi", "hello", "hey", "buenas", "buenos",
                   "dias", "tardes", "noches", "saludos", "tal", "adios", "chao"}
_TEST_WORDS = {"probar", "prueba", "pruebas", "pruebo", "probando", "test", "tests",
               "testing", "ping", "pong", "funciona", "funcionas", "funcionando",
               "conectar", "conecta", "conectado", "conectando", "conexion",
               "conexión", "verificar", "verifica", "verificando", "verificacion",
               "verificación", "demo", "ok", "okay", "vale", "listo", "echo"}
_FILLER_WORDS = {"de", "la", "el", "los", "las", "un", "una", "unos", "unas", "que",
                 "y", "a", "al", "en", "si", "sí", "no", "por", "para", "me", "te",
                 "se", "es", "estas", "estás", "como", "cómo", "puedes", "tu", "¿", "?"}


def is_trivial_prompt(prompt: str) -> bool:
    """True si el texto es un saludo o una prueba de conexión, no una idea de juego."""
    words = re.findall(r"[\wáéíóúñ¿?]+", prompt.lower())
    content = [w for w in words
               if w not in _GREETING_WORDS and w not in _TEST_WORDS and w not in _FILLER_WORDS]
    return not content


NO_AI_ERROR = (
    "Sin proveedor de IA no se puede diseñar un juego original: hyperGames ya NO "
    "fabrica prototipos de plantilla. Configura un proveedor (Centro de "
    "inteligencia artificial de la app o PUT /api/v1/providers/active) y vuelve "
    "a intentarlo con tu idea.")


def plan(prompt: str, options: dict, seed: int) -> tuple[dict, str]:
    """Devuelve (DesignDoc v3 normalizado y validado, generador).

    Con IA configurada: diseño -> validación -> bucle de reparación con los
    errores reales (máx. 3) -> si sigue inválido, error honesto.
    Sin IA: NO hay juego (eliminado el fallback de plantillas). Error honesto.
    Un JSON inválido del proveedor (BAD_JSON) se reintenta hasta PLAN_RETRIES
    veces: es un reintento de la MISMA petición, nunca un plan de plantilla.
    """
    raw = None
    last_err: LlmPlanError | None = None
    for _attempt in range(1 + llm.PLAN_RETRIES):
        try:
            raw = llm.try_plan(prompt, options)
            break
        except LlmPlanError as exc:
            if exc.code != "BAD_JSON" or _attempt == llm.PLAN_RETRIES:
                raise
            last_err = exc
    if not raw:
        # Política nueva: sin IA no se fabrica nada. Nunca un juego de plantilla.
        raise LlmPlanError(
            last_err.code if last_err else "SIN_PROVEEDOR",
            last_err.message if last_err else NO_AI_ERROR)

    generator = "llm"
    doc = design.normalize(raw, prompt, options, generator, seed)
    errors = design.validate(doc)
    repairs = 0
    for _attempt in range(llm.MAX_REPAIRS):
        if not errors:
            break
        fixed = llm.try_repair(raw, errors)
        if not fixed:
            break
        raw = fixed
        repairs += 1
        doc = design.normalize(raw, prompt, options, generator, seed)
        errors = design.validate(doc)
    if errors:
        raise LlmPlanError(
            "DISEÑO_INVALIDO",
            "La IA no produjo un diseño válido tras "
            f"{llm.MAX_REPAIRS} correcciones: {'; '.join(errors)}")
    doc["meta"]["repair_attempts"] = repairs
    return doc, generator


def repair_after_playtest(spec: dict, failures: list[str]) -> dict:
    """Reparación tras un playtest REAL fallido: el diseño corrige SUS pasos.

    El fallo literal de Godot vuelve a la IA; la IA devuelve el MISMO juego con
    su plan de pruebas (y/o parámetros) corregidos. Revalida y normaliza como
    cualquier diseño; si la IA no responde o el resultado sigue inválido,
    LlmPlanError honesto (nada se genera de plantilla).
    """
    llm_doc = llm.try_playtest_repair(spec, failures)
    if not llm_doc:
        raise LlmPlanError("SIN_PROVEEDOR", NO_AI_ERROR)
    patched = design.normalize(llm_doc, spec["meta"]["prompt"], {},
                               "llm-playtest-repair", spec["meta"]["seed"])
    errors = design.validate(patched)
    if errors:
        raise LlmPlanError(
            "DISEÑO_INVALIDO",
            "La reparación tras playtest produjo un diseño inválido: " + "; ".join(errors))
    patched["meta"]["parent_brief_version"] = spec["meta"]["version"]
    patched["meta"]["version"] = spec["meta"]["version"] + 1
    patched["meta"]["seed"] = spec["meta"]["seed"]     # el mundo no cambia de semilla
    patched["meta"]["repair_attempts"] = spec["meta"].get("repair_attempts", 0)
    patched["meta"]["playtest_repaired"] = True
    return patched


def refine_patch(spec: dict, prompt: str) -> tuple[dict, str]:
    """Aplica el cambio pedido al DesignDoc existente. SOLO con IA.

    El parche determinista por palabras clave de 0.2.x-0.5.x estaba ligado a
    los géneros prefabricados: eliminado. Sin IA, el refinamiento responde con
    el mismo error honesto que la generación (no hay parches de plantilla).
    """
    llm_doc = llm.try_refine(spec, prompt)
    if not llm_doc:
        raise LlmPlanError("SIN_PROVEEDOR", NO_AI_ERROR)
    patched = design.normalize(llm_doc, spec["meta"]["prompt"], {},
                               "llm-refine", spec["meta"]["seed"])
    errors = design.validate(patched)
    if errors:
        raise LlmPlanError(
            "DISEÑO_INVALIDO",
            "El refinamiento de la IA produjo un diseño inválido: " + "; ".join(errors))
    patched["meta"]["parent_brief_version"] = spec["meta"]["version"]
    patched["meta"]["version"] = spec["meta"]["version"] + 1
    patched["meta"]["refine_history"] = (spec["meta"].get("refine_history") or []) + [prompt]
    patched["meta"]["seed"] = spec["meta"]["seed"]     # el mundo no cambia de semilla
    patched["meta"]["repair_attempts"] = spec["meta"].get("repair_attempts", 0)
    return patched, "llm"
