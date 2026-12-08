#!/usr/bin/env python3
"""Prueba REAL de la cadena APK en el DISPOSITIVO (Redmi A5 / Termux).

Ejecutar en Termux con el backend real corriendo (hg start):

    cd ~/hipergames/backend/tests && python test_apk_device.py

Qué hace (todo automático, sin PC, sin root, sin Godot Editor):
  1. Comprueba el backend y hace la radiografía de la cadena (apk/doctor).
  2. Si falta algo, lanza la preparación automática (POST /api/v1/apk/setup),
     que instala plantillas de la versión EXACTA del motor (descarga ÚNICA),
     keystore, editor settings y paquetes Termux (aapt/apksigner/openjdk-17),
     y muestra el progreso paso a paso.
  3. Genera el juego real de prueba «El Templo Perdido» con la IA/planner,
     lo verifica con Godot headless y exporta el APK en segundo plano.
  4. Verifica el APK CON EVIDENCIA INDEPENDIENTE del backend:
     apksigner verify --print-certs, contenido lib/arm64-v8a, tamaño.
  5. Imprime la lista MANUAL de comprobaciones en el Redmi A5 (instalar,
     iniciar el juego, controles, elementos principales) para completar la
     evidencia. ESA parte no se puede automatizar desde el backend.

Salida: cada paso imprime su evidencia; el script sale con código 0 si los
pasos automáticos pasan, 1 si fallan y 2 si la suite NO es ejecutable aquí
(sin backend y fuera de Termux: omitida, NO es un fallo del software).
NADA se declara terminado sin evidencia.
"""
import io
import json
import os
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

BASE = os.environ.get("HIPERGAMES_TEST_BACKEND_URL", "http://127.0.0.1:8765")
TOKEN_FILE = os.environ.get("HIPERGAMES_TOKEN_FILE",
                            str(Path.home() / ".hipergames" / "server_token"))
PROMPT = ("El Templo Perdido: juego de plataformas en un templo antiguo con trampas, "
          "murcielagos y tesoros por recolectar, estetica nocturna")
OUT_APK = Path.home() / "storage" / "shared" / "HiperGames" / "El_Templo_Perdido.apk"
WAIT_S = int(os.environ.get("HIPERGAMES_DEVICE_WAIT", "1800"))


def req(method: str, path: str, token: str | None = None, body: dict | None = None,
        timeout: int = 30) -> tuple[int, dict | bytes]:
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    r = urllib.request.Request(url, data=data, method=method)
    if token:
        r.add_header("X-API-Token", token)
    if data:
        r.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            raw = resp.read()
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read() or b"{}")
    except urllib.error.URLError as exc:
        # Sin conexión con el backend: código -1 (distinto de un error HTTP real)
        return -1, {"ok": False, "error": f"sin conexión con el backend ({BASE}): {exc}"}


def section(title: str) -> None:
    print(f"\n===== {title} " + "=" * max(4, 58 - len(title)))


def in_termux() -> bool:
    return bool(os.environ.get("TERMUX_VERSION")) or "/com.termux/" in os.environ.get("PREFIX", "")


def main() -> int:
    rc_total = 0
    section("1. Backend")
    code, health = req("GET", "/api/v1/health")
    if code == -1 or (code != 200 or not isinstance(health, dict) or not health.get("ok")):
        print(f"SIN BACKEND en {BASE} ({code}): {health if code != -1 else health.get('error')}")
        if in_termux():
            print("FALLO: estás en Termux pero el backend no responde. "
                  "Arráncalo primero (hg start) y repite esta suite.")
            return 1
        print("OMITIDA (exit 2): esta suite requiere el backend corriendo en el "
              "DISPOSITIVO (Termux / Redmi A5). Aquí no es ejecutable y NO cuenta "
              "como fallo del software ni como evidencia de dispositivo.")
        return 2
    print(f"  backend OK: v{health.get('version')} godot_available={health.get('godot_available')} "
          f"apk_auto={health.get('apk_auto')}")

    token = open(TOKEN_FILE).read().strip()

    section("2. Radiografía de la cadena de compilación (apk/doctor)")
    code, doc = req("GET", "/api/v1/apk/doctor", token, timeout=60)
    print("  motor:", doc["godot"]["detail"])
    print("  plantillas:", doc["templates"].get("status"), "-", doc["templates"].get("detail", "")[:120])
    print("  jdk:", doc["java"]["detail"])
    print("  apksigner:", doc["apksigner"]["detail"])
    print("  aapt2:", doc["aapt2"]["detail"])
    print("  CONCLUSIÓN:", doc["conclusion"])

    if not doc.get("ready"):
        section("2b. Preparación automática (una sola vez; puede tardar varios minutos)")
        code, setup = req("POST", "/api/v1/apk/setup", token, timeout=30)
        sid = setup.get("setup_id")
        print("  setup_id:", sid)
        if not sid:
            print("FALLO: no se pudo lanzar la preparación:", setup)
            return 1
        t0 = time.time()
        seen = 0
        while time.time() - t0 < WAIT_S:
            code, st = req("GET", f"/api/v1/apk/setup/{sid}", token, timeout=30)
            logs = st.get("logs", [])
            for ln in logs[seen:]:
                print("   ", ln[:160])
            seen = len(logs)
            if st.get("status") in ("done", "error"):
                print("  resultado:", (st.get("result") or {}).get("detail", "")[:200])
                break
            time.sleep(5)
        code, doc = req("GET", "/api/v1/apk/doctor", token, timeout=60)
        print("  CONCLUSIÓN tras setup:", doc["conclusion"])
        if not doc.get("ready"):
            print("FALLO HONESTO: la cadena sigue incompleta tras el setup. "
                  "Falta:", sorted(set(doc["builtin_missing"]) | set(doc["gradle_missing"])))
            return 1

    section("3. Generación real de «El Templo Perdido»")
    code, gen = req("POST", "/api/v1/generate", token, {"prompt": PROMPT}, timeout=30)
    if code != 200 or not gen.get("job_id"):
        print("FALLO:", gen)
        return 1
    jid = gen["job_id"]
    print("  job_id:", jid, "(puede tardar: verify + APK en segundo plano)")
    t0 = time.time()
    job = {}
    while time.time() - t0 < WAIT_S:
        code, job = req("GET", f"/api/v1/jobs/{jid}", token, timeout=30)
        if job.get("status") in ("done", "error"):
            break
        time.sleep(3)
    if job.get("status") != "done":
        print("FALLO: el job no terminó bien:", job.get("status"), job.get("error"))
        return 1
    print("  título:", job.get("title"), "| generator:", job.get("generator"))
    ver = job.get("verification") or {}
    print("  verificación del proyecto:", ver.get("status"), "-", ver.get("detail", "")[:120])
    apk = job.get("apk") or {}
    print("  estado del APK:", apk.get("status"), "-", apk.get("detail", "")[:160])
    if not job.get("verified"):
        print("  AVISO: el proyecto NO quedó verificado por el motor (revisa 'hg godot').")
    if apk.get("status") != "ok":
        print("FALLO HONESTO: el APK no se produjo. errors:", apk.get("errors"))
        print("  Log completo del job (últimas líneas):")
        for ln in job.get("logs", [])[-12:]:
            print("   ", ln[:160])
        return 1

    section("4. Evidencia independiente del APK")
    code, apk_bytes = req("GET", f"/api/v1/jobs/{jid}/apk", token, timeout=300)
    if code != 200:
        print("FALLO: el endpoint del APK no lo entregó:", code)
        return 1
    size_mb = len(apk_bytes) / (1024 * 1024)
    print(f"  descargado del backend: {size_mb:.1f} MB")
    try:
        OUT_APK.parent.mkdir(parents=True, exist_ok=True)
        OUT_APK.write_bytes(apk_bytes)
        print("  guardado en:", OUT_APK)
    except Exception as exc:  # noqa: BLE001 — almacenamiento no montado, etc.
        tmp_save = Path.home() / "El_Templo_Perdido.apk"
        tmp_save.write_bytes(apk_bytes)
        OUT_APK_LOCAL = tmp_save
        print(f"  (aviso) no se pudo escribir en /sdcard ({exc}); guardado en {tmp_save}")
    else:
        OUT_APK_LOCAL = OUT_APK

    with zipfile.ZipFile(io.BytesIO(apk_bytes)) as zf:
        names = zf.namelist()
        arm64 = [n for n in names if n.startswith("lib/arm64-v8a/") and n.endswith(".so")]
        signed = [n for n in names if n.startswith("META-INF/")
                  and (n.endswith((".RSA", ".DSA", ".EC")) or n.endswith(".SF"))]
        print("  AndroidManifest.xml:", "AndroidManifest.xml" in names,
              "| classes.dex:", any(n.startswith("classes") and n.endswith(".dex") for n in names))
        print("  lib/arm64-v8a:", arm64 or "AUSENTE")
        print("  firma en META-INF:", signed or "AUSENTE")
    if not arm64 or not signed or size_mb < 3:
        print("FALLO HONESTO: el APK no pasa la inspección estructural.")
        return 1

    from shutil import which
    apksigner = which("apksigner")
    if apksigner:
        import subprocess
        r = subprocess.run([apksigner, "verify", "--print-certs", str(OUT_APK_LOCAL)],
                           capture_output=True, text=True, timeout=120)
        print("  apksigner verify:", "OK" if r.returncode == 0 else f"FALLO (rc={r.returncode})")
        for ln in (r.stdout or "").splitlines()[:4]:
            print("   ", ln.strip()[:120])
        if r.returncode != 0:
            print("  stderr:", (r.stderr or "")[:300])
            rc_total = 1
    else:
        print("  apksigner no disponible aquí: firma comprobada solo por estructura ZIP")
        rc_total = 1

    section("5. Instalación y prueba EN EL Redmi A5 (manual — completa y confirma)")
    print("""  [ ] 1. Instala el APK: abre Files -> Descargas/HiperGames/El_Templo_Perdido.apk
         (o desde Termux: termux-open ~/storage/shared/HiperGames/El_Templo_Perdido.apk)
         y acepta 'instalar de origen desconocido' si lo pide.
  [ ] 2. El juego INICIA desde el icono (sin Godot, sin consola).
  [ ] 3. El personaje salta con el control táctil y responde bien.
  [ ] 4. Se ven las estrellas/tesoros recolectables y el marcador del HUD.
  [ ] 5. Hay murciélagos/enemigos moviéndose y quitan vida al tocarlos.
  [ ] 6. Al caer al vacío reaparece (respawn) sin cerrarse.
  [ ] 7. La pantalla de victoria aparece al completar la recolección.

  Confirma los 7 puntos y envíalos junto con la salida completa de este script:
  esa es la evidencia de que hyperGames genera y entrega APKs instalables.""")

    section("RESUMEN")
    ok_auto = rc_total == 0
    print("  pasos automáticos:", "TODOS OK (con evidencia)" if ok_auto else "CON FALLOS")
    print("  pasos manuales (Redmi A5): PENDIENTES de confirmación humana")
    return 0 if ok_auto else 1


if __name__ == "__main__":
    sys.exit(main())
