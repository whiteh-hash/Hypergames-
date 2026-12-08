"""Verificación automática con Godot headless (cuando está disponible).

Etapas:
  1. Importar recursos del proyecto (godot --headless --import).
  2. Smoke test: ejecutar la escena principal N frames y capturar la salida
     (godot --headless --quit-after N).
  3. Playtest (1.0, condicional): si el proyecto incluye el driver
     res://tests/playtest.gd, se ejecuta headless inyectando pulsaciones
     reales del motor (Input.action_press) y
     comprobando invariantes del género. Un proyecto sin driver pasa igual
     que en 0.3.x (compatibilidad), pero el playtest se reporta como skipped.

Política de clasificación v0.3.3 (estricta, sin optimismos):

  skipped          el motor no está disponible o no es ejecutable: NADA se ha
                   verificado (no es un fallo del proyecto, pero tampoco un éxito).
  failed           CUALQUIER señal de fallo real, sin excepciones:
                     - código de salida != 0 en --import (el smoke test no se
                       ejecuta: un proyecto que no importa no puede ejecutarse)
                     - código de salida != 0 en el smoke test
                     - timeout en cualquiera de las dos etapas
                     - cualquier línea "ERROR:" o "SCRIPT ERROR:" en la salida,
                       sea cual sea su texto (un ERROR del motor es un fallo de
                       ejecución/importación, nunca un "aviso").
  ok_with_warnings exit 0 en ambas etapas, sin ERROR, pero con líneas "WARNING:"
                   (los avisos son avisos, no fallos; el proyecto SÍ corre).
  ok               exit 0 en ambas etapas sin ERROR ni WARNING.

Regla de oro: todo lo que esté en "failed" o "skipped" NUNCA se marca como
verificado (jobs.py solo acepta ok / ok_with_warnings).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

from . import config

# Los patrones se comprueban en orden: una línea "SCRIPT ERROR: ..." se captura
# con el patrón 1 y NO se vuelve a capturar con el patrón 2 (antes una línea
# contaba dos veces porque "SCRIPT ERROR:" contiene el literal "ERROR:").
SCRIPT_ERROR_RE = re.compile(r"SCRIPT ERROR: (.*)")
ERROR_RE = re.compile(r"(?<!SCRIPT )ERROR: (.*)")
WARNING_RE = re.compile(r"WARNING: (.*)")

# Bug CONOCIDO del EDITOR de Godot 4.x en headless (godotengine/godot#77426 y
# #84147): el diálogo de progreso de importación intenta popup repetidamente y
# el motor imprime este ERROR aunque el proyecto importe correctamente
# (exit 0, escena válida). Es ruido del EDITOR, no del proyecto: se separa en
# una nota documentada del informe y NO cuenta como fallo. Todo lo demás
# mantiene la política estricta 0.3.3 sin excepciones.
EDITOR_DIALOG_BUG = "Attempting to parent and popup a dialog that already has a parent."
EDITOR_DIALOG_BUG_NOTE = ("bug conocido del editor headless de Godot 4.x "
                          "(godotengine/godot#77426: diálogo de progreso de "
                          "importación); el proyecto importa y ejecuta correctamente")


def _separate_engine_dialog_bug(errors: list[str]) -> tuple[list[str], list[str]]:
    """Separa el bug documentado del editor del resto de errores (estricto)."""
    kept, notes = [], []
    for err in errors:
        if err.startswith(EDITOR_DIALOG_BUG):
            notes.append(EDITOR_DIALOG_BUG_NOTE)
        else:
            kept.append(err)
    return kept, notes

IMPORT_TIMEOUT_S = 180   # segundos; los tests lo ajustan para simular cuelgues
SMOKE_TIMEOUT_S = 180
PLAYTEST_TIMEOUT_S = 180
PLAYTEST_DRIVER = "res://tests/playtest.gd"


def find_godot() -> str | None:
    """Ruta a un binario de Godot UTILIZABLE (existe y tiene permiso de ejecución).

    Regla v0.3.3: si HIPERGAMES_GODOT_BIN está configurado explícitamente, SE
    RESPETA tal cual — si apunta a un archivo que no es ejecutable (descarga
    típica en Termux sin `chmod +x`) se devuelve None SIN fallback silencioso
    al PATH (la configuración explícita del usuario nunca se ignora en secreto;
    el detalle del motivo lo da verify_project/_skipped_detail).
    """
    if config.GODOT_BIN:
        candidate = config.GODOT_BIN
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
        return None                      # configurado pero no utilizable: None honesto
    found = shutil.which("godot") or shutil.which("godot4")
    if found and os.access(found, os.X_OK):
        return found
    candidate = str(config.DATA_DIR / "bin" / "godot")
    if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
        return candidate
    return None


def _skipped_detail() -> str:
    """Detalle honesto de por qué no se puede verificar (para el log del job)."""
    if config.GODOT_BIN:
        return (f"HIPERGAMES_GODOT_BIN='{config.GODOT_BIN}' existe pero no es un "
                "binario ejecutable (descárgalo de nuevo y dale permisos: "
                "chmod +x <ruta>; compruébalo con el comando 'hg godot').")
    return ("GODOT_BIN no configurado. Instala Godot headless en Termux "
            "(comando 'hg godot') y exporta HIPERGAMES_GODOT_BIN.")


def _run(cmd: list[str], cwd: str, timeout: int) -> tuple[str, str, int]:
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    return proc.stdout, proc.stderr, proc.returncode


def _extract(text: str, pattern: re.Pattern, seen: set[str]) -> list[str]:
    found = []
    for line in text.splitlines():
        match = pattern.search(line)
        if match:
            msg = match.group(1).strip()[:300]
            if msg not in seen:            # misma línea ERROR/SCRIPT ERROR 1 sola vez
                seen.add(msg)
                found.append(msg)
    return found


def playtest_project(project_dir: str, godot: str, log=print) -> dict:
    """Etapa de playtest (1.0): ejecuta el driver e inyecta pulsaciones reales.

    La clasificación es igual de estricta: exit != 0, timeout o cualquier
    ERROR/SCRIPT ERROR => fallo. Sin driver => skipped (no penaliza).
    """
    driver_path = (Path(project_dir) / "tests" / "playtest.gd")
    if not driver_path.is_file():
        return {"status": "skipped", "exit_code": None, "errors": [], "warnings": [],
                "detail": "Sin driver de playtest (proyecto 0.3.x o sin invariantes)"}
    log("Ejecutando playtest (pulsaciones reales del motor + invariantes duras)...")
    out = err = ""
    try:
        out, err, code = _run([godot, "--headless", "--path", project_dir,
                               "-s", PLAYTEST_DRIVER],
                              cwd=project_dir, timeout=PLAYTEST_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return {"status": "failed", "exit_code": None, "errors": [], "warnings": [],
                "detail": f"Timeout: el playtest no terminó en {PLAYTEST_TIMEOUT_S}s"}
    seen: set[str] = set()
    errors = _extract(out + "\n" + err, SCRIPT_ERROR_RE, seen) \
        + _extract(out + "\n" + err, ERROR_RE, seen)
    warnings = _extract(out + "\n" + err, WARNING_RE, seen)
    if code != 0:
        diagnostic = (out + "\\n" + err).strip()
        diagnostic = diagnostic[-1800:] if diagnostic else "sin salida del motor"
        return {"status": "failed", "exit_code": code, "errors": errors,
                "warnings": warnings, "output": diagnostic,
                "detail": f"El playtest terminó con código {code}: {diagnostic}"}
    if errors:
        return {"status": "failed", "exit_code": code, "errors": errors,
                "warnings": warnings,
                "detail": "El driver de playtest reportó errores del motor"}
    return {"status": "ok", "exit_code": code, "errors": [], "warnings": warnings,
            "detail": "Playtest OK: " + (out.strip().splitlines()[-1][:160]
                                         if out.strip() else "invariantes cumplidas")}


def verify_project(project_dir: str, log=print) -> dict:
    """Informe de verificación real.

    Devuelve {'status': ok|ok_with_warnings|failed|skipped, 'errors': [...],
    'warnings': [...], 'detail': ..., 'godot': <binario>,
    'stage': import|smoke|playtest, 'import_exit_code': int|None,
    'smoke_exit_code': int|None, 'playtest': {...}|None}.
    """
    godot = find_godot()
    if not godot:
        log("Godot headless no disponible: verificación pospuesta (el ZIP se genera igual).")
        return {"status": "skipped", "errors": [], "warnings": [],
                "detail": _skipped_detail(), "godot": None, "stage": None,
                "import_exit_code": None, "smoke_exit_code": None}

    report: dict = {"godot": godot, "stage": None, "import_exit_code": None,
                    "smoke_exit_code": None, "playtest": None, "errors": [], "warnings": []}

    # ---------------- etapa 1: import ----------------
    log(f"Importando recursos con Godot headless ({godot})...")
    try:
        out, err, code = _run([godot, "--headless", "--path", project_dir, "--import"],
                              cwd=project_dir, timeout=IMPORT_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        report.update(status="failed", stage="import",
                      detail=f"Timeout: --import no terminó en {IMPORT_TIMEOUT_S}s")
        report["errors"].append(f"Timeout en --import (>{IMPORT_TIMEOUT_S}s)")
        return report
    except OSError as exc:
        report.update(status="skipped", stage=None,
                      detail=f"El motor no pudo ejecutarse ({exc}). " + _skipped_detail())
        return report

    report["stage"] = "import"
    report["import_exit_code"] = code
    seen: set[str] = set()
    report["errors"] += _extract(out + "\n" + err, SCRIPT_ERROR_RE, seen)
    report["errors"] += _extract(out + "\n" + err, ERROR_RE, seen)
    report["warnings"] += _extract(out + "\n" + err, WARNING_RE, seen)
    report["errors"], notes = _separate_engine_dialog_bug(report["errors"])
    report.setdefault("engine_bug_notes", []).extend(notes)

    if code != 0:
        report.update(status="failed",
                      detail=(f"--import terminó con código {code}: el proyecto no se "
                              "puede importar, así que NO se ejecutó el smoke test."))
        report["errors"].append(f"Salida de --import con código {code}")
        return report                      # sin import no hay ejecución que verificar

    # ---------------- etapa 2: smoke test ----------------
    log("Ejecutando smoke test (60 frames headless)...")
    try:
        out2, err2, code2 = _run([godot, "--headless", "--path", project_dir,
                                  "--quit-after", "60"],
                                 cwd=project_dir, timeout=SMOKE_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        report.update(status="failed", stage="smoke",
                      detail=f"Timeout: el smoke test no terminó en {SMOKE_TIMEOUT_S}s "
                             "(el juego se colgó al ejecutarse)")
        report["errors"].append(f"Timeout en smoke test (>{SMOKE_TIMEOUT_S}s)")
        return report

    report["stage"] = "smoke"
    report["smoke_exit_code"] = code2
    report["errors"] += _extract(out2 + "\n" + err2, SCRIPT_ERROR_RE, seen)
    report["errors"] += _extract(out2 + "\n" + err2, ERROR_RE, seen)
    report["warnings"] += _extract(out2 + "\n" + err2, WARNING_RE, seen)
    report["errors"], notes = _separate_engine_dialog_bug(report["errors"])
    report["engine_bug_notes"] = report.get("engine_bug_notes", []) + notes

    # ---------------- clasificación (estricta) ----------------
    if code2 != 0:
        report.update(status="failed",
                      detail=f"El smoke test terminó con código {code2}: el juego falló "
                             "al ejecutarse")
        report["errors"].append(f"Salida del smoke test con código {code2}")
        return report
    if report["errors"]:
        report.update(status="failed",
                      detail=f"{len(report['errors'])} error(es) del motor durante "
                             "import/ejecución: el proyecto NO funciona limpio")
        return report

    # ---------------- etapa 3: playtest del género (1.0, condicional) -------
    pt = playtest_project(project_dir, godot, log)
    report["playtest"] = pt
    report["warnings"] += pt.get("warnings") or []
    if pt["status"] == "failed":
        report["stage"] = "playtest"
        report["errors"] += pt.get("errors") or []
        report.update(status="failed",
                      detail="FALLO DE PLAYTEST: " + (pt.get("detail") or ""))
        return report

    if report["warnings"]:
        report.update(status="ok_with_warnings",
                      detail=f"{len(report['warnings'])} aviso(s) del motor "
                             "(sin errores; el proyecto corre)")
        return report
    ok_detail = "Import + smoke test sin errores ni avisos"
    if pt["status"] == "ok":
        ok_detail = "Import + smoke + playtest OK (el juego responde y cumple sus invariantes)"
    report.update(status="ok", detail=ok_detail)
    return report
