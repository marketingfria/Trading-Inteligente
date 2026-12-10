# Implementación inicial de la fundación SQLite Android

**Estado:** código inicial creado; CI Android y Python superado en el commit `4e133a5b1bd81f1408be244e6fdd8de4a3736771` y CI de documentación superado en `22ab7c6ec62846b9b6eb4c98b6165308a518f9e4`. Validación en dispositivo Android real pendiente.  
**Rama:** `feature/platform-neutral-domain-contracts`  
**Alcance:** infraestructura local SQLite, sin operaciones económicas ni trading.

## Archivos

- `engine/trading_engine/android_database.py`
- `engine/tests/test_android_database.py`

## Qué implementa

1. Apertura de una base SQLite mediante ruta indicada por Android; el llamador debe suministrar una ruta del almacenamiento privado de la aplicación.
2. Configuración de claves foráneas, timeout de espera y sincronización FULL.
3. Modo WAL en bases persistentes.
4. Migraciones secuenciales versionadas mediante `PRAGMA user_version`.
5. Historial de migraciones con checksum SHA-256, protegido contra UPDATE y DELETE.
6. Aplicación transaccional de migraciones; un fallo revierte DDL, historial y versión.
7. Rechazo de esquemas creados por versiones más nuevas de la aplicación.
8. Comprobación de integridad SQLite y claves foráneas.

## Qué NO implementa

Esta entrega no crea cartera, ledger, depósitos, retiros, reservas, órdenes, cotizaciones, fills ni posiciones. Tampoco conecta la base con la pantalla Android, el runtime del motor o Binance.

La decisión sobre TEXT decimal canónico frente a enteros escalados sigue abierta y debe validarse antes de crear tablas económicas. No se convierte la prueba diagnóstica actual en una cartera PAPER por simple reutilización.

## Pruebas añadidas

- Creación y reapertura de base.
- Configuración de PRAGMA y WAL.
- Historial inmutable.
- Rechazo de versiones futuras y checksums alterados.
- Rollback de migración fallida.
- Rechazo de secuencias de migración discontinuas.
- Compatibilidad con SQLite en memoria para pruebas.

## Siguiente puerta de implementación

1. Obtener CI verde en el SHA exacto que contiene esta entrega.
2. Validar en un dispositivo Android real que Chaquopy/CPython 3.11 abre la base en el directorio privado, activa WAL, aplica migraciones y sobrevive al cierre/reapertura del proceso.
3. Comparar y cerrar la representación decimal con pruebas de round-trip y precisión.
4. Diseñar y añadir las tablas económicas por migraciones pequeñas, comenzando por cartera y ledger append-only.
5. Conectar Kotlin solo mediante comandos/consultas acotados; Python mantiene la propiedad exclusiva de las escrituras económicas.

Hasta superar estas puertas, el motor permanece detenido y PAPER no crea fills ni modifica inventario.
