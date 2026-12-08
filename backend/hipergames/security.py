"""Token de autenticación local.

El loopback es del dispositivo entero: cualquier app con permiso INTERNET puede
golpear el puerto. Por eso el servidor exige un token generado la primera vez
que arranca y guardado en disco (~/.hipergames/server_token). La app Android
lo copia una única vez durante el onboarding.
"""

import fastapi
import fastapi.security
import secrets

from . import config

_api_key_header = fastapi.security.APIKeyHeader(name="X-API-Token", auto_error=False)


def get_or_create_token() -> str:
    """Devuelve el token persistente; lo crea si no existe."""
    if config.TOKEN_FILE.exists():
        token = config.TOKEN_FILE.read_text().strip()
        if token:
            return token
    token = secrets.token_hex(24)
    config.ensure_dirs()
    config.TOKEN_FILE.write_text(token)
    # Permisos restrictivos: solo el dueño puede leerlo.
    try:
        config.TOKEN_FILE.chmod(0o600)
    except OSError:
        pass
    return token


async def require_token(x_api_token: str = fastapi.Depends(_api_key_header)) -> str:
    expected = get_or_create_token()
    if not x_api_token or not secrets.compare_digest(x_api_token, expected):
        raise fastapi.HTTPException(status_code=401, detail="Token inválido o ausente")
    return x_api_token
