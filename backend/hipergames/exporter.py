"""Exportación APK automática en Android/Termux (sin PC, sin root, sin Editor).

Meta: que el proyecto Godot generado por la IA se convierta en un APK
instalable en el propio teléfono, en segundo plano, y que la app hyperGames
pueda entregarlo con un botón de instalación.

Cadena (dos modos, el mismo objetivo):

  Modo "builtin" (ligero, preferido cuando está listo)
    Godot headless empaqueta el APK con la plantilla precompilada
    (android_debug.apk) y firma con `apksigner` de Build-Tools.

  Modo "gradle" (completo; necesario para AAB / plugins / manifiesto propio)
    Godot invoca el Android Build Template (`android_source.zip` ->
    android/build) y Gradle compila; aquí aparece el problema clásico de
    Termux: el AAPT2 que baja el Android Gradle Plugin es un binario Linux
    (glibc) que NO corre sobre Bionic. Solución documentada (AGP >= 3.5):
    la propiedad `android.aapt2FromMavenOverride` apuntando al AAPT2 nativo
    de Termux (paquete `aapt`: /data/data/com.termux/files/usr/bin/aapt2).
    Se escribe en el gradle.properties DEL PROYECTO GENERADO (nunca a mano,
    nunca en archivos globales) y es idempotente.

Reglas de honestidad (v0.3.3+):
  - Nada se declara listo sin evidencia ejecutada (cada componente se PROBA:
    se corre --version / -version, no se mira el PATH a secas).
  - Un APK sin binarios arm64-v8a, sin firma verificable o sospechosamente
    pequeño NO se entrega como instalable.
  - Cuando falta algo: status "needs_setup" + lista exacta de lo que falta y
    el comando que lo resuelve. Nunca se finge un APK.

Compatibilidad de plantillas (investigada, NO se asume nada):
  - Godot busca las plantillas en ~/.local/share/godot/export_templates/
    <NOMBRE_COMPLETO_DE_SU_VERSION>. Una compilación Termux reporta p. ej.
    "4.7.2.stable.termux" y por eso NO encuentra "4.7.2.stable" (el nombre
    del directorio oficial). Es el síntoma "no encontramos plantillas".
  - El .tpz oficial de la MISMA versión numérica contiene android_debug.apk /
    android_release.apk / android_source.zip + version.txt con la versión
    numérica: son compatibles con cualquier compilación del mismo tag
    (los binarios de plantilla son el motor para Android, no para el host).
    NO lo son: plantillas de otra versión ni las de escritorio.
  - Por eso: se instala el .tpz de la versión numérica exacta y se crea un
    ENLACE con el nombre completo que espera esta compilación, tras verificar
    version.txt. Si version.txt no coincide -> se rechaza (incompatible).
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

from . import config

SETUP_MARKER = ".hipergames_gradle_ready"
GRADLE_PROPS_MARK = "# hipergames-aapt2-override"

# umbrales de sanidad del APK (Godot android_debug template pesa decenas de MB)
APK_MIN_SIZE_MB = 3.0


# ---------------------------------------------------------------- utilidades

def log_print(msg: str) -> None:
    print(f"[apk] {msg}")


def run_cmd(cmd: list, timeout: int = 30, env: dict | None = None) -> tuple[int | None, str]:
    """Ejecuta y devuelve (rc, salida). Clasifica los modos de fallo reales:
    None = binario no encontrado; -1 = no ejecutable/incompatible (p. ej.
    binario glibc sobre Bionic: 'Exec format error')."""
    try:
        proc = subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                              timeout=timeout, env=env)
        out = (proc.stdout or "") + (proc.stderr or "")
        return proc.returncode, out[:4000]
    except FileNotFoundError:
        return None, "no encontrado"
    except PermissionError as exc:
        return -1, f"no ejecutable: {exc}"
    except OSError as exc:
        # binario de otra libc/arquitectura: "Exec format error", etc.
        return -1, f"incompatible: {exc}"
    except subprocess.TimeoutExpired:
        return -2, "timeout"


def is_termux() -> bool:
    return bool(os.environ.get("TERMUX_VERSION")) or "/com.termux/" in os.environ.get("PREFIX", "")


def detect_arch() -> str:
    try:
        return platform.machine() or os.uname().machine  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return platform.machine() or "?"


def termux_prefix() -> Path:
    return Path(os.environ.get("PREFIX", "/data/data/com.termux/files/usr"))


# ---------------------------------------------------------------- Godot / versión

def parse_godot_version(godot_bin: str) -> dict | None:
    """Corre `godot --version` y parsea p. ej. 'Godot Engine v4.7.2.stable.termux'.
    Devuelve {'numeric','status','build','fullname','numeric_name','tag'} o None."""
    rc, out = run_cmd([godot_bin, "--version"])
    if rc != 0:
        return None
    line = (out.strip().splitlines() or [""])[0]
    m = re.search(r"v?(\d+\.\d+(?:\.\d+)?)\.([a-z]+)(?:\.([A-Za-z0-9._-]+))?", line)
    if not m:
        return None
    numeric, status, build = m.group(1), m.group(2), (m.group(3) or "official")
    return {
        "numeric": numeric,               # 4.7.2
        "status": status,                 # stable
        "build": build,                   # termux / official / custom_build
        "fullname": f"{numeric}.{status}.{build}",      # 4.7.2.stable.termux
        "numeric_name": f"{numeric}.{status}",          # 4.7.2.stable
        "tag": f"{numeric}-{status}",                    # 4.7.2-stable (releases GitHub)
        "raw": line,
    }


def get_godot_bin_and_version() -> tuple[str | None, dict | None]:
    from . import verify
    godot = verify.find_godot()
    if not godot:
        return None, None
    return godot, parse_godot_version(godot)


# ---------------------------------------------------------------- plantillas

def _templates_candidate_dirs(fullname: str, numeric_name: str) -> list[Path]:
    base = Path(config.TEMPLATES_DIR)
    if not base.is_dir():
        return []
    exact = base / fullname
    if exact.is_dir():
        return [exact]
    # directorios numéricamente equivalentes (misma versión, otro nombre de build)
    out = []
    for child in sorted(base.iterdir()):
        if child.is_dir() and re.match(rf"^{re.escape(numeric_name)}(\.[A-Za-z0-9._-]+)?$",
                                       child.name):
            out.append(child)
    return out


def _check_template_contents(d: Path) -> dict:
    need_builtin = ("android_debug.apk", "android_release.apk")
    need_gradle = "android_source.zip"
    files = {n: (d / n).is_file() for n in (need_builtin[0], need_builtin[1], need_gradle)}
    vtxt = d / "version.txt"
    vstr = None
    if vtxt.is_file():
        try:
            vstr = vtxt.read_text(encoding="utf-8").strip().splitlines()[0]
        except Exception:  # noqa: BLE001
            vstr = "(ilegible)"
    builtin_ok = all(files[n] for n in need_builtin)
    return {"dir": str(d), "files": files, "builtin_ok": builtin_ok,
            "gradle_ok": files[need_gradle], "version_txt": vstr}


def templates_status(version: dict | None) -> dict:
    """Estado de las plantillas para la versión EXACTA del motor instalado."""
    if not version:
        return {"status": "missing", "detail": "Sin motor Godot no hay plantillas que buscar",
                "expected_dir": str(Path(config.TEMPLATES_DIR) / (version or {}).get("fullname", "?"))}
    base = Path(config.TEMPLATES_DIR)
    expected = base / version["fullname"]
    cands = _templates_candidate_dirs(version["fullname"], version["numeric_name"])
    detail = ""
    if cands:
        checked = _check_template_contents(cands[0])
        checked["expected_dir"] = str(expected)
        name_match = cands[0].name == version["fullname"]
        vok = (not checked["version_txt"] or checked["version_txt"].startswith(version["numeric"]))
        if checked["version_txt"] and not vok:
            checked["status"] = "incompatible"
            detail = (f"INCOMPATIBLE: version.txt={checked['version_txt']} no coincide con "
                      f"el motor {version['numeric']} (no se mezclan versiones)")
        elif not name_match:
            # el motor AÚN no puede cargarlas: busca su fullname exacto
            checked["status"] = "mismatch_name"
            detail = (f"Las plantillas están en '{cands[0].name}' pero esta compilación busca "
                      f"'{version['fullname']}' (sufijo del nombre de build). Se puede "
                      "resolver con un enlace tras verificar version.txt.")
        elif checked["builtin_ok"]:
            checked["status"] = "ok"
            detail = "Plantillas encontradas y compatibles"
        else:
            checked["status"] = "incomplete"
            detail = "El directorio existe pero faltan los archivos de plantilla Android"
        checked["detail"] = detail
        return checked
    return {"status": "missing",
            "detail": f"No hay plantillas en {base} para la versión {version['numeric_name']} "
                      "(el síntoma clásico de una compilación Termux: busca "
                      f"'{version['fullname']}' y el .tpz oficial se extrae como "
                      f"'{version['numeric_name']}')",
            "expected_dir": str(expected)}


def fix_templates_name(version: dict, source: Path, log=log_print) -> dict:
    """Crea el enlace <fullname> -> <dir numérico> (idempotente)."""
    expected = Path(config.TEMPLATES_DIR) / version["fullname"]
    checked = _check_template_contents(source)
    if not checked["builtin_ok"]:
        return {"ok": False, "detail": "La fuente no contiene android_debug/release.apk"}
    vok = not checked["version_txt"] or checked["version_txt"].startswith(version["numeric"])
    if not vok:
        return {"ok": False, "detail": f"INCOMPATIBLE: version.txt={checked['version_txt']} "
                                       f"vs motor {version['numeric']}"}
    expected.parent.mkdir(parents=True, exist_ok=True)
    if expected.exists() or expected.is_symlink():
        if expected.is_symlink() and expected.resolve() == source.resolve():
            return {"ok": True, "detail": "El enlace ya existía"}
        if expected.is_dir() and not expected.is_symlink():
            return {"ok": False, "detail": f"{expected} ya existe como carpeta real; no la toco"}
        expected.unlink()
    expected.symlink_to(source, target_is_directory=True)
    log(f"Plantillas enlazadas: {expected.name} -> {source.name}")
    return {"ok": True, "detail": f"Enlace creado: {expected} -> {source}"}


def ensure_templates(version: dict, download: bool = True, log=log_print) -> dict:
    """Asegura plantillas de la versión numérica EXACTA + enlace del nombre de build.
    Descarga una sola vez (persistente); nunca re-descarga si ya están."""
    st = templates_status(version)
    if st["status"] == "ok":
        return {"ok": True, "status": st["status"], "detail": st.get("detail", "ok"),
                "templates": st}
    if st["status"] == "incompatible":
        return {"ok": False, "status": "incompatible", "detail": st["detail"], "templates": st}

    # hay candidato numérico válido con nombre distinto -> enlace
    cands = _templates_candidate_dirs(version["fullname"], version["numeric_name"])
    if cands and cands[0].name != version["fullname"]:
        fixed = fix_templates_name(version, cands[0], log)
        if fixed["ok"]:
            return {"ok": True, "status": "ok", "detail": fixed["detail"],
                    "templates": templates_status(version)}
        return {"ok": False, "status": "incompatible", "detail": fixed["detail"], "templates": st}

    if not download:
        return {"ok": False, "status": "missing",
                "detail": st["detail"] + " Descarga única automática disponible con setup.",
                "templates": st}

    # descarga del .tpz oficial de la MISMA versión numérica (una sola vez)
    # GitHub publica los assets con GUION (Godot_v4.7.2-stable_...) aunque el
    # nombre interno de la carpeta use PUNTO (4.7.2.stable): se prueban ambos.
    base = (f"https://github.com/godotengine/godot/releases/download/{version['tag']}")
    url_candidates = [f"{base}/Godot_v{version['tag']}_export_templates.tpz",
                      f"{base}/Godot_v{version['numeric_name']}_export_templates.tpz"]
    cache = Path(config.CACHE_DIR)
    cache.mkdir(parents=True, exist_ok=True)
    tpz = cache / f"Godot_v{version['numeric_name']}_export_templates.tpz"
    last_err = None
    for url in url_candidates:
        log(f"Descargando plantillas oficiales ({version['numeric_name']}) — descarga ÚNICA...")
        log(f"  {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "hyperGames/1.0"})
            with urllib.request.urlopen(req, timeout=600) as resp, open(tpz, "wb") as fh:
                total = 0
                while True:
                    chunk = resp.read(1024 * 512)
                    if not chunk:
                        break
                    fh.write(chunk)
                    total += len(chunk)
                    if total % (20 * 1024 * 1024) < 512 * 1024:
                        log(f"  ...{total // (1024 * 1024)} MB")
            if total < 10 * 1024 * 1024:
                last_err = f"Descarga sospechosamente pequeña ({total} bytes); no la uso"
                continue
            break
        except Exception as exc:  # noqa: BLE001 — red/404/timeout
            last_err = str(exc)
            tpz.unlink(missing_ok=True)
    else:
        return {"ok": False, "status": "needs_setup",
                "detail": (f"No se pudo descargar el .tpz oficial ({last_err}). Descárgalo a mano "
                           f"y extrae 'templates/' en {config.TEMPLATES_DIR}/{version['numeric_name']}"),
                "templates": st}
    try:
        dest = Path(config.TEMPLATES_DIR) / version["numeric_name"]
        with zipfile.ZipFile(tpz) as zf:
            names = zf.namelist()
            if not any(n.startswith("templates/") for n in names):
                return {"ok": False, "status": "failed",
                        "detail": "El .tpz no tiene la estructura 'templates/'; no lo instalo",
                        "templates": st}
            dest.parent.mkdir(parents=True, exist_ok=True)
            zf.extractall(dest.parent)
        src = dest.parent / "templates"
        if src.is_dir():
            if dest.exists():
                shutil.rmtree(dest, ignore_errors=True)
            src.rename(dest)
        vtxt = (dest / "version.txt")
        if vtxt.is_file():
            inside = vtxt.read_text(encoding="utf-8").strip().splitlines()[0]
            if not inside.startswith(version["numeric"]):
                shutil.rmtree(dest, ignore_errors=True)
                return {"ok": False, "status": "incompatible",
                        "detail": f"El .tpz descargado es {inside} pero el motor es "
                                  f"{version['numeric']}: NO son intercambiables",
                        "templates": st}
        tpz.unlink(missing_ok=True)
        fixed = fix_templates_name(version, dest, log)
        return {"ok": fixed["ok"], "status": "ok" if fixed["ok"] else "incompatible",
                "detail": f"Plantillas instaladas en {dest}. " + fixed["detail"],
                "templates": templates_status(version)}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "status": "failed", "detail": f"Instalación fallida: {exc}",
                "templates": st}


# ---------------------------------------------------------------- JDK

def find_java() -> dict:
    """Detecta JAVA_HOME REAL y la versión ejecutándola (sin fingir)."""
    candidates = []
    if config.JAVA_HOME:
        candidates.append(Path(config.JAVA_HOME))
    termux_jvm = termux_prefix() / "lib" / "jvm"
    if termux_jvm.is_dir():
        for jvm in sorted(termux_jvm.iterdir(), reverse=True):
            candidates.append(jvm)
    java_path = shutil.which("java")
    if java_path:
        real = Path(java_path).resolve()
        candidates.append(real.parent.parent)
    for jh in candidates:
        java_bin = jh / "bin" / "java"
        if not java_bin.is_file():
            continue
        rc, out = run_cmd([java_bin, "-version"])
        if rc == 0:
            m = re.search(r'version "(\d+)', out)
            ver = int(m.group(1)) if m else 0
            ok = ver >= 17
            return {"ok": ok, "java_home": str(jh), "version": ver,
                    "detail": (f"JDK {ver} en {jh}" if ok else
                               f"JDK {ver} en {jh}: Godot Android/Gradle requiere 17+"),
                    "evidence": out.splitlines()[0][:120]}
    return {"ok": False, "java_home": None, "version": None,
            "detail": "Sin JDK 17 ejecutable (Termux: pkg install openjdk-17)"}


def ensure_keystore(log=log_print) -> dict:
    """Keystore debug persistente (~/.hipergames/keystore/debug.keystore)."""
    ks = Path(config.KEYSTORE_DIR) / "debug.keystore"
    if ks.is_file() and ks.stat().st_size > 1000:
        return {"ok": True, "path": str(ks), "detail": "Keystore debug ya existía"}
    java = find_java()
    if not java["ok"]:
        return {"ok": False, "detail": f"Sin JDK no puedo generar keystore: {java['detail']}"}
    ks.parent.mkdir(parents=True, exist_ok=True)
    cmd = [java["java_home"] + "/bin/keytool", "-genkeypair", "-v",
           "-keystore", str(ks), "-alias", "androiddebugkey",
           "-storepass", "android", "-keypass", "android",
           "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
           "-dname", "CN=HiperGames Debug, OU=HiperGames, O=HiperGames, C=ES"]
    rc, out = run_cmd(cmd, timeout=120)
    if rc == 0 and ks.is_file():
        log("Keystore debug generado (persistente; sirve para firmar y actualizar)")
        return {"ok": True, "path": str(ks), "detail": "Keystore debug generado"}
    return {"ok": False, "detail": f"keytool falló (rc={rc}): {out[:300]}"}


# ---------------------------------------------------------------- SDK / apksigner / aapt2

def find_sdk() -> dict:
    sdk = Path(config.SDK_DIR)
    if not sdk.is_dir():
        return {"ok": False, "detail": f"Sin Android SDK en {sdk} "
                "(setup lo instala; solo hace falta para modo gradle / firma builtin con apksigner)",
                "platforms": [], "build_tools": []}
    plats = sorted(p.name for p in (sdk / "platforms").glob("android-*")) if (sdk / "platforms").is_dir() else []
    bts = sorted(p.name for p in (sdk / "build-tools").iterdir()) if (sdk / "build-tools").is_dir() else []
    ok = bool(bts)
    return {"ok": ok, "platforms": plats, "build_tools": bts,
            "detail": (f"SDK en {sdk}: platforms={plats or 'ninguna'}, build-tools={bts or 'ninguna'}"
                       if ok else f"SDK sin build-tools en {sdk}")}


def find_apksigner(sdk: dict | None = None) -> dict:
    """apksigner REAL y ejecutable: build-tools del SDK o paquete Termux."""
    sdk = sdk or find_sdk()
    tried = []
    if sdk.get("build_tools"):
        bt_root = Path(config.SDK_DIR) / "build-tools"
        for bt in sorted(sdk["build_tools"], reverse=True):
            cand = bt_root / bt / "apksigner"
            if cand.is_file():
                tried.append(str(cand))
                rc, out = run_cmd([cand, "--version"], timeout=60)
                if rc == 0:
                    return {"ok": True, "path": str(cand), "source": f"build-tools/{bt}",
                            "detail": f"apksigner {out.strip()[:60]} (build-tools/{bt})"}
    termux_apk = termux_prefix() / "bin" / "apksigner"
    if termux_apk.is_file():
        tried.append(str(termux_apk))
        rc, out = run_cmd([termux_apk, "--version"], timeout=60)
        if rc == 0:
            return {"ok": True, "path": str(termux_apk), "source": "paquete Termux",
                    "detail": f"apksigner {out.strip()[:60]} (paquete Termux)"}
    which = shutil.which("apksigner")
    if which:
        tried.append(which)
        rc, out = run_cmd([which, "--version"], timeout=60)
        if rc == 0:
            return {"ok": True, "path": which, "source": "PATH",
                    "detail": f"apksigner {out.strip()[:60]} (PATH)"}
    return {"ok": False, "path": None, "tried": tried,
            "detail": "apksigner no ejecutable (Termux: pkg install apksigner, "
                      "o setup instala build-tools)"}


def find_aapt2() -> dict:
    """AAPT2 ejecutable: paquete Termux, PATH o build-tools del SDK.
    El AAPT2 de build-tools es glibc: en Termux NO correrá (rc=-1) y queda
    documentado como incompatible; en escritorio es el AAPT2 válido."""
    res = {"ok": False, "path": None, "detail": "", "official_incompatible": None}
    prefix_bin = termux_prefix() / "bin" / "aapt2"
    sdk_cands = []
    sdk_bt = Path(config.SDK_DIR) / "build-tools"
    if sdk_bt.is_dir():
        sdk_cands = [str(p / "aapt2") for p in sorted(sdk_bt.iterdir(), reverse=True)]
    cand = shutil.which("aapt2")
    for path in ([str(prefix_bin)] if prefix_bin.is_file() else []) \
            + ([cand] if cand else []) + sdk_cands:
        rc, out = run_cmd([path, "version"], timeout=30)
        if rc == 0:
            res.update(ok=True, path=path,
                       detail=f"AAPT2 nativo OK en {path} ({out.splitlines()[0][:80]})")
            return res
        if rc == -1:
            res["official_incompatible"] = (f"AAPT2 en {path} NO es ejecutable en este "
                                            f"sistema ({out[:120]}): binario glibc/x86 "
                                            "sobre Android-Bionic/ARM64")
    if not res["ok"]:
        res["detail"] = (res.get("official_incompatible")
                         or "AAPT2 nativo no encontrado (Termux: pkg install aapt)")
    return res


def gradle_aapt2_override(project_dir: Path, aapt2_path: str | None, log=log_print) -> dict:
    """Escribe el override de AAPT2 en el gradle.properties del PROYECTO GENERADO.
    Idempotente, sin tocar archivos globales ni a mano en cada build."""
    props = project_dir / "android" / "build" / "gradle.properties"
    if not props.is_file():
        return {"ok": False, "detail": f"No existe {props} (android_source.zip sin extraer)"}
    text = props.read_text(encoding="utf-8")
    # idempotente: elimina CUALQUIER línea previa de las claves que gestionamos
    managed = ("android.aapt2FromMavenOverride", "org.gradle.jvmargs",
               "org.gradle.daemon", "# hipergames")
    lines = [ln for ln in text.splitlines()
             if not any(ln.strip().startswith(k) for k in managed)]
    if aapt2_path:
        lines += [GRADLE_PROPS_MARK,
                  f"android.aapt2FromMavenOverride={aapt2_path}",
                  "# hipergames: memoria ajustada para teléfonos (sin daemon)",
                  "org.gradle.jvmargs=-Xmx1024m -XX:MaxMetaspaceSize=512m",
                  "org.gradle.daemon=false"]
        props.write_text("\n".join(lines) + "\n", encoding="utf-8")
        log(f"AAPT2 override escrito en {props} -> {aapt2_path}")
        return {"ok": True, "detail": f"override AAPT2 -> {aapt2_path}"}
    props.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"ok": False, "detail": "Sin AAPT2 nativo no escribo override (fallaría igual); "
                                   "instala 'pkg install aapt' o usa el modo builtin"}


def prepare_gradle_project(project_dir: Path, version: dict, aapt2_path: str | None,
                           log=log_print) -> dict:
    """Extrae android_source.zip -> android/build (persistente) + override AAPT2."""
    st = templates_status(version)
    src_zip = None
    for d in _templates_candidate_dirs(version["fullname"], version["numeric_name"]):
        if (d / "android_source.zip").is_file():
            src_zip = d / "android_source.zip"
            break
    if not src_zip:
        return {"ok": False, "detail": "android_source.zip no está en las plantillas "
                                       "(es lo que trae el Android Build Template)"}
    build_dir = project_dir / "android" / "build"
    marker = build_dir / SETUP_MARKER
    if not marker.is_file():
        build_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(src_zip) as zf:
            zf.extractall(build_dir)
        marker.write_text(f"extraído de {src_zip} por hyperGames 0.3.4\n", encoding="utf-8")
        log(f"Android Build Template extraído en {build_dir} (una sola vez)")
    else:
        log("Android Build Template ya estaba extraído (persistente)")
    over = gradle_aapt2_override(project_dir, aapt2_path, log)
    return {"ok": over["ok"], "detail": over["detail"],
            "build_dir": str(build_dir)}


# ---------------------------------------------------------------- editor settings / preset

def editor_settings_path() -> Path:
    cfg_dir = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "godot"
    existing = sorted(cfg_dir.glob("editor_settings-4*.tres"))
    return existing[-1] if existing else cfg_dir / "editor_settings-4.tres"


def prepare_editor_settings(version: dict | None, sdk_dir: Path, java: dict,
                            keystore: dict, log=log_print) -> dict:
    """Escribe (o parchea) editor_settings-4.tres con las rutas que el export
    headless necesita: java_sdk_path, android_sdk_path, keystores debug."""
    path = editor_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    ks = keystore.get("path") if keystore.get("ok") else ""
    lines_new = {
        "java_sdk_path": java.get("java_home") or "",
        "android_sdk_path": str(sdk_dir),
        "debug_keystore": ks,
        "debug_keystore_user": "androiddebugkey",
        "debug_keystore_pass": "android",
    }
    if path.is_file():
        text = path.read_text(encoding="utf-8")
        changed = 0
        for key, val in lines_new.items():
            pat = re.compile(rf"^\s*export/android/{key}\s*=.*$", re.M)
            new_line = f'export/android/{key}="{val}"'
            if pat.search(text):
                text = pat.sub(new_line, text)
                changed += 1
            else:
                text += "\n" + new_line
                changed += 1
        path.write_text(text, encoding="utf-8")
        log(f"Editor settings parcheados ({changed} claves export/android) en {path}")
        return {"ok": True, "path": str(path), "detail": f"parcheado ({changed} claves)"}
    body = "\n".join(f'export/android/{k}="{v}"' for k, v in lines_new.items())
    path.write_text(
        f'[gd_resource type="EditorSettings" format=3]\n\n[resource]\n{body}\n',
        encoding="utf-8")
    log(f"Editor settings creados en {path}")
    return {"ok": True, "path": str(path), "detail": "creado"}


def patch_preset_keystore(project_dir: Path, keystore: dict, log=log_print) -> dict:
    """Deja el preset Android del proyecto firmado con el keystore debug."""
    if not keystore.get("ok"):
        return {"ok": False, "detail": "Sin keystore no puedo firmar"}
    preset = project_dir / "export_presets.cfg"
    if not preset.is_file():
        return {"ok": False, "detail": "export_presets.cfg no existe en el proyecto"}
    text = preset.read_text(encoding="utf-8")
    m = re.search(r'(\[preset\.\d+\][^\[]*platform="Android"[^\[]*\[preset\.\d+\.options\]\n)',
                  text, re.S)
    if not m:
        return {"ok": False, "detail": "No encontré el preset Android en export_presets.cfg"}
    block_end = text.find("[preset.", m.end())
    # Godot 4.7.x renombró las opciones del preset: keystore/debug_password
    # (antes debug_pass). Se escriben AMBOS nombres: el nuevo es el que el
    # motor 4.7 lee; el antiguo queda como opción extra inofensiva para
    # compatibilidad con compilaciones más viejas.
    options = (f'keystore/debug="{keystore["path"]}"\n'
               'keystore/debug_user="androiddebugkey"\n'
               'keystore/debug_pass="android"\n'
               'keystore/debug_password="android"\n'
               f'keystore/release="{keystore["path"]}"\n'
               'keystore/release_user="androiddebugkey"\n'
               'keystore/release_pass="android"\n'
               'keystore/release_password="android"\n')
    if "keystore/debug=" in text[m.end():block_end]:
        log("El preset Android ya tenía keystore configurado (no lo duplico)")
        return {"ok": True, "detail": "keystore ya presente"}
    insert_at = block_end if block_end != -1 else len(text)
    text = text[:insert_at] + options + text[insert_at:]
    preset.write_text(text, encoding="utf-8")
    log(f"Preset Android firmado con {keystore['path']}")
    return {"ok": True, "detail": "keystore añadido al preset"}


def set_gradle_build_flag(project_dir: Path, use_gradle: bool, log=log_print) -> dict:
    preset = project_dir / "export_presets.cfg"
    if not preset.is_file():
        return {"ok": False, "detail": "export_presets.cfg no existe"}
    text = preset.read_text(encoding="utf-8")
    m = re.search(r'\[preset\.\d+\](?!\.options)[^\[]*platform="Android"', text, re.S)
    if not m:
        return {"ok": False, "detail": "No encontré el preset Android"}
    # fin de la sección = el siguiente [preset.N] que NO sea .options
    starts = [mm.start() for mm in re.finditer(r"\[preset\.\d+\](?!\.options)", text)]
    seg_end = min((s for s in starts if s > m.start()), default=len(text))
    seg = text[m.start():seg_end]
    wanted = "true" if use_gradle else "false"
    new_seg, n = re.subn(r"gradle_build/use_gradle_build=\w+",
                         f"gradle_build/use_gradle_build={wanted}", seg)
    if n == 0:
        new_seg, n = re.subn(r"(\[preset\.\d+\.options\]\s*\n)",
                             rf"\1gradle_build/use_gradle_build={wanted}\n", seg, count=1)
    if n == 0:
        return {"ok": False, "detail": "No pude ubicar las opciones del preset Android"}
    text = text[:m.start()] + new_seg + text[seg_end:]
    preset.write_text(text, encoding="utf-8")
    log(f"Preset Android: gradle_build={wanted}")
    return {"ok": True, "detail": f"use_gradle_build={wanted}"}


# ---------------------------------------------------------------- verificación del APK

def verify_apk(apk_path: str, log=log_print) -> dict:
    """Evidencia REAL del APK: estructura, ARM64, firma (apksigner), tamaño.
    Sin apksigner disponible -> firma 'estructura' (honesto, downgrade marcado)."""
    p = Path(apk_path)
    res = {"path": str(p), "size_bytes": p.stat().st_size if p.is_file() else 0,
           "size_mb": round((p.stat().st_size if p.is_file() else 0) / (1024 * 1024), 1),
           "structure_ok": False, "arm64": False, "armv7": False,
           "signature_entries": False, "apksigner_ok": None, "verified_by": None,
           "errors": [], "detail": ""}
    if not p.is_file():
        res["errors"].append("El APK no existe")
        res["detail"] = "Godot no produjo el archivo de salida"
        return res
    if res["size_bytes"] < APK_MIN_SIZE_MB * 1024 * 1024:
        res["errors"].append(f"APK sospechosamente pequeño: {res['size_mb']} MB "
                             f"(< {APK_MIN_SIZE_MB} MB)")
    try:
        with zipfile.ZipFile(p) as zf:
            names = zf.namelist()
            res["structure_ok"] = "AndroidManifest.xml" in names and any(
                n == "classes.dex" or (n.startswith("classes") and n.endswith(".dex"))
                for n in names)
            res["arm64"] = any(n.startswith("lib/arm64-v8a/") and n.endswith(".so") for n in names)
            res["armv7"] = any(n.startswith("lib/armeabi-v7a/") and n.endswith(".so") for n in names)
            res["signature_entries"] = any(
                n.startswith("META-INF/") and (n.endswith((".RSA", ".DSA", ".EC"))
                                               or n.endswith(".SF") or n.endswith("MANIFEST.MF"))
                for n in names)
            if not res["structure_ok"]:
                res["errors"].append("El archivo no parece un APK (falta AndroidManifest.xml o classes.dex)")
            if not res["arm64"]:
                res["errors"].append("SIN binarios lib/arm64-v8a/*.so: no corre en el teléfono ARM64")
    except zipfile.BadZipFile:
        res["errors"].append("El archivo no es un ZIP válido (APK corrupto)")
        res["detail"] = "zip inválido"
        return res

    sig = find_apksigner()
    if sig["ok"]:
        rc, out = run_cmd([sig["path"], "verify", "--print-certs", str(p)], timeout=120)
        if rc == 0:
            res["apksigner_ok"] = True
            res["verified_by"] = "apksigner"
            m = re.search(r"(?:CN|DN)[^\n]*", out)
            res["certs"] = (m.group(0)[:120] if m else "certificado presente")
        else:
            res["apksigner_ok"] = False
            res["errors"].append(f"apksigner verify FALLÓ (rc={rc}): "
                                 + " | ".join(ln.strip() for ln in out.splitlines() if ln.strip())[:300])
    else:
        res["verified_by"] = "estructura"
        res["detail"] = "apksigner no disponible: firma comprobada solo por estructura ZIP"

    if res["errors"]:
        res["detail"] = res["detail"] or f"{len(res['errors'])} problema(s) en el APK"
    else:
        res["detail"] = (f"APK válido: {res['size_mb']} MB, arm64-v8a"
                         + (" + armeabi-v7a" if res["armv7"] else "")
                         + (", firma verificada con apksigner" if res["apksigner_ok"]
                            else ", firma por estructura"))
    return res


# ---------------------------------------------------------------- doctor (estado de la cadena)

def doctor() -> dict:
    """Radiografía de la cadena completa, SIN instalar nada. Rápido y honesto."""
    rep = {"termux": is_termux(), "arch": detect_arch()}
    godot, version = get_godot_bin_and_version()
    rep["godot"] = {"ok": godot is not None, "path": godot,
                    "version": version, "detail": (version["raw"] if version
                                                   else "Godot no disponible (hg godot)")}
    rep["templates"] = templates_status(version)
    rep["java"] = find_java()
    rep["sdk"] = find_sdk()
    rep["apksigner"] = find_apksigner(rep["sdk"])
    rep["aapt2"] = find_aapt2()
    keystore = ensure_keystore(log=lambda *_: None) if rep["java"]["ok"] else {"ok": False}
    rep["keystore"] = keystore

    def mode_ready(mode: str) -> tuple[bool, list[str]]:
        missing = []
        if not rep["godot"]["ok"]:
            missing.append("godot")
        if not rep["java"]["ok"]:
            missing.append("jdk17")
        # "mismatch_name" es auto-reparable: ensure_templates crea el enlace del
        # nombre de build tras VERIFICAR version.txt (no se asume compatibilidad).
        # Cualquier otro estado distinto de ok = plantillas de verdad ausentes.
        if rep["templates"]["status"] not in ("ok", "mismatch_name"):
            missing.append("plantillas")
        if mode == "builtin":
            if not rep["apksigner"]["ok"]:
                missing.append("apksigner")
        else:
            if not rep["sdk"]["ok"]:
                missing.append("android-sdk(build-tools)")
            if not rep["aapt2"]["ok"]:
                missing.append("aapt2 (pkg install aapt)")
            if not rep["templates"].get("gradle_ok"):
                missing.append("android_source.zip")
        return (not missing), missing

    for mode in ("builtin", "gradle"):
        ok, missing = mode_ready(mode)
        rep[f"{mode}_ready"] = ok
        rep[f"{mode}_missing"] = missing
    rep["mode"] = "builtin" if rep["builtin_ready"] else ("gradle" if rep["gradle_ready"] else None)
    rep["ready"] = rep["mode"] is not None
    if rep["ready"]:
        rep["conclusion"] = f"Cadena lista para APK (modo {rep['mode']})"
    else:
        need = sorted(set(rep["builtin_missing"]) | set(rep["gradle_missing"]))
        rep["conclusion"] = "APK pendiente de preparación: falta " + ", ".join(need)
    return rep


def setup_all(log=log_print, download: bool = True) -> dict:
    """Prepara automáticamente todo lo que se puede preparar en Termux:
    plantillas (descarga única), keystore, editor settings. Los componentes
    que requieren paquetes Termux se instalan con pkg si el comando existe."""
    steps = []
    def step(name, fn):
        log(f"[setup] {name}...")
        out = fn()
        steps.append({"step": name, **out})
        log(f"[setup] {name}: {'OK' if out.get('ok') else 'PENDIENTE'} — {out.get('detail', '')[:200]}")
        return out

    godot, version = get_godot_bin_and_version()
    if not version:
        return {"ok": False, "steps": steps,
                "detail": "Sin Godot no hay nada que preparar (instala el motor: hg godot)"}
    step("plantillas", lambda: ensure_templates(version, download=download, log=log))
    step("jdk", find_java)
    step("keystore", ensure_keystore)
    # paquetes Termux necesarios (no-root, repos oficiales)
    if is_termux():
        def pkg_install(pkg: str) -> dict:
            rc, out = run_cmd([termux_prefix() / "bin" / "pkg", "install", "-y", pkg], timeout=600)
            ok = rc == 0
            return {"ok": ok, "detail": f"pkg install {pkg}: rc={rc} "
                    + (" | ".join(out.splitlines()[-2:])[:200])}
        def pkg_then_detect(pkg: str, detect) -> dict:
            res = pkg_install(pkg)
            det = detect()
            det["detail"] = f"{res.get('detail', '')} :: {det.get('detail', '')}"
            return det
        if not find_aapt2()["ok"]:
            step("aapt2", lambda: pkg_then_detect("aapt", find_aapt2))
        if not find_apksigner()["ok"]:
            step("apksigner", lambda: pkg_then_detect("apksigner", find_apksigner))
        if not find_java()["ok"]:
            step("jdk", lambda: pkg_then_detect("openjdk-17", find_java))
    rep = doctor()
    return {"ok": rep["ready"], "mode": rep["mode"], "doctor": rep, "steps": steps,
            "detail": rep["conclusion"]}


# ---------------------------------------------------------------- exportación

_FAILURE_SIGNALS = [
    ("Exec format error", "binario incompatible con Android/Bionic (glibc sobre Termux)"),
    ("cannot execute binary", "binario no ejecutable en este sistema"),
    ("aapt2", "error de AAPT2 (revisar override android.aapt2FromMavenOverride)"),
    ("apksigner", "error de firma (apksigner)"),
    ("zipalign", "zipalign de build-tools no corre en Termux; usa el modo gradle"),
    ("JAVA_HOME", "JDK no encontrado por la cadena de build"),
    ("SDK location not found", "ruta del Android SDK no resuelta"),
    ("Could not find tools.jar", "JDK incompleto"),
    ("keystore", "problema de keystore"),
    ("Failed to install the Android build template", "plantilla gradle no instalada"),
    ("No export template found", "plantillas ausentes para esta versión"),
]


def export_apk(project_dir: str, job_id: str, options: dict | None = None,
               log=log_print) -> dict:
    """Pipeline de exportación completo con estados honestos:
    ok | failed | skipped | needs_setup (+ evidencia en cada caso)."""
    options = options or {}
    state: dict = {"status": "failed", "mode": None, "path": None, "errors": [],
                   "detail": "", "log_hint": []}
    godot, version = get_godot_bin_and_version()
    if not godot or not version:
        state["status"] = "skipped"
        state["detail"] = ("Godot no disponible: el APK no se puede compilar "
                           "(instala el motor: comando 'hg godot')")
        return state

    rep = doctor()
    mode = options.get("apk_mode") or rep["mode"]
    state["mode"] = mode
    if mode not in ("builtin", "gradle"):
        state["status"] = "needs_setup"
        state["missing"] = sorted(set(rep["builtin_missing"]) | set(rep["gradle_missing"]))
        state["detail"] = rep["conclusion"] + ". Ejecuta la preparación (POST /api/v1/apk/setup)."
        return state

    log(f"Exportando APK (modo {mode}) para el motor {version['raw']}...")
    tmpl = ensure_templates(version, download=bool(options.get("apk_download", True)), log=log)
    if not tmpl["ok"]:
        state["status"] = "needs_setup" if tmpl["status"] in ("missing", "needs_setup") else "failed"
        state["detail"] = f"Plantillas: {tmpl['detail']}"
        state["errors"].append(tmpl["detail"])
        return state

    java = find_java()
    if not java["ok"]:
        state["status"] = "needs_setup"
        state["detail"] = f"JDK: {java['detail']}"
        state["errors"].append(java["detail"])
        return state

    keystore = ensure_keystore(log=log)
    prep_es = prepare_editor_settings(version, Path(config.SDK_DIR), java, keystore, log=log)
    prep_ks = patch_preset_keystore(Path(project_dir), keystore, log=log)

    aapt2 = find_aapt2()
    if mode == "gradle":
        gp = prepare_gradle_project(Path(project_dir), version,
                                    aapt2.get("path") if aapt2["ok"] else None, log=log)
        if not gp["ok"]:
            state["status"] = "needs_setup"
            state["detail"] = f"Android Build Template: {gp['detail']}"
            state["errors"].append(gp["detail"])
            return state
        set_gradle_build_flag(Path(project_dir), True, log=log)
    else:
        set_gradle_build_flag(Path(project_dir), False, log=log)
        if not rep["apksigner"]["ok"]:
            state["status"] = "needs_setup"
            state["detail"] = f"apksigner: {rep['apksigner']['detail']}"
            state["errors"].append(rep["apksigner"]["detail"])
            return state

    out_apk = Path(config.ARTIFACTS_DIR) / f"{job_id}.apk"
    out_apk.parent.mkdir(parents=True, exist_ok=True)
    if out_apk.exists():
        out_apk.unlink()

    env = {**os.environ}
    env["JAVA_HOME"] = java["java_home"]
    env["PATH"] = f"{java['java_home']}/bin:" + env.get("PATH", "")
    env["ANDROID_HOME"] = str(config.SDK_DIR)
    env["GODOT_ANDROID_SDK_PATH"] = str(config.SDK_DIR)
    env["GRADLE_USER_HOME"] = str(config.GRADLE_USER_HOME)
    cmd = [godot, "--headless", "--path", str(project_dir),
           "--export-debug", "Android", str(out_apk)]
    log(f"Ejecutando: {' '.join(cmd[:2])} ... --export-debug Android ({config.APK_EXPORT_TIMEOUT_S}s máx)")
    try:
        proc = subprocess.run([str(c) for c in cmd], capture_output=True, text=True,
                              timeout=config.APK_EXPORT_TIMEOUT_S, env=env)
        rc, out = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
    except subprocess.TimeoutExpired:
        state["status"] = "failed"
        state["detail"] = f"Timeout de exportación (>{config.APK_EXPORT_TIMEOUT_S}s)"
        state["errors"].append("Timeout: la compilación no terminó")
        return state
    except OSError as exc:
        state["status"] = "failed"
        state["detail"] = f"El motor no pudo ejecutarse: {exc}"
        state["errors"].append(str(exc))
        return state

    state["evidence"] = {"exit_code": rc, "editor_settings": prep_es, "keystore": prep_ks}
    for line in out.splitlines():
        low = line.lower()
        if any(k in low for k in ("error", "failed", "exception", "warning", "successful",
                                  "saving", "exporting")):
            state["log_hint"].append(line.strip()[:200])
    state["log_hint"] = state["log_hint"][-12:]

    if rc != 0:
        state["status"] = "failed"
        reasons = [f"Godot export terminó con código {rc}"]
        for needle, human in _FAILURE_SIGNALS:
            if needle.lower() in out.lower():
                reasons.append(f"Señal detectada: {human}")
        what_wrong = _gradle_what_went_wrong(out)
        if what_wrong:
            reasons.append("Gradle: " + what_wrong)
        state["detail"] = " | ".join(reasons[:4])
        state["errors"] = reasons[:8]
        state["output_tail"] = [ln[:200] for ln in out.splitlines()[-15:] if ln.strip()]
        return state

    verdict = verify_apk(str(out_apk), log=log)
    state.update(verdict)
    state["status"] = "ok" if not verdict["errors"] else "failed"
    if state["status"] == "failed":
        state["detail"] = "El APK se produjo pero NO pasa la verificación: " + verdict["detail"]
    else:
        log(f"APK listo: {out_apk} ({verdict['size_mb']} MB, arm64={verdict['arm64']}, "
            f"firma={verdict['verified_by']})")
    return state


def _gradle_what_went_wrong(out: str) -> str | None:
    idx = out.find("What went wrong")
    if idx == -1:
        return None
    chunk = out[idx:idx + 600]
    lines = [ln.strip() for ln in chunk.splitlines() if ln.strip()][1:5]
    return " ".join(lines)[:300]
