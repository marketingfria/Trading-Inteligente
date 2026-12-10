# Diseño lógico inicial de persistencia PAPER local — Android

**Estado:** propuesta de diseño; no implementa tablas, migraciones ni ejecución.  
**Base auditada:** backend SQLAlchemy/Alembic en `feature/platform-neutral-domain-contracts`.  
**Restricción:** PAPER solamente; `risk_policy=NOT_APPROVED`; sin fills aplicados ni órdenes reales.

## 1. Objetivo y principio de autoridad

La futura base SQLite privada de Android será la fuente de verdad del estado PAPER local. Python/Chaquopy será el único propietario de las escrituras económicas. Kotlin podrá solicitar comandos y leer estados, pero no escribirá directamente en ledger, reservas, órdenes ni posiciones.

El backend actual es la referencia de invariantes y seguirá siendo útil para pruebas. No se copiará su esquema de servidor de forma mecánica ni se compartirá un mismo archivo SQLite entre capas concurrentes.

## 2. Matriz de equivalencia de dominio

| Dominio local propuesto | Referencia backend observada | Fuente de verdad local | Regla obligatoria |
|---|---|---|---|
| `paper_portfolio` | `portfolios` | Una cartera PAPER activa | Identidad única; moneda explícita; capital inicial respaldado por asiento inicial |
| `paper_ledger_entries` | `ledger_entries` | Append-only | Importe firmado; moneda constante; idempotencia única; saldo reconstruido por suma |
| `paper_orders` | `paper_orders` | Orden + eventos | BUY/SELL explícito; en alcance ejecutable futuro solo BUY + LONG + USDT LIMIT; ahora no ejecutable |
| `paper_order_events` | `paper_order_events` y eventos de ejecución | Append-only | Evento único por clave idempotente; transiciones validadas |
| `paper_order_lifecycle` | `paper_order_lifecycle` | Proyección derivada | Nunca contradice eventos ni estado legacy; discrepancia bloquea |
| `paper_market_quotes` | `market_quotes` | Snapshot inmutable | Bid/ask/last positivos, bid <= ask, proveedor y timestamps de origen/recepción |
| `paper_order_evaluations` | `paper_order_evaluations` | Append-only | Evaluación informativa; jamás significa autorización o fill |
| `paper_cost_policy_snapshots` | `paper_cost_policies` + snapshot en reserva | Snapshot inmutable usado por la reserva | Símbolo, versión, moneda y parámetros deben coincidir |
| `paper_market_rule_snapshots` | `paper_trading_rules` + snapshot en reserva | Snapshot inmutable usado por la reserva | base_asset/quote_asset explícitos; versión y filtros exactos |
| `paper_cash_reservations` | `paper_cash_reservations` | Estado y movimientos | Una reserva por orden; amount = notional + fee allowance + slippage allowance |
| `paper_cash_reservation_movements` | `paper_cash_reservation_movements` | Append-only | RESERVED/CONSUMED/RELEASED; secuencia e idempotencia únicas; no borrar ni reescribir |
| `paper_cash_reservation_state` | `paper_cash_reservation_state` | Proyección reconstruible | ACTIVE/RESOLVED y remanente coinciden con suma de movimientos |
| `paper_audit_events` | eventos y auditorías backend | Append-only | Registrar comandos, migraciones, reconciliaciones y bloqueos sin secretos |

No se incluyen en el primer alcance local las tablas de fills, movimientos de activo base ni aplicación de fills. Las posiciones actuales del backend son registros de servicio, no sustituyen un inventario derivado de fills contabilizados.

## 3. Modelo monetario y cantidades

No usar REAL/FLOAT para dinero ni cantidades. El backend declara numerosos importes como `Numeric(24, 8)`, pero SQLite no ofrece por sí solo la misma garantía de aritmética decimal que PostgreSQL.

Propuesta inicial a validar en pruebas de round-trip:

- Persistir cada valor decimal como texto canónico normalizado, sin notación exponencial, sin separadores locales y sin ceros finales innecesarios salvo escala contractual.
- Parsear y calcular exclusivamente con Python `Decimal`; nunca convertir a float.
- Guardar por activo la escala permitida y el incremento mínimo derivado de la regla de mercado versionada.
- Rechazar valores que excedan precisión/escala admitida; no redondear silenciosamente.
- Serializar timestamps en UTC con precisión definida y comparar fechas conscientes de zona horaria.
- Guardar JSON de auditoría con decimales como cadenas, no números binarios.

La elección texto decimal frente a enteros escalados no queda cerrada hasta comparar ambas opciones con las escalas de activos y los límites reales del proyecto. No se codifica todavía.

## 4. Transacciones propietarias

### Crear cartera

Una sola transacción inserta cartera y asiento `INITIAL_DEPOSIT`. La cartera no puede existir sin exactamente un asiento inicial igual a su capital inicial.

### Depósito/retiro

Una transacción bloquea lógicamente la cartera, valida el ledger completo, comprueba idempotencia y disponibilidad después de reservas, e inserta el movimiento. Retiro no puede consumir efectivo reservado.

### Crear orden

Una transacción inserta la intención y su evento `CREATED`, junto con la proyección inicial de lifecycle. No reserva automáticamente ni cambia ledger.

### Reservar efectivo

Una transacción debe insertar reserva, movimiento `RESERVED`, estado `ACTIVE` y snapshot inmutable de reglas/costes. Antes de confirmar valida cartera, orden, saldo, regla aprobada, política de costes, filtros y clave idempotente. Reservar no abre una orden ni crea un fill.

### Cancelar orden sin fills

Una transacción inserta evento de cancelación, movimiento `RELEASED` por el remanente completo, resuelve estado de reserva y lifecycle y actualiza la orden. Si la historia de movimientos o proyecciones no coincide, se revierte todo y se bloquea.

### Evaluación de orden

La evaluación añade un registro append-only y referencia la cotización exacta. No modifica ledger, reserva, posición ni inventario. Debe conservar `execution_authorized=false`.

## 5. Restricciones e idempotencia

- Clave primaria UUID textual o formato estable equivalente; validar longitud y canonicalización.
- Claves idempotentes únicas dentro de su dominio y alcance documentado.
- Reutilizar una clave con payload diferente produce conflicto, nunca una respuesta exitosa ambigua.
- Foreign keys activadas en cada conexión SQLite; checks para estados, importes positivos y consistencia de tipo de orden.
- Triggers o acceso restringido para impedir UPDATE/DELETE en libros y eventos append-only.
- No borrar cotizaciones ni snapshots que estén referenciados por evaluaciones, reservas o auditorías.
- Una proyección no se acepta como evidencia si no concuerda con su libro de movimientos.
- Un comando repetido después de crash devuelve el resultado persistido; nunca duplica asientos o reservas.

## 6. Apertura, migración y recuperación

Secuencia obligatoria antes de permitir cualquier comando PAPER:

1. Abrir la base en almacenamiento privado y activar foreign keys.
2. Ejecutar `PRAGMA integrity_check` y comprobar versión de esquema.
3. Aplicar migraciones secuenciales dentro de transacciones; nunca saltar versiones ni bajar esquema automáticamente.
4. Verificar cartera y asiento inicial.
5. Reconciliar suma del ledger, movimientos de reserva, estado de reserva y lifecycle.
6. Verificar que todas las referencias de snapshots/cotizaciones existen.
7. Si algo falla, bloquear operaciones económicas y mostrar diagnóstico; no inventar asientos ni reconstruir datos faltantes de forma silenciosa.

La recuperación tras proceso terminado, cierre forzado o reinicio debe comenzar en estado PAUSED/STOPPED. No se reanuda un ciclo automáticamente a partir de memoria volátil.

## 7. Decisiones aún abiertas (no inventar)

Antes de implementar el esquema físico hay que fijar con pruebas:

- Decimal como texto canónico o enteros escalados por activo.
- Identificador estable de instalación/cartera y estrategia de backup/restauración.
- Política de retención de cotizaciones y snapshots referenciados.
- Política de cifrado y protección de datos locales, considerando que no se almacenarán claves privadas de exchange.
- Versión mínima de Android y versión SQLite disponible en dispositivos objetivo.
- Estrategia de locking, timeout y manejo de SQLITE_BUSY para un solo escritor.
- Cómo exportar una copia de auditoría sin permitir que una restauración sobrescriba silenciosamente el estado local.

## 8. Puertas de aceptación antes de escribir runtime

El esquema solo se considera listo para implementación cuando existan pruebas automatizadas para:

- round-trip exacto de importes y cantidades en extremos de precisión;
- rollback de cada transacción ante fallo inducido en cada paso;
- repetición de cada comando con la misma clave y con payload conflictivo;
- concurrencia de depósito/retiro/reserva/cancelación;
- proyección manipulada o movimiento faltante;
- migración desde base vacía y desde cada versión anterior;
- cierre abrupto durante una transacción;
- integridad de foreign keys y append-only;
- backup/restore y detección de archivo incompleto.

Hasta superar esas pruebas no se conectará el almacén a un servicio de ejecución ni se añadirá Foreground Service. Este documento no aprueba política de riesgo ni altera el límite PAPER.
