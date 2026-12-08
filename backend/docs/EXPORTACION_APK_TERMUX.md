# Exportación APK automática en Termux — investigación y mecanismos (0.3.4)

Objetivo: que hyperGames convierta el proyecto Godot generado por la IA en un
APK instalable **en el propio teléfono**, en segundo plano, sin PC, sin root,
sin proot y sin abrir Godot Editor. Este documento registra QUÉ se investigó,
QUÉ se implementó y CÓMO se demuestra cada afirmación.

## 0. Estado de la evidencia (sin engaños)

| Componente | Verificado en sandbox (suite simulada) | Verificado en dispositivo |
| --- | --- | --- |
| Detección/estado de la cadena (`apk/doctor`) | SÍ (test_apk.py, 30 pruebas) | pendiente (`hg apk`) |
| Plantillas: sufijo de build + enlace + verificación | SÍ | pendiente |
| Override AAPT2 en gradle.properties del proyecto | SÍ (idempotente) | pendiente (1er build gradle) |
| Exportación y verificación del APK (estructura, arm64, firma, tamaño) | SÍ | pendiente (`test_apk_device.py`) |
| Descarga del .tpz oficial para la versión exacta | mecanismo probado sin red | pendiente (descarga única ~1 GB) |
| Firma real con apksigner + instalación en Redmi A5 + juego iniciado | N/A aquí | **pendiente — requiere el teléfono** |

Nada de esto se declara "funciona en el teléfono" hasta ejecutar
`tests/test_apk_device.py` en el Redmi A5 y completar la lista manual del
paso 5 de ese script. El backend, por su parte, nunca marca un APK como
instalable sin las comprobaciones del paso 4.

## 1. Plantillas de exportación Godot (el problema real)

Síntoma observado en el dispositivo: "Godot 4.7.2.stable.termux instalado,
preset Android configurado, no encontramos plantillas en el directorio
habitual".

**Causa investigada**: Godot no busca `export_templates/4.7.2.stable`; busca
`export_templates/<NOMBRE COMPLETO DE SU PROPIA VERSIÓN>`. Una compilación
Termux reporta `4.7.2.stable.termux` (el sufijo es el nombre de build), así
que NO encuentra el directorio `4.7.2.stable` que crea el .tpz oficial. Es
exactamente el mismo fenómeno conocido de las compilaciones `custom_build`.

**Compatibilidad real** (lo que SÍ y NO es intercambiable):
- SÍ: el `Godot_v4.7.2.stable_export_templates.tpz` oficial de la MISMA
  versión numérica sirve para una compilación Termux del mismo tag: el .tpz
  contiene los binarios PRECOMPILADOS del motor para Android
  (`android_debug.apk`, `android_release.apk`) y el código fuente del
  Android Build Template (`android_source.zip`); son independientes del host.
  El .tpz incluye `version.txt` con la versión numérica: se verifica al
  instalar (si no coincide, se rechaza).
- NO: plantillas de otra versión, ni las de escritorio
  (`linux_release.x86_64`, etc.), ni un .tpz de otra versión numérica.

**Mecanismo implementado** (`exporter.py`):
1. `parse_godot_version()` corre `godot --version` y deduce fullname
   (`4.7.2.stable.termux`), versión numérica (`4.7.2.stable`) y tag de
   release (`4.7.2-stable`).
2. `templates_status()` busca el directorio exacto y, si no está, candidatos
   numéricamente equivalentes; reporta `ok | mismatch_name | missing |
   incomplete | incompatible` con el detalle en claro.
3. `ensure_templates()` instala el .tpz oficial de la versión numérica
   EXACTA (una sola vez, persistente, con verificación de `version.txt`) y
   crea el ENLACE `4.7.2.stable.termux -> 4.7.2.stable` que la compilación
   espera. Si el .tpz no corresponde a la versión del motor: se borra y se
   rechaza. Descarga manual equivalente: extraer `templates/` en
   `~/.local/share/godot/export_templates/<versión numérica>/`.
4. Persistencia: la descarga solo ocurre en `POST /api/v1/apk/setup` (acción
   explícita de la app); la generación automática nunca baja ~1 GB por
   sorpresa (`apk_download` por defecto False en la etapa de job).

## 2. AAPT2: la incompatibilidad real y el bypass (sin ediciones manuales)

**Problema investigado**: el Android Gradle Plugin descarga AAPT2 de Maven de
Google como binario Linux/glibc; Android usa Bionic y el teléfono es
ARM64 → "Exec format error". Es un problema conocido y documentado
(StackOverflow "AAPT2 error when building an Android app using gradle on
Termux", issues de termux-packages que citan la misma solución).

**Mecanismo oficial y limpio**: el propio AGP expone la propiedad
`android.aapt2FromMavenOverride`. Termux empaqueta AAPT2 compilado para
Android (paquete `aapt`, binario en
`/data/data/com.termux/files/usr/bin/aapt2`). El fix de la comunidad es
exactamente ese override (o sustituir el binario en build-tools; nosotros
NO toca build-tools: usamos la propiedad).

**Implementado** (`gradle_aapt2_override()`):
- Detección de arquitectura (`uname -m`) y de Termux (`TERMUX_VERSION`).
- Detección de la incompatibilidad: se EJECUTA el AAPT2 candidato; si falla
  con `OSError`/Exec format error se reporta como
  "binario glibc/x86 sobre Android-Bionic/ARM64" (nunca se asume).
- Escritura del override en el `gradle.properties` **del proyecto generado**
  (`<proyecto>/android/build/gradle.properties`), idempotente (re-ejecutar no
  duplica líneas; las claves que gestiona hyperGames se reescriben):
  ```properties
  # hipergames-aapt2-override
  android.aapt2FromMavenOverride=/data/data/com.termux/files/usr/bin/aapt2
  # hipergames: memoria ajustada para teléfonos (sin daemon)
  org.gradle.jvmargs=-Xmx1024m -XX:MaxMetaspaceSize=512m
  org.gradle.daemon=false
  ```
- Si el AAPT2 nativo no está: NO se escribe un override que apunte a la nada;
  se reporta `needs_setup` con el comando exacto (`pkg install aapt`), y el
  setup automático lo instala si se le pide.
- Errores registrados: si el export falla y la salida contiene "aapt2",
  "Exec format error", "zipalign", "JAVA_HOME", etc., el job cita la señal
  humana correspondiente en `apk.errors` (ver `_FAILURE_SIGNALS`).

**Nota sobre zipalign**: en el modo gradle AGP alinea con su propio código
Java (zipflinger), así que el `zipalign` glibc de build-tools no se invoca;
en el modo builtin Godot gestiona el alineado internamente. Si una versión
del motor invocara igualmente un binario glibc, el fallo queda clasificado
con la señal exacta y se recomienda el modo gradle.

## 3. Cadena completa: qué necesita cada modo

| Componente | Modo builtin (preferido) | Modo gradle |
| --- | --- | --- |
| Godot headless Termux | sí (hg godot) | sí |
| Plantillas (con enlace de sufijo) | android_debug/release.apk | + android_source.zip |
| JDK 17+ (Termux `openjdk-17`, aarch64) | sí | sí |
| apksigner ejecutable | sí (build-tools o `pkg install apksigner`; es shell+jar Java, corre en Termux) | (firma interna AGP; apksigner solo para VERIFICAR) |
| Android SDK | build-tools si la firma la hace apksigner externo | platforms/android-N + build-tools |
| AAPT2 nativo Termux | no necesario | sí + override |
| Gradle | no | wrapper del template (descarga única, caché en GRADLE_USER_HOME) |

- Selección automática: `doctor()` marca `builtin_ready` / `gradle_ready` con
  la lista EXACTA de lo que falta en cada modo; el pipeline usa builtin si
  está listo y si no gradle; si ninguno → `needs_setup`.
- Preparación automática (`POST /api/v1/apk/setup`, en 2º plano con logs):
  instala plantillas de la versión exacta, keystore, editor settings y, en
  Termux, los paquetes que falten (`pkg install -y aapt|apksigner|openjdk-17`)
  — todo sin root.
- Keystore: debug persistente en `~/.hipergames/keystore/debug.keystore`
  generado con `keytool` (alias androiddebugkey, pass "android"); se inyecta
  en el preset Android del proyecto (idempotente) y en
  `editor_settings-4.tres` (`export/android/*`). La app no pide nada al
  usuario.

## 4. Integración con el pipeline y la app

1. El job genera el proyecto (IA/planner) y lo verifica con Godot headless
   (v0.3.3, estricta).
2. Etapa `exporting_apk` (progreso 90) en el MISMO job, en 2º plano:
   `exporter.export_apk()` — plantillas, keystore, editor settings, preset,
   export headless, verificación.
3. Verificación del APK (evidencia): `AndroidManifest.xml` + `classes.dex`,
   `lib/arm64-v8a/*.so` (ARM64 obligatorio), entradas de firma en META-INF,
   tamaño >= 3 MB, y `apksigner verify --print-certs` si apksigner existe
   (si no: `verified_by: "estructura"` — downgrade declarado, nunca oculto).
4. Estados honestos en `job.snapshot()["apk"]`:
   `ok | failed | skipped | needs_setup` + `apk_ready` (true SOLO con ok) +
   errores citados línea a línea. NINGÚN estado fallido entrega APK.
5. Endpoints:
   - `GET /api/v1/apk/doctor` — radiografía rápida (sin instalar nada).
   - `POST /api/v1/apk/setup` + `GET /api/v1/apk/setup/{id}` — preparación
     en 2º plano con progreso paso a paso.
   - `GET /api/v1/jobs/{id}/apk` — el APK instalable (409 si no hay APK
     válido: la app solo muestra el botón Instalar con `apk_ready: true`).
6. Terminal: `hg apk` imprime la radiografía y la guía exacta.

## 5. Prueba de dispositivo («El Templo Perdido», Redmi A5)

```bash
hg start
cd ~/hipergames/backend/tests && python test_apk_device.py
```

El script: doctor → setup automático si falta algo (con progreso) → genera
«El Templo Perdido» → espera verify + export → descarga el APK → verifica
apksigner/arm64/tamaño de forma INDEPENDIENTE del backend → guarda el APK en
`/sdcard/HiperGames/El_Templo_Perdido.apk` → imprime la lista manual de 7
comprobaciones en el teléfono (instalar, iniciar, saltar, HUD, enemigos,
respawn, victoria). La salida completa del script + la lista confirmada son
la evidencia que hay que enviar. "Código de salida 0" NO se acepta como
prueba: cada paso imprime su evidencia y los pasos manuales quedan
explícitamente PENDIENTES.

## 6. Restricciones respetadas

- Sin PC, sin root, sin proot/Debian: todo son paquetes Termux nativos
  (openjdk-17, aapt, apksigner) + descargas oficiales (plantillas Godot,
  SDK/Gradle por su propio wrapper).
- Sin abrir Godot Editor: `godot --headless --export-debug` + editor settings
  escritos por el backend.
- No rompe 0.3.x: la etapa APK es aditiva; sin cadena lista el job sigue
  entregando el ZIP del proyecto (con `apk.status` honesto). Todas las 82
  comprobaciones de 0.3.3 siguen pasando (la suite 0.3.4 llega a 118).
- Operaciones pesadas en 2º plano: setup y exportación corren en tareas del
  backend con logs consultables por la app.

## 10. Anexo 0.5.1 — cadena ejecutada con componentes REALES (sandbox x86_64)

La tabla del §0 se actualiza con lo demostrado en 0.5.1 (ver
`docs/EVIDENCIA_0.5.1.md`):

| Componente | Sandbox simulado | Sandbox REAL (0.5.1) | Dispositivo |
| --- | --- | --- | --- |
| Plantillas: sufijo de build + enlace + verificación | SÍ | **SÍ** (motor oficial 4.7.2.official + enlace automático) | pendiente |
| Export builtin + firma | SÍ | **SÍ** (3 APKs de 27 MB, arm64, `apksigner verify` rc=0) | pendiente |
| Descarga del .tpz oficial | mecanismo | URL corregida (guion) y asset real 4.7.2-stable comprobado; tpz de 1,2 GB ya descargado e inspeccionado en sandbox | pendiente |
| AAPT2 | override idempotente | **SÍ** (aapt2 2.19-10229193 de build-tools/34.0.0 ejecutado por el motor) | en Termux el glibc sigue incompat. (pkg aapt) |

Hallazgos 0.5.1 que afectan al teléfono EXACTAMENTE igual que al sandbox:

1. `keystore/debug_password` (Godot 4.7) — sin esa opción el export aborta;
   el preset lleva ahora ambos nombres (`debug_pass` y `debug_password`).
2. `textures/vram_compression/import_etc2_astc=true` en project.godot — sin
   ella el export aborta ("ETC2/ASTC texture compression is required").
3. El SDK necesita `platform-tools` además de build-tools (adb).
4. WAV con chunk `data` impar → ERROR interno del importador 4.7.2; los SFX
   son PCM 16-bit desde 0.5.1.
5. La URL del .tpz usa el TAG con GUION (`Godot_v4.7.2-stable_...`): la
   descarga única de `apk/setup` ya apunta al nombre real del asset.

Requisito nuevo del motor descubierto al ejecutar la cadena real: Godot
busca las plantillas en SU ruta por defecto (`$XDG_DATA_HOME/godot/export_templates`
o `~/.local/share/godot/export_templates`), NO en `HIPERGAMES_TEMPLATES_DIR`;
esa variable solo ordena donde el BACKEND busca/instala. En Termux la ruta por
defecto coincide con el diseño 0.3.4, por lo que no cambia nada en el teléfono.
