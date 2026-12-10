# Auditoría de persistencia local Android — Trading Inteligente

**Fecha:** 10 de diciembre de 2026  
**Rama auditada:** `feature/platform-neutral-domain-contracts`  
**Estado:** auditoría de solo lectura; no implementa ni habilita PAPER local.

## 1. Conclusión ejecutiva

La arquitectura Android-first está registrada y su commit documental `85378c451bc977841579c41623ab0080d61df5ad` pasó GitHub Actions. Sin embargo, el repositorio todavía no contiene una persistencia local de cartera/PAPER integrada en Android.

El prototipo Android actual comprueba compatibilidad de CPython, contratos portables, SQLAlchemy/SQLite y dos almacenes de seguridad (claves confiables y protección anti-repetición). La prueba de reinicio verifica que esos registros sobreviven a un cambio de proceso. **No demuestra persistencia de cartera, libro contable, órdenes, reservas, fills, posiciones ni recuperación de un ciclo PAPER.**

Por tanto, SQLite sigue siendo una elección arquitectónica inicial, no una capacidad operativa ya implementada.

## 2. Evidencia encontrada en la rama

### Android

- Proyecto nativo Kotlin + Chaquopy con CPython 3.11.
- `MainActivity.kt` presenta una pantalla de diagnóstico y ejecuta la prueba Python en un executor; no inicia un motor de trading.
- `AndroidManifest.xml` declara únicamente la aplicación y la actividad principal. No declara permisos de red ni un servicio en primer plano.
- `android/app/build.gradle.kts` instala `engine/requirements-android.txt`, que incluye SQLAlchemy 2.0.59 y dependencias criptográficas.
- No aparece una implementación Android de Room, un repositorio local de cartera/PAPER, migraciones SQLite de trading ni un Foreground Service.
- El README Android identifica expresamente el APK como prototipo de compatibilidad y excluye feed Binance, reservas, fills, posiciones y ciclo de trading.

### Python integrado

- `engine/trading_engine/android_persistence.py` es una prueba de durabilidad entre procesos. Usa SQLite para un marcador y comprueba la presencia de registros en los almacenes de claves confiables y anti-repetición.
- `engine/tests/test_android_persistence.py` valida el marcador de proceso nuevo y el fallo cerrado si faltan registros de seguridad.
- `engine/trading_engine/runtime.py` devuelve siempre el estado inicial PAPER/STOPPED, desconectado y sin trading real.
- La prueba de compatibilidad no ejecuta los servicios PAPER del backend: el README explica que sus DTO actuales todavía dependen de Pydantic/FastAPI.

### Backend existente

El backend sí contiene una base funcional de persistencia PAPER, pero está construida con SQLAlchemy y migraciones Alembic para el runtime de servidor. Entre sus entidades actuales están:

- cartera y `ledger_entries`;
- órdenes e historial de eventos;
- evaluaciones preoperación append-only;
- cotizaciones de mercado;
- reglas de mercado y políticas de costes versionadas;
- reservas de efectivo, movimientos append-only y proyección de estado;
- registros de eventos de ejecución y fills;
- posiciones y auditorías.

El servicio de reservas valida el libro, el saldo disponible, las reglas aprobadas, la idempotencia y las proyecciones dentro de transacciones. Esa semántica contable debe preservarse; no basta con copiar tablas o crear un SQLite vacío en Android.

## 3. Decisión técnica recomendada

**No trasladar ahora el backend completo ni crear un servicio Android que escriba directamente en tablas.** Primero definir una capa de persistencia local de dominio, independiente de FastAPI, que sea llamada por Python/Chaquopy. Kotlin supervisará el ciclo de vida y los controles, pero no duplicará reglas contables ni escribirá directamente en el libro.

La base local debe vivir en el almacenamiento privado de la aplicación. La primera implementación debe ser un único almacén transaccional de PAPER, separado de los almacenes de seguridad existentes hasta que se diseñe y pruebe una razón concreta para unificarlos.

Antes de implementar, cerrar estos puntos:

1. **Contrato y migraciones:** versión de esquema explícita, migraciones secuenciales, transacción de migración, detección de downgrade y fallo cerrado si la base no puede actualizarse.
2. **Precisión monetaria:** no asumir que `NUMERIC(24,8)` de SQLAlchemy conserva precisión decimal exacta en SQLite. Definir almacenamiento decimal canónico (por ejemplo, texto decimal normalizado) y hacer cálculos con `Decimal`; documentar escalas por activo y redondeos.
3. **Atomicidad:** una única transacción local debe abarcar cada cambio económico relacionado. Reserva, movimientos, estado proyectado y evento correspondiente no pueden quedar parcialmente aplicados.
4. **Idempotencia:** claves únicas para comandos y eventos; repetir una petición después de un cierre inesperado debe devolver el resultado existente o bloquear un conflicto, nunca duplicar dinero, reserva o movimiento.
5. **Auditoría:** libros y movimientos append-only; proyecciones reconstruibles/verificables; restricciones de unicidad, checks y claves foráneas equivalentes a las reglas ya probadas en backend.
6. **Recuperación:** al abrir o reanudar, verificar integridad SQLite, versión de esquema, reservas/movimientos, libro y proyecciones. Ante discrepancia, dejar PAPER bloqueado/PAUSED y no “reparar” inventando movimientos.
7. **Concurrencia:** definir un único propietario de escrituras y política de bloqueo/timeout. No permitir que Kotlin y Python modifiquen simultáneamente el mismo estado económico por caminos distintos.
8. **Ciclo de vida:** persistir antes de confirmar una acción a la interfaz; no depender de memoria volátil para estado de órdenes, reservas o posiciones.
9. **Pruebas Android reales:** proceso terminado, cierre forzado, reinicio del dispositivo, poco espacio, interrupción durante una transacción, migración desde versión anterior y restauración de backup. CI y smoke de compatibilidad no sustituyen estas pruebas.

## 4. Alcance mínimo del primer almacén local

La primera entrega de persistencia Android no debe incluir matching ni ejecución. Debe limitarse a soportar y verificar, sin autorizar órdenes:

- versión de esquema y metadatos de instalación;
- cartera PAPER y libro de efectivo;
- órdenes PAPER y eventos de ciclo de vida;
- reservas, movimientos de reserva y estado derivado;
- snapshots inmutables de reglas de mercado y costes usados por una reserva;
- evaluaciones preoperación y evidencia de cotización referenciada;
- auditoría e idempotencia.

Las tablas de fills, movimientos de activo base y aplicación contable de fills solo se incorporarán cuando exista una política de riesgo persistente aprobada y se haya diseñado la transacción atómica completa. No se debe convertir una tabla existente de fills en autorización para ejecutarlos.

## 5. Límites que permanecen vigentes

- Solo PAPER; sin claves privadas de exchange ni órdenes reales.
- `risk_policy=NOT_APPROVED`; las evaluaciones siguen siendo informativas y no autorizan ejecución.
- No matching/fill applier ni ciclo autónomo.
- No se ha modificado Kotlin, el Manifest, el APK ni el runtime.
- No se declara que el teléfono pueda mantener el motor 24/7.
- El backend permanece útil para desarrollo, pruebas y referencia de invariantes, pero no será dependencia obligatoria del ciclo local.

## 6. Próximo paso técnico

Diseñar el esquema SQLite local y la matriz de equivalencia con las invariantes del backend, empezando por cartera/ledger y continuando con órdenes/reservas/lifecycle. Antes de escribir código, cada entidad debe tener definida su fuente de verdad, clave idempotente, restricciones, política de actualización, transacción propietaria y comportamiento ante recuperación.

**Resultado de esta auditoría:** no se detecta un fallo que requiera modificar el prototipo actual. El riesgo real es confundir la prueba SQLite de seguridad con persistencia PAPER ya disponible. Se evita ese falso avance y se mantiene el sistema detenido.
