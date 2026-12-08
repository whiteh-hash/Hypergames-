# hyperGames

**Objetivo:** un motor que crea videojuegos independientes a partir de las ideas de cada usuario. No un juego base con nombres, colores o escenarios cambiados.

## Estado del repositorio

Este repositorio es público y se distribuye bajo **Apache License 2.0**. El backend heredado se incorpora como material de desarrollo y debe superar auditoría y validación antes de considerarse arquitectura aceptada.

Las etiquetas de versión presentes en paquetes o documentos heredados (por ejemplo, 0.6.0, 0.6.1 o 1.0) identifican esos artefactos históricos; **no son versiones oficiales aceptadas de hyperGames**.

## Principios no negociables

1. Cada solicitud genera un proyecto Godot nuevo e independiente.
2. Se permite reutilizar infraestructura técnica genérica; no se permite reutilizar un videojuego como plantilla encubierta.
3. La IA real debe autorar el diseño y el contenido específico de cada juego.
4. Una corrección del motor debe probarse generando proyectos nuevos; no basta con parchear una APK ya generada.
5. Compilar no equivale a demostrar jugabilidad.
6. Los resultados deben acompañarse de proyectos, APKs, hashes, logs y evidencia visual verificable.
7. Los mocks solo sirven para pruebas aisladas y nunca se presentan como generaciones de IA real.

## Ruta de generación en desarrollo

La ruta activa del backend está migrando a autoría directa por LLM: el modelo
debe escribir el proyecto Godot completo (escenas, scripts, shaders, arte,
controles, UI y pruebas), no elegir una plantilla de juego ni limitarse a
rellenar un DesignDoc cerrado. El backend valida el manifiesto y ejecuta
Godot real para importar, iniciar y correr el playtest incluido.

La nueva ruta está en `backend/hipergames/godot_agent.py` y se integra desde
`jobs.py`. El builder heredado ya no debe usarse para generar juegos; queda
como infraestructura de empaquetado/compatibilidad. Las pruebas con fixtures
comprueban el contrato y la integración del motor, pero **no prueban creatividad
de un LLM real**. La primera prueba creativa pendiente debe usar una API Key
privada, generar dos proyectos diferentes y conservar evidencia de ambos.

## Estructura

- `backend/`: servicio y constructor de proyectos.
- `tests/`: pruebas unitarias, integración y validación con Godot real.
- `.github/workflows/`: CI reproducible en GitHub Actions.
- `docs/`: arquitectura, decisiones y evidencias.

## Política de versiones y aceptación

hyperGames no asignará versiones oficiales por cambios cosméticos, reorganizaciones, actualizaciones de dependencias o simples incrementos de numeración.

La primera versión oficial se declarará únicamente cuando la arquitectura pueda, de forma reproducible:

- recibir una idea y producir un videojuego nuevo, no una variante de una plantilla de juego;
- usar un proveedor LLM real para diseñar cada juego;
- construir proyectos Godot independientes con mecánicas, escenas, recursos y controles coherentes con cada diseño;
- validar el comportamiento del juego, sus objetivos y sus estados, no solo la sintaxis o la compilación;
- generar evidencia verificable vinculada al commit y al artefacto exactos;
- repetir el proceso con varios géneros sin depender de parches manuales específicos para cada juego.

Hasta entonces, el repositorio permanece en **desarrollo previo a la primera versión aceptada**. Los números de versión de paquetes anteriores se conservan como procedencia técnica, no como declaración de madurez.

## Seguridad

- Nunca subir API keys, tokens personales de GitHub, keystores ni contraseñas.
- Usar GitHub Actions Secrets para credenciales de CI.
- Mantener el backend ligado a `127.0.0.1` por defecto.
- Excluir datos locales, artefactos generados y cachés.

## Criterio de aceptación

Un cambio solo se acepta cuando las pruebas pertinentes pasan y la evidencia corresponde al artefacto exacto generado por ese commit. Los resultados de mocks, Godot real con fixtures y generación con LLM real deben informarse por separado.
