"""Exportación APK REAL por género (no simulada): componente a componente.

Uso en Termux (con la cadena ya preparada: `hg apk` o POST /api/v1/apk/setup
instalan plantillas/keystore; pkg install aapt apksigner openjdk-17 para
gradle/verificación) y en escritorio:

    HIPERGAMES_GODOT_BIN=/ruta/a/godot python3 tests/real_apk_export.py platformer

Géneros: platformer | topdown_arena | runner (por defecto platformer).
Variables opcionales: HIPERGAMES_SDK_DIR, HIPERGAMES_JAVA_HOME,
HIPERGAMES_TEMPLATES_DIR (ruta REAL del motor; en Termux la por defecto ya
coincide con el diseño 0.3.4 y NO hace falta ponerla).

Qué hace: doctor de la cadena → genera el proyecto del género (determinista)
→ lo verifica con el motor real (import + smoke + playtest) → exporta el APK
(modo builtin con plantilla precompilada) → verificación del APK con
evidencia (estructura, arm64-v8a, apksigner verify --print-certs).

Salida honesta: status ok | failed | needs_setup | skipped con la lista exacta
de lo que falta. Nada se finge.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
BACKEND = TESTS_DIR.parent

GENRE = sys.argv[1] if len(sys.argv) > 1 else "plataformas"
if GENRE not in ("plataformas", "arena", "runner", "puzle_sin_arquetipo"):
    print("experiencia desconocida:", GENRE)
    sys.exit(2)

GODOT = os.environ.get("HIPERGAMES_GODOT_BIN") or shutil.which("godot") \
    or str(Path.home() / ".hipergames" / "bin" / "godot")
if not Path(GODOT).is_file() or not os.access(GODOT, os.X_OK):
    print("Sin motor Godot ejecutable. Instálalo o exporta HIPERGAMES_GODOT_BIN.")
    sys.exit(2)

os.environ["HIPERGAMES_GODOT_BIN"] = str(GODOT)
if not os.environ.get("HIPERGAMES_DATA_DIR"):
    os.environ["HIPERGAMES_DATA_DIR"] = str(Path.home() / ".hipergames")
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


from hipergames import builder, config, design, exporter, planner, verify  # noqa: E402

config.ensure_dirs()

print("== doctor de la cadena ==")
d = exporter.doctor()
print("  godot:", d["godot"]["detail"])
print("  plantillas:", d["templates"]["status"], "-", d["templates"].get("detail", "")[:110])
print("  java:", d["java"]["detail"])
print("  apksigner:", d["apksigner"]["detail"])
print("  aapt2:", d["aapt2"]["detail"])
print("  ready:", d["ready"], "mode:", d["mode"], "|", d["conclusion"])
if not d["ready"]:
    print("\nSIN CADENA COMPLETA: el APK no se puede compilar aún. Falta:",
          sorted(set(d["builtin_missing"]) | set(d["gradle_missing"])))
    print("La preparación automática es: POST /api/v1/apk/setup (o 'hg apk' para diagnóstico).")
    sys.exit(2)

print("\n== ensure_templates (enlace del sufijo del build, si hace falta) ==")
godot, version = exporter.get_godot_bin_and_version()
t = exporter.ensure_templates(version, download=bool(os.environ.get("HG_DOWNLOAD_TPZ")))
print("  resultado:", t["ok"], "-", t["detail"][:130])
if not t["ok"]:
    print("  (exporta HG_DOWNLOAD_TPZ=1 para permitir la descarga única del .tpz)")

PROMPTS = {
    "plataformas": ("un juego de plataformas nocturno en un templo con murcielagos "
                    "y estrellas por recolectar"),
    "arena": ("arena de combate con oleadas y luces neon en la nebulosa"),
    "runner": ("runner por el desierto al atardecer"),
    "puzle_sin_arquetipo": ("cripta con un puzle de interruptores: activa dos palancas "
                            "para abrir la puerta de piedra y escapa por la salida"),
}
print(f"\n== generación del proyecto ({GENRE}, por IA) ==")
doc, generator = planner.plan(PROMPTS[GENRE], {}, seed=42)
errors = design.validate(doc)
assert not errors, errors
proj = config.PROJECTS_DIR / f"{GENRE}_real"
shutil.rmtree(proj, ignore_errors=True)
builder.build_project(doc, proj, log=lambda m: print("   [build]", m))

print("\n== verificación del proyecto con el motor real ==")
rep = verify.verify_project(str(proj), log=lambda m: print("   [verify]", m))
print("  verificación:", rep["status"], "-", rep["detail"][:130])
if rep["status"] not in ("ok", "ok_with_warnings"):
    print("  El proyecto NO pasa la verificación: NO se exporta (honestidad 0.3.3).")
    sys.exit(1)

print("\n== exportación APK (builtin, componentes reales) ==")
exp = exporter.export_apk(str(proj), f"job_{GENRE}_real", {"apk_download": False})
for k in ("status", "mode", "path", "size_mb", "arm64", "armv7", "structure_ok",
          "apksigner_ok", "verified_by", "detail"):
    print(f"  {k}: {exp.get(k)}")
if exp.get("errors"):
    print("  ERRORES:")
    for e in exp["errors"]:
        print("    -", e[:220])
    print("  log_hint:", *exp.get("log_hint", [])[-6:], sep="\n    ")
    sys.exit(1)

print("\n== apksigner verify --print-certs (independiente del backend) ==")
apksigner = exporter.find_apksigner()
if apksigner["ok"]:
    r = subprocess.run([apksigner["path"], "verify", "--print-certs", exp["path"]],
                       capture_output=True, text=True, timeout=120)
    print("  rc:", r.returncode)
    for ln in (r.stdout or "").splitlines()[:5]:
        print("   ", ln[:130])
    sys.exit(0 if r.returncode == 0 else 1)
print("  apksigner no disponible aquí:", apksigner["detail"])
sys.exit(1)
