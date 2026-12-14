# Auditoría del almacén económico SQLite Android

**Fecha:** 10 de diciembre de 2026  
**Rama:** `feature/platform-neutral-domain-contracts`  
**Commit base revisado:** `bc2780fb5eaebdba873f83b5cd059f9733eecd9e`  
**Tipo:** revisión estática; no modifica ni habilita operaciones PAPER.

## 1. Conclusión

La prueba física Android confirma que Chaquopy, SQLite y la serialización decimal funcionan en los escenarios concretos ejecutados. Sin embargo, **no valida todavía un único almacén PAPER integrado**. La inspección detectó una separación entre la base de metadatos/migraciones y la base de cartera/ledger, además de invariantes contables que hoy dependen exclusivamente de que todos los escritores utilicen la API Python.

No se deben crear todavía órdenes, reservas, fills ni posiciones. Primero hay que consolidar una sola base y endurecer el ledger.

## 2. Hallazgo crítico: dos bases distintas

En `android_smoke.py` se abren dos archivos:

- `paper-store.sqlite3`: creado mediante `connect_local_database()`; contiene `paper_store_metadata` y `paper_schema_migrations`. Es el archivo que verifica WAL, versión de esquema y marcador entre procesos.
- `paper-wallet.sqlite3`: creado mediante `SQLitePaperStore`; contiene cartera y ledger. Aquí se prueba el depósito mínimo de `0.00000001`, el almacenamiento TEXT y la reapertura.

Por tanto, el resultado físico **no demuestra que la base que contiene el ledger use el historial de migraciones, checksum, verificación de integridad y marcador entre procesos de la otra base**. La reapertura de la cartera y su prueba Decimal se hacen dentro de una misma ejecución del proceso. La prueba entre procesos corresponde al archivo de metadatos, no al ledger.

La interfaz puede mostrar ambos resultados como pruebas superadas, pero no deben interpretarse como una única persistencia económica ya integrada.

## 3. Hallazgos importantes en `local_store.py`

### 3.1 Migraciones económicas más débiles que la fundación

`SQLitePaperStore.initialize()` mantiene su propia tabla `schema_migrations`, distinta de `paper_schema_migrations`. Solo registra versión 1 y no conserva nombre/checksum ni bloquea explícitamente versiones futuras o historiales desconocidos. La lectura del conjunto de versiones se hace antes de `BEGIN IMMEDIATE`, por lo que la inicialización concurrente merece una prueba específica.

No es correcto mantener dos sistemas de migración independientes para el almacén que finalmente será el mismo archivo.

### 3.2 Invariantes del ledger no están protegidas en SQLite

La tabla `paper_ledger_entries` tiene claves foráneas, tipos enumerados, moneda USDT, clave idempotente única, una sola entrada inicial por cartera y triggers append-only. Es una buena base.

Pero `amount` es TEXT sin validación SQL del signo ni relación entre `entry_type` y el importe. La API Python impide movimientos de depósito/retiro inválidos, pero la base todavía permite insertar directamente, por ejemplo, un depósito negativo o un retiro positivo. Al leer, `_decimal_from_storage()` comprueba canonicalización y tipo TEXT, pero no verifica la coherencia económica entre tipo y signo.

El ledger append-only evita editar o borrar filas existentes; no evita que se inserte una fila económicamente inválida.

### 3.3 Integridad global y unicidad de cartera

La API serializa escrituras con `BEGIN IMMEDIATE` y protege los retiros frente a saldo negativo dentro de esa transacción. También compara el contenido cuando se reutiliza una clave idempotente. Esos controles son positivos.

Falta, sin embargo, una validación de integridad económica al abrir/recuperar el almacén: que exista exactamente una cartera activa, que haya exactamente un depósito inicial positivo, que todos los tipos tengan el signo esperado y que la suma del ledger sea coherente. No se debe “reparar” automáticamente una discrepancia.

## 4. Lo que sí está demostrado

- Los valores decimales se canonicalizan y se rechazan floats, booleanos, exponentes, espacios, signos más, separadores locales y precisión superior a 8 decimales.
- La prueba Chaquopy/SQLite conserva `0.00000001` como TEXT y reconstruye `1000.00000001` en la reapertura de la conexión/almacén.
- El ledger implementa transacciones para creación inicial y movimientos de efectivo, idempotencia por clave, rechazo de retiros que dejarían saldo negativo y triggers contra UPDATE/DELETE.
- La fundación separada implementa WAL, migraciones transaccionales con checksum, bloqueo de historial y comprobaciones `quick_check` / `foreign_key_check`.
- El CI de código asociado a `e8f21b7fb25408ecf98a7149396d4bd3932cc620` pasó Python y Android. El commit documental posterior `bc2780f...` no tiene ejecución propia de CI; no se atribuye a ese SHA un resultado que no se ejecutó.

## 5. Plan de corrección recomendado

1. **Unificar el archivo:** la cartera/ledger debe vivir en el mismo archivo administrado por `connect_local_database()`. No duplicar conexión, WAL ni migraciones.
2. **Unificar migraciones:** incorporar tablas económicas como migraciones versionadas con checksum, transacción y detección de downgrade/futuro; no conservar un segundo historial paralelo.
3. **Endurecer restricciones:** validar importe canónico, signo por tipo y reglas de depósito inicial en la capa de dominio y, donde SQLite lo permita de forma fiable, con CHECK/índices/triggers.
4. **Auditar al recuperar:** comprobar integridad física, historial, cartera única, depósito inicial, tipos/signos, idempotencia y balance no negativo. Ante inconsistencia, bloquear y conservar evidencia; nunca compensar inventando movimientos.
5. **Pruebas de fallos y concurrencia:** dos inicializaciones simultáneas, dos retiros concurrentes, repetición de clave igual/distinta, interrupción antes/después de COMMIT, base con versión futura, migración fallida y filas insertadas directamente con signos inválidos.
6. **Prueba física posterior:** ejecutar el smoke contra el archivo económico unificado y comprobar persistencia real tras forzar detención y volver a abrir la app.

## 6. Decisión y límites

- No se cambia el APK, Kotlin, Manifest, runtime ni backend en esta auditoría.
- No se implementan fills, posiciones, matching ni ejecución.
- La política de riesgo continúa sin aprobarse y no existe autorización de ejecución.
- El siguiente cambio de código, cuando se implemente, debe ser la unificación de la base y el endurecimiento del ledger, acompañado de pruebas; no añadir más entidades económicas antes de cerrar esa puerta.
