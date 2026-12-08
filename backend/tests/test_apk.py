"""Pruebas de la CADENA DE EXPORTACIÓN APK (v0.3.4) — autocontenidas.

Objetivo: demostrar, con un toolchain SIMULADO pero estructuralmente real,
que el pipeline de APK:
  - detecta plantillas/estado de forma honesta (incluido el problema del
    sufijo de build de una compilación Termux, p. ej. "4.3.0.stable.hgfake");
  - solo entrega APK con evidencia (estructura, arm64-v8a, firma, tamaño);
  - clasifica los fallos (exit!=0, AAPT2 glibc, sin JDK, sin plantillas)
    como failed/needs_setup — NUNCA como APK instalable;
  - escribe el override de AAPT2 en el gradle.properties del PROYECTO
    (idempotente, sin archivos globales ni ediciones manuales).

Las pruebas de la cadena REAL (plantillas oficiales, Gradle, firma real,
instalación en el Redmi A5) están en test_apk_device.py y se ejecutan en el
dispositivo: este archivo NUNCA toca la red.

Ejecución:  cd ~/hipergames/backend/tests && python test_apk.py
"""
import asyncio
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent

_TMP = tempfile.mkdtemp(prefix="hg_apk_")
os.environ["HIPERGAMES_DATA_DIR"] = _TMP
sys.path.insert(0, str(BACKEND_DIR))

from hipergames import config, exporter, jobs, verify  # noqa: E402

sys.path.insert(0, str(TESTS_DIR))

FAKE = TESTS_DIR / "fake_godot.py"
FAKE.chmod(FAKE.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

passed, failed = [], []


def check(name, cond, extra=""):
    (passed if cond else failed).append(name)
    print(("  PASS " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))


def write_script(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


# ---------------------------------------------------------------- toolchain simulado

def build_toolchain(with_aapt2: bool = True, with_sdk: bool = True) -> Path:
    """Toolchain completo simulado: JVM, SDK con build-tools, AAPT2 nativo."""
    root = Path(_TMP) / ("toolchain" if with_aapt2 else "toolchain_noaapt2")
    jvm = root / "jvm" / "java-17-openjdk"
    write_script(jvm / "bin" / "java",
                 'import sys\nif "-version" in sys.argv:\n'
                 '    print(\'openjdk version "17.0.9" 2023-10-17\')\n'
                 '    print(\'OpenJDK Runtime Environment (fake)\')\nsys.exit(0)\n')
    write_script(jvm / "bin" / "keytool",
                 'import sys, os\nargs = sys.argv[1:]\nif "-genkeypair" in args:\n'
                 '    ks = args[args.index("-keystore") + 1]\n'
                 '    os.makedirs(os.path.dirname(ks), exist_ok=True)\n'
                 '    open(ks, "wb").write(b"FAKE-KEYSTORE" * 128)\nsys.exit(0)\n')
    if with_sdk:
        write_script(root / "sdk" / "build-tools" / "34.0.0" / "apksigner",
                     'import sys\nif "--version" in sys.argv:\n'
                     '    print("apksigner 1.0 (fake)")\n'
                     'elif "verify" in sys.argv:\n'
                     '    apk = sys.argv[sys.argv.index("verify") + 2]\n'
                     '    import os, zipfile\n'
                     '    if not os.path.isfile(apk):\n        sys.exit(2)\n'
                     '    try:\n        with zipfile.ZipFile(apk) as zf:\n'
                     '            if not any(n.startswith("META-INF/") for n in zf.namelist()):\n'
                     '                print("NO SIG"); sys.exit(1)\n'
                     '    except Exception:\n        sys.exit(3)\n'
                     '    if os.environ.get("FAKE_APKSIGNER_FAIL"):\n        sys.exit(4)\n'
                     '    print("CN=HiperGames Debug")\nsys.exit(0)\n')
        (root / "sdk" / "platforms" / "android-34").mkdir(parents=True, exist_ok=True)
    if with_aapt2:
        write_script(root / "bin" / "aapt2",
                     'import sys\nif "version" in sys.argv:\n'
                     '    print("Android Asset Packaging Tool (aapt2) 2.19 (fake)")\n'
                     'elif "dump" in sys.argv:\n    print("native-code: \'arm64-v8a\'")\n'
                     'sys.exit(0)\n')
    return root


def make_templates(root: Path) -> Path:
    """Plantillas de la versión NUMÉRICA (como extrae el .tpz oficial), con
    android_debug/release.apk + android_source.zip (Android Build Template)."""
    tdir = root / "templates" / "4.3.0.stable"
    tdir.mkdir(parents=True, exist_ok=True)
    (tdir / "version.txt").write_text("4.3.0.stable\n", encoding="utf-8")
    (tdir / "android_debug.apk").write_bytes(b"PK" + b"\x00" * 2048)
    (tdir / "android_release.apk").write_bytes(b"PK" + b"\x00" * 2048)
    with zipfile.ZipFile(tdir / "android_source.zip", "w") as zf:
        zf.writestr("build.gradle", "// fake gradle project")
        zf.writestr("gradle.properties", "org.gradle.jvmargs=-Xmx512m\n")
        zf.writestr("app/build.gradle", "// fake app module")
    return root


@contextmanager
def toolchain(root: Path | None, export: str | None = None, no_godot: bool = False):
    """Parchea la configuración del exportador hacia el toolchain simulado y restaura.
    root=None => cadena vacía (determinista aunque la máquina tenga JDK real)."""
    saved = {k: getattr(config, k) for k in
             ("GODOT_BIN", "TEMPLATES_DIR", "SDK_DIR", "JAVA_HOME", "GRADLE_USER_HOME",
              "CACHE_DIR", "KEYSTORE_DIR")}
    saved_prefix, saved_which, saved_xdg = exporter.termux_prefix, exporter.shutil.which, \
        os.environ.get("XDG_CONFIG_HOME")
    saved_export = os.environ.get("FAKE_EXPORT")
    saved_find = verify.find_godot
    try:
        config.CACHE_DIR = Path(_TMP) / "cache"
        config.KEYSTORE_DIR = Path(_TMP) / "keystore"
        if no_godot:
            config.GODOT_BIN = None
            config.JAVA_HOME = None
            config.SDK_DIR = Path(_TMP) / "sin_sdk"
            config.TEMPLATES_DIR = Path(_TMP) / "sin_plantillas"
            verify.find_godot = lambda: None
            exporter.termux_prefix = lambda: Path(_TMP) / "sin_prefix"
            exporter.shutil.which = lambda *a, **k: None
        elif root is None:
            config.GODOT_BIN = str(FAKE)          # el motor está, la cadena NO
            config.TEMPLATES_DIR = Path(_TMP) / "sin_plantillas"
            config.SDK_DIR = Path(_TMP) / "sin_sdk"
            config.JAVA_HOME = None
            exporter.termux_prefix = lambda: Path(_TMP) / "sin_prefix"
            exporter.shutil.which = lambda *a, **k: None
        else:
            config.GODOT_BIN = str(FAKE)
            config.TEMPLATES_DIR = root / "templates"
            config.SDK_DIR = root / "sdk"
            config.JAVA_HOME = str(root / "jvm" / "java-17-openjdk")
            config.GRADLE_USER_HOME = root / "gradle-home"
            os.environ["XDG_CONFIG_HOME"] = str(root / "xdg-config")
            exporter.termux_prefix = lambda: root          # "bin/aapt2" simulado
        if export:
            os.environ["FAKE_EXPORT"] = export
        yield
    finally:
        for k, v in saved.items():
            setattr(config, k, v)
        exporter.termux_prefix = saved_prefix
        exporter.shutil.which = saved_which
        verify.find_godot = saved_find
        if saved_xdg is None:
            os.environ.pop("XDG_CONFIG_HOME", None)
        else:
            os.environ["XDG_CONFIG_HOME"] = saved_xdg
        if saved_export is None:
            os.environ.pop("FAKE_EXPORT", None)
        else:
            os.environ["FAKE_EXPORT"] = saved_export


# ---------------------------------------------------------------- preparación

results = []   # (caso, status, apk_ready) — para el umbral final
config.ensure_dirs()

T1 = make_templates(build_toolchain(with_aapt2=True))
T2 = build_toolchain(with_aapt2=False)          # sin aapt2 ni plantillas

check("toolchain simulado preparado (godot/java/keytool/apksigner/aapt2)",
      all(os.access(p, os.X_OK) for p in
          [FAKE, T1 / "jvm/java-17-openjdk/bin/java", T1 / "jvm/java-17-openjdk/bin/keytool",
           T1 / "sdk/build-tools/34.0.0/apksigner", T1 / "bin/aapt2"]))

with toolchain(T1):
    v = exporter.parse_godot_version(str(FAKE))
check("versión parseada: fullname con sufijo de build (4.3.0.stable.hgfake)",
      v and v["numeric"] == "4.3.0" and v["build"] == "hgfake"
      and v["fullname"] == "4.3.0.stable.hgfake" and v["tag"] == "4.3.0-stable",
      str(v))

# ---------------------------------------------- doctor: estados honestos

with toolchain(None, no_godot=True):
    d = exporter.doctor()
check("doctor sin toolchain: sin godot/jdk/plantillas y conclusion pendiente",
      d["godot"]["ok"] is False and d["java"]["ok"] is False
      and d["templates"]["status"] == "missing" and d["ready"] is False
      and "falta" in d["conclusion"].lower(), d["conclusion"])
check("doctor sin toolchain: los dos modos reportan qué falta exactamente",
      "godot" in d["builtin_missing"] and "jdk17" in d["builtin_missing"]
      and any("aapt2" in m for m in d["gradle_missing"])
      and "plantillas" in d["gradle_missing"],
      f"builtin={d['builtin_missing']} gradle={d['gradle_missing']}")

with toolchain(T1):
    d = exporter.doctor()
check("doctor con plantillas de nombre distinto: detecta el problema del sufijo",
      d["templates"]["status"] == "mismatch_name"
      and "4.3.0.stable.hgfake" in d["templates"]["detail"], d["templates"]["detail"])
# 0.6.1: mismatch_name es auto-reparable (ensure_templates crea el enlace
# tras VERIFICAR version.txt), así que el doctor YA lo considera builtin listo;
# si el enlace fallara, ensure_templates fallaría con evidencia (nada fingido).
check("doctor antes del enlace: mismatch_name es auto-reparable -> builtin listo",
      d["builtin_ready"] is True and d["mode"] == "builtin", str(d["builtin_missing"]))

with toolchain(T1):
    fixed = exporter.ensure_templates(v, download=False)   # NUNCA descarga en pruebas
    linked = (Path(config.TEMPLATES_DIR) / "4.3.0.stable.hgfake").is_symlink()
    d2 = exporter.doctor()
check("ensure_templates sin red: crea el ENLACE con el nombre que busca esta compilación",
      fixed["ok"] and linked, str(fixed))
check("tras el enlace: doctor listo, modo builtin preferido, conclusion 'Cadena lista'",
      fixed["templates"]["status"] == "ok" and d2["ready"] is True
      and d2["mode"] == "builtin" and "lista" in d2["conclusion"], d2["conclusion"])
check("doctor con toolchain completo: gradle también estaría listo",
      d2["gradle_ready"] is True and "aapt2" not in str(d2["gradle_missing"]),
      str(d2["gradle_missing"]))

with toolchain(None, no_godot=True):
    rep = exporter.export_apk(str(Path(_TMP) / "proyecto_inexistente"), "job_sin_godot")
results.append(("sin_godot", rep["status"], False))
check("sin Godot: exportación marcada skipped (no failed, no fingida)",
      rep["status"] == "skipped" and "hg godot" in rep["detail"], rep["detail"])

# ---------------------------------------------- verificación de APKs

def fake_export(out: Path, mode: str = "ok") -> None:
    env = {**os.environ, "FAKE_EXPORT": mode}
    subprocess.run([str(FAKE), "--headless", "--path", ".", "--export-debug",
                    "Android", str(out)], capture_output=True, env=env)

apks_dir = Path(_TMP) / "apks"
fake_export(apks_dir / "bueno.apk", "ok")
fake_export(apks_dir / "sin_firma.apk", "unsigned")
fake_export(apks_dir / "sin_arm64.apk", "noarm64")
(apks_dir / "truncado.apk").write_bytes(b"PK" + b"\x00" * 100_000)

with toolchain(T1):
    verd = exporter.verify_apk(str(apks_dir / "bueno.apk"))
check("APK válido: estructura + arm64 + firma verificada con apksigner",
      verd["structure_ok"] and verd["arm64"] and verd["apksigner_ok"] is True
      and verd["verified_by"] == "apksigner" and verd["size_mb"] >= 3.0,
      str({k: verd[k] for k in ("structure_ok", "arm64", "apksigner_ok", "size_mb")}))

with toolchain(T1):
    verd = exporter.verify_apk(str(apks_dir / "sin_firma.apk"))
results.append(("sin_firma", "failed", False))
check("APK sin firma: RECHAZADO (no instalable)",
      verd["errors"] and not verd["signature_entries"] and not verd["apksigner_ok"],
      str(verd["errors"][:2]))

with toolchain(T1):
    verd = exporter.verify_apk(str(apks_dir / "truncado.apk"))
results.append(("truncado", "failed", False))
check("APK sospechosamente pequeño: RECHAZADO con evidencia de tamaño",
      any("pequeño" in e for e in verd["errors"]), str(verd["errors"][:2]))

with toolchain(T1):
    verd = exporter.verify_apk(str(apks_dir / "sin_arm64.apk"))
results.append(("sin_arm64", "failed", False))
check("APK sin lib/arm64-v8a: RECHAZADO (no corre en el teléfono)",
      any("arm64-v8a" in e for e in verd["errors"]), str(verd["errors"][:2]))

# ---------------------------------------------- export_apk: modos y fallos

# Proyecto mínimo de fixture para probar exclusivamente la cadena APK.
# No usa el generador ni una plantilla de juego.
proj_dir = config.PROJECTS_DIR / "apk_selftest"
shutil.rmtree(proj_dir, ignore_errors=True)
(proj_dir / "scenes").mkdir(parents=True)
(proj_dir / "project.godot").write_text(
    'config_version=5\\n[application]\\nconfig/name="APK Pipeline Fixture"\\n'
    'run/main_scene="res://scenes/main.tscn"\\n', encoding="utf-8")
(proj_dir / "scenes" / "main.tscn").write_text(
    '[gd_scene format=3]\\n[node name="Main" type="Node2D"]\\n', encoding="utf-8")
(proj_dir / "export_presets.cfg").write_text(
    '[preset.0]\\nname="Android"\\nplatform="Android"\\nrunnable=true\\n'
    'export_filter="all_resources"\\nexport_path="export/android/fixture.apk"\\n'
    '[preset.0.options]\\ngradle_build/use_gradle_build=false\\n'
    'arch/arm64-v8a=true\\narch/armeabi-v7a=true\\n', encoding="utf-8")
proj = proj_dir

with toolchain(T1, export="ok"):
    rep = exporter.export_apk(str(proj), "job_apk_ok", {"apk_download": False})
results.append(("e2e_builtin", rep["status"], rep["status"] == "ok"))
check("E2E modo builtin: APK producido y verificado (arm64, apksigner)",
      rep["status"] == "ok" and rep["arm64"] is True and rep["apksigner_ok"] is True
      and Path(rep["path"]).is_file() and rep["path"].endswith(".apk"),
      str({k: rep.get(k) for k in ("status", "arm64", "apksigner_ok", "path")}))
check("E2E builtin: el preset queda firmado con el keystore debug persistente",
      "keystore/debug=" in (proj / "export_presets.cfg").read_text(encoding="utf-8")
      and (Path(_TMP) / "keystore" / "debug.keystore").is_file())

with toolchain(T1, export="fail"):
    rep = exporter.export_apk(str(proj), "job_apk_fail", {"apk_download": False})
results.append(("export_fail", rep["status"], False))
check("export con exit!=0 y fallo de Gradle: failed + causa extraída",
      rep["status"] == "failed" and "Execution failed" in (rep.get("detail") or ""),
      str(rep["errors"][:3]))

with toolchain(T1, export="glibc"):
    rep = exporter.export_apk(str(proj), "job_apk_glibc", {"apk_download": False})
results.append(("glibc", rep["status"], False))
check("export con AAPT2 glibc sobre Bionic: failed + señal 'binario incompatible'",
      rep["status"] == "failed" and any("incompatible" in e for e in rep["errors"]),
      str(rep["errors"][:3]))

with toolchain(None, export="ok"):
    rep = exporter.export_apk(str(proj), "job_apk_notmpl", {"apk_download": False})
results.append(("sin_plantillas", rep["status"], False))
check("sin plantillas y sin descarga: needs_setup con detalle claro",
      rep["status"] == "needs_setup" and "plantillas" in rep["detail"].lower(), rep["detail"])

with toolchain(T1, export="ok"):
    rep = exporter.export_apk(str(proj), "job_apk_gradle", {"apk_download": False,
                                                            "apk_mode": "gradle"})
results.append(("e2e_gradle", rep["status"], rep["status"] == "ok"))
check("E2E modo gradle: build template extraído + override AAPT2 + APK ok",
      rep["status"] == "ok" and (proj / "android" / "build" / "gradle.properties").is_file()
      and "android.aapt2FromMavenOverride=" in (proj / "android" / "build" / "gradle.properties").read_text(encoding="utf-8"),
      str({k: rep.get(k) for k in ("status", "detail")} if rep["status"] != "ok" else ""))
gp_text = (proj / "android" / "build" / "gradle.properties").read_text(encoding="utf-8")
check("override AAPT2 apunta al aapt2 nativo del toolchain (no al de Maven/glibc)",
      f"android.aapt2FromMavenOverride={T1}/bin/aapt2" in gp_text
      and gp_text.count("android.aapt2FromMavenOverride=") == 1)

with toolchain(T1, export="ok"):
    r1 = exporter.prepare_gradle_project(proj, v, str(T1 / "bin" / "aapt2"))
    n_lines_1 = len((proj / "android" / "build" / "gradle.properties").read_text().splitlines())
    r2 = exporter.prepare_gradle_project(proj, v, str(T1 / "bin" / "aapt2"))
    n_lines_2 = len((proj / "android" / "build" / "gradle.properties").read_text().splitlines())
check("override AAPT2 idempotente (re-ejecución no duplica líneas)",
      r1["ok"] and r2["ok"] and n_lines_1 == n_lines_2, f"{n_lines_1} vs {n_lines_2}")

with toolchain(T1):
    flag1 = exporter.set_gradle_build_flag(proj, True)
    txt = (proj / "export_presets.cfg").read_text(encoding="utf-8")
    flag2 = exporter.set_gradle_build_flag(proj, False)
    txt2 = (proj / "export_presets.cfg").read_text(encoding="utf-8")
check("set_gradle_build_flag alterna true/false dentro del preset Android",
      flag1["ok"] and flag2["ok"] and "gradle_build/use_gradle_build=true" in txt
      and "gradle_build/use_gradle_build=false" in txt2,
      f"{flag1} {flag2}")

with toolchain(T1):
    ks1 = exporter.ensure_keystore()
    size1 = os.path.getsize(config.KEYSTORE_DIR / "debug.keystore")
    ks2 = exporter.ensure_keystore()
    size2 = os.path.getsize(config.KEYSTORE_DIR / "debug.keystore")
check("keystore debug generado una sola vez y persistente",
      ks1["ok"] and ks2["ok"] and size1 == size2 and size1 > 1000)

with toolchain(T1):
    es = exporter.prepare_editor_settings(v, Path(config.SDK_DIR), {"ok": True, "java_home": str(T1 / "jvm/java-17-openjdk")},
                                          {"ok": True, "path": str(config.KEYSTORE_DIR / "debug.keystore")})
    es_path = Path(es["path"])
    created_ok = es_path.is_file() and 'export/android/android_sdk_path="' in es_path.read_text(encoding="utf-8")
    exporter.prepare_editor_settings(v, Path(config.SDK_DIR), {"ok": True, "java_home": str(T1 / "jvm/java-17-openjdk")},
                                     {"ok": True, "path": str(config.KEYSTORE_DIR / "debug.keystore")})
    patched = es_path.read_text(encoding="utf-8").count("export/android/java_sdk_path=")
check("editor_settings-4.tres creado/parcheado con rutas (una sola clave por campo)",
      es["ok"] and created_ok and patched == 1, f"{es} count={patched}")

# ---------------------------------------------- pipeline REAL (jobs.run_job)

def _start_mock_llm_thread():
    """Fixture de pruebas: mock LLM en un hilo (el pipeline ya NO genera sin IA)."""
    import threading
    from http.server import HTTPServer
    sys.path.insert(0, str(TESTS_DIR))
    import mock_llm as _mock
    srv = HTTPServer(("127.0.0.1", 0), _mock.Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    from hipergames import providers as _prov
    _prov.set_active("custom", "sk-MOCKAPKTEST0001", f"http://127.0.0.1:{port}/v1",
                     "mock-large")
    return port


_start_mock_llm_thread()


async def _run_job(tool, export_mode):
    with toolchain(tool, export=export_mode):
        job = jobs.manager.create("juego de plataformas apk de prueba", {})
        await jobs.manager.run_job(job)
        return job

job_ok = asyncio.run(_run_job(T1, "ok"))
snap = job_ok.snapshot()
results.append(("e2e_job", (snap.get("apk") or {}).get("status"), snap.get("apk_ready")))
check("E2E pipeline completo: job done con APK listo y apk_ready=True",
      snap["status"] == "done" and snap.get("apk_ready") is True
      and (snap.get("apk") or {}).get("status") == "ok"
      and any("APK instalable listo" in ln for ln in snap["logs"]),
      f"apk={(snap.get('apk') or {}).get('status')}")

job_no = asyncio.run(_run_job(None, "ok"))
snap = job_no.snapshot()
results.append(("e2e_job_sin_cadena", (snap.get("apk") or {}).get("status"), snap.get("apk_ready")))
check("E2E sin cadena: job done, juego entregado, APK needs_setup (nunca fingido)",
      snap["status"] == "done" and snap.get("apk_ready") is False
      and (snap.get("apk") or {}).get("status") == "needs_setup"
      and any("APK no generado" in ln for ln in snap["logs"]),
      f"apk={(snap.get('apk') or {}).get('status')}")

jobs.manager.retry(job_ok)
snap = job_ok.snapshot()
check("retry también limpia el estado APK del intento anterior",
      snap.get("apk") is None and snap.get("apk_ready") is False)

# ---------------------------------------------- UMBRAL FINAL

malos = [(n, r) for (n, st, r) in results if st in ("failed", "skipped", "needs_setup") and r]
check("UMBRAL: ningún caso fallido/pendiente queda como apk_ready=True", not malos, str(malos))
buenos = [(n, st) for (n, st, r) in results if r]
check("UMBRAL inverso: los 3 E2E con cadena completa (builtin, gradle, job) SÍ entregan APK",
      len(buenos) == 3 and all(n.startswith("e2e") for n, _ in buenos), str(buenos))

shutil.rmtree(_TMP, ignore_errors=True)

print("\n===== APK: %d OK / %d FALLO =====" % (len(passed), len(failed)))
if failed:
    for f in failed:
        print("FALLO:", f)
    sys.exit(1)
