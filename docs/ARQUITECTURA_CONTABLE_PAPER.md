# Arquitectura contable de cartera PAPER Spot

Fecha: 2026-12-09  
Rama de diseño: `feature/platform-neutral-domain-contracts`  
Estado: diseño previo a implementación; no habilita ejecución.

## 1. Objetivo y límites

Definir una única fuente verificable para efectivo, inventario Spot, valoración, PnL, exposición y reservas, de modo que una futura política de riesgo no utilice métricas parciales ni contabilice dos veces una orden.

Alcance inicial previsto: Binance Spot, cartera virtual USDT, órdenes LONG LIMIT y simulación PAPER. SHORT no ejecutable. Este documento no aprueba parámetros de riesgo ni autoriza fills.

Reglas no negociables:

- Fail-closed: ausencia, antigüedad, inconsistencia o ambigüedad bloquea la operación.
- Decimal exacto; nunca float para importes, cantidades, precios o comisiones.
- El fill confirmado por el motor PAPER será el hecho económico de origen; las posiciones y saldos serán proyecciones conciliables.
- Un fill, sus movimientos contables, inventario, consumo de reserva y evento de estado deben confirmarse o revertirse juntos.
- Idempotencia y locks de cartera/orden deben impedir doble contabilización ante reintentos o concurrencia.
- Eventos y fills históricos permanecen append-only e inmutables.
- No conectar endpoints privados ni crear órdenes reales.

## 2. Estado real del repositorio inspeccionado

### Ya existe

- `LedgerEntryModel`: libro de efectivo con importe firmado, moneda, tipo, cartera y clave idempotente. El flujo actual de cartera opera principalmente en USDT.
- `MarketQuoteModel`: bid/ask/last, proveedor, timestamp de origen y recepción. `MarketDataService` valida cotizaciones y aplica por defecto una edad máxima de 5 segundos y tolerancia futura de 2 segundos.
- `PaperCashReservationModel`: una reserva por orden, estado ACTIVE/RELEASED/CONSUMED y snapshot de nominal, provisión de comisión/slippage y versión de política de costes/reglas de mercado.
- `PaperExecutionEventModel` y `PaperFillModel`: persistencia append-only, restricciones de unicidad, secuencia de fill y referencia opcional a la cotización.
- `PaperPositionModel`: registro de posición con cantidad, precio de entrada y nominal histórico.
- `PaperOrderEvaluationService`: evaluación de solo lectura; declara explícitamente que no autoriza ejecución ni crea fills, posiciones o movimientos de ledger.
- `PaperServiceRuntime`: contenedor de servicios; no inicia un bucle ni conecta los servicios a un ejecutor.

### Aún no existe en el flujo integrado

- Servicio de matching/fill application que aplique un fill a la contabilidad.
- Inventario de activos base derivado de fills y movimientos de activos append-only.
- Proyección contable de posición basada en fills, distinta del registro manual actual.
- Transición atómica reserva→fill→ledger→inventario→posición.
- PnL realizado/no realizado calculado desde fills y valoraciones verificadas.
- Conciliador que compare libro, reservas, fills, inventario, órdenes y posiciones y bloquee ante diferencias.
- Ciclo autónomo PAPER integrado con Android.

La tabla de fills por sí sola no acredita una operación contable: guardar un fill sin reflejar efectivo, inventario y reserva deja una cartera incoherente.

## 3. Modelo contable propuesto

### 3.1 Libro de efectivo por moneda

Mantener `LedgerEntryModel` como registro append-only de movimientos monetarios firmados. Para el primer mercado USDT, todos los importes de efectivo de la operación deben ser USDT.

Convención propuesta:

- Depósito virtual: importe positivo.
- Retiro virtual: importe negativo.
- Compra Spot: débito del nominal bruto en USDT.
- Comisión cobrada en USDT: débito adicional.
- Venta Spot: crédito del nominal bruto en USDT.
- Comisión cobrada en USDT: débito del importe de comisión.

No guardar el saldo como una cifra editable. Calcularlo sumando movimientos por cartera y moneda, y contrastarlo con la proyección/snapshot que se añada posteriormente.

La comisión debe registrarse exactamente una vez. No deducirla simultáneamente del nominal y como movimiento separado.

### 3.2 Inventario de activos base

Crear un libro append-only de movimientos de activos (por ejemplo, `PaperAssetMovementModel`) asociado a cartera, símbolo/activo, fill y clave idempotente. Cantidades firmadas:

- Compra: entrada de activo base.
- Venta: salida de activo base.
- Comisión en activo base: salida adicional de ese activo.
- Cualquier movimiento que no provenga de un fill debe tener un tipo explícito y una regla separada; no inventar inventario inicial.

El inventario actual de cada activo será la suma de movimientos de ese activo. Debe impedirse que una venta exceda la cantidad disponible. La primera versión de ejecución debe rechazar cualquier caso que requiera inventario negativo.

No usar `PaperPositionModel` como fuente de inventario. La posición abierta/cerrada debe ser una proyección derivada de los fills y movimientos; el registro actual de apertura manual no equivale a una compra liquidada.

### 3.3 Comisiones y activos de comisión

Cada fill ya contiene `fee_amount` y `fee_currency`. La contabilidad debe aplicar la comisión según su moneda:

- USDT: movimiento negativo de efectivo.
- Activo base: movimiento negativo del inventario base.
- Tercer activo: movimiento negativo del inventario de ese activo y valoración adicional verificable para equity.

Para reducir riesgo y complejidad, el primer alcance implementable debería admitir únicamente comisión en USDT. Si la simulación configura comisión en base u otro activo, debe bloquearse hasta que el inventario multiactivo y su valoración estén completos. Nunca convertir silenciosamente monedas ni asumir una moneda de comisión.

### 3.4 Valoración y equity

Para cartera Spot sin pasivos:

`equity_usdt = cash_usdt + Σ(asset_quantity × mark_price_usdt)`

La valoración de cada activo exige cotización válida, símbolo correcto, bid/ask coherentes y frescura dentro de una política explícita. Para liquidación conservadora de inventario largo, usar bid como referencia de salida; registrar el método y el quote ID/timestamps usados. Si falta un precio USDT directo, no improvisar una ruta de conversión: bloquear o marcar equity no disponible.

La valoración debe devolver estado y desglose, no solo un número: efectivo, activos valorados, cotizaciones utilizadas, timestamps, PnL y razones de bloqueo. Si cualquier activo material no puede valorarse, no presentar un equity total completo.

No llamar `equity` al saldo del ledger. Hasta que este cálculo esté implementado y conciliado, usar nombres explícitos como `ledger_cash_usdt` y `committed_exposure_usdt`.

### 3.5 PnL

- PnL realizado: calcular con el método de coste de inventario que se defina antes de ejecutar (recomendación para primera versión: coste medio ponderado por activo/símbolo, aplicado de forma consistente a compras parciales y ventas parciales).
- PnL no realizado: valor de salida conservador actual menos coste de inventario restante.
- Las comisiones se imputan una sola vez al resultado correspondiente y conservan moneda original.
- La política debe definir cómo se convierten comisiones no USDT y cómo se tratan redondeos; hasta entonces, ese caso no se ejecuta.

No derivar PnL de `PaperPositionModel.notional_usdt` histórico ni restar una comisión estimada y luego volver a restar la comisión real del fill.

## 4. Exposición comprometida y reservas

Separar conceptos:

- Exposición de posiciones: valor de mercado de inventario base existente, usando cotización de salida válida.
- Exposición de órdenes pendientes: nominal de órdenes LONG con reserva ACTIVE, conforme al precio límite y cantidad restante.
- Efectivo reservado: importe total apartado (nominal + provisión de comisión + buffer de slippage). Reduce efectivo disponible, pero las provisiones de comisión/slippage no son nominal de activo y no deben sumarse como exposición.
- Efectivo disponible: efectivo conciliado menos reservas activas restantes.

No sumar a la vez el nominal pendiente de una orden y el activo que esa misma orden produjo al ejecutarse. En una ejecución parcial, el nominal correspondiente al fill deja de ser exposición pendiente en la misma transacción en que pasa a inventario/posición.

La exposición total de riesgo deberá especificarse como métrica independiente de equity y evitar doble conteo. No fijar límites porcentuales hasta validar la contabilidad y aprobar una política versionada.

## 5. Transición atómica reserva → fill

Diseñar un servicio único (por ejemplo, `PaperFillApplicationService`) que reciba una intención de fill simulada y ejecute en una transacción:

1. Bloquear cartera, orden y reserva en un orden global de locks documentado.
2. Verificar que la orden sigue siendo elegible, LONG LIMIT, Spot USDT, y que la reserva está ACTIVE.
3. Volver a validar el snapshot de costes y reglas de mercado, la política que corresponda y la cotización usada; comprobar antigüedad, secuencia y límite de precio.
4. Comprobar cantidad restante de orden, cantidad de fill, step size, tick size y saldo/inventario.
5. Crear un `PaperExecutionEventModel` idempotente y un `PaperFillModel` con secuencia única, quote ID, precio, cantidad, nominal, comisión y moneda.
6. Registrar débito/crédito de USDT y movimientos de activo base/moneda de comisión, cada uno con clave idempotente derivada del fill.
7. Actualizar la proyección de posición y la cantidad restante de la orden.
8. Reducir la reserva por la parte consumida y recalcular la provisión de costes restante. Al completar la orden, marcar la reserva CONSUMED; al cancelar la parte restante, liberar solo el remanente.
9. Registrar el evento de transición PARTIALLY_FILLED/FILLED y el snapshot de auditoría.
10. Confirmar todo junto. Cualquier excepción revierte fill, ledger, inventario, proyección, reserva y evento.

La reserva actual tiene un único `amount` y un estado final; no representa por sí sola el consumo parcial. Antes de habilitar fills parciales se necesitará un saldo restante explícito o un libro append-only de eventos de reserva (reservado, consumido, liberado), con constraints para que la suma nunca exceda el importe original.

El modelo actual de `PaperOrderModel` solo admite `AWAITING_PRICE` y `CANCELLED`. La máquina de estados deberá ampliarse con estados parciales/terminales y restricciones de cantidad acumulada; no basta con escribir un evento PARTIALLY_FILLED si el estado de la orden no puede representarlo.

## 6. Conciliación

Crear un servicio de solo lectura que pueda ejecutarse bajo demanda y, posteriormente, periódicamente. Como mínimo comprobar:

- efectivo por moneda = suma de movimientos del ledger;
- inventario por activo = suma de movimientos de activo;
- cada fill tiene exactamente un evento de ejecución asociado y movimientos contables completos;
- suma de cantidades de fills no supera la cantidad ordenada;
- secuencias de fills únicas y continuas;
- reservas ACTIVE corresponden a órdenes pendientes y su remanente es no negativo;
- órdenes FILLED/PARTIALLY_FILLED/CANCELLED concuerdan con fills y reserva;
- proyección de posiciones coincide con inventario/fills;
- no hay efectivo o inventario negativos;
- cotizaciones y snapshots referenciados siguen siendo auditables.

La conciliación debe devolver discrepancias estructuradas, no repararlas silenciosamente. Una discrepancia material cambia el estado de la cartera a bloqueada para nuevas reservas/evaluaciones/ejecuciones hasta revisión. Nunca editar eventos/fills históricos para “hacerlos cuadrar”; corregir mediante movimientos compensatorios auditados cuando exista un procedimiento aprobado.

## 7. Precisión, idempotencia y concurrencia

- Mantener `Numeric(24, 8)` o precisión mayor solo tras revisar límites reales de activos; redondear explícitamente por reglas de mercado, nunca por conversión float.
- Separar precisión de precio, cantidad, nominal y comisión.
- Una clave idempotente por aplicación de fill y claves derivadas por cada movimiento contable.
- Constraints únicos: fill por orden/secuencia; movimiento por fill/tipo/activo; evento por clave; una reserva por orden.
- Orden global de locks estable (cartera → orden → reserva → proyecciones/activos) en todos los servicios para evitar deadlocks.
- Tests SQLite y PostgreSQL para duplicados, reintentos, concurrencia, rollback parcial, fills parciales, cancelación durante ejecución y fallo de proveedor.
- No asumir que `with_for_update` ofrece la misma protección en SQLite; cubrir concurrencia real en PostgreSQL y mantener constraints como última barrera.

## 8. Secuencia de implementación recomendada

1. Aclarar y probar semántica actual de signos/tipos del ledger y las reglas de saldo.
2. Diseñar el contrato de fill PAPER y la máquina de estados de órdenes, sin crear todavía fills.
3. Añadir movimientos de activos e invariantes de inventario con migración reversible y pruebas.
4. Implementar valoración/equity como servicio de solo lectura, con tests de cotización obsoleta/ausente y activos no valorables.
5. Implementar conciliación de solo lectura y bloqueo ante discrepancias.
6. Diseñar consumo parcial de reservas y transición de estados.
7. Implementar aplicación atómica de fills con tests transaccionales y de concurrencia.
8. Solo después, reabrir el diseño de política de riesgo persistente usando equity y exposición ya demostrables.
9. Por último, considerar un ciclo PAPER autónomo; Android no debe conectarlo hasta que el backend pase estas etapas.

## 9. Decisión de esta etapa

Este documento es arquitectura y no implementación. No se modifican modelos, migraciones, servicios, endpoints ni Android en esta etapa. No se crean fills, no se autoriza ejecución PAPER, no se conecta Binance privado y no se fusiona el PR.

Próximo bloque recomendado: inspeccionar y documentar los signos/tipos exactos del ledger y diseñar el contrato/máquina de estados de fill, con los tests que demuestren las invariantes antes de tocar tablas existentes.


## 10. Auditoría de semántica real del ledger y refinamiento del contrato

Inspección de `0001_create_portfolio_ledger.py`, `PortfolioService`, esquemas HTTP y pruebas existentes:

### Semántica comprobada hoy

- La cartera es única (`singleton_key=1`) y su moneda HTTP está limitada a USDT.
- El asiento inicial `INITIAL_DEPOSIT` se crea positivo y debe existir exactamente una vez, coincidiendo con `PortfolioModel.initial_balance`.
- `DEPOSIT` se registra positivo.
- `WITHDRAWAL` se registra negativo.
- El cliente envía importes positivos; el servicio decide el signo según el tipo.
- El saldo de efectivo se calcula como suma de `LedgerEntryModel.amount`; no se mantiene como saldo mutable.
- El retiro valida efectivo disponible = saldo del ledger menos reservas ACTIVE.
- El servicio bloquea primero la fila de cartera con `with_for_update()`, comprueba idempotencia y valida invariantes antes de insertar.
- La clave idempotente es única globalmente en `ledger_entries`.
- La conciliación actual comprueba asiento inicial, moneda, tipos/signos, saldo acumulado no negativo, reservas activas y compatibilidad de las snapshots de coste/reglas.
- La tabla SQL no tiene CHECK constraint para `entry_type` ni para signo; la validación de tipos/signos está en el servicio y en la respuesta Pydantic. El esquema HTTP `LedgerEntry.entry_type` acepta solo INITIAL_DEPOSIT/DEPOSIT/WITHDRAWAL.
- Las pruebas existentes cubren creación, depósito, retiro, idempotencia, duplicados, saldo insuficiente, concurrencia PostgreSQL, reservas y conciliación.

### Consecuencia: no ampliar el enum a ciegas

Añadir tipos PAPER exige cambiar conjuntamente:
1. modelo/constraint de base de datos y migración reversible;
2. esquema de respuesta Pydantic;
3. validación de tipos y signos en `PortfolioService`;
4. conciliación y sus códigos de incidencia;
5. pruebas de SQLite y PostgreSQL, incluyendo orden de postings, idempotencia y rollback.

No se deben etiquetar movimientos de compra/venta como DEPÓSITO/RETIRO; eso falsearía la auditoría.

### Contrato contable recomendado para la primera versión

Limitar inicialmente la comisión del fill a USDT y registrar un único movimiento neto de efectivo por fill, referenciado de forma única al fill:

- Compra LONG: `PAPER_BUY_SETTLEMENT`, importe negativo = nominal bruto + comisión USDT.
- Venta LONG: `PAPER_SELL_SETTLEMENT`, importe positivo = nominal bruto − comisión USDT.
- El fill conserva por separado `quote_quantity`, `fee_amount` y `fee_currency`; por tanto, el cálculo de PnL puede reconstruir el coste/ingreso bruto y la comisión sin registrar dos veces el mismo cargo en el ledger.
- El movimiento de inventario base es positivo en compra y negativo en venta; la cantidad vendida no puede superar inventario disponible.
- El movimiento neto de efectivo debe permanecer no negativo en todo momento. La compra exige efectivo libre suficiente y consume la reserva correspondiente.
- Si la comisión no es USDT, se rechaza la aplicación del fill en esta primera versión; no se convierte ni se descuenta de una moneda no contabilizada.

La fila del ledger deberá tener referencia al fill (FK con RESTRICT y unicidad por fill/tipo) o una tabla de postings dedicada. Se recomienda una FK explícita `paper_fill_id` para que conciliación pueda demostrar que cada fill contabilizable tiene exactamente un posting de efectivo, y que ningún posting apunte a un fill inexistente.

### Precisión adicional de conciliación

La conciliación actual ordena movimientos por `created_at, id` y comprueba saldo acumulado. Cuando un fill genere varias líneas contables, la secuencia económica no debe depender del orden lexicográfico de UUID ni de timestamps iguales. Por eso el contrato recomendado usa un único posting neto de efectivo por fill en la primera versión. Si en el futuro se adopta doble partida con varias líneas, será necesario un `journal_transaction_id` y `posting_sequence` deterministas, y validar que cada grupo esté balanceado.

La reserva debe seguir separada del ledger: crearla no mueve efectivo. Al aplicar un fill, el posting neto y el consumo de la parte correspondiente de la reserva ocurren en la misma transacción; no se registra una segunda salida por la reserva. La parte no utilizada se mantiene reservada para la cantidad pendiente o se libera al cancelar/completar.

### Decisión de implementación

No modificar aún el modelo de ledger ni crear tipos PAPER en esta etapa. Primero definir el contrato portable del fill y los estados válidos de orden/reserva; luego diseñar la migración que añade referencia única al fill y el movimiento de inventario. La implementación debe preservar los endpoints actuales de depósito/retiro y sus respuestas.


## 11. Contrato portable de fill y máquina de estados de órdenes

La inspección de `CreatePaperOrder`, `PaperOrderService`, `PaperOrderModel`, `PaperOrderEventModel`, `PaperExecutionEventModel`, `PaperFillModel` y migraciones 0005/0021 confirma:

- `CreatePaperOrder` permite crear intenciones MARKET y LIMIT, LONG y SHORT. Esto no es permiso para ejecutarlas.
- La primera ruta de liquidación seguirá admitiendo exclusivamente LONG LIMIT Spot USDT.
- `PaperOrderModel.status` hoy solo admite `AWAITING_PRICE` y `CANCELLED`.
- `PaperOrderService.cancel()` solo cancela `AWAITING_PRICE`; bloquea cualquier otro estado y libera la reserva completa si está ACTIVE.
- `PaperExecutionEventModel` ya enumera eventos `ORDER_OPENED`, `PARTIALLY_FILLED`, `FILLED`, `CANCELLED`, `EXPIRED`, validaciones y bloqueos, pero la orden no tiene estados equivalentes.
- `PaperFillModel` guarda secuencia única por orden y cantidad/precio/fee, pero no actualiza la orden, la reserva, el ledger ni el inventario.
- `PaperOrderEventModel` registra CREATION/CANCELLATION de la intención; `PaperExecutionEventModel` debe representar el ciclo de ejecución. No mezclar ambos historiales ni reutilizar una misma clave idempotente para operaciones distintas.

### Estados propuestos

| Estado | Significado | Reserva esperada |
|---|---|---|
| `AWAITING_PRICE` | Intención creada, aún no abierta para matching | Ninguna |
| `OPEN` | Validada, autorizada por controles PAPER vigentes y con reserva activa | ACTIVE |
| `PARTIALLY_FILLED` | Tiene fills contabilizados y cantidad pendiente | ACTIVE por el remanente |
| `FILLED` | Cantidad acumulada de fills = cantidad solicitada | Sin remanente; reserva resuelta |
| `CANCELLED` | Cancelada; puede conservar fills parciales ya liquidados | Sin remanente; resto liberado |
| `EXPIRED` | Caducada; puede conservar fills parciales previos | Sin remanente; resto liberado |
| `REJECTED` | Validación/controles no superados antes de abrir | Ninguna |

Transiciones permitidas:

- AWAITING_PRICE → OPEN o REJECTED.
- OPEN → PARTIALLY_FILLED, FILLED, CANCELLED o EXPIRED.
- PARTIALLY_FILLED → PARTIALLY_FILLED (nuevo fill parcial), FILLED, CANCELLED o EXPIRED.
- Estados FILLED, CANCELLED, EXPIRED y REJECTED son terminales.
- Ningún evento puede reabrir una orden terminal ni reducir la cantidad acumulada de fills.

La transición a OPEN solo se permite para LONG LIMIT Spot USDT después de una evaluación positiva, validación de mercado/costes, política de riesgo aprobada cuando exista y reserva creada en la misma transacción o en una secuencia controlada que nunca deje orden OPEN sin reserva. Hasta completar estos controles, el evaluador mantiene `execution_authorized=false`.

### Contrato portable de aplicación de fill

Definir un contrato inmutable independiente de Pydantic (por ejemplo `ApplyPaperFill`) con campos mínimos:

- `order_id`, `fill_sequence`, `idempotency_key`;
- `quantity`, `price`, `quote_quantity` como Decimal;
- `fee_amount`, `fee_currency`;
- `source_quote_id`, `executed_at`;
- `expected_order_version` o precondición equivalente si se añade control optimista.

Validaciones del contrato:

- IDs y clave idempotente con formato/longitud válidos.
- Cantidad, precio y nominal estrictamente positivos; fee no negativo.
- `quote_quantity == quantity × price` después de aplicar una regla de redondeo explícita y documentada; no confiar en un nominal arbitrario del llamador.
- Moneda de comisión USDT para la primera versión.
- El contrato describe una intención de aplicar un fill simulado; no autoriza por sí solo el fill. El servicio vuelve a validar todo bajo locks.
- El precio no se considera fiable solo por llegar en el contrato: el servicio verifica el quote persistido, símbolo, bid/ask, origen y frescura.

### Cantidades y reservas parciales

La cantidad ejecutada acumulada debe derivarse de `SUM(PaperFillModel.quantity)` bajo lock de orden. Puede existir una proyección `filled_quantity` para eficiencia, pero la conciliación debe exigir igualdad con la suma inmutable de fills. La cantidad restante es `order.quantity - filled_quantity`; debe ser positiva para OPEN/PARTIALLY_FILLED y cero para FILLED/CANCELLED/EXPIRED/REJECTED, con excepción de CANCELLED/EXPIRED que pueden tener cantidad previamente ejecutada y resto cancelado.

La reserva actual es indivisible: un único `amount` y estado ACTIVE/RELEASED/CONSUMED. No puede representar correctamente consumo parcial ni la combinación de parte consumida y resto liberado. No actualizar el importe original ni sobrescribir su historia.

Diseño preferido: añadir eventos append-only de reserva (RESERVED, CONSUMED, RELEASED) con importe, moneda, fill/orden y clave idempotente. El remanente activo se calcula como importe reservado menos importes consumidos y liberados. Mantener el estado de la reserva como proyección (ACTIVE/RESOLVED) o ampliar estados con semántica inequívoca; no forzar CONSUMED/RELEASED para representar una mezcla. La conciliación verifica que consumo + liberación nunca exceda el importe reservado.

En un fill parcial, el importe consumido se calcula desde el efectivo neto requerido para ese fill, con comisión real y reglas de redondeo; la parte de provisión de fee/slippage no utilizada se mantiene para la cantidad pendiente o se libera al terminar/cancelar. No usar una resta proporcional ciega si el coste real del fill difiere de la estimación: recalcular el remanente a partir de cantidad pendiente y snapshot original de política.

### Cancelación después de fills parciales

Cancelar OPEN libera la reserva pendiente completa. Cancelar PARTIALLY_FILLED conserva los fills y movimientos contables ya confirmados, libera solo el remanente y cambia el estado a CANCELLED. No cerrar ni revertir la posición resultante de fills previos. La idempotencia de cancelación debe distinguirse de la idempotencia de cada fill.

### Requisitos de prueba antes de implementación

- Transiciones válidas e inválidas de todos los estados.
- MARKET/SHORT no pueden alcanzar OPEN ni producir fill en el primer alcance.
- Una orden OPEN/PARTIALLY_FILLED siempre tiene reserva activa positiva y snapshots compatibles.
- FILLED implica suma de fills exactamente igual a cantidad solicitada y reserva sin remanente.
- CANCELLED/EXPIRED con fills parciales conserva inventario/ledger de fills ya liquidados y libera únicamente el remanente.
- Duplicar una clave de fill devuelve el resultado previo solo si el payload completo coincide; si difiere, conflicto.
- Secuencias repetidas, saltadas o desordenadas se rechazan.
- Dos fills concurrentes no pueden exceder la cantidad de la orden ni consumir dos veces la reserva.
- Fallo entre cualquier paso revierte fill, evento, ledger, inventario, proyección y eventos de reserva.
- Pruebas equivalentes SQLite y PostgreSQL; concurrencia real se valida en PostgreSQL.

## 12. Decisión de secuencia

El próximo cambio de código, cuando se autorice internamente por suficiencia técnica, debe ser pequeño y aislado: añadir primero el contrato portable `ApplyPaperFill` y sus pruebas puras de validación, sin conectarlo a servicios ni persistir fills. Luego se diseñará la migración de estados, movimientos de activos y eventos de reserva. No implementar un ejecutor todavía.


## 13. Auditoría de implementación existente: reserva indivisible y cancelación

Inspección directa de `PaperCashReservationModel`, `PaperCashReservationService.reserve()`, `PaperOrderService.cancel()`, `PaperOrderModel` y la migración `0021_paper_execution_records.py`:

### Hechos del código actual

- `PaperCashReservationModel` permite una sola reserva por orden (`UNIQUE(order_id)`) y una sola clave idempotente por reserva. Guarda un importe total y un estado `ACTIVE/RELEASED/CONSUMED`; al resolverse exige `resolved_at`.
- La reserva conserva snapshots de política de costes, notional, provisión de fee/slippage, regla de mercado y filtros capturados. Sus restricciones comprueban que el importe total coincida con notional + provisiones.
- `reserve()` bloquea primero la cartera y después la orden; vuelve a comprobar idempotencia, existencia de reserva, estado `AWAITING_PRICE`, estimación, regla aprobada y snapshots. La consulta de referencia PERCENT_PRICE ocurre antes de abrir la transacción y su evidencia se valida contra el snapshot bajo lock.
- La reserva actual no tiene importe consumido, importe liberado, cantidad remanente ni historial de eventos propio. No puede expresar consumo parcial y liberación parcial conservando el importe original como hecho inmutable.
- `PaperOrderService.cancel()` solo acepta `AWAITING_PRICE`. Bloquea cartera, orden y reserva; si encuentra reserva ACTIVE cambia esa misma fila a RELEASED y fija `resolved_at`, y después marca la orden CANCELLED y registra el evento de intención en la misma transacción.
- La tabla de eventos de ejecución y la tabla de fills sí son append-only en SQLite y PostgreSQL mediante triggers. La reserva y la fila de orden, en cambio, son proyecciones mutables protegidas por servicio/constraints, no historiales append-only.
- `PaperOrderModel.status` sigue restringido por CHECK a `AWAITING_PRICE/CANCELLED`. La migración 0021 crea eventos y fills, pero no amplía estados ni crea movimientos de inventario o postings de ledger asociados a fills.

### Decisión de diseño refinada

No reutilizar la fila de reserva actual como libro de consumo parcial ni sobrescribir `amount`. Mantenerla como cabecera/proyección de la reserva original y añadir un registro append-only de movimientos de reserva, por ejemplo:

- `RESERVED`: una única entrada por reserva, importe total original y moneda.
- `CONSUMED`: importe de efectivo asignado a un fill liquidado, con FK a reserva, fill y orden.
- `RELEASED`: importe devuelto al efectivo disponible al cancelar, expirar o completar, con motivo y referencia al evento causante.

Invariantes obligatorias: suma(CONSUMED) + suma(RELEASED) no puede superar RESERVED; remanente = RESERVED − CONSUMED − RELEASED; remanente nunca negativo; una reserva resuelta no admite nuevos movimientos; idempotencia única por movimiento y referencia económica; el mismo fill no puede consumir dos veces. El estado ACTIVE/RESOLVED de la cabecera se deriva de si el remanente es positivo y se actualiza en la misma transacción que el evento.

El consumo de un fill debe usar el importe real de liquidación (nominal + fee USDT en compra), no una proporción ciega del importe original. El remanente debe cubrir las cantidades pendientes según el snapshot original y las provisiones que sigan vigentes; cualquier exceso se libera explícitamente. En una orden parcialmente llenada y luego cancelada, los fills y sus postings permanecen; solo se libera el remanente.

### Orden de locks y atomicidad

Conservar un orden global documentado para evitar deadlocks: cartera → orden → reserva → validación de quote/fill y secuencia → registros de movimiento de reserva → fill/evento → ledger e inventario. Cualquier servicio que adquiera más de uno de estos recursos debe respetar el mismo orden. Las lecturas externas/red se realizan antes de locks; al entrar en la transacción se verifica que quote, orden, políticas y versiones siguen siendo exactamente los snapshots validados.

Un único commit debe incluir transición de estado, evento append-only, fill inmutable, movimiento de reserva, posting neto de ledger e inventario. Si cualquiera falla, todo revierte. No se debe crear el fill y luego completar la contabilidad en otra transacción.

### Secuencia de implementación recomendada

1. Añadir pruebas puras de transiciones y cálculo de remanente, sin modificar persistencia.
2. Definir modelo de eventos de reserva y migración reversible, con constraints de referencias e idempotencia; probar upgrade/downgrade en SQLite y PostgreSQL.
3. Diseñar la migración de estados de orden con compatibilidad explícita para filas existentes y sin abrir órdenes históricas automáticamente.
4. Añadir movimientos de inventario y referencia única fill→posting neto; adaptar esquema, servicio de ledger y conciliación en conjunto.
5. Implementar un servicio transaccional de aplicación de fill con idempotencia por payload, locks, verificación de quote y rollback; probar concurrencia PostgreSQL y fallos inyectados.
6. Solo después, construir matching PAPER y ciclo de runtime. Política de riesgo no aprobada mantiene el sistema cerrado.

Esta auditoría no autoriza fills ni modifica código operativo. La reserva actual y la cancelación continúan funcionando bajo su alcance actual; no se deben extender a fills parciales hasta completar el diseño anterior.


## 14. Primeras funciones puras de ciclo y reserva

Se añadió `engine/trading_engine/paper_lifecycle.py`, sin dependencias de base de datos, Pydantic, red ni exchange:

- `validate_paper_order_transition()` valida el grafo de estados propuesto; permite un nuevo evento PARTIALLY_FILLED sobre una orden parcialmente llenada y bloquea cualquier transición desde estados terminales.
- `calculate_reservation_remaining()` deriva el remanente como reserva original menos movimientos acumulados CONSUMED y RELEASED. Rechaza importes no Decimal, negativos/no finitos y movimientos cuyo total exceda la reserva. No muta la lista de movimientos ni persiste información.
- Tests puros cubren transiciones válidas/inválidas, terminalidad, remanente, ausencia de mutación y exceso de movimientos.

Estas funciones son validadores/cálculos de dominio, no sustituyen locks, idempotencia, constraints ni conciliación de un servicio transaccional. No autorizan matching ni fills. CI de los commits `14aef635ae92903b1eab90ce8dcba94959a4fab2` y `1425ab9df540c7922676bdaa3f03bdb7ea015f5d` quedó lanzado; verificar su resultado final antes de continuar.


## 15. Coherencia exacta de cantidades ejecutadas

Se añadieron dos validadores puros al módulo `paper_lifecycle.py`:

- `calculate_filled_quantity()` suma cantidades de fills como `Decimal`, exige cantidades positivas, finitas y con máximo 8 decimales (alineado con `Numeric(24, 8)`) y rechaza cualquier suma superior a la cantidad solicitada. No redondea ni inventa `stepSize`; la validación del filtro de mercado corresponde a otra capa.
- `validate_paper_fill_progress()` contrasta la suma acumulada con el estado: `OPEN` exige cero; `PARTIALLY_FILLED` exige estrictamente entre cero y la cantidad solicitada; `FILLED` exige igualdad exacta; `CANCELLED/EXPIRED` pueden conservar fills parciales pero no una ejecución completa; `AWAITING_PRICE/REJECTED` no admiten fills.

Las funciones solo verifican coherencia matemática. No hacen transición, no autorizan matching, no escriben ledger/inventario ni consumen reservas. La precisión es exacta: no se introduce tolerancia flotante ni redondeo implícito. La conformidad con `stepSize` seguirá dependiendo del snapshot de reglas de mercado vigente.


## 16. Diseño de migración para movimientos append-only de reserva

La migración de movimientos debe ser **aditiva**: crear una tabla nueva y conservar intacta la cabecera actual `paper_cash_reservations`. No cambiar todavía el CHECK de estados de `paper_orders`, ni conectar el nuevo libro a servicios de ejecución.

### Esquema propuesto

Tabla `paper_cash_reservation_movements`:

- `id`: UUID/identificador de 36 caracteres, PK.
- `reservation_id`, `order_id`: referencias obligatorias; FK compuesta contra la reserva para impedir asociar un movimiento a otra orden.
- `movement_sequence`: entero positivo, único por reserva; asignación bajo lock.
- `movement_type`: `RESERVED`, `CONSUMED`, `RELEASED` o `LEGACY_CLOSED`.
- `amount`: `Numeric(24,8)`, estrictamente positivo; `currency`: USDT en el alcance inicial.
- `fill_id`: nullable; obligatorio para un nuevo `CONSUMED`, nulo para RESERVED/RELEASED/LEGACY_CLOSED.
- `execution_event_id`: nullable; referencia compuesta a evento y orden cuando el movimiento procede de un evento de ejecución.
- `idempotency_key`: única globalmente.
- `reason` y `created_at`: motivo auditable y timestamp.

Constraints e índices:
- CHECK de tipo, importe positivo, secuencia positiva y combinaciones permitidas de referencias.
- UNIQUE(reservation_id, movement_sequence).
- Índice único parcial para un único RESERVED por reserva.
- Índice único parcial sobre fill_id para impedir que el mismo fill consuma dos veces una reserva.
- Índice único parcial por (execution_event_id, movement_type) para que un mismo evento no libere dos veces la misma reserva.
- FK compuesta reservation_id/order_id y fill_id/order_id; añadir UNIQUE(id, order_id) a las tablas referenciadas si el motor lo requiere.
- Triggers append-only UPDATE/DELETE en SQLite y PostgreSQL, equivalentes a los de eventos y fills.

### Compatibilidad con datos existentes

La migración debe crear un movimiento RESERVED por cada cabecera existente:
- Reserva ACTIVE: RESERVED por el importe original; remanente inicial igual al importe completo.
- Reserva RELEASED: RESERVED y LEGACY_CLOSED por el importe completo.
- Reserva CONSUMED histórica: RESERVED y LEGACY_CLOSED por el importe completo.

`LEGACY_CLOSED` es un marcador técnico exclusivo de backfill: conserva el hecho de que la cabecera antigua ya estaba resuelta, pero **no afirma** que existió un fill, un débito de ledger ni inventario. No debe ser emitido por servicios nuevos. Así evitamos convertir una etiqueta histórica CONSUMED en una liquidación económica no demostrada. La migración no modifica ni reinterpreta el ledger.

Antes de ejecutar el backfill, una prueba de migración debe comprobar que no existan estados desconocidos y que cada reserva tenga exactamente una fila inicial. La operación debe ser transaccional donde el motor lo permita; el downgrade elimina solo la tabla/índices/triggers nuevos y nunca borra ni modifica las cabeceras anteriores.

### Invariantes de servicio (no expresables con CHECK de una sola fila)

Bajo el lock de cartera → orden → reserva, el servicio calcula:
`remaining = RESERVED - SUM(CONSUMED) - SUM(RELEASED) - SUM(LEGACY_CLOSED)`.
Debe rechazar importes no positivos, exceso sobre la reserva, secuencias repetidas, idempotencia conflictiva, consumo sin fill o consumo duplicado. `LEGACY_CLOSED` solo se acepta durante backfill, nunca desde la API.

Para nuevos movimientos:
- CONSUMED debe ser exactamente el efectivo de liquidación del fill (nominal + fee USDT en compra), con referencia al fill.
- RELEASED representa únicamente el exceso devuelto o el remanente cancelado/expirado.
- Un fill y su CONSUMED, ledger, inventario, evento y proyección de orden se escribirán en una sola transacción.
- El remanente y el estado de la cabecera se concilian en cada operación; la cabecera no sustituye al historial.

### Orden de despliegue

1. Crear la tabla/modelo y backfill con pruebas SQLite y PostgreSQL; no cambiar el comportamiento de servicios.
2. Probar downgrade/upgrade y append-only, incluidos datos ACTIVE/RELEASED/CONSUMED heredados.
3. Solo después, diseñar juntos la ampliación de estados de orden y la transición de cancelación para órdenes parciales. No abrir automáticamente ninguna orden antigua.
4. Implementar movimientos nuevos solo junto con el servicio transaccional de fill y la contabilidad/inventario atómicos.

La política de riesgo continúa sin aprobación. Esta especificación no autoriza reservas nuevas, fills, matching ni ejecución.


## 17. Primera migración de movimientos de reserva implementada — CI superado

Se añadió el modelo `PaperCashReservationMovementModel` y la migración `0022_paper_reservation_movements`:

- Tabla append-only con secuencia por reserva, importe, moneda, clave idempotente y motivo.
- FKs compuestas vinculan reserva, fill y evento a la misma orden; índices únicos compuestos respaldan esas referencias.
- Índices parciales impiden más de un RESERVED por reserva, consumo duplicado del mismo fill y liberación duplicada por evento/reserva.
- CHECKs limitan tipos y combinaciones de referencias. Triggers impiden UPDATE/DELETE en SQLite y PostgreSQL.
- Backfill determinista: todas las cabeceras producen RESERVED; cabeceras RELEASED/CONSUMED producen además LEGACY_CLOSED. No se inventan fills, postings de ledger ni inventario.
- Downgrade elimina exclusivamente la tabla y los dos índices auxiliares; no borra cabeceras ni historial anterior.

Se añadió una prueba de migración SQLite que crea datos heredados ACTIVE/RELEASED/CONSUMED, aplica 0022, comprueba el backfill, verifica inmutabilidad y ejecuta downgrade. El helper de prueba fue corregido para invocar explícitamente upgrade o downgrade.

**Límite actual:** no se modificaron servicios de reserva/cancelación, ledger, inventario, API ni runtime. La tabla registra la base histórica y todavía no recibe movimientos de nuevos fills. No habilita ejecución.

Commits de esta etapa:
- Modelo: `db82a181477112807c5cf5596e1b1b610e826d09`.
- Migración: `3fe276b918ec5ee50e5dbc9bdac7e3d23be6b4cf`.
- Prueba: `189e2a75cae99438ce99227edd7f6321b99e46f0`.
- Corrección de upgrade/downgrade de prueba: `fe16af10fdeea10e03688ab3dad78584708c892c`.

CI del SHA final `fe16af10fdeea10e03688ab3dad78584708c892c` quedó `completed/success` (run [48295210029](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48295210029)). Pasaron validación de migración SQLite y PostgreSQL, build de imagen, runtime smoke tests, pruebas PostgreSQL y backup bundle. Esto valida el cambio automatizado; no significa que la migración se haya desplegado en una base activa. PR #3 sigue draft y sin fusionar.


## 18. Auditoría de estados persistidos y cancelación — 2026-12-09

### Hechos verificados en el código

- `PaperOrderModel.status` tiene un CHECK que solo permite `AWAITING_PRICE` y `CANCELLED`. No puede persistir todavía OPEN, PARTIALLY_FILLED, FILLED, EXPIRED ni REJECTED.
- `PaperOrderService.cancel()` solo acepta `AWAITING_PRICE`. Bloquea cartera y orden, después reserva; si existe reserva ACTIVE cambia la cabecera completa a RELEASED y la orden a CANCELLED en la misma transacción. No registra movimiento en `paper_cash_reservation_movements`.
- La cancelación actual registra `PaperOrderEventModel(action='CANCELLED')`; esa tabla limita action a CREATED/CANCELLED y el evento es append-only por la arquitectura existente.
- `PaperExecutionEventModel` ya tiene eventos `VALIDATION_PASSED`, `VALIDATION_REJECTED`, `ORDER_OPENED`, `PARTIALLY_FILLED`, `FILLED`, `CANCELLED`, `EXPIRED` y `EXECUTION_BLOCKED`, además de from_status/to_status. Su CHECK actual no necesita inventar nuevos tipos para la máquina de estados propuesta, pero sí requiere verificar que cada evento refleje una transición válida.
- `PaperFillModel` es append-only y tiene secuencia única por orden; la tabla no actualiza por sí misma estado, efectivo, inventario ni reserva.
- La migración 0022 ya creó el libro append-only de movimientos y el backfill, pero los servicios no lo utilizan todavía.

### Decisión para la siguiente migración (diseño, no ejecución)

1. Ampliar de forma aditiva el CHECK de `paper_orders.status` a AWAITING_PRICE, OPEN, PARTIALLY_FILLED, FILLED, CANCELLED, EXPIRED y REJECTED. Mantener todos los registros existentes exactamente como están; ninguna orden histórica se promueve automáticamente a OPEN.
2. Mantener `PaperOrderEventModel` como registro histórico de creación/cancelación heredado. Para nuevas transiciones del ciclo de ejecución usar `PaperExecutionEventModel` con from_status/to_status, clave idempotente y payload completo. La capa de servicio debe consultar ambos historiales al resolver reintentos de cancelación para no duplicar acciones antiguas.
3. Definir cancelación según estado: AWAITING_PRICE se cancela sin reserva o con liberación completa si la reserva ACTIVE existe; OPEN libera todo el remanente; PARTIALLY_FILLED conserva fills/ledger/inventario ya confirmados y libera exclusivamente el remanente. FILLED/CANCELLED/EXPIRED/REJECTED son terminales y no se reabren.
4. La cabecera debe representar la reserva original, no el saldo remanente. Recomendación concreta: conservar ACTIVE mientras el remanente calculado sea positivo y añadir un estado terminal RESOLVED cuando consumo + liberación igualen el importe reservado. Mantener RELEASED/CONSUMED históricos sin reinterpretarlos; los servicios de cartera ya filtran únicamente ACTIVE. La conciliación por movimientos, no el estado de cabecera, distingue cuánto fue CONSUMED y cuánto RELEASED.
5. En una misma transacción y bajo el orden de locks cartera → orden → reserva → eventos/movimientos, escribir evento, movimiento RELEASED, proyección de orden y resolución de reserva. La cancelación no crea ni modifica fills y nunca revierte fills previos.
6. Antes de tocar el servicio, añadir pruebas de migración SQLite/PostgreSQL para CHECK ampliado, upgrade/downgrade y preservación de estados históricos; pruebas de transición/idempotencia para cancelación de AWAITING_PRICE, OPEN y PARTIALLY_FILLED; concurrencia PostgreSQL y rollback ante fallo.

**Bloqueo de seguridad:** no implementar matching ni el fill applier en esta etapa. La política de riesgo sigue NOT_APPROVED; el evaluador pre-trade sigue read-only; ninguna orden debe pasar a OPEN hasta que la política esté aprobada y el fill applier pueda conciliar reserva, ledger e inventario atómicamente. No conectar Binance ni activar ejecución.


## 19. Corrección del diseño de estados persistidos — migración aditiva SQLite/PostgreSQL

La revisión de las FKs y restricciones existentes encontró que ampliar directamente paper_orders.status y paper_cash_reservations.status obligaría a reconstruir tablas referenciadas y a sustituir triggers históricos de inmutabilidad. En SQLite, una reconstrucción de una tabla padre puede ejecutar acciones FK al hacer DROP aunque se difiera la comprobación; no se debe asumir que PRAGMA defer_foreign_keys vuelve inocua esa operación.

**Se descarta por ahora la ampliación destructiva de los CHECK existentes.** Se adopta una proyección lateral aditiva:

1. Crear paper_order_lifecycle, con una fila por orden, FK RESTRICT a paper_orders, estado CHECK limitado a AWAITING_PRICE/OPEN/PARTIALLY_FILLED/FILLED/CANCELLED/EXPIRED/REJECTED, versión positiva y updated_at. La fila es una proyección mutable; paper_execution_events sigue siendo el historial append-only autoritativo de transiciones.
2. Backfill determinista: órdenes heredadas AWAITING_PRICE/CANCELLED se copian con el mismo estado. No se promueven órdenes ni se infiere que estén abiertas.
3. Crear paper_cash_reservation_state, una fila por reserva, FK RESTRICT, estado ACTIVE/RESOLVED, remaining_amount >= 0 y versión. Backfill: ACTIVE hereda importe completo como remanente; RELEASED/CONSUMED históricos quedan RESOLVED con remanente cero, sin reinterpretar su significado económico.
4. La tabla paper_cash_reservation_movements sigue siendo la fuente de verdad económica. En cada transacción, el servicio calcula y concilia remaining_amount contra RESERVED menos CONSUMED/RELEASED/LEGACY_CLOSED. La fila de estado es una proyección de lectura/locking, no sustituye los movimientos.
5. Los campos legacy paper_orders.status y paper_cash_reservations.status no se amplían ni se reescriben en esta migración. Los servicios/API se migrarán explícitamente a las nuevas proyecciones en un bloque posterior; hasta entonces el comportamiento operativo no cambia.

Esta solución evita reconstruir tablas padre y conserva las FKs de órdenes, reservas, eventos, fills y movimientos. La migración debe probar backfill, FKs habilitadas, índices únicos, rollback/downgrade y preservación exacta de todas las filas legacy en SQLite y PostgreSQL. El downgrade elimina solo las dos tablas laterales y sus triggers/índices; no toca tablas antiguas ni movimientos 0022.

**Secuencia:** implementar migración y tests; validar CI exacto; después adaptar servicios de reserva/cancelación a proyecciones y movimientos; por último, implementar el fill applier atómico. La política de riesgo sigue NOT_APPROVED y no se autoriza OPEN, matching ni ejecución.


## 20. Proyecciones laterales de ciclo PAPER — implementación inicial

Se implementaron dos tablas laterales sin reconstruir ni ampliar los CHECK de las tablas legacy:

- `paper_order_lifecycle`: una fila por orden, FK RESTRICT, estado de ciclo ampliado y versión positiva.
- `paper_cash_reservation_state`: una fila por reserva, FK RESTRICT, estado ACTIVE/RESOLVED, remanente no negativo y versión positiva.

La migración Alembic `0023_paper_lifecycle_projections` depende de 0022. El backfill copia los estados AWAITING_PRICE/CANCELLED de órdenes. Para reservas, ACTIVE conserva el importe completo como remanente; RELEASED/CONSUMED se representan como RESOLVED con remanente cero, sin alterar ni reinterpretar las cabeceras históricas o los movimientos económicos.

Las tablas laterales son proyecciones mutables, no historiales ni autorización de ejecución. Los historiales append-only siguen siendo `paper_execution_events` y `paper_cash_reservation_movements`. Los servicios todavía no leen ni escriben estas proyecciones; por tanto, el comportamiento operativo no cambia.

Prueba ampliada para verificar backfill y downgrade a 0021, incluyendo conservación de las cabeceras legacy y eliminación exclusiva de las tablas nuevas. CI del SHA final debe verificarse antes de declarar la migración validada en SQLite/PostgreSQL. No se conectó Binance, no se crearon fills ni se habilitó ejecución.


## 21. Migración 0023 validada y auditoría previa a adaptar servicios — 2026-12-09

### Resultado exacto de CI

La rama `feature/platform-neutral-domain-contracts` quedó en el commit `0de55b63b82131176602b02482479a89093a4c5f`. La migración `0023_paper_lifecycle_projections` y la corrección del nombre de FK `fk_pcr_state_reservation` quedaron cubiertas por el CI Python del SHA exacto: [run 48299728654](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48299728654), `completed / success`.

Pasaron todas las etapas del job `tests`: inicialización de contenedores, instalación, migración SQLite, migración PostgreSQL, validación Docker Compose, construcción de imagen, runtime smoke tests, suite PostgreSQL y validación del backup completo.

La ejecución anterior [48299719570](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48299719570) falló en `Validate PostgreSQL migration` porque el nombre generado de FK excedía el límite de identificadores de PostgreSQL. Se acortó explícitamente en modelo y migración; el run del SHA final pasó. No se debe registrar el fallo anterior como fallo pendiente.

### Auditoría de los servicios contra las nuevas tablas

La inspección de `paper_cash_reservation_service.py` y `paper_order_service.py` confirma que todavía operan sobre las cabeceras legacy:

- `PaperCashReservationService.reserve()` crea la cabecera ACTIVE y valida reglas/costes/efectivo, pero no inserta el movimiento append-only RESERVED ni la fila `paper_cash_reservation_state`.
- `PaperOrderService.cancel()` cambia la cabecera completa a RELEASED y la orden legacy a CANCELLED, pero no añade movimiento RELEASED ni actualiza `paper_cash_reservation_state` o `paper_order_lifecycle`.
- `PaperOrderService.create()` crea la orden legacy AWAITING_PRICE y su `PaperOrderEventModel(CREATED)`, pero aún no crea la proyección `paper_order_lifecycle`.
- Los servicios consultan `paper_orders.status` y `paper_cash_reservations.status`; las proyecciones laterales nuevas todavía no son fuente de lectura ni de bloqueo.
- No existe todavía consumo parcial de reserva. No hay un servicio de aplicación de fills que contabilice ledger e inventario.

Esto es una brecha de integración pendiente, no un fallo de la migración: 0022/0023 crean y rellenan correctamente las estructuras, pero no cambian deliberadamente el comportamiento operativo de los servicios.

### Decisiones para la siguiente implementación

1. Migrar de forma coordinada creación de orden, reserva y cancelación para mantener cabeceras legacy compatibles y escribir las proyecciones/movimientos laterales en la misma transacción.
2. Al crear una orden, insertar lifecycle AWAITING_PRICE con versión inicial. En reserva, insertar RESERVED y estado lateral ACTIVE con remanente original; conciliar siempre el remanente contra los movimientos bajo locks.
3. No promover la orden a OPEN por el solo hecho de reservar efectivo. La aprobación de reglas de mercado y costes no equivale a aprobación de riesgo. Mientras la política de riesgo siga NOT_APPROVED, la orden no puede abrirse para matching ni recibir fills.
4. Cancelar una orden aún no ejecutada debe registrar RELEASED por el remanente total y resolver la proyección de reserva de forma atómica; la cancelación repetida debe resolver por clave idempotente sin duplicar movimientos.
5. Antes de ampliar cancelación a órdenes parciales, diseñar la transición con fills ya liquidados; conservar fills y postings y liberar solo el remanente. No simular parcialmente con la cabecera legacy.
6. Añadir pruebas de servicio para transacción completa, idempotencia, secuencias, remanente, rollback y concurrencia PostgreSQL; conservar pruebas de migración SQLite/PostgreSQL y downgrade.

No se habilita matching, fill applier, ejecución automática, conexión Binance ni trading real. La siguiente etapa es únicamente integrar correctamente los movimientos y proyecciones en los servicios existentes.


## 22. Integración transaccional inicial de orden, reserva y cancelación — 2026-12-09

### Implementación

Se conectaron las proyecciones laterales y movimientos append-only a los servicios existentes, sin ampliar ni modificar los CHECK legacy:

1. **Creación de orden:** `PaperOrderService.create()` inserta `paper_order_lifecycle` con `AWAITING_PRICE`, versión 1, dentro de la misma transacción que la orden y su evento CREATED. Reintentos idempotentes no duplican la proyección.
2. **Reserva:** `PaperCashReservationService.reserve()` crea, en la transacción de la reserva:
   - movimiento `RESERVED`, secuencia 1, por el importe total y moneda de la reserva;
   - proyección `paper_cash_reservation_state`, `ACTIVE`, remanente igual al importe original y versión 1.
   - La orden continúa en `AWAITING_PRICE`: reservar efectivo no equivale a aprobar riesgo ni abrir una orden para matching.
3. **Cancelación sin fills:** `PaperOrderService.cancel()` bloquea cartera, orden, ciclo de vida, reserva y estado lateral. Comprueba que la reserva tenga exactamente el movimiento inicial y que su proyección conserve el importe íntegro. En una sola transacción escribe evento de ejecución `CANCELLED`, movimiento `RELEASED` secuencia 2, resuelve el estado lateral (remanente cero, versión incrementada), actualiza ciclo de vida a CANCELLED y conserva la actualización/auditoría legacy.
4. **Idempotencia:** el evento legacy de cancelación sigue siendo la clave de repetición de la operación. Repetir una cancelación no genera otro evento de ejecución ni otro movimiento de liberación.
5. **Conciliación de efectivo:** `PortfolioService._active_reserved_cash()` deja de sumar ciegamente el importe original. Verifica proyección, secuencias, moneda, movimiento RESERVED y suma de CONSUMED/RELEASED; devuelve el remanente calculado desde los movimientos. Si la conciliación detecta deriva, el cálculo de disponibilidad falla cerrado.
6. **Reconciliación diagnóstica:** ante discrepancia entre proyección y movimientos, la respuesta queda INCONSISTENT y conserva el importe original completo como reserva conservadora; nunca reduce artificialmente el efectivo retenido.
7. **Reset exclusivo de pruebas:** `reset_for_tests()` usa TRUNCATE en el esquema PostgreSQL aislado y, en SQLite, retira y restaura temporalmente los triggers append-only alrededor de la limpieza. No debilita los triggers en ejecución normal.

### Validación

CI Python del SHA `50212206cd3c3094f71a6b6bd8b4ee302a92586f`: [run 48303141090](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48303141090), `completed / success`.

Pasaron instalación, migración SQLite, migración PostgreSQL, configuración Docker Compose, construcción de imagen, runtime smoke tests, suite completa contra PostgreSQL y validación del backup completo.

Los fallos intermedios de la integración revelaron dos defectos reales y ya corregidos:
- Importaciones de modelos incompletas durante la primera edición de servicios/pruebas.
- El reset de pruebas intentaba borrar órdenes mientras eventos de ejecución append-only seguían referenciándolas. Se corrigió el orden y se hizo el reset compatible con triggers/FKs en ambos motores.

### Límites que permanecen

- No se crea transición a OPEN; la política de riesgo continúa NOT_APPROVED.
- No hay consumo parcial de reservas ni fills aplicados.
- No se actualizan inventario, posiciones, comisiones ni ledger por ejecución.
- No existe matching ni ciclo PAPER autónomo.
- No hay conexión Binance ni órdenes reales.
- La cancelación implementada es únicamente para órdenes no ejecutadas con una reserva íntegra; cualquier estado parcial/inconsistente se rechaza.

Siguiente etapa: diseñar y probar consumo parcial de reserva bajo el futuro servicio de aplicación de fills, pero solo después de cerrar la integración de estados y eventos con las transiciones de ejecución y la política de riesgo aprobada.


## 23. Verificación final de integración de reservas y siguiente bloque — 2026-12-09

- HEAD de la rama al iniciar esta verificación: `9ecd4fdaaf98a68fe2b4b5c2023aacedd877e611`.
- CI del commit de integración `6f663f27e39e73a0ecabcd17c849b47165742f41`: run [48303635500](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48303635500), `completed/success`; job `tests` completado con `success`.
- CI del commit de continuidad `9ecd4fdaaf98a68fe2b4b5c2023aacedd877e611`: run [48303642714](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48303642714), `completed/success`; job `tests` completado con `success`.
- La revisión de PR confirma #3 `open`, `draft=true`, `merged=false`, base `feature/shared-python-persistence-runtime`; no se fusiona ni se cambia su base.
- Revisión puntual de servicios confirma que el saldo reservado se deriva de movimientos RESERVED/CONSUMED/RELEASED y se compara con la proyección; inconsistencias bloquean el cálculo de efectivo disponible y la conciliación diagnóstica conserva la reserva original como retención conservadora.
- La reserva idempotente y la cancelación implementada siguen limitadas a reserva íntegra y órdenes no ejecutadas. No deben interpretarse como soporte de consumo parcial.
- Próximo bloque técnico: diseñar, sin implementar todavía, el libro append-only de movimientos de activo base/inventario Spot y sus invariantes por fill. Debe resolver compras, ventas, comisiones USDT, prevención de inventario negativo, claves idempotentes, FKs por orden/fill y conciliación; después se definirá el servicio atómico de aplicación de fills que coordine reserva, ledger, inventario, posición y evento.
- Bloqueos de seguridad sin cambios: riesgo `NOT_APPROVED`; no abrir órdenes, matching, fills, ciclo PAPER autónomo, Binance privado ni trading real. No modificar Android ni pedir nueva prueba física.


## 24. Diseño del libro de inventario Spot y liquidación de fills — 2026-12-09

### Hallazgos del código actual

- `PaperTradingRuleModel` conserva `symbol` y `quote_currency`, pero no identifica explícitamente el activo base. `create_draft()` comprueba que el símbolo termine en USDT; esa comprobación no constituye una fuente fiable del activo base.
- `PaperFillModel` conserva cantidad, precio, nominal, comisión y moneda de comisión, pero no conserva explícitamente base/quote ni la versión de la regla de mercado que dio identidad a esos activos.
- `PaperOrderModel.side` solo distingue LONG/SHORT. No representa explícitamente la acción Spot BUY/SELL. No se debe sobrecargar LONG para inferir la acción de exchange: LONG describe dirección/exposición, mientras BUY y SELL son movimientos de inventario.
- `PaperPositionService.close_position()` cambia el estado de una posición y crea auditoría, pero no crea fill, movimiento de inventario ni liquidación de efectivo. No puede tratarse como una venta Spot liquidada.
- No existe actualmente un libro de activo base. Las posiciones manuales actuales no están respaldadas por fills y no son prueba de inventario disponible.

### Decisiones de diseño (todavía no implementadas)

1. **Identidad explícita de activos:** ampliar la regla de mercado versionada con `base_asset` y conservar `quote_asset` (o el actual `quote_currency` normalizado) en su snapshot. Ambos valores deben venir de metadatos de mercado de fuente autorizada, validarse y aprobarse con la misma versión. Prohibido derivar base_asset separando o recortando `symbol`.
2. **Identidad en la orden y fill:** introducir una acción Spot explícita `BUY`/`SELL` separada de `side=LONG/SHORT`. El fill debe congelar `trade_action`, `base_asset`, `quote_asset`, `trading_rule_id` y `trading_rule_version`. La orden y el fill deben coincidir con la regla aprobada capturada; un cambio posterior de regla no reinterpreta fills antiguos.
3. **Libro append-only de activo base:** nueva tabla conceptual `paper_asset_movements`, una fila por fill y activo base, con `id`, `portfolio_id`, `order_id`, `fill_id`, `asset`, `movement_sequence`, `movement_type` (BUY/SELL), `quantity_delta` firmado, `idempotency_key` y `created_at`. BUY exige delta positivo; SELL exige delta negativo. Cantidad decimal finita, positiva en magnitud y dentro de Numeric(24,8). FKs compuestas fill/orden, unicidad de fill y clave idempotente, secuencia única por cartera+activo, índices de consulta y triggers append-only SQLite/PostgreSQL.
4. **No duplicar efectivo:** el libro de activo registra el activo base. El ledger existente sigue siendo el libro de efectivo quote USDT. Cada fill crea exactamente un movimiento de base y un posting neto de USDT, ambos enlazados al fill y dentro de la misma transacción.
5. **Signos y liquidación USDT inicial:** BUY: base (+quantity), ledger USDT ( -(quote\_quantity + fee\_amount) ). SELL: base ( -quantity), ledger USDT ( +(quote\_quantity - fee\_amount) ). Rechazar si la comisión supera el cobro de venta. En esta primera etapa `fee_currency` debe ser exactamente USDT; cualquier comisión en base, BNB u otro activo se rechaza sin escribir nada. No descontar dos veces la comisión.
6. **Reserva de compra:** el movimiento CONSUMED de reserva enlazado al fill debe equivaler al débito real USDT del BUY (nominal más comisión). La reserva restante se mantiene para la cantidad no ejecutada; al completar, cancelar o expirar se libera solo el remanente. Si el coste real excede lo reservado, rollback y rechazo; nunca tomar efectivo no reservado. SELL no consume reserva de compra: exige inventario base disponible suficiente.
7. **Prevención de inventario negativo y concurrencia:** la aplicación de un fill bloquea la cartera y orden, lee el saldo base como suma exacta de movimientos, y valida `saldo_actual + delta >= 0` dentro de la misma transacción que inserta el movimiento. La serialización inicial por bloqueo de cartera evita dos ventas concurrentes gastando el mismo inventario. No usar balances cacheados como fuente de verdad.
8. **Idempotencia y atomicidad:** la clave idempotente del fill, secuencia por orden, referencia de evento y unicidad de movimiento/ledger deben impedir doble aplicación. Una sola transacción debe insertar fill, evento, movimiento de reserva (si BUY), posting USDT, movimiento base, actualizar lifecycle/proyecciones y posición fill-backed. Cualquier fallo revierte todas las escrituras.
9. **Posiciones:** las posiciones de estrategia serán proyecciones respaldadas por fills, no una fuente independiente de inventario. La apertura se apoya en BUY contabilizados; el cierre/reducción se apoya en SELL contabilizados. Una posición no puede marcarse CLOSED solo por una llamada que no haya liquidado un fill. La cantidad abierta debe conciliar con BUY menos SELL atribuibles a esa posición.
10. **Sin backfill ficticio:** la migración inicial crea el libro vacío. No convertir posiciones manuales existentes en movimientos BUY porque no hay fills ni liquidaciones que prueben esos activos. Deben marcarse como legacy/no conciliadas y quedar fuera del inventario vendible hasta una reconciliación explícita y auditada.
11. **Conciliación:** por cartera+activo, saldo = suma de `quantity_delta`; saldo nunca negativo. Por fill debe existir exactamente un movimiento base y un posting quote neto, y para BUY un CONSUMED de reserva del importe real; comisiones y nominal deben coincidir con el snapshot del fill. Diferencias generan INCONSISTENT y bloquean nuevas ventas/fills de esa cartera, sin corregir silenciosamente el historial.
12. **Pruebas obligatorias:** compra completa/parcial, venta completa/parcial, venta superior al inventario, dos ventas concurrentes, comisión USDT, comisión en activo no permitido, comisión superior al ingreso, quote/base incorrectos, fill duplicado, secuencia duplicada, error a mitad de transacción/rollback, consumo y liberación parcial de reserva, conciliación de saldos, migración/backfill vacío, triggers append-only, FKs y downgrade en SQLite y PostgreSQL.

### Orden de implementación recomendado

A. Añadir identidad base/quote a la captura y aprobación de reglas; validar fuente y snapshot, sin habilitar fills.
B. Añadir acción Spot explícita BUY/SELL a la intención de orden, manteniendo LONG/SHORT como dirección y rechazando SHORT.
C. Crear migración aditiva para identidad de activos, snapshots de fill y tabla append-only de movimientos base; no reconstruir tablas legacy ni fabricar backfill.
D. Implementar funciones puras de cálculo/signos y pruebas.
E. Diseñar/implementar el fill applier atómico solo cuando exista una política de riesgo versionada y aprobada y los contratos anteriores estén validados.

### Bloqueos de seguridad

Todo lo anterior es diseño. No se añadieron columnas, tablas, migraciones ni servicios en este bloque. Riesgo continúa `NOT_APPROVED`; no se abre lifecycle, no se crea fill, no hay matching ni ejecución autónoma. Binance privado y trading real permanecen deshabilitados.


## 25. Identidad explícita base/quote — implementación validada — 2026-12-09

- Se añadió `base_asset` a las reglas PAPER. Es nullable únicamente para preservar registros históricos; los nuevos borradores exigen base explícita, validada y normalizada en mayúsculas, distinta de `quote_asset`.
- La captura de Binance Spot obtiene `baseAsset` y `quoteAsset` desde `exchangeInfo`; no deduce el activo base recortando el símbolo. La validación y el snapshot exigen identidad explícita y fallan cerrados ante reglas legacy sin base.
- Migración Alembic `0024_paper_rule_asset_identity`: columna nullable para conservar legacy, protección de nuevas inserciones y de la identidad ya persistida mediante triggers SQLite/PostgreSQL. El downgrade elimina triggers y columna.
- Pruebas cubren captura, validación, reglas históricas, preservación de registros, rechazo de nuevas reglas sin base, inmutabilidad y downgrade. Se corrigieron fixtures/rutas de sustitución de reglas para conservar `base_asset`.
- Commit validado: `484830736a97309b6580afdef0c395454aa79ef8`. CI exacto [48311774301](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48311774301): `completed/success`.
- Este bloque solo fija identidad de activos. No añade BUY/SELL a órdenes, no crea inventario ni fills, no cambia el servicio de ejecución y no autoriza operaciones. Riesgo sigue `NOT_APPROVED`; Binance privado y trading real continúan deshabilitados.
- Siguiente bloque recomendado: separar explícitamente la acción Spot `BUY/SELL` de la dirección `LONG/SHORT`, manteniendo SHORT no ejecutable, con contratos portables, adaptadores, validación y pruebas. No implementar fill applier.


## 26. Contrato Spot BUY/SELL separado de LONG/SHORT — especificación previa a implementación

La auditoría del código actual confirma que `side` está almacenado en `paper_orders`, forma parte del contrato portable y de la API, y además determina el precio de referencia (LONG usa ask; SHORT usa bid) y la validación del límite. Por tanto, añadir un campo aislado sin migrar esas dependencias produciría decisiones de precio semánticamente incorrectas.

### Semántica obligatoria

- `trade_action` representa la operación Spot sobre inventario: `BUY` o `SELL`.
- `side` representa la dirección de la estrategia/posición: `LONG` o `SHORT`. No es sinónimo de compra/venta.
- En el alcance inicial Spot LONG-only, las intenciones ejecutables deberán ser `side=LONG`; `trade_action=BUY` adquiere activo base y `trade_action=SELL` reduce inventario base previamente conciliado. Una orden `side=SHORT` se rechaza para ejecución, aunque se pueda conservar como dato analítico no ejecutable.
- Precio de referencia y condición LIMIT deben derivarse de `trade_action`: BUY usa ask y solo satisface límite si ask <= limit_price; SELL usa bid y solo satisface límite si bid >= limit_price. Nunca derivarlos de `side`.
- `stop_price` no debe reinterpretarse como trigger de venta ni usarse para autorizar una orden. Su semántica actual está acoplada a LONG/SHORT; antes de aceptar SELL deberá definirse si se conserva como dato analítico o se reemplaza por un contrato separado de protección. Hasta entonces, el nuevo flujo SELL permanece rechazado.
- Persistencia debe guardar la acción explícita en la orden y en el payload de auditoría/idempotencia. La migración debe preservar filas antiguas sin inventar su acción; las órdenes legacy quedan no ejecutables hasta reconciliación explícita. No deducir BUY/SELL de LONG/SHORT.
- Actualizar de forma coordinada contratos portables, adaptadores Pydantic, request/response API, modelo SQLAlchemy, migración Alembic, servicio de órdenes, evaluador de mercado, eventos/auditoría y pruebas SQLite/PostgreSQL. La app Android debe permanecer compatible; no tocar APK en este bloque salvo que se demuestre que consume este endpoint y requiere adaptación.

### Criterio de aceptación y bloqueo

Pruebas obligatorias: BUY toma ask y valida ask <= límite; SELL toma bid y valida bid >= límite; side SHORT se rechaza para ejecución; BUY/SELL no se deducen de LONG/SHORT; payload e idempotencia distinguen acciones; legacy sin acción queda bloqueada; migración preserva datos y downgrade; no cambia riesgo, reserva, fills, ledger ni inventario. Esta especificación no habilita ejecución. Política de riesgo sigue `NOT_APPROVED`; fill applier y matching permanecen bloqueados.


## 27. Auditoría de superficie de órdenes y alcance de implementación — 2026-12-09

La revisión posterior a la especificación BUY/SELL detectó una condición de integración que debe resolverse antes de ampliar el contrato HTTP:

- `PaperOrderService` y `PaperOrderEvaluationService` están compuestos dentro de `PaperServiceRuntime`, pero la inspección de `backend/app/main.py` no encuentra rutas HTTP que creen, cancelen o evalúen órdenes PAPER. La API actual expone cartera y riesgo, no un endpoint de órdenes.
- `CreatePaperOrderRequest` y `PaperOrderResponse` existen como esquemas, y el adaptador `paper_order_to_domain()` está disponible, pero eso no demuestra que haya una ruta pública que los consuma.
- Por tanto, el bloque BUY/SELL no debe inventar una nueva ruta ni cambiar la superficie HTTP sin decidir primero si la intención es mantener el servicio interno o exponer formalmente endpoints autenticados. La autenticación global de `/api/` requiere `API_OPERATOR_TOKEN` configurado.
- El contrato de dominio y persistencia sí puede prepararse de forma aditiva, pero debe mantenerse coherente con el hecho de que no existe actualmente una ruta HTTP de órdenes. No añadir una ruta como efecto colateral de separar BUY/SELL.
- El evaluador actual usa `side` para elegir ask/bid y comparar el límite; ese comportamiento debe migrar a `trade_action` cuando se implemente el cambio. La evaluación seguirá siendo de solo lectura y bloqueada por ausencia de política de riesgo aprobada.
- El servicio de creación persiste la orden y auditoría/idempotencia; la nueva acción deberá formar parte de ambas representaciones. Las órdenes históricas sin acción no reciben backfill inferido.

### Decisión de secuencia

1. Mantener el contrato de negocio definido en la sección 26.
2. En la implementación, añadir acción explícita a contrato portable, modelo y migración sin reinterpretar `stop_price` ni modificar el significado de `side`.
3. Actualizar servicio y evaluador con pruebas de acción/precio; bloquear SHORT y SELL en el alcance inicial hasta que sus prerrequisitos estén demostrados.
4. Tratar la exposición HTTP como decisión separada; no crear endpoints automáticamente.
5. No tocar Android ni APK: el prototipo no ejecuta `PaperServiceRuntime`.

No se modificó código operativo en esta auditoría. Política de riesgo `NOT_APPROVED`; sin matching, fill applier, ejecución PAPER autónoma, Binance privado ni trading real.


## 28. Dependencia Android del contrato portable de órdenes — corrección de auditoría — 2026-12-09

Una inspección directa del código de compatibilidad Android corrigió una conclusión de la sección 27: aunque Android no ejecuta `PaperServiceRuntime` ni consume la API de órdenes, sí instancia `CreatePaperOrder` directamente en `android/app/src/main/python/android_smoke.py` como prueba de compatibilidad Chaquopy.

Consecuencias para el cambio BUY/SELL:

- Si `trade_action` se vuelve obligatorio en el contrato portable, el probe Android también debe suministrar una acción explícita (BUY en su caso LONG de prueba), y las pruebas de contrato que construyen órdenes deben actualizarse.
- Esto no requiere crear endpoints ni conectar Android al runtime PAPER. Es una actualización de compatibilidad del probe, no una integración de trading.
- El workflow Android vigila `engine/**`, por lo que un cambio en el contrato puede disparar una nueva construcción APK. Esa construcción automática no implica instalarla en el teléfono ni pedir una nueva prueba física.
- No se debe conservar una acción implícita/default BUY solo para evitar actualizar el probe: eso permitiría crear nuevas intenciones sin expresar la operación Spot y contradice la separación BUY/SELL.

La implementación coordinada debe incluir `android_smoke.py` y tests de motor junto con contrato, adaptador, servicio, evaluador, modelo y migración. No se debe modificar Kotlin ni el identificador de paquete Android, ni solicitar reinstalación. La acción debe aparecer en snapshot de idempotencia y auditoría; las filas históricas permanecen `NULL` y bloqueadas.


## 29. Implementación del contrato Spot BUY/SELL — 2026-12-09

La implementación coordinada del contrato de acción Spot quedó integrada y validada en la rama `feature/platform-neutral-domain-contracts`.

- El contrato portable `CreatePaperOrder` ahora exige `trade_action` explícito (`BUY` o `SELL`). El esquema de entrada API también lo exige; la respuesta permite `NULL` únicamente para representar órdenes históricas.
- La validación de la fase inicial admite únicamente `BUY + LONG`. SELL se rechaza para creación y evaluación; SHORT se rechaza para ejecución. Esto evita aceptar una venta sin semántica de stop resuelta ni inventario base conciliado.
- El servicio de órdenes persiste la acción y la incorpora al snapshot/evento de auditoría. El evaluador incorpora la acción a su snapshot, revalidación bajo lock y clave idempotente; BUY usa exclusivamente ask y la condición LIMIT ask <= limit_price.
- El evaluador bloquea órdenes legacy con `trade_action=NULL`, SELL y SHORT. Continúa siendo read-only: no crea fills, no modifica posiciones ni ledger y no autoriza ejecución.
- El modelo SQLAlchemy incorpora `trade_action` nullable para legacy y restricción de valores. La migración Alembic `0025_paper_order_trade_action` conserva NULL histórico sin inferir intención, exige acción en nuevas inserciones y protege la acción persistida frente a cambios mediante triggers SQLite/PostgreSQL. El downgrade elimina triggers y columna.
- El probe Python de Android/Chaquopy declara BUY explícitamente para su caso LONG. No se modificaron Kotlin ni APK, y no se solicitó repetir pruebas físicas.
- Se actualizaron contratos, adaptadores, fixtures y pruebas de servicio, evaluación, compatibilidad, API y migración. Se corrigieron dos fallos de suite: requests de prueba que omitían el nuevo campo y una inserción de fixture histórico que debía usar exclusivamente columnas existentes en el esquema antiguo.
- HEAD de código validado: `47a79b6066b17ac42f2d0b474472bd32a6478309`. CI exacto [48385607198](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48385607198): `completed/success`; completaron correctamente migraciones SQLite/PostgreSQL, configuración y build Docker, runtime smoke tests, suite PostgreSQL y validación de backup bundle.

### Límites que permanecen

Esta implementación formaliza la intención, no la ejecución. SELL sigue deshabilitada hasta resolver `stop_price`, demostrar inventario base derivado de fills y aprobar la contabilidad correspondiente. La política de riesgo sigue `NOT_APPROVED`; no existe autorización de fills, matching, fill applier ni ciclo PAPER autónomo. No se conectan endpoints privados de Binance, no se usan claves y no hay trading real. No se creó endpoint HTTP de órdenes como efecto colateral.


## 30. Auditoría de semántica de `stop_price` — 2026-12-09

Auditoría de solo lectura posterior a la implementación explícita de `trade_action`.

### Hallazgos confirmados

- `CreatePaperOrderRequest` y el contrato portable `CreatePaperOrder` exigen `stop_price` positivo para toda orden MARKET y LIMIT. Para LIMIT LONG, el contrato solo comprueba que `stop_price < limit_price`; no configura ni dispara una orden stop. Para MARKET no existe relación con un precio de entrada o de referencia en el contrato de orden.
- `PaperOrderService` persiste `stop_price` y lo incluye en el snapshot de idempotencia. `PaperOrderEvaluationService` no lee ni evalúa `stop_price` como condición de activación: la evaluación de BUY usa ask y, para LIMIT, comprueba únicamente `ask <= limit_price` además de las validaciones de datos/reglas de mercado.
- El servicio de riesgo usa otro contrato, `RiskCheck`, con su propio `entry_price` y `stop_price`; calcula distancia de riesgo y tamaño informativo, y persiste `INFORMATIONAL_ONLY`. Ese cálculo no está vinculado automáticamente al `stop_price` de la orden ni autoriza su ejecución.
- Por tanto, el campo `stop_price` de una orden no debe presentarse como Stop Loss operativo ni como garantía de limitar pérdidas. Actualmente es un dato requerido y persistido con validación geométrica parcial; no existe protección automática asociada.
- La evaluación TOCTOU compara símbolo, side, trade_action, tipo, límite y estado; no compara `stop_price`. Como el evaluador no consume ese campo para decidir el resultado y no crea fills, no se ha cambiado el código en esta auditoría. Antes de cualquier consumidor futuro del stop, este deberá formar parte de los snapshots/revalidaciones y de la política de riesgo versionada.

### Decisión y trabajo futuro

No se modifica el contrato ni se elimina el campo en esta fase: hacerlo sin una migración de compatibilidad y sin decidir la semántica rompería clientes/fixtures y podría alterar snapshots de idempotencia. Mantener SELL, SHORT y ejecución deshabilitadas. Antes de implementar órdenes stop o activar PAPER, separar explícitamente: (1) precio/condición de entrada de la orden; (2) stop de riesgo de la estrategia/posición; (3) mecanismo de activación y ejecución del stop. Definir tipos de orden, disparador, precio de referencia, comportamiento ante gaps/datos obsoletos, persistencia, auditoría, idempotencia y protección TOCTOU. El stop de riesgo debe seguir siendo informativo hasta que exista una política aprobada y un mecanismo de ejecución seguro.


## 31. Auditoría de filtros de mercado Spot — 2026-12-09

Auditoría de solo lectura de la captura pública `exchangeInfo`, la regla versionada, el validador de órdenes LIMIT y la reserva de efectivo.

### Hallazgos confirmados

- `BinanceSpotRuleCaptureService` captura `PRICE_FILTER.tickSize`, `LOT_SIZE.stepSize/minQty/maxQty` y el nominal mínimo de `MIN_NOTIONAL`/`NOTIONAL`. El modelo `PaperTradingRuleModel`, `TradingRuleSnapshot` y la reserva persistida no contienen los límites `PRICE_FILTER.minPrice` ni `PRICE_FILTER.maxPrice`.
- El parser de captura actualmente lee `tickSize` de `PRICE_FILTER` e ignora esos dos límites. `PaperTradingRuleValidator` comprueba el múltiplo de `tickSize`, pero no comprueba el rango mínimo/máximo de precio. Por tanto, una orden LIMIT cuyo precio esté alineado con tickSize pero fuera de minPrice/maxPrice puede superar la validación interna.
- La reserva de efectivo invoca el mismo validador y congela tickSize/stepSize/cantidades/nominal, pero no puede congelar ni comprobar límites de precio que el modelo no representa. El defecto afecta tanto a la aceptación de la reserva como a la evidencia de reglas usada para ella.
- La captura rechaza `NOTIONAL.maxNotional` positivo porque el modelo no lo representa; ese comportamiento es conservador. Los filtros desconocidos, incluido `PERCENT_PRICE_BY_SIDE`, también se rechazan en vez de ignorarse.
- `MARKET_LOT_SIZE` está en la lista de filtros ignorados. La fase actualmente validada es LIMIT LONG, no MARKET; no se debe ampliar a órdenes MARKET sin modelar y aplicar ese filtro.
- La validación actual de LOT_SIZE rechaza cantidades que no sean múltiplos de stepSize y las que queden fuera de minQty/maxQty; no aplica redondeo silencioso. El precio se valida por tickSize, pero carece del control minPrice/maxPrice descrito arriba.
- `PERCENT_PRICE` tiene un flujo de referencia dinámico separado y fail-closed. La captura deja la regla pendiente y la aprobación se bloquea hasta que exista validación de referencia. El evaluador comprueba el snapshot/versionado y no autoriza ejecución.

### Decisión y trabajo requerido

No se modifica código durante esta auditoría. El defecto de minPrice/maxPrice debe corregirse antes de considerar fiables nuevas reservas PAPER. La corrección coordinada debe añadir ambos campos a modelo, migración, aprobación/snapshot, captura Binance, validación, snapshot de reserva y pruebas SQLite/PostgreSQL; preservar las reglas históricas sin inventar límites y mantenerlas no ejecutables hasta una nueva captura/validación aprobada. El validador debe rechazar precios fuera de rango y conservar la validación exacta de tickSize sin redondear.

Antes de habilitar MARKET, deben modelarse y validarse sus filtros propios, incluidos `MARKET_LOT_SIZE` y la semántica de `MIN_NOTIONAL`/`NOTIONAL` para mercado. Antes de admitir cualquier filtro nuevo, se debe capturar/versionar su configuración completa y comprobarla en la misma versión de regla usada por la orden/reserva.

No se habilitan fills, matching, SELL, SHORT ni ejecución autónoma. La política de riesgo sigue `NOT_APPROVED`; PR #3 permanece draft y sin fusionar.


### Implementación del soporte PRICE_FILTER — 2026-12-09

La corrección se implementó en la rama sin habilitar ejecución:

- `PaperTradingRuleModel`, `TradingRuleSnapshot` y la aprobación persistente incluyen `min_price` y `max_price`. Ambos valores son obligatorios en nuevas reglas. Los valores cero se conservan literalmente y significan que ese límite está desactivado según Binance; un límite positivo se aplica como cota inclusiva.
- La captura de `exchangeInfo` exige ambos campos, conserva decimales y rechaza valores negativos, mal formados, incoherentes o con más de ocho decimales.
- `PaperTradingRuleValidator` falla cerrado cuando una regla histórica no tiene ambos campos y rechaza LIMIT prices por debajo de minPrice o por encima de maxPrice, además de conservar la validación tickSize. No redondea.
- `PaperCashReservationModel` y `PaperCashReservationSnapshot` congelan ambos límites. La reserva compara la versión y los límites preleídos con la regla bloqueada antes de persistir, y guarda ambos valores en su snapshot.
- Migración `0026_paper_rule_price_bounds` añade columnas nullable a reglas y reservas para preservar históricos sin inferencias. Triggers SQLite/PostgreSQL exigen límites explícitos en nuevas reglas y snapshots de reserva, y hacen inmutables esos campos. No se asignan límites retrospectivos a filas antiguas.
- Se añadieron pruebas de captura, límites inferior/superior, límites desactivados, rechazo de reglas legacy y migración reversible.

La primera ejecución CI de esta implementación encontró un argumento duplicado en un fixture de prueba; se corrigió en el commit `1b896f6736a55d31141fb2649f72e0a5457d3486`. La validación completa del SHA corregido queda pendiente. La ejecución sigue siendo read-only/PAPER: sin fills, SELL, SHORT, MARKET ni dinero real.
