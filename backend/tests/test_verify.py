"""Pruebas de HONESTIDAD DE LA VERIFICACIÓN (v0.3.3) — autocontenidas.

Objetivo: demostrar que NINGÚN fallo real del motor Godot (código de salida
distinto de cero, errores de script durante la ejecución, timeouts, errores
del motor) termina con verified=true, y que los avisos (WARNING) no se
confunden con fallos.

Se usa un binario Godot SIMULADO (tests/fake_godot.py) cuyo comportamiento
se controla con FAKE_GODOT_MODE; cada modo aísla UNA señal de fallo.

Ejecución independiente:
    cd ~/hipergames/backend/tests && python test_verify.py
(la suite completa backend/tests/run_tests.py lo invoca al final)
"""
import asyncio
import os
import shutil
import stat
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent

# El DATA_DIR temporal debe existir ANTES de importar hipergames.config
_TMP = tempfile.mkdtemp(prefix="hg_verify_")
os.environ["HIPERGAMES_DATA_DIR"] = _TMP
sys.path.insert(0, str(BACKEND_DIR))

from hipergames import config, jobs, verify  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))

FAKE = TESTS_DIR / "fake_godot.py"
FAKE.chmod(FAKE.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

passed, failed = [], []


def check(name, cond, extra=""):
    (passed if cond else failed).append(name)
    print(("  PASS " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))


@contextmanager
def motor(mode=None, timeout=None, no_godot=False, no_exec=False):
    """Parchea el entorno de verificación de forma determinista y lo restaura."""
    saved_godot = verify.config.GODOT_BIN
    saved_which = verify.shutil.which
    saved_find = verify.find_godot
    saved_t1, saved_t2 = verify.IMPORT_TIMEOUT_S, verify.SMOKE_TIMEOUT_S
    saved_mode = os.environ.get("FAKE_GODOT_MODE")
    try:
        if no_godot:
            verify.config.GODOT_BIN = None
            verify.shutil.which = lambda *a, **k: None
            verify.find_godot = lambda: None
        elif no_exec:
            verify.config.GODOT_BIN = str(_NOEXEC)
            verify.shutil.which = lambda *a, **k: None
        else:
            verify.config.GODOT_BIN = str(FAKE)
            os.environ["FAKE_GODOT_MODE"] = mode or "ok"
        if timeout:
            verify.IMPORT_TIMEOUT_S = verify.SMOKE_TIMEOUT_S = timeout
        yield
    finally:
        verify.config.GODOT_BIN = saved_godot
        verify.shutil.which = saved_which
        verify.find_godot = saved_find
        verify.IMPORT_TIMEOUT_S, verify.SMOKE_TIMEOUT_S = saved_t1, saved_t2
        if saved_mode is None:
            os.environ.pop("FAKE_GODOT_MODE", None)
        else:
            os.environ["FAKE_GODOT_MODE"] = saved_mode


# ---------------------------------------------------------------- preparación

results = []   # (caso, status, verified) — para el umbral final

config.ensure_dirs()
check("fake_godot.py preparado y ejecutable",
      os.path.isfile(FAKE) and os.access(FAKE, os.X_OK))

# Proyecto mínimo autocontenido para probar SOLO la política de verificación.
# No se usa el generador ni un DesignDoc heredado en esta suite.
project_dir = config.PROJECTS_DIR / "verify_selftest"
import shutil as _sh
_sh.rmtree(project_dir, ignore_errors=True)
(project_dir / "scenes").mkdir(parents=True)
(project_dir / "tests").mkdir(parents=True)
(project_dir / "project.godot").write_text(
    'config_version=5\\n[application]\\nconfig/name="Verify Fixture"\\n'
    'run/main_scene="res://scenes/main.tscn"\\n', encoding="utf-8")
(project_dir / "scenes" / "main.tscn").write_text(
    '[gd_scene format=3]\\n[node name="Main" type="Node2D"]\\n', encoding="utf-8")
(project_dir / "tests" / "playtest.gd").write_text(
    'extends SceneTree\\nfunc _initialize():\\n    quit()\\n', encoding="utf-8")
check("proyecto Godot mínimo para verificación construido",
      (project_dir / "project.godot").is_file() and (project_dir / "scenes" / "main.tscn").is_file())


def snapshot_with(report):
    """Mapeo EXACTO que usa jobs.py: ok/ok_with_warnings -> verified, lo demás NO."""
    job = jobs.Job("verify-selftest", "prueba de honestidad", {})
    job.verification = report
    return job.snapshot()


# ---------------------------------------------------------------- 1) camino sano

with motor(mode="ok"):
    rep = verify.verify_project(str(project_dir))
results.append(("ok", rep["status"], snapshot_with(rep)["verified"]))
check("ok: import exit 0 + smoke exit 0 -> status ok",
      rep["status"] == "ok" and rep["import_exit_code"] == 0 and rep["smoke_exit_code"] == 0,
      f"status={rep['status']} codes={rep['import_exit_code']}/{rep['smoke_exit_code']}")
check("ok: proyecto SÍ verificado (verified=True)", snapshot_with(rep)["verified"] is True)

with motor(mode="warning"):
    rep = verify.verify_project(str(project_dir))
results.append(("warning", rep["status"], snapshot_with(rep)["verified"]))
check("WARNING (exit 0): ok_with_warnings y NO failed",
      rep["status"] == "ok_with_warnings" and not rep["errors"] and len(rep["warnings"]) >= 1,
      f"status={rep['status']} warnings={rep['warnings'][:1]}")
check("WARNING (exit 0): sigue verified=True (aviso != fallo)",
      snapshot_with(rep)["verified"] is True)

# ---------------------------------------------- 2) los 4 fallos EXIGIDOS por el revisor

with motor(mode="import_fail"):
    rep = verify.verify_project(str(project_dir))
results.append(("import_exit_1", rep["status"], snapshot_with(rep)["verified"]))
check("--import exit!=0 -> failed (no ok_with_warnings)", rep["status"] == "failed",
      f"status={rep['status']}")
check("--import exit!=0: NO se ejecutó el smoke test",
      rep["import_exit_code"] == 1 and rep["smoke_exit_code"] is None and rep["stage"] == "import",
      f"codes={rep['import_exit_code']}/{rep['smoke_exit_code']} stage={rep['stage']}")
check("--import exit!=0 -> verified=False", snapshot_with(rep)["verified"] is False)

with motor(mode="smoke_fail"):
    rep = verify.verify_project(str(project_dir))
results.append(("smoke_exit_2", rep["status"], snapshot_with(rep)["verified"]))
check("smoke exit!=0 -> failed (import sí pasó: 0/2)",
      rep["status"] == "failed" and rep["import_exit_code"] == 0 and rep["smoke_exit_code"] == 2,
      f"status={rep['status']} codes={rep['import_exit_code']}/{rep['smoke_exit_code']}")
check("smoke exit!=0 -> verified=False", snapshot_with(rep)["verified"] is False)

with motor(mode="script_error"):
    rep = verify.verify_project(str(project_dir))
results.append(("script_error", rep["status"], snapshot_with(rep)["verified"]))
check("SCRIPT ERROR durante la ejecución (exit 0) -> failed",
      rep["status"] == "failed" and rep["smoke_exit_code"] == 0
      and any("SCRIPT ERROR" in e or "velocidad_salto" in e for e in rep["errors"]),
      f"status={rep['status']} errors={rep['errors'][:2]}")
check("SCRIPT ERROR (exit 0) -> verified=False", snapshot_with(rep)["verified"] is False)

with motor(mode="engine_error"):
    rep = verify.verify_project(str(project_dir))
results.append(("engine_error", rep["status"], snapshot_with(rep)["verified"]))
check("ERROR genérico del motor (exit 0, sin palabra 'fatal') -> failed",
      rep["status"] == "failed" and any("nivel_principal.json" in e for e in rep["errors"]),
      f"status={rep['status']} errors={rep['errors'][:2]}")
check("ERROR genérico del motor -> verified=False", snapshot_with(rep)["verified"] is False)

# ---------------------------------------------- 3) timeouts y motor inutilizable

with motor(mode="import_hang", timeout=2):
    rep = verify.verify_project(str(project_dir))
results.append(("import_timeout", rep["status"], snapshot_with(rep)["verified"]))
check("timeout en --import -> failed",
      rep["status"] == "failed" and "Timeout" in (rep["detail"] or ""),
      f"status={rep['status']} detail={rep.get('detail')}")
check("timeout en --import -> verified=False", snapshot_with(rep)["verified"] is False)

with motor(mode="smoke_hang", timeout=2):
    rep = verify.verify_project(str(project_dir))
results.append(("smoke_timeout", rep["status"], snapshot_with(rep)["verified"]))
check("timeout en smoke test -> failed",
      rep["status"] == "failed" and rep["stage"] == "smoke",
      f"status={rep['status']} stage={rep.get('stage')}")
check("timeout en smoke test -> verified=False", snapshot_with(rep)["verified"] is False)

# GODOT_BIN que existe pero NO es ejecutable (descarga típica sin chmod +x):
_NOEXEC = Path(_TMP) / "godot_no_exec"
_NOEXEC.write_text("#!/bin/sh\nexit 0\n")
_NOEXEC.chmod(0o644)
with motor(no_exec=True):
    path = verify.find_godot()
check("GODOT_BIN sin permiso de ejecución -> no utilizable", path is None, f"path={path}")
with motor(no_exec=True):
    rep = verify.verify_project(str(project_dir))
results.append(("no_exec", rep["status"], snapshot_with(rep)["verified"]))
check("GODOT_BIN sin +x -> skipped con detalle accionable (sin crash del job)",
      rep["status"] == "skipped" and "chmod +x" in (rep.get("detail") or ""),
      f"status={rep['status']} detail={rep.get('detail')}")
check("GODOT_BIN sin +x -> verified=False", snapshot_with(rep)["verified"] is False)

with motor(no_godot=True):
    rep = verify.verify_project(str(project_dir))
results.append(("no_godot", rep["status"], snapshot_with(rep)["verified"]))
check("sin Godot -> skipped y verified=False",
      rep["status"] == "skipped" and snapshot_with(rep)["verified"] is False)

# ---------------------------------------------- 4) pipeline REAL (jobs.run_job)

# 0.6.0: el pipeline ya NO genera nada sin IA — fixture de pruebas con el mock
def _start_mock_llm_thread():
    import threading
    from http.server import HTTPServer
    import mock_llm as _mock
    srv = HTTPServer(("127.0.0.1", 0), _mock.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from hipergames import providers as _prov
    _prov.set_active("custom", "sk-MOCKVERIFYTEST1", f"http://127.0.0.1:{port}/v1",
                     "mock-large")


_start_mock_llm_thread()


async def _run_job(mode=None, no_godot=False):
    with motor(mode=mode, no_godot=no_godot):
        job = jobs.manager.create("juego de plataformas de prueba", {})
        await jobs.manager.run_job(job)
        return job

job_fail = asyncio.run(_run_job(mode="import_fail"))
snap = job_fail.snapshot()
results.append(("e2e_import_fail", snap["verification"]["status"] if snap["verification"] else None,
                snap["verified"]))
check("E2E con Godot que falla: job done pero verified=False",
      snap["status"] == "done" and snap["verified"] is False
      and (snap["verification"] or {}).get("status") == "failed",
      f"status={snap['status']} verified={snap['verified']} verif={(snap['verification'] or {}).get('status')}")
check("E2E fallo: el log dice FALLO DE VERIFICACIÓN y nunca '¡A jugar!'",
      any("FALLO DE VERIFICACIÓN" in ln for ln in snap["logs"])
      and not any("¡A jugar!" in ln for ln in snap["logs"]),
      " | ".join(snap["logs"][-4:]))
check("E2E fallo: ZIP entregado para revisión pero marcado sin validar",
      snap["artifact_ready"] is True and snap["verified"] is False)

job_skip = asyncio.run(_run_job(no_godot=True))
snap = job_skip.snapshot()
results.append(("e2e_no_godot", snap["verification"]["status"] if snap["verification"] else None,
                snap["verified"]))
check("E2E sin Godot: log SIN VERIFICAR y verified=False",
      snap["verified"] is False and any("SIN VERIFICAR" in ln for ln in snap["logs"]),
      f"verified={snap['verified']}")

# retry NO puede heredar la verificación/artefacto del intento anterior
job_fail.verification = {"status": "ok", "errors": [], "warnings": []}
job_fail.artifact = "/tmp/zip_viejo.zip"
jobs.manager.retry(job_fail)
snap = job_fail.snapshot()
check("retry limpia verificación obsoleta (verified False al re-lanzar)",
      snap["verified"] is False and snap["artifact_ready"] is False
      and snap["status"] == "queued",
      f"verified={snap['verified']} artifact={snap['artifact_ready']} status={snap['status']}")

# ---------------------------------------------- 5) UMBRAL FINAL (lo exigido)

malos = [(n, v) for (n, st, v) in results if st in ("failed", "skipped") and v]
check("UMBRAL: NINGÚN caso fallido/skipped termina con verified=True", not malos, str(malos))
buenos = [(n, v) for (n, st, v) in results if st in ("ok", "ok_with_warnings") and not v]
check("UMBRAL inverso: todo lo que corre limpio SÍ queda verificado", not buenos, str(buenos))

shutil.rmtree(_TMP, ignore_errors=True)

print("\n===== VERIFICACIÓN: %d OK / %d FALLO =====" % (len(passed), len(failed)))
if failed:
    for f in failed:
        print("FALLO:", f)
    sys.exit(1)
