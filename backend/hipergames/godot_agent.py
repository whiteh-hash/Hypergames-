"""Agente autor de proyectos Godot: el LLM escribe el proyecto, no elige una plantilla.

El modelo devuelve un manifiesto de archivos de proyecto. Este módulo valida rutas,
límites y estructura, escribe los archivos y deja que Godot real importe/ejecute.
No hay selección de género, escenas o scripts prefabricados en esta ruta.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path, PurePosixPath
from typing import Any

from . import godot_probe, providers
from .errors import LlmPlanError

GODOT_VERSION = "4.7"
MAX_FILES = 80
MAX_FILE_BYTES = 180_000
MAX_TOTAL_BYTES = 1_200_000

SYSTEM_PROMPT = r"""Eres hyperGames Godot Project Engineer: un equipo autónomo de arquitectura,
diseño, arte técnico, gameplay y programación que entrega PROYECTOS GODOT REALES.
Tu salida se escribe en disco y se ejecuta con el motor Godot 4.7 real. No estás
escribiendo una idea, un mockup, una plantilla ni una descripción: estás creando
un videojuego completo y coherente.

INSPECCIÓN DEL MOTOR: usa engine_inventory.classes, leído en tiempo real de Godot ClassDB, como inventario autoritativo de clases disponibles. Comprueba si el nodo o recurso existe antes de usarlo. Si no existe como clase, implementa la funcionalidad con nodos y GDScript reales; no finjas que el componente existe.

CAPACIDADES DEL MOTOR: puedes crear cualquier recurso que Godot 4.7 soporte y
que pueda expresarse como archivos de proyecto: GDScript, escenas .tscn, shaders
.gdshader, materiales, SVG como texturas, recursos .tres, TileSet/TileMapLayer,
AnimationPlayer/AnimationLibrary, CharacterBody2D/3D, RigidBody, navegación,
partículas, luces, cámaras, audio, UI Control, CanvasLayer, joystick virtual,
TouchScreenButton, input maps, físicas, inventario, diálogos, misiones, guardado,
terreno, mallas procedurales y sistemas 2D/3D. Si un sistema no existe todavía
en el proyecto, créalo mediante nuevos archivos/recursos/código. No limites el
diseño a un catálogo cerrado ni a un arquetipo.

CICLO DE AUTORÍA OBLIGATORIO:
1. Interpreta la petición y concreta un concepto jugable, objetivos, bucle principal,
   controles, personajes, mundo, reglas, interfaz y estilo visual.
2. Inspecciona el manifiesto/archivos existentes si se proporciona. Reutiliza solo
   componentes compatibles y funcionales. Identifica lo que falta.
3. Crea los componentes ausentes. El personaje debe tener representación visual,
   colisión, animación o estados visuales y control real. El terreno debe tener
   geometría/colisiones y límites coherentes. Cada botón debe invocar una acción.
4. Construye un proyecto completo, autocontenido y ejecutable. No dependas de
   recursos remotos, addons descargados ni archivos que no incluyas.
5. Añade tests/playtest.gd que cargue la escena principal, instancie el juego,
   verifique nodos/componentes esenciales y pruebe al menos la mecánica central
   con acciones o llamadas de juego deterministas. No declares un test que solo
   imprime PASS sin comprobar condiciones.
6. Incluye README.md con controles, objetivo, mecánicas y mapa de archivos.
7. Incluye export_presets.cfg con preset Android llamado Android con los campos estándar de Godot 4.7 (include_filter, exclude_filter, export_path, encryption flags), arm64-v8a habilitado y gradle_build/use_gradle_build=false; nunca afirmes APK listo si el toolchain no existe.

REGLAS TÉCNICAS:
- Usa APIs reales de Godot 4.7, sintaxis GDScript 2.0 y rutas res:// correctas.
- Debe existir project.godot, escena principal indicada por run/main_scene, y esa
  escena debe existir. Usa una escena principal de juego, no un menú vacío.
- No uses placeholders, sprites genéricos ninja, escenas vacías, botones sin
  señales, joystick decorativo, shaders no asignados ni capacidades solo nombradas.
- Si se pide joystick móvil, implementa dos zonas/controles táctiles conectados
  a Input actions o a un controlador virtual real; conserva controles teclado
  para pruebas headless.
- Arte original: genera SVG autocontenidos para personajes/escenarios/UI cuando
  corresponda; define sus texturas en escenas y añade colisiones.
- Los shaders deben tener código real y estar asignados a ShaderMaterial en una
  escena o recurso usado.
- Para 3D, crea escena 3D con cámara, luces, suelo/terreno, personaje/controlador,
  colisiones y materiales. No conviertas una petición 3D a un juego 2D.
- Mantén el juego entendible y jugable: cámara, spawn, límites, feedback, victoria
  y derrota según el concepto.
- Nada de shell scripts, binarios, secretos, claves API, symlinks, rutas absolutas,
  .git, .godot cache ni dependencias externas.
- No incluyas texto fuera del JSON. Escapa correctamente saltos de línea.

FORMATO ESTRICTO:
{
  "title": "título",
  "summary": "qué juego construiste y qué lo hace específico",
  "genre": "descripción libre",
  "features": ["mecánicas implementadas concretas"],
  "controls": {"acción": "control"},
  "files": {
    "project.godot": "contenido completo",
    "scenes/main.tscn": "contenido completo",
    "scripts/game.gd": "contenido completo",
    "tests/playtest.gd": "contenido completo",
    "export_presets.cfg": "preset Android completo",
    "README.md": "contenido completo"
  }
}
El mapa files debe contener todos los archivos necesarios. No omitas contenido con
comentarios como 'resto del código', 'etc.' o pseudocódigo. Responde con JSON válido.
"""

def _json_object(raw: str) -> dict[str, Any]:
    text = (raw or "").strip()
    text = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise LlmPlanError("AGENT_BAD_JSON", "El modelo no devolvió un manifiesto JSON completo.")
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise LlmPlanError("AGENT_BAD_JSON", f"Manifiesto JSON inválido: {exc.msg}.") from exc
    if not isinstance(data, dict):
        raise LlmPlanError("AGENT_BAD_JSON", "El manifiesto debe ser un objeto JSON.")
    return data


def _safe_files(files: Any) -> dict[str, str]:
    if not isinstance(files, dict) or not files:
        raise LlmPlanError("AGENT_NO_FILES", "El modelo no entregó archivos de proyecto.")
    if len(files) > MAX_FILES:
        raise LlmPlanError("AGENT_LIMIT", f"El proyecto excede el máximo de {MAX_FILES} archivos.")
    clean: dict[str, str] = {}
    total = 0
    for raw_path, raw_content in files.items():
        if not isinstance(raw_path, str) or not isinstance(raw_content, str):
            raise LlmPlanError("AGENT_BAD_FILE", "Cada archivo debe tener ruta y contenido de texto.")
        path = PurePosixPath(raw_path)
        if (path.is_absolute() or not path.parts or any(p in ("", ".", "..") for p in path.parts)
                or path.parts[0] in (".git", ".godot") or "\\" in raw_path
                or raw_path.startswith("/")):
            raise LlmPlanError("AGENT_UNSAFE_PATH", f"Ruta de archivo no permitida: {raw_path!r}.")
        if path.suffix.lower() in (".so", ".dll", ".exe", ".apk", ".a", ".o", ".pyc"):
            raise LlmPlanError("AGENT_BINARY", f"No se aceptan binarios generados: {raw_path}.")
        size = len(raw_content.encode("utf-8"))
        if size > MAX_FILE_BYTES:
            raise LlmPlanError("AGENT_FILE_LIMIT", f"{raw_path} supera el límite por archivo.")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise LlmPlanError("AGENT_PROJECT_LIMIT", "El manifiesto supera el límite total de texto.")
        clean[str(path)] = raw_content
    required = ("project.godot", "README.md", "export_presets.cfg")
    missing = [p for p in required if p not in clean]
    if missing:
        raise LlmPlanError("AGENT_INCOMPLETE", "Faltan archivos obligatorios: " + ", ".join(missing))
    project = clean["project.godot"]
    main_match = re.search(r'^run/main_scene="([^"]+)"', project, re.M)
    if not main_match:
        raise LlmPlanError("AGENT_NO_MAIN", "project.godot debe declarar run/main_scene.")
    main_scene = main_match.group(1)
    main_rel = main_scene.removeprefix("res://")
    if main_rel not in clean:
        raise LlmPlanError("AGENT_NO_MAIN", f"La escena principal {main_scene} no está incluida en el manifiesto.")
    if not any(p.endswith(".gd") for p in clean):
        raise LlmPlanError("AGENT_NO_SCRIPT", "El proyecto no contiene scripts GDScript.")
    if "tests/playtest.gd" not in clean:
        raise LlmPlanError("AGENT_NO_PLAYTEST", "Falta tests/playtest.gd; no se acepta sin prueba de juego.")
    preset = clean["export_presets.cfg"]
    if 'platform="Android"' not in preset or "gradle_build/use_gradle_build=" not in preset:
        raise LlmPlanError("AGENT_NO_ANDROID_PRESET",
                           "export_presets.cfg debe incluir un preset Android y la opción Gradle.")
    if "arch/arm64-v8a=true" not in preset:
        raise LlmPlanError("AGENT_NO_ARM64_PRESET",
                           "El preset Android debe habilitar arch/arm64-v8a=true.")
    if "include_filter=" not in preset or "exclude_filter=" not in preset:
        raise LlmPlanError("AGENT_INCOMPLETE_ANDROID_PRESET",
                           "El preset Android debe declarar include_filter y exclude_filter.")
    return clean


def _call(messages: list[dict[str, str]], max_tokens: int = 16000) -> str:
    cfg = providers.get_llm_config()
    if not cfg:
        raise LlmPlanError("SIN_PROVEEDOR", "Configura un proveedor LLM y verifica su API Key.")
    try:
        return providers.chat(messages, temperature=0.25, max_tokens=max_tokens, cfg=cfg,
                              timeout=240)
    except providers.ProviderError as exc:
        raise LlmPlanError(exc.code, exc.message) from exc


def _existing_manifest(directory: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not directory.is_dir():
        return result
    for path in directory.rglob("*"):
        if not path.is_file() or ".godot" in path.parts or ".git" in path.parts:
            continue
        if path.suffix.lower() not in (".gd", ".tscn", ".tres", ".gdshader", ".svg",
                                      ".godot", ".cfg", ".json", ".md", ".txt"):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if len(text.encode("utf-8")) <= 35_000:
            result[path.relative_to(directory).as_posix()] = text
    return result


def build_project(prompt: str, options: dict, project_dir: Path, log=print,
                  previous_project: Path | None = None,
                  previous_brief: dict | None = None) -> dict:
    """Solicita al proveedor un proyecto entero y lo escribe sin pasar por builder/templates."""
    cfg = providers.get_llm_config()
    if not cfg:
        raise LlmPlanError("SIN_PROVEEDOR", "No hay proveedor LLM activo. No se creó ningún juego.")
    existing = _existing_manifest(previous_project) if previous_project else {}
    if previous_project and not existing:
        raise LlmPlanError("AGENT_PARENT_EMPTY", "No se pudo inspeccionar el proyecto anterior.")
    context = {
        "user_prompt": prompt,
        "options": options or {},
        "previous_project_summary": previous_brief or {},
        "existing_project_files": existing,
        "godot_target": GODOT_VERSION,
        "engine_inventory": godot_probe.probe_engine(),
        "task": "create_new_game" if not existing else "modify_existing_game",
    }
    if existing:
        instruction = ("Modifica el proyecto existente para satisfacer el nuevo pedido. "
                       "Inspecciona los archivos suministrados, conserva lo que funciona, "
                       "cambia lo necesario y devuelve el MANIFIESTO COMPLETO actualizado.")
    else:
        instruction = ("Crea desde cero el juego solicitado. No uses DesignDoc cerrado, "
                       "catálogo de capacidades ni arquetipos del backend.")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": instruction + "\n\nCONTEXTO:\n" +
         json.dumps(context, ensure_ascii=False)},
    ]
    log(f"Agente Godot: proveedor {cfg.get('provider_id')} / modelo {cfg.get('model')}.")
    inventory = context["engine_inventory"]
    if inventory.get("available"):
        log(f"ClassDB real: Godot {inventory.get('version')} — {inventory.get('class_count')} clases inspeccionadas.")
    else:
        log("ClassDB no disponible en este entorno; se usará API Godot 4.7 y la validación del motor determinará compatibilidad.")
    log("El LLM está autorando directamente escenas, scripts, recursos, shaders y pruebas; no se invoca el builder de arquetipos.")
    raw = _call(messages)
    try:
        manifest = _json_object(raw)
        files = _safe_files(manifest.get("files"))
    except LlmPlanError as exc:
        # Una única reparación del manifiesto incompleto/formato; nunca fallback.
        log(f"Manifiesto rechazado ({exc.code}); se devuelve el error al mismo LLM para corregirlo.")
        repair = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": "Tu respuesta anterior no cumple el contrato. Error: " +
             exc.message + "\nDevuelve el manifiesto COMPLETO corregido. Respuesta anterior:\n" + raw[:50000]},
        ]
        raw = _call(repair)
        manifest = _json_object(raw)
        files = _safe_files(manifest.get("files"))
    if previous_project:
        shutil.copytree(previous_project, project_dir, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns(".godot", ".git"))
        # El manifiesto es completo: elimina archivos heredados que el agente
        # decidió retirar, para que el proyecto no conserve componentes muertos.
        keep = set(files) | {"hypergames_manifest.json"}
        for old_path in sorted(project_dir.rglob("*"), reverse=True):
            if old_path.is_file() and ".godot" not in old_path.parts and ".git" not in old_path.parts:
                if old_path.relative_to(project_dir).as_posix() not in keep:
                    old_path.unlink()
            elif old_path.is_dir() and not any(old_path.iterdir()):
                old_path.rmdir()
    else:
        project_dir.mkdir(parents=True, exist_ok=True)
    for rel, content in files.items():
        target = project_dir.joinpath(*PurePosixPath(rel).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    # El manifiesto es evidencia reproducible de lo que realmente escribió el LLM.
    record = {
        "generator": "llm-godot-agent",
        "provider_id": cfg.get("provider_id"),
        "model": cfg.get("model"),
        "engine_inventory": context["engine_inventory"],
        "title": str(manifest.get("title") or "Juego sin título")[:120],
        "summary": str(manifest.get("summary") or "")[:2000],
        "genre": str(manifest.get("genre") or "")[:120],
        "features": manifest.get("features") if isinstance(manifest.get("features"), list) else [],
        "controls": manifest.get("controls") if isinstance(manifest.get("controls"), dict) else {},
        "files": sorted(files),
        "file_count": len(files),
        "meta": {"generator": "llm-godot-agent", "version": 1, "prompt": prompt[:1000]},
    }
    (project_dir / "hypergames_manifest.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"El LLM escribió {len(files)} archivos reales. Escenas: {sum(p.endswith('.tscn') for p in files)}; scripts: {sum(p.endswith('.gd') for p in files)}; shaders: {sum(p.endswith('.gdshader') for p in files)}; SVG: {sum(p.endswith('.svg') for p in files)}.")
    return record


def repair_project(prompt: str, options: dict, project_dir: Path, brief: dict, failures: list[str], log=print) -> dict:
    """Devuelve errores reales de Godot al mismo agente y reescribe el proyecto existente."""
    import tempfile
    with tempfile.TemporaryDirectory(prefix="hypergames-agent-repair-") as tmp:
        previous = Path(tmp) / "previous"
        shutil.copytree(project_dir, previous, ignore=shutil.ignore_patterns(".godot", ".git"))
        shutil.rmtree(project_dir, ignore_errors=True)
        repair_prompt = (
            prompt + "\\n\\nREPARACIÓN OBLIGATORIA: Godot real ejecutó/importó el proyecto y detectó estos fallos:\\n- "
            + "\\n- ".join(str(x)[:500] for x in failures[:12])
            + "\\nCorrige los archivos responsables sin sustituir el juego por otro concepto. "
              "Conserva la identidad y las mecánicas solicitadas; entrega el manifiesto completo actualizado."
        )
        return build_project(repair_prompt, options, project_dir, log,
                             previous_project=previous, previous_brief=brief)
