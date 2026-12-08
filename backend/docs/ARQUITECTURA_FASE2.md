# Arquitectura Fase 2 — hyperGames como fábrica de videojuegos (v0.4)

Estado: APROBADA como dirección de desarrollo (revisión del paquete 0.3.2).
ACTUALIZACIÓN 0.5.0 (generador 1.0): IMPLEMENTADO de esta propuesta —
GameSpec v2, catálogo de capacidades, arquetipos platformer (migrado) +
topdown_arena + runner, validador con bucle de reparación, playtest por
género y biblioteca de comportamientos por género. AÚN SIN IMPLEMENTAR de
esta propuesta: scripts GDScript nuevos escritos por la IA fuera de la
biblioteca (paso 2.5), playtest con fast-forward hasta win/lose, arquetipos
survival/racing y capacidades 3D (ver docs/ARQUITECTURA_1.0.md).
Alcance: que un prompt en lenguaje natural produzca un videojuego del género
pedido, con mecánicas, entidades, niveles y sistemas propios de ese género,
verificado realmente con el motor Godot.

## 0. Principios (no negociables)

1. **La idea manda**: cada elemento del juego debe ser trazable al texto del usuario.
2. **La IA propone contenido nuevo** (género, mecánicas, entidades, niveles, reglas);
   el backend garantiza que sea ejecutable. La IA ya no elige solo números.
3. **Verificación real obligatoria**: nada se declara "terminado" sin pasar por el motor.
4. **Cero simulaciones**: IA caída = error; sin IA = modo básico etiquetado;
   sin Godot = `done_unverified` (nunca "done" a secas).
5. **Determinismo**: mismo GameSpec + misma semilla = mismo proyecto (reproducible).

## 1. Por qué la v0.3 no basta

El DesignBrief único y las plantillas globales (`player/bat/star`) hacen que
TODO prompt produzca el mismo plataformas parametrizado. Añadir campos al
brief no resuelve nada: el problema es que solo existe UN arquetipo de juego
y el contenido está clavado a él.

## 2. Nuevo contrato: GameSpec v2 (sustituye al DesignBrief)

Un JSON por partida, con sección de jugador/entidades/niveles DEFINIDA POR
ARQUETIPO. El validador rechaza campos imposibles del género elegido y pide
corrección al LLM (bucle con el error, máx. 3).

```json
{
  "schema_version": 2,
  "title": "Carreras Nebulosas",
  "genre": "racing",
  "archetype": "racing_topdown",
  "summary": "Circuito 3 vueltas con túneles de boost y 3 rivales, pedido por el usuario",
  "visual": {"palette_name": "neon", "style_notes": "pista oscura, lineas de neón"},
  "player":   {"accel": 520.0, "turn_rate": 2.6, "max_speed": 640.0},
  "entities": [
    {"id": "rival_1", "visual": {"shape": "car", "color": "#ff2bd6"},
     "behaviors": ["waypoint_follow"], "params": {"speed": 480.0, "aggression": 0.4}},
    {"id": "boost_1", "visual": {"shape": "pad", "color": "#00ffd0"},
     "behaviors": ["booster"], "params": {"impulse": 260.0}}
  ],
  "levels": [
    {"name": "Circuito Nebulosa", "generator_params": {"size": "medium", "checkpoints": 4,
     "wall_density": 0.2}, "objectives": ["complete_3_laps"]}
  ],
  "mechanics": ["drift", "boost_pads", "lap_timer"],
  "rules": {"win": "finish_3_laps", "lose": "timer_zero", "timer_s": 180},
  "hud": ["speed", "lap", "timer"],
  "meta": {"prompt": "...", "seed": 123456, "generator": "llm", "version": 1}
}
```

Clave: `player`, `levels` y `rules` válidos cambian según el arquetipo
(un plataformas tiene jump_velocity; unas carreras tienen accel/turn_rate).
La IA rellena el esquema del género que eligió; nada más.

## 3. Arquetipos de proyecto (el corazón de la Fase 2)

Cada género es un módulo completo `hipergames/archetypes/<id>/` con:

| Archivo | Responsabilidad |
| --- | --- |
| `spec.py` | sub-esquema del género + validación + defaults seguros |
| `layout.py` | generador de nivel semilla (mismo spec+seed → mismo nivel) |
| `assemble.py` | construye la `.tscn` con la estructura PROPIA del género |
| `sprites.py` | pack visual del género (coches, tiles, personajes, balas) |
| `behaviors/` | biblioteca de comportamientos GDScript verificados |
| `playtest.gd.tpl` | driver de prueba automática del género |

Contenido inicial (cada uno es un juego real y distinto):

| Arquetipo | Mecánicas propias | Escena | Entidades | Ganar / Perder |
| --- | --- | --- | --- | --- |
| `platformer` (existe, migrará) | salto, gravedad, caídas | lateral con scroll | plataformas, coleccionables, patrullas | recoger todo / vidas 0 |
| `topdown_arena` | movimiento 8 direcciones + disparo | arena cerrada, oleadas | chase, shooter, balas, pickups | sobrevivir N oleadas / HP 0 |
| `racing_topdown` | acelerar, girar, drift, vueltas | circuito con muros y checkpoints | rivales por waypoints, boost pads | N vueltas / tiempo 0 |
| `runner` | avance automático + salto/esquivar | scroll por secciones | obstáculos, monedas, powerups | distancia X / choque |
| `survival` | recolectar, construir básico, ciclo día-noche | mapa con recursos y campamento | animales, recursos, enemigos nocturnos | sobrevivir X días / HP 0 |

## 4. Biblioteca de comportamientos (contenido NUEVO con partes verificadas)

La IA compone entidades con comportamientos pre-verificados, cada uno con
parámetros declarados:

- **movement**: `patrol`, `chase`, `flee`, `waypoint_follow`, `orbit`, `sine`
- **combat**: `contact_damage`, `shooter`, `hp`, `shield`
- **interaction**: `collectible`, `checkpoint`, `booster`, `door`, `portal`
- **systems**: `spawner_waves`, `timer`, `score`, `lives`

Combinación nueva = contenido nuevo (un `shooter` que patrulla waypoints no
existía antes como sprite ni como script). Para lo que la biblioteca no
cubre, la IA puede escribir **GDScript nuevo SOLO de entidad**, que pasa por:

1. `godot --headless --check-only` (sintaxis)
2. import + smoke test de la escena con la entidad
3. bucle de reparación: log real del error → LLM parchea → re-valida (máx. 3)

El código generado por la IA jamás toca: bucle principal, verificación,
seguridad ni el HUD base.

## 5. Pipeline v0.4 (fin a fin)

```
prompt (>= idea real; saludos ya rechazados en 0.3.1)
 → PLANNER IA v2 (catálogo de géneros + esquema GameSpec + biblioteca behaviors)
     → GameSpec JSON + summary "por qué cumple tu idea"
 → VALIDADOR DEL ARQUETIPO (errores → LLM, máx. 3 reintentos)
 → LAYOUT (semilla) → SPRITES (pack del género)
 → ENSAMBLADOR (tscn del género + scripts plantilla + behaviors [+ scripts IA])
 → VERIFICACIÓN GODOT OBLIGATORIA
     --import  → recursos válidos
     smoke 60 frames  → arranca sin SCRIPT ERROR
     PLAYTEST (driver: simula input N frames, comprueba invariantes del género,
               alcanza win/lose en fast-forward)
 → si falla: REPARACIÓN AUTOMÁTICA (error real → LLM → parche → re-verifica, máx. 3)
 → ESTADO FINAL HONESTO
     done_verified   = import + smoke + playtest OK
     done_unverified = Godot ausente (artefacto entregado PERO marcado)
     error           = IA caída | verificación fallida tras reparaciones
```

## 6. Qué demuestra cada etapa de verificación

| Etapa | Demuestra |
| --- | --- |
| `--import` | recursos y referencias del proyecto son válidos |
| smoke 60 frames | la escena principal carga y corre sin errores de script |
| playtest | el juego se JUEGA: input simulado mueve al jugador, el score/ciclo funciona, no hay SCRIPT ERROR en runtime |
| informe | incluido en el job (`verification.playtest`) y dentro del ZIP (`VERIFICACION.md`) |

## 7. Godot obligatorio (continuación de `hg godot`)

- Sin binario: job → `done_unverified` + guía visible; jamás "done" a secas.
- `hg godot install <ruta>` copia el binario a `~/.hipergames/bin/godot`,
  `chmod +x` y valida con `--version` antes de dar por buena la instalación.
- La búsqueda del binario headless aarch64/bionic que corre en Termux es una
  **validación en dispositivo real** (Fase 3): no se inventan URLs ni se
  anuncia éxito no comprobado.

## 8. Trazabilidad idea → juego

- `GameSpec.summary`: párrafo visible en la app: por qué este juego responde a la idea.
- Cada nivel/entidad puede llevar `from_prompt`: fragmento del texto que lo
  motivó; el README del ZIP incluye la tabla "tu pedido → elemento del juego".
- `verification` adjunta la evidencia del motor (comandos ejecutados, errores, resultado).

## 9. API v0.4 (aditiva, rompe nada de la 0.3)

- `generate`/`refine`/`jobs` sin cambios de firma; `brief` pasa a ser GameSpec v2.
- `jobs[].genre`, `jobs[].verified`, `jobs[].generator` (ya expuestos en 0.3.1).
- Nuevo: `GET /api/v1/genres` (arquetipos disponibles para la app).
- App v0.4: insignia "Verificado / Sin verificar", resumen IA, selector opcional
  de género ("auto" por defecto).

## 10. Orden de implementación (cierre verificable por paso)

| Paso | Entrega | Criterio de cierre |
| --- | --- | --- |
| 2.1 | GameSpec v2 + validador + planner v2 (platformer migrado) | suite completa en verde sin pérdida de funcionalidad |
| 2.2 | arquetipo `topdown_arena` + behaviors núcleo + pack sprites | "arena de disparos por oleadas" generado y verificado headless |
| 2.3 | arquetipo `racing_topdown` | "carreras con vueltas y boost" generado y verificado |
| 2.4 | arquetipos `runner` y `survival` | ídem, cada uno |
| 2.5 | scripts IA fuera de biblioteca + bucle de reparación | una mecánica nueva creada por la IA pasa el playtest |
| 2.6 | playtest driver + `done_verified`/`done_unverified` | sin Godot → unverified; con Godot → verified; errores → error |
| 2.7 | app v0.4 (contrato nuevo) | prueba de conexión real + insignias visibles |

## 11. Qué se conserva sin cambios

Administrador de proveedores (0.3), jobs con journal y WebSocket, seguridad
del token, instalador Termux automático, `hg` CLI, tests (se amplían por
arquetipo), política honesta de fallback (0.3.2).

## 12. Riesgos honestos

- **Godot en Termux**: requiere prueba real en el dispositivo del binario
  headless aarch64/bionic; si no corre, se investiga y se informa — nunca se simula.
- **Rendimiento**: playtest acotado (frames y timeout) para teléfonos lentos.
- **Modelos pequeños**: JSON roto se corrige con reintentos con el error;
  el modo básico sin IA sigue disponible y etiquetado.
