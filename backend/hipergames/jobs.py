"""Gestor de jobs: cola, journal persistente, pipeline y streaming.

Cada job escribe su journal en disco (~/.hipergames/jobs/<id>.json) después de
cada cambio: si Termux muere a mitad de build, el estado sobrevive y el job
puede reintentarse sin perder el brief.
"""

from __future__ import annotations

import asyncio
import json
import random
import shutil
import threading
import time
import traceback
from pathlib import Path

from . import builder, config, exporter, models, planner, verify
from .llm import LlmPlanError
from .providers import get_llm_config

LOCK = threading.Lock()

STEPS = [
    ("planning", 15),
    ("generating_assets", 40),
    ("assembling", 70),
    ("verifying", 90),
    ("done", 100),
]


class Job:
    def __init__(self, job_id: str, prompt: str, options: dict, parent_id: str | None = None,
                 brief: dict | None = None):
        self.id = job_id
        self.prompt = prompt
        self.options = options
        self.parent_id = parent_id
        self.brief = brief
        self.status = "queued"
        self.step = "queued"
        self.progress = 0
        self.logs: list[str] = []
        self.error: str | None = None
        self.artifact: str | None = None      # ruta del zip
        self.apk: dict | None = None          # estado de la exportación APK (0.3.4)
        self.verification: dict | None = None
        self.github: dict | None = None       # publicación en GitHub (0.5.0)
        self.created_at = time.time()
        self.updated_at = time.time()
        self._last_log_at = 0.0

    # ------------------------------------------------ journal / snapshot

    def snapshot(self, log_tail: int = 200) -> dict:
        verified = bool(self.verification) and self.verification.get("status") in (
            "ok", "ok_with_warnings")
        return {
            "job_id": self.id,
            "status": self.status,
            "step": self.step,
            "progress": self.progress,
            "logs": self.logs[-log_tail:],
            "error": self.error,
            "parent_id": self.parent_id,
            "artifact_ready": bool(self.artifact),
            "apk": self.apk,
            "apk_ready": bool(self.apk) and self.apk.get("status") == "ok",
            "github": self.github,
            "verification": self.verification,
            "verified": verified,          # False = el motor NO ha validado el proyecto
            "generator": (self.brief or {}).get("meta", {}).get("generator"),
            "capabilities_applied": (self.brief or {}).get("capabilities_applied"),
            "summary": (self.brief or {}).get("summary"),
            "title": (self.brief or {}).get("title"),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def save_journal(self) -> None:
        data = self.snapshot(log_tail=500)
        data["brief"] = self.brief
        data["options"] = self.options
        data["artifact_path"] = self.artifact
        path = config.JOBS_DIR / f"{self.id}.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(path)

    # ------------------------------------------------ logging

    def log(self, message: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {message}"
        with LOCK:
            self.logs.append(line)
            self.updated_at = time.time()
            # Journal throttled: máximo 1 escritura/seg por logs (los cambios de estado escriben siempre)
            if time.time() - self._last_log_at > 1.0:
                self._last_log_at = time.time()
                self.save_journal()
        print(f"[job {self.id}] {message}")

    def set_step(self, step: str, progress: int) -> None:
        with LOCK:
            self.step = step
            self.status = step if step not in ("done", "error") else self.status
            if step == "done":
                self.status = "done"
            self.progress = progress
            self.updated_at = time.time()
            self.save_journal()


class JobManager:
    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}

    # ------------------------------------------------ ciclo de vida

    def load_journal(self) -> None:
        """Al arrancar: recupera jobs del disco; los 'en curso' quedan como error reintentable."""
        config.ensure_dirs()
        for path in sorted(config.JOBS_DIR.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                job = Job(data["job_id"], data.get("prompt", ""), data.get("options", {}),
                          data.get("parent_id"), data.get("brief"))
                job.logs = data.get("logs", [])
                job.artifact = data.get("artifact_path")
                job.verification = data.get("verification")
                job.apk = data.get("apk")
                job.github = data.get("github")
                job.created_at = data.get("created_at", time.time())
                if data.get("status") == "done" and job.artifact and Path(job.artifact).exists():
                    job.status, job.step, job.progress = "done", "done", 100
                else:
                    job.status = "error"
                    job.step = "interrupted"
                    job.error = "El backend se interrumpió durante este job. Puedes reintentarlo."
                    job.progress = 0
                self.jobs[job.id] = job
            except (json.JSONDecodeError, KeyError):
                continue
        if self.jobs:
            print(f"[jobs] {len(self.jobs)} job(s) recuperados del journal")

    def create(self, prompt: str, options: dict, parent_id: str | None = None,
               brief: dict | None = None) -> Job:
        job = Job(models.new_job_id(), prompt, options, parent_id, brief)
        with LOCK:
            self.jobs[job.id] = job
        job.save_journal()
        return job

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def list(self) -> list[dict]:
        return [self.jobs[k].snapshot(log_tail=0) for k in
                sorted(self.jobs, key=lambda j: self.jobs[j].created_at, reverse=True)]

    # ------------------------------------------------ pipeline

    async def run_job(self, job: Job, skip_planning: bool = False) -> None:
        """Pipeline completo en tareas de hilo; el WS/HTTP puede leer mientras corre."""
        try:
            # 1) Planificación
            if skip_planning and job.brief:
                job.log("Refinamiento: brief v%d reutilizado (solo parche de parámetros)"
                        % job.brief["meta"]["version"])
            else:
                job.set_step("planning", 5)
                seed = int(job.options.get("seed") or random.randint(1, 10**9))
                try:
                    job.brief, generator = await asyncio.to_thread(
                        planner.plan, job.prompt, job.options, seed)
                except LlmPlanError as exc:
                    # Honestidad 0.3.2 + directiva anti-templates: sin IA o con IA
                    # caída NO se genera NINGÚN juego (ya no hay modo básico de
                    # plantilla). El error explica exactamente por qué.
                    job.status = "error"
                    job.step = "planning"
                    job.error = (f"El diseño no se pudo completar ({exc.code}): {exc.message} "
                                 "No se ha generado nada: hyperGames no fabrica juegos de "
                                 "plantilla ni disfraza prototipos de creaciones de la IA.")
                    job.log(f"ERROR: diseño no completado ({exc.code}). Nada generado, "
                            "ningún juego de plantilla como rescate.")
                    job.save_journal()
                    print(f"[job {job.id}] LlmPlanError: {exc.code}")
                    return
                cfg = get_llm_config() or {}
                caps = job.brief.get("capabilities") or []
                job.log(f"DesignDoc v3 AUTORADO por la IA "
                        f"({cfg.get('provider_id', '?')}/{cfg.get('model', '?')}): "
                        f"\"{job.brief['title']}\" — experiencia: "
                        f"{job.brief.get('experience') or 'libre'}; entidades: "
                        f"{', '.join(e['id'] for e in job.brief.get('entities') or [])}; "
                        f"victoria: {job.brief.get('rules', {}).get('win', {}).get('type')}; "
                        f"capacidades: {', '.join(caps) if caps else 'núcleo'}; "
                        f"semilla {job.brief['meta']['seed']}"
                        + (f"; {job.brief['meta']['repair_attempts']} reparación(es)"
                           if job.brief["meta"].get("repair_attempts") else ""))
                if job.brief.get("summary"):
                    job.log(f"Diseño: {job.brief['summary']}")
                job.save_journal()

            # 2) Compilación del DesignDoc (CPU-bound, en hilo): componentes genéricos,
    #    no arquetipos. Nada de juegos prefabricados.
            project_dir = config.PROJECTS_DIR / job.id
            job.set_step("generating_assets", 20)
            await asyncio.to_thread(self._stage_build, job, project_dir)

            # 4) Verificación (building -> testing)
            job.set_step("testing", 75)
            report = await asyncio.to_thread(verify.verify_project, str(project_dir), job.log)
            job.verification = report
            job.log(f"Verificación: {report['status']}"
                    + (f" — {report['detail']}" if report.get("detail") else ""))
            if report["status"] == "skipped":
                # Honestidad v0.3.1: sin motor utilizable, el juego NO está validado.
                job.log("AVISO: verificación NO realizada — "
                        + (report.get("detail") or "motor no disponible")
                        + " El proyecto se entrega SIN VERIFICAR por el motor (nadie "
                          "lo ha ejecutado). Instala Godot (comando 'hg godot') y pulsa "
                          "'reintentar' para validarlo de verdad.")
            elif report["status"] == "failed":
                # Honestidad v0.3.3: el motor SÍ corrió y encontró fallos reales.
                # Nunca se disfraza de 'ok con avisos' ni de éxito.
                for err_line in (report.get("errors") or [])[:5]:
                    job.log(f"  fallo detectado por Godot: {err_line}")
                job.log("FALLO DE VERIFICACIÓN: Godot ejecutó el proyecto y detectó errores "
                        "de importación o de ejecución. El ZIP se entrega para revisión, "
                        "pero el proyecto NO está verificado por el motor.")
                # 0.6.1 — BUCLE DE REPARACIÓN TRAS PLAYTEST REAL (directiva:
                # "generar -> verificar con Godot -> ARREGLAR el proyecto, nunca
                # cambiar de plantilla"). Si el juego EJECUTA limpio pero el
                # playtest rechazó expectativas/invariantes, el fallo literal
                # vuelve a la IA para que corrija SU plan y/o parámetros del
                # MISMO diseño. UNA sola vez; si sigue fallando, queda fallado.
                pt = report.get("playtest") or {}
                meta = (job.brief or {}).get("meta") or {}
                engine_clean = not (report.get("errors") or [])
                if (pt.get("status") == "failed" and engine_clean
                        and not meta.get("playtest_repaired")
                        and str(meta.get("generator", "")).startswith("llm")):
                    failures = ["playtest: " + (pt.get("detail") or "")] + [
                        f"PLAYTEST FAIL: {e}" for e in (pt.get("errors") or [])[:4]]
                    job.log("REPARACIÓN TRAS PLAYTEST: el fallo real de Godot vuelve a la "
                            "IA para corregir SU plan de pruebas (mismo juego; nada de "
                            "plantillas ni prototipos de reserva)...")
                    try:
                        repaired = await asyncio.to_thread(
                            planner.repair_after_playtest, job.brief, failures)
                        job.brief = repaired
                        job.log(f"DesignDoc v{repaired['meta']['version']} reparado por la "
                                "IA: mismo juego con plan corregido; recompilando y "
                                "re-verificando con Godot...")
                        shutil.rmtree(project_dir, ignore_errors=True)
                        await asyncio.to_thread(self._stage_build, job, project_dir)
                        job.set_step("testing", 80)
                        report = await asyncio.to_thread(
                            verify.verify_project, str(project_dir), job.log)
                        job.verification = report
                        job.log(f"Verificación (2º intento): {report['status']}"
                                + (f" — {report.get('detail')}" if report.get("detail") else ""))
                        if report["status"] == "failed":
                            for err_line in (report.get("errors") or [])[:5]:
                                job.log(f"  fallo detectado por Godot: {err_line}")
                    except LlmPlanError as exc:
                        job.log(f"La reparación tras playtest no fue posible ({exc.code}): "
                                f"{exc.message} El fallo original queda registrado sin "
                                "disfrazar.")

            # 5) Artefacto
            zip_path = await asyncio.to_thread(builder.zip_project, project_dir,
                                                  config.ARTIFACTS_DIR, job.id)
            job.artifact = str(zip_path)

            # 6) APK instalable (0.3.4): automático si la cadena está lista;
            #    si falta algo, needs_setup con la lista exacta — nunca se finge.
            #    La etapa automática NUNCA descarga plantillas por sorpresa
            #    (descarga única solo vía POST /api/v1/apk/setup, pedido por la app).
            if bool(job.options.get("apk", config.APK_DEFAULT)):
                job.set_step("exporting_apk", 90)
                apk_opts = {**job.options,
                            "apk_download": bool(job.options.get("apk_download", False))}
                apk_state = await asyncio.to_thread(
                    exporter.export_apk, str(project_dir), job.id, apk_opts, job.log)
                job.apk = apk_state
                if apk_state.get("status") == "ok":
                    job.log(f"APK instalable listo: {apk_state['path']} "
                            f"({apk_state.get('size_mb')} MB, arm64={apk_state.get('arm64')}, "
                            f"firma={apk_state.get('verified_by')})")
                elif apk_state.get("status") == "needs_setup":
                    job.log("APK no generado — cadena de compilación pendiente: "
                            + (apk_state.get("detail") or "")
                            + " La preparación automática es POST /api/v1/apk/setup (una vez).")
                elif apk_state.get("status") == "skipped":
                    job.log("APK no generado: " + (apk_state.get("detail") or ""))
                else:
                    for err in (apk_state.get("errors") or [])[:5]:
                        job.log(f"  fallo APK: {err}")
                    job.log("FALLO DE EXPORTACIÓN APK: el proyecto Godot está entregado, "
                            "pero el APK no se pudo producir (ver 'apk.errors').")

            job.set_step("done", 100)
            verificado = report.get("status") in ("ok", "ok_with_warnings")
            cierre = ("VERIFICADO por el motor Godot. ¡A jugar!" if verificado
                      else "FALLO DE VERIFICACIÓN: proyecto NO verificado "
                           "(entregado sin validar)." if report.get("status") == "failed"
                      else "SIN VERIFICAR (motor no disponible).")
            job.log(f"Listo: artefacto {zip_path.name} ({zip_path.stat().st_size // 1024} KB) — "
                    + cierre)
            job.save_journal()

        except Exception as exc:  # noqa: BLE001 — el pipeline captura TODO y explica
            job.status = "error"
            job.step = "error"
            job.error = f"{type(exc).__name__}: {exc}"
            job.logs.append(f"[{time.strftime('%H:%M:%S')}] ERROR en paso '{job.step}': {exc}")
            job.logs.append(f"[{time.strftime('%H:%M:%S')}] Detalle: "
                            + traceback.format_exc(limit=3).replace("\n", " | ")[:400])
            job.save_journal()
            print(f"[job {job.id}] ERROR: {exc}")

    def _stage_build(self, job: Job, project_dir: Path) -> None:
        """Etapa de assets + ensamblaje en un solo hilo (comparten layout)."""
        project_dir.mkdir(parents=True, exist_ok=True)
        builder.build_project(job.brief, project_dir, job.log)
        job.set_step("building", 45)

    # ------------------------------------------------ refinamiento

    def refine(self, job: Job, prompt: str) -> Job:
        if not job.brief:
            raise ValueError("Este job no tiene brief todavía; espera a que termine.")
        new_brief, method = planner.refine_patch(job.brief, prompt)
        child = self.create(prompt=prompt, options=job.options, parent_id=job.id,
                            brief=new_brief)
        child.log(f"Refinamiento vía '{method}': \"{prompt}\" -> spec v{new_brief['meta']['version']}")
        return child

    # ------------------------------------------------ reintento

    def retry(self, job: Job) -> Job:
        # Honestidad v0.3.3: un reintento parte de CERO. Si el job anterior tenía
        # una verificación (o un artefacto) antiguo, conservarlo haría que el
        # snapshot dijera verified=true de un intento previo mientras re-corre.
        job.status = "queued"
        job.step = "queued"
        job.progress = 0
        job.error = None
        job.verification = None
        job.artifact = None
        job.apk = None
        job.github = None
        job.save_journal()
        return job


manager = JobManager()
