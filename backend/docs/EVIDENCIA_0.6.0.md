# EVIDENCIA hyperGames 0.6.0 — eliminación de templates y juegos simulados

Versión exacta: **backend 0.6.0** (`hipergames/config.py: VERSION = "0.6.0"`).
Paquete base: 0.5.1. Directiva aplicada: «una fábrica de videojuegos, no una
fábrica de templates». Nada de lo que sigue es una simulación presentada como
real: cada afirmación tiene su prueba y cada limitación queda listada.

## 1. Inventario de templates y sistemas simulados ELIMINADOS

Auditoría previa (grep completo del backend): ~2.264 líneas de ensambladores
prefabricados + 9 plantillas .gd.tpl de juegos + los packs de sprites y SFX
por género. Todo esto se eliminó DEL CÓDIGO, no se ocultó:

| Sistema prefabricado | Archivos eliminados |
| --- | --- |
| Juego platformer prefabricado (0.3.x) | `hipergames/assemble.py` (380 líneas), `hipergames/templates/{player,bat,star,main,playtest}.gd.tpl`, `hipergames/sprites.py` (211 líneas, con la silueta «estilo ninja» en su línea 77) |
| Juego arena prefabricado (0.5) | `hipergames/archetypes/topdown_arena/{assemble,layout,sprites}.py` + sus 10 .gd.tpl |
| Juego runner prefabricado (0.5) | `hipergames/archetypes/runner/{assemble,layout,sprites}.py` + sus 6 .gd.tpl |
| Dispatcher de arquetipos | `hipergames/archetypes/` (paquete entero, incl. `common.py`; sus helpers genéricos viven ahora en `builder.py`) |
| Fallback que fabricaba juegos sin IA | `planner.fallback_plan()` + los parches deterministas de `refine_patch()` + `models.ensure_brief/normalize_spec/validate_spec/detect_genre` + `DIFFICULTY_PRESETS` |
| Presets de SFX por género | `audio_gen.SFX_PLATFORMER / SFX_ARENA / SFX_RUNNER` |
| Prompt que encasillaba la IA | `llm.SYSTEM_PROMPT` de GameSpec v2 («genre: platformer \| topdown_arena \| runner», parámetros de plantilla) |

El «template tipo Ninja» rechazado: era la silueta fija de jugador
(`sprites.py:77`, «Silueta de personaje (estilo ninja)») usada en TODOS los
juegos + `GENRE_HINTS` con "ninja" como palabra clave de género. Ambos
eliminados; el jugador ahora es una FORMA procedural elegida por la IA en su
`art` (shapes genéricas, sin branding).

**Restos verificables**: `grep -rniE "ninja|fallback_plan|normalize_spec|archetypes|SUPPORTED_GENRES" hipergames/*.py` → 0 resultados en el código de
generación (solo quedan menciones en comentarios históricos de docs).

## 2. Archivos modificados o eliminados

Eliminados: `assemble.py`, `sprites.py`, `archetypes/` (12 archivos), 5 .gd.tpl
de juego, presets de SFX por género.
Nuevos: `hipergames/design.py` (DesignDoc v3: normaliza + valida con errores
reales), `hipergames/builder.py` (compilador de diseños: SceneWriter genérico,
componentes, generadores de nivel, arte por forma, driver de playtest), 
`hipergames/referencias.py` (catálogo descriptivo SIN generación).
Reescritos: `llm.py` (prompt de diseñadora libre + catálogo de componentes),
`planner.py` (plan IA-only, sin IA no se genera nada), `models.py` (recortado
a peticiones HTTP + paletas), `capacidades.py` (`usable_ids()` sin géneros),
`audio_gen.py` (recetas técnicas genéricas), `jobs.py` (builder + mensajes
honestos), `main.py` (/api/v1/genres → referencias informativas con
`generacion_libre: true`), `config.py` (0.6.0).
Herramientas conservadas (no son juegos): verificación estricta 0.3.3,
exportación APK 0.3.4/0.5.1, GitHub 0.5.0, proveedores 0.3.0, fake_godot y los
fixtures de pruebas.

## 3. El nuevo flujo de generación

1. El usuario describe su idea (prompt libre).
2. La IA recibe: la idea + referencias de estilo SOLO como inspiración +
   catálogo de COMPONENTES TÉCNICOS + catálogo REAL de capacidades Godot.
3. La IA AUTORA un **DesignDoc v3**: experiencia en sus palabras, acciones de
   entrada, jugador (modo de movimiento y parámetros), entidades (con
   comportamientos o GDSCRIPT PROPIO suyo para trigger/prop), reglas de
   victoria/derrota, nivel (herramienta de layout elegida + parámetros, o
   rects LITERALES suyos), arte por forma y paleta, audio por receta o
   parámetros, HUD, parallax y **el plan de pruebas**.
4. `design.validate()` rechaza cualquier decisión de diseño ausente
   (entidades vacías, sin regla de victoria, trigger sin posiciones, shapes
   desconocidas...) y los errores REALES vuelven a la IA (máx. 3 reparaciones).
5. `builder.build_project()` compila ese documento en un proyecto Godot 4 con
   componentes técnicos genéricos. El backend NO contiene ningún juego.
6. Godot REAL importa, ejecuta (smoke) y corre el playtest GENERADO desde el
   plan de pruebas de la IA. Cualquier ERROR = fallo honesto (política 0.3.3).
7. Sin proveedor de IA: NO se genera nada (ya no existe el rescate por
   plantilla). Con IA caída: error honesto, nada en silencio (0.3.2).
8. La exportación APK no cambia: solo se exporta lo que pasó verificación.

## 4. Pruebas ejecutadas y resultados

| Suite | Resultado | exit |
| --- | --- | --- |
| `run_tests.py` (integración completa, incluye test_apk) | **79 OK / 0 FALLO** | 0 |
| `test_verify.py` (política estricta 0.3.3) | 30 OK / 0 FALLO | 0 |
| `test_playtest.py` | 9 OK / 0 FALLO | 0 |
| `test_github.py` | 19 OK / 0 FALLO | 0 |
| `test_apk.py` (cadena APK) | 30 OK / 0 FALLO | 0 |
| `test_apk_device.py` | OMITIDA honesta (requiere el teléfono) | 2 |

Comprobaciones NUEVAS de anti-template en la suite (sustituyen a las antiguas
del modo determinista, que quedaban obsoletas por diseño — ninguna prueba se
debilitó): «sin IA -> job ERROR (NUNCA un juego de plantilla como rescate)»,
«arena/runner sin IA: job ERROR honesto, cero juegos prefabricados», «puzle
SIN arquetipo: job done + DesignDoc con GDScript autoral», «la puerta y las
palancas son código de la IA, no del backend», «catálogo de géneros:
referencias de estilo (no plantillas) + generación libre».

## 5. Evidencia de que la generación ya no usa juegos prefabricados

Con Godot **REAL** 4.7.2.stable.official (guion reproducible
`scripts/anti_template_e2e.py`; en el paquete: `tests/real_godot_check.py` y
`tests/real_apk_export.py`): el prompt → IA → builder → import + smoke +
playtest de CUATRO experiencias estructuralmente distintas:

| Experiencia | Verificación Godot real | Playtest (plan de la IA) |
| --- | --- | --- |
| plataformas de recolección nocturna | ok | ok (movimiento, salto, recolección real) |
| arena de oleadas neón | ok | ok (disparo → grupo bullet; oleadas → grupo enemy) |
| runner del desierto con meta | ok | ok (auto-run, salto) |
| **puzle de palancas y puertas (SIN arquetipo antiguo)** | ok | ok (4 pasos: moverse, activar 2 palancas, la puerta DESAPARECE, cruzar la salida → WinLabel) |

El puzle usa nivel `explicit` con rects del autor y GDScript AUTORAL (palanca
con contador estático, puerta con `abrir()`); prueba estructural: las
posiciones literales del diseño aparecen EXACTAS en la escena
(PASS en las 8 comprobaciones, §verificación estructural) y `design_doc.json`
viaja dentro del ZIP como evidencia de autoría.

**APK REAL del puzle sin arquetipo**: 27,0 MB, arm64-v8a, apksigner verify
rc=0 (`Cripta_de_los_Interruptores_puzle_sin_arquetipo.apk`). La exportación
Android funciona con juegos que no vienen de ninguna plantilla.

## 6. Clasificación honesta

- Ejecutadas con componentes REALES: suites Python, los 4 diseños con Godot
  4.7.2 real, el APK del puzle (plantillas oficiales 4.7.2-stable + apksigner
  real), instalación desde paquete limpio.
- Simuladas (identificadas): `fake_godot.py` (política de verificación),
  `mock_llm.py` (la IA simulada: SUS diseños son los 4 del §5; un LLM real
  puede proponer cualquier otro diseño válido según el mismo contrato),
  `mock_github.py`.
- Pendientes del dispositivo: instalar/jugar el APK en el Redmi A5,
  test_apk_device.py completo, GitHub con PAT real.

## 7. Limitaciones que siguen existiendo

1. **La variedad real depende de la IA real**: el contrato (DesignDoc v3 +
   validación + componentes) es libre, pero la demostración usa una IA
   simulada con 4 diseños. Con un LLM real la primera llamada real queda por
   hacer en el dispositivo.
2. **La biblioteca de componentes es limitada por diseño**: 3 modos de
   movimiento, 3 comportamientos de enemigo, 6 roles de entidad, 4
   generadores de nivel, ~26 formas de arte y 12 recetas de SFX. Todo lo
   demás REQUIERE el GDScript autoral de la IA (que es real y está validado).
   No es una restricción de géneros: es el tamaño de la caja de herramientas.
3. **Capacidades planificadas siguen rechazadas** (TileMaps, navegación,
   3D...): el validador las explica; el builder todavía no las compila.
4. **La prueba física en el Redmi A5** sigue pendiente (checklist de
   `test_apk_device.py`).
5. Los referentes antiguos solo existen como descripciones (`referencias.py`);
   si la app Android mostraba «3 géneros disponibles» debe actualizar esa
   pantalla al nuevo campo `generacion_libre`.
