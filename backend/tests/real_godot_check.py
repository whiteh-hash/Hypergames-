"""Validación del motor Godot REAL con diseños fixture de un LLM MOCK.

Uso (en el sandbox x86_64 o en Termux con el motor instalado):

    HIPERGAMES_GODOT_BIN=/ruta/a/godot python3 tests/real_godot_check.py

En Termux el motor suele estar en ~/.hipergames/bin/godot o lo resuelve `hg godot`.

Para cada fixture, un servidor LLM simulado entrega un DesignDoc fijo; el script ejecuta la cadena
completa del motor real: --import, smoke (--quit-after 60) y playtest
(res://tests/playtest.gd con input simulado + invariantes). Reporta status,
exit codes y errores REALES del motor. Salida honesta: cualquier SCRIPT ERROR
o ERROR de Godot aparece aquí tal cual y hace fallar el guion (exit 1).
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
BACKEND = TESTS_DIR.parent

GODOT = os.environ.get("HIPERGAMES_GODOT_BIN") or shutil.which("godot") \
    or str(Path.home() / ".hipergames" / "bin" / "godot")
if not Path(GODOT).is_file() or not os.access(GODOT, os.X_OK):
    print("Sin motor Godot ejecutable. Instálalo o exporta HIPERGAMES_GODOT_BIN "
          "(en Termux: comando 'hg godot' muestra el estado).")
    sys.exit(2)

DATA = Path(tempfile.mkdtemp(prefix="hg_real_check_"))
os.environ["HIPERGAMES_GODOT_BIN"] = str(GODOT)
os.environ["HIPERGAMES_DATA_DIR"] = str(DATA)
sys.path.insert(0, str(BACKEND))

# Fixture de pruebas: mock de IA en un hilo local (el pipeline ya NO genera sin IA)
import threading  # noqa: E402
from http.server import HTTPServer  # noqa: E402

sys.path.insert(0, str(TESTS_DIR))
import mock_llm as _mock_llm  # noqa: E402

_srv = HTTPServer(("127.0.0.1", 0), _mock_llm.Handler)
_port = _srv.server_address[1]
threading.Thread(target=_srv.serve_forever, daemon=True).start()
from hipergames import providers as _providers  # noqa: E402
_providers.set_active("custom", "sk-MOCKREALCHECK1", f"http://127.0.0.1:{_port}/v1",
                      "mock-large")


from hipergames import builder, config, design, planner, verify  # noqa: E402

config.ensure_dirs()

FIXTURES = {
    "plataformas": "un juego de plataformas nocturno en un templo con murcielagos y estrellas",
    "arena": "arena de combate con oleadas y luces neon en la nebulosa",
    "runner": "runner por el desierto al atardecer",
    "puzle_sin_arquetipo": "cripta con un puzle de interruptores: activa dos palancas para abrir la puerta de piedra y escapa por la salida",
}

print("Motor Godot REAL:", GODOT)
print("Proveedor LLM: MOCK local — esta prueba NO valida creatividad ni generación con API real.")
print("Capacidades retiradas del catálogo activo: particles_2d, animation_2d, save_data.")
print("DesignDoc: acciones, HUD, audio y parallax deben tener consumidores/recursos reales.")
print("=" * 78)

failed = []
for fixture, prompt in FIXTURES.items():
    print(f"\n### FIXTURE LLM SIMULADO {fixture}: {prompt}")
    doc, _generator = planner.plan(prompt, {}, seed=42 + len(fixture))
    errors = design.validate(doc)
    assert not errors, errors
    print(f"  planner: fuente=mock_llm_fixture schema={doc['schema_version']} "
          f"experiencia={doc['experience'][:48]!r}")
    proj = config.PROJECTS_DIR / f"fixture_{fixture}"
    shutil.rmtree(proj, ignore_errors=True)
    builder.build_project(doc, proj)

    rep = verify.verify_project(str(proj), log=lambda m: print("   [verify]", m))
    print(f"  >>> RESULTADO {fixture}: {rep['status']}")
    print(f"      stage={rep.get('stage')} import_rc={rep.get('import_exit_code')} "
          f"smoke_rc={rep.get('smoke_exit_code')}")
    pt = rep.get("playtest") or {}
    print(f"      playtest={pt.get('status')} rc={pt.get('exit_code')} :: {pt.get('detail','')[:500]}")
    if pt.get("output"):
        print("      salida del driver:", pt["output"][-1800:])
    if rep.get("errors"):
        print(f"      ERRORES ({len(rep['errors'])}):")
        for e in rep["errors"][:8]:
            print("        -", e[:220])
    if rep.get("warnings"):
        print(f"      warnings ({len(rep['warnings'])}):")
        for w in rep["warnings"][:5]:
            print("        -", w[:200])
    if rep["status"] not in ("ok", "ok_with_warnings"):
        failed.append((fixture, rep))

print("\n" + "=" * 78)
if failed:
    print("FALLOS DE MOTOR con diseños fixture:", [g for g, _ in failed])
    sys.exit(1)
print("TODOS los diseños fixture pasan con Godot REAL (import+smoke+playtest); LLM real NO probado.")
shutil.rmtree(DATA, ignore_errors=True)
