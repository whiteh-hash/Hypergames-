"""Contratos negativos: ningún botón, indicador o recurso sin implementación.

Estas pruebas verifican que DesignDoc rechaza acciones y HUD sin consumidor real.
No prueban creatividad del LLM ni ejecución del motor.
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from hipergames import design  # noqa: E402
from mock_llm import DESIGN_TEMPLE  # noqa: E402

passed = 0
failed = 0


def check(label: str, condition: bool, errors: list[str]) -> None:
    global passed, failed
    if condition:
        passed += 1
        print("PASS", label)
    else:
        failed += 1
        print("FAIL", label, errors)


def base_doc() -> dict:
    return design.normalize(copy.deepcopy(DESIGN_TEMPLE),
                            "test contract", {}, "fixture", 123)


def main() -> int:
    base = base_doc()
    check("fixture base valid", not design.validate(base), design.validate(base))

    d = copy.deepcopy(base)
    d["input"]["actions"].append(
        {"name": "interact", "role": "interact", "keys": ["KEY_E"],
         "touch": {"pos": [900, 600]}})
    errors = design.validate(d)
    check("interact button without GDScript consumer rejected",
          any("sin controlador" in x for x in errors), errors)

    d = copy.deepcopy(base)
    d["input"]["actions"].append(
        {"name": "shoot", "role": "fire", "keys": ["KEY_J"],
         "touch": {"pos": [1100, 600]}})
    errors = design.validate(d)
    check("fire button without player.fire rejected",
          any("player.fire" in x for x in errors), errors)

    d = copy.deepcopy(base)
    d["hud"].append("hp")
    errors = design.validate(d)
    check("HP indicator without player.hp rejected",
          any("hud.hp" in x for x in errors), errors)

    d = copy.deepcopy(base)
    d["entities"] = [x for x in d["entities"] if x["role"] != "collectible"]
    errors = design.validate(d)
    check("score indicator without scoring source rejected",
          any("hud.score" in x for x in errors), errors)

    d = copy.deepcopy(base)
    d["entities"][0]["sfx"] = "nonexistent_sfx"
    errors = design.validate(d)
    check("entity sound without generated AudioStream rejected",
          any("no tiene AudioStream real" in x for x in errors), errors)

    d = copy.deepcopy(base)
    d["capabilities"].append("parallax_2d")
    errors = design.validate(d)
    check("parallax capability without layers rejected",
          any("parallax_2d y parallax" in x for x in errors), errors)

    d = copy.deepcopy(base)
    d["hud"].append("distance")
    errors = design.validate(d)
    check("distance indicator outside auto_run rejected",
          any("hud.distance" in x for x in errors), errors)

    print(f"Design contract: {passed} PASS / {failed} FAIL")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
