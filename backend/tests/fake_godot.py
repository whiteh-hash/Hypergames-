#!/usr/bin/env python3
"""Godot headless SIMULADO para las pruebas de HiperGames.

NO es Godot: es un binario falso (ejecutable) cuyo comportamiento se controla
con variables de entorno. Imita la interfaz que verify.py y exporter.py usan
de verdad:

    godot --version
    godot --headless --path <dir> --import
    godot --headless --path <dir> --quit-after 60
    godot --headless --path <dir> --export-debug "Android" <salida.apk>

Variables de control:
  FAKE_GODOT_MODE   ok | warning | import_fail | smoke_fail | script_error |
                    engine_error | import_hang | smoke_hang
  FAKE_EXPORT       ok | fail | glibc | unsigned | noarm64 | warn
  FAKE_PLAYTEST     ok | fail | script_error | hang   (solo en la llamada -s/--script,
                    añadido en 1.0; el resto de modos no cambia)

Cada modo de exportación aísla UNA señal de fallo para que las pruebas
demuestren que esa señal, por sí sola, impide entregar un APK como instalable:
  ok        -> APK con estructura real (manifiesto, dex, lib/arm64-v8a, firma META-INF)
  fail      -> exit 1 con fallo de Gradle ("What went wrong...")
  glibc     -> exit 1 con "Exec format error" (AAPT2 glibc sobre Bionic)
  unsigned  -> APK SIN entradas de firma en META-INF
  noarm64   -> APK solo con lib/armeabi-v7a (no corre en el teléfono ARM64)
  warn      -> APK válido + línea WARNING (los avisos no son fallos)
"""
import os
import sys
import time
import zipfile

MODE = os.environ.get("FAKE_GODOT_MODE", "ok")
EXPORT = os.environ.get("FAKE_EXPORT", "")
PLAYTEST = os.environ.get("FAKE_PLAYTEST", "ok")
ARGS = sys.argv[1:]
IS_IMPORT = "--import" in ARGS
IS_EXPORT = "--export-debug" in ARGS or "--export-release" in ARGS
IS_PLAYTEST = "-s" in ARGS or "--script" in ARGS

BANNER = "Godot Engine v4.3.0.stable.hgfake - https://godotengine.org"


def run_version() -> int:
    print(BANNER)
    return 0


def run_import() -> int:
    print(BANNER)
    print("Cargando editor de recursos...")
    if MODE == "import_hang":
        time.sleep(30)          # nunca termina: el test ajusta el timeout a ~2 s
    if MODE == "import_fail":
        print("Importación de recursos interrumpida")
        return 1                # salida LIMPIA: solo el código de salida delata
    return 0


def _fake_apk(path: str, signed: bool = True, arm64: bool = True, size_mb: float = 4.5) -> None:
    # bytes incompresibles (como los ELF reales) para que el tamaño sea real
    entries = {
        "AndroidManifest.xml": os.urandom(4096),
        "resources.arsc": os.urandom(2048),
        "classes.dex": b"dex\n" + os.urandom(4096),
        "assets/project.pck": b"GPKG" + os.urandom(4096),
    }
    if arm64:
        entries["lib/arm64-v8a/libgodot.android.template_debug.so"] = b"\x7fELF" + os.urandom(8192)
    else:
        entries["lib/armeabi-v7a/libgodot.android.template_debug.so"] = b"\x7fELF" + os.urandom(8192)
    if signed:
        entries["META-INF/MANIFEST.MF"] = b"Manifest-Version: 1.0\nHG-Fake\n"
        entries["META-INF/CERT.SF"] = b"Signature-Version: 1.0\nHG-Fake\n"
        entries["META-INF/CERT.RSA"] = b"\x30\x82" + os.urandom(512)
    entries["assets/pad.bin"] = os.urandom(int(size_mb * 1024 * 1024))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, blob in entries.items():
            zf.writestr(name, blob)


def run_export() -> int:
    print(BANNER)
    # salida = último argumento (después de "--export-debug <preset>")
    out = ARGS[-1]
    if EXPORT == "fail":
        print("Gradle Daemon started...")
        print("FAILURE: Build failed with an exception.")
        print("* What went wrong:")
        print("Execution failed for task ':app:processDebugResources'.")
        print("Android resource linking failed")
        return 1
    if EXPORT == "glibc":
        print("ERROR: Cannot run aapt2: Exec format error (binario incompatible)")
        return 1
    if EXPORT == "unsigned":
        _fake_apk(out, signed=False)
        print("Exportando APK sin firma")
        return 0
    if EXPORT == "noarm64":
        _fake_apk(out, arm64=False)
        print("Exportando APK solo con armeabi-v7a")
        return 0
    if EXPORT == "warn":
        _fake_apk(out)
        print("WARNING: Fake de aviso benigno del motor")
        return 0
    _fake_apk(out)
    print("Saving APK...")
    print("Export completado")
    return 0


def run_smoke() -> int:
    print(BANNER)
    print("Iniciando escena principal...")
    if MODE == "smoke_hang":
        time.sleep(30)
    if MODE == "smoke_fail":
        print("La escena terminó antes de tiempo")
        return 2                # salida LIMPIA: solo el código de salida delata
    if MODE == "script_error":
        print("SCRIPT ERROR: La variable 'velocidad_salto' no está declarada en el alcance actual")
        return 0                # exit 0: solo la línea SCRIPT ERROR delata
    if MODE == "engine_error":
        print("ERROR: No se pudo abrir el recurso res://datos/nivel_principal.json")
        return 0                # exit 0: solo la línea ERROR delata
    if MODE == "warning":
        print("WARNING: La variable 'contando' se declara pero no se usa en la función")
        return 0
    print("Terminado tras 60 fotogramas")
    return 0


def run_playtest() -> int:
    """Simulación del driver de playtest del género (1.0)."""
    print(BANNER)
    print("Cargando escena principal para playtest...")
    if PLAYTEST == "hang":
        time.sleep(30)
    if PLAYTEST == "fail":
        print("PLAYTEST FAIL: invariante del género incumplida (simulada)")
        return 1
    if PLAYTEST == "script_error":
        print("SCRIPT ERROR: Invalid access to property 'inexistente' on a base Node")
        return 1
    print("PLAYTEST OK: invariants cumplidas (simulado)")
    return 0


if __name__ == "__main__":
    if "--version" in ARGS:
        sys.exit(run_version())
    if IS_PLAYTEST:
        sys.exit(run_playtest())
    if IS_EXPORT:
        sys.exit(run_export())
    sys.exit(run_import() if IS_IMPORT else run_smoke())
