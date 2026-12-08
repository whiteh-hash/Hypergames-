#!/data/data/com.termux/files/usr/bin/bash
# ============================================================================
# hipergames_service.sh — control del backend HiperGames como servicio en
# segundo plano dentro de Termux. Compatible con la invocación que hace la
# app Android vía RUN_COMMAND (sin terminal, sin stdin, sin preguntas):
#
#   bash hipergames_service.sh start
#
# La app HiperGames v0.2.2+ lanza exactamente esa línea tras extraer el
# bundle. También puedes usarlo a mano (o con el atajo `hg` que crea el
# instalador):
#
#   hg start | stop | restart | status | health | logs | token | provider | boot | help
#
#   hg logs            -> últimas líneas del log del servidor
#   hg logs 200        -> 200 líneas
#   hg provider list   -> catálogo de proveedores IA
#   hg provider set mistral sk-XXXX [modelo] [base_url]  -> configura 1 vez
#   hg provider verify -> prueba las credenciales guardadas
#   hg godot           -> estado del motor Godot (verificación real de proyectos)
#   hg boot            -> registra el autostart con Termux:Boot
# ============================================================================

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
HOME_HG="$HOME/hipergames"
DATA_DIR="$HOME/.hipergames"
LOG_FILE="$DATA_DIR/server.log"
PID_FILE="$DATA_DIR/server.pid"
TOKEN_FILE="$DATA_DIR/server_token"
TOKEN_COPY="/sdcard/Download/HiperGames/server_token.txt"
STAMP_FILE="$HOME_HG/.stamp"
PORT="${HIPERGAMES_PORT:-8765}"

mkdir -p "$DATA_DIR" "$HOME_HG" 2>/dev/null || true

BASE_DIR="$SCRIPT_DIR"

# ---------------------------------------------------------------- utilidades

say() { echo "[hg] $*"; }

alive() {
    [ -f "$PID_FILE" ] || return 1
    kill -0 "$(cat "$PID_FILE" 2>/dev/null)" 2>/dev/null
}

port_open() {
    [ -n "${PYTHON_BIN:-}" ] || PYTHON_BIN="$(command -v python || echo python)"
    "$PYTHON_BIN" - "$PORT" <<'PY' >/dev/null 2>&1
import socket, sys
s = socket.socket(); s.settimeout(0.5)
sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PY
}

# Auto-reparación: si el script se ejecuta desde una carpeta sin código
# (p. ej. tras un borrado parcial), extrae el bundle .tgz más reciente que
# encuentre en las ubicaciones habituales. Elimina la reparación manual.
TGZ_CANDIDATES="
/sdcard/Download/HiperGames/HiperGames_backend.tgz
/sdcard/Download/HiperGames/backend.tgz
/sdcard/Download/HiperGames_backend.tgz
/sdcard/Download/backend.tgz
$HOME/storage/downloads/HiperGames_backend.tgz
$HOME/storage/downloads/backend.tgz
$HOME_HG/HiperGames_backend.tgz
$HOME_HG/backend.tgz
"

resolve_base() {
    if [ -f "$SCRIPT_DIR/hipergames/main.py" ]; then
        BASE_DIR="$SCRIPT_DIR"
        return 0
    fi
    NEWEST=""
    NEWEST_TS=0
    for tgz in $TGZ_CANDIDATES; do
        [ -f "$tgz" ] || continue
        ts="$(stat -c %Y "$tgz" 2>/dev/null || echo 0)"
        if [ "$ts" -ge "$NEWEST_TS" ]; then NEWEST="$tgz"; NEWEST_TS="$ts"; fi
    done
    if [ -n "$NEWEST" ]; then
        say "Código incompleto en $SCRIPT_DIR: restaurando desde $NEWEST ..."
        tar -xzf "$NEWEST" -C "$HOME_HG" && touch "$STAMP_FILE" 2>/dev/null || true
    fi
    if [ -f "$HOME_HG/backend/hipergames/main.py" ]; then
        BASE_DIR="$HOME_HG/backend"
        return 0
    fi
    echo "[hg] ERROR: no se encuentra el código del backend (hipergames/main.py)." >&2
    echo "[hg] Coloca el bundle en /sdcard/Download/HiperGames/HiperGames_backend.tgz y reintenta." >&2
    exit 1
}

install_deps() {
    # Delegamos en install_termux.sh --deps-only --quiet (fuente única de verdad):
    # paquetes pkg + wheels Android de pydantic-core + Pillow nativo, sin compilar.
    if [ -f "$DATA_DIR/.deps_ok" ] && "$BASE_DIR/install_termux.sh" --deps-only --quiet >/dev/null 2>&1; then
        return 0
    fi
    say "Preparando dependencias (solo la primera vez; 2-5 min, sin compilar Rust)..."
    if bash "$BASE_DIR/install_termux.sh" --deps-only; then
        touch "$DATA_DIR/.deps_ok"
        say "Dependencias listas."
    else
        say "ERROR: la instalación de dependencias falló. Revisa el mensaje anterior."
        exit 1
    fi
}

copy_token_for_app() {
    # La app empareja el token leyendo esta copia (SAF) o con 'hg token'.
    [ -f "$TOKEN_FILE" ] || return 0
    if mkdir -p "$(dirname "$TOKEN_COPY")" 2>/dev/null; then
        cp "$TOKEN_FILE" "$TOKEN_COPY" 2>/dev/null || true
    fi
}

# ---------------------------------------------------------------- comandos

start() {
    resolve_base
    if alive; then
        say "El backend ya está corriendo (pid $(cat "$PID_FILE"))."
        return 0
    fi
    if port_open; then
        # PID perdido (Termux reiniciado) pero el servidor sigue vivo: lo adoptamos.
        say "El puerto $PORT ya responde (pid anterior perdido). No se arranca otro."
        return 0
    fi
    command -v termux-wake-lock >/dev/null 2>&1 && termux-wake-lock >/dev/null 2>&1
    install_deps
    say "Arrancando backend en 127.0.0.1:$PORT ..."
    ( cd "$BASE_DIR" && nohup python -m uvicorn hipergames.main:app \
        --host 127.0.0.1 --port "$PORT" >> "$LOG_FILE" 2>&1 &
      echo $! > "$PID_FILE" )
    # Esperar a que el puerto responda (máx 30 s).
    i=0
    while [ $i -lt 30 ]; do
        if port_open; then break; fi
        sleep 1; i=$((i+1))
    done
    if alive && port_open; then
        say "Backend activo (pid $(cat "$PID_FILE"), puerto $PORT)."
        say "Log: $LOG_FILE"
    else
        say "ERROR: el backend no arrancó. Últimas líneas del log:"
        tail -n 15 "$LOG_FILE" 2>/dev/null || true
        exit 1
    fi
    copy_token_for_app
}

stop() {
    if alive; then
        PID="$(cat "$PID_FILE")"
        kill "$PID" 2>/dev/null || true
        n=0
        while kill -0 "$PID" 2>/dev/null && [ $n -lt 5 ]; do sleep 1; n=$((n+1)); done
        rm -f "$PID_FILE"
        say "Backend detenido."
    else
        rm -f "$PID_FILE"
        say "El backend no estaba corriendo."
    fi
    command -v termux-wake-unlock >/dev/null 2>&1 && termux-wake-unlock >/dev/null 2>&1
}

health_cmd() {
    [ -n "${PYTHON_BIN:-}" ] || PYTHON_BIN="$(command -v python || echo python)"
    "$PYTHON_BIN" - "$PORT" <<'PY'
import json, sys, urllib.request
try:
    r = urllib.request.urlopen(f"http://127.0.0.1:{sys.argv[1]}/api/v1/health", timeout=4)
    print(json.dumps(json.loads(r.read()), ensure_ascii=False, indent=2))
except Exception as e:
    print(f"[hg] Health falló: {e}")
    raise SystemExit(1)
PY
}

status() {
    if alive; then
        say "Estado: corriendo (pid $(cat "$PID_FILE"), puerto $PORT)."
        health_cmd || true
        return 0
    fi
    if port_open; then
        say "Estado: corriendo (pid anterior perdido, puerto $PORT responde)."
        health_cmd || true
        return 0
    fi
    say "Estado: detenido."
    return 1
}

logs_cmd() {
    N="${2:-80}"
    say "Últimas $N líneas de $LOG_FILE:"
    tail -n "$N" "$LOG_FILE" 2>/dev/null || say "(log vacío o inexistente)"
}

token_cmd() {
    if [ -f "$TOKEN_FILE" ]; then
        say "Token (se genera una vez; la app lo usa para emparejar):"
        cat "$TOKEN_FILE"
        echo ""
        copy_token_for_app && say "Copia disponible en $TOKEN_COPY"
    else
        say "Aún no hay token: se genera al arrancar el backend (hg start)."
    fi
}

provider_cmd() {
    resolve_base
    ( cd "$BASE_DIR" && PYTHONPATH="$BASE_DIR" python -m hipergames.providers "${@:-list}" )
}

boot_cmd() {
    BOOT_DIR="$HOME/.termux/boot"
    if [ ! -d "$PREFIX" ] || [ ! -d "$HOME" ]; then
        say "Autostart solo disponible en Termux (requiere la app Termux:Boot)."
        return 1
    fi
    mkdir -p "$BOOT_DIR" 2>/dev/null || true
    cat > "$BOOT_DIR/hipergames_backend.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/bash
# Autostart del backend HiperGames (requiere la app Termux:Boot instalada).
termux-wake-lock >/dev/null 2>&1
bash "$BASE_DIR/hipergames_service.sh" start >/dev/null 2>&1 &
EOF
    chmod +x "$BOOT_DIR/hipergames_backend.sh" 2>/dev/null || true
    say "Autostart registrado en $BOOT_DIR/hipergames_backend.sh"
    say "(Instala la app Termux:Boot para que se ejecute al encender el teléfono.)"
}

godot_cmd() {
    # Estado del motor Godot + instrucciones honestas. NO descarga nada por
    # su cuenta: solo informa y prepara la carpeta de destino.
    resolve_base
    mkdir -p "$DATA_DIR/bin" 2>/dev/null || true
    export BASE_DIR
    [ -n "${PYTHON_BIN:-}" ] || PYTHON_BIN="$(command -v python || echo python)"
    say "Estado del motor Godot (verificación real de proyectos):"
    "$PYTHON_BIN" - "$DATA_DIR" <<'PY'
import os, sys
sys.path.insert(0, os.environ["BASE_DIR"])
data_dir = sys.argv[1]
os.environ.setdefault("HIPERGAMES_DATA_DIR", data_dir)
try:
    from hipergames import verify
except Exception as exc:
    print(f"[hg] No se pudo importar el backend: {exc}")
    raise SystemExit(1)
path = verify.find_godot()
print("  godot_available:", path is not None)
print("  ruta:", path or "(ninguna)")
print("  buscado en:", "$HIPERGAMES_GODOT_BIN, PATH (godot/godot4), ~/.hipergames/bin/godot")
if not path:
    print("""
  RESULTADO HONESTO: sin Godot, los juegos se generan pero quedan
  SIN VERIFICAR (nadie los ha ejecutado). El backend NUNCA simula
  una compilación exitosa.

  Para instalar el motor (Godot 4 headless ARM64 para Termux):
   1. Consigue el binario headless aarch64 compatible con Termux/bionic.
   2. Cópialo y dale permisos:
        cp <ruta-descarga> ~/.hipergames/bin/godot
        chmod +x ~/.hipergames/bin/godot
   3. Comprueba que corre:  ~/.hipergames/bin/godot --version
   4. Reinicia el backend:  hg restart
   5. Comprueba:            hg health   (godot_available: true)

  A partir de entonces cada juego generado se valida de verdad con
  'godot --headless --import' + smoke test de 60 frames.
""")
PY
}

selfupdate() {
    NEWEST=""
    NEWEST_TS=0
    for tgz in $TGZ_CANDIDATES; do
        [ -f "$tgz" ] || continue
        ts="$(stat -c %Y "$tgz" 2>/dev/null || echo 0)"
        if [ "$ts" -ge "$NEWEST_TS" ]; then NEWEST="$tgz"; NEWEST_TS="$ts"; fi
    done
    [ -n "$NEWEST" ] || { say "No hay ningún bundle .tgz para actualizar."; return 1; }
    STAMP_TS="$(stat -c %Y "$STAMP_FILE" 2>/dev/null || echo 0)"
    if [ "$NEWEST_TS" -le "$STAMP_TS" ]; then
        say "Sin actualizaciones: $NEWEST no es más reciente que la última instalación."
        return 0
    fi
    say "Actualizando backend desde $NEWEST ..."
    stop || true
    tar -xzf "$NEWEST" -C "$HOME_HG" && touch "$STAMP_FILE" || { say "ERROR extrayendo el bundle."; return 1; }
    rm -f "$DATA_DIR/.deps_ok"
    say "Bundle aplicado. Arrancando..."
    start
}

apk_cmd() {
    # Radiografía de la cadena de compilación APK (0.3.4): Godot + plantillas
    # + JDK + SDK + apksigner + AAPT2. NO instala nada: diagnostica y orienta.
    resolve_base
    export BASE_DIR
    [ -n "${PYTHON_BIN:-}" ] || PYTHON_BIN="$(command -v python || echo python)"
    say "Cadena de compilación APK (radiografía, sin instalar nada):"
    "$PYTHON_BIN" - "$DATA_DIR" <<'PY'
import os, sys, json
sys.path.insert(0, os.environ["BASE_DIR"])
os.environ.setdefault("HIPERGAMES_DATA_DIR", sys.argv[1])
try:
    from hipergames import exporter
except Exception as exc:
    print(f"[hg] No se pudo importar el backend: {exc}")
    raise SystemExit(1)
d = exporter.doctor()
print(f"  termux={d['termux']} arch={d['arch']}")
print("  motor:", (d['godot']['version'] or {}).get('raw') or d['godot']['detail'])
print("  plantillas:", d['templates'].get('status'), "-", (d['templates'].get('detail') or '')[:110])
print("  plantillas (esperado en disco):", d['templates'].get('expected_dir', '-'))
print("  jdk:", d['java']['detail'][:110])
print("  sdk:", d['sdk']['detail'][:110])
print("  apksigner:", d['apksigner']['detail'][:110])
print("  aapt2:", d['aapt2']['detail'][:110])
print("  modo APK:", d['mode'] or "(ninguno)", "| builtin_missing:", d['builtin_missing'],
      "| gradle_missing:", d['gradle_missing'])
print("  CONCLUSIÓN:", d['conclusion'])
if not d["ready"]:
    print("""
  RESULTADO HONESTO: la cadena no está lista todavía, así que NO se produce
  APK (y se dice claro en cada job: apk.status=needs_setup).

  Preparación automática (una sola vez; descarga única de plantillas):
    curl -s -X POST http://127.0.0.1:8765/api/v1/apk/setup \\
      -H "X-API-Token: $(cat ~/.hipergames/server_token)"
    (progreso: GET /api/v1/apk/setup/<setup_id>)

  O si prefieres los paquetes a mano (Termux, sin root):
    pkg install openjdk-17 aapt apksigner
  """)
else:
    print("\n  Los próximos juegos se compilan en APK automáticamente al generar.")
PY
}

help_cmd() {
    sed -n '2,30p' "$0" | sed 's/^# \{0,1\}//'
}

case "${1:-start}" in
    start)      start ;;
    stop)       stop ;;
    restart)    stop; sleep 1; start ;;
    status)     status ;;
    health)     health_cmd ;;
    logs)       logs_cmd "$@" ;;
    token)      token_cmd ;;
    provider)   shift 2>/dev/null || true; provider_cmd "${@:-list}" ;;
    godot)      godot_cmd ;;
    apk)        apk_cmd ;;
    boot)       boot_cmd ;;
    selfupdate) selfupdate ;;
    deps)       resolve_base; bash "$BASE_DIR/install_termux.sh" ;;
    help|--help|-h) help_cmd ;;
    *)          say "Comando desconocido: $1"; help_cmd; exit 2 ;;
esac
