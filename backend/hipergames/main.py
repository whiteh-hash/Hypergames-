"""Servidor HTTP/WebSocket local (127.0.0.1) — el puente con la app Android.

Endpoints:
  GET  /api/v1/health                 (sin token; onboarding)
  POST /api/v1/diagnostic             -> prueba de conexión REAL (no genera nada)
  POST /api/v1/generate               -> {job_id} (rechaza saludos/pruebas: 400)
  GET  /api/v1/jobs                   -> lista
  GET  /api/v1/jobs/{id}              -> estado + logs (fallback si no hay WS)
  GET  /api/v1/jobs/{id}/brief        -> DesignBrief JSON
  GET  /api/v1/jobs/{id}/artifact     -> ZIP del proyecto Godot
  POST /api/v1/jobs/{id}/refine       -> nuevo job hijo (patch del brief)
  POST /api/v1/jobs/{id}/retry        -> reintenta un job fallido/interrumpido
  WS   /ws/jobs/{id}                  -> stream de estado + logs

Administrador de proveedores de IA (v0.3, con token):
  GET    /api/v1/providers                -> catálogo + estado (claves enmascaradas)
  GET    /api/v1/providers/active         -> proveedor activo (detalle sin secretos)
  PUT    /api/v1/providers/active         -> configura/cambia proveedor + API Key (1 sola vez)
  DELETE /api/v1/providers/active         -> desconecta el proveedor activo
  POST   /api/v1/providers/verify         -> prueba credenciales (no borra nada)
  GET    /api/v1/providers/{id}/models    -> modelos disponibles (en vivo)

APK instalable (0.3.4, con token):
  GET  /api/v1/apk/doctor          -> estado de la cadena de compilación (rápido)
  POST /api/v1/apk/setup           -> preparación automática en 2º plano (1 vez)
  GET  /api/v1/apk/setup/{id}      -> progreso de la preparación
  GET  /api/v1/jobs/{id}/apk       -> APK instalable del job (solo si pasó la verificación)

Catálogo del generador 1.0 (con token):
  GET  /api/v1/genres              -> referencias de estilo (INFORMATIVAS, no plantillas)
  GET  /api/v1/capabilities        -> modo de autoría libre; sin catálogo restrictivo

GitHub (0.5.0, con token): cada juego en su propio repositorio
  GET    /api/v1/github/status            -> estado del PAT + repos + historial
  PUT    /api/v1/github/token             -> guarda y VERIFICA el PAT (0600, nunca en logs)
  DELETE /api/v1/github/token             -> borra el token guardado
  POST   /api/v1/jobs/{id}/github/publish -> sube el juego a SU repo (2º plano)
  GET    /api/v1/github/publish/{id}      -> progreso del upload
  POST   /api/v1/jobs/{id}/github/build   -> compilación remota OPCIONAL (autorización explícita)
  GET    /api/v1/jobs/{id}/github/build   -> estado de la última ejecución remota
"""

from __future__ import annotations

import asyncio
import json
import pathlib
import time

import fastapi
import fastapi.responses
from fastapi.staticfiles import StaticFiles

from . import __version__, config, exporter, github, providers, security
from .jobs import manager
from .errors import LlmPlanError
from .models import GenerateRequest, RefineRequest
from .prompt_policy import is_trivial_prompt
from .providers import ProviderSetRequest, ProviderVerifyRequest

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app: fastapi.FastAPI):
    config.ensure_dirs()
    security.get_or_create_token()
    manager.load_journal()
    print("=" * 60)
    print(f"HiperGames Backend v{__version__} escuchando en http://{config.HOST}:{config.PORT}")
    print(f"Token (dalo a la app una sola vez): {config.TOKEN_FILE}")
    print("=" * 60)
    yield


app = fastapi.FastAPI(title="HiperGames Backend", version=__version__, lifespan=lifespan)


# ---------------------------------------------------------------- health (sin token)

@app.get("/api/v1/health")
async def health() -> dict:
    from . import verify
    cfg = providers.get_llm_config()
    return {
        "ok": True,
        "app": "hipergames-backend",
        "version": __version__,
        "godot_available": verify.find_godot() is not None,
        "apk_auto": config.APK_DEFAULT,
        "llm_configured": cfg is not None,
        "provider": cfg.get("provider_id") if cfg else None,
        "model": cfg.get("model") if cfg else None,
    }


# ---------------------------------------------------------------- diagnóstico (prueba de conexión REAL)

@app.post("/api/v1/diagnostic", dependencies=[fastapi.Depends(security.require_token)])
async def diagnostic() -> dict:
    """Prueba de conexión completa, SIN generar ningún juego.

    Comprueba: (1) backend vivo, (2) proveedor de IA configurado y con
    credenciales válidas, (3) motor Godot disponible para verificar.
    Es el endpoint que debe usar la app para el botón 'Probar conexión'.
    """
    from . import verify as _verify
    godot_path = _verify.find_godot()
    cfg = providers.get_llm_config()
    llm_info: dict = {
        "configured": bool(cfg),
        "provider": cfg.get("provider_id") if cfg else None,
        "model": cfg.get("model") if cfg else None,
        "credentials_ok": None,
        "latency_ms": None,
        "code": None,
        "message": "No hay proveedor de IA configurado (configúralo una vez en el Centro de IA).",
    }
    if cfg:
        entry = providers.get_active_entry() or {
            "provider_id": cfg.get("provider_id"), "base_url": cfg["base_url"],
            "api_key": cfg["api_key"], "model": cfg["model"]}
        res = providers.verify(entry, timeout=12)
        llm_info.update(
            credentials_ok=bool(res.get("ok")), latency_ms=res.get("latency_ms"),
            code=res.get("code"),
            message=("Credenciales OK" if res.get("ok") else (res.get("message") or "Fallo de credenciales")))
    diag = {
        "ok": True,
        "backend": {"ok": True, "version": __version__,
                    "host": config.HOST, "port": config.PORT},
        "llm": llm_info,
        "godot": {
            "available": godot_path is not None,
            "path": godot_path,
            "hint": ("Motor Godot listo: los proyectos se verificarán de verdad."
                     if godot_path else
                     "Godot headless NO está instalado: los juegos se generan pero quedan "
                     "SIN VERIFICAR por el motor. Ejecuta 'hg godot' en Termux para instalarlo."),
        },
        "ready_to_generate": bool(cfg) and llm_info["credentials_ok"] is True,
    }
    ia = (f"IA {llm_info['provider']}/{llm_info['model']}: OK" if llm_info["credentials_ok"]
          else ("IA: configurada pero falla la credencial" if llm_info["configured"]
                else "IA: no configurada"))
    diag["conclusion"] = ("Backend OK · " + ia + " · Godot: "
                          + ("OK" if godot_path else "no instalado (juegos SIN VERIFICAR)"))
    return diag


# ---------------------------------------------------------------- proveedores de IA

@app.get("/api/v1/providers", dependencies=[fastapi.Depends(security.require_token)])
async def list_providers() -> dict:
    """Catálogo de proveedores + estado del activo. Nunca incluye claves completas."""
    return providers.public_catalog()


@app.get("/api/v1/providers/active", dependencies=[fastapi.Depends(security.require_token)])
async def get_active_provider() -> dict:
    info = providers.public_catalog()
    if not info["active_detail"]:
        raise fastapi.HTTPException(404, "Ningún proveedor configurado todavía")
    return info["active_detail"]


@app.put("/api/v1/providers/active", dependencies=[fastapi.Depends(security.require_token)])
async def set_active_provider(req: ProviderSetRequest) -> dict:
    """Configura (una sola vez) proveedor + API Key + modelo. Queda guardado y persistente."""
    verification = None
    try:
        if req.verify_now:
            # Verificar ANTES de persistir/activar: una clave incorrecta o un
            # modelo inexistente no debe sustituir una configuración funcional.
            store = providers.load_store()
            previous = (store.get("providers") or {}).get(req.provider) or {}
            candidate_key = req.api_key or previous.get("api_key")
            candidate = providers._entry(  # noqa: SLF001 — construcción sin persistencia
                req.provider, api_key=candidate_key,
                base_url=req.base_url or previous.get("base_url"),
                model=req.model or previous.get("model"))
            verification = providers.verify(candidate)
            if not verification.get("ok"):
                raise fastapi.HTTPException(
                    502, detail={
                        "ok": False, "persisted": False, "active_unchanged": True,
                        "verification": verification,
                        "message": "La API Key/modelo no superó la prueba real. "
                                   "La configuración anterior se conserva y no se guardó el cambio.",
                    })
        entry = providers.set_active(req.provider, api_key=req.api_key,
                                     base_url=req.base_url, model=req.model)
    except ValueError as exc:
        raise fastapi.HTTPException(400, str(exc)) from exc

    if verification and verification.get("ok"):
        store = providers.load_store()
        saved = (store.get("providers") or {}).get(req.provider)
        if saved:
            saved["verified"] = True
            saved["last_check"] = time.time()
            saved["last_error"] = None
            providers.save_store(store)
    result: dict = {
        "ok": True,  # guardado completado; el estado de conexión se informa aparte
        "status": "verified" if verification and verification.get("ok") else "saved_unverified",
        "provider": entry["provider_id"],
        "name": entry["name"],
        "model": entry["model"],
        "base_url": entry["base_url"],
        "api_key_masked": providers.mask_key(entry["api_key"]),
        "persisted": True,
        "connection_verified": bool(verification and verification.get("ok")),
        "verification": verification,
    }
    return result


@app.delete("/api/v1/providers/active", dependencies=[fastapi.Depends(security.require_token)])
async def clear_active_provider() -> dict:
    """Desconecta el proveedor activo; las credenciales guardadas se conservan."""
    return providers.clear_active()


@app.post("/api/v1/providers/verify", dependencies=[fastapi.Depends(security.require_token)])
async def verify_provider(req: ProviderVerifyRequest) -> dict:
    """Comprueba que las credenciales funcionen. Si falla, NO borra la configuración."""
    pid = req.provider or providers.get_active_id()
    if not pid:
        raise fastapi.HTTPException(404, "Ningún proveedor configurado todavía")
    store = providers.load_store()
    entry = (store.get("providers") or {}).get(pid)
    if not entry and pid in providers._CATALOG_BY_ID:  # noqa: SLF001 — acceso de solo lectura
        entry = {"provider_id": pid}
    if not entry:
        raise fastapi.HTTPException(404, f"Proveedor '{pid}' desconocido")
    result = providers.verify(entry, api_key=req.api_key, base_url=req.base_url, model=req.model)
    # Solo actualizar el indicador persistente cuando se probó exactamente la
    # configuración guardada; una clave/URL/modelo temporal no valida el perfil.
    if req.api_key is None and req.base_url is None and req.model is None:
        store = providers.load_store()
        saved = (store.get("providers") or {}).get(pid)
        if saved:
            saved["verified"] = bool(result.get("ok"))
            saved["last_check"] = time.time()
            saved["last_error"] = None if result.get("ok") else providers.redact(
                result.get("message") or "")
            providers.save_store(store)
    return result


@app.get("/api/v1/providers/{provider_id}/models", dependencies=[fastapi.Depends(security.require_token)])
async def provider_models(provider_id: str) -> dict:
    """Lista de modelos del proveedor (en vivo si hay clave guardada; si no, del catálogo)."""
    known = providers._CATALOG_BY_ID.get(provider_id)  # noqa: SLF001 — acceso de solo lectura
    if not known:
        raise fastapi.HTTPException(404, f"Proveedor '{provider_id}' desconocido")
    store = providers.load_store()
    entry = (store.get("providers") or {}).get(provider_id)
    if entry and entry.get("api_key") and entry.get("base_url"):
        try:
            ids, _status = providers._fetch_models(entry["base_url"], entry["api_key"], 12)  # noqa: SLF001
            if ids is not None:
                return {"provider": provider_id, "live": True, "models": ids[:200]}
        except Exception:  # noqa: BLE001 — caemos al catálogo estático
            pass
    return {"provider": provider_id, "live": False, "models": known["models"]}


# ---------------------------------------------------------------- generación

@app.post("/api/v1/generate", dependencies=[fastapi.Depends(security.require_token)])
async def generate(req: GenerateRequest) -> dict:
    # Honestidad v0.3.1: un saludo o una prueba de conexión NO genera un juego.
    if is_trivial_prompt(req.prompt):
        raise fastapi.HTTPException(
            400,
            "Eso parece un saludo o una prueba de conexión, no una idea de juego, así que "
            "no se ha generado nada. Para probar la conexión usa el diagnóstico de la app "
            "(o POST /api/v1/diagnostic). Para crear un juego, describe la idea: género, "
            "escenario, mecánicas, enemigos...")
    job = manager.create(req.prompt, req.options)
    asyncio.create_task(manager.run_job(job))
    return {"job_id": job.id, "status": "queued"}


@app.post("/api/v1/jobs/{job_id}/refine", dependencies=[fastapi.Depends(security.require_token)])
async def refine(job_id: str, req: RefineRequest) -> dict:
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    if job.status != "done":
        raise fastapi.HTTPException(409, "El job aún no ha terminado")
    try:
        child = manager.refine(job, req.prompt)
    except LlmPlanError as exc:
        raise fastapi.HTTPException(
            502, f"El proveedor de IA falló ({exc.code}): {exc.message} "
                 "Tu brief no ha cambiado; reintenta cuando el proveedor responda.") from exc
    except ValueError as exc:
        raise fastapi.HTTPException(400, str(exc)) from exc
    asyncio.create_task(manager.run_job(child, skip_planning=True))
    return {"job_id": child.id, "parent_id": job.id, "status": "queued"}


@app.post("/api/v1/jobs/{job_id}/retry", dependencies=[fastapi.Depends(security.require_token)])
async def retry(job_id: str) -> dict:
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    job = manager.retry(job)
    asyncio.create_task(manager.run_job(job, skip_planning=bool(job.brief)))
    return {"job_id": job.id, "status": "queued"}


# ---------------------------------------------------------------- consultas

@app.get("/api/v1/jobs", dependencies=[fastapi.Depends(security.require_token)])
async def list_jobs() -> dict:
    return {"jobs": manager.list()}


@app.get("/api/v1/jobs/{job_id}", dependencies=[fastapi.Depends(security.require_token)])
async def get_job(job_id: str) -> dict:
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    return job.snapshot()


@app.get("/api/v1/jobs/{job_id}/brief", dependencies=[fastapi.Depends(security.require_token)])
async def get_brief(job_id: str) -> dict:
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    if not job.brief:
        raise fastapi.HTTPException(409, "El brief aún no existe (job en curso)")
    return job.brief


@app.get("/api/v1/jobs/{job_id}/artifact", dependencies=[fastapi.Depends(security.require_token)])
async def get_artifact(job_id: str) -> fastapi.responses.FileResponse:
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    if not job.artifact:
        raise fastapi.HTTPException(409, "El artefacto aún no está listo")
    return fastapi.responses.FileResponse(job.artifact, media_type="application/zip",
                                          filename=f"hipergames_{job.id}.zip")


# ---------------------------------------------------------------- WebSocket logs

@app.websocket("/ws/jobs/{job_id}")
async def job_stream(websocket: fastapi.WebSocket, job_id: str):
    await websocket.accept()
    job = manager.get(job_id)
    if not job:
        await websocket.send_json({"error": "job no encontrado"})
        await websocket.close(code=4404)
        return
    try:
        while True:
            snap = job.snapshot(log_tail=100)
            await websocket.send_json(snap)
            if snap["status"] in ("done", "error"):
                break
            await asyncio.sleep(0.5)
    except Exception:  # noqa: BLE001 — desconexión del cliente
        pass
    finally:
        try:
            await websocket.close()
        except Exception:  # noqa: BLE001
            pass


# ---------------------------------------------------------------- catálogo del generador 1.0

@app.get("/api/v1/genres", dependencies=[fastapi.Depends(security.require_token)])
async def list_genres() -> dict:
    """Referencias de estilo (INFORMATIVO).

    Después de la eliminación de los arquetipos prefabricados, la generación
    NO está limitada a esta lista: la IA autores un DesignDoc libre a partir
    de la idea del usuario. Este endpoint queda por compatibilidad con la app
    y como inspiración descriptiva; el campo 'generacion_libre' lo deja claro.
    """
    from .referencias import public_references
    return {"genres": public_references(), "generacion_libre": True,
            "nota": ("Estas son referencias de estilo, no plantillas: cualquier "
                     "experiencia distinta es válida y la IA la diseña desde cero.")}


@app.get("/api/v1/capabilities", dependencies=[fastapi.Depends(security.require_token)])
async def list_capabilities() -> dict:
    """Contrato informativo del agente: Godot no queda limitado a una lista cerrada."""
    return {
        "generation_mode": "llm_authored_godot_project",
        "catalog_is_restrictive": False,
        "engine_target": "Godot 4.7",
        "component_discovery": "inspect_project_then_create_missing_components",
        "supported_resource_families": [
            "GDScript", "scenes", "2D", "3D", "shaders", "materials", "SVG",
            "physics", "animation", "particles", "lighting", "audio", "navigation",
            "terrain", "UI", "touch_controls", "virtual_joystick", "inventory",
            "dialogue", "missions", "save_data"
        ],
        "note": ("La lista es informativa, no un límite. El LLM autoriza archivos Godot "
                 "y crea los componentes que falten; la disponibilidad real se determina "
                 "al importar, ejecutar y probar el proyecto con Godot.")
    }


# ---------------------------------------------------------------- APK instalable (0.3.4)

SETUP_TASKS: dict[str, dict] = {}


@app.get("/api/v1/apk/doctor", dependencies=[fastapi.Depends(security.require_token)])
async def apk_doctor() -> dict:
    """Radiografía de la cadena completa de compilación APK (sin instalar nada)."""
    return await asyncio.to_thread(exporter.doctor)


@app.post("/api/v1/apk/setup", dependencies=[fastapi.Depends(security.require_token)])
async def apk_setup() -> dict:
    """Preparación automática EN SEGUNDO PLANO (una sola vez): plantillas de la
    versión exacta del motor (descarga única), keystore, editor settings y
    paquetes Termux que falten (aapt/apksigner/openjdk-17). Progreso en el
    endpoint de estado; la app puede mostrarlo paso a paso."""
    sid = f"apksetup-{int(time.time() * 1000)}"
    state = {"id": sid, "status": "queued", "logs": [], "result": None}
    SETUP_TASKS[sid] = state
    if len(SETUP_TASKS) > 20:               # límite de memoria: solo los recientes
        for old in sorted(SETUP_TASKS)[:-10]:
            SETUP_TASKS.pop(old, None)

    def _log(msg: str) -> None:
        state["logs"].append(f"[{time.strftime('%H:%M:%S')}] {msg}")
        print(f"[apk setup {sid}] {msg}")

    async def _run() -> None:
        state["status"] = "running"
        try:
            state["result"] = await asyncio.to_thread(exporter.setup_all, _log)
            state["status"] = "done" if state["result"].get("ok") else "error"
        except Exception as exc:  # noqa: BLE001
            state["status"] = "error"
            state["result"] = {"ok": False, "detail": f"{type(exc).__name__}: {exc}"}

    asyncio.create_task(_run())
    return {"setup_id": sid, "status": state["status"],
            "detail": "Preparación en segundo plano; consulta /api/v1/apk/setup/<id>"}


@app.get("/api/v1/apk/setup/{setup_id}", dependencies=[fastapi.Depends(security.require_token)])
async def apk_setup_status(setup_id: str) -> dict:
    state = SETUP_TASKS.get(setup_id)
    if not state:
        raise fastapi.HTTPException(404, "Tarea de preparación no encontrada")
    return state


@app.get("/api/v1/jobs/{job_id}/apk", dependencies=[fastapi.Depends(security.require_token)])
async def get_job_apk(job_id: str) -> fastapi.responses.FileResponse:
    """El APK instalable del job (solo si se produjo y pasó la verificación)."""
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    apk = job.apk or {}
    if apk.get("status") != "ok" or not apk.get("path"):
        raise fastapi.HTTPException(
            409, f"APK no disponible (estado: {apk.get('status') or 'no intentado'}). "
                 f"{apk.get('detail') or ''}")
    path = pathlib.Path(apk["path"])
    if not path.is_file():
        raise fastapi.HTTPException(410, "El archivo APK ya no existe en el dispositivo")
    return fastapi.responses.FileResponse(str(path), media_type="application/vnd.android.package-archive",
                                          filename=f"hipergames_{job.id}.apk")


# ---------------------------------------------------------------- GitHub (0.5.0)

GITHUB_TASKS: dict[str, dict] = {}


@app.get("/api/v1/github/status", dependencies=[fastapi.Depends(security.require_token)])
async def github_status() -> dict:
    """Estado del PAT (enmascarado), repos conocidos e historial. Sin secretos."""
    return github.public_status()


@app.put("/api/v1/github/token", dependencies=[fastapi.Depends(security.require_token)])
async def set_github_token(req: dict) -> dict:
    """Guarda el Personal Access Token tras VERIFICARLO contra GET /user.

    Nunca OAuth, nunca servidores intermedios: comunicación directa con la
    REST API. El token se guarda con permisos 0600 y no vuelve a mostrarse.
    """
    token = (req or {}).get("token") or ""
    if len(token) < 20:
        raise fastapi.HTTPException(400, "Token demasiado corto: pega tu Personal Access "
                                         "Token completo (github.com/settings/tokens)")
    try:
        verified = github.verify_token(token)
    except github.GitHubError as exc:
        raise fastapi.HTTPException(
            401 if exc.code == "TOKEN_INVALIDO" else 502,
            f"Token NO guardado: {exc.message}. Nada ha cambiado.") from exc
    return github.save_token(token, verified.get("login") or "")


@app.delete("/api/v1/github/token", dependencies=[fastapi.Depends(security.require_token)])
async def clear_github_token() -> dict:
    return github.clear_token()


@app.post("/api/v1/jobs/{job_id}/github/publish", dependencies=[fastapi.Depends(security.require_token)])
async def github_publish(job_id: str, req: dict | None = None) -> dict:
    """Sube el proyecto del job a SU repositorio de GitHub (en 2º plano).

    Repo independiente por juego; refinamientos = commits nuevos al mismo repo.
    Opciones: {"repo_name": "...", "private": true, "workflows": false}
    (workflows añade el workflow de compilación remota AL REPO, pero NUNCA lo
    dispara: eso es una acción separada y explícita del usuario).
    """
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    if not job.artifact:
        raise fastapi.HTTPException(409, "El proyecto aún no está listo")
    project_dir = config.PROJECTS_DIR / job.id
    if not project_dir.is_dir():
        raise fastapi.HTTPException(410, "El proyecto ya no está en el dispositivo")
    pid = f"ghpub-{int(time.time() * 1000)}"
    state = {"id": pid, "status": "running", "logs": [], "result": None}
    GITHUB_TASKS[pid] = state
    if len(GITHUB_TASKS) > 20:
        for old in sorted(GITHUB_TASKS)[:-10]:
            GITHUB_TASKS.pop(old, None)

    def _log(msg: str) -> None:
        state["logs"].append(f"[{time.strftime('%H:%M:%S')}] {msg}")
        print(f"[github {pid}] {msg}")

    req = req or {}
    opts = {"private": bool(req.get("private", True)), "workflows": bool(req.get("workflows", False))}
    if req.get("repo_name"):
        opts["repo_name"] = str(req["repo_name"])[:60]
    title = job.brief.get("title") if job.brief else f"job-{job_id}"
    version = (job.brief or {}).get("meta", {}).get("version", 1)

    async def _run() -> None:
        try:
            result = await asyncio.to_thread(
                github.publish_job, str(project_dir), title, version,
                f"hyperGames: {title} (spec v{version})", opts, _log)
            state["result"] = result
            state["status"] = "done" if result.get("status") == "ok" else "error"
            if result.get("status") == "ok":
                job.github = {k: result[k] for k in ("repo_url", "repo", "commit_sha",
                                                     "files", "bytes") if result.get(k)}
                job.log(f"GitHub: publicado en {result['repo_url']} "
                        f"(commit {str(result.get('commit_sha'))[:8]}, "
                        f"{result['files']} ficheros)")
                job.save_journal()
        except Exception as exc:  # noqa: BLE001
            state["status"] = "error"
            state["result"] = {"status": "failed", "detail": f"{type(exc).__name__}: {exc}"}

    asyncio.create_task(_run())
    return {"publish_id": pid, "status": state["status"],
            "detail": "Publicación en 2º plano; consulta /api/v1/github/publish/<id>"}


@app.get("/api/v1/github/publish/{publish_id}", dependencies=[fastapi.Depends(security.require_token)])
async def github_publish_status(publish_id: str) -> dict:
    state = GITHUB_TASKS.get(publish_id)
    if not state:
        raise fastapi.HTTPException(404, "Publicación no encontrada")
    return state


@app.post("/api/v1/jobs/{job_id}/github/build", dependencies=[fastapi.Depends(security.require_token)])
async def github_build(job_id: str) -> dict:
    """Compilación remota OPCIONAL: SOLO se inicia cuando el usuario la pide.

    Requiere que el juego ya esté publicado y que el repo contenga el workflow.
    """
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    gh_info = job.github or {}
    full = gh_info.get("repo")
    if not full:
        raise fastapi.HTTPException(409, "Este juego todavía no está publicado en GitHub "
                                         "(publica primero con /github/publish)")
    result = await asyncio.to_thread(github.dispatch_build, full)
    status = 200 if result.get("status") == "ok" else (409 if result.get("status") == "needs_setup" else 502)
    return fastapi.responses.JSONResponse(result, status_code=status)


@app.get("/api/v1/jobs/{job_id}/github/build", dependencies=[fastapi.Depends(security.require_token)])
async def github_build_status(job_id: str) -> dict:
    job = manager.get(job_id)
    if not job:
        raise fastapi.HTTPException(404, "Job no encontrado")
    full = (job.github or {}).get("repo")
    if not full:
        raise fastapi.HTTPException(409, "Este juego todavía no está publicado en GitHub")
    return await asyncio.to_thread(github.latest_run, full)


# ---------------------------------------------------------------- exports web (preview)

# Si Godot exportó a HTML5, servir la carpeta exports/<job_id>/web sin token
# (la carpeta contiene solo el build del prototipo).
_exports = config.EXPORTS_DIR
_exports.mkdir(parents=True, exist_ok=True)
app.mount("/preview", StaticFiles(directory=str(_exports), html=True), name="preview")
