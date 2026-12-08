"""Pruebas de la etapa de playtest (1.0) con el Godot simulado.

La etapa de playtest NO cambia la política 0.3.3, la EXTIENDE:
  - proyecto sin driver de playtest (0.3.x)  -> igual que siempre (ok)
  - driver ok                                -> verificación ok con playtest ok
  - driver con exit != 0                     -> failed (FALLO DE PLAYTEST)
  - driver con SCRIPT ERROR                  -> failed
  - driver colgado                           -> failed (timeout)

Ejecutar:  python3 tests/test_playtest.py   (después de test_verify.py)
"""
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hipergames import config, verify  # noqa: E402

passed, failed = [], []


def check(name, cond, extra=""):
    (passed if cond else failed).append(name)
    print(("  PASS " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))


FAKE = Path(__file__).resolve().parent / "fake_godot.py"


def make_env(tmp: str, with_driver: bool = True):
    fake = Path(tempfile.mkdtemp(prefix="fakebin_", dir=tmp)) / "godot"
    fake.write_text(f"#!/bin/sh\nexec {sys.executable} {FAKE} \"$@\"\n")
    fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    proj = Path(tempfile.mkdtemp(prefix="proj_", dir=tmp))
    (proj / "project.godot").write_text("config_version=5\n[application]\n", encoding="utf-8")
    if with_driver:
        (proj / "tests").mkdir(exist_ok=True)
        (proj / "tests" / "playtest.gd").write_text("extends SceneTree\n", encoding="utf-8")
    return str(fake), str(proj)


def run_case(name, env, with_driver, expect_status, playtest_expect, timeout=None):
    tmp = tempfile.mkdtemp(prefix="hg_pt_")
    fake, proj = make_env(tmp, with_driver=with_driver)
    old_bin, old_pt = config.GODOT_BIN, verify.PLAYTEST_TIMEOUT_S
    try:
        config.GODOT_BIN = fake          # config lo lee en runtime desde el módulo
        if timeout:
            verify.PLAYTEST_TIMEOUT_S = timeout
        rep = verify.verify_project(proj)
    finally:
        config.GODOT_BIN = old_bin
        verify.PLAYTEST_TIMEOUT_S = old_pt
    pt = rep.get("playtest") or {}
    check(name, rep["status"] == expect_status and pt.get("status") == playtest_expect,
          f"status={rep['status']} playtest={pt.get('status')} detail={rep.get('detail')}")
    return rep, pt


def main():
    cases = [
        ("sin driver (0.3.x): igual que siempre + playtest skipped", {}, False, "ok", "skipped", None),
        ("driver ok: verificación ok + playtest ok", {"FAKE_PLAYTEST": "ok"},
         True, "ok", "ok", None),
        ("driver exit 1: failed (FALLO DE PLAYTEST)", {"FAKE_PLAYTEST": "fail"},
         True, "failed", "failed", None),
        ("driver con SCRIPT ERROR: failed", {"FAKE_PLAYTEST": "script_error"},
         True, "failed", "failed", None),
        ("driver colgado: failed por timeout", {"FAKE_PLAYTEST": "hang"},
         True, "failed", "failed", 2),
    ]
    for name, env, with_driver, expect, pt_expect, to in cases:
        for k, v in env.items():
            os.environ[k] = v
        try:
            rep, pt = run_case(name, env, with_driver, expect, pt_expect, timeout=to)
        finally:
            for k in env:
                os.environ.pop(k, None)
        if expect == "failed" and pt_expect == "failed":
            check(f"evidencia en el informe: {name[:40]}...",
                  bool(rep.get("detail")), rep.get("detail") or "")

    # Umbral: un playtest fallido NUNCA deja verified=true en el snapshot del job
    from hipergames import builder, design, jobs
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mock_llm import DESIGN_TEMPLE as MOCK_DESIGN
    os.environ["FAKE_PLAYTEST"] = "fail"
    tmp = tempfile.mkdtemp(prefix="hg_pt_e2e_")
    config.DATA_DIR = Path(tmp)
    config.ensure_dirs()
    fake, proj = make_env(tmp)
    config.GODOT_BIN = fake
    spec = design.normalize(MOCK_DESIGN, "plataformas de prueba", {}, "llm", 1)
    assert not design.validate(spec), design.validate(spec)
    mgr = jobs.JobManager()
    job = mgr.create("plataformas de prueba", {})
    job.brief = spec
    mgr._stage_build(job, Path(proj))
    rep = verify.verify_project(proj)
    job.verification = rep
    snap = job.snapshot()
    check("UMBRAL: playtest fallido -> verified=False en el snapshot del job",
          rep["status"] == "failed" and snap["verified"] is False,
          f"verified={snap['verified']} status={rep['status']}")
    os.environ.pop("FAKE_PLAYTEST", None)
    config.GODOT_BIN = None

    print(f"\n===== PLAYTEST: {len(passed)} OK / {len(failed)} FALLO =====")
    if failed:
        print("FALLO: " + "; ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
