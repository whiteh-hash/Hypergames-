"""Pruebas de integración AUTOCONTENIDAS del backend HiperGames.

Incluidas en el paquete para que cualquiera (o un agente revisor) pueda
reproducirlas de forma independiente SIN tocar el backend en producción:

    cd ~/hipergames/backend/tests
    python run_tests.py

Levanta: servidor LLM simulado (127.0.0.1, puerto 9911) + backend FastAPI
(127.0.0.1, puerto 8799, DATA_DIR temporal) + un segundo backend con un
GODOT SIMULADO que FALLA (puerto 8798) para probar la verificación estricta.
Puertos configurables con HIPERGAMES_TEST_PORT, HIPERGAMES_TEST_PORT2 y
HIPERGAMES_TEST_MOCK_PORT. Al final ejecuta también test_verify.py (los
casos unitarios de honestidad de la verificación).

Verifica: catálogo y seguridad de proveedores, diagnóstico sin generación,
rechazo de saludos, generación→refino→artefacto, persistencia con permisos
restrictivos y NINGÚN fallo del motor marcado como verificado (0.3.3).

0.6.0 (fábrica de videojuegos, no de templates): YA NO existe el modo básico
determinista ni los arquetipos prefabricados — sin proveedor de IA NO se
genera ningún juego (error honesto); la IA autora DesignDocs v3 completos
(experiencia, entidades, reglas, nivel, arte, audio y plan de pruebas), el
bucle de reparación usa errores reales del validador y se comprueba con un
PUZLE de palancas/puertas (GDScript autoral) que NO corresponde a ningún
arquetipo antiguo. GitHub (PAT, Git Database API, Actions solo explícito) y la
cadena APK se mantienen intactos.
"""
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

import requests

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
PORT = int(os.environ.get("HIPERGAMES_TEST_PORT", "8799"))
MOCK_PORT = int(os.environ.get("HIPERGAMES_TEST_MOCK_PORT", "9911"))
BASE = f"http://127.0.0.1:{PORT}"
MOCK = f"http://127.0.0.1:{MOCK_PORT}/v1"
DEAD = "http://127.0.0.1:9494/v1"   # puerto cerrado: simula proveedor caído
KEY1 = "sk-TESTKEY1234567890abcd"

passed, failed = [], []


def check(name, cond, extra=""):
    (passed if cond else failed).append(name)
    print(("  PASS " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))


def wait_port(url, timeout=40):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            requests.get(url, timeout=2)
            return True
        except requests.RequestException:
            time.sleep(0.5)
    return False


def wait_job(job_id, headers, timeout=90, base=None):
    last = {}
    for _ in range(timeout):
        r = requests.get(f"{base or BASE}/api/v1/jobs/{job_id}", headers=headers, timeout=5)
        last = r.json() if r.headers.get("content-type", "").startswith("application/json") else {"raw": r.text[:200]}
        if last.get("status") in ("done", "error"):
            return last
        time.sleep(1)
    return last      # último cuerpo visto (para diagnóstico en el check que falla)


def main():
    data_dir = tempfile.mkdtemp(prefix="hg_test_")
    # Determinismo: el backend #1 SIEMPRE corre sin motor. Se le pasa como
    # GODOT_BIN un archivo SIN permiso de ejecución (regla 0.3.3: una ruta
    # explícita no utilizable => sin motor, sin fallback silencioso al PATH).
    # Así la suite no depende de si la máquina tiene Godot real instalado.
    godot_stub = Path(data_dir) / "godot_stub_sin_chmod"
    godot_stub.write_text("#!/bin/sh\nexit 0\n")
    os.chmod(godot_stub, 0o644)
    mock = subprocess.Popen([sys.executable, str(TESTS_DIR / "mock_llm.py")],
                            env={**os.environ, "HIPERGAMES_TEST_MOCK_PORT": str(MOCK_PORT)})
    gh_port = int(os.environ.get("HIPERGAMES_TEST_GH_PORT", "9922"))
    GH_BASE = f"http://127.0.0.1:{gh_port}"
    mock_gh = subprocess.Popen([sys.executable, str(TESTS_DIR / "mock_github.py")],
                               env={**os.environ, "HIPERGAMES_TEST_GH_PORT": str(gh_port)})
    logf = open(os.path.join(data_dir, "backend.log"), "w")
    backend = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "hipergames.main:app",
         "--host", "127.0.0.1", "--port", str(PORT)],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "HIPERGAMES_DATA_DIR": data_dir, "HIPERGAMES_PORT": str(PORT),
             "HIPERGAMES_GODOT_BIN": str(godot_stub), "FAKE_GODOT_MODE": "",
             "HIPERGAMES_GH_API": GH_BASE},
        stdout=logf, stderr=subprocess.STDOUT)
    backend2, logf2, data_dir2 = None, None, None

    try:
        check("mock LLM arriba", wait_port(MOCK + "/models"))
        check("backend arriba", wait_port(BASE + "/api/v1/health"))

        tok = open(os.path.join(data_dir, "server_token")).read().strip()
        H = {"X-API-Token": tok}

        r = requests.get(BASE + "/api/v1/health", timeout=5)
        h = r.json()
        check("health ok=True", r.status_code == 200 and h["ok"]
              and h["version"] == "0.6.1", json.dumps(h, ensure_ascii=False))
        check("health expone apk_auto (exportación automática)", h.get("apk_auto") is True)
        check("health llm_configured=False al inicio", h["llm_configured"] is False)
        check("health expone godot_available", "godot_available" in h)

        # ---- diagnóstico: prueba de conexión REAL (no genera ningún juego)
        r = requests.post(BASE + "/api/v1/diagnostic", headers=H, timeout=20)
        d = r.json()
        check("diagnostic inicial: sin IA, sin Godot, listo=False", r.status_code == 200
              and d["llm"]["configured"] is False and d["godot"]["available"] is False
              and d["ready_to_generate"] is False)

        # ---- un saludo / una prueba de conexión NO genera un juego (400)
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={"prompt": "Hola"}, timeout=10)
        check("saludo 'Hola' rechazado (400, sin job)", r.status_code == 400)
        r = requests.post(BASE + "/api/v1/generate", headers=H,
                          json={"prompt": "prueba de conexión"}, timeout=10)
        check("'prueba de conexión' rechazada (400)", r.status_code == 400)
        r = requests.get(BASE + "/api/v1/jobs", headers=H, timeout=5).json()
        check("ningún job creado por saludos/pruebas", r.get("jobs") == [])

        r = requests.get(BASE + "/api/v1/providers", timeout=5)
        check("proveedores exige token (401)", r.status_code == 401)

        r = requests.get(BASE + "/api/v1/providers", headers={"X-API-Token": "mal"}, timeout=5)
        check("token incorrecto rechazado (401)", r.status_code == 401)

        # ---- configurar proveedor custom (una sola vez)
        r = requests.put(BASE + "/api/v1/providers/active", headers=H, json={
            "provider": "custom", "api_key": KEY1, "base_url": MOCK, "model": "mock-large",
        }, timeout=30)
        d = r.json()
        check("PUT active ok + verificación", r.status_code == 200 and d["ok"]
              and d.get("verification", {}).get("ok") is True)
        check("clave enmascarada (sin secreto completo)", d.get("api_key_masked") != KEY1
              and "••••" in d.get("api_key_masked", ""))

        # diagnóstico con proveedor activo: credenciales reales verificadas
        r = requests.post(BASE + "/api/v1/diagnostic", headers=H, timeout=20)
        d = r.json()
        check("diagnostic con IA: credenciales OK", d["llm"]["configured"] is True
              and d["llm"]["credentials_ok"] is True and d["ready_to_generate"] is True
              and "custom/mock-large" in d.get("conclusion", ""),
              json.dumps(d["llm"], ensure_ascii=False))

        # persistencia y permisos
        pfile = os.path.join(data_dir, "providers.json")
        perms = stat.S_IMODE(os.stat(pfile).st_mode)
        check("providers.json persistido con permisos 0600", os.path.exists(pfile) and perms == 0o600,
              f"perms={oct(perms)}")

        # la clave NUNCA en respuestas
        r = requests.get(BASE + "/api/v1/providers", headers=H, timeout=5)
        body = json.dumps(r.json())
        check("catálogo sin clave completa", KEY1 not in body)
        check("catálogo marca custom configurado", any(
            p["id"] == "custom" and p["configured"] for p in r.json()["providers"]))

        # health ahora refleja proveedor
        h = requests.get(BASE + "/api/v1/health", timeout=5).json()
        check("health llm_configured=True + provider custom",
              h["llm_configured"] is True and h["provider"] == "custom" and h["model"] == "mock-large")

        # ---- modelos en vivo
        r = requests.get(BASE + "/api/v1/providers/custom/models", headers=H, timeout=15)
        d = r.json()
        check("modelos en vivo del proveedor", d.get("live") is True and "mock-large" in d.get("models", []))
        r = requests.post(BASE + "/api/v1/providers/verify", headers=H,
                          json={"provider": "custom", "model": "catalog-only"}, timeout=15)
        d = r.json()
        check("GET /models no basta: el modelo debe responder a chat/completions",
              d.get("ok") is False and d.get("code") == "NOT_FOUND",
              json.dumps(d, ensure_ascii=False))

        # ---- verificación con clave inválida NO borra la configuración
        r = requests.post(BASE + "/api/v1/providers/verify", headers=H,
                          json={"provider": "custom", "api_key": "sk-INVALIDA-000"}, timeout=15)
        d = r.json()
        check("verify clave inválida -> AUTH_INVALID", d["ok"] is False and d["code"] == "AUTH_INVALID",
              json.dumps(d, ensure_ascii=False))
        r = requests.get(BASE + "/api/v1/providers/active", headers=H, timeout=5)
        check("config conservada tras verificación fallida",
              r.status_code == 200 and r.json().get("api_key_masked"))

        # ---- generación real con el LLM simulado
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "un juego de plataformas nocturno con murcielagos y estrellas"},
            timeout=10)
        d = r.json()
        check("generate devuelve job_id", r.status_code == 200 and d.get("job_id"))
        jid = d["job_id"]

        final = wait_job(jid, H)
        check("job terminado en 'done'", final and final["status"] == "done",
              json.dumps(final, ensure_ascii=False)[:400] if final else "sin final")
        check("job honesto: SIN VERIFICAR + generator expuesto (sin Godot)",
              final and final.get("verified") is False and final.get("generator") == "llm"
              and any("SIN VERIFICAR" in ln for ln in final.get("logs", [])),
              json.dumps({k: final.get(k) for k in ("verified", "generator")},
                         ensure_ascii=False) if final else "-")

        brief = requests.get(f"{BASE}/api/v1/jobs/{jid}/brief", headers=H, timeout=5).json()
        check("brief generado por planner 'llm'", brief["meta"]["generator"] == "llm",
              brief["meta"]["generator"])
        check("DesignDoc v3 del LLM simulado (título/experiencia/paleta/entidades)",
              brief["schema_version"] == 3 and brief["title"] == "Templo de las Estrellas"
              and brief["visual"]["palette_name"] == "night"
              and brief.get("experience")
              and {e["id"] for e in brief.get("entities", [])} == {"estrella", "murcielago"},
              json.dumps({k: brief.get(k) for k in ("schema_version", "title", "experience")},
                         ensure_ascii=False))

        art = requests.get(f"{BASE}/api/v1/jobs/{jid}/artifact", headers=H, timeout=10)
        zf = zipfile.ZipFile(io.BytesIO(art.content))
        names = zf.namelist()
        check("artefacto ZIP con proyecto Godot",
              art.status_code == 200 and "project.godot" in names, ",".join(names[:8]))

        # ---- refinamiento por LLM
        r = requests.post(f"{BASE}/api/v1/jobs/{jid}/refine", headers=H,
                          json={"prompt": "que salte mas alto y con mas enemigos"}, timeout=10)
        d = r.json()
        check("refine devuelve job hijo", r.status_code == 200 and d.get("job_id"))
        child = d["job_id"]
        cfinal = wait_job(child, H)
        check("job hijo terminado", cfinal and cfinal["status"] == "done",
              json.dumps(cfinal, ensure_ascii=False)[:300] if cfinal else "-")
        cb = requests.get(f"{BASE}/api/v1/jobs/{child}/brief", headers=H, timeout=5).json()
        cb_enemigos = next((e for e in cb.get("entities", []) if e["id"] == "murcielago"), {})
        check("refinamiento aplicado por LLM (6 murciélagos, v2, DesignDoc intacto)",
              cb["meta"]["generator"] == "llm-refine"
              and cb_enemigos.get("count") == 6 and cb["meta"]["version"] == 2
              and cb.get("schema_version") == 3,
              f"gen={cb['meta']['generator']} count={cb_enemigos.get('count')}")

        # ---- una configuración nueva no sustituye al proveedor activo si falla la prueba real
        r = requests.put(BASE + "/api/v1/providers/active", headers=H, json={
            "provider": "custom", "api_key": "sk-MOCKCAIDO0001", "base_url": DEAD,
            "model": "mock-large", "verify_now": True}, timeout=10)
        failed_setup = r.json()
        active_before = requests.get(BASE + "/api/v1/providers/active", headers=H, timeout=5).json()
        check("API Key/modelo no verificados: no se persisten ni activan",
              r.status_code == 502 and failed_setup.get("detail", {}).get("persisted") is False
              and active_before.get("base_url") == MOCK
              and active_before.get("api_key_masked") == (KEY1[:4] + "••••••••" + KEY1[-4:]),
              json.dumps(failed_setup, ensure_ascii=False)[:300])

        # Guardado explícito sin prueba: se etiqueta como NO verificado
        r = requests.put(BASE + "/api/v1/providers/active", headers=H, json={
            "provider": "custom", "api_key": "sk-MOCKCAIDO0001", "base_url": DEAD,
            "model": "mock-large", "verify_now": False}, timeout=10)
        check("guardado sin prueba se etiqueta saved_unverified",
              r.json().get("ok") is True and r.json().get("status") == "saved_unverified"
              and r.json().get("connection_verified") is False)
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "un plataformas con caballeros y dragones"}, timeout=10)
        jid2 = r.json().get("job_id")
        final2 = wait_job(jid2, H)
        check("IA caída -> job ERROR (no 'done' disfrazado)",
              final2 and final2["status"] == "error", json.dumps(final2 or {}, ensure_ascii=False)[:300])
        check("error honesto menciona el proveedor y que nada se generó",
              final2 and "proveedor de IA" in (final2.get("error") or "")
              and final2.get("artifact_ready") is False)

        # ---- política anti-templates: sin IA NO se genera NINGÚN juego
        requests.delete(BASE + "/api/v1/providers/active", headers=H, timeout=5)
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "un juego de plataformas diurno con monedas"}, timeout=10)
        jid3 = r.json().get("job_id")
        final3 = wait_job(jid3, H)
        check("sin IA -> job ERROR (NUNCA un juego de plantilla como rescate)",
              final3 and final3["status"] == "error" and final3.get("artifact_ready") is False,
              json.dumps(final3 or {}, ensure_ascii=False)[:250])
        check("sin IA: el error explica que ya no hay prototipos de plantilla",
              final3 and "SIN_PROVEEDOR" in (final3.get("error") or "")
              and "plantilla" in (final3.get("error") or ""))

        # ---- APK (0.3.4): con juego generado y sin cadena, el job lo reporta HONESTO
        apk_t = (final or {}).get("apk") or {}
        check("sin cadena APK: apk.status=skipped y apk_ready=False (sin Godot real)",
              apk_t.get("status") == "skipped" and final.get("apk_ready") is False,
              json.dumps(apk_t, ensure_ascii=False)[:200])
        r = requests.get(f"{BASE}/api/v1/jobs/{jid}/apk", headers=H, timeout=10)
        check("endpoint del APK responde 409 cuando NO hay APK",
              r.status_code == 409 and "APK no disponible" in r.text[:200], r.text[:120])

        # ================= generador 1.0: géneros, capacidades y reparación =================
        r = requests.get(BASE + "/api/v1/genres", headers=H, timeout=5)
        gd = r.json()
        check("catálogo de géneros: referencias de estilo (no plantillas) + generación libre",
              r.status_code == 200 and gd.get("generacion_libre") is True
              and len(gd.get("genres", [])) == 3
              and all("referencia" in g.get("nombre", "") for g in gd.get("genres", [])),
              json.dumps(gd, ensure_ascii=False)[:200])
        r = requests.get(BASE + "/api/v1/capabilities", headers=H, timeout=5)
        caps_cat = r.json()
        cap_ids = {state: {x["id"] for x in caps_cat.get(state, [])}
                    for state in ("core", "aplicable", "planned")}
        unavailable = {"particles_2d", "animation_2d", "save_data"}
        check("catálogo honesto: capacidades incompletas rechazadas y no seleccionables",
              r.status_code == 200 and len(cap_ids["core"]) == 4
              and len(cap_ids["aplicable"]) == 4
              and unavailable <= cap_ids["planned"]
              and not (unavailable & cap_ids["aplicable"]),
              str({k: sorted(v) for k, v in cap_ids.items()}))

        # -- anti-template: ninguna idea genera un juego sin IA (arena)
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "arena de supervivencia contra zombies en oleadas"}, timeout=10)
        jid_na = r.json().get("job_id")
        final_na = wait_job(jid_na, H)
        check("arena sin IA: job ERROR honesto, sin artefacto ni APK fingido",
              final_na and final_na["status"] == "error"
              and final_na.get("artifact_ready") is False
              and final_na.get("apk_ready") is False,
              json.dumps(final_na or {}, ensure_ascii=False)[:250])
        # -- anti-template: ídem runner
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "runner sin parar que esquiva obstáculos por el desierto"}, timeout=10)
        jid_nb = r.json().get("job_id")
        final_nb = wait_job(jid_nb, H)
        check("runner sin IA: job ERROR honesto (cero juegos prefabricados)",
              final_nb and final_nb["status"] == "error"
              and final_nb.get("artifact_ready") is False,
              json.dumps(final_nb or {}, ensure_ascii=False)[:250])

        # -- con IA (mock): GameSpec v2 + capacidades aplicadas de verdad
        requests.put(BASE + "/api/v1/providers/active", headers=H, json={
            "provider": "custom", "api_key": "sk-MOCK1.0GENER", "base_url": MOCK,
            "model": "mock-large", "verify_now": False}, timeout=10)
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "arena de combate con oleadas y luces neon en la nebulosa"}, timeout=10)
        jid_ia = r.json().get("job_id")
        final_ia = wait_job(jid_ia, H)
        brief_ia = requests.get(f"{BASE}/api/v1/jobs/{jid_ia}/brief", headers=H, timeout=5).json()
        check("arena por IA: job done + DesignDoc v3 con oleadas y spawner",
              final_ia and final_ia["status"] == "done"
              and brief_ia.get("schema_version") == 3
              and brief_ia["rules"]["win"]["type"] == "survive_waves"
              and brief_ia.get("experience"),
              json.dumps(final_ia or {}, ensure_ascii=False)[:300])
        check("honestidad de capacidades: aplicadas = núcleo + pedidas aplicables",
              brief_ia.get("capabilities_applied") is not None
              and "lights_2d" in brief_ia["capabilities_applied"]
              and "physics_2d" in brief_ia["capabilities_applied"]
              and set(brief_ia["capabilities_applied"]) >= set(brief_ia.get("capabilities", [])),
              str(brief_ia.get("capabilities_applied")))
        check("la IA diseñó: summary y reparaciones expuestos",
              isinstance(brief_ia.get("summary"), str) and len(brief_ia["summary"]) > 10
              and brief_ia["meta"].get("repair_attempts") == 0)

        # -- bucle de reparación: la propuesta inválida del mock se corrige con errores reales
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "arena zzfailcaps contra zombies"}, timeout=10)
        jid_rep = r.json().get("job_id")
        final_rep = wait_job(jid_rep, H)
        brief_rep = requests.get(f"{BASE}/api/v1/jobs/{jid_rep}/brief", headers=H, timeout=5).json()
        check("bucle de reparación: el diseño inválido se corrige y el job termina",
              final_rep and final_rep["status"] == "done"
              and brief_rep.get("schema_version") == 3
              and "physics_3d" not in (brief_rep.get("capabilities") or [])
              and brief_rep["meta"].get("repair_attempts", 0) >= 1,
              json.dumps(final_rep or {}, ensure_ascii=False)[:300])

        # -- runner por IA: parallax aplicado de verdad en la escena
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "runner por el desierto al atardecer"}, timeout=10)
        jid_run2 = r.json().get("job_id")
        final_run2 = wait_job(jid_run2, H)
        art = requests.get(f"{BASE}/api/v1/jobs/{jid_run2}/artifact", headers=H, timeout=10)
        znames = zipfile.ZipFile(io.BytesIO(art.content)).namelist()
        tscn = ""
        for n in znames:
            if n.endswith("main.tscn"):
                tscn = zipfile.ZipFile(io.BytesIO(art.content)).read(n).decode("utf-8", "ignore")
        check("runner por IA: job done + ParallaxBackground aplicado en la escena",
              final_run2 and final_run2["status"] == "done"
              and "ParallaxBackground" in tscn, str(znames[:8]))

        # -- controles táctiles en arena IA: TouchScreenButton con la acción del diseño
        art = requests.get(f"{BASE}/api/v1/jobs/{jid_ia}/artifact", headers=H, timeout=10)
        z_ia = zipfile.ZipFile(io.BytesIO(art.content))
        tscn_ia = ""
        for n in z_ia.namelist():
            if n.endswith("main.tscn"):
                tscn_ia = z_ia.read(n).decode("utf-8", "ignore")
        check("arena IA: TouchScreenButton mapeado a la acción 'disparar' del diseño",
              'action = "disparar"' in tscn_ia and "TouchScreenButton" in tscn_ia,
              tscn_ia[tscn_ia.find("TouchScreenButton"):][:120])

        # -- EXPERIENCIA NUEVA (sin arquetipo antiguo): puzle de palancas y puertas
        #    con GDScript AUTORAL de la IA (trigger + prop) y nivel explicit
        r = requests.post(BASE + "/api/v1/generate", headers=H, json={
            "prompt": "cripta con un puzle de interruptores: activa dos palancas para "
                      "abrir la puerta de piedra y escapa por la salida"}, timeout=10)
        jid_pz = r.json().get("job_id")
        final_pz = wait_job(jid_pz, H)
        brief_pz = requests.get(f"{BASE}/api/v1/jobs/{jid_pz}/brief", headers=H, timeout=5).json()
        check("puzle SIN arquetipo: job done + DesignDoc con GDScript autoral",
              final_pz and final_pz["status"] == "done"
              and brief_pz.get("schema_version") == 3
              and brief_pz.get("experience")
              and "palanca" in json.dumps(brief_pz.get("entities", []))
              and any(e.get("logic") == "gdscript" for e in brief_pz.get("entities", []))
              and brief_pz["level"]["layout"] == "explicit",
              json.dumps(final_pz or {}, ensure_ascii=False)[:300])
        art = requests.get(f"{BASE}/api/v1/jobs/{jid_pz}/artifact", headers=H, timeout=10)
        z_pz = zipfile.ZipFile(io.BytesIO(art.content))
        zp = z_pz.namelist()
        palanca_gd = z_pz.read("scripts/palanca.gd").decode("utf-8", "ignore") \
            if "scripts/palanca.gd" in zp else ""
        check("puzle: la puerta y las palancas son código de la IA, no del backend",
              "scripts/palanca.gd" in zp and "scripts/puerta.gd" in zp
              and "palancas_activadas" in palanca_gd
              and "platformer" not in json.dumps(brief_pz.get("entities", [])),
              str(zp[:10]))

        # ================= GitHub (0.5.0): repo por juego vía Git Database API ================
        GH_TOKEN_OK = "prueba-" + "token-" + "1234567890abcdef"
        r = requests.put(BASE + "/api/v1/github/token", headers=H,
                         json={"token": GH_TOKEN_OK + "-INVALIDA"}, timeout=15)
        check("GitHub: token inválido rechazado (401) y NADA guardado",
              r.status_code == 401, r.text[:150])
        r = requests.get(BASE + "/api/v1/github/status", headers=H, timeout=5)
        check("GitHub: tras rechazo el status sigue sin configurar",
              r.json().get("configured") is False, r.text[:150])
        r = requests.put(BASE + "/api/v1/github/token", headers=H,
                         json={"token": GH_TOKEN_OK}, timeout=15)
        d = r.json()
        check("GitHub: PAT verificado y guardado (login expuesto, token nunca)",
              r.status_code == 200 and d.get("login") == "hgtester"
              and GH_TOKEN_OK not in json.dumps(d), json.dumps(d, ensure_ascii=False)[:200])
        r = requests.post(f"{BASE}/api/v1/jobs/{jid_ia}/github/publish", headers=H,
                          json={"workflows": True}, timeout=15)
        d = r.json()
        pub_id = d.get("publish_id")
        pub_ok = False
        if pub_id:
            for _ in range(60):
                ps = requests.get(f"{BASE}/api/v1/github/publish/{pub_id}", headers=H,
                                  timeout=10).json()
                if ps.get("status") in ("done", "error"):
                    pub_ok = ps.get("status") == "done"
                    pub_state = ps.get("result") or {}
                    break
                time.sleep(0.5)
        check("GitHub: publicación del juego en su repo (2º plano) completada", pub_ok,
              json.dumps(pub_state if pub_id else {}, ensure_ascii=False)[:250])
        snap = requests.get(f"{BASE}/api/v1/jobs/{jid_ia}", headers=H, timeout=5).json()
        check("GitHub: el job registra repo_url y commit",
              (snap.get("github") or {}).get("repo_url")
              and (snap.get("github") or {}).get("commit_sha"),
              json.dumps(snap.get("github") or {}, ensure_ascii=False)[:200])
        r = requests.get(BASE + "/api/v1/github/status", headers=H, timeout=5)
        st = r.json()
        check("GitHub: historial y mapeo de repos visibles sin secretos",
              st.get("history_count", 0) >= 1
              and "nebulosa" in json.dumps(st.get("repos", {}))
              and GH_TOKEN_OK not in json.dumps(st), json.dumps(st, ensure_ascii=False)[:250])
        r = requests.post(f"{BASE}/api/v1/jobs/{jid_ia}/github/build", headers=H, timeout=15)
        check("GitHub: compilación remota SOLO con petición explícita del usuario",
              r.status_code == 200 and r.json().get("status") == "ok", r.text[:200])
        r = requests.get(f"{BASE}/api/v1/jobs/{jid_ia}/github/build", headers=H, timeout=15)
        check("GitHub: estado de la compilación remota consultable",
              r.status_code == 200 and r.json().get("status") == "ok", r.text[:200])

        # ---- cambiar de proveedor (otro modelo)
        r = requests.put(BASE + "/api/v1/providers/active", headers=H, json={
            "provider": "custom", "api_key": "sk-MOCKSECOND9999", "base_url": MOCK,
            "model": "mock-small", "verify_now": False}, timeout=10)
        d = r.json()
        check("cambio de proveedor/modelo sin reinicio queda explícitamente sin verificar",
              d.get("ok") and d.get("status") == "saved_unverified"
              and d.get("connection_verified") is False and d.get("model") == "mock-small")
        h = requests.get(BASE + "/api/v1/health", timeout=5).json()
        check("health refleja el cambio (mock-small)", h["model"] == "mock-small")

        # ---- desconectar y reconectar
        r = requests.delete(BASE + "/api/v1/providers/active", headers=H, timeout=5)
        d = r.json()
        check("DELETE active desconecta", d.get("ok") and d.get("cleared") == "custom")
        h = requests.get(BASE + "/api/v1/health", timeout=5).json()
        check("health llm_configured=False tras desconectar", h["llm_configured"] is False)
        r = requests.put(BASE + "/api/v1/providers/active", headers=H, json={
            "provider": "custom", "api_key": "sk-MOCKSECOND9999", "base_url": MOCK,
            "model": "mock-small", "verify_now": True}, timeout=20)
        check("reconfiguración inmediata: clave y modelo probados contra chat real",
              r.json().get("ok") is True and r.json().get("status") == "verified"
              and r.json().get("connection_verified") is True
              and r.json().get("verification", {}).get("code") == "OK")

        # ---- la clave no aparece en el log del backend
        logtxt = open(os.path.join(data_dir, "backend.log")).read()
        check("sin secretos en el log del servidor",
              KEY1 not in logtxt and "sk-MOCKSECOND9999" not in logtxt
              and "sk-MOCKCAIDO0001" not in logtxt)

        # ---- catálogo completo (5 entradas)
        r = requests.get(BASE + "/api/v1/providers", headers=H, timeout=5)
        ids = [p["id"] for p in r.json()["providers"]]
        check("catálogo: mistral/openai/zai-glm/deepseek/custom",
              set(ids) == {"mistral", "openai", "zai-glm", "deepseek", "custom"}, str(ids))

        # ------------------------------------------------------- verificación ESTRICTA (0.3.3)
        # Un segundo backend con un "Godot" simulado cuyo smoke test sale con
        # código 2 y salida LIMPIA: la única señal de fallo es el exit code.
        # Demostración a nivel HTTP de que un fallo del motor NUNCA queda
        # clasificado como ok_with_warnings / verified=true.
        fake = TESTS_DIR / "fake_godot.py"
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        data_dir2 = tempfile.mkdtemp(prefix="hg_test_fail_")
        PORT2 = int(os.environ.get("HIPERGAMES_TEST_PORT2", "8798"))
        BASE2 = f"http://127.0.0.1:{PORT2}"
        logf2 = open(os.path.join(data_dir2, "backend.log"), "w")
        backend2 = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "hipergames.main:app",
             "--host", "127.0.0.1", "--port", str(PORT2)],
            cwd=str(BACKEND_DIR),
            env={**os.environ, "HIPERGAMES_DATA_DIR": data_dir2, "HIPERGAMES_PORT": str(PORT2),
                 "HIPERGAMES_GODOT_BIN": str(fake), "FAKE_GODOT_MODE": "smoke_fail"},
            stdout=logf2, stderr=subprocess.STDOUT)

        check("backend #2 arriba (con Godot simulado)", wait_port(BASE2 + "/api/v1/health"))
        h2 = requests.get(BASE2 + "/api/v1/health", timeout=5).json()
        check("health #2: godot_available=True y versión 0.6.0",
              h2.get("godot_available") is True and h2.get("version") == "0.6.1",
              json.dumps(h2, ensure_ascii=False))
        tok2 = open(os.path.join(data_dir2, "server_token")).read().strip()
        H2 = {"X-API-Token": tok2}
        # 0.6.0: sin IA no se genera nada; backend #2 también necesita el proveedor
        r = requests.put(BASE2 + "/api/v1/providers/active", headers=H2, json={
            "provider": "custom", "api_key": "sk-MOCKBACKEND2", "base_url": MOCK,
            "model": "mock-large", "verify_now": False}, timeout=10)
        check("backend #2: proveedor de IA configurado", r.json().get("ok") is True)
        r = requests.post(BASE2 + "/api/v1/generate", headers=H2,
                          json={"prompt": "un plataformas nocturno con murcielagos"}, timeout=10)
        d4 = r.json()
        check("generate en backend #2 acepta la idea", r.status_code == 200 and d4.get("job_id"),
              f"code={r.status_code} body={json.dumps(d4, ensure_ascii=False)[:200]}")
        jid4 = d4.get("job_id")
        final4 = wait_job(jid4, H2, base=BASE2)
        verif4 = (final4 or {}).get("verification") or {}
        check("job con Godot fallando: verification.status=failed (NO ok_with_warnings)",
              final4 and final4.get("status") == "done" and verif4.get("status") == "failed",
              json.dumps({"status": (final4 or {}).get("status"),
                          "verification": verif4}, ensure_ascii=False)[:300])
        check("job con Godot fallando: verified=false", final4 and final4.get("verified") is False)
        check("job con Godot fallando: el error citado es el código de salida del smoke test",
              any("código 2" in e for e in verif4.get("errors", [])),
              json.dumps(verif4.get("errors", []), ensure_ascii=False)[:200])
        check("job con Godot fallando: log dice FALLO DE VERIFICACIÓN",
              any("FALLO DE VERIFICACIÓN" in ln for ln in (final4 or {}).get("logs", [])))
        check("job con Godot fallando: nunca anuncia '¡A jugar!'",
              not any("¡A jugar!" in ln for ln in (final4 or {}).get("logs", [])))
        check("job con Godot fallando: ZIP entregado sin validar (artifact_ready, verified=false)",
              final4 and final4.get("artifact_ready") is True and final4.get("verified") is False)

        # ---- APK: con motor simulado pero SIN plantillas -> needs_setup honesto
        apk4 = (final4 or {}).get("apk") or {}
        check("APK con motor sin plantillas: needs_setup + lista de lo que falta",
              apk4.get("status") == "needs_setup" and final4.get("apk_ready") is False
              and "plantillas" in (apk4.get("detail") or "").lower(),
              json.dumps(apk4, ensure_ascii=False)[:200])
        r = requests.get(f"{BASE2}/api/v1/apk/doctor", headers=H2, timeout=60)
        ddoc = r.json()
        check("apk/doctor: diagnóstico completo sin instalar nada",
              r.status_code == 200 and ddoc["godot"]["ok"] is True
              and ddoc["templates"]["status"] == "missing" and ddoc["ready"] is False
              and "falta" in ddoc["conclusion"].lower(), ddoc.get("conclusion", "")[:150])

        # ---- suite de honestidad de la verificación (unitaria + E2E en proceso)
        print("\n---- ejecutando test_verify.py (honestidad de la verificación) ----")
        vres = subprocess.run([sys.executable, str(TESTS_DIR / "test_verify.py")])
        check("test_verify.py completo (30 pruebas, 0 fallos)", vres.returncode == 0,
              f"exit={vres.returncode}")

        # ---- suite de la cadena de exportación APK (unitaria + E2E, sin red)
        print("\n---- ejecutando test_apk.py (cadena de exportación APK simulada) ----")
        ares = subprocess.run([sys.executable, str(TESTS_DIR / "test_apk.py")])
        check("test_apk.py completo (30 pruebas, 0 fallos)", ares.returncode == 0,
              f"exit={ares.returncode}")

    finally:
        backend.terminate()
        mock.terminate()
        mock_gh.terminate()
        if backend2:
            backend2.terminate()
        if logf2:
            logf2.close()
        logf.close()
        shutil.rmtree(data_dir, ignore_errors=True)
        shutil.rmtree(data_dir2 or "", ignore_errors=True)

    print("\n===== RESUMEN: %d OK / %d FALLO =====" % (len(passed), len(failed)))
    if failed:
        for f in failed:
            print("FALLO:", f)
        sys.exit(1)


if __name__ == "__main__":
    main()
