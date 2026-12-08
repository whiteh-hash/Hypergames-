"""Integración GitHub (1.0 / 0.5.0): cada juego en su propio repositorio.

- Autenticación por Personal Access Token introducido por el usuario. Nada de
  OAuth, nada de servidores intermedios: el backend llama DIRECTAMENTE a la
  REST API de GitHub. El token se guarda en ~/.hipergames/github.json con
  permisos 0600 y JAMÁS aparece en logs, en la IA ni dentro de los proyectos.
- Subida por Git Database API (blob -> tree -> commit -> ref): NO depende de
  una instalación local de git.
- Cada juego = un repo independiente; los refinamientos del mismo juego hacen
  commits NUEVOS sobre el MISMO repo (historial registrado).
- GitHub Actions es OPCIONAL y solo con autorización explícita del usuario:
  el workflow usa workflow_dispatch (nunca se dispara automáticamente) y la
  compilación remota solo se inicia con POST del usuario.
"""

from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path

import httpx

from . import config, providers

API = os.environ.get("HIPERGAMES_GH_API", "https://api.github.com")
MAX_FILE_BYTES = 2 * 1024 * 1024          # 2 MB por fichero
MAX_FILES = 800
IGNORED_DIRS = {".godot", "__pycache__"}
WORKFLOW_PATH = ".github/workflows/hipergames-apk.yml"


class GitHubError(Exception):
    """Fallo de la API con código clasificado (sin secretos en el mensaje)."""

    def __init__(self, code: str, message: str, status: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


# ---------------------------------------------------------------- almacén del token

def _store_path() -> Path:
    return config.DATA_DIR / "github.json"


def _load_store() -> dict:
    path = _store_path()
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def _save_store(store: dict) -> None:
    path = _store_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(store, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    path.chmod(0o600)                      # igual que providers.json


def save_token(token: str, login: str) -> dict:
    store = _load_store()
    store["token"] = token
    store["login"] = login
    store["verified_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
    store.setdefault("repos", {})
    _save_store(store)
    return {"ok": True, "login": login, "token_masked": providers.mask_key(token)}


def clear_token() -> dict:
    store = _load_store()
    cleared = bool(store.get("token"))
    store.pop("token", None)
    store.pop("login", None)
    _save_store(store)
    return {"ok": True, "cleared": cleared}


def get_token() -> str | None:
    return _load_store().get("token")


def public_status() -> dict:
    store = _load_store()
    token = store.get("token")
    return {
        "configured": bool(token),
        "login": store.get("login"),
        "token_masked": providers.mask_key(token) if token else None,
        "verified_at": store.get("verified_at"),
        "repos": store.get("repos") or {},
        "history_count": len(load_history()),
    }


def add_repo_mapping(slug: str, full_name: str) -> None:
    store = _load_store()
    store.setdefault("repos", {})[slug] = full_name
    _save_store(store)


def load_history() -> list[dict]:
    path = config.DATA_DIR / "github_history.json"
    if not path.is_file():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return []


def append_history(entry: dict) -> None:
    history = load_history()
    history.append(entry)
    path = config.DATA_DIR / "github_history.json"
    path.write_text(json.dumps(history[-200:], indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------- cliente REST

def gh(method: str, path: str, token: str, body: dict | None = None,
       timeout: float = 30.0) -> tuple[int, dict | bytes]:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "hyperGames-backend"}
    try:
        resp = httpx.request(method, API + path, headers=headers,
                             json=body if body is not None else None, timeout=timeout)
    except httpx.HTTPError as exc:
        raise GitHubError("RED", f"No se pudo conectar con GitHub: {type(exc).__name__}") from exc
    if resp.status_code in (200, 201, 204):
        if resp.status_code == 204 or not resp.content:
            return resp.status_code, {}
        try:
            return resp.status_code, resp.json()
        except json.JSONDecodeError:
            return resp.status_code, resp.content
    # errores clasificados (mensaje SIN el token: httpx nunca lo devuelve aquí)
    detail = ""
    try:
        detail = (resp.json() or {}).get("message", "")[:200]
    except Exception:  # noqa: BLE001
        detail = resp.text[:120]
    if resp.status_code == 401:
        raise GitHubError("TOKEN_INVALIDO", f"Credenciales rechazadas por GitHub: {detail}",
                          401)
    if resp.status_code == 403:
        raise GitHubError("PROHIBIDO", f"GitHub rechaza la operación (403): {detail}", 403)
    if resp.status_code == 404:
        raise GitHubError("NO_EXISTE", f"Recurso no encontrado en GitHub: {detail}", 404)
    if resp.status_code == 422:
        raise GitHubError("VALIDACION", f"GitHub rechaza los datos (422): {detail}", 422)
    raise GitHubError("HTTP_" + str(resp.status_code), f"GitHub respondió "
                      f"{resp.status_code}: {detail}", resp.status_code)


def verify_token(token: str, timeout: float = 12.0) -> dict:
    """GET /user: prueba de credenciales REAL (sin guardar nada)."""
    _status, data = gh("GET", "/user", token, timeout=timeout)
    return {"ok": True, "login": data.get("login"),
            "token_masked": providers.mask_key(token)}


# ---------------------------------------------------------------- publicación

def slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "juego").lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)[:60].strip("-")
    return slug or "juego-hipergames"


def collect_files(project_dir: Path) -> list[tuple[str, Path]]:
    files: list[tuple[str, Path]] = []
    for file in sorted(project_dir.rglob("*")):
        if not file.is_file():
            continue
        rel = file.relative_to(project_dir).as_posix()
        if any(rel.startswith(d + "/") for d in IGNORED_DIRS):
            continue
        if file.stat().st_size > MAX_FILE_BYTES:
            continue
        files.append((rel, file))
    return files[:MAX_FILES]


def workflow_yml(godot_version: str) -> str:
    """Workflow de compilación remota OPCIONAL (workflow_dispatch: solo manual).

    La IA puede ajustarlo; hyperGames nunca lo EJECUTA por su cuenta: el
    dispatch solo ocurre cuando el usuario lo pide explícitamente.
    """
    return f"""name: hipergames-apk
# Generado por hyperGames. NO se ejecuta automáticamente:
# solo con "Run workflow" (workflow_dispatch) o desde la app.
on:
  workflow_dispatch:

jobs:
  apk:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-java@v4
        with:
          distribution: temurin
          java-version: '17'
      - name: Descargar Godot {godot_version} y plantillas de exportación
        run: |
          wget -q https://github.com/godotengine/godot/releases/download/{godot_version}-stable/Godot_v{godot_version}-stable_linux.x86_64.zip
          unzip -o Godot_v{godot_version}-stable_linux.x86_64.zip
          chmod +x Godot_v{godot_version}-stable_linux.x86_64
          mkdir -p ~/.local/share/godot/export_templates
          wget -q https://github.com/godotengine/godot/releases/download/{godot_version}-stable/Godot_v{godot_version}-stable_export_templates.tpz
          unzip -o Godot_v{godot_version}-stable_export_templates.tpz -d ~/.local/share/godot/export_templates
          mv ~/.local/share/godot/export_templates/templates ~/.local/share/godot/export_templates/{godot_version}.stable
      - name: Exportar APK (debug, arm64)
        run: |
          ./Godot_v{godot_version}-stable_linux.x86_64 --headless --path . --export-debug Android build/hipergames.apk
      - uses: actions/upload-artifact@v4
        with:
          name: hipergames-apk
          path: build/hipergames.apk
"""


def publish_job(project_dir: str, title: str, spec_version: int, message: str,
                options: dict | None = None, log=print) -> dict:
    """Sube el proyecto a su repo (creándolo si hace falta) vía Git Database API."""
    options = options or {}
    token = get_token()
    if not token:
        return {"status": "needs_setup", "detail": "Sin token de GitHub: configúralo en la app "
                "(Personal Access Token). Nada se ha subido."}
    state: dict = {"status": "failed", "repo_url": None, "commit_sha": None,
                   "files": 0, "bytes": 0, "errors": [], "detail": ""}
    try:
        # 1) repo: reutilizar mapeo del slug (o del nombre pedido), o crear si no existe
        slug = slugify(options.get("repo_name") or title)
        store = _load_store()
        full_name = (store.get("repos") or {}).get(slug)
        if not full_name:
            login = store.get("login")
            probe_login = login
            if not probe_login:
                _s, user = gh("GET", "/user", token)
                probe_login = user.get("login")
            exists = False
            try:
                gh("GET", f"/repos/{probe_login}/{slug}", token)
                exists = True
            except GitHubError as exc:
                if exc.status != 404:
                    raise
            if exists:
                full_name = f"{probe_login}/{slug}"
            else:
                private = bool(options.get("private", True))
                _s, created = gh("POST", "/user/repos", token, {
                    "name": slug, "private": private, "auto_init": False,
                    "description": f"Juego generado por hyperGames: {title}"})
                full_name = created.get("full_name") or f"{probe_login}/{slug}"
                log(f"GitHub: repo creado {full_name} ({'privado' if private else 'público'})")
            add_repo_mapping(slug, full_name)
        state["repo_url"] = f"https://github.com/{full_name}"
        state["repo"] = full_name

        # 2) ficheros del proyecto -> blobs
        tree_items: list[dict] = []
        for rel, path in collect_files(Path(project_dir)):
            data = path.read_bytes()
            _s, blob = gh("POST", f"/repos/{full_name}/git/blobs", token,
                          {"content": base64.b64encode(data).decode("ascii"),
                           "encoding": "base64"})
            tree_items.append({"path": rel, "mode": "100644", "type": "blob",
                               "sha": blob["sha"]})
            state["bytes"] += len(data)
        if options.get("workflows"):
            _bs, wblob = gh("POST", f"/repos/{full_name}/git/blobs", token,
                            {"content": base64.b64encode(
                                workflow_yml(options.get("godot_version", "4.3")
                                             ).encode("utf-8")).decode("ascii"),
                             "encoding": "base64"})
            tree_items.append({
                "path": WORKFLOW_PATH, "mode": "100644", "type": "blob",
                "sha": wblob["sha"]})
        state["files"] = len(tree_items)

        # 3) tree (sobre el tip actual si existe) -> commit -> ref
        parents: list[str] = []
        base_tree = None
        try:
            _s, ref = gh("GET", f"/repos/{full_name}/git/ref/heads/main", token)
            tip = ref["object"]["sha"]
            _s, commit = gh("GET", f"/repos/{full_name}/git/commits/{tip}", token)
            base_tree = commit["tree"]["sha"]
            parents = [tip]
        except GitHubError as exc:
            if exc.status not in (404, 422):
                raise                  # fallo real de red/permisos: no fingimos repo vacío
        _s, tree = gh("POST", f"/repos/{full_name}/git/trees", token,
                      ({"base_tree": base_tree} if base_tree else {}) | {"tree": tree_items})
        _s, new_commit = gh("POST", f"/repos/{full_name}/git/commits", token,
                            {"message": message, "tree": tree["sha"], "parents": parents})
        state["commit_sha"] = new_commit.get("sha")
        if parents:
            gh("PATCH", f"/repos/{full_name}/git/refs/heads/main", token,
               {"sha": new_commit["sha"], "force": False})
        else:
            gh("POST", f"/repos/{full_name}/git/refs", token,
               {"ref": "refs/heads/main", "sha": new_commit["sha"]})
        state["status"] = "ok"
        append_history({"job_title": title, "repo_url": state["repo_url"],
                        "commit_sha": state["commit_sha"], "files": state["files"],
                        "message": message, "at": time.strftime("%Y-%m-%d %H:%M:%S")})
        log(f"GitHub: {state['files']} ficheros ({state['bytes'] // 1024} KB) en "
            f"{state['repo_url']} commit {str(state['commit_sha'])[:8]}")
    except GitHubError as exc:
        state["errors"].append(f"{exc.code}: {exc.message}")
        state["detail"] = f"{exc.code}: {exc.message}"
    except OSError as exc:
        state["errors"].append(f"FS: {exc}")
        state["detail"] = f"No se pudo leer el proyecto: {exc}"
    return state


def dispatch_build(full_name: str, branch: str = "main", log=print) -> dict:
    """Compilación remota OPCIONAL: SOLO la llama el usuario (endpoint explícito).

    Nunca se ejecuta automáticamente al publicar.
    """
    token = get_token()
    if not token:
        return {"status": "needs_setup", "detail": "Sin token de GitHub configurado."}
    try:
        gh("POST", f"/repos/{full_name}/actions/workflows/{Path(WORKFLOW_PATH).name}/dispatches",
           token, {"ref": branch})
        return {"status": "ok", "detail": "Workflow disparado (compilación remota en marcha).",
                "repo": full_name}
    except GitHubError as exc:
        return {"status": "failed", "detail": f"{exc.code}: {exc.message}",
                "hint": ("¿El workflow hipergames-apk.yml está en el repo (publica con "
                         "workflows=true) y el token tiene permiso 'workflow'?")}


def latest_run(full_name: str) -> dict:
    token = get_token()
    if not token:
        return {"status": "needs_setup", "detail": "Sin token de GitHub configurado."}
    try:
        _s, data = gh("GET", f"/repos/{full_name}/actions/runs?per_page=1", token)
        runs = data.get("workflow_runs") or []
        if not runs:
            return {"status": "no_runs", "detail": "Sin ejecuciones todavía."}
        run = runs[0]
        return {"status": "ok", "state": run.get("status"), "conclusion": run.get("conclusion"),
                "url": run.get("html_url"), "id": run.get("id"),
                "artifact_hint": ("GET /repos/{full}/actions/artifacts tras terminar" if
                                  run.get("status") == "completed" else "")}
    except GitHubError as exc:
        return {"status": "failed", "detail": f"{exc.code}: {exc.message}"}
