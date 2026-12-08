# hyperGames

**Objetivo:** un motor que crea videojuegos independientes a partir de las ideas de cada usuario. No un juego base con nombres, colores o escenarios cambiados.

## Estado del repositorio

Este repositorio acaba de inicializarse. La base de trabajo entregada para integrar es **HiperGames Backend 0.6.1**. No se declara todavía que el código esté integrado, probado ni reproducible aquí.

## Principios no negociables

1. Cada solicitud genera un proyecto Godot nuevo e independiente.
2. Se permite reutilizar infraestructura técnica genérica; no se permite reutilizar un videojuego como plantilla encubierta.
3. La IA real debe autorar el diseño y el contenido específico de cada juego.
4. Una corrección del motor debe probarse generando proyectos nuevos; no basta con parchear una APK ya generada.
5. Compilar no equivale a demostrar jugabilidad.
6. Los resultados deben acompañarse de proyectos, APKs, hashes, logs y evidencia visual verificable.
7. Los mocks solo sirven para pruebas aisladas y nunca se presentan como generaciones de IA real.

## Estructura prevista

- `backend/`: servicio y constructor de proyectos.
- `tests/`: pruebas unitarias, integración y validación con Godot real.
- `.github/workflows/`: CI reproducible en GitHub Actions.
- `docs/`: arquitectura, decisiones y evidencias.

## Base de integración

El paquete 0.6.1 se debe incorporar conservando su historial de versión como punto de partida, y después auditarlo. No se debe afirmar que esta copia del repositorio contiene esa base hasta que los archivos estén realmente versionados.

## Seguridad

- Nunca subir API keys, tokens personales de GitHub, keystores ni contraseñas.
- Usar GitHub Actions Secrets para credenciales de CI.
- Mantener el backend ligado a `127.0.0.1` por defecto.
- Revisar la visibilidad del repositorio antes de subir código o documentación sensible.

## Criterio de aceptación

Un cambio solo se acepta cuando las pruebas pertinentes pasan y la evidencia corresponde al artefacto exacto generado por ese commit. Para aceptar el motor como fábrica de videojuegos, se deben generar con un proveedor LLM real varios juegos de géneros distintos, inspeccionar sus proyectos y demostrar que son independientes y jugables.
