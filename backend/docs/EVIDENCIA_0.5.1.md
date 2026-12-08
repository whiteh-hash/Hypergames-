# EVIDENCIA hyperGames 0.5.1 — validación con Godot REAL y APK real

Versión exacta: **backend 0.5.1** (`hipergames/config.py: VERSION = "0.5.1"`).
Paquete base: 0.5.0. Regla aplicada: NADA se declara terminado sin evidencia
reproducible, y se distingue SIEMPRE entre pruebas ejecutadas directamente con
componentes REALES, pruebas automatizadas y pruebas SIMULADAS (fake_godot /
mock GitHub / mock LLM).

## 1. Qué tiene de nuevo este incremento

El backend 0.5.0 se auditó **ejecutando el motor real** (Godot
4.7.2.stable.official.ed1daf0bf, la MISMA versión numérica que la compilación
Termux del Redmi A5 "4.7.2.stable.termux") sobre los proyectos de los 3
arquetipos. El motor real encontró defectos que `fake_godot.py` (que valida la
POLÍTICA del pipeline, no el parseo del motor) nunca pudo ver. Todos corregidos:

| # | Defecto real encontrado por Godot 4.7.2 | Corrección |
| --- | --- | --- |
| 1 | `Parse Error: Function "call_group()" not found in base self` (player.gd) | `get_tree().call_group("game", "player_died")` |
| 2 | `Parse Error: Cannot infer the type of "omega"` (bat.gd) | `maxf(move_range, 1.0)` en lugar de `max(...)` |
| 3 | `Parse Error: Cannot infer the type of "to_target"` (shooter.gd arena) | cast tipado `players[0] as Node2D` + guard de null |
| 4 | `Parent path './Main' for node 'X' has vanished` → TODOS los nodos de arena/runner se descartaban al instanciar (HUD ausente, `null instance` en cascada) | `SceneWriter` mapea los paths al formato real .tscn: raíz → `parent="."`, hijos → ruta relativa SIN el nombre de la raíz |
| 5 | `res://scripts/shake_camera.gd` referenciado en la escena runner pero NUNCA escrito | se escribe cuando `camera_effects` está aplicada |
| 6 | `ERROR: Condition "p_position > length" is true` (file_access_memory.cpp:101) durante el import, solo con los WAV de chunk `data` impar | SFX a **PCM 16-bit** (chunk siempre par) + frames redondeados a par; reproducido con proyecto mínimo de 1 WAV → defecto del importador de Godot 4.7.2, no del generador |
| 7 | Playtest runner: "el salto no responde al input" con el salto FUNCIONANDO | el `just_pressed` del motor aterriza 1 frame después de `action_press`: el driver espera a estar en suelo y mantiene el input el tiempo del vuelo |
| 8 | `ERROR: 1 resources still in use at exit` + leaks ObjectDB al terminar el playtest | los drivers liberan la escena (`free()`) y paran los AudioStreamPlayer antes de `quit()` + 10 frames de margen al hilo de mezcla |
| 9 | `Either Debug Keystore, Debug User AND Debug Password settings must be configured...` (verificado contra el fuente real `platform/android/export/export_plugin.cpp` de la tag 4.7.2-stable: la opción se llama `keystore/debug_password`, no `debug_pass`) | el preset lleva AMBOS nombres (compatibilidad con compilaciones antiguas) |
| 10 | `ETC2/ASTC texture compression is required for Android export` | `textures/vram_compression/import_etc2_astc=true` en `project.godot.tpl` |
| 11 | La URL de descarga del .tpz construida con PUNTO (`Godot_v4.7.2.stable_...`) daría 404: GitHub publica con GUION (`Godot_v4.7.2-stable_export_templates.tpz`) | URL corregida + reintento con ambos nombres |
| 12 | `Invalid Android SDK path... Missing 'platform-tools'` | documentado: el SDK necesita `platform-tools`; instalado y comprobado en la cadena real |

Además: `find_aapt2()` examina también los build-tools del SDK (en escritorio
es el AAPT2 válido; en Termux el mismo binario glibc se detecta y se documenta
como incompatible), y `tests/test_apk_device.py` ya no produce un traceback
crudo fuera del dispositivo: sale con código 2 y mensaje "OMITIDA (requiere el
dispositivo)".

## 2. Suites: resultado y código de salida (todas ejecutadas)

Entorno: sandbox x86_64 (Debian), Python 3.12, sin backend de producción
encendido. Cada suite se ejecutó INDIVIDUALMENTE y después la suite completa,
antes y después de los cambios (regresión).

| Suite | Comando | Resultado | exit |
| --- | --- | --- | --- |
| Integración E2E HTTP (0.3.x + géneros + capacidades + reparación + GitHub + APK) | `python3 tests/run_tests.py` | **78 OK / 0 FALLO** (+30 de test_apk.py incluidos) | 0 |
| Verificación estricta 0.3.3 (sin cambios) | `python3 tests/test_verify.py` | **30 OK / 0 FALLO** | 0 |
| Playtest por género (pipeline con Godot simulado) | `python3 tests/test_playtest.py` | **9 OK / 0 FALLO** | 0 |
| GitHub PAT/Git Database API/Actions (mock) | `python3 tests/test_github.py` | **19 OK / 0 FALLO** | 0 |
| Cadena APK simulada (0.3.4, sin cambios) | `python3 tests/test_apk.py` | **30 OK / 0 FALLO** | 0 |
| Cadena REAL en dispositivo | `python3 tests/test_apk_device.py` | **OMITIDA (exit 2)** fuera de Termux — requiere el Redmi A5; mensaje en claro, sin traceback | 2 |

Nota sobre el «bloqueo» reportado en `tests/test_apk.py`: en este entorno NO
se ha reproducido (dos ejecuciones consecutivas limpias, 30/30, exit 0, 25 s).
Lo que sí se encontró y corrigió fue un defecto REAL en el vecino
`test_apk_device.py` (URLError sin capturar → traceback crudo). Si el bloqueo
reaparece en otro entorno, el punto sospechoso documentado es el timeout de
2400 s de la exportación; sin reproducibilidad no se ha tocado ninguna prueba
del paquete para "conseguir verdes" (cero pruebas eliminadas o debilitadas).

**Instalación desde paquete limpio**: `tar czf` del backend 0.5.1 → extraer en
directorio vacío → las 5 suites re-ejecutadas desde ahí: 78/0, 30/0, 9/0,
19/0, exit 0/0/0/0 + exit 2 (device, omitida). ✓

## 3. Pruebas con el motor Godot REAL (NO fake_godot)

Motor: `Godot_v4.7.2-stable_linux.x86_64` oficial
(`godot --version` → `4.7.2.stable.official.ed1daf0bf`). Cada proyecto generado
(determinista, uno por género) pasó la MISMA cadena que el backend usa:

```
godot --headless --path <proyecto> --import        (importación real)
godot --headless --path <proyecto> --quit-after 60 (smoke test real)
godot --headless --path <proyecto> -s res://tests/playtest.gd (input simulado + invariantes)
```

| Género | import | smoke | playtest | Invariantes comprobadas |
| --- | --- | --- | --- | --- |
| platformer («El Templo Perdido») | exit 0, sin errores | exit 0 | exit 0 `PLAYTEST OK: movimiento si, salto si, coleccionables si` | movimiento con input, salto con input, **recolección REAL** (teletransporte sobre la estrella → colisión → score incrementa) |
| topdown_arena | exit 0, sin errores | exit 0 | exit 0 `PLAYTEST OK: movimiento si, disparo si, oleadas si` | movimiento 8 direcciones, disparo (grupo bullet), oleadas (grupo enemy) |
| runner | exit 0, sin errores | exit 0 | exit 0 `PLAYTEST OK: auto si, salto si, monedas si, obstáculos si` | auto-run, salto (y doble salto disponible vía MAX_JUMPS), obstáculos y monedas presentes |

Guion reproducible INCLUIDO en el paquete: `tests/real_godot_check.py`
(usa `HIPERGAMES_GODOT_BIN` o el `godot` del PATH; listo para Termux).

## 4. Exportación APK REAL (no simulada): 3 APKs compilados

Componentes reales usados en el sandbox x86_64:

- Godot **4.7.2.stable.official.ed1daf0bf** (binario oficial)
- Plantillas oficiales de la release **4.7.2-stable** de GitHub
  (`Godot_v4.7.2-stable_export_templates.tpz` → `android_debug.apk` 121 MB,
  `android_release.apk` 100 MB, `android_source.zip` 204 MB, `version.txt`
  = 4.7.2.stable) — el backend creó el ENLACE
  `4.7.2.stable.official.ed1daf0bf -> 4.7.2.stable` automáticamente
  (mecanismo 0.3.4, verificado aquí con el motor real)
- Android SDK: build-tools **34.0.0** (aapt2 2.19-10229193, apksigner 0.9,
  zipalign) + platforms/android-34 + platform-tools (adb)
- JDK 21 (keytool → keystore debug persistente `debug.keystore`)
- Modo **builtin**: `godot --headless --export-debug Android`

| APK | Estado backend | Tamaño | arm64-v8a | Estructura | apksigner verify (real) |
| --- | --- | --- | --- | --- | --- |
| `El_Templo_platformer.apk` | ok | 27,0 MB | `libc++_shared.so`, `libgodot_android.so` | manifest + dex ✓ | rc=0, `CN=HiperGames Debug` |
| `El_Templo_topdown_arena.apk` | ok | 27,0 MB | ✓ | ✓ | rc=0 |
| `El_Templo_runner.apk` | ok | 27,0 MB | ✓ | ✓ | rc=0 |

Contenido diferenciado por género (comprobado DENTRO de cada APK):

- platformer: `bat.png`, `star.png`, `ground_*.png` (layout de plataformas)
- arena: `shooter.png`, `chaser.png`, `health.png`, script `player_arena`
- runner: `coin.png`, `finish.png`, `hills.png` (parallax), script `player_runner`

Cada APK llevó además el certificado del proyecto «El Templo Perdido» generado
y verificado en la misma ejecución (verificación `ok`: import + smoke +
playtest) ANTES de exportar. Guion reproducible INCLUIDO en el paquete:
`tests/real_apk_export.py <platformer|topdown_arena|runner>` (usa las
variables HIPERGAMES_* habituales; en Termux las rutas por defecto ya valen).

## 5. Controles táctiles (evidencia estructural automatizada)

`TouchScreenButton` mapeados a las MISMAS acciones que consumen las mecánicas
(los drivers de playtest prueban esas acciones con `Input.action_press`; el
toque físico dispara la misma acción):

| Género | TouchScreenButton | Acciones |
| --- | --- | --- |
| platformer | 3 (izq, der, salto ×2 mitades) | ui_left, ui_right, ui_accept |
| topdown_arena | 5 (d-pad + disparo) | ui_left, ui_right, ui_up, ui_down, ui_select |
| runner | 2 (salto en las 2 mitades) | ui_accept, ui_select |

**NO se ha afirmado** que el toque funcione en la pantalla del Redmi A5: eso
requiere la prueba física (paso 5 de `test_apk_device.py`).

## 6. Clasificación honesta de las pruebas de este incremento

- **Ejecutadas por mí, con componentes REALES**: suites §2 (Python reales),
  cadena Godot real §3, exportación APK real §4 con apksigner real,
  instalación desde paquete limpio.
- **Automatizadas con simulación (identificadas como tales)**: todo el bloque
  de suites `fake_godot.py` (política de verificación 0.3.3, estados APK,
  overrides AAPT2), `mock_llm.py` (bucle IA → validador → reparación) y
  `mock_github.py` (Git Database API y Actions). Estas suites validan la
  LÓGICA del backend, no el motor ni GitHub reales.
- **No ejecutadas (requieren el dispositivo o el usuario)**: instalar/jugar
  los APKs en el Redmi A5, controles táctiles en pantalla real,
  `test_apk_device.py` completo, GitHub con cuenta real y PAT real,
  workflow_dispatch con Actions real.

## 7. Limitaciones pendientes (honestas)

1. **Prueba física en el Redmi A5**: instalar los APKs del §4, iniciar cada
   juego desde el icono, controles táctiles, sonido — confirmación humana.
2. **Godot Termux compilado**: la cadena real se demostró con el binario
   OFICIAL x86_64; el motor `4.7.2.stable.termux` del teléfono usa el MISMO
   mecanismo de plantillas (ruta + sufijo de build), pero la primera export
   real en el teléfono debe ejecutarse con `hg apk` / `test_apk_device.py`.
3. **Descarga del .tpz en el teléfono** (~1,2 GB): la URL corregida se validó
   por nombre exacto de asset contra la release real 4.7.2-stable de GitHub;
   la descarga completa dentro de Termux queda pendiente.
4. **Modo gradle real** (AAB, plugins): el override AAPT2 está probado con la
   suite simulada; un build Gradle real requiere más RAM de la que se puede
   garantizar en este sandbox.
5. **IA real (LLM) y GitHub real**: las suites usan mocks; con credenciales
   reales la primera llamada de red real queda por hacer en el dispositivo.
6. **Guardado de récords**: el código ConfigFile está en las escenas y se
   ejecuta al ganar/perder; su verificación automatizada completa (partida
   ganada → archivo user:// persistido) no está en los playtests actuales.

## 8. Instrucciones mínimas para la prueba física (Redmi A5)

```bash
# en Termux, con el paquete 0.5.1 instalado:
cd ~/hipergames/backend
bash install_termux.sh && hg start
# 1) copiar un APK de evidencia a Descargas y abrirlo (instalar con
#    "origen desconocido"), o exportar uno nuevo en el teléfono:
python3 tests/test_apk_device.py     # doctor → setup → generar → APK → checklist
```

Checklist humano (el script lo imprime al final):

1. El APK instala desde Files/Descargas sin error.
2. El juego INICIA desde el icono (sin consola, sin Godot Editor).
3. El personaje responde a los controles táctiles (mover/saltar/disparar).
4. Se ven el HUD y los coleccionables del género.
5. Los enemigos/obstáculos actúan y quitan vida al contacto.
6. El juego no se cierra al morir (respawn / game over controlado).
7. La pantalla de victoria/derrota aparece cuando corresponde.

Enviar la salida completa de `test_apk_device.py` + la confirmación de la
lista: esa es la evidencia de dispositivo que este paquete NO puede fabricar.
