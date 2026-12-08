"""Runner de regresiones vigente para la ruta directa LLM -> archivos Godot -> motor.

Las suites con fixtures prueban contratos e infraestructura, nunca creatividad real.
La creatividad solo se acepta con un proveedor externo configurado y proyectos
distintos generados sin mocks.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SUITES = [
    "test_godot_agent.py",
    "test_design_contract.py",  # contrato legado aislado; no es ruta activa de generación
    "test_verify.py",
    "test_playtest.py",
    "test_github.py",
    "test_apk.py",
]


def main() -> int:
    failures = []
    for suite in SUITES:
        print(f"\n===== {suite} =====", flush=True)
        result = subprocess.run([sys.executable, str(TESTS / suite)], cwd=TESTS.parent)
        if result.returncode:
            failures.append((suite, result.returncode))
    print("\n===== RESULTADO DE SUITES =====")
    if failures:
        for suite, code in failures:
            print(f"FAIL {suite}: exit={code}")
        return 1
    print(f"PASS {len(SUITES)}/{len(SUITES)} suites. Fixtures no equivalen a generación creativa real.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
