"""Configuración central. Todo controlable por variables de entorno (amigable con Termux)."""

import os
import pathlib

VERSION = "0.6.1"
APP_NAME = "HiperGames Backend"

DATA_DIR = pathlib.Path(os.environ.get("HIPERGAMES_DATA_DIR", pathlib.Path.home() / ".hipergames"))
JOBS_DIR = DATA_DIR / "jobs"          # journals persistentes por job
PROJECTS_DIR = DATA_DIR / "projects"  # proyectos Godot generados (sin comprimir)
ARTIFACTS_DIR = DATA_DIR / "artifacts"  # zips finales / APKs / builds web
EXPORTS_DIR = DATA_DIR / "exports"    # exports HTML5/APK de Godot

TOKEN_FILE = DATA_DIR / "server_token"
PROVIDERS_FILE = DATA_DIR / "providers.json"  # credenciales de proveedores IA (0600)

HOST = os.environ.get("HIPERGAMES_HOST", "127.0.0.1")  # NUNCA exponer a la red local
PORT = int(os.environ.get("HIPERGAMES_PORT", "8765"))

# Binario de Godot (opcional): si existe, se ejecuta verificación real.
GODOT_BIN = os.environ.get("HIPERGAMES_GODOT_BIN") or None

# LLM OpenAI-compatible vía variables de entorno (compatibilidad 0.1.x).
# Desde la 0.3 el método recomendado es el administrador de proveedores
# (providers.py + /api/v1/providers), que guarda la configuración de forma
# persistente; estas variables solo aplican si no hay proveedor activo guardado.
LLM_BASE_URL = os.environ.get("HIPERGAMES_LLM_BASE_URL") or None   # ej: https://api.openai.com/v1
LLM_API_KEY = os.environ.get("HIPERGAMES_LLM_API_KEY") or None
LLM_MODEL = os.environ.get("HIPERGAMES_LLM_MODEL", "gpt-4o-mini")
# La planificación por LLM puede tardar en proveedores razonables: 90 s por defecto.
LLM_TIMEOUT_S = int(os.environ.get("HIPERGAMES_LLM_TIMEOUT", "90"))

# ---------------------------------------------------------------- exportación APK (0.3.4)
# Cadena completa en Termux: Godot + plantillas + JDK + SDK/Build-Tools +
# apksigner + AAPT2 (override). Todo localizable por variables de entorno
# para hacer las pruebas deterministas en cualquier máquina.
# El motor Godot busca las plantillas en $XDG_DATA_HOME/godot/export_templates
# (o ~/.local/share/godot/...): el backend usa EXACTAMENTE la misma ruta por
# defecto para no mirar en un sitio distinto al del motor.
_XDG_DATA_HOME = pathlib.Path(os.environ.get("XDG_DATA_HOME")
                              or (pathlib.Path.home() / ".local/share"))
TEMPLATES_DIR = pathlib.Path(os.environ.get("HIPERGAMES_TEMPLATES_DIR")
                             or _XDG_DATA_HOME / "godot" / "export_templates")
SDK_DIR = pathlib.Path(os.environ.get("HIPERGAMES_SDK_DIR")
                       or pathlib.Path.home() / "android-sdk")
JAVA_HOME = os.environ.get("HIPERGAMES_JAVA_HOME") or os.environ.get("JAVA_HOME") or None
GRADLE_USER_HOME = pathlib.Path(os.environ.get("HIPERGAMES_GRADLE_USER_HOME")
                                or pathlib.Path.home() / ".gradle")
CACHE_DIR = DATA_DIR / "cache"         # descargas temporales (plantillas .tpz, etc.)
KEYSTORE_DIR = DATA_DIR / "keystore"
APK_EXPORT_TIMEOUT_S = int(os.environ.get("HIPERGAMES_APK_TIMEOUT", "2400"))
# ¿Intentar exportar APK automáticamente en cada job? (activo por defecto;
# si la cadena no está lista, el job lo reporta como needs_setup, nunca finge).
APK_DEFAULT = os.environ.get("HIPERGAMES_APK", "1").lower() not in ("0", "false", "no")

def ensure_dirs() -> None:
    for d in (DATA_DIR, JOBS_DIR, PROJECTS_DIR, ARTIFACTS_DIR, EXPORTS_DIR,
              CACHE_DIR, KEYSTORE_DIR):
        d.mkdir(parents=True, exist_ok=True)
