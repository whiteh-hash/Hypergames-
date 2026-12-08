"""Administrador de proveedores de IA (el nuevo requisito funcional v0.3).

El usuario configura UNA VEZ su proveedor + API Key; la conexión queda
guardada de forma persistente en el dispositivo (~/.hipergames/providers.json,
permisos 0600) y sobrevive a cierres de Termux y reinicios del teléfono.
Cualquier proveedor OpenAI-compatible funciona con el mismo cliente.

Diseño:
  - Catálogo declarativo de proveedores conocidos (Mistral, OpenAI, Z.ai/GLM,
    DeepSeek) + modo "custom" con base_url libre para servidores personales
    u otros proveedores compatibles.
  - La compatibilidad NO depende del nombre: siempre gana el par
    (base_url, modelo). El nombre solo aporta valores por defecto.
  - La API Key nunca se escribe en logs ni se devuelve completa por la API
    (solo máscara tipo "sk-••••abcd"). La función redact() limpia cualquier
    secreto que pudiera colarse en un mensaje de error.
  - Si algo falla (clave inválida, red caída), la configuración guardada se
    conserva SIEMPRE: verificar no borra nada.

Sin proveedor configurado NO se genera ningún juego (política anti-templates:
el diseño es siempre autoría de la IA; no existe planner determinista de
reserva y nunca existirá de nuevo).
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
from typing import Any

import pydantic
import requests

from . import config

# ---------------------------------------------------------------- catálogo

PROVIDER_CATALOG: list[dict[str, Any]] = [
    {
        "id": "mistral",
        "name": "Mistral AI",
        "base_url": "https://api.mistral.ai/v1",
        "default_model": "mistral-large-latest",
        "models": ["mistral-large-latest", "mistral-medium-latest",
                   "mistral-small-latest", "codestral-latest"],
        "api_help": "Consigue la clave en console.mistral.ai (sección API Keys).",
        "openai_compatible": True,
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1", "gpt-4.1-mini"],
        "api_help": "Consigue la clave en platform.openai.com (API keys).",
        "openai_compatible": True,
    },
    {
        "id": "zai-glm",
        "name": "Z.ai / GLM",
        "base_url": "https://api.z.ai/api/paas/v4",
        "default_model": "glm-4.6",
        "models": ["glm-4.6", "glm-4.5", "glm-4.5-air", "glm-4.5-flash"],
        "api_help": "Consigue la clave en z.ai (Open Platform). Endpoint alternativo CN: https://open.bigmodel.cn/api/paas/v4",
        "openai_compatible": True,
    },
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "api_help": "Consigue la clave en platform.deepseek.com.",
        "openai_compatible": True,
    },
    {
        "id": "groq",
        "name": "GroqCloud",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "openai/gpt-oss-20b",
        "models": ["openai/gpt-oss-20b", "openai/gpt-oss-120b", "qwen/qwen3.8-27b"],
        "api_help": "API Key en console.groq.com/keys. Los modelos disponibles se consultan dinámicamente desde /models; comprueba el acceso y los límites de tu cuenta.",
        "openai_compatible": True,
    },
    {
        "id": "custom",
        "name": "Otros proveedores / servidor propio",
        "base_url": None,
        "default_model": None,
        "models": [],
        "api_help": "Cualquier endpoint compatible con /chat/completions de OpenAI (Groq, Together, Ollama, LM Studio, vLLM...). Requiere base_url.",
        "openai_compatible": True,
    },
]

_CATALOG_BY_ID = {p["id"]: p for p in PROVIDER_CATALOG}

# ---------------------------------------------------------------- modelos de petición

class ProviderSetRequest(pydantic.BaseModel):
    """Alta/cambio de proveedor activo. La clave se envía UNA vez y queda guardada."""
    provider: str = pydantic.Field(min_length=2, max_length=32)
    api_key: str | None = pydantic.Field(default=None, max_length=4096)
    base_url: str | None = pydantic.Field(default=None, max_length=512)
    model: str | None = pydantic.Field(default=None, max_length=128)
    verify_now: bool = True


class ProviderVerifyRequest(pydantic.BaseModel):
    """Prueba credenciales. Si se omiten campos, se usan los guardados."""
    provider: str | None = pydantic.Field(default=None, max_length=32)
    api_key: str | None = pydantic.Field(default=None, max_length=4096)
    base_url: str | None = pydantic.Field(default=None, max_length=512)
    model: str | None = pydantic.Field(default=None, max_length=128)


# ---------------------------------------------------------------- utilidades de secreto

_SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_-]{6,}|gsk_[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]{6,}|key-[A-Za-z0-9_-]{6,})")


def redact(text: str) -> str:
    """Elimina cualquier patrón de secreto de un texto antes de imprimirlo o guardarlo."""
    if not text:
        return text
    return _SECRET_RE.sub("[REDACTED]", str(text))


def mask_key(api_key: str | None) -> str | None:
    """Máscara segura para mostrar: conserva prefijo corto y 4 últimos caracteres."""
    if not api_key:
        return None
    if len(api_key) <= 8:
        return "••••"
    return f"{api_key[:4]}••••••••{api_key[-4:]}"


# ---------------------------------------------------------------- almacenamiento persistente

def _store_path():
    return config.PROVIDERS_FILE


def load_store() -> dict[str, Any]:
    """Lee el almacén de proveedores; si no existe devuelve una estructura vacía."""
    path = _store_path()
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {"active": None, "providers": {}}


def save_store(store: dict[str, Any]) -> None:
    """Escribe el almacén con permisos restrictivos (directorio 0700, fichero 0600)."""
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)
    try:
        path.chmod(0o600)
    except OSError:
        pass


def _entry(provider_id: str, api_key: str | None = None, base_url: str | None = None,
           model: str | None = None) -> dict[str, Any]:
    """Normaliza una entrada del almacén aplicando valores por defecto del catálogo."""
    known = _CATALOG_BY_ID.get(provider_id)
    if known is None:
        raise ValueError(
            f"Proveedor desconocido: '{provider_id}'. "
            f"Disponibles: {', '.join(_CATALOG_BY_ID)} (usa 'custom' + base_url para otros).")
    base_url = (base_url or known["base_url"] or None)
    if provider_id == "custom" and not base_url:
        raise ValueError("El proveedor 'custom' necesita una base_url propia "
                         "(ejemplo: http://127.0.0.1:11434/v1 para Ollama).")
    if base_url:
        base_url = base_url.rstrip("/")
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("base_url debe empezar por http:// o https://")
    model = model or known["default_model"]
    if not model:
        raise ValueError("Debes indicar un modelo para este proveedor (no hay valor por defecto).")
    return {
        "provider_id": provider_id,
        "name": known["name"],
        "base_url": base_url,
        "model": model,
        "api_key": api_key,
        "verified": False,
        "last_check": None,
        "last_error": None,
        "updated_at": time.time(),
    }


def set_active(provider_id: str, api_key: str | None = None, base_url: str | None = None,
               model: str | None = None) -> dict[str, Any]:
    """Guarda/actualiza el proveedor activo. Si la clave se omite, conserva la guardada."""
    store = load_store()
    old = (store.get("providers") or {}).get(provider_id) or {}
    if api_key is None:
        api_key = old.get("api_key")
    if not api_key:
        raise ValueError("Falta la API Key (introdúcela una vez; quedará guardada).")
    entry = _entry(provider_id, api_key=api_key, base_url=base_url, model=model)
    if old.get("base_url") and not base_url and provider_id != "custom":
        # conserva una base_url personalizada previa si el usuario no indica otra
        entry["base_url"] = old["base_url"]
    if old.get("model") and not model:
        entry["model"] = old["model"]
    store.setdefault("providers", {})[provider_id] = entry
    store["active"] = provider_id
    save_store(store)
    return entry


def clear_active() -> dict[str, Any]:
    """Desconecta el proveedor activo SIN borrar sus credenciales guardadas."""
    store = load_store()
    previous = store.get("active")
    store["active"] = None
    save_store(store)
    return {"ok": True, "cleared": previous, "credentials_kept": bool(previous)}


def get_active_id() -> str | None:
    store = load_store()
    return store.get("active")


def get_active_entry() -> dict[str, Any] | None:
    """Entrada completa del proveedor activo (incluye api_key; USO INTERNO del backend)."""
    store = load_store()
    active = store.get("active")
    if not active:
        return None
    entry = (store.get("providers") or {}).get(active)
    if entry and entry.get("api_key"):
        return entry
    return None


def get_llm_config() -> dict[str, Any] | None:
    """Config LLM efectiva para el planner.

    Orden de prioridad:
      1. Proveedor activo guardado en el almacén (configurado desde la app/CLI).
      2. Variables de entorno HIPERGAMES_LLM_* (compatibilidad con versiones 0.1.x).
    Devuelve None si no hay nada configurado (sin IA NO se genera ningún juego:
    no existe planificador de reserva; política anti-templates).
    """
    entry = get_active_entry()
    if entry:
        return {"provider_id": entry["provider_id"], "base_url": entry["base_url"],
                "api_key": entry["api_key"], "model": entry["model"]}
    if config.LLM_BASE_URL and config.LLM_API_KEY:
        return {"provider_id": "env", "base_url": config.LLM_BASE_URL,
                "api_key": config.LLM_API_KEY, "model": config.LLM_MODEL}
    return None


def public_catalog() -> dict[str, Any]:
    """Catálogo + estado, sin secretos. Es lo que consume la app Android."""
    store = load_store()
    providers_out = []
    for p in PROVIDER_CATALOG:
        saved = (store.get("providers") or {}).get(p["id"])
        providers_out.append({
            "id": p["id"],
            "name": p["name"],
            "base_url": p["base_url"],
            "default_model": p["default_model"],
            "models": p["models"],
            "api_help": p["api_help"],
            "openai_compatible": p["openai_compatible"],
            "configured": bool(saved and saved.get("api_key")),
            "model": (saved or {}).get("model") or p["default_model"],
            "verified": bool((saved or {}).get("verified")),
        })
    active = get_active_entry()
    return {
        "active": store.get("active"),
        "active_detail": {
            "provider_id": active["provider_id"],
            "name": active["name"],
            "base_url": active["base_url"],
            "model": active["model"],
            "api_key_masked": mask_key(active["api_key"]),
            "verified": bool(active.get("verified")),
            "last_check": active.get("last_check"),
            "last_error": redact(active.get("last_error") or ""),
        } if active else None,
        "providers": providers_out,
    }


# ---------------------------------------------------------------- cliente LLM normalizado

def _headers(api_key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "HiperGames-Backend/0.3"}


def _normalize_error(status: int | None, exc: Exception | None = None) -> dict[str, Any]:
    """Traduce fallos HTTP/red a un código estable + mensaje de usuario (sin secretos)."""
    if exc is not None and isinstance(exc, (requests.Timeout, urllib.error.URLError)) or (
            exc is not None and "timed out" in str(exc).lower()):
        return {"code": "TIMEOUT", "message": "El proveedor tardó demasiado en responder."}
    if exc is not None and isinstance(exc, requests.ConnectionError):
        return {"code": "UNREACHABLE",
                "message": "No se pudo conectar a la base_url. Revisa la URL y tu conexión."}
    if status in (401, 403):
        return {"code": "AUTH_INVALID",
                "message": "API Key inválida o sin permisos. No se ha borrado tu configuración; corrige la clave e inténtalo de nuevo."}
    if status == 404:
        return {"code": "NOT_FOUND",
                "message": "La base_url o el modelo no existen en ese proveedor."}
    if status == 429:
        return {"code": "RATE_LIMITED",
                "message": "El proveedor está limitando las peticiones (cuota o ritmo)."}
    if status and status >= 500:
        return {"code": "PROVIDER_DOWN", "message": f"El proveedor devolvió un error interno (HTTP {status})."}
    if status:
        return {"code": "HTTP_ERROR", "message": f"Respuesta inesperada del proveedor (HTTP {status})."}
    return {"code": "UNKNOWN", "message": redact(str(exc) if exc else "Error desconocido")}


def _fetch_models(base_url: str, api_key: str, timeout: int) -> tuple[list[str] | None, int]:
    """GET /models (barato y estándar). Devuelve (lista_ids|None, http_status)."""
    resp = requests.get(f"{base_url}/models", headers=_headers(api_key), timeout=timeout)
    if resp.status_code != 200:
        return None, resp.status_code
    data = resp.json()
    items = data.get("data") if isinstance(data, dict) else data
    ids = []
    for it in items or []:
        if isinstance(it, dict) and it.get("id"):
            ids.append(str(it["id"]))
    return sorted(set(ids)), 200


def _minimal_chat(base_url: str, api_key: str, model: str, timeout: int) -> tuple[bool, int, str]:
    """Ejecuta una petición real al modelo y valida la estructura de respuesta."""
    payload = {"model": model,
               "messages": [{"role": "user", "content": "Responde únicamente: OK"}],
               "max_tokens": 8, "temperature": 0}
    resp = requests.post(f"{base_url}/chat/completions", json=payload,
                         headers=_headers(api_key), timeout=timeout)
    if resp.status_code == 200:
        try:
            data = resp.json()
            choices = data.get("choices") if isinstance(data, dict) else None
            message = choices[0].get("message") if isinstance(choices, list) and choices else None
            if (isinstance(message, dict)
                    and isinstance(message.get("content"), str)
                    and message["content"].strip()):
                return True, 200, ""
            return False, 200, "El proveedor respondió HTTP 200, pero no devolvió choices[0].message.content."
        except (ValueError, TypeError, IndexError, AttributeError):
            return False, 200, "El proveedor respondió HTTP 200 con JSON incompatible."
    try:
        body = resp.json()
        error = body.get("error") if isinstance(body, dict) else None
        detail = (error.get("message") if isinstance(error, dict) else None) or ""
    except Exception:  # noqa: BLE001
        detail = resp.text[:200]
    return False, resp.status_code, redact(detail)


def verify(entry: dict[str, Any], api_key: str | None = None, base_url: str | None = None,
           model: str | None = None, timeout: int = 15) -> dict[str, Any]:
    """Verifica la clave Y el modelo con una llamada real a /chat/completions.

    Un GET /models exitoso solo demuestra que el endpoint de catálogo respondió;
    no demuestra que el modelo elegido pueda generar. Por eso nunca basta para
    marcar la conexión como válida.
    """
    e = dict(entry)
    e["api_key"] = api_key or e.get("api_key")
    e["base_url"] = (base_url or e.get("base_url") or "").rstrip("/") or None
    e["model"] = model or e.get("model")
    result: dict[str, Any] = {"ok": False, "code": None, "message": "", "http_status": None,
                              "latency_ms": None, "models": None}
    if not e.get("api_key"):
        result.update(code="NO_KEY", message="No hay API Key guardada para este proveedor.")
        return result
    if not e.get("base_url"):
        result.update(code="NO_BASE_URL",
                      message="Falta la base_url del proveedor (obligatoria en modo custom).")
        return result
    if not e.get("model"):
        result.update(code="NO_MODEL", message="No hay un modelo seleccionado.")
        return result

    started = time.time()
    try:
        # El catálogo es informativo. La prueba decisiva es generar una respuesta
        # con el modelo seleccionado y validar el formato OpenAI-compatible.
        try:
            ids, _catalog_status = _fetch_models(e["base_url"], e["api_key"], timeout)
            if ids is not None:
                result["models"] = ids[:200]
        except (requests.RequestException, ValueError):
            pass  # algunos proveedores no implementan GET /models

        ok, status, detail = _minimal_chat(
            e["base_url"], e["api_key"], e["model"], timeout)
        result["http_status"] = status
        if ok:
            result.update(ok=True, code="OK",
                          message="La API Key fue aceptada y el modelo respondió a una petición real.")
            ids = result.get("models") or []
            if ids and e["model"] not in ids:
                result["model_warning"] = (
                    f"El modelo '{e['model']}' no aparece en GET /models, pero sí respondió "
                    "a la petición real de chat.")
        else:
            norm = _normalize_error(status)
            result.update(norm)
            if detail and status == 200:
                result.update(code="BAD_RESPONSE", message=detail)
            elif detail and status not in (401, 403):
                result["message"] = redact(detail)[:300] or result["message"]
    except requests.Timeout:
        result.update(_normalize_error(None, requests.Timeout("timed out")))
    except requests.ConnectionError as exc:
        result.update(_normalize_error(None, exc))
    except Exception as exc:  # noqa: BLE001
        result.update(_normalize_error(None, exc))
    result["latency_ms"] = int((time.time() - started) * 1000)
    return result

def chat(messages: list[dict[str, str]], temperature: float = 0.4, max_tokens: int = 700,
         cfg: dict[str, Any] | None = None, timeout: int | None = None) -> str:
    """Llamada /chat/completions normalizada sobre el proveedor activo.

    Devuelve el texto de respuesta. Lanza ProviderError con código estable si falla.
    """
    cfg = cfg or get_llm_config()
    if not cfg:
        raise ProviderError("NO_CONFIG", "No hay ningún proveedor de IA configurado.")
    timeout = timeout or config.LLM_TIMEOUT_S
    payload = {"model": cfg["model"], "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    try:
        resp = requests.post(f"{cfg['base_url'].rstrip('/')}/chat/completions",
                             json=payload, headers=_headers(cfg["api_key"]), timeout=timeout)
    except requests.Timeout as exc:
        raise ProviderError("TIMEOUT", "El proveedor tardó demasiado en responder.") from exc
    except requests.ConnectionError as exc:
        raise ProviderError("UNREACHABLE", "No se pudo conectar con el proveedor de IA.") from exc
    if resp.status_code != 200:
        norm = _normalize_error(resp.status_code)
        raise ProviderError(norm["code"], norm["message"])
    try:
        content = resp.json()["choices"][0]["message"]["content"]
    except (KeyError, IndexError, ValueError) as exc:
        raise ProviderError("BAD_RESPONSE", "El proveedor respondió con un formato inesperado.") from exc
    return content or ""


class ProviderError(Exception):
    """Error normalizado de proveedor: atributos code (estable) y message (usuario)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# CLI rápida (la usa hipergames_service.sh provider ...)
def cli_main(argv: list[str]) -> int:
    import sys
    args = argv[1:]
    if not args or args[0] in ("list",):
        info = public_catalog()
        print(f"Activo: {info['active'] or '(ninguno)'}")
        for p in info["providers"]:
            flag = "*" if p["id"] == info["active"] else " "
            print(f" {flag}{p['id']:<10} {p['name']:<32} configurado={p['configured']} "
                  f"modelo={p['model']}")
        return 0
    if args[0] == "show":
        info = public_catalog()
        print(json.dumps(info["active_detail"], ensure_ascii=False, indent=2)
              if info["active_detail"] else "(ningún proveedor activo)")
        return 0
    if args[0] == "clear":
        print(json.dumps(clear_active(), ensure_ascii=False))
        return 0
    if args[0] == "verify":
        entry = get_active_entry()
        if not entry:
            print("No hay proveedor activo que verificar.")
            return 1
        res = verify(entry)
        print(("OK" if res["ok"] else "FALLO")
              + f" ({res['latency_ms']} ms, HTTP {res['http_status']}) {res['message']}")
        return 0 if res["ok"] else 1
    if args[0] == "set":
        if len(args) < 2:
            print("Uso: provider set <id> [api_key] [modelo] [base_url] "
                  "(modelo y base_url en cualquier orden)")
            return 2
        pid = args[1]
        key = args[2] if len(args) > 2 else None
        model = None
        base_url = None
        for extra in args[3:]:
            if extra.startswith(("http://", "https://")):
                base_url = extra          # la URL se detecta por su forma
            elif model is None:
                model = extra
        try:
            store = load_store()
            previous = (store.get("providers") or {}).get(pid) or {}
            candidate = _entry(
                pid, api_key=key or previous.get("api_key"),
                base_url=base_url or previous.get("base_url"),
                model=model or previous.get("model"))
            res = verify(candidate)
            if not res["ok"]:
                print(f"ERROR: configuración NO guardada: {res['code']} — {res['message']}")
                return 1
            entry = set_active(pid, api_key=key, model=model, base_url=base_url)
        except ValueError as exc:
            print(f"ERROR: {exc}")
            return 2
        store = load_store()
        saved = (store.get("providers") or {}).get(pid)
        if saved:
            saved["verified"] = True
            saved["last_check"] = time.time()
            saved["last_error"] = None
            save_store(store)
        print(f"Guardado y verificado: {entry['name']} · modelo {entry['model']} · "
              f"clave {mask_key(entry['api_key'])} · {res['latency_ms']} ms")
        return 0
    print("Uso: provider {list|set|show|verify|clear}")
    return 2


if __name__ == "__main__":  # pragma: no cover
    import sys
    raise SystemExit(cli_main(sys.argv))
