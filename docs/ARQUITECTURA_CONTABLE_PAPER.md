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
