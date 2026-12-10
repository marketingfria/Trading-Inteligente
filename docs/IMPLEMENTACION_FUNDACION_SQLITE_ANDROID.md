# Implementación inicial de la fundación SQLite Android

**Estado:** fundación SQLite implementada y comprobada por CI. El APK del commit `e2cbb582cd22f13d41b2b6902288f7cca4e525fc` incluye una prueba diagnóstica que abre la base desde el almacenamiento privado de Android. CI Android y Python: **SUCCESS** (runs `48552013030` y `48552013044`). Validación en un dispositivo Android real todavía pendiente.  
**Rama:** `feature/platform-neutral-domain-contracts`  
**Alcance:** infraestructura local SQLite y compatibilidad diagnóstica; todavía no hay operaciones económicas ni trading PAPER.

## Archivos

- `engine/trading_engine/android_database.py`
- `engine/tests/test_android_database.py`
- `android/app/src/main/python/android_smoke.py`
- `android/app/src/main/java/com/marketingfria/tradinginteligente/MainActivity.kt`

## Qué implementa la fundación

1. Apertura de una base SQLite mediante ruta indicada por Android; el llamador debe suministrar una ruta del almacenamiento privado de la aplicación.
2. Configuración de claves foráneas, timeout de espera y sincronización FULL.
3. Modo WAL en bases persistentes.
4. Migraciones secuenciales versionadas mediante `PRAGMA user_version`.
5. Historial de migraciones con checksum SHA-256, protegido contra UPDATE y DELETE.
6. Aplicación transaccional de migraciones; un fallo revierte DDL, historial y versión.
7. Rechazo de esquemas creados por versiones más nuevas de la aplicación.
8. Comprobación de integridad SQLite y claves foráneas.

## Prueba diagnóstica Android incluida

El botón **Comprobar motor Python** ejecuta, mediante Chaquopy, una prueba de la base en el directorio privado de la aplicación. Comprueba:

- Apertura de la base `paper-store.sqlite3`.
- Activación de WAL y claves foráneas.
- Versión inicial de esquema igual a 1.
- Escritura y lectura de un marcador después de cerrar y reabrir la conexión.
- Que el historial de migraciones no se duplique al reabrir.
- Que el marcador de la base PAPER conserva el identificador del proceso anterior; tras cerrar y volver a iniciar la app, el resultado se informa por separado como `PASS` o `PENDING_RESTART`.

La pantalla también muestra el resultado de esta comprobación. La prueba no equivale a persistencia de una cartera PAPER: solo verifica la infraestructura SQLite y un marcador técnico.

La comprobación entre procesos ahora cubre también el marcador técnico de `paper-store.sqlite3`, además de los almacenes de claves confiables y anti-repetición. Esto demuestra que la base SQLite inicial sobrevive al reinicio del proceso, pero no demuestra todavía la recuperación de cartera, ledger, reservas, órdenes ni posiciones: esas tablas económicas aún no existen.

## Qué NO implementa

Esta entrega no crea cartera, ledger, depósitos, retiros, reservas, órdenes, cotizaciones, fills ni posiciones. Tampoco conecta la base con un runtime PAPER operativo ni con Binance.

La decisión sobre TEXT decimal canónico frente a enteros escalados debe cerrarse y validarse antes de crear tablas económicas. No se convierte la prueba diagnóstica actual en una cartera PAPER por simple reutilización.

## Pruebas y estado de CI

- Pruebas de creación y reapertura de base.
- Configuración de PRAGMA y WAL.
- Historial inmutable.
- Rechazo de versiones futuras y checksums alterados.
- Rollback de migración fallida.
- Rechazo de secuencias de migración discontinuas.
- Compatibilidad con SQLite en memoria para pruebas.
- CI Android: run `48552013030`, **SUCCESS**, commit `e2cbb582cd22f13d41b2b6902288f7cca4e525fc`.
- CI Python: run `48552013044`, **SUCCESS**, mismo commit.

CI confirma compilación y pruebas automatizadas; no sustituye la validación física en el teléfono.

## Siguiente puerta de implementación

1. Instalar y ejecutar este APK en un dispositivo Android real; comprobar WAL, migración, escritura y reapertura, y completar la prueba de cierre/reinicio de proceso.
2. Cerrar la representación decimal y validarla con pruebas de round-trip, precisión y comportamiento real de Chaquopy/SQLite.
3. Diseñar y añadir las tablas económicas mediante migraciones pequeñas, comenzando por cartera y ledger append-only.
4. Conectar Kotlin solo mediante comandos/consultas acotados; Python mantiene la propiedad exclusiva de las escrituras económicas.

Hasta superar estas puertas, el motor permanece detenido y PAPER no crea fills ni modifica inventario.
