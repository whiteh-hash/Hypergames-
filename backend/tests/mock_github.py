"""Servidor GitHub simulado (REST) para las pruebas de hyperGames.

Puerto: HIPERGAMES_TEST_GH_PORT (por defecto 9922), solo en 127.0.0.1.
Implementa SOLO las rutas que github.py usa (Git Database API + Actions):
  GET    /user
  POST   /user/repos
  GET    /repos/{o}/{r}
  POST   /repos/{o}/{r}/git/blobs | git/trees | git/commits
  GET    /repos/{o}/{r}/git/ref/heads/main | git/commits/{sha}
  POST   /repos/{o}/{r}/git/refs | PATCH .../git/refs/heads/main
  POST   /repos/{o}/{r}/actions/workflows/{f}/dispatches
  GET    /repos/{o}/{r}/actions/runs
Token válido: HIPERGAMES_TEST_GH_TOKEN (por defecto ghp_hgtest1234567890abcdef).
Acepta UNICAMENTE el token de prueba exacto (no prefijos).
"""
import base64
import json
import os
import re
from http.server import BaseHTTPRequestHandler, HTTPServer

PORT = int(os.environ.get("HIPERGAMES_TEST_GH_PORT", "9922"))
TOKEN_OK = "prueba-" + "token-" + "1234567890abcdef"   # credencial ficticia del mock

STATE = {"repos": {}, "counters": {"blob": 0, "tree": 0, "commit": 0}, "dispatches": []}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _guard(self, fn, *args):
        try:
            return fn(*args)
        except Exception as exc:  # noqa: BLE001 — el mock nunca muere: diagnostica
            import traceback
            print("[mock_github] ERROR en", self.path, "->", traceback.format_exc(limit=3))
            try:
                self._send(500, {"message": f"mock error: {exc}"})
            except Exception:
                pass
        return None

    def do_GET(self):
        return self._guard(self._do_GET)

    def do_POST(self):
        return self._guard(self._do_POST)

    def do_PATCH(self):
        return self._guard(self._do_PATCH)

    def _send(self, code, payload=None):
        body = b"" if payload is None or code == 204 else json.dumps(payload).encode()
        self.send_response(code)
        if body:
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _auth(self):
        auth = self.headers.get("Authorization", "")
        if auth != "Bearer " + TOKEN_OK:
            self._send(401, {"message": "Bad credentials"})
            return False
        return True

    def _body(self):
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return {}

    def _repo(self, path):
        m = re.match(r"^/repos/([^/]+)/([^/]+)(/.*)?$", path)
        if not m:
            self._send(404, {"message": "no match"})
            return None
        full = f"{m.group(1)}/{m.group(2)}"
        rest = m.group(3) or ""
        return full, rest

    def _do_GET(self):
        if not self._auth():
            return
        path = self.path.split("?")[0]
        if path == "/user":
            return self._send(200, {"login": "hgtester", "id": 1})
        rr = self._repo(path)
        if not rr:
            return
        full, rest = rr
        repo = STATE["repos"].get(full)
        if rest == "" or rest == "/":
            if repo:
                return self._send(200, {"full_name": full, "private": repo["private"]})
            return self._send(404, {"message": "Not Found"})
        if rest == "/actions/runs":
            runs = []
            if full in STATE["dispatches"]:
                runs.append({"id": 1, "status": "completed", "conclusion": "success",
                             "html_url": f"https://example.invalid/{full}/actions/runs/1"})
            return self._send(200, {"workflow_runs": runs})
        if rest == "/blobs":
            texts = "\n".join(repo.get("blob_texts", []))
            needle = self.path.split("needle=")[1] if "needle=" in self.path else ""
            return self._send(200, {"blobs": repo.get("blobs", 0),
                                    "contains": bool(needle and needle in texts)})
        if rest == "/files":
            return self._send(200, {"blobs": repo.get("blobs", 0),
                                    "has_workflow": any("hipergames-apk" in t for t in
                                                        repo.get("blob_texts", []))})
        if rest.startswith("/git/commits/"):
            sha = rest.rsplit("/", 1)[-1]
            c = repo["commits"].get(sha)
            if not c:
                return self._send(404, {"message": "Not Found"})
            return self._send(200, {"sha": sha, "tree": {"sha": c["tree"]},
                                    "parents": c.get("parents", [])})
        if rest == "/git/ref/heads/main":
            if repo and repo.get("tip"):
                return self._send(200, {"ref": "refs/heads/main",
                                        "object": {"sha": repo["tip"]}})
            return self._send(404, {"message": "Not Found"})
        return self._send(404, {"message": "not found"})

    def _do_POST(self):
        if not self._auth():
            return
        path = self.path.split("?")[0]
        body = self._body()
        if path == "/user/repos":
            name = body.get("name", "")
            if not name:
                return self._send(422, {"message": "name missing"})
            full = f"hgtester/{name}"
            if full in STATE["repos"]:
                return self._send(422, {"message": "name already exists on this account"})
            STATE["repos"][full] = {"private": bool(body.get("private", True)),
                                    "tip": None, "commits": {}, "blobs": 0,
                                    "blob_texts": []}
            return self._send(201, {"full_name": full, "name": name,
                                    "private": bool(body.get("private", True)),
                                    "html_url": f"https://example.invalid/{full}"})
        rr = self._repo(path)
        if not rr:
            return
        full, rest = rr
        repo = STATE["repos"].get(full)
        if not repo:
            return self._send(404, {"message": "Not Found"})
        if rest == "/git/blobs":
            STATE["counters"]["blob"] += 1
            repo["blobs"] += 1
            content = body.get("content", "")
            if body.get("encoding") == "base64":
                try:
                    repo.setdefault("blob_texts", []).append(
                        base64.b64decode(content).decode("utf-8", "ignore"))
                except Exception:
                    repo.setdefault("blob_texts", []).append(content)
            else:
                repo.setdefault("blob_texts", []).append(str(content))
            return self._send(201, {"sha": f"blob-{repo['blobs']}"})
        if rest == "/git/trees":
            STATE["counters"]["tree"] += 1
            return self._send(201, {"sha": f"tree-{STATE['counters']['tree']}-{full}"})
        if rest == "/git/commits":
            STATE["counters"]["commit"] += 1
            sha = f"commit-{STATE['counters']['commit']}"
            tree = body.get("tree", "tree-?")
            repo["commits"][sha] = {"tree": tree, "parents": body.get("parents", []),
                                    "message": body.get("message", "")}
            return self._send(201, {"sha": sha, "tree": {"sha": tree},
                                    "parents": body.get("parents", [])})
        if rest == "/git/refs":
            if repo.get("tip"):
                return self._send(422, {"message": "Reference already exists"})
            repo["tip"] = body.get("sha")
            return self._send(201, {"ref": "refs/heads/main"})
        if rest.endswith("/dispatches"):
            STATE["dispatches"].append(full)
            return self._send(204)
        return self._send(404, {"message": "not found"})

    def _do_PATCH(self):
        if not self._auth():
            return
        rr = self._repo(self.path.split("?")[0])
        if not rr:
            return
        full, rest = rr
        repo = STATE["repos"].get(full)
        if not repo:
            return self._send(404, {"message": "Not Found"})
        if rest == "/git/refs/heads/main":
            body = self._body()
            repo["tip"] = body.get("sha", repo.get("tip"))
            return self._send(200, {"ref": "refs/heads/main",
                                    "object": {"sha": repo["tip"]}})
        return self._send(404, {"message": "not found"})


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
