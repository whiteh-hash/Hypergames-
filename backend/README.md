# HiperGames Backend 0.6.1 (fábrica de videojuegos, no de templates)

> **Estado del paquete en este repositorio:** este backend fue importado desde el archivo histórico `HiperGames_backend_0.6.1.tgz`. La etiqueta `0.6.1` identifica el paquete de origen; **no es una versión oficial aceptada de hyperGames** ni certifica por sí sola que cumpla la arquitectura objetivo. Las afirmaciones de esta documentación y de los informes históricos deben tratarse como declaraciones del paquete original hasta que cada prueba sea reproducida y los criterios de aceptación del proyecto sean satisfechos. No se deben crear releases oficiales basadas únicamente en este número.

Backend FastAPI para hyperGames. **Ruta activa de generación:** el agente LLM
configurado autoriza directamente el árbol de archivos del proyecto Godot
(`project.godot`, escenas, GDScript, shaders, materiales, SVG, UI, controles,
pruebas y recursos). El backend valida el manifiesto, escribe los archivos y
ejecuta Godot real para importar, lanzar y ejecutar el playtest aportado por
el agente. La ruta activa NO llama al planner DesignDoc v3 ni al builder
heredado de juegos/arquetipos. El builder heredado y sus plantillas de proyecto fueron eliminados. El empaquetado ZIP vive en `artifacts.py` y no crea contenido de juego.

La clave se configura mediante `/api/v1/providers/active` y se almacena local
con permisos restrictivos. Corre en Termux y escritorio; la app se conecta a
`http://127.0.0.1:8765`.

## Retirada física de la ruta heredada

Se eliminaron del código activo y del repositorio los módulos `builder.py`,
`planner.py`, `llm.py`, `design.py`, `capacidades.py`, `audio_gen.py` y
las plantillas de proyecto asociadas. El filtro de prompts triviales vive en
`prompt_policy.py`; los errores compartidos en `errors.py`; el empaquetado
sin generación en `artifacts.py`. Los antiguos contratos DesignDoc ya no son
una ruta alternativa ni un fallback.

## Ruta activa: agente LLM autor de proyectos Godot

- `godot_agent.py` define el system prompt técnico y el contrato de manifiesto.
- El LLM debe entregar archivos completos, no una selección de IDs de capacidades.
- El backend comprueba rutas seguras, límites, escena principal, GDScript y
  `tests/playtest.gd`; manifiestos incompletos se devuelven una vez al mismo LLM
  para reparación. No existe fallback a juegos predefinidos.
- El agente inspecciona los archivos del proyecto padre al refinar, y puede
  reparar una generación fallida usando los errores literales de Godot.
- `jobs.py` usa esta ruta directamente. `builder.build_project()` no se invoca
  en la generación activa; `builder.zip_project()` sigue siendo el empaquetador.
- El endpoint `/api/v1/capabilities` ya no presenta un catálogo cerrado que
  limite al modelo. Expone familias de recursos informativas, no un allowlist.
- Groq se incorpora como proveedor OpenAI-compatible. Su lista de modelos debe
  consultarse en vivo y el modelo elegido debe verificarse con una llamada real.

**Alcance de las pruebas:** `test_godot_agent.py` valida el contrato, el escritor,
la protección de rutas y el registro de Groq usando fixtures. La integración
`real_godot_check.py` usa un manifiesto fijo para probar el motor Godot oficial
real. Ninguna de esas pruebas demuestra creatividad de un proveedor LLM externo.
La aceptación creativa requiere configurar una API Key privada, generar dos
juegos diferentes con prompts independientes y conservar los manifiestos,
archivos, logs y resultados de Godot de esas ejecuciones.

## Auditoría de honestidad funcional (estado actual del código)

Este aviso prevalece sobre descripciones históricas posteriores de este archivo:

- La prueba de Godot en GitHub Actions usa el binario Godot real, pero alimenta
  el planificador con `tests/mock_llm.py` (diseños fijos). No prueba una API
  LLM real, creatividad ni autoría independiente.
- `particles_2d`, `animation_2d` y `save_data` están marcadas como planificadas y
  el validador las rechaza. Se retiraron emisores inactivos y persistencia
  parcial que podían anunciar capacidades no funcionales.
- El identificador histórico `ui_menus` se presenta como HUD y controles
  táctiles; no hay sistema de menús de navegación.
- Un proyecto que pase Godot con diseños fixture no es evidencia de que un
  proveedor real haya generado un juego creativo. La evidencia debe indicar
  por separado el origen del diseño y el motor usado.

## Configuración LLM mediante API Key (flujo real)

`PUT /api/v1/providers/active` acepta proveedor, API Key, URL base y modelo.
Por defecto `verify_now=true`: el backend hace una petición autenticada real
a `/chat/completions` usando el modelo elegido y valida la estructura de
respuesta. Solo después guarda la clave y activa el proveedor. Si la prueba
falla, devuelve HTTP 502 y conserva la configuración activa anterior.

`verify_now=false` permite guardar explícitamente una configuración todavía
no probada; la respuesta queda marcada como `status=saved_unverified` y
`connection_verified=false`. Eso no significa que la conexión funcione.

La clave se almacena localmente en `~/.hipergames/providers.json` con permisos
`0600` (directorio `0700`), nunca se devuelve completa ni se registra en logs.
La prueba de conexión consume una petición pequeña del proveedor y puede tener
coste según el plan/API de ese proveedor.

## 0.6.1 — garantías duras de jugabilidad + reparación honesta tras playtest

Sobre la base anti-templates de 0.6.0, esta versión añade las garantías que
impiden que un juego roto vuelva a pasar la verificación (los 3 fallos reales
detectados en el teléfono: "Victoria instantánea", "no hay control", logo de
Godot al arrancar):

- **INVARIANTE DE ARRANQUE (dura, siempre)**: el playtest ejecuta 45 frames
  sin tocar nada y EXIGE que la partida siga en juego (`game_over == false`)
  y que las etiquetas de VICTORIA y DERROTA estén ocultas. Un juego que se
  gana al abrirlo queda FAIL con la causa literal.
- **SONDA DE CONTROL (dura, siempre)**: se pulsa la acción de movimiento real
  del diseño (`Input.action_press`) y el jugador DEBE desplazarse (> 40 px);
  en auto_run debe avanzar solo. Después restaura la posición exacta del
  jugador para que los pasos del autor empiecen donde él los diseñó.
- **Táctil SIEMPRE en Android**: toda acción de movimiento/salto/disparo/
  interacción recibe botón táctil (con CircleShape2D para área de toque
  fiable); si el autor no fijó posición, el builder asigna la estándar
  (decisión técnica de usabilidad, no creativa).
- **Sin logo de Godot**: `project.godot` generado con
  `boot_splash/show_image=false` y color de arranque de la paleta del diseño.
- **Invariante geométrico anti-"Victoria instantánea"**: en layout explicit,
  una meta a menos de 120 px del spawn del jugador es error de validación.
- **Reparación tras playtest REAL**: si el juego ejecuta limpio pero el
  playtest rechaza expectativas, el fallo literal de Godot vuelve a la IA
  (máx. 1 ronda) para corregir SU plan y/o parámetros del MISMO diseño; se
  recompila y re-verifica. Nunca se cambia de plantilla ni se sustituye el
  juego; si la reparación no llega, el fallo queda tal cual.
- **Semántica de expectativas sin ambigüedad**: `player_y_lt` es y ABSOLUTO,
  nueva clave `player_rise_gt` para subida relativa, `score_gt` comparación
  > estricta, `win_visible`/`lose_visible`/`game_over` para probar estados de
  la partida (el catálogo lo documenta y el validador lo exige).
- **Evidencia 0.6.1** (Godot real 4.7.2 + GLM real como proveedor): juego
  nuevo "Torre del Gato Ladrón" (prompt de usuario → GLM autoriza explicit
  layout con 8 llaves, 6 fantasmas, botiquines y puerta dorada) pasa
  import+smoke+playtest y se exporta como **APK real firmado** (27 MB,
  arm64-v8a, apksigner v2+v3 OK). Ver `docs/EVIDENCIA_0.6.1.md`.
- **Rutas del motor alineadas**: `TEMPLATES_DIR` respeta `XDG_DATA_HOME`
  (la misma ruta donde el motor busca sus plantillas) y el doctor trata
  `mismatch_name` como auto-reparable (el enlace se crea tras verificar
  `version.txt`; nunca se asume compatibilidad de versiones).

## 0.6.0 — eliminación de templates y juegos simulados (CAMBIO FUNDAMENTAL)

- **Ya no existen géneros cerrados ni juegos prefabricados**: los arquetipos
  platformer/arena/runner (incluido el antiguo template de jugador «estilo
  ninja») fueron ELIMINADOS del código, no ocultados. Ver
  `docs/EVIDENCIA_0.6.0.md` para el inventario completo.
- **La IA es la única diseñadora**: autores un DesignDoc v3 libre (experiencia,
  entidades, comportamientos, reglas, nivel, arte, audio, plan de pruebas). El
  validador devuelve los errores REALES y la IA corrige (máx. 3). Para lo que
  los componentes no cubren, la IA escribe GDScript PROPIO (triggers/props:
  puzles, puertas, interruptores) que se valida con el motor real.
- **Sin IA NO se genera nada**: el «modo básico determinista» que fabricaba
  prototipos de plantilla fue eliminado. Sin proveedor configurado el job
  termina en ERROR explicando cómo configurar la IA. Cero juegos de plantilla
  como rescate.
- **Componentes técnicos reutilizables** (no juegos): controlador de personaje
  con el modo de movimiento del diseño, enemigos patrol/chase/shoot,
  coleccionables/botiquines/obstáculos/meta, spawner de oleadas, generadores
  de nivel (side_scroll/auto_run/arena/explícito con rects del autor), arte
  procedural por forma, recetas de SFX, HUD y táctil según el diseño.
- **Playtest generado desde el plan de la IA**: pasos (pulsar, esperar,
  teletransportar) y expectativas del AUTOR, ejecutados headless.
- `/api/v1/genres` ahora devuelve REFERENCIAS de estilo con
  `generacion_libre: true` (por compatibilidad con la app; la generación no
  está limitada a esa lista).
- Demostración con Godot REAL 4.7.2: 4 experiencias distintas (3 de estilo de
  referencia + un puzle de palancas/puertas SIN arquetipo con GDScript autoral)
  pasan import+smoke+playtest, y el puzle se exporta como APK real firmado.

## 0.5.1 (histórico: validación con Godot REAL + APK real)

Este paquete se auditó **ejecutando el motor real** (Godot 4.7.2.stable
oficial, la misma versión numérica que la compilación Termux del Redmi A5)
y compilando APKs reales con plantillas oficiales + build-tools 34. Lo que
`fake_godot.py` nunca pudo ver, el motor real lo sacó a la luz y está
corregido:

- **GDScript real**: `call_group()` como método de `self` no existe en Godot 4
  (ahora `get_tree().call_group(...)` en `player.gd`); `max()` genérico rompía
  la inferencia `:=` (ahora `maxf(...)` en `bat.gd`); inferencia `:=` con
  `Variant` en `shooter.gd` (ahora cast tipado a `Node2D`). Resultado: los 3
  géneros importan y ejecutan SIN un solo `ERROR`/`SCRIPT ERROR` del motor.
- **Escenas arena/runner no instanciaban sus nodos**: el escritor .tscn
  escribía `parent="Main"` y Godot resuelve `./Main` como HIJO de la raíz —
  todos los nodos se descartaban ("Parent path ... has vanished"). Ahora los
  paths se mapean al formato real de .tscn (raíz → `.`, hijos → ruta relativa
  sin el nombre de la raíz). Esto devuelve a los arquetipos su HUD, muros,
  oleadas, parallax y jugador de verdad.
- **Runner: `shake_camera.gd` se referenciaba en la escena pero nunca se
  escribía** (Parse Error: referenced non-existent resource). Ahora se escribe
  cuando la capacidad `camera_effects` está aplicada.
- **WAV con chunk `data` de tamaño impar rompen el importador de Godot 4.7.2**
  (`ERROR: Condition "p_position > length" is true`,
  file_access_memory.cpp:101): los SFX pasan a **PCM 16-bit** (chunk siempre
  par) + frames redondeados a par. Un WAV de 8 bits con tamaño impar lo
  reproduce un proyecto mínimo: es un defecto real del importador, no del
  generador.
- **Playtests con Godot real**: el `just_pressed` aterriza un frame después de
  `action_press` (el salto del runner con hold de 2 frames no llegaba al
  umbral aunque el salto funcionara); los drivers esperan ahora a estar en
  suelo, mantienen el input el tiempo real del vuelo y **liberan la escena y
  el audio antes de salir** (sin ello Godot reporta "resources still in use
  at exit" y la política estricta lo cuenta como error del motor).
- **Preset Android para Godot 4.7**: la opción del keystore se renombró a
  `keystore/debug_password` (antes `debug_pass`) — sin ella el export aborta
  con "Either Debug Keystore, Debug User AND Debug Password...". Se escriben
  AMBOS nombres (compatibilidad con compilaciones anteriores).
- **ETC2/ASTC obligatorio**: Godot 4.7 exige
  `textures/vram_compression/import_etc2_astc=true` para exportar a Android;
  añadido a `project.godot.tpl`.
- **URL del .tpz oficial corregida**: GitHub publica
  `Godot_v4.7.2-stable_export_templates.tpz` (GUION) y el código construía el
  nombre con punto → 404 garantizado en la descarga única de `apk/setup`.
- **AAPT2 de build-tools incluido en el diagnóstico** (find_aapt2 también
  mira el SDK; en Termux el binario glibc sigue detectándose como
  incompatible y documentándose como tal).
- **test_apk_device.py honesto fuera del dispositivo**: sin backend y sin
  Termux termina con código 2 ("OMITIDA: requiere el dispositivo"), sin
  tracebacks crudos; dentro de Termux sin backend, código 1 con instrucción
  clara.

**Evidencia nueva con componentes REALES** (x86_64 del sandbox, no simulada):
3 proyectos (uno por género) verificados con Godot 4.7.2 real
(import + smoke + playtest con input simulado: **ok** los 3) y 3 APKs
compilados con las plantillas oficiales 4.7.2-stable, firmados y verificados
con `apksigner verify --print-certs` real (27 MB, `lib/arm64-v8a/*.so`,
cada uno con los assets de SU género: shooter/chaser en arena, coin/finish en
runner, bat/star en platformer). Detalle en `docs/EVIDENCIA_0.5.1.md`.
La prueba FÍSICA (instalar esos APKs en el Redmi A5 y jugar) sigue siendo el
paso pendiente del usuario; `tests/test_apk_device.py` la orquesta.

## Novedades 1.0 (0.4/0.5: generador inteligente + GitHub)

- **La IA diseña el juego (GameSpec v2)**: recibe el catálogo de géneros y de
  capacidades REALES de Godot y decide género, sistemas, entidades y reglas.
  El validador del arquetipo devuelve los errores REALES a la IA (bucle de
  corrección, máx. 3). Sin IA: modo básico determinista multi-género
  etiquetado. Nada se declara "aplicado" si no entró en la escena
  (`capabilities_applied` es la lista honesta).
- **Tres arquetipos = tres juegos realmente distintos** (`archetypes/`):
  `platformer` (saltar y recoger), `topdown_arena` (oleadas, disparo
  automático, persecutores/tiradores, botiquines) y `runner` (auto-run,
  salto/doble salto, obstáculos, monedas, meta). Añadir un género nuevo es
  añadir una carpeta: no se reconstruye el backend.
- **Capacidades aplicadas de verdad**: luces 2D con sombras, partículas,
  shaders canvas_item, audio WAV generado proceduralmente, parallax,
  AnimationPlayer, guardado de récords (ConfigFile), HUD y controles
  TÁCTILES (TouchScreenButton mapeados a las mismas acciones del teclado:
  jugable en el teléfono).
- **Playtest automático por género**: `res://tests/playtest.gd` corre headless
  con Godot, simula input y comprueba invariantes (movimiento, salto, disparo,
  oleadas, auto-run). Se reporta en `verification.playtest`; un playtest
  fallido es FALLO DE VERIFICACIÓN.
- **GitHub (0.5.0)**: PAT introducido por el usuario (sin OAuth, sin
  intermediarios), verificado contra `GET /user`, guardado con 0600 y JAMÁS
  en logs/IA/proyectos. Cada juego = un repo independiente (blob → tree →
  commit → ref, Git Database API; sin git local). Los refinamientos hacen
  commits NUEVOS al mismo repo. GitHub Actions OPCIONAL: el workflow usa
  `workflow_dispatch` y la compilación remota solo se dispara con una
  petición explícita del usuario.

Pruebas nuevas: `tests/test_playtest.py` y `tests/test_github.py` (+ bloque
E2E de géneros/capacidades/reparación/GitHub en `run_tests.py`).

## Novedades 0.3.4 (APK instalable automático en Termux)

- **Compilación APK automática**: tras generar y verificar el proyecto, el
  backend exporta el APK en segundo plano (modo builtin con plantilla
  precompilada, o modo gradle con el Android Build Template) y lo entrega
  verificado. La app lo descarga con `GET /api/v1/jobs/{id}/apk` y muestra el
  botón Instalar SOLO cuando `apk_ready: true`.
- **Plantillas resueltas de verdad**: Godot compilado para Termux (p. ej.
  `4.7.2.stable.termux`) busca `export_templates/4.7.2.stable.termux` y NO
  encuentra el `4.7.2.stable` del .tpz oficial — causa del "no encontramos
  plantillas". El backend detecta la versión exacta con `godot --version`,
  instala el .tpz de esa versión numérica (descarga ÚNICA, persistente,
  con verificación de `version.txt`) y crea el enlace con el nombre que
  espera la compilación. Nunca mezcla versiones ni plantillas de escritorio.
- **AAPT2 compatible con Termux (sin ediciones manuales)**: el AAPT2 que
  baja el Android Gradle Plugin es un binario glibc que no corre sobre
  Bionic/ARM64. El backend detecta la incompatibilidad ejecutándolo y escribe
  `android.aapt2FromMavenOverride=/data/data/com.termux/files/usr/bin/aapt2`
  en el `gradle.properties` DEL PROYECTO (idempotente; AAPT2 nativo del
  paquete Termux `aapt`). Nunca finge que el AAPT2 convencional funciona.
- **Cadena completa con diagnóstico honesto**: `hg apk` y
  `GET /api/v1/apk/doctor` muestran motor/plantillas/JDK/SDK/apksigner/AAPT2
  ejecutándolos de verdad; lo que falta se lista exactamente. `POST
  /api/v1/apk/setup` prepara en 2º plano (plantillas + keystore + editor
  settings + paquetes Termux) con progreso consultable.
- **Verificación del APK con evidencia**: estructura ZIP (manifiesto, dex),
  `lib/arm64-v8a/*.so`, entradas de firma, tamaño >= 3 MB y `apksigner
  verify --print-certs` cuando apksigner existe. Un APK sin arm64, sin firma
  o sospechosamente pequeño queda `apk.status=failed` y NO se entrega.
- **Estados honestos**: `apk.status ∈ ok|failed|skipped|needs_setup` en el
  snapshot del job; sin cadena lista, el juego se entrega igual (ZIP) y el
  APK se reporta como pendiente con la lista exacta de lo que falta.
- **Prueba de dispositivo**: `backend/tests/test_apk_device.py` ejecuta la
  cadena REAL con el proyecto «El Templo Perdido» (doctor → setup → generar →
  verificar → exportar → apksigner → checklist manual en el Redmi A5).
- Suite completa: **118 comprobaciones** (58 integración HTTP + 30
  verificación + 30 cadena APK simulada). El detalle técnico completo
  (investigación, compatibilidades, evidencia pendiente) está en
  `docs/EXPORTACION_APK_TERMUX.md`.

## Novedades 0.3.3 (verificación estricta: un fallo del motor NUNCA es "verificado")

- **Códigos de salida distintos de cero = fallo**: antes, un `--import` o un
  smoke test que terminaba con error podía clasificarse como
  `ok_with_warnings` (y el job como `verified=true`). Ahora CUALQUIER código
  de salida distinto de cero produce `status=failed` y `verified=false`.
- **Errores de script durante la ejecución = fallo**: cualquier línea
  `SCRIPT ERROR:` o `ERROR:` en la salida del motor produce `failed`, sea
  cual sea su texto (antes dependía de que el mensaje contuviera palabras
  como "not found"; un "not declared" o un mensaje en español se colaba como
  aviso).
- **Timeout = fallo**: un smoke test colgado ya no cuenta como "aviso".
- **Sin import, no hay smoke**: si `--import` falla, el smoke test no se
  ejecuta (un proyecto que no importa no puede ejecutarse).
- **Los avisos siguen siendo avisos**: líneas `WARNING:` con exit 0 →
  `ok_with_warnings` (verificado). Fallo ≠ aviso, y nunca se mezclan.
- **Mensaje honesto en el log**: un job con verificación fallida dice
  "FALLO DE VERIFICACIÓN: ... NO está verificado" (antes decía "SIN VERIFICAR
  (motor no disponible)", falso: el motor SÍ corrió y encontró fallos).
- **Binario inutilizable**: `HIPERGAMES_GODOT_BIN` configurado pero sin
  permiso de ejecución → sin motor (detalle con `chmod +x`), sin fallback
  silencioso al PATH y sin crash del job.
- **Evidencia en el informe de verificación**: cada job guarda `godot`,
  `stage`, `import_exit_code`, `smoke_exit_code`, `errors[]`, `warnings[]`.
- **Reintento limpio**: `retry` borra la verificación/artefacto del intento
  anterior (antes el snapshot podía mostrar `verified=true` de un intento
  previo mientras el job re-corre).
- **Pruebas nuevas incluidas** (la suite completa pasa de 42 a 82:
  `backend/tests/run_tests.py` lanza al final `test_verify.py`):

  ```bash
  cd ~/hipergames/backend/tests && python run_tests.py
  # incluye test_verify.py: --import exit!=0, smoke exit!=0, SCRIPT ERROR en
  # ejecución, timeout, ERROR del motor, binario sin chmod, y el umbral
  # "NINGÚN caso fallido termina con verified=true" (con Godot simulado)
  ```

## Novedades 0.3.2 (política honesta de IA + pruebas reproducibles)

- **Sin fallback silencioso**: si hay un proveedor de IA configurado y falla,
  el job termina en ERROR explicando el motivo — **no se fabrica un juego
  genérico haciéndolo pasar por trabajo de la IA**. El modo básico (planner
  determinista) SOLO se usa cuando no hay ningún proveedor configurado, y
  siempre queda etiquetado como `generator: "determinista"` con aviso visible
  "La IA NO ha participado en el diseño de este juego".
- **Pruebas incluidas en el paquete** (`backend/tests/`): suite de 42
  integración autocontenida (mock LLM incluido). Reproducible sin tocar el
  backend en producción:

  ```bash
  cd ~/hipergames/backend/tests && python run_tests.py
  ```

  Usa puertos propios (8799/9911) y un DATA_DIR temporal: no interfiere con
  el backend real ni borra nada.
- `refine` con la IA caída responde 502 y conserva el brief (sin cambios).

## Novedades 0.3.1 (honestidad del pipeline)

- **Prueba de conexión separada de la generación**: `POST /api/v1/diagnostic`
  comprueba backend + credenciales del proveedor + motor Godot y **NO genera
  ningún juego**. Un saludo ("Hola") o una "prueba de conexión" ya no crea un
  juego: el backend responde 400 con una petición de aclaración.
- **Verificación honesta**: si Godot headless no está instalado, el job se
  entrega marcado como `verified: false` con el aviso "SIN VERIFICAR por el
  motor" en el log. Nunca se simula una compilación exitosa. Con Godot
  instalado, la verificación real (`--import` + smoke test 60 frames) marca el
  artefacto como VERIFICADO.
- **Transparencia del planificador**: cada job expone `generator`
  (`llm` o `determinista`) para saber siempre si la IA creó el juego.
- **Comando `hg godot`**: estado del motor + instrucciones de instalación
  (busca el binario en `$HIPERGAMES_GODOT_BIN`, PATH y `~/.hipergames/bin/godot`).

## Novedades 0.3.0

- **Instalación 100% automática en Termux**: `pydantic-core` se instala como
  wheel precompilado del índice comunitario para Android (sin Rust, sin
  proot, sin Debian). Se eliminó el error `Failed to build 'pydantic-core'`.
- **Administrador de proveedores de IA**: Mistral AI, OpenAI, Z.ai/GLM,
  DeepSeek y cualquier servidor OpenAI-compatible (con `base_url` libre).
  La API Key se configura UNA vez, queda guardada de forma persistente en el
  dispositivo y el backend la usa sin pedirla de nuevo.
- **Persistencia y seguridad**: credenciales en `~/.hipergames/providers.json`
  (permisos 0600), nunca en logs (función `redact()`), nunca completas en la
  API (solo máscara `sk-••••1234`).
- **Servicio mejorado**: `hg start|stop|restart|status|health|logs|token|provider|boot|selfupdate`,
  wakelock automático, autostart con Termux:Boot y auto-reparación desde el
  bundle `.tgz`.

## Instalación en Termux (una sola línea)

Descarga (o deja que la app descargue) el bundle en
`/sdcard/Download/HiperGames/HiperGames_backend.tgz` y pega en Termux:

```bash
termux-setup-storage; tar -xzf /sdcard/Download/HiperGames/HiperGames_backend.tgz -C ~ --one-top-level=hipergames; bash ~/hipergames/backend/install_termux.sh
```

Eso instala dependencias, registra autostart, arranca el backend y verifica la
salud. La app Android ya hace estos pasos automáticamente; la línea anterior es
solo el modo manual de emergencia.

## Configurar el proveedor de IA (una vez)

```bash
hg provider set mistral sk-TU_CLAVE mistral-large-latest
hg provider verify
```

O desde la app (v0.2.3+) en el *Centro de inteligencia artificial*, o por API:

```bash
TOKEN=$(cat ~/.hipergames/server_token)
curl -s -X PUT http://127.0.0.1:8765/api/v1/providers/active \
  -H "X-API-Token: $TOKEN" -H "Content-Type: application/json" \
  -d '{"provider":"mistral","api_key":"sk-TU_CLAVE","model":"mistral-large-latest"}'
```

El cambio entre proveedores no requiere reiniciar el backend. Con `verify_now=true` (valor por defecto), solo se activa después de que el modelo responda a una petición real. Si se usa `verify_now=false`, queda explícitamente guardado como no verificado.

## API (resumen)

| Método | Ruta | Descripción |
| --- | --- | --- |
| GET | `/api/v1/health` | Estado del backend (sin token) |
| POST | `/api/v1/diagnostic` | Prueba de conexión REAL (no genera nada) |
| POST | `/api/v1/generate` | Genera un juego desde un prompt (rechaza saludos) |
| GET | `/api/v1/jobs` | Lista de jobs |
| GET | `/api/v1/jobs/{id}` | Estado + logs |
| GET | `/api/v1/jobs/{id}/brief` | DesignBrief JSON |
| GET | `/api/v1/jobs/{id}/artifact` | ZIP del proyecto Godot |
| POST | `/api/v1/jobs/{id}/refine` | Refinamiento del brief |
| POST | `/api/v1/jobs/{id}/retry` | Reintenta un job |
| WS | `/ws/jobs/{id}` | Stream de estado/logs |
| GET | `/api/v1/providers` | Catálogo de proveedores + activo |
| GET | `/api/v1/providers/active` | Proveedor activo (clave enmascarada) |
| PUT | `/api/v1/providers/active` | Configura proveedor + API Key (1 vez) |
| DELETE | `/api/v1/providers/active` | Desconecta el proveedor activo |
| POST | `/api/v1/providers/verify` | Prueba credenciales (no borra nada) |
| GET | `/api/v1/providers/{id}/models` | Modelos disponibles |
| GET | `/api/v1/apk/doctor` | Radiografía de la cadena APK (sin instalar) |
| POST | `/api/v1/apk/setup` | Preparación automática en 2º plano (1 vez) |
| GET | `/api/v1/apk/setup/{id}` | Progreso de la preparación |
| GET | `/api/v1/jobs/{id}/apk` | APK instalable (409 si no pasó la verificación) |

`generate` rechaza con HTTP 400 saludos y frases de prueba (no son ideas de
juego); `refine` responde 502 si el proveedor de IA falla (el brief queda
intacto).

Todas las rutas salvo `/api/v1/health` exigen la cabecera `X-API-Token`
(token en `~/.hipergames/server_token`; copia para la app en
`/sdcard/Download/HiperGames/server_token.txt`).

## Desarrollo en escritorio

```bash
pip install -r requirements.txt
bash run.sh          # http://127.0.0.1:8765
python -m hipergames.providers list
```
