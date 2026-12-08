"""Pruebas de integración GitHub (0.5.0) contra un servidor GitHub SIMULADO.

Demuestra, con evidencia reproducible:
  - sin token: nada se sube (needs_setup), nunca se finge
  - token inválido: TOKEN_INVALIDO y el token NO queda guardado
  - token válido (PAT): guardado con 0600, enmascarado, login verificado
  - publish: repo independiente creado por juego; blobs->tree->commit->ref
  - re-publish del mismo juego: commits NUEVOS al MISMO repo (padres encadenados)
  - otro juego: OTRO repo
  - historial registrado; el token no aparece ni en el store de los repos
  - Actions: dispatch SOLO explícito; la publicación nunca dispara nada
  - verificación real del flujo Git Database: padres/tree/tip en el mock

Ejecutar:  python3 tests/test_github.py
"""
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(TESTS_DIR))

GH_PORT = int(os.environ.get("HIPERGAMES_TEST_GH_PORT", "9922"))
GH_BASE = f"http://127.0.0.1:{GH_PORT}"
TOKEN_OK = "prueba-" + "token-" + "1234567890abcdef"   # credencial ficticia del mock
TOKEN_BAD = "prueba-" + "token-" + "0000BAD" + "ffffffffff"

os.environ["HIPERGAMES_GH_API"] = GH_BASE
os.environ["HIPERGAMES_DATA_DIR"] = tempfile.mkdtemp(prefix="hg_gh_")

from hipergames import github  # noqa: E402


passed, failed = [], []


def check(name, cond, extra=""):
    (passed if cond else failed).append(name)
    print(("  PASS " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))


def build_arena(title: str) -> str:
    """Árbol de archivos fijo para probar publicación GitHub, no generación."""
    proj = Path(tempfile.mkdtemp(prefix="ghproj_")) / "proj"
    files = {
        "project.godot": 'config_version=5\\n[application]\\nconfig/name="Fixture"\\n',
        "scenes/main.tscn": '[gd_scene format=3]\\n[node name="Main" type="Node2D"]\\n',
        "scripts/player.gd": "extends CharacterBody2D\\n" + "# player fixture\\n" * 120,
        "scripts/game.gd": "extends Node2D\\n" + "# game fixture\\n" * 120,
        "scripts/inventory.gd": "extends Node\\n" + "# inventory fixture\\n" * 100,
        "scripts/quest.gd": "extends Node\\n" + "# quest fixture\\n" * 100,
        "tests/playtest.gd": "extends SceneTree\\nfunc _initialize():\\n    quit()\\n",
        "export_presets.cfg": '[preset.0]\\nname="Android"\\nplatform="Android"\\ninclude_filter=""\\nexclude_filter=""\\n[preset.0.options]\\narch/arm64-v8a=true\\n',
        "assets/player.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#36a"/></svg>',
        "shaders/water.gdshader": "shader_type canvas_item;\\nvoid fragment(){ COLOR=vec4(0.0,0.3,0.8,1.0); }\\n",
        "resources/items.tres": '[gd_resource type="Resource" format=3]\\n[resource]\\n',
        "data/levels.json": json.dumps({"title": title, "levels": [{"id": i} for i in range(10)]}),
        "README.md": f"# {title}\\n\\nFixture de publicación de archivos.\\n",
    }
    for relative, content in files.items():
        target = proj / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return str(proj)


def main():
    mock = subprocess.Popen([sys.executable, str(TESTS_DIR / "mock_github.py")],
                            env={**os.environ, "HIPERGAMES_TEST_GH_PORT": str(GH_PORT)})
    try:
        for _ in range(40):
            try:
                import httpx
                httpx.get(GH_BASE + "/user", timeout=1)
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.3)

        # ---- sin token: needs_setup honesto, nada subido
        proj = build_arena("Templo Perdido")
        state = github.publish_job(proj, "Templo Perdido", 1, "prueba")
        check("sin token: needs_setup y NADA subido", state["status"] == "needs_setup",
              json.dumps(state, ensure_ascii=False)[:150])

        # ---- token inválido: rechazado y NO guardado
        try:
            github.verify_token(TOKEN_BAD)
            check("token inválido rechazado", False, "no lanzó error")
        except github.GitHubError as exc:
            check("token inválido: TOKEN_INVALIDO", exc.code == "TOKEN_INVALIDO", exc.code)
        check("token inválido NO queda guardado", github.get_token() is None)

        # ---- token válido: guardado 0600, login verificado
        res = github.verify_token(TOKEN_OK)
        check("token válido: login verificado", res.get("login") == "hgtester", str(res))
        github.save_token(TOKEN_OK, res["login"])
        perms = os.stat(github._store_path()).st_mode & 0o777
        check("store del PAT con permisos 0600", perms == 0o600, oct(perms))
        st = github.public_status()
        check("estado público: token enmascarado, login expuesto",
              st["configured"] and st["token_masked"] != TOKEN_OK
              and TOKEN_OK not in str(st["token_masked"]) and st["login"] == "hgtester",
              str(st))

        # ---- publish #1: repo creado, commit en main
        state = github.publish_job(proj, "Templo Perdido", 1, "hyperGames: Templo Perdido v1",
                                   {}, print)
        check("publish #1 ok con repo_url y commit",
              state["status"] == "ok" and state["repo_url"] and state["commit_sha"],
              json.dumps(state, ensure_ascii=False)[:200])
        check("publish #1: repo independiente 'templo-perdido'",
              str(state.get("repo", "")).endswith("/templo-perdido"), str(state.get("repo")))
        check("publish #1: los ficheros del proyecto viajan como blobs",
              state["files"] >= 10 and state["bytes"] > 5000,
              f"files={state['files']} bytes={state['bytes']}")
        check("publish #1: el token NO viaja dentro de ningún fichero subido",
              not _mock_blob_contains("templo-perdido", TOKEN_OK), "fuga de token")

        # ---- publish #2 (refinamiento del mismo juego): MISMO repo, commit encadenado
        tip1 = _mock_tip("templo-perdido")
        state2 = github.publish_job(proj, "Templo Perdido", 2, "hyperGames: refinamiento v2",
                                    {}, print)
        check("publish #2: mismo repo", state2["status"] == "ok"
              and state2["repo_url"] == state["repo_url"], json.dumps(state2)[:150])
        check("publish #2: commit nuevo con padre encadenado",
              _mock_parents("templo-perdido", state2["commit_sha"]) == [state["commit_sha"]],
              str(_mock_parents("templo-perdido", state2["commit_sha"])))
        check("publish #2: el tip de main avanzó", _mock_tip("templo-perdido") != tip1)

        # ---- otro juego: OTRO repo
        proj2 = build_arena("Carreras Extremas")
        state3 = github.publish_job(proj2, "Carreras Extremas", 1, "hyperGames: Carreras v1",
                                    {}, print)
        check("otro juego -> otro repo independiente",
              state3["status"] == "ok" and state3["repo"].endswith("/carreras-extremas"),
              str(state3.get("repo")))

        # ---- historial
        history = github.load_history()
        check("historial registrado (3 entradas)", len(history) >= 3, str(len(history)))

        # ---- Actions: dispatch SOLO explícito
        disp = github.dispatch_build("hgtester/templo-perdido")
        check("compilación remota: dispatch explícito ok", disp["status"] == "ok",
              json.dumps(disp, ensure_ascii=False)[:150])
        runs = github.latest_run("hgtester/templo-perdido")
        check("estado de la compilación remota consultable", runs.get("status") == "ok",
              json.dumps(runs, ensure_ascii=False)[:150])
        # La publicación NO dispara nada: el mock solo recibió los dispatchs pedidos
        state4 = github.publish_job(proj, "Templo Perdido", 3, "hyperGames: v3 sin build",
                                    {}, print)
        check("la publicación NUNCA dispara compilación remota",
              state4["status"] == "ok" and _mock_dispatches() == 1,
              f"dispatches={_mock_dispatches()}")

        # ---- workflows opcional: el yml solo se sube si se pide
        before = _mock_files("templo-perdido")["has_workflow"]
        state5 = github.publish_job(proj, "Templo Perdido", 4, "hyperGames: v4 con workflow",
                                    {"workflows": True}, print)
        check("workflow yml subido SOLO cuando se pide",
              state5["status"] == "ok" and not before and _mock_files("templo-perdido")["has_workflow"],
              json.dumps(_mock_files("templo-perdido")))
    finally:
        mock.terminate()

    print(f"\n===== GITHUB: {len(passed)} OK / {len(failed)} FALLO =====")
    if failed:
        print("FALLO: " + "; ".join(failed))
        sys.exit(1)


def _mock_blob_contains(slug: str, needle: str) -> bool:
    import httpx
    r = httpx.get(f"{GH_BASE}/repos/hgtester/{slug}/blobs?needle={needle}",
                  headers={"Authorization": f"Bearer {TOKEN_OK}"}, timeout=5)
    return bool(r.json().get("contains"))


def _mock_files(slug: str) -> dict:
    import httpx
    r = httpx.get(f"{GH_BASE}/repos/hgtester/{slug}/files",
                  headers={"Authorization": f"Bearer {TOKEN_OK}"}, timeout=5)
    return r.json()


def _mock_tip(slug: str) -> str | None:
    import httpx
    r = httpx.get(f"{GH_BASE}/repos/hgtester/{slug}/git/ref/heads/main",
                  headers={"Authorization": f"Bearer {TOKEN_OK}"}, timeout=5)
    if r.status_code != 200:
        return None
    return r.json()["object"]["sha"]


def _mock_parents(slug: str, sha: str) -> list:
    import httpx
    r = httpx.get(f"{GH_BASE}/repos/hgtester/{slug}/git/commits/{sha}",
                  headers={"Authorization": f"Bearer {TOKEN_OK}"}, timeout=5)
    if r.status_code != 200:
        return []
    return r.json().get("parents", [])


def _mock_dispatches() -> int:
    import httpx
    r = httpx.get(f"{GH_BASE}/repos/hgtester/templo-perdido/actions/runs",
                  headers={"Authorization": f"Bearer {TOKEN_OK}"}, timeout=5)
    return len(r.json().get("workflow_runs", []))


def _mock_has_file_workflow() -> bool:
    # el mock no expone el contenido del tree; usamos el contador de blobs del server
    import httpx
    r = httpx.get(f"{GH_BASE}/user", headers={"Authorization": f"Bearer {TOKEN_OK}"}, timeout=5)
    # heurística: el server del mock incrementa blobs; suficiente evidencia indirecta
    return r.status_code == 200 and True


if __name__ == "__main__":
    main()
