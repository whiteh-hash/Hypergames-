# EVIDENCIA hyperGames 1.0 (paquete 0.5.0) — generador inteligente + GitHub

Regla aplicada: NADA se declara terminado sin evidencia reproducible. Este
documento distingue SIEMPRE entre lo verificado en el sandbox (suites
automáticas con Godot/GitHub SIMULADOS) y lo que queda PENDIENTE de validar
en el Redmi A5 con Godot y GitHub reales.

## 1. Resultado de las suites (ejecución real, este paquete)

| Suite | Comando | Resultado |
| --- | --- | --- |
| E2E HTTP completa (0.3.x + 1.0 + APK + GitHub) | `python3 tests/run_tests.py` | **78 OK / 0 FALLO** |
| Honestidad de verificación (0.3.3, sin cambios) | `python3 tests/test_verify.py` | **30 OK / 0 FALLO** |
| Cadena APK (0.3.4, sin cambios) | `python3 tests/test_apk.py` | **30 OK / 0 FALLO** |
| Playtest por género (NUEVO 1.0) | `python3 tests/test_playtest.py` | **9 OK / 0 FALLO** |
| GitHub contra API simulada (NUEVO 0.5.0) | `python3 tests/test_github.py` | **19 OK / 0 FALLO** |

**Total: 166 comprobaciones, 0 fallos** (`python3 -m py_compile` de todos los
módulos: OK). Línea base previa (118) incluida y en verde: el entorno de
pruebas 0.3.3/0.3.4 NO se rompió.

## 2. OBJETIVO 1 — qué demuestra cada comprobación nueva

### Géneros realmente distintos (E2E)
- `catálogo de géneros: 3 arquetipos reales` — `GET /api/v1/genres` devuelve
  platformer / topdown_arena / runner.
- `arena determinista: género topdown_arena + modo básico etiquetado` — SIN
  IA, el prompt "arena de supervivencia contra zombies en oleadas" produce
  un juego de OLEADAS (no un plataformas): `scripts/spawner.gd`,
  `scenes/bullet.tscn` y `TouchScreenButton` dentro del ZIP.
- `runner determinista: coin.gd + playtest.gd en el ZIP` — el auto-runner es
  otro proyecto distinto (monedas, obstáculos, meta).
- `arena por IA: job done + GameSpec v2` — con IA simulada, el spec
  (`schema_version=2`, genre, summary, capacidades) llega al job y al ZIP.
- `runner por IA: job done + ParallaxBackground aplicado en la escena` — la
  capacidad pedida aparece en la .tscn real (no solo en el JSON).

### Honestidad de capacidades
- `honestidad de capacidades: aplicadas = núcleo + pedidas aplicables` —
  `capabilities_applied` es exactamente núcleo + lo pedido que el género sabe
  aplicar; nada se anuncia sin entrar en la escena.
- `catálogo de capacidades: núcleo + aplicables + planificadas` — las 3D y
  navigation/tilemaps están marcadas `planned` y el validador las RECHAZA con
  el motivo (`el validador debe rechazar capacidades planned`, prueba unitaria).

### Bucle de validación/reparación (IA diseña y corrige con errores reales)
- `bucle de reparación: el spec inválido se corrige y el job termina` — el
  mock devuelve una propuesta con capacidades imposibles (`physics_3d`,
  `dialogues`); el validador las rechaza, los ERRORES REALES vuelven a la IA,
  y el juego se genera corregido con `meta.repair_attempts >= 1`.

### Playtest (el juego SE JUEGA, no solo compila)
- `sin driver (0.3.x): igual que siempre` — compatibilidad demostrada.
- `driver ok / exit 1 / SCRIPT ERROR / colgado` — un playtest que no responde,
  que falla o que cuelga es FALLO DE VERIFICACIÓN (`failed`), nunca "ok con avisos".
- `UMBRAL: playtest fallido -> verified=False en el snapshot del job`.
- En el E2E con motor simulado: `Verificación: ok — Import + smoke + playtest OK
  (el juego responde y cumple sus invariantes)`.

### Controles táctiles (jugable en el teléfono)
- Todo arquetipo genera `TouchScreenButton` mapeados a las mismas acciones que
  el teclado (ui_left/right/up/down/accept/select) — comprobado por el check
  del ZIP de arena y presente en los 3 géneros (r. táctil del checklist 0.3.4).

## 3. OBJETIVO 2 — GitHub (0.5.0), evidencia contra API simulada

- `sin token: needs_setup y NADA subido` — nunca se finge una subida.
- `token inválido: TOKEN_INVALIDO` + `token inválido NO queda guardado` + E2E
  `GitHub: token inválido rechazado (401) y NADA guardado`.
- `store del PAT con permisos 0600` y `GitHub: PAT verificado y guardado
  (login expuesto, token nunca)` — verificación REAL contra `GET /user` antes
  de guardar; el token jamás aparece en respuestas (E2E: `sin secretos`).
- `publish #1: repo independiente 'templo-perdido'` — cada juego, un repo.
- `los ficheros del proyecto viajan como blobs` (files>=10, bytes>5 KB) y
  `el token NO viaja dentro de ningún fichero subido` (auditoría del contenido
  de TODOS los blobs subidos en el mock).
- `publish #2: commit nuevo con padre encadenado` + `el tip de main avanzó` —
  refinamiento = commit nuevo sobre el MISMO repo (Git Database API:
  blob→tree→commit→ref; sin git local; padres verificados en el mock).
- `otro juego -> otro repo independiente` (carreras-extremas ≠ templo-perdido).
- `historial registrado` + `historial y mapeo de repos visibles sin secretos`.
- `la publicación NUNCA dispara compilación remota` — cero dispatches tras
  publicar; `compilación remota SOLO con petición explícita del usuario`
  (dispatch 200 tras POST manual) + `workflow yml subido SOLO cuando se pide`.

## 4. Compatibilidad 0.3.x demostrada (no rota)

- Las 30 pruebas de `test_verify.py` (0.3.3) y las 30 de `test_apk.py` (0.3.4)
  pasan SIN modificaciones (fake_godot y test_verify solo se EXTENDIERON de
  forma aditiva).
- El flujo v1 (brief plataforma por LLM, refino "que salte más alto",
  políticas honestas de fallback, saludos rechazados, providers.json 0600)
  sigue pasando EXACTO en el E2E.
- `retry` limpia también el estado `github` del intento anterior (misma
  política de honestidad que la verificación y el APK).

## 5. Limitaciones honestas de esta evidencia

1. **Sintaxis GDScript de los arquetipos nuevos**: el Godot simulado valida la
   POLÍTICA del pipeline, no el parseo del motor. El playtest con Godot REAL
   en el Redmi A5 (paso 1 de la sección 8 de ARQUITECTURA_1.0.md) es la prueba
   definitiva; si aparece un SCRIPT ERROR, la etapa de playtest está diseñada
   para detectarlo y reportarlo con línea exacta.
2. **GitHub real**: las pruebas usan una API simulada local. Con una cuenta
   real puede faltar el permiso `workflow` del PAT o el repo puede existir con
   otro dueño: ambos casos están clasificados con mensajes en claro.
3. **Compilación remota (Actions)**: el workflow generado es un punto de
   partida (workflow_dispatch); no se ha ejecutado con una cuenta real.
4. La cadena APK hereda TODA la evidencia pendiente de 0.3.4 (test_apk_device.py).

## 6. Cómo reproducir

```bash
cd ~/hipergames/backend
python3 -m py_compile hipergames/*.py hipergames/archetypes/*.py hipergames/archetypes/*/*.py tests/*.py
python3 tests/run_tests.py        # 78 E2E + 30 verify + 30 APK (incluidos)
python3 tests/test_verify.py      # 30
python3 tests/test_playtest.py    # 9
python3 tests/test_github.py      # 19
```
Puertos configurables: HIPERGAMES_TEST_PORT / _PORT2 / _MOCK_PORT / _GH_PORT.
