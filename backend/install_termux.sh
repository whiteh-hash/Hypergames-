#!/usr/bin/env bash
# ============================================================================
# HiperGames Backend - Instalador AUTOMATICO para Termux (Android).
#
# Objetivo: CERO pasos manuales. El usuario (o la app Android via RUN_COMMAND)
# ejecuta este script una vez y el backend queda instalado, configurado y
# corriendo. Tambien funciona en Linux/macOS de escritorio (modo desarrollo).
#
#   bash install_termux.sh                 # instalacion completa + arranque
#   bash install_termux.sh --deps-only     # solo dependencias (lo usa el servicio)
#   bash install_termux.sh --no-start      # instala pero no arranca
#   bash install_termux.sh --quiet         # menos salida (uso automatico)
#   bash install_termux.sh --help
#
# El problema que resuelve: en Termux, `pip install pydantic` intenta
# COMPILAR pydantic-core con Rust/maturin y falla con
#   ERROR: Failed to build 'pydantic-core'
#   Target triple not supported by rustup: aarch64-unknown-linux-android
# Solucion (validada en dispositivo Android 15 / ARM64 / Python 3.14 el
# 07/12/2026): instalar primero el wheel precompilado de pydantic-core del
# indice comunitario para Android y DESPUES pydantic, sin compilar nada.
# ============================================================================

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
CORE_INDEX="https://eutalix.github.io/android-pydantic-core/"

HG_QUIET="${HG_QUIET:-0}"
DEPS_ONLY=0
NO_START=0
for arg in "$@"; do
    case "$arg" in
        --deps-only) DEPS_ONLY=1 ;;
        --no-start)  NO_START=1 ;;
        --quiet|-q)  HG_QUIET=1 ;;
        -h|--help)   sed -n '2,22p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    esac
done

say()  { [ "$HG_QUIET" = "1" ] || echo "$@"; }
warn() { echo "[hg-instalador] AVISO: $*" >&2; }
die()  { echo "[hg-instalador] ERROR: $*" >&2; exit 1; }

# ---------------------------------------------------------------- entorno

IS_TERMUX=0
if [ -n "${TERMUX_VERSION:-}" ] || [ "${PREFIX:-}" = "/data/data/com.termux/files/usr" ]; then
    IS_TERMUX=1
fi

have()  { command -v "$1" >/dev/null 2>&1; }
py_ok() { python "$@" >/dev/null 2>&1; }

PY_IMPORT_CHECK='import json, platform, sys
deps = ["pydantic_core", "pydantic", "fastapi", "uvicorn", "websockets", "requests", "httpx", "PIL"]
mods, vers = [], {}
for m in deps:
    try:
        mod = __import__(m); mods.append(m)
        if m == "pydantic_core": vers[m] = getattr(mod, "__version__", "?")
        if m == "pydantic": vers[m] = getattr(mod, "VERSION", getattr(mod, "__version__", "?"))
    except Exception: pass
print(json.dumps({
    "ok": all(m in mods for m in deps[:7]),
    "present": mods,
    "python": "%d.%d.%d" % sys.version_info[:3],
    "arch": platform.machine() or "?",
    "versions": vers,
}))'

deps_status() { python -c "$PY_IMPORT_CHECK"; }

# ---------------------------------------------------------------- [1] python base

ensure_python() {
    if have python && have pip; then say "[1/6] Python presente: $(python -V 2>&1)"; return 0; fi
    if [ "$IS_TERMUX" = "1" ]; then
        say "[1/6] Instalando Python (pkg install python)..."
        pkg update -y >/dev/null 2>&1 || true
        pkg install -y python || die "pkg install python fallo. Abre Termux y ejecuta: pkg install python"
    else
        die "No hay python/pip en el PATH. Instalalos primero (ej: apt install python3-pip)."
    fi
    have python || die "python sigue sin estar disponible tras pkg install."
}

# ---------------------------------------------------------------- [2] pydantic-core

core_ok() { py_ok -c "import pydantic_core"; }

ensure_pydantic_core() {
    if core_ok; then
        say "[2/6] pydantic-core ya instalado ($(python -c 'import pydantic_core; print(getattr(pydantic_core, "__version__", "?"))' 2>/dev/null))."
        return 0
    fi
    say "[2/6] Instalando pydantic-core (wheel precompilado para Android, sin compilar Rust)..."

    # Intento A: combinacion confirmada en dispositivo (informe 07/12/2026).
    if pip install --no-cache-dir "pydantic-core==2.50.0" --extra-index-url "$CORE_INDEX" \
        >/dev/null 2>&1 && core_ok; then
        say "      pydantic-core==2.50.0 instalado desde el indice comunitario."
        return 0
    fi

    # Intento B: cualquier version disponible SOLO en el indice comunitario
    # (evita que pip escoja un sdist de PyPI imposible de compilar en Android).
    if pip install --no-cache-dir --upgrade "pydantic-core" --index-url "$CORE_INDEX" \
        >/dev/null 2>&1 && core_ok; then
        say "      pydantic-core (ultima del indice comunitario) instalado."
        return 0
    fi

    # Intento C: PyPI estandar, SOLO en escritorio (en Termux compilaria con
    # Rust y fallaria tras varios minutos: exactamente el bug del informe).
    if [ "$IS_TERMUX" != "1" ] && pip install --no-cache-dir "pydantic-core" \
        >/dev/null 2>&1 && core_ok; then
        say "      pydantic-core instalado desde PyPI."
        return 0
    fi

    if [ "$IS_TERMUX" = "1" ]; then
        die "No se pudo instalar pydantic-core para Android.
   Causas tipicas:
   - Sin conexion a internet (o GitHub Pages bloqueado por el operador).
   - El indice comunitario $CORE_INDEX no tiene wheel para tu Python
     ($(python -V 2>&1)). Comprueba con:
       pip install 'pydantic-core' --index-url $CORE_INDEX
   - pip demasiado viejo: ejecuta 'pkg upgrade python-pip' y reintenta.
   (No hace falta instalar Rust ni Debian: con el wheel del indice basta.)"
    fi
    die "No se pudo instalar pydantic-core. Revisa la conexion y la salida de pip."
}

# ---------------------------------------------------------------- [3] pydantic

ensure_pydantic() {
    if py_ok -c "import pydantic"; then
        say "[3/6] pydantic ya instalado ($(python -c 'import pydantic; print(pydantic.VERSION)' 2>/dev/null))."
        return 0
    fi
    say "[3/6] Instalando pydantic==2.14.0 (emparejado con pydantic-core 2.50.0)..."
    if ! pip install --no-cache-dir "pydantic==2.14.0" >/dev/null 2>&1; then
        warn "pydantic==2.14.0 no disponible; probando version compatible generica..."
        pip install --no-cache-dir "pydantic>=2.6" >/dev/null 2>&1 || die "pip install pydantic fallo."
    fi
    py_ok -c "import pydantic" || die "pydantic no se importa (revisa la salida de pip)."
    python -c "import pydantic, pydantic_core; print('      Verificado: Pydantic', pydantic.VERSION, '/ Core', pydantic_core.__version__)"
}

# ---------------------------------------------------------------- [4] resto de dependencias

ensure_python_deps() {
    say "[4/6] Instalando FastAPI, uvicorn, websockets, requests y httpx..."
    pip install --no-cache-dir --upgrade fastapi "uvicorn>=0.29" "websockets>=12.0" "requests>=2.31" "httpx>=0.27" \
        >/dev/null 2>&1 || die "pip install (fastapi/uvicorn/websockets/requests) fallo. Revisa la conexion."
}

# ---------------------------------------------------------------- [5] pillow

ensure_pillow() {
    if py_ok -c "import PIL"; then
        say "[5/6] Pillow presente."
        return 0
    fi
    if [ "$IS_TERMUX" = "1" ]; then
        say "[5/6] Instalando Pillow nativo de Termux (sin compilar)..."
        pkg install -y python-pillow >/dev/null 2>&1 || true
        py_ok -c "import PIL" && { say "      Pillow instalado (pkg python-pillow)."; return 0; }
        warn "python-pillow de pkg fallo; probando via pip..."
    fi
    pip install --no-cache-dir "pillow>=10.0" >/dev/null 2>&1 || true
    py_ok -c "import PIL" || die "Pillow no disponible. En Termux ejecuta: pkg install python-pillow"
    say "      Pillow instalado via pip."
}

# ---------------------------------------------------------------- [6] hooks automaticos

install_hooks() {
    # Autostart tras el arranque del dispositivo si esta instalado Termux:Boot.
    BOOT_DIR="$HOME/.termux/boot"
    if [ "$IS_TERMUX" = "1" ]; then
        mkdir -p "$BOOT_DIR" 2>/dev/null || true
        cat > "$BOOT_DIR/hipergames_backend.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
# Autostart del backend HiperGames (requiere la app Termux:Boot instalada).
termux-wake-lock >/dev/null 2>&1
bash "$SCRIPT_DIR/hipergames_service.sh" start >/dev/null 2>&1 &
EOF
        chmod +x "$BOOT_DIR/hipergames_backend.sh" 2>/dev/null || true
        say "      Autostart registrado en ~/.termux/boot/ (activo si instalas Termux:Boot)."

        # Atajo 'hg' en el PATH: hg start | stop | status | logs | provider ...
        if [ -n "${PREFIX:-}" ] && [ -d "$PREFIX/bin" ]; then
            cat > "$PREFIX/bin/hg" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
exec bash "$SCRIPT_DIR/hipergames_service.sh" "\$@"
EOF
            chmod +x "$PREFIX/bin/hg" 2>/dev/null || true
            say "      Atajo creado: ejecuta 'hg' en Termux (hg status, hg logs, hg provider list...)."
        fi
    fi
}

maybe_storage() {
    # Solo en modo interactivo: el dialogo de permisos necesita un toque en pantalla.
    [ "$IS_TERMUX" = "1" ] || return 0
    [ -d "$HOME/storage" ] && return 0
    if [ -t 0 ]; then
        say ""
        say "Para acceso a Descargas (emparejamiento con la app) acepta el dialogo:"
        termux-setup-storage 2>/dev/null || true
    fi
}

# ---------------------------------------------------------------- main

ensure_python

if py_ok -c "import pydantic_core, pydantic, fastapi, uvicorn, websockets, requests, httpx, PIL"; then
    say "Dependencias ya presentes: nada que hacer."
else
    ensure_pydantic_core
    ensure_pydantic
    ensure_python_deps
    ensure_pillow
fi

STATUS_JSON="$(deps_status || echo '{}')"
say "      $STATUS_JSON"

if [ "$DEPS_ONLY" = "1" ]; then
    [ "$HG_QUIET" = "1" ] || say "[hg-instalador] Dependencias listas (--deps-only)."
    exit 0
fi

install_hooks
maybe_storage

if [ "$NO_START" = "1" ]; then
    say ""
    say "Instalacion completa. Arranca el backend con:"
    say "  bash \"$SCRIPT_DIR/hipergames_service.sh\" start"
    exit 0
fi

say ""
say "Instalacion completa. Arrancando backend..."
bash "$SCRIPT_DIR/hipergames_service.sh" start
bash "$SCRIPT_DIR/hipergames_service.sh" status || true
