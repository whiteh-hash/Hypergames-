# Arquitectura hyperGames 1.0 — fábrica inteligente de videojuegos Android

Estado: PLAN APROBADO COMO DIRECCIÓN + INCREMENTOS 0.4.0 y 0.5.0 IMPLEMENTADOS
(sandbox, suites verdes). La validación FINAL en el Redmi A5 (Godot real,
APK real, juego real) sigue PENDIENTE y se lista en la sección 8. Nada de
esto se declara "terminado en el teléfono" sin la evidencia del paso 8.

## 0. Principios (no negociables, heredados de 0.3.x)

1. **La idea manda**: cada elemento del juego es trazable al texto del usuario.
2. **La IA diseña; el backend garantiza que sea ejecutable.**
3. **Verificación real obligatoria**: nada se declara terminado sin pasar por el motor.
4. **Cero simulaciones**: IA caída = error; sin IA = modo básico etiquetado;
   sin Godot = entregado SIN VERIFICAR; capacidad no aplicada = no anunciada.
5. **Determinismo**: mismo GameSpec + misma semilla = mismo nivel.
6. **Evidencia antes que afirmación** (requisito explícito del usuario).

## 1. Diagnóstico de partida (auditoría del 0.3.4)

| Aspecto | Estado al auditar |
| --- | --- |
| Pipeline | prompt → planner LLM (brief JSON v1) → ensamblaje → verificación Godot estricta → APK |
| Generador | UN arquetipo (plataformas): todo prompt = el mismo juego con otros números |
| GDScript | solo plantillas fijas player/bat/star/main; `call_group()` mal usado en star.gd (bug latente) |
| Capacidades Godot | físicas + cámara + HUD; sin luces, partículas, shaders, audio, parallax, animación, guardado |
| Controles | solo acciones de teclado → NO jugable en el Redmi A5 |
| GitHub | inexistente |
| Exportación APK | 0.3.4 con doctor/setup/AAPT2-override/firma (pendiente de evidencia en dispositivo) |
| Pruebas | 118 comprobaciones en verde (58 E2E + 30 verify + 30 APK) |

## 2. OBJETIVO 1 — IA diseñadora/arquitecta/directora técnica

### 2.1 GameSpec v2 (el contrato)

El brief v1 sigue existiendo (compatibilidad total con 0.3.x); v2 es ADITIVO:

```json
{
  "schema_version": 2,
  "title": "...", "genre": "...", "archetype": "...", "difficulty": "...",
  "summary": "por qué este diseño responde a la idea",
  "visual": {"palette_name": "night|day|neon", "style_notes": "..."},
  "capabilities": ["ids ELEGIDOS por la IA del catálogo"],
  "player": {...esquema PROPIO del género...},
  "waves": {...}, "pickups": {...},   // topdown_arena
  "level": {...},                      // platformer / runner
  "entities": [...], "mechanics": [...], "rules": {...}, "hud": [...],
  "capabilities_applied": ["lo que REALMENTE entró en la escena"],
  "meta": {"prompt", "seed", "generator", "version", "repair_attempts"}
}
```

Regla de honestidad: `capabilities` (lo pedido) y `capabilities_applied`
(lo aplicado) se exponen en el job; el validador rechaza IDs desconocidos o
no aplicables al género y la IA los corrige con los errores reales.

### 2.2 Catálogo de capacidades (`capacidades.py`)

Fuente única de verdad; la IA NO inventa clases del motor:

- **core** (siempre en el género): `physics_2d`, `camera_effects`, `ui_menus`
  (HUD + controles táctiles), `enemies_ai` (comportamientos del género).
- **aplicable** (si la IA las pide): `lights_2d` (PointLight2D+CanvasModulate),
  `particles_2d` (CPUParticles2D), `shaders_2d` (ShaderMaterial canvas_item),
  `audio` (SFX WAV generados + AudioStreamPlayer), `save_data` (ConfigFile),
  `parallax_2d`, `animation_2d` (AnimationPlayer).
- **planned** (rechazadas con explicación): `navigation_2d`, `tilemaps_2d`,
  `audio_spatial`, `dialogues`, `inventory`, `vehicles` y las 3D
  (`physics_3d`, `meshes_3d`, `lights_3d`, `skeletons_3d`, `shaders_3d`).
  Existen en el catálogo para que la app y la IA vean el camino; entran cuando
  un arquetipo las implemente de verdad (3D = siguiente gran paso).

### 2.3 Arquetipos (`hipergames/archetypes/<id>/`)

Cada género = carpeta completa: `__init__.py` (sub-esquema+validación),
`layout.py` (nivel por semilla), `sprites.py` (Pillow), `assemble.py`
(escena .tscn PROPIA), `templates/` (GDScript verificado del género + driver
de playtest). El `platformer` delega en el código 0.3.x probado (cero riesgo
de regresión). Juegos iniciales:

| Género | Verbo | Ganar / Perder | Escena propia |
| --- | --- | --- | --- |
| platformer | saltar y recoger | recoger todo / vidas 0 | lateral con huecos y plataformas |
| topdown_arena | esquivar y disparar | sobrevivir N oleadas / HP 0 | arena cerrada, spawner, balas |
| runner | correr y saltar | llegar a la meta / vidas 0 | auto-run, obstáculos, monedas, meta |

### 2.4 Pipeline v2

```
prompt (rechazo de saludos intacto)
 → PLANNER IA v2 (catálogo géneros+capacidades) → GameSpec v2 JSON
 → VALIDADOR del arquetipo → si errores: los ERRORES REALES vuelven a la IA
   (máx. 3) → si sigue inválido: ERROR honesto, nada generado
 → LAYOUT (semilla) → SPRITES del género → SFX (si audio)
 → ENSAMBLADOR del arquetipo (tscn + scripts plantilla + capacidades)
 → VERIFICACIÓN: --import → smoke 60 frames → PLAYTEST del género (1.0)
 → ZIP + APK (cadena 0.3.4, sin cambios) → estado honesto
```

Sin IA configurada: fallback determinista que ELIGE el arquetipo por palabras
clave y rellena un prototipo seguro del género (siempre etiquetado "modo
básico"; la IA no ha participado).

### 2.5 Qué demuestra cada etapa

| Etapa | Evidencia |
| --- | --- |
| validador | los IDs/campos imposibles se rechazan con motivo en claro |
| ensamblador | load_steps exactos, sub-escenas, referencias válidas |
| --import | recursos del proyecto válidos |
| smoke 60 frames | la escena corre sin SCRIPT ERROR |
| **playtest (nuevo)** | input simulado: el jugador SE MUEVE, SALTA, DISPARA; hay oleadas/monedas/obstáculos; el género responde |

### 2.6 Extensibilidad

Añadir capacidad = registrarla en `capacidades.py` + aplicarla en el
arquetipo. Añadir género = añadir carpeta en `archetypes/` + registrarla en
`ARCHETYPES`. El pipeline, la API y las pruebas no se tocan (ya verificado:
3 géneros conviven con el mismo pipeline).

## 3. OBJETIVO 2 — GitHub

- **Auth**: PAT manual del usuario. `PUT /api/v1/github/token` lo verifica
  contra `GET /user` ANTES de guardarlo; store `github.json` con chmod 0600.
  Nunca OAuth, nunca intermediarios, nunca en logs ni en el prompt de la IA
  ni dentro de los proyectos (test: los blobs subidos no contienen el token).
- **Repos**: un repo independiente por juego (`slugify(title)`: templo-perdido,
  carreras-extremas...). `POST /api/v1/jobs/{id}/github/publish` (2º plano)
  sube el proyecto completo vía **Git Database API** (Create Blob → Create
  Tree → Create Commit → Update Reference) SIN git local. Repo vacío =
  primer commit + creación de `refs/heads/main`; repo existente = commit con
  padre encadenado sobre el tip (los refinamientos = commits nuevos al MISMO repo).
- **Historial**: `github_history.json` + mapping slug→repo para reusar el repo.
- **Actions OPCIONAL**: el workflow `hipergames-apk.yml` (workflow_dispatch
  ONLY) se sube al repo SOLO si se pide (`workflows: true`); la compilación
  remota se inicia SOLO con `POST /api/v1/jobs/{id}/github/build` del usuario;
  el estado se consulta con `GET .../github/build`. Nada se dispara solo.
- **Errores clasificados**: TOKEN_INVALIDO / PROHIBIDO / NO_EXISTE /
  VALIDACION / RED, con mensaje sin secretos.

## 4. OBJETIVO 3 — Exportación Android (heredada de 0.3.4)

Sin cambios de diseño (plantillas con enlace de sufijo, override AAPT2,
keystore, firma, verificación, `hg apk`). El pipeline v2 alimenta el mismo
exporter: cualquier género produce el APK con la MISMA cadena. Pendiente de
dispositivo: sección 8.

## 5. API 0.5.0 (aditiva; nada de 0.3.x se rompe)

```
GET  /api/v1/genres                        arquetipos disponibles
GET  /api/v1/capabilities                  catálogo de capacidades
GET  /api/v1/github/status                 PAT enmascarado + repos + historial
PUT  /api/v1/github/token                  guarda y verifica el PAT
DELETE /api/v1/github/token                borra el PAT
POST /api/v1/jobs/{id}/github/publish      sube el juego a SU repo (2º plano)
GET  /api/v1/github/publish/{id}           progreso de la publicación
POST /api/v1/jobs/{id}/github/build        compilación remota (EXPLÍCITA)
GET  /api/v1/jobs/{id}/github/build        estado de la ejecución remota
```
El snapshot del job añade: `genre`, `archetype`, `capabilities_applied`,
`summary`, `github`. La opción `genre` de `/generate` fuerza arquetipo
("auto" por defecto).

## 6. Versiones y criterio de cierre

| Versión | Contenido | Cierre |
| --- | --- | --- |
| 0.4.0 | GameSpec v2 + catálogo + 3 arquetipos + reparación + playtest + táctil | suites en verde (sandbox) |
| 0.5.0 | GitHub completo (PAT, Git Database API, Actions opcional) | suites en verde (mock) |
| 0.6.0 | app v1.0 (géneros, capacidades, GitHub, APK) + más arquetipos | prueba de conexión + géneros en la app |
| **1.0** | **validado END-TO-END en el Redmi A5 con evidencia** | sección 8 completa |

## 7. Riesgos honestos

- Los GDScript/plantillas nuevos NO se han ejecutado en Godot real: el fake
  valida la POLÍTICA, no la sintaxis. La primera ejecución en el teléfono
  puede revelar errores de parseo → el playtest los detectará y se corregirán
  (ese es exactamente el trabajo para el que existe la etapa).
- El modo gradle en el teléfono depende de la cadena 0.3.4 (aapt2 nativo,
  JDK 17); el modo builtin es el preferido y el más ligero.
- La compilación remota (Actions) usa binarios oficiales de Godot x86_64 en
  ubuntu-latest: sin restricción Termux; pero requiere repo/pat/workflow y NO
  se ha probado con una cuenta real (marcado como pendiente).

## 8. Evidencia pendiente en el Redmi A5 (cierre de 1.0)

1. `hg godot` → Godot headless real ejecuta --import/--smoke/--playtest de
   un proyecto arena y un runner sin SCRIPT ERROR (sintaxis GDScript real).
2. `test_apk_device.py` («El Templo Perdido» platformer): APK firmado,
   arm64, instalación y juego iniciado con controles táctiles.
3. Repetir generación+APK con un prompt de arena y otro de runner en el
   teléfono → instalar y jugar los 3 géneros (comprobar que SON distintos).
4. PAT real: publicar un juego a GitHub y verificar el repo en la web.
5. Compilación remota opcional (Actions) con cuenta real y artefacto APK.
