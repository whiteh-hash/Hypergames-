# hyperGames Backend

> **Estado:** desarrollo previo a la primera versión aceptada. El paquete
> histórico `HiperGames_backend_0.6.1.tgz` es procedencia del código, no una
> release oficial ni evidencia de que la arquitectura objetivo esté aceptada.

## Arquitectura activa

La ruta de generación ya no utiliza DesignDoc, catálogos cerrados, arquetipos
ni plantillas de juego. Los módulos heredados de esa ruta se retiraron del
repositorio.

1. El usuario describe el juego en un prompt.
2. `providers.py` conecta con el proveedor LLM configurado.
3. `godot_agent.py` aplica el system prompt de ingeniería Godot y solicita un
   manifiesto con el árbol completo de archivos del proyecto.
4. El backend valida el manifiesto: rutas seguras, límites, proyecto Godot,
   escena principal, GDScript, playtest y preset Android ARM64.
5. El backend escribe los archivos que entregó el modelo. No los sustituye por
   componentes de una plantilla.
6. Godot real importa el proyecto, ejecuta la escena y lanza
   `tests/playtest.gd`.
7. Si Godot encuentra errores, el agente recibe el diagnóstico y puede reparar
   una vez el mismo proyecto. No se cambia silenciosamente a otro juego.
8. `artifacts.py` empaqueta el proyecto. `exporter.py` intenta producir el APK
   cuando la cadena de exportación está instalada.

## Módulos

- `godot_agent.py`: system prompt, contrato de manifiesto, escritura segura,
  inspección del proyecto padre y reparación con errores del motor.
- `godot_probe.py`: consulta Godot ClassDB en tiempo real para pasar al LLM el
  inventario real de clases del motor instalado; si Godot falta, informa que
  no pudo inspeccionarlo en vez de inventar una lista.
- `providers.py`: catálogo de proveedores, conexión OpenAI-compatible,
  validación de API Key, consulta dinámica de modelos y almacenamiento privado.
- `jobs.py`: ciclo de vida, journal, refinamientos y pipeline.
- `verify.py`: importación, smoke test y playtest con Godot.
- `artifacts.py`: empaquetado ZIP; no crea escenas ni contenido.
- `exporter.py`: preparación y exportación APK.
- `prompt_policy.py`: evita gastar llamadas ante saludos o pruebas de conexión.
- `errors.py`: errores tipados del proveedor y del contrato de autoría.

## Configuración de proveedores

La configuración se realiza desde el centro de IA de la app o mediante
`PUT /api/v1/providers/active`. El backend verifica la conexión antes de
activar el proveedor, salvo que el usuario solicite explícitamente guardar una
configuración sin verificar.

Groq está disponible como proveedor OpenAI-compatible:

- Base URL: `https://api.groq.com/openai/v1`
- Modelo inicial sugerido: `openai/gpt-oss-20b`
- La lista de modelos se consulta dinámicamente desde el proveedor; el modelo
  debe verificarse con la cuenta concreta antes de generar.

La API Key se almacena en `~/.hipergames/providers.json` con permisos
restrictivos (archivo `0600`, directorio `0700`). No se escribe en el
repositorio ni se devuelve completa en respuestas. Las claves Groq con prefijo
`gsk_` también se redactan en los logs.

No pegues claves en issues, commits, prompts públicos ni logs. Si una clave se
expone, revócala y crea otra.

## Pruebas y qué demuestran

- `test_godot_agent.py`: contrato del manifiesto, escritura de archivos,
  protección contra rutas inseguras, preset Android y redacción de secretos.
- `test_verify.py`: política honesta de importación y ejecución ante fallos.
- `test_playtest.py`: clasificación de resultados del playtest.
- `test_github.py`: publicación y operaciones GitHub.
- `test_apk.py`: exportación con toolchain simulado; no es una APK real.
- `real_godot_check.py`: instala Godot oficial 4.7.2 en GitHub Actions y usa
  un manifiesto fijo de fixture para comprobar importación, smoke y playtest
  con el motor real.

**Límite de evidencia:** los fixtures simulan la respuesta del LLM. La prueba
de Godot real demuestra que el motor puede importar y ejecutar un proyecto
escrito por el agente de pruebas; no demuestra que un proveedor externo pueda
diseñar creativamente un juego. Esa prueba sigue pendiente.

Para ejecutar las regresiones:

```bash
cd backend
python tests/run_tests.py
```

## Criterio de aceptación creativa

La arquitectura no se declara aceptada hasta que un proveedor LLM real, con una
API Key privada configurada en el backend, reciba al menos dos prompts
sustancialmente distintos y produzca proyectos también distintos en escenas,
mecánicas, scripts, recursos y objetivos. Cada proyecto debe importarse,
ejecutarse y superar pruebas que comprueben las mecánicas solicitadas. La
evidencia debe incluir manifiestos, archivos, logs, resultados de Godot y
artefactos asociados al commit exacto.

No se crea una release oficial por pasar pruebas de fixtures, por compilar un
proyecto mínimo ni por incrementar un número de versión.
