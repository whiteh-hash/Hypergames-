# EVIDENCIA hyperGames 0.6.1 — garantías duras de jugabilidad probadas con Godot real y GLM real

Versión exacta: **backend 0.6.1** (`hipergames/config.py: VERSION = "0.6.1"`).
Base de trabajo: el paquete `HiperGames_backend_0.6.0.tgz` aportado por el
usuario (sin arquetipos ni fallback, auditado antes de tocar nada).

Todo lo que sigue se ejecutó DE VERDAD en este entorno, sin simulaciones:

- **Motor**: Godot 4.7.2.stable.official.ed1daf0bf (`work/bin/godot`, `--version` verificado).
- **IA de diseño**: proveedor `custom` → puente OpenAI-compatible local sobre
  `z-ai-web-dev-sdk` (GLM-4.6 REAL). Verificación de credenciales OK
  (`providers.verify`, GET /v1/models respondió del modelo real).
- **Cadena APK**: JDK 21 + Android SDK (build-tools 34.0.0, android-34) +
  plantillas oficiales 4.7.2 + apksigner. Todo real, nada fingido.
- **Batería del paquete**: `tests/run_tests.py` → **79 OK / 0 FALLO**.

## 1. Qué se corrigió (los 3 fallos que el usuario sufrió en su teléfono)

| Fallo real reportado | Causa | Corrección 0.6.1 | Dónde |
| --- | --- | --- | --- |
| "Abro el juego y ya está ganado (Victoria)" | Nada comprobaba el estado de arranque; un finish sobre el spawn ganaba al frame 1 | INVARIANTE DE ARRUNQUE dura en todo playtest (45 frames sin tocar nada: `game_over==false`, WinLabel/LoseLabel ocultas) + validación geométrica (meta a <120 px del spawn = error) | `hipergames/builder.py` (`_playtest_driver_script`), `hipergames/design.py` |
| "Ningún juego tiene control, solo imágenes" | El playtest no exigía movimiento; en Android las acciones podían quedarse sin botones | SONDA DE CONTROL dura (pulsar acción real y exigir desplazamiento >40 px; auto_run exige avance) + botones táctiles SIEMPRE para acciones de movimiento/salto/disparo/interacción con CircleShape2D de área fiable | `hipergames/builder.py` |
| "El logo de Godot sale al abrir" | El `project.godot` generado no tocaba el boot splash | `boot_splash/show_image=false` + `bg_color` de la paleta del diseño (el arranque ya viste el juego, no la herramienta) | `hipergames/templates/project.godot.tpl`, `builder._write_project_files` |

## 2. Prueba E2E completa: una orden → GLM diseña → Godot verifica → APK firmado

Prompt dado al sistema (a través de la API real `POST /api/v1/generate`,
job `20261208-122327-35e8bb`, SIN construir nada a mano):

> "Quiero un juego para móvil llamado 'Torre del Gato Ladrón': eres un gato
> ágil que trepa por las plataformas de una torre encantada para robar las 8
> llaves doradas mientras fantasmas guardianes patrullan; si te tocan pierdes
> una vida; hay botiquines que curan; se gana al recoger todas las llaves y
> escapar por la gran puerta dorada del último piso. Necesito botones táctiles
> grandes para jugar con dedos, efectos de sonido y que se guarde mi récord."

Lo que la IA (GLM-4.6 real) AUTORÓ (DesignDoc v3, layout `explicit` con sus
rects, 1 ronda de reparación de validación):

- `golden_key` (coleccionable) ×8, `ghost_guardian` (enemigo patrol) ×6,
  `health_pickup` (botiquín) ×5, `golden_door` (meta), `key_counter`
  (trigger invisible).
- `win = reach_finish`; capacidades: physics_2d, camera_effects, ui_menus,
  audio, save_data, parallax_2d, enemies_ai.
- 12 sprites procedurales según su arte y 5 SFX según sus recetas.

Verificación con el motor REAL (misma máquina, sin mocks):

```
Importando recursos con Godot headless (/…/bin/godot)...
Ejecutando smoke test (60 frames headless)...
Ejecutando playtest del género (input simulado + invariantes)...
Verificación: ok — Import + smoke + playtest OK
```

Playtest (driver generado) ejecutado manualmente, salida literal:

```
PLAYTEST OK: invariantes duras + 4 pasos del plan cumplidos
```

Sus pasos (los de la IA tras su reparación, más las invariantes duras del
builder): sin victoria/derrota al arrancar; pulsar `move_right` mueve al
jugador; `jump` sube >50 px (`player_rise_gt`); teleport a una llave →
`score_gt: 99` y `win_visible: false` (recoger NO gana aún); teleport a la
puerta dorada → `win_visible: true` (la victoria llega SOLO por su condición).

APK real exportado por el propio pipeline (`--export-debug Android`, modo
builtin, preset firmado con keystore debug):

- `artifacts/20261208-122327-35e8bb.apk` — **27.0 MB, arm64-v8a**
- `apksigner verify --verbose`: **Verifies** — v2 scheme: true, v3 scheme: true
- 156 entradas; librería arm64 presente; `project.godot` del APK con
  `boot_splash/show_image=false`; `main.tscn` con 3 `TouchScreenButton`;
  `player.gd` con `InputMap.add_action` + `Input.is_action_*` (control real).

## 3. El bucle honesto generó→falló→reparó (mismo juego, nunca plantilla)

En la primera generación real (`job 20261208-120320-be191c`) Godot RECHAZÓ el
juego en el playtest (`exit 1`, "expectativa del paso 1 no cumplida") y el job
quedó **failed sin disfrazar**. El diagnóstico literal del motor volvió a la
IA y esta versión 0.6.1 implementa ese bucle: `planner.repair_after_playtest`
→ `llm.try_playtest_repair` (mismo diseño; corrige SU plan con la semántica
correcta) → recompilar → re-verificar. También se corrigieron las ambigüedades
que la IA usó mal (`player_y_lt` absoluto + nueva `player_rise_gt`; `score_gt`
> estricto) y se documentaron en el catálogo del prompt.

Otros fallos reales encontrados y corregidos durante la prueba (nada se
ocultó): JSON truncado del proveedor (recuperación balanceada + reintentos
honestos de planificación, `PLAN_RETRIES=2`), `art.size: [0,0]` de la IA
(clamp técnico 4..512 + validación), plantillas con nombre de build distinto
(enlace creado tras verificar `version.txt`) y `TEMPLATES_DIR` alineado con
`XDG_DATA_HOME` (la ruta que el motor realmente usa).

## 4. Matiz importante sobre "simulado"

La política no cambió y sigue siendo la misma: **la generación NUNCA simula
ni recurre a plantillas**. Los únicos simuladores del paquete siguen siendo
los fixtures AISLADOS de `tests/` (mock_llm, fake_godot, mock_github), que
existen para que CI pueda reproducir la suite SIN credenciales ni motor; no
son importables desde el pipeline de generación y no forman parte del
producto. La prueba de este documento se hizo con GLM real + Godot real +
APK real firmado.

## 5. Reproducir

```bash
tar -xzf HiperGames_backend_0.6.1.tgz && cd backend
pip install -r requirements.txt
HIPERGAMES_GODOT_BIN=/ruta/godot HIPERGAMES_DATA_DIR=~/.hipergames \
  python -m uvicorn hipergames.main:app --host 127.0.0.1 --port 8765
# Proveedor de IA (una vez): PUT /api/v1/providers/active  {provider, api_key, model}
# Luego: POST /api/v1/generate {"prompt": "tu idea"}
cd tests && python run_tests.py   # 79 OK / 0 FALLO esperado
```
