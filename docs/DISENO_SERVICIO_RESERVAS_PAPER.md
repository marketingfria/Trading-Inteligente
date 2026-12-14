# Diseño técnico — servicio de reservas de efectivo paper

**Estado:** contrato técnico definido; servicio transaccional todavía no implementado.  
**Base:** Entrega 17A, migración `0008_paper_cash_reservations`.  
**Alcance:** LONG Spot USDT en paper trading. Sin fills ni conexión a ejecución.

## 1. Hallazgos de la revisión del código

- `PaperOrderService.create()` persiste intenciones y eventos; no reserva efectivo.
- `PaperOrderService.cancel()` ya bloquea primero la cartera y después la orden, y cancela dentro de una transacción.
- `PortfolioService._record_movement()` bloquea la cartera, pero hoy calcula el límite de retiro usando únicamente el saldo del ledger.
- `PortfolioService._build_response()` presenta la suma del ledger como `available_balance`; todavía no descuenta reservas activas.
- Las órdenes MARKET no tienen un precio límite con el que calcular un importe máximo determinista.
- El esquema de reserva no contiene aún una política de comisiones ni un identificador de versión de costes.

Estos hallazgos impiden conectar reservas sin ampliar primero el contrato contable.

## 2. Política de reserva — reglas obligatorias

1. Solo se puede reservar una orden `LIMIT LONG` en una cartera USDT.
2. SHORT puede permanecer como intención analítica, pero nunca obtiene reserva ni ejecución.
3. MARKET no obtiene reserva mientras no exista un mecanismo de precio máximo y protección de deslizamiento aprobado.
4. El importe debe calcularse internamente con `Decimal`, nunca aceptarse como importe libre enviado por el cliente.
5. La reserva debe cubrir el nocional máximo de compra y los costes de entrada:
   `quantity × limit_price + fee_allowance + slippage_allowance`.
6. Las asignaciones de comisión y deslizamiento deben proceder de una política interna versionada por símbolo/mercado. No se debe asumir que la comisión de una cuenta real es universal ni tomarla del payload de una orden.
7. Si la política no existe, está deshabilitada, carece de versión o no cubre el símbolo, la reserva falla de forma cerrada. No se crea reserva parcial.
8. No se habilita el servicio hasta definir y probar redondeos y filtros de mercado aplicables. No redondear silenciosamente.

## 3. Cálculo de efectivo

- `ledger_cash`: suma de asientos confirmados de la cartera.
- `active_reserved_cash`: suma de reservas `ACTIVE` de la cartera y moneda.
- `available_cash`: `ledger_cash - active_reserved_cash`.

El efectivo disponible no incluye el valor de posiciones abiertas. Una reserva no es gasto y no genera asiento en el ledger.

Los retiros deben comprobar `available_cash`, no solo `ledger_cash`. La respuesta de cartera debe distinguir saldo contable, efectivo reservado y efectivo disponible para evitar presentar el saldo bruto como libre.

## 4. Transacción de creación de reserva

Orden de bloqueo obligatorio y común a todas las rutas:

1. Bloquear la cartera con `SELECT ... FOR UPDATE`.
2. Bloquear la orden perteneciente a esa cartera.
3. Leer/bloquear la reserva existente de esa orden, si existe.
4. Calcular efectivo contable y reservas activas dentro de la misma transacción.
5. Verificar estado `AWAITING_PRICE`, lado LONG, tipo LIMIT, moneda USDT y política de costes vigente.
6. Verificar que el efectivo disponible cubra el importe total calculado.
7. Insertar una sola reserva `ACTIVE` con clave idempotente y referencia a la versión de costes.
8. Confirmar todo junto; cualquier error revierte la operación.

Una repetición con la misma clave y los mismos parámetros devuelve la reserva previa. Reutilizar la clave con parámetros distintos produce conflicto. La restricción única por orden evita dos reservas para una misma orden.

El bloqueo de cartera serializa dos órdenes que compiten por el mismo efectivo en PostgreSQL. Las pruebas deben demostrar que nunca se sobrecompromete el saldo.

## 5. Cancelación y liberación

La cancelación debe conservar el orden de bloqueos cartera → orden → reserva. El cambio de orden a `CANCELLED`, el cambio de reserva `ACTIVE → RELEASED` y el evento de auditoría deben ocurrir en una única transacción.

- Cancelar dos veces con la misma clave es idempotente.
- Una reserva RELEASED no se vuelve a liberar.
- Una reserva CONSUMED no puede liberarse por cancelación.
- Si la cancelación no puede resolver la reserva de forma coherente, se revierte también el cambio de estado de la orden.

No conectar esta transición hasta probar carrera cancelación/reserva.

## 6. Pruebas obligatorias

- Dos órdenes LIMIT LONG simultáneas compiten por efectivo insuficiente: como máximo una reserva se confirma.
- Reintento idempotente y conflicto de clave reutilizada.
- Rechazo de SHORT, MARKET, moneda distinta y orden cancelada.
- Política de costes ausente, deshabilitada, sin versión o símbolo no cubierto: sin reserva.
- Importe calculado con Decimal y costes versionados.
- Retiro concurrente con reserva: nunca consume efectivo reservado.
- Cancelación concurrente repetida: una sola liberación y un solo evento efectivo.
- Fallo/rollback entre actualización de orden y reserva.
- Reconciliación de suma de reservas activas y efectivo disponible.
- Suite completa y migraciones SQLite/PostgreSQL 16.

## 7. Decisión de implementación

No implementar todavía el servicio que crea reservas activas. La base de datos de Entrega 17A está validada, pero faltan la política interna versionada de comisiones/deslizamiento y la extensión de cartera/retiros para reconocer reservas. Implementar antes esos contratos evita inmovilizar menos efectivo del necesario o permitir retiros de fondos comprometidos.

Este documento no autoriza fills, ejecución automática, órdenes reales ni activación del feed.


## 8. Estado posterior a Entrega 17B-1 — aprobación de políticas

Se ha añadido la migración `0010_cost_policy_approval_controls` y el servicio interno `PaperCostPolicyApprovalService`.

- Solo puede existir una política `APPROVED` por combinación símbolo/moneda cotizada; un índice único parcial de la base de datos protege también contra carreras concurrentes.
- Las tasas, símbolo, moneda y versión quedan inmutables después de crear el registro. Las únicas transiciones permitidas por triggers son `DRAFT → APPROVED` y `APPROVED → RETIRED`; el retiro conserva intactos los datos aprobados.
- Aprobar una versión nueva retira la anterior y aprueba la nueva en la misma transacción.
- Cada aprobación guarda `approved_by`, `approved_at` y `approval_reason`.
- El servicio no tiene endpoint HTTP. `approved_by` es un dato declarado por el llamador interno, no una identidad autenticada. No debe conectarse a una interfaz remota hasta implementar autenticación, autorización y auditoría de operadores.
- La aprobación no demuestra que las tasas coincidan con costes reales. No se debe crear una política aprobada para producción/paper operativo sin evidencia y revisión explícita de las tarifas aplicables.

**Siguiente barrera:** antes de crear reservas activas, ampliar `PaperCashReservationModel` para guardar la referencia exacta a la política aprobada y su versión, y después integrar saldo reservado, retiros y cancelación atómica. Esta entrega no autoriza reservas, fills ni ejecución.


## 9. Estado posterior a Entrega 17B-2 — cartera y retiros conscientes de reservas

El backend ahora distingue tres magnitudes:

- `ledger_balance`: suma del libro contable append-only.
- `reserved_cash`: suma de reservas `ACTIVE` de la cartera y moneda.
- `available_balance`: `ledger_balance - reserved_cash`.

Los retiros se validan contra `available_balance`. Depósitos siguen aumentando el ledger y, por tanto, el efectivo disponible neto. Las reservas no generan asientos ni se presentan como gastos.

Las consultas de cartera, conciliación y movimientos bloquean primero la fila de cartera. Los futuros servicios de creación/cancelación de reservas deben respetar ese mismo orden raíz y después bloquear orden y reserva. La conciliación también detecta moneda incompatible, orden asociada no válida y reservas que superen el efectivo contable.

La implementación ya está cubierta por pruebas PostgreSQL de retiros concurrentes con efectivo reservado. Sin embargo, todavía no existe un servicio de creación/liberación de reservas. El esquema de reserva debe ampliarse para guardar el ID y la versión exacta de la política de costes usada antes de habilitar ese servicio.


## 10. Estado posterior a Entrega 17B-3 — reserva y liberación transaccionales

Se ha implementado `PaperCashReservationService` como servicio interno. Para reservar:
1. Bloquea la cartera.
2. Bloquea la orden perteneciente a esa cartera.
3. Bloquea/lee la política APPROVED del símbolo.
4. Calcula el nominal y costes con `Decimal` desde la orden y política persistidas.
5. Calcula el efectivo libre como ledger menos reservas activas.
6. Crea una reserva ACTIVE con referencia a ID/versión de política y snapshot de nominal, comisión y deslizamiento.

La migración `0011_paper_reservation_cost_snapshot` añade FK a la política y restricciones para que el importe reservado sea igual a nominal + comisión + colchón. Los triggers permiten cambiar solo estado/fecha de resolución (ACTIVE → RELEASED o ACTIVE → CONSUMED); no permiten modificar el snapshot económico.

`PaperOrderService.cancel()` mantiene el mismo orden de bloqueo y, si hay reserva ACTIVE, libera esa reserva y cancela la orden dentro de una transacción única. El evento de cancelación conserva el ID e importe liberado. Una reserva con estado inesperado bloquea la cancelación.

La suite PostgreSQL cubre reserva idempotente, política ausente, fondos insuficientes, órdenes no admitidas, liberación atómica y dos órdenes concurrentes que compiten por efectivo.

**Límites pendientes:** el servicio es interno, sin endpoint HTTP ni integración al motor. No existen políticas aprobadas por defecto. No se han implementado filtros de mercado tick-size, step-size ni min-notional, matching, fills, P&L o liquidación. La reserva solo inmoviliza efectivo según el límite de una intención paper; no autoriza una operación ni implica que la orden sea ejecutable.
