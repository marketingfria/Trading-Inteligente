# Diseño del libro de activos y liquidación PAPER

Fecha: 2026-12-10  
Estado: diseño contable con fundación pasiva 0028 implementada; **los servicios de liquidación no están implementados y este documento no autoriza ejecución**.

## 1. Objetivo y límites

Definir cómo un fill PAPER confirmado se convierte, de forma idempotente y atómica, en:
- un movimiento de efectivo de la moneda cotizada;
- un movimiento del activo base;
- el consumo de la reserva de efectivo que corresponda;
- una transición de lifecycle y sus proyecciones.

El alcance inicial sigue siendo Binance Spot, LONG, par con cotización USDT, solo PAPER. No se conectan endpoints privados, claves ni órdenes reales. La política de riesgo sigue sin aprobarse (NOT_APPROVED) y execution_authorized=false. Este documento no habilita matching ni fill applier.

## 2. Estado actual verificado

- PaperFillModel es append-only y conserva cantidad, precio, cantidad cotizada, fee, moneda de fee, evento de ejecución, secuencia y clave idempotente.
- La identidad de la operación no está congelada en el fill: faltan acción BUY/SELL, activo base, activo cotizado e identidad/versión de regla de mercado.
- LedgerEntryModel admite movimientos de cartera y tiene clave idempotente global, pero no vínculo único a un fill.
- No existe paper_asset_movements; por tanto, el inventario no puede derivarse de un libro de activos.
- Los registros de posición actuales no prueban liquidación: se pueden crear/cerrar sin fill ni movimiento económico.
- Las reservas de efectivo tienen movimientos append-only y proyección de estado; actualmente los servicios soportan reserva inicial y liberación íntegra sin fills, no liquidación parcial.
- Los fills existentes pueden ser históricos/legacy y no contienen toda la información necesaria para inferir liquidación. No se debe fabricar esa información.

## 3. Principios contables

### 3.1 Dos libros separados

1. **Libro de efectivo cotizado**: ledger_entries, para USDT en el alcance inicial.
2. **Libro de inventario base**: nueva tabla append-only paper_asset_movements, para unidades del activo base (por ejemplo, BTC).

No se debe sumar unidades de activos distintos ni confundir una posición técnica con inventario disponible.

### 3.2 Convención de signos

Para un fill Spot:
- BUY: posting de efectivo negativo por quote_quantity + fee_amount; movimiento base positivo por quantity.
- SELL: posting de efectivo positivo por quote_quantity - fee_amount; movimiento base negativo por quantity.
- Fee en USDT solamente en la primera versión. Fee en base, BNB u otra moneda debe bloquear el fill antes de contabilizarlo; no convertirla ni estimarla silenciosamente.
- quote_quantity debe coincidir con quantity × price bajo la precisión contractual, sin redondeo silencioso. La validación de tick/step y precisión debe ocurrir antes de crear el fill.

La comisión se carga en USDT y no altera la cantidad de activo base recibida/vendida. Si una futura modalidad permite comisión en otro activo, requiere un tercer movimiento explícito y una decisión de producto separada.

### 3.3 Un fill, una liquidación

Cada fill contabilizado debe producir exactamente:
- un posting de ledger quote;
- un movimiento del activo base;
- cero o un movimiento CONSUMED de reserva, según BUY y la reserva asociada;
- el evento y actualización de lifecycle correspondientes.

Las referencias al fill deben ser únicas en cada libro. Reintentar el mismo evento no puede duplicar ningún efecto económico.

## 4. Contrato de identidad congelada en el fill

La migración futura debe ampliar el contrato del fill con, como mínimo:
- trade_action: BUY o SELL;
- base_asset y quote_asset, normalizados en mayúsculas;
- trading_rule_id y trading_rule_version;
- symbol o una referencia inequívoca al símbolo de la orden;
- opcionalmente, hash canónico del snapshot de reglas usado para validar.

La identidad se obtiene de una regla de mercado APPROVED y validada, nunca deduciendo base/quote al cortar el símbolo. Debe comprobarse que regla, orden y fill coinciden en símbolo, activos, versión y acción permitida. Para la primera versión, la cotización debe ser USDT y la acción Spot admitida es BUY/SELL con lado LONG; SHORT queda rechazado.

Las filas históricas de fills conservarán los nuevos campos como NULL. NULL significa **legacy no liquidable/no conciliado**, no se completa con heurísticas. Un trigger o validación de base debe exigir todos los campos para los nuevos inserts después de la migración. No se actualizan filas históricas porque la tabla es inmutable.

## 5. Diseño lógico propuesto

### 5.1 paper_asset_movements

Tabla append-only con campos conceptuales:
- id;
- portfolio_id;
- asset;
- amount (NUMERIC(24,8), coherente con la precisión del backend);
- movement_type (inicialmente FILL_BUY / FILL_SELL; tipos de ajuste solo si se aprueban explícitamente);
- fill_id, order_id;
- idempotency_key;
- created_at.

Restricciones propuestas:
- amount != 0;
- FILL_BUY exige amount > 0; FILL_SELL exige amount < 0;
- UNIQUE(fill_id) para impedir más de un movimiento base por fill;
- UNIQUE(idempotency_key);
- FK compuesta fill↔order y FK order↔portfolio, para impedir que el movimiento atribuya un fill a otra cartera;
- índices por (portfolio_id, asset) y orden temporal/identificador;
- triggers de inmutabilidad UPDATE/DELETE tanto en SQLite como PostgreSQL.

No usar FLOAT/REAL. El backend actual usa NUMERIC(24,8); el almacén Android mantiene decimales canónicos como TEXT y Decimal. La implementación Android deberá respetar esa representación, sin convertir a float.

### 5.2 Vínculo fill↔ledger

Añadir a ledger_entries un fill_id nullable para conservar depósitos/retiros y registros históricos. Para los postings de fill:
- UNIQUE(fill_id) (permitiendo múltiples NULL según el motor);
- FK compuesta (fill_id, order_id) hacia el fill;
- FK (order_id, portfolio_id) hacia la orden/cartera, con la correspondiente clave única compuesta en paper_orders;
- CHECK de tipo de entrada y signo/moneda compatible con el contrato de liquidación.

Si el diseño de las tablas existentes impide agregar esas FKs sin riesgo de compatibilidad, alternativa aceptable: tabla puente append-only paper_fill_settlements con UNIQUE(fill_id), referencias a ledger entry y asset movement, y FKs compuestas. No duplicar ambos diseños sin necesidad: elegir tras validar compatibilidad SQLite/PostgreSQL y migraciones históricas.

### 5.3 Snapshot de fill y compatibilidad legacy

Los nuevos campos del fill se añaden nullable para no reescribir filas existentes. Los nuevos inserts se protegen mediante trigger/constraint de ambas bases de datos para exigir identidad completa. No se altera ni se backfillea un fill antiguo.

Un fill antiguo sin identidad congelada queda fuera del inventario y de la valoración fiable hasta una conciliación explícita basada en evidencia verificable. No se permite vender ese inventario.

### 5.4 Reservas de efectivo BUY

- La reserva solo aplica a BUY en esta fase.
- Por cada fill BUY, calcular el efectivo realmente consumido: quote_quantity + fee_amount.
- Insertar un movimiento CONSUMED con referencia única al fill y reducir la proyección remaining_amount en la misma transacción.
- Al completar/cancelar la orden, liberar únicamente el remanente no consumido con un movimiento RELEASED.
- Nunca consumir más que el remanente; la suma de CONSUMED + RELEASED no puede superar RESERVED.
- Si el fill no tiene una reserva activa válida, o los importes no concilian, bloquear y revertir toda la transacción.

No crear una reserva de efectivo para SELL. Cuando se habilite SELL, deberá existir un mecanismo separado de bloqueo/reserva de inventario para evitar vender simultáneamente las mismas unidades.

## 6. Reglas de inventario

El inventario disponible de un activo se deriva de la suma de movimientos base contabilizados para cartera y activo, menos cualquier bloqueo/reserva de inventario futura. En esta primera etapa, como SELL no se habilita hasta implementar ese bloqueo, solo se contabiliza inventario BUY y se impide vender.

Antes de habilitar SELL:
- bloquear/serializar por cartera+activo;
- calcular saldo desde el libro append-only dentro de la transacción;
- restar reservas de inventario activas;
- rechazar si el disponible es menor que la cantidad solicitada;
- evitar saldo negativo mediante una garantía transaccional compatible con SQLite y PostgreSQL;
- probar dos ventas concurrentes que compiten por las mismas unidades.

No confiar en paper_positions ni en cantidades de órdenes para calcular inventario.

## 7. Transacción atómica del fill applier futuro

La unidad de trabajo propuesta es una sola transacción:
1. Bloquear/serializar la cartera y la orden; verificar que la orden sigue abierta y la secuencia del fill es la siguiente.
2. Revalidar snapshot de orden, regla de mercado, quote y política de riesgo aprobada/versionada. Si la política no está aprobada, no continuar.
3. Validar acción, activos, fee, precisión, cantidad, precio y reserva.
4. Insertar evento de ejecución idempotente.
5. Insertar fill inmutable con identidad congelada.
6. Insertar exactamente un posting quote vinculado al fill.
7. Insertar exactamente un movimiento base vinculado al fill.
8. Insertar CONSUMED de reserva y actualizar su proyección, si BUY.
9. Actualizar lifecycle y proyecciones de posición derivadas del ledger/fills.
10. Comprobar invariantes y confirmar commit.

Cualquier error en los pasos debe provocar rollback completo. No se permite que el fill quede guardado sin sus dos postings, ni que una proyección avance sin el libro económico.

Las llamadas de red nunca deben ocurrir dentro de esta transacción. Los datos de mercado se capturan y verifican antes; dentro de la transacción se valida que la evidencia no haya quedado obsoleta y que la orden/regla no haya cambiado.

## 8. Idempotencia y concurrencia

- Clave idempotente estable por fill/evento; no generar una nueva clave en cada reintento.
- UNIQUE en fill idempotency, secuencia por orden, ledger fill_id, asset movement fill_id y consumo de reserva fill_id.
- Si llega un duplicado idéntico, devolver el resultado ya contabilizado; si la misma clave trae payload distinto, conflicto y bloqueo.
- Bloquear por cartera/orden y, para inventario, por cartera+activo.
- Usar constraints como última barrera, no depender solo de comprobaciones Python.
- En SQLite, usar transacciones de escritura adecuadas y comprobar el comportamiento de locks; en PostgreSQL, SELECT ... FOR UPDATE y constraints.
- Nunca capturar una violación de unicidad para continuar con efectos parciales.

## 9. Migración, datos legacy y rollback

La futura migración debe:
1. Añadir columnas nullable al fill y al ledger; crear claves/índices necesarios.
2. Crear tabla de movimientos base, triggers de inmutabilidad y FKs/constraints.
3. Crear triggers que exijan identidad en nuevos fills.
4. Mantener intactas las filas legacy y sus claves.
5. No crear movimientos de activo ni postings de ledger retroactivos para fills antiguos.
6. Ejecutar validación de integridad y pruebas de migración desde bases vacías y desde cada versión soportada.

La migración debe ser reversible solo mientras no haya liquidaciones nuevas. Si ya existen movimientos económicos, downgrade destructivo no es aceptable: debe abortar con explicación o requerir un procedimiento de exportación/reconciliación explícito. No eliminar ni reconstruir datos contables para hacer pasar un rollback.

## 10. Matriz mínima de pruebas antes de implementar

### Esquema y migración
- SQLite y PostgreSQL: migración limpia, actualización desde versión previa, constraints, FKs, triggers.
- Verificar que fills legacy siguen intactos y no aparecen en inventario.
- Rechazar nuevo fill sin acción/base/quote/regla/version.
- Rechazar UPDATE/DELETE en fills, ledger de fill y asset movements.

### Contabilidad
- BUY: ledger negativo exacto, inventario base positivo exacto, fee USDT incluida una vez.
- SELL: ledger positivo neto, inventario base negativo; solo después de habilitar reserva/lock de inventario.
- Rechazar fee en moneda distinta de USDT.
- Rechazar mismatch entre cantidad×precio y quote_quantity, activos o versión de regla.
- Rechazar cantidad/importe fuera de precisión; sin redondeo silencioso.

### Atomicidad e idempotencia
- Inyectar fallo después de cada inserción/actualización y comprobar rollback total.
- Repetir el mismo fill y comprobar un único ledger posting, un movimiento base y un consumo de reserva.
- Reutilizar idempotency key con payload distinto y comprobar conflicto.
- Dos BUY concurrentes no pueden sobreconsumir efectivo reservado.
- Dos SELL concurrentes no pueden vender más inventario del disponible.
- Fill parcial seguido de otro fill y cancelación: consumo acumulado correcto y liberación exacta del remanente.
- Cualquier discrepancia entre libro y proyección bloquea nuevas operaciones y requiere conciliación.

## 11. Orden de implementación recomendado

La política de riesgo y el libro de activos tienen una dependencia mutua de diseño, pero no deben bloquearse circularmente. Se separa preparar y probar la contabilidad de autorizar su uso:

1. Cerrar conjuntamente los contratos de identidad del fill, ledger quote, libro de activos, fees, reservas parciales y definición de equity. Esta fase es de diseño; no aprueba parámetros cuantitativos ni ejecución.
2. Implementar únicamente el esquema pasivo: migraciones, constraints, claves foráneas, triggers append-only y protecciones de downgrade en SQLite/PostgreSQL. No añadir todavía un camino que cree fills o contabilice operaciones.
3. Implementar conciliación y snapshots de solo lectura para ledger, reservas, fills legacy e inventario. Deben bloquearse las discrepancias; no inferir inventario a partir de posiciones ni completar fills legacy.
4. Validar la fórmula de equity y la valoración conservadora con fixtures y pruebas de precisión/frescura. Si hay fills legacy no conciliables, el snapshot no puede declararse completo.
5. Definir los parámetros de riesgo con sus unidades y aprobar una versión explícita mediante el mecanismo autenticado previsto. Los valores provisionales 1 % y 10 % no son defaults aprobados.
6. Construir y probar el servicio transaccional de liquidación/fill applier detrás de una barrera fail-closed. La existencia del código o de las tablas no activa el servicio; sin política aprobada y todas las evidencias, debe seguir rechazando.
7. Habilitar un ciclo PAPER solo tras revisión independiente de política, quotes, reglas/costes, reservas, atomicidad, idempotencia, conciliación y recuperación. Sin conexión privada ni operaciones reales.
8. Mantener SELL deshabilitado hasta implementar bloqueo de inventario y superar pruebas de concurrencia de ventas.
9. Portar el contrato económico al SQLite PAPER de Android con Decimal/TEXT y pruebas Chaquopy reales; no asumir que las migraciones Alembic se ejecutan dentro de Android.

Así se puede preparar y verificar la base contable antes de autorizar cualquier fill, sin exigir que la política esté aprobada para crear el esquema y sin permitir que la mera existencia del esquema autorice operaciones.

## 12. Decisiones aún no autorizadas

- Parámetros cuantitativos y límites de riesgo.
- Fórmula de equity total y valoración de inventario no realizado.
- Aprobación formal de política de riesgo.
- Activación de SELL y reserva de inventario.
- Matching/fill applier y cualquier ciclo automático.
- Cualquier operación real o integración privada de exchange.

**Conclusión:** primero se construye un libro contable auditable; las posiciones son proyecciones, no dinero ni inventario. Ningún fill futuro se considera liquidado si no produce, en la misma transacción, un posting de efectivo y un movimiento del activo base con referencias únicas. Hasta aprobar el riesgo y probar esas invariantes, el sistema permanece en modo diagnóstico/PAPER no ejecutable.


## 13. Precisión de compatibilidad con el esquema existente

Esta sección concreta la propuesta después de inspeccionar los modelos y las migraciones existentes hasta 0027.

### 13.1 No crear una tabla puente por defecto

La opción preferida es mantener el vínculo directo con columnas nullable, porque los modelos actuales ya usan claves compuestas para asegurar que un fill pertenece a un evento y a una orden determinados:

- En paper_fills ya existe UNIQUE(id, order_id), además de UNIQUE(order_id, fill_sequence), y FK (execution_event_id, order_id) hacia el evento.
- En paper_cash_reservation_movements ya existen FK compuestas hacia reserva/orden y fill/orden; también hay un índice único parcial que impide más de un CONSUMED por fill.
- ledger_entries no tiene actualmente fill_id ni order_id; solamente tiene id, portfolio_id y una clave idempotente global.

Por tanto, para la futura migración se prefiere:

1. Añadir a ledger_entries order_id y fill_id, ambos nullable para conservar depósitos/retiros y filas históricas. CHECK: ambos NULL o ambos no NULL. Añadir FK (fill_id, order_id) hacia paper_fills(id, order_id), FK (order_id, portfolio_id) hacia paper_orders(id, portfolio_id), y UNIQUE(fill_id) para los postings de fill.
2. En paper_asset_movements incluir portfolio_id, order_id y fill_id, con FK compuestas equivalentes hacia paper_orders y paper_fills; UNIQUE(fill_id) asegura un solo movimiento base por fill. El signo debe coincidir con movement_type.
3. Crear en paper_orders una clave única compuesta (id, portfolio_id), necesaria para que SQLite y PostgreSQL acepten la FK compuesta desde ambos libros. paper_fills ya tiene la clave única compuesta (id, order_id), creada en 0022. No añadir una clave (id, portfolio_id) a ledger_entries: ningún diseño propuesto la referencia como tabla padre.
4. Mantener el movimiento de activo y el posting ledger ligados al mismo fill. Las claves compuestas y la validación del servicio deben garantizar que orden, cartera, fill y movimiento coinciden.

Con este enfoque, una tabla paper_fill_settlements no es necesaria inicialmente. Solo se reconsiderará si la auditoría de migraciones SQLite/PostgreSQL demuestra que las FKs directas no son compatibles o que se necesita representar estados de liquidación adicionales. No se debe añadir simultáneamente el vínculo directo y una tabla puente redundante.

Las restricciones UNIQUE sobre fill_id admiten múltiples NULL en SQLite y PostgreSQL, por lo que depósitos, retiros y filas históricas pueden conservarse sin una referencia artificial.

### 13.2 Reserva: estructura ya existente, servicio pendiente

La tabla paper_cash_reservation_movements ya admite RESERVED, CONSUMED, RELEASED y LEGACY_CLOSED. CONSUMED exige fill_id y execution_event_id, y existe unicidad parcial por fill. La reserva tiene además una proyección de estado separada.

La inspección del servicio actual confirma que no implementa todavía la liquidación CONSUMED de un fill ni el consumo parcial. Por tanto, la migración del libro de activos no debe recrear otra tabla de movimientos de reserva. El trabajo futuro debe completar el servicio y probar, dentro de la misma transacción del fill, el importe consumido, la secuencia del movimiento y el remanente de la reserva. La liberación total ya existente debe reutilizarse y ampliarse solo donde las pruebas detecten una carencia real.

### 13.3 Migraciones encontradas y límite de esta revisión

La rama contiene migraciones hasta 0027_paper_order_evaluations_append_only.py. La migración 0021 crea eventos y fills inmutables; 0022 crea movimientos de reserva; 0023 crea proyecciones lifecycle; 0024 congela identidad base/quote en reglas de mercado; 0025 añade trade_action a órdenes; 0026 añade límites de precio; 0027 protege evaluaciones de órdenes.

Esta inspección es un diseño de compatibilidad, no una prueba de que una migración nueva ya sea segura. Antes de escribirla se deben revisar los cuerpos completos de 0022–0027 y los triggers/índices reales de ledger y órdenes, ejecutar upgrade/downgrade en SQLite y PostgreSQL y probar bases con datos legacy. No se ha modificado código ni esquema.


## 14. Auditoría detallada de migraciones y servicios (10-12-2026)

Esta sección registra comprobaciones adicionales de los cuerpos completos de las migraciones 0021–0027, los modelos y los servicios que mantienen el efectivo y las reservas. No implementa cambios de esquema ni habilita liquidación.

### 14.1 Compatibilidad real de claves foráneas

- 0021 crea paper_fills con UNIQUE(order_id, fill_sequence), clave primaria id y FK compuesta (execution_event_id, order_id) hacia paper_execution_events.
- 0022 añade UNIQUE(id, order_id) a paper_fills y paper_cash_reservations. Esa clave de paper_fills ya sirve como destino de la futura FK (fill_id, order_id).
- paper_orders tiene id como clave primaria y portfolio_id como FK simple, pero no tiene UNIQUE(id, portfolio_id). La migración futura debe crear esa clave compuesta antes de crear FKs (order_id, portfolio_id).
- ledger_entries tiene id como PK, portfolio_id como FK simple y UNIQUE(idempotency_key). No tiene fill_id ni order_id. No necesita una clave compuesta propia para el diseño directo propuesto.
- La relación de cada posting/movimiento con la cartera se debe probar mediante FK (order_id, portfolio_id) hacia paper_orders; su relación con la ejecución mediante FK (fill_id, order_id) hacia paper_fills. Ambas juntas impiden atribuir a otra cartera un fill que pertenece a una orden diferente.

### 14.2 Contrato del posting de efectivo y servicios existentes

El ledger actual admite INITIAL_DEPOSIT, DEPOSIT y WITHDRAWAL. PortfolioService._validate_ledger_invariants valida explícitamente esos tres tipos y rechaza cualquier otro. Por tanto, añadir un asiento PAPER de compra requiere una ampliación deliberada del contrato del servicio, no basta con insertar una fila:

- Definir un tipo separado, por ejemplo PAPER_BUY_SETTLEMENT, exclusivo del servicio interno de liquidación.
- Para ese tipo, exigir amount negativo, currency USDT, fill_id y order_id no nulos, y que el fill pertenezca a la misma orden/cartera.
- Para INITIAL_DEPOSIT, DEPOSIT y WITHDRAWAL, exigir fill_id y order_id NULL. Sus signos y validaciones actuales deben mantenerse.
- No usar PortfolioService.deposit() ni withdraw() para contabilizar fills. El aplicador futuro debe escribir el asiento mediante su propia unidad transaccional y clave idempotente derivada del fill.
- El saldo de efectivo continuará siendo la suma de todos los asientos del ledger; el posting de compra reduce ese saldo exactamente una vez por fill.

La futura migración debe incluir CHECK para la pareja de referencias y para el tipo/signo/moneda del posting PAPER. La unicidad UNIQUE(fill_id) evita más de un asiento de compra por fill. La lógica Python deberá validar además que el amount coincide exactamente con quote_quantity + fee_amount y que no hay redondeo silencioso.

### 14.3 Invariante pendiente en el servicio de reservas

PortfolioService._active_reserved_cash deriva el remanente de los movimientos append-only y lo compara con paper_cash_reservation_state. Actualmente también exige que la orden y su lifecycle permanezcan en AWAITING_PRICE. Esa condición no admite un ciclo de fills parciales: después del primer fill la proyección correcta sería PARTIALLY_FILLED, aunque la reserva continúe activa por su remanente.

Antes de implementar CONSUMED parcial, el servicio deberá aceptar únicamente los estados de lifecycle compatibles con una reserva aún abierta (OPEN o PARTIALLY_FILLED, según la transición definida), mantener la reserva ACTIVE mientras remaining_amount sea mayor que cero y verificar:
remaining_amount = RESERVED - SUM(CONSUMED) - SUM(RELEASED).
Al agotarse o liberarse el remanente, la reserva pasa a RESOLVED. La columna legacy paper_orders.status solo admite AWAITING_PRICE/CANCELLED; no debe confundirse con la proyección de lifecycle ni convertirse en autoridad de ejecución. La transición de lifecycle y la proyección de reserva deberán actualizarse en la misma transacción del fill/cancelación.

PaperCashReservationService.reserve() seguirá siendo una operación previa a la ejecución: exige una orden pendiente y no se debe reutilizar como aplicador de fills.

### 14.4 Precaución de rollback detectada

La migración 0022 crea movimientos append-only y backfillea RESERVED/LEGACY_CLOSED, pero su downgrade actual elimina la tabla y sus índices sin comprobar si ya existen movimientos runtime. Como el servicio ya puede crear movimientos de reserva y liberación, ese downgrade puede destruir historial que ahora sirve como fuente de verdad del remanente.

No se ejecutó downgrade ni se alteró 0022 en esta revisión. Antes de permitir rollback de esa migración se debe añadir una salvaguarda que distinga filas generadas exclusivamente por el backfill 0022 de movimientos runtime, o exigir exportación/reconciliación explícita. La nueva migración del libro de activos debe abortar su downgrade si encuentra cualquier fill con identidad congelada, posting PAPER o movimiento de activo; nunca debe borrar liquidaciones para volver a una versión anterior.

### 14.5 Pruebas que se deben añadir antes de habilitar el servicio

- Migrar desde 0027 en SQLite y PostgreSQL con carteras, órdenes, reservas, movimientos de reserva y fills legacy presentes.
- Confirmar que todas las filas legacy conservan NULL en los nuevos campos y no generan saldo de inventario ni postings.
- Verificar las dos FKs compuestas y probar deliberadamente referencias cruzadas entre carteras/órdenes/fills.
- Rechazar PAPER_BUY_SETTLEMENT sin fill/order, con importe positivo, moneda distinta de USDT o importe distinto de quote_quantity + fee.
- Rechazar depósitos/retiros con fill_id/order_id.
- Simular fallo entre cada escritura de la transacción y verificar rollback completo.
- Reintentar el mismo fill y comprobar exactamente un posting de efectivo, un movimiento base y un CONSUMED de reserva.
- Probar fill parcial, segundo fill, cancelación y liberación exacta del remanente; conciliar ledger, movimientos, estado de reserva y lifecycle.
- Ejecutar rollback con y sin nuevas liquidaciones: sin datos runtime debe ser explícito y reversible; con cualquier dato económico debe abortar sin borrar registros.

**Resultado de esta auditoría:** el diseño de vínculos directos es viable en principio, pero exige la clave compuesta de paper_orders, la ampliación explícita del validador del ledger y una actualización del cálculo de reservas para lifecycle parcial. Se detectó además el riesgo de pérdida de historial en el downgrade de 0022. No se creó migración, no se cambió el motor y no se habilitó ejecución.


## 15. Salvaguarda de downgrade de la migración 0022 (10-12-2026)

La precaución descrita en la sección 14.4 ya fue corregida en código y probada.

- Commit de implementación: `ac3fa1aadfc7d5d65a83bf07ffc5fbf7209f4298`.
- Commit de prueba: `968015b2bb0be61443b60ddd51d7895ba7e40da3`.
- Archivo: `backend/alembic/versions/0022_paper_reservation_movements.py`.
- Prueba: `backend/tests/test_paper_reservation_movement_migration.py`.

El downgrade cuenta las filas cuya `idempotency_key` no pertenece al prefijo reservado `migration-0022-`. Si encuentra una sola, aborta con `RuntimeError` antes de eliminar la tabla, índices o triggers. La migración 0022 usa ese prefijo para sus filas determinísticas de backfill (`migration-0022-reserved-...` y `migration-0022-closed-...`). Los servicios runtime actuales generan claves distintas, por lo que su historial impide el downgrade.

La prueba comprueba ambos escenarios en SQLite:
1. El downgrade limpio puede retirar la tabla cuando solo existen filas del backfill y conserva las cabeceras históricas de reservas.
2. Después de volver a migrar y añadir un movimiento con clave runtime, el downgrade falla y tanto la tabla como el registro permanecen.

La ejecución CI `48592492364`, asociada al SHA exacto `968015b2bb0be61443b60ddd51d7895ba7e40da3`, terminó en `SUCCESS`. Incluyó la prueba automatizada, validación de migración PostgreSQL, pruebas contra PostgreSQL, validación de Docker Compose, smoke tests de Docker y validación del backup completo.

**Límite de la garantía:** la prueba de downgrade con fila runtime se ejecuta explícitamente en SQLite; PostgreSQL pasó la validación de migración y el conjunto de pruebas CI, pero no se debe describir esta prueba específica de downgrade como ejecutada en ambos motores. La protección evita la pérdida accidental por rollback; no sustituye un procedimiento de backup, exportación y reconciliación.

Con esta corrección, la salvaguarda de downgrade de 0022 queda cerrada. **Este párrafo refleja el estado histórico al cierre de la sección 15, antes de implementar 0028.** La situación posterior se audita en la sección 17.


## 16. Especificación previa de la migración pasiva

Esta sección recoge la especificación que sirvió de base para 0028, antes de su implementación. Las diferencias entre el diseño y el código efectivamente incorporado, así como las pruebas que siguen pendientes, se registran en la sección 17.

### 16.1 Nombre y alcance

- Revisión implementada: `0028_paper_asset_ledger_foundation`, después de `0027_eval_append_only`.
- Prepara identidad y relaciones contables. No crea fills, postings, movimientos de inventario, consumo de reservas ni transiciones de lifecycle desde servicios de aplicación.
- No modifica órdenes ni fills históricos. Todas las columnas nuevas de identidad en fills y vínculos económicos en ledger serán nullable para conservar filas existentes.

### 16.2 Identidad congelada en el fill

Añadir a `paper_fills`, inicialmente nullable:

- `symbol`, `side`, `trade_action`;
- `base_asset`, `quote_asset`;
- `trading_rule_id`, `trading_rule_version`.

La combinación debe estar completa o totalmente NULL. NULL identifica un fill legacy no liquidable automáticamente. No se permite backfill por símbolo, posición, orden ni cotización actual.

Para los nuevos fills, la barrera de base de datos debe exigir identidad completa, `side='LONG'`, `trade_action='BUY'`, `quote_asset='USDT'` y `fee_currency='USDT'`. SELL seguirá sin poder contabilizarse en esta primera fase. La aplicación futura tendrá que comprobar además que el snapshot de regla estaba APPROVED y validado en el momento de la evaluación; la FK no sustituye esa comprobación temporal.

Para que las FKs compuestas prueben identidad, añadir claves únicas de soporte:

- `paper_orders(id, symbol, side, trade_action)`;
- `paper_trading_rules(id, version, symbol, quote_currency, base_asset)`;
- en `paper_fills`, `(id, order_id, quote_asset)` y `(id, order_id, base_asset)`. Ya existe `(id, order_id)` desde 0022.

Las nuevas FKs deben ligar el fill a la orden por `(order_id, symbol, side, trade_action)` y a la regla por `(trading_rule_id, trading_rule_version, symbol, quote_asset, base_asset)`. Así no basta con que el ID de regla exista: sus versión, símbolo y activos también deben coincidir. Las filas legacy quedan con todos esos campos NULL y no se fuerzan a cumplir la nueva identidad.

### 16.3 Libro de efectivo: vínculo directo desde ledger_entries

Añadir a `ledger_entries`:

- `order_id` nullable;
- `fill_id` nullable.

Restricciones:

1. Ambos campos deben ser NULL para INITIAL_DEPOSIT, DEPOSIT y WITHDRAWAL; ambos deben ser no NULL para un asiento de liquidación PAPER.
2. FK `(fill_id, order_id, currency)` hacia `paper_fills(id, order_id, quote_asset)`, para que la moneda del asiento coincida con el activo cotizado congelado en el fill.
3. FK `(order_id, portfolio_id)` hacia `paper_orders(id, portfolio_id)`. Esta es la razón para crear la clave única compuesta de órdenes.
4. Unicidad de `fill_id` (múltiples NULL permitidos) y de `idempotency_key` existente.
5. Tipo inicial `PAPER_BUY_SETTLEMENT`: importe negativo y moneda USDT. El tipo futuro `PAPER_SELL_SETTLEMENT` tendrá importe positivo, pero no se insertará ni habilitará en esta fase.

El nombre `PAPER_BUY_SETTLEMENT` se adopta para mantener coherencia con `docs/ARQUITECTURA_CONTABLE_PAPER.md`; no se usarán DEPOSIT/WITHDRAWAL para simular una compra.

Los nuevos asientos de liquidación deben quedar protegidos contra UPDATE/DELETE sin cambiar inadvertidamente la política histórica de los asientos de depósitos y retiros. La validación Python futura deberá comprobar que el importe sea exactamente `-(quote_quantity + fee_amount)`, con Decimal y sin redondeo silencioso. La restricción relacional no reemplaza esa comprobación aritmética.

### 16.4 Libro de activo base

Crear `paper_asset_movements` append-only con:

- `id`, `portfolio_id`, `order_id`, `fill_id`;
- `asset`, `amount NUMERIC(24,8)`, `movement_type`;
- `idempotency_key`, `created_at`.

Restricciones:

- `FILL_BUY` exige importe positivo; `FILL_SELL` exigiría importe negativo, pero SELL no se habilita.
- FK `(fill_id, order_id, asset)` hacia `paper_fills(id, order_id, base_asset)`.
- FK `(order_id, portfolio_id)` hacia `paper_orders(id, portfolio_id)`.
- UNIQUE(fill_id), UNIQUE(idempotency_key), importe distinto de cero y asset normalizado/no vacío.
- Triggers de inmutabilidad UPDATE/DELETE en SQLite y PostgreSQL.

Con ello, el motor de base de datos puede impedir que un movimiento use otra cartera, orden o activo base. La validación del servicio seguirá verificando que el signo y cantidad coincidan con el fill.

### 16.5 Reservas y lifecycle: reutilizar, no duplicar

No se crea una segunda tabla de reservas. Se reutilizan `paper_cash_reservation_movements` y `paper_cash_reservation_state`:

- Cada fill BUY genera como máximo un CONSUMED, por el efectivo real `quote_quantity + fee_amount`.
- La reserva permanece ACTIVE mientras el remanente sea positivo.
- El lifecycle lateral puede pasar a OPEN/PARTIALLY_FILLED; la columna legacy `paper_orders.status` permanece en AWAITING_PRICE mientras la orden siga abierta, porque su CHECK actual solo admite AWAITING_PRICE/CANCELLED.
- `PortfolioService._active_reserved_cash` deberá dejar de exigir lifecycle exclusivamente AWAITING_PRICE y aceptar los estados abiertos definidos, sin dejar de comprobar que la columna legacy de la orden es AWAITING_PRICE.
- Remanente esperado: importe RESERVED menos la suma de CONSUMED y RELEASED. La proyección debe coincidir exactamente; una divergencia bloquea efectivo disponible.
- Al completar o cancelar, liberar solo el remanente. No permitir consumo superior a la reserva.

Esta ampliación pertenece al servicio transaccional futuro, no a la migración pasiva.

### 16.6 Compatibilidad del contrato de cartera

El validador actual `PortfolioService._validate_ledger_invariants` solo reconoce INITIAL_DEPOSIT, DEPOSIT y WITHDRAWAL, y el esquema de respuesta HTTP también expone esos tres tipos. Antes de que exista un servicio que escriba liquidaciones, habrá que ampliar de forma coordinada:

- modelo/constraints de ledger;
- contrato de respuesta portable y esquema HTTP;
- validación de tipo, moneda, signo y referencias;
- saldo acumulado y conciliación;
- pruebas SQLite/PostgreSQL.

No se debe desplegar un writer PAPER mientras el lector/conciliador de cartera siga rechazando sus asientos. La migración pasiva por sí sola no introduce nuevas filas en ledger.

### 16.7 Downgrade y protección de datos

El downgrade de 0028 debe comprobar, antes de borrar nada:

- que no existe ninguna fila en `paper_asset_movements`;
- que no hay `ledger_entries` con `fill_id` u `order_id` no nulos;
- que ningún fill contiene alguno de los nuevos campos de identidad no nulo.

Si cualquiera de esas condiciones se cumple, abortar antes de eliminar tablas, columnas, índices o triggers. Solo permitir rollback cuando el esquema nuevo no haya recibido identidad de fill ni datos económicos runtime. No borrar fills, asientos o movimientos para hacer posible el downgrade.

SQLite puede requerir reconstrucción controlada mediante `batch_alter_table` para incorporar/eliminar FKs y CHECKs en `ledger_entries`; PostgreSQL seguirá la ruta nativa. Ambas rutas deben producir el mismo contrato lógico.

### 16.8 Matriz objetivo de pruebas de la migración

- Upgrade desde 0027 en SQLite y PostgreSQL, tanto vacío como con órdenes, reservas, movimientos de reserva, fills legacy y ledger existente.
- Verificar que todas las filas legacy conservan exactamente sus valores y que las nuevas columnas quedan NULL.
- Aceptar una identidad BUY completa y rechazar identidad incompleta, SELL, SHORT, quote distinto de USDT, fee distinta de USDT o regla/orden con símbolo, versión o activos cruzados.
- Rechazar FKs cruzadas de cartera, orden, fill, moneda cotizada y activo base.
- Comprobar UNIQUE(fill_id) en ambos libros y múltiples NULL históricos.
- Comprobar append-only del libro de activos y de los asientos PAPER.
- Downgrade limpio permitido sin datos nuevos; downgrade abortado sin pérdida cuando exista identidad congelada, posting o movimiento de activo.
- Ejecutar las mismas pruebas de integridad en SQLite y PostgreSQL; no extrapolar el resultado de un motor al otro.

**Criterio de salida:** solo después de superar esta matriz se considera preparada la estructura pasiva. Seguirán pendientes la conciliación read-only, definición de equity, política de riesgo versionada/aprobada y revisión separada del futuro fill applier. La migración no autoriza fills ni activa PAPER.


## 17. Auditoría de la migración 0028 implementada (10-12-2026)

La revisión de la rama `feature/platform-neutral-domain-contracts` confirma que la fundación pasiva descrita arriba **sí está implementada**. La documentación anterior no reflejaba todavía ese avance; esta sección separa lo que ya existe de lo que continúa pendiente.

### 17.1 Implementación confirmada

- Migración: `backend/alembic/versions/0028_paper_asset_ledger_foundation.py`, revisión `0028_asset_ledger_foundation`, dependiente de `0027_eval_append_only`.
- Modelos: `PaperFillModel` incluye la identidad congelada; `LedgerEntryModel` incluye `order_id` y `fill_id`; existe `PaperAssetMovementModel`.
- La tabla `paper_asset_movements` es append-only, tiene unicidad por fill y clave idempotente, exige importe positivo y tipo `FILL_BUY`, y relaciona movimiento, fill, orden, cartera y activo base.
- La migración conserva NULL en las nuevas columnas de fills legacy. No infiere activos ni crea movimientos contables retroactivos.
- Los nuevos fills quedan limitados en esta primera fase a BUY/LONG Spot, quote USDT y fee USDT; la identidad debe coincidir con la orden, una regla aprobada/validada y un evento de ejecución de esa misma orden.
- El ledger admite estructuralmente `PAPER_BUY_SETTLEMENT` con referencias a fill/orden, importe negativo y USDT. Los asientos PAPER quedan protegidos contra UPDATE/DELETE.
- El downgrade de 0028 comprueba primero movimientos de activo, asientos vinculados e identidades nuevas de fill; si encuentra datos runtime, aborta antes de borrar objetos.

### 17.2 Diferencias entre motores

- PostgreSQL utiliza claves foráneas compuestas y CHECK constraints para relacionar fill, orden, regla, cartera y moneda, además de triggers de validación e inmutabilidad.
- SQLite utiliza triggers para proteger la identidad de fills y los vínculos del ledger alterado; la tabla nueva de movimientos sí declara sus claves foráneas compuestas.
- Por tanto, no se debe describir la implementación SQLite como si tuviera exactamente las mismas FKs declarativas que PostgreSQL. El contrato se protege mediante mecanismos distintos y debe probarse en ambos motores.

### 17.3 Evidencia de CI

La ejecución `48601092565`, asociada al commit `5bfd395d940ca79ef0ad18eead5dddc442349a84`, terminó en `SUCCESS`. Completó validación de migración SQLite, validación de migración PostgreSQL, pruebas contra PostgreSQL, Docker runtime smoke tests y validación del bundle de backup.

La prueba `backend/tests/test_paper_asset_ledger_migration.py` cubre en SQLite conservación de fills legacy, rechazo de un fill nuevo sin identidad, inserción de un asiento y movimiento válidos, downgrade limpio y bloqueo del downgrade cuando ya existen datos económicos.

La suite PostgreSQL comprueba la inserción de un fill con identidad y regla/evento coincidentes, rechaza un evento perteneciente a otra orden y protege la inmutabilidad de fills/eventos. Además, el test ampliado en `backend/tests/test_paper_order_evaluation_postgres.py`, commit `a813b2860a29ec6cdfb82774e3fef93625caf021`, comprueba asientos PAPER y movimientos de activo válidos e inválidos, referencias de activo/cantidad, y rechazo de UPDATE/DELETE. CI del SHA exacto: [48603478314](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48603478314), **SUCCESS**.

**Límite de cobertura:** estas pruebas validan los guards de settlement en PostgreSQL, pero no prueban una conciliación económica end-to-end: no existe aún un writer transaccional ni un lector que compare cada fill con sus dos registros económicos y con el consumo de su reserva. Tampoco prueban todavía escenarios de múltiples fills parciales y recuperación de una transacción interrumpida.

### 17.4 Lo que sigue sin estar implementado

- No existe un servicio de aplicación que convierta un fill en posting de ledger y movimiento de activo dentro de una transacción.
- `PortfolioService._validate_ledger_invariants` todavía reconoce solo INITIAL_DEPOSIT, DEPOSIT y WITHDRAWAL; no concilia aún `PAPER_BUY_SETTLEMENT`.
- El servicio de reservas no consume `CONSUMED` desde fills ni admite el ciclo parcial OPEN/PARTIALLY_FILLED; la validación actual sigue exigiendo lifecycle AWAITING_PRICE.
- No hay snapshots read-only completos que concilien ledger, movimientos de activo, fills y reservas.
- No existe definición validada de equity Spot total ni política de riesgo persistente versionada y aprobada.
- No hay fill applier, matching ni ciclo PAPER operativo. SELL, SHORT, operaciones privadas y operaciones reales siguen deshabilitados.

### 17.5 Próximo orden de trabajo

1. Mantener la cobertura de guards SQLite/PostgreSQL ya añadida y corregir solo diferencias demostradas por pruebas.
2. Especificar y probar el lector/conciliador read-only de fills, efectivo, inventario y reservas; cada discrepancia debe bloquear y quedar explicada.
3. Ampliar el lector de cartera para reconocer PAPER_BUY_SETTLEMENT solo cuando esté completamente vinculado y validado; no añadir todavía un writer.
4. Resolver el lifecycle y consumo parcial de reservas como contrato separado, sin alterar la contabilidad histórica.
5. Definir y validar equity con cotizaciones frescas y costes sin doble conteo. Después, y por separado, abordar la política de riesgo versionada y su aprobación.

**Conclusión:** la migración 0028 ya proporciona la estructura pasiva inicial para identidad de fills, ledger quote e inventario base. No equivale a una contabilidad PAPER operativa ni autoriza ejecución. El siguiente paso es cerrar la cobertura PostgreSQL de sus protecciones y construir lectores de conciliación antes de cualquier servicio que contabilice fills.


## 18. Auditoría del contrato de conciliación read-only — 2026-12-10

### 18.1 Hallazgos confirmados en el código actual

- `PortfolioService.reconcile()` no concilia fills ni `paper_asset_movements`. Solo revisa el ledger legacy y reservas activas; cualquier tipo distinto de INITIAL_DEPOSIT, DEPOSIT o WITHDRAWAL genera `INVALID_ENTRY`. Por ello, un `PAPER_BUY_SETTLEMENT` válido se marcaría actualmente como inválido.
- `PortfolioService._validate_ledger_invariants()` y `_active_reserved_cash()` también mantienen la interpretación anterior al settlement. No deben modificarse para aceptar el nuevo tipo hasta que validen la correspondencia exacta fill↔ledger↔asset movement↔reservation.
- `_active_reserved_cash()` deriva el remanente desde RESERVED menos CONSUMED y RELEASED, y compara la proyección; sin embargo, exige `paper_orders.status=AWAITING_PRICE`, lifecycle `AWAITING_PRICE` y reserva/proyección ACTIVE con remanente estrictamente positivo. Por tanto, no soporta actualmente órdenes OPEN/PARTIALLY_FILLED ni una reserva parcialmente consumida. No se debe cambiar ese filtro aisladamente.
- Los movimientos de reserva tienen secuencia, idempotencia y referencias opcionales a fill/evento. Las FKs prueban que las referencias pertenecen a la misma orden, pero el lector debe comprobar también que el importe CONSUMED equivale al efectivo liquidado del fill, que cada fill se consume como máximo una vez y que la suma no supera RESERVED.
- `paper_asset_movements` admite actualmente solo `FILL_BUY` positivo y tiene UNIQUE(fill_id). Esto es coherente con el alcance BUY/LONG inicial, pero el lector debe exigir que el importe sea exactamente `fill.quantity`, no limitarse a comprobar que sea positivo.
- `ledger_entries` impone forma estructural para `PAPER_BUY_SETTLEMENT`, importe negativo y USDT; la FK compuesta relaciona fill, orden y quote asset. El lector aún debe comprobar la igualdad exacta `amount = -(fill.quote_quantity + fill.fee_amount)`, fee_currency=quote_asset=USDT y cartera correcta. Las FKs por sí solas no prueban esa aritmética.
- Los fills legacy con identidad NULL deben quedar clasificados como LEGACY/UNRESOLVED y excluidos del inventario calculable. No se debe inferir base_asset, quote_asset ni movimientos históricos a partir del símbolo.
- `PaperPositionModel` no es evidencia contable de inventario y queda fuera de los saldos derivados del libro de activos.
- `reconcile()` usa actualmente `SELECT ... FOR UPDATE` para leer la cartera. Aunque no escribe filas, ese lock puede bloquear escritores y no es apropiado como base de un lector de auditoría sin efectos de bloqueo. El futuro conciliador debe leer un snapshot consistente sin mutar ni bloquear filas de negocio.

### 18.2 Contrato mínimo del conciliador futuro

El lector debe producir un informe por cartera y por fill, sin insertar, actualizar, borrar, reparar ni liberar fondos:

1. **Ledger de efectivo:** validar cada asiento legacy según su tipo/signo; para PAPER, exigir exactamente un posting por fill BUY, referencias fill/order/portfolio coincidentes, moneda quote USDT, fee USDT e importe exacto `-(quote_quantity + fee_amount)`. Rechazar posting PAPER huérfano, duplicado o con otro signo.
2. **Libro de activo base:** para cada fill BUY identificado, exigir exactamente un `FILL_BUY` con misma cartera/orden/fill/base_asset y `amount = fill.quantity`. Rechazar movimiento huérfano, duplicado o de cantidad/activo distinto. No computar fills legacy sin identidad.
3. **Reserva:** reconstruir cada reserva desde su RESERVED inicial y movimientos posteriores en secuencia; comprobar moneda, orden, referencias de fill/evento, idempotencia, consumo exacto y remanente. Verificar que la proyección `paper_cash_reservation_state` coincide con la suma del libro append-only. Una discrepancia conserva el importe reservado de forma conservadora y bloquea disponibilidad.
4. **Integridad cruzada:** exigir relación uno-a-uno entre cada fill BUY contabilizado, su posting de efectivo y su movimiento de activo; verificar que el consumo de reserva corresponde al mismo fill. Detectar también filas económicas sin fill y fills sin pareja económica.
5. **Legacy y estados no soportados:** reportar por separado fills sin identidad, reservas legacy y lifecycle no reconocido. Nunca completar ni corregir esos registros automáticamente.
6. **Resultado:** emitir CONSISTENT solo si todas las comprobaciones aplicables pasan; cualquier discrepancia produce INCONSISTENT/BLOCKED con códigos deterministas y evidencia identificable. No producir equity si existe inventario no conciliado.

### 18.3 Snapshot y concurrencia

- La conciliación debe observar un snapshot transaccional coherente entre tablas. PostgreSQL necesita una transacción con aislamiento snapshot/repeatable-read apropiado; SQLite debe mantener una única transacción de lectura durante todo el informe.
- No usar `FOR UPDATE` como sustituto de consistencia del snapshot. El lector no debe bloquear órdenes, cartera, fills, reservas ni ledger.
- Registrar en el informe el instante de captura, cartera, versión del contrato de conciliación y conteos/identificadores revisados. No escribir esos datos en tablas económicas en esta fase.
- Ante cambios concurrentes que impidan obtener un snapshot coherente o ante error de lectura, no devolver CONSISTENT; devolver fallo cerrado y permitir reintento.

### 18.4 Límites y secuencia

- Esta fase es solo lectura: no crea fills, postings, movimientos, consumos ni liberaciones; no actualiza proyecciones ni cambia lifecycle.
- No calcula todavía equity Spot total ni PnL. Primero debe quedar demostrada la conciliación de efectivo, inventario y reservas; la valoración requerirá después cotizaciones frescas y bid para valorar liquidación, reglas de activo explícitas y costes sin doble conteo.
- No reutilizar `PaperPositionService` como fuente de inventario.
- No habilitar SELL, SHORT, matching, fill applier, ejecución PAPER autónoma, credenciales privadas ni operaciones reales.

**Decisión:** implementar primero un servicio/consulta de conciliación read-only aislado, con pruebas SQLite y PostgreSQL para relaciones válidas, huérfanos, duplicados, importes incorrectos, fills legacy, reservas parciales/no soportadas y lecturas concurrentes. Solo después ampliar los lectores existentes. No modificar ahora el writer de cartera ni el servicio de reservas.


### 18.5 Verificación de documentación

- La actualización de las secciones 18 y del orden de trabajo se validó en CI del commit `9bf93ac97944f1ba3be2ee25df4880a6d512b2dd`: ejecución [48605106811](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48605106811), **SUCCESS**. Pasaron migraciones SQLite/PostgreSQL, Docker runtime smoke, suite PostgreSQL y backup bundle.
- Esta ejecución valida el estado del repositorio y sus pruebas existentes; no equivale a pruebas del nuevo conciliador, que aún no está implementado.


## 19. Primera implementación del lector read-only — 2026-12-10

- Se añadieron backend/app/schemas/paper_reconciliation.py y backend/app/services/paper_reconciliation_service.py.
- El servicio es independiente de PortfolioService.reconcile(); no modifica el reconciliador tradicional ni el writer de cartera/reservas.
- El informe es inmutable e incluye estado CONSISTENT/INCONSISTENT, cartera, instante de captura, versión de contrato, conteos y hallazgos con códigos/referencias.
- La lectura usa una única conexión/transacción: PostgreSQL con aislamiento REPEATABLE READ y SQLite con BEGIN explícito. No utiliza SELECT FOR UPDATE ni contiene operaciones INSERT/UPDATE/DELETE.
- Primera cobertura: asiento inicial y saldo negativo; identidad de fill legacy/incompleta/no soportada; relación fill↔orden↔evento; liquidación exacta nominal+fee USDT; movimiento de activo base exacto; huérfanos y cardinalidad; reconstrucción secuencial de reservas; referencia de consumo/liberación; lifecycle y proyección de reserva.
- Pruebas añadidas a backend/tests/test_portfolio_api.py: libro económico vacío, ausencia de escrituras/locks, reserva activa consistente y proyección de reserva divergente.
- Límite deliberado: todavía no se ha probado un fill completo con posting, movimiento base y consumo real de reserva; tampoco concurrencia bajo carga. No exponer endpoint ni usar el informe para autorizar ejecución hasta ampliar esas pruebas.
- Los commits de implementación y pruebas están en la rama del PR #3. CI de este nuevo código está pendiente de confirmación; no declarar esta fase superada hasta revisar los resultados del SHA exacto.
- No se ha implementado equity/PnL, fill applier, matching, SELL/SHORT ni ejecución PAPER autónoma.



## 20. Auditoría del ciclo de vida de reservas y cancelación — 2026-12-10

### 20.1 Código inspeccionado

- `backend/app/services/paper_order_service.py`
- `backend/app/services/paper_cash_reservation_service.py`
- `backend/app/services/portfolio_service.py`
- `backend/tests/test_paper_order_service.py`
- `backend/tests/test_paper_cash_reservation_service.py`

### 20.2 Comportamiento confirmado

1. **Creación:** `PaperOrderService.create()` crea intención, lifecycle y evento CREATED con estado `AWAITING_PRICE`. No crea reserva ni evalúa/autoriza riesgo.
2. **Reserva:** `PaperCashReservationService.reserve()` solo admite orden legacy `AWAITING_PRICE` y proyección lifecycle `AWAITING_PRICE`. La creación de reserva, movimiento RESERVED de secuencia 1 y proyección ACTIVE se hace en una única transacción. La reserva declara expresamente que no autoriza ejecución.
3. **Cancelación actual:** `PaperOrderService.cancel()` solo admite orden y lifecycle `AWAITING_PRICE`. Si existe reserva, exige reserva ACTIVE, proyección ACTIVE cuyo remanente sea exactamente el importe original y un único movimiento RESERVED por el importe completo. Después registra evento de ejecución CANCELLED, movimiento RELEASED íntegro, resuelve proyección y actualiza orden/lifecycle en la misma transacción.
4. **Idempotencia y rollback:** las pruebas cubren repetición de cancelación, clave reutilizada para otra orden, dos cancelaciones concurrentes, fallo inyectado tras insertar el evento y cancelación durante consulta PERCENT_PRICE. La transacción evita dejar una cancelación o reserva a medias.
5. **Saldo disponible:** `PortfolioService._active_reserved_cash()` reconstruye el remanente como RESERVED menos CONSUMED y RELEASED y compara el resultado con la proyección; sin embargo, actualmente exige orden y lifecycle `AWAITING_PRICE`, reserva ACTIVE y remanente positivo. Un estado parcial no puede pasar por esta ruta.
6. **Conciliador nuevo:** el lector read-only ya inspecciona estados OPEN/PARTIALLY_FILLED y referencias de consumo en sus fixtures/contrato, pero esto no convierte los servicios de reserva, cartera o cancelación en escritores compatibles con fills parciales.

### 20.3 Brechas confirmadas

- No existe todavía un servicio de consumo parcial de reserva conectado a un fill contabilizado.
- La cancelación actual no admite órdenes parcialmente ejecutadas: no calcula ni libera el remanente tras uno o más consumos; rechaza cualquier reserva cuyo historial ya no sea exactamente RESERVED inicial.
- La cartera tampoco puede calcular efectivo reservado para órdenes OPEN/PARTIALLY_FILLED; su filtro estricto bloquea esos estados, en vez de calcular un saldo potencialmente incorrecto.
- En el código de servicio inspeccionado no se encontró un flujo de expiración que registre evento EXPIRED, libere el remanente y resuelva lifecycle/proyección de forma atómica. No debe simularse la expiración cambiando solo el estado de la orden.
- Las pruebas actuales validan correctamente cancelación íntegra sin fills, concurrencia e idempotencia. No prueban cancelación parcial, consumo parcial por fill ni expiración; no hay un writer de fills que pueda probar esos recorridos de extremo a extremo.

### 20.4 Decisión técnica

**No modificar ahora** el filtro de `_active_reserved_cash()`, la cancelación ni los estados para aceptar OPEN/PARTIALLY_FILLED. Hacerlo de forma aislada podría liberar efectivo ya comprometido, contar dos veces el efectivo o dejar una reserva y su proyección divergentes.

Antes de implementar el ciclo parcial, cerrar un contrato único que defina:

1. Transiciones válidas de orden y lifecycle, con versiones monotónicas y eventos de ejecución idempotentes.
2. Para cada fill: consumo exacto de reserva por el coste liquidado (nominal + fee USDT), secuencia única, referencia al fill/evento y límite acumulado que nunca exceda RESERVED.
3. Remanente = RESERVED − CONSUMED − RELEASED; proyección ACTIVE solo si el remanente es positivo. Cierre RESOLVED únicamente cuando el remanente sea cero.
4. Cancelación de orden parcialmente ejecutada: conservar fills contabilizados, liberar exclusivamente el remanente, y cambiar orden/lifecycle/reserva en una transacción atómica.
5. Expiración: mismo patrón atómico de liberación del remanente, con política explícita de vencimiento, evento EXPIRED idempotente y protección frente a carrera con fill/cancelación.
6. Locks y orden de adquisición coherentes entre cartera, orden, reserva, proyección y movimientos; revalidar estado después de obtener locks.
7. Pruebas SQLite y PostgreSQL para fill parcial, varios fills, consumo duplicado, consumo superior, cancelación parcial, expiración, carreras fill-vs-cancel/expire, reintentos y rollback inyectado.

### 20.5 Secuencia autorizada

- Mantener la lectura de conciliación como única capacidad que reconoce evidencia de fills parciales.
- Diseñar y revisar el contrato de lifecycle/reservas sin habilitar escrituras económicas.
- Implementar después, en una fase separada y bajo pruebas SQLite/PostgreSQL, los servicios atómicos de consumo y resolución parcial.
- Solo integrar esos servicios con el fill applier tras completar la política de riesgo versionada y su aprobación, la contabilidad de inventario y los controles fail-closed.
- No habilitar SELL/SHORT, matching autónomo, ejecución real ni claves privadas.

**Conclusión:** el comportamiento actual es coherente para órdenes pendientes sin fills y cancelación íntegra. La incompatibilidad con estados parciales es una limitación real, pero no un defecto que deba corregirse con un cambio aislado mientras no exista un flujo de fills. La decisión correcta es conservar el bloqueo y cerrar el contrato antes de ampliar el ciclo.




## 21. Contrato propuesto de lifecycle y reservas parciales — 2026-12-10

**Estado: diseño técnico; no implementado ni autorizado para contabilizar fills.** Este contrato cierra las reglas para que una fase posterior pueda implementar consumo, cancelación parcial y expiración sin alterar silenciosamente el libro económico.

### 21.1 Fuentes de verdad y proyecciones

- `paper_cash_reservation_movements` es el libro append-only de reservas. La proyección `paper_cash_reservation_state` se reconstruye desde esos movimientos y nunca es la fuente económica primaria.
- `paper_execution_events` conserva el historial append-only de transiciones. `paper_order_lifecycle` es su proyección mutable con versión monotónica.
- `paper_order_lifecycle.status` es la única fuente de verdad del estado de negocio. `paper_orders.status` es un campo legacy con CHECK limitado a `AWAITING_PRICE/CANCELLED`; no es espejo obligatorio para los siete estados y no debe ampliarse ni recibir estados no admitidos. Los lectores de negocio consultan lifecycle. Los flujos actuales pueden conservar escrituras legacy compatibles (por ejemplo, `CANCELLED`), sin exigir igualdad global entre ambas columnas.
- La reserva inicial es inmutable: `RESERVED` exactamente una vez, secuencia 1, por el total reservado y en la moneda quote USDT. No crear una segunda reserva para la misma orden.
- **Alcance de fills actual:** la migración 0028 y sus triggers solo admiten fills de órdenes `LIMIT`, BUY + LONG Spot, quote USDT y fee USDT. MARKET no puede generar fills en esta primera fase; ampliar ese alcance exigiría una revisión independiente de reglas, evidencia de precio y pruebas.
- Toda cantidad monetaria se maneja como Decimal canónico con escala máxima 8; nunca float ni redondeo silencioso. Importes de movimiento estrictamente positivos.

### 21.2 Máquina de estados

Estados no terminales: `AWAITING_PRICE`, `OPEN`, `PARTIALLY_FILLED`.

Estados terminales: `FILLED`, `CANCELLED`, `EXPIRED`, `REJECTED`.

Transiciones permitidas:

| Estado actual | Evento | Estado siguiente |
|---|---|---|
| AWAITING_PRICE | ORDER_OPENED | OPEN |
| AWAITING_PRICE | VALIDATION_REJECTED | REJECTED |
| OPEN | PARTIALLY_FILLED | PARTIALLY_FILLED |
| OPEN | FILLED | FILLED |
| PARTIALLY_FILLED | PARTIALLY_FILLED | PARTIALLY_FILLED |
| PARTIALLY_FILLED | FILLED | FILLED |
| OPEN | CANCELLED | CANCELLED |
| PARTIALLY_FILLED | CANCELLED | CANCELLED |
| AWAITING_PRICE | CANCELLED | CANCELLED |
| OPEN | EXPIRED | EXPIRED |
| PARTIALLY_FILLED | EXPIRED | EXPIRED |
| AWAITING_PRICE | EXPIRED | EXPIRED |

No se permiten transiciones desde un estado terminal, salvo repetición idempotente del mismo comando que devuelve el resultado previo sin añadir movimientos. Una clave idempotente ya usada con otra orden, otro evento o payload distinto es conflicto y bloquea la operación. Las transiciones requieren comparar estado y versión esperados; cada transición aceptada incrementa lifecycle.version exactamente en uno.

El primer fill puede llevar OPEN directamente a PARTIALLY_FILLED o FILLED. El estado terminal FILLED solo se acepta cuando la suma de cantidades de fills contabilizados alcanza exactamente la cantidad de la orden, conforme a la precisión y reglas congeladas. No inferir FILLED por agotamiento de la reserva.

### 21.3 Contrato de movimientos y cálculo de remanente

Para cada reserva:

- `reserved_total` = importe del único movimiento RESERVED.
- `consumed_total` = suma de movimientos CONSUMED.
- `released_total` = suma de movimientos RELEASED.
- `remaining` = `reserved_total - consumed_total - released_total`.

Invariantes obligatorios: `reserved_total > 0`; `consumed_total >= 0`; `released_total >= 0`; `remaining >= 0`; y nunca se admite un consumo/liberación que haga el remanente negativo. No se corrigen discrepancias automáticamente: se bloquea la disponibilidad y se informa INCONSISTENT.

**Consumo por fill BUY:** exactamente un movimiento CONSUMED por fill, con `fill_id`, `execution_event_id` de la misma orden, moneda USDT e importe `fill.quote_quantity + fill.fee_amount`. La primera fase solo admite fee USDT. El importe consumido es el coste liquidado real, no el slippage allowance ni el nominal estimado. El fill, el movimiento CONSUMED, posting negativo del ledger, movimiento positivo de activo base, evento y proyecciones deberán confirmarse en una única transacción del futuro fill applier. Cualquier fallo revierte todo.

La reserva incluye nominal estimado, fee allowance y slippage allowance. Si el coste real de un fill supera el remanente disponible, el fill se rechaza/bloquea; no se permite sobregiro ni reserva adicional automática. La diferencia no consumida permanece reservada hasta que un evento terminal la libere.

**Liberación:** solo un evento terminal puede liberar el remanente positivo. Insertar un único movimiento RELEASED por exactamente el remanente, con referencia al evento CANCELLED/EXPIRED (o FILLED cuando se libere allowance no utilizado al completar la orden), sin fill_id. No crear movimiento RELEASED de importe cero. La liberación y cambio de estado/proyección son atómicos.

### 21.4 Estados de reserva y proyección

- Si `remaining > 0` y la orden sigue no terminal: reserva.status = ACTIVE; state.status = ACTIVE; state.remaining_amount = remaining.
- Si la orden se vuelve terminal y `remaining > 0`: insertar RELEASED por el remanente y dejar remaining = 0; reserva.status = RELEASED; state.status = RESOLVED; state.remaining_amount = 0; resolved_at no nulo.
- Si `remaining = 0` por consumo total sin liberación: reserva.status = CONSUMED; state.status = RESOLVED; state.remaining_amount = 0; resolved_at no nulo.
- Si una orden termina FILLED y queda allowance: liberar ese remanente en la misma transacción del último fill; el estado final de la reserva será RELEASED. Si el consumo agotó exactamente la reserva, será CONSUMED.
- Una orden CANCELLED o EXPIRED con fills previos conserva todos sus fills/settlements; solo libera el efectivo restante. Nunca revierte ni borra un fill ya contabilizado.
- La proyección se actualiza con version = version anterior + 1 por cada operación que cambie el remanente o resuelva la reserva. Si movimientos y proyección no coinciden al iniciar la operación, bloquear sin reparar.

### 21.5 Cancelación y expiración

**Cancelación parcial:** después de adquirir locks y revalidar lifecycle, reconstruir movimientos; exigir que la proyección coincida; liberar exclusivamente remaining; registrar evento CANCELLED y movimiento RELEASED vinculados; actualizar orden/lifecycle y reserva/proyección en la misma transacción. Los fills previos permanecen inmutables. Si remaining ya es cero, no insertar RELEASED; resolver como CONSUMED si los movimientos lo justifican.

**Expiración:** aplicar el mismo algoritmo de resolución que cancelación, con evento EXPIRED y una regla explícita de vencimiento versionada (instante límite, zona/UTC, comportamiento ante reloj futuro o discrepante). El proceso debe ser idempotente y no puede expirar una orden basándose solo en un temporizador local sin revalidar el estado persistido. La política temporal exacta queda pendiente de especificación antes del servicio de expiración.

**Carreras:** fill vs cancelación, fill vs expiración y cancelación vs expiración se serializan sobre la misma orden/reserva. Solo gana la primera transacción que confirme una transición válida; la segunda relee el estado terminal y devuelve resultado idempotente o conflicto, sin añadir movimientos. Un fill que no obtuvo el lock antes del cierre terminal no puede contabilizarse después.

### 21.6 Orden de locks y atomicidad

Orden canónico para todo writer que toque una orden/reserva: cartera → orden → lifecycle → reserva → proyección de reserva → movimientos de reserva, siempre en ese orden. El futuro fill applier debe mantener este prefijo y añadir locks de otras entidades en un orden global documentado, sin invertir el orden en otros servicios. Después de adquirir locks se vuelven a leer/revalidar estado, versión, secuencia e idempotencia. PostgreSQL usa locks de fila; SQLite serializa escritores mediante transacción de escritura apropiada. Reintentos por conflicto de concurrencia no reutilizan una operación con payload distinto.

No introducir llamadas de red, espera de feed ni cálculos externos mientras se mantienen locks. La evaluación de precio/reglas debe aportar evidencia ya capturada y validada; la transacción vuelve a comprobar identidad/versiones y vigencia requeridas antes de confirmar.

### 21.7 Cartera y efectivo disponible

El lector de efectivo reservado debe incluir órdenes no terminales con lifecycle AWAITING_PRICE, OPEN o PARTIALLY_FILLED y reserva ACTIVE. Debe derivar remaining desde movimientos y comparar la proyección; no sumar el importe original de la reserva después de fills parciales. La relación de identidad entre orden, cartera, lifecycle y reserva debe ser válida; no se exige igualdad entre lifecycle.status y el campo legacy paper_orders.status, que permanece limitado a AWAITING_PRICE/CANCELLED y no es autoridad de estado. Cualquier estado desconocido, reserva activa en orden terminal, proyección divergente, movimiento huérfano o saldo reservado superior al efectivo contable produce bloqueo fail-closed, no un saldo disponible optimista.

`available_cash = reconciled_ledger_cash - sum(active_remaining)`. Este cálculo solo es efectivo disponible; no es equity Spot total ni PnL. La aceptación de PAPER_BUY_SETTLEMENT por los lectores de cartera existentes sigue siendo una fase separada y requiere validar el vínculo fill↔ledger↔asset movement↔reservation.

### 21.8 Migraciones y compatibilidad requeridas

Antes de escribir servicios parciales:

1. Mantener el CHECK legacy de `paper_orders.status` limitado a `AWAITING_PRICE/CANCELLED`; no reconstruir la tabla ni crear una migración 0029 para ampliar ese CHECK. `paper_order_lifecycle.status` es la única fuente de verdad para los siete estados de negocio. Los lectores y writers deben usar lifecycle; el campo legacy solo conserva compatibilidad con los flujos actuales.
2. Confirmar que triggers de append-only y constraints de movimientos admiten los eventos y referencias aquí definidos; no debilitar protecciones existentes.
3. Añadir, si la auditoría de migración lo exige, constraints/índices para secuencia, evento terminal único y coherencia de estados; no duplicar restricciones que ya existen.
4. Mantener compatibilidad SQLite/PostgreSQL y downgrade bloqueado si existen datos económicos nuevos que se perderían.
5. No añadir tablas ni columnas de expiración hasta cerrar la política temporal y demostrar que los campos actuales no bastan.

### 21.9 Matriz mínima de pruebas antes de habilitar los writers

- Reserva inicial y cero fills; uno y varios fills parciales; fill final exacto.
- Consumo exacto nominal+fee; fee no USDT rechazada; coste superior al remanente bloqueado.
- Duplicación de fill, evento, clave idempotente o secuencia; misma clave con payload diferente.
- Remanente positivo, cero exacto y proyección divergente.
- Cancelación sin fills, cancelación después de uno/varios fills, cancelación con remanente cero.
- Expiración sin fills y después de fills parciales; reloj límite, reloj futuro y reintento.
- Carreras fill/cancel, fill/expire y cancel/expire, con dos sesiones/conexiones.
- Fallos inyectados tras cada escritura: evento, fill, CONSUMED, ledger, asset movement, RELEASED y proyecciones; toda la transacción debe revertirse.
- SQLite y PostgreSQL: integridad referencial, append-only, secuencias, constraints, aislamiento, deadlocks/reintentos y downgrade guard.
- Conciliador read-only debe confirmar consistencia después de cada caso válido y detectar cada caso inválido.

### 21.10 Decisiones todavía no aprobadas

- La duración y criterio exactos de expiración de una orden.
- Si una orden MARKET/LIMIT tiene un vencimiento por defecto o solo vencimiento explícito.
- Tratamiento futuro de cambios de regla/coste después de reservar; la reserva actual congela versiones y allowances, no debe actualizarse silenciosamente.
- Política de redondeo de cantidad/quote/fee en el borde de precisión; se conserva exactitud Decimal y se rechazan valores fuera de escala, sin redondeo implícito.

**Decisión:** este contrato es la base propuesta para la siguiente fase, pero no aprueba parámetros de riesgo ni ejecución. La secuencia correcta es: cerrar conjuntamente los contratos de identidad del fill, ledger quote, libro de activos, fees, reservas parciales y equity; implementar después el esquema pasivo y sus restricciones sin writers económicos; construir y validar la conciliación read-only; comprobar que el cálculo de equity es completo y fiable; definir parámetros de riesgo sin asumir los límites informativos actuales; implementar una política versionada con aprobación humana; y, tras una revisión independiente, implementar el fill applier transaccional detrás de una barrera fail-closed. SELL seguirá deshabilitado hasta que el inventario y su bloqueo concurrente estén validados. La adaptación a Android viene después de validar el flujo PAPER en backend. PAPER seguirá sin ejecución autónoma hasta que cada fase tenga aprobación y pruebas independientes.


## 22. Auditoría del contrato de estados y migración pasiva — 2026-12-10

**Estado: auditoría documental; no se modificó código ni esquema.** Se comprobó el esquema real en 0005_paper_order_intents, 0023_paper_lifecycle_projections, 0025_paper_order_trade_action, 0028_paper_asset_ledger_foundation, PaperOrderModel y PaperOrderService.

### 22.1 Hechos confirmados

1. paper_orders.status fue creado en 0005 con CHECK limitado a AWAITING_PRICE y CANCELLED. El modelo ORM conserva exactamente ese CHECK.
2. 0023 creó paper_order_lifecycle.status con los siete estados del contrato (AWAITING_PRICE, OPEN, PARTIALLY_FILLED, FILLED, CANCELLED, EXPIRED, REJECTED), y realizó backfill desde el estado legacy. No añadió una restricción de igualdad entre ambas tablas.
3. La creación de órdenes inserta ambas filas como AWAITING_PRICE. La cancelación actual exige ambas proyecciones en AWAITING_PRICE y, en una sola transacción, las cambia a CANCELLED. La respuesta API se construye desde paper_orders.status.
4. No existe todavía un writer que transicione a OPEN, PARTIALLY_FILLED, FILLED, EXPIRED o REJECTED.
5. La migración 0025 protege la inmutabilidad de trade_action; no restringe la columna status. Los triggers de identidad de fill en 0028 verifican la identidad BUY/LONG/LIMIT y la evidencia del evento, pero no hacen que el estado de orden y lifecycle sea automáticamente coherente.
6. La migración 0023 no crea un mecanismo de sincronización entre las dos columnas de estado. Por tanto, ampliar solamente el CHECK permitiría que una escritura futura cambiara una proyección y olvidara la otra.

### 22.2 Decisión de diseño

- paper_order_lifecycle será la **fuente de verdad del estado de negocio** porque contiene la máquina de estados completa y la versión monotónica.
- paper_orders.status se conservará como **proyección de compatibilidad** para modelos y respuestas legacy durante esta transición. No será una segunda autoridad.
- Todo writer debe bloquear y leer lifecycle, validar estado + versión esperados y actualizar lifecycle en la misma transacción que el resto de efectos de negocio.
- paper_orders.status solo puede recibir valores admitidos por su CHECK legacy (AWAITING_PRICE o CANCELLED) cuando el flujo actual necesite mantener compatibilidad. No se asignarán estados ficticios ni se mapearán OPEN, PARTIALLY_FILLED, FILLED, EXPIRED o REJECTED a otro valor legacy.
- Una divergencia entre lifecycle y el campo legacy no invalida por sí sola el estado de negocio; las decisiones de actividad, terminalidad, reserva y cancelación se basan exclusivamente en lifecycle. Nunca se autocorrige una divergencia durante una operación económica.
- No se añadirá trigger cross-table ni migración para ampliar el CHECK legacy. El campo antiguo se conserva como compatibilidad, no como segunda autoridad.

### 22.3 Decisión sobre el CHECK legacy

- No se ampliará el CHECK de paper_orders.status para admitir los siete estados de negocio.
- No se creará una migración 0029 para reconstruir esa tabla ni un trigger cross-table de sincronización.
- Se conserva el CHECK AWAITING_PRICE/CANCELLED y se mantiene el modelo ORM alineado con el esquema existente.
- Los estados OPEN, PARTIALLY_FILLED, FILLED, EXPIRED y REJECTED viven exclusivamente en paper_order_lifecycle; los lectores deben usar esa proyección.
- No se traduce un estado lifecycle a un estado legacy artificial. La cancelación actual puede seguir escribiendo CANCELLED por compatibilidad, pero esa escritura no convierte el campo legacy en autoridad.
- Cualquier cambio futuro de esta decisión requiere auditoría separada de compatibilidad y datos; no forma parte del contrato de reservas parciales.

### 22.4 Secuencia y barreras

- Primero, implementar y probar únicamente la migración pasiva y el cambio del CHECK ORM.
- Verificar migración desde la base más antigua soportada y desde el head actual, SQLite y PostgreSQL; comprobar datos, FKs, índices, triggers, integridad y downgrade bloqueado con estados nuevos.
- Después, en un cambio independiente, construir un único servicio de transición de lifecycle que actualice atómicamente la proyección legacy y la fuente de verdad, con concurrencia, idempotencia, rollback y reconciliación.
- Solo tras cerrar ese servicio se podrá adaptar la lectura de reservas para OPEN/PARTIALLY_FILLED. No se cambia ahora PortfolioService._active_reserved_cash(), cancelación, expiración ni consumo parcial.
- Fill applier y cualquier escritura económica siguen bloqueados hasta completar política de riesgo versionada/aprobada y contratos de liquidación/activo.

**Resultado de la auditoría:** la propuesta de ampliar el CHECK es necesaria, pero insuficiente por sí sola. La decisión de fuente de verdad y sincronización queda ahora explícita. No se encontró razón para modificar el código actual: sus estados admitidos y su cancelación íntegra siguen siendo coherentes para la funcionalidad implementada.


### 22.5 Precauciones adicionales confirmadas para SQLite

La inspección de las migraciones 0019–0028 y de las pruebas de migración encontró que la tabla paper_orders no es una tabla aislada:

- Tiene referencias entrantes desde paper_order_events, paper_execution_events, paper_fills, paper_cash_reservations, paper_order_lifecycle, paper_cash_reservation_movements y otras relaciones compuestas añadidas posteriormente.
- 0025 instala triggers SQLite sobre paper_orders para exigir BUY/SELL en INSERT y hacer inmutable trade_action. Una reconstrucción de tabla SQLite elimina los triggers asociados a la tabla original; por tanto, la migración debe recrearlos explícitamente y verificar que siguen rechazando datos inválidos.
- 0028 añade índices únicos compuestos sobre paper_orders que son destinos de FKs compuestas. La reconstrucción debe conservarlos exactamente, junto con índices y restricciones reflejados.
- Las pruebas de migración habilitan PRAGMA foreign_keys=ON y ejecutan Alembic dentro de una transacción explícita suministrada por el host. No es válido diseñar la migración suponiendo que puede desactivar foreign_keys dentro de esa transacción.

Por ello, **no se autoriza todavía una reconstrucción SQLite por batch**. Antes de escribir 0029 hay que demostrar con un test aislado que la estrategia elegida conserva las FKs entrantes, claves compuestas, índices y triggers bajo el mismo patrón transaccional real del proyecto. PRAGMA defer_foreign_keys puede evaluarse en una prueba específica, pero no se dará por seguro sin probar upgrade, integridad y downgrade en SQLite; tampoco se tocará env.py para alterar globalmente la política de FKs como atajo.

Si no puede demostrarse una reconstrucción segura, se debe reconsiderar el contrato de compatibilidad (por ejemplo, mantener el estado legacy limitado y tratar lifecycle como estado completo, con una proyección legacy documentada) antes de forzar una migración destructiva. Esta alternativa exige ajustar explícitamente la decisión 22.2 y todos los lectores; no se aplicará silenciosamente.

**Conclusión adicional:** la migración 0029 queda en espera de una prueba de viabilidad SQLite, no de más cambios de lógica. PostgreSQL por sí solo no basta para aprobarla.


### 22.6 Resultado de la prueba aislada y cambio de decisión

Se ejecutó una reproducción aislada con SQLite 3.46.1, SQLAlchemy/Alembic y el patrón de migración por reconstrucción de tabla usado por batch mode. La prueba incluyó:

- Tabla padre paper_orders con el CHECK antiguo.
- Tablas hijas con FK simple y FK compuesta entrante, incluyendo ON DELETE RESTRICT.
- Índice sobre status y clave UNIQUE compuesta usada como destino de FK.
- Trigger de inmutabilidad sobre trade_action.
- PRAGMA foreign_keys=ON, igual que las pruebas del repositorio.
- Reconstrucción Alembic para ampliar el CHECK, con y sin PRAGMA defer_foreign_keys=ON.

**Resultado:** la reconstrucción falla al ejecutar DROP TABLE paper_orders por FOREIGN KEY constraint failed en ambos casos. La causa es coherente con la FK entrante ON DELETE RESTRICT de paper_order_lifecycle y otras relaciones. No se debe incorporar esta reconstrucción en una migración.

Esta reproducción es una prueba aislada de viabilidad del patrón, no sustituye todavía a una prueba de integración sobre todas las migraciones del repositorio. Sin embargo, ya demuestra que el enfoque batch propuesto no es seguro con la política de FKs actual.

**Decisión revisada: cancelar la ampliación del CHECK de paper_orders.status.** Se mantiene el CHECK actual de AWAITING_PRICE/CANCELLED y no se reconstruye la tabla. El contrato de lifecycle se ajusta así:

1. paper_order_lifecycle.status es la única fuente de verdad del estado de negocio y admite los siete estados definidos.
2. paper_orders.status queda como campo legacy, no como espejo obligatorio del estado actual. No se usará para decidir si una orden está activa, terminal, reservable, cancelable ni ejecutable.
3. Los lectores, respuestas API y futuros servicios que necesiten el estado actual deberán consultar paper_order_lifecycle. Antes de habilitar transiciones nuevas, se migrarán todos los lectores/writers que todavía dependan de paper_orders.status.
4. El campo legacy podrá conservar los valores históricos existentes. Para los flujos actuales AWAITING_PRICE/CANCELLED se puede seguir manteniendo su comportamiento mientras los lectores se migran; no se escribirá en él ningún estado que viole su CHECK ni se inventará una equivalencia semántica entre FILLED/EXPIRED/REJECTED y CANCELLED.
5. La sincronización futura será sobre lifecycle + eventos de transición y cualquier proyección explícitamente compatible; no se exigirá duplicar todos los estados en paper_orders.
6. La conciliación deberá detectar inconsistencias entre el historial legacy y lifecycle cuando sean verificables, pero no tratará la diferencia entre estados nuevos y el valor legacy como corrupción por sí sola.
7. No se añade migración 0029 para modificar paper_orders.status. El cambio queda limitado al contrato, lecturas y writers futuros; cada adaptación se implementará y probará de forma independiente.

La sección 22.2 anterior queda sustituida por esta decisión para los estados futuros. La cancelación actual no se modifica en este paso. No se habilitan fills, liquidaciones, riesgo aprobado ni ejecución PAPER.

**Resultado:** se evita una reconstrucción de una tabla central con múltiples FKs entrantes RESTRICT. El siguiente paso es inventariar y clasificar cada lector/writer de paper_orders.status y planificar su migración hacia paper_order_lifecycle antes de añadir transiciones nuevas.


### 22.7 Inventario inicial de dependencias de paper_orders.status

Se inspeccionaron los servicios, esquema API, modelo ORM y pruebas en el head actual. Antes de habilitar cualquier estado nuevo, estos puntos deben dejar de depender del campo legacy:

| Archivo / componente | Dependencia actual | Migración requerida |
|---|---|---|
| PaperOrderService.create | Idempotencia decide ALREADY_CREATED leyendo order.status | Consultar lifecycle y verificar que existe y corresponde a la orden |
| PaperOrderService.cancel | Exige order.status y lifecycle.status AWAITING_PRICE; cambia ambos | Validar exclusivamente lifecycle + versión; mantener el campo legacy sin asignarle estados no admitidos |
| PaperOrderService._response | Respuesta se construye desde order.status | Construir status desde lifecycle y ampliar el contrato API de forma explícita |
| PaperCashReservationService.reserve | Snapshot preflight y revalidación leen order.status; después comprueban lifecycle | Consultar lifecycle de forma consistente en preflight y transacción; no reservar órdenes terminales |
| PortfolioService._active_reserved_cash | Filtra order.status y lifecycle.status por AWAITING_PRICE | Derivar estados activos desde lifecycle y admitir OPEN/PARTIALLY_FILLED solo cuando el contrato de movimientos parciales esté implementado |
| PortfolioService.reconciliation | Verifica elegibilidad y consistencia de órdenes con estado legacy | Conciliar contra lifecycle como autoridad y reportar lifecycle ausente/divergente |
| PaperOrderEvaluationService.evaluate | Snapshot incluye order.status y CANCELLED se decide desde ese campo | Usar lifecycle para determinar terminalidad; conservar fail-closed ante lifecycle ausente |
| schemas/orders.py | PaperOrderResponse.status solo permite AWAITING_PRICE/CANCELLED | Ampliar el enum de respuesta cuando el servicio exponga lifecycle completo; no ampliar el CHECK de base de datos legacy |
| PaperReconciliationService | Ya lee lifecycle para validar reservas y fills; usa paper_orders para identidad/portfolio | Mantener el join de identidad, sin inferir estado desde el campo legacy |

Las pruebas actuales también construyen y verifican ambos campos, lo cual es correcto para el comportamiento hoy implementado. Se actualizarán junto con cada writer/reader, no mediante una sustitución masiva que oculte diferencias.

**Orden recomendado de migración de código:**

1. Añadir una lectura común y estricta del lifecycle (incluida comprobación de existencia, versión positiva y estado reconocido); no autocrear ni reparar proyecciones.
2. Cambiar primero lecturas idempotentes, evaluación y respuestas para consultar lifecycle.
3. Cambiar reserva y cartera únicamente después de cerrar el contrato de transiciones y movimientos parciales; hasta entonces se conserva el rechazo de OPEN/PARTIALLY_FILLED.
4. Cambiar cancelación con control de versión, locks, idempotencia y liberación atómica; mantener el flujo actual intacto hasta que todas las lecturas relevantes estén migradas.
5. Añadir pruebas de divergencia legacy/lifecycle, lifecycle ausente, transición concurrente, respuesta API y regresión de cancelación.
6. Solo entonces implementar writers para OPEN/PARTIALLY_FILLED/FILLED/EXPIRED/REJECTED según las barreras de riesgo y contabilidad ya documentadas.

No se realizó cambio de código en esta auditoría. El campo status y la respuesta API siguen limitados a los dos estados actuales; no se habilitan estados nuevos.

### 22.8 Cierre de migración de lectores de lifecycle y validación CI (2026-12-10)

La migración de lectores identificados en 22.7 quedó implementada en commits independientes y se validó de forma integrada:

- `PaperOrderService`: idempotencia, cancelación y respuesta API consultan `PaperOrderLifecycleModel`. El único write restante sobre `PaperOrderModel.status` es conservar `CANCELLED` en la cancelación actual para respetar el CHECK legacy; no se usa como lectura de estado de negocio.
- `PaperOrderEvaluationService`: usa lifecycle para estado, snapshot/versionado y rechazo fail-closed.
- `PaperCashReservationService.reserve`: valida lifecycle en preflight y vuelve a comprobarlo con lock dentro de la transacción. No depende del estado legacy.
- `PortfolioService` y `PaperCashEstimateService`: consultan lifecycle. La cartera continúa aceptando reservas solo para `AWAITING_PRICE`; no se amplía a `OPEN/PARTIALLY_FILLED` hasta implementar consumo parcial.
- `PaperTradingRuleValidator`: se mantiene como validador puro de identidad/reglas/valores de mercado y ya no interpreta el estado de la orden. El servicio de reserva comprueba lifecycle antes de invocarlo; no se elimina ninguna barrera de estado del flujo de reserva.
- `PaperReconciliationService`: mantiene lifecycle como autoridad y utiliza la orden para identidad y relaciones, no para inferir su estado.

Se inspeccionaron los 14 servicios de `backend/app/services` y los componentes principales de API/modelos/esquemas en el head actual. No se encontraron lecturas productivas restantes de `PaperOrderModel.status` para decidir estado de negocio. Las asignaciones de compatibilidad y las pruebas que fuerzan divergencias legacy/lifecycle son intencionales.

**Validación integrada:** CI #48679893848, commit exacto `77f5f8e349cda8e37c6a5f1cb296cd6d8264dff2`, terminó `SUCCESS`. Pasaron los 13 pasos, incluidas las pruebas PostgreSQL, migraciones SQLite/PostgreSQL, smoke Docker y validación de backup.

**Resultado:** se cierra la migración de lectores de estado legacy. No se amplían los estados persistidos de `paper_orders`; no se habilitan `OPEN/PARTIALLY_FILLED`, consumo parcial, expiración, fills, política de riesgo aprobada ni ejecución PAPER. PR #3 permanece abierto, draft y sin fusionar.

**Siguiente trabajo permitido:** revisar y cerrar conjuntamente el contrato de transiciones de lifecycle y movimientos parciales ya descrito en la sección 21; después implementar pruebas/servicios de transición de forma aislada. No cambiar aún el filtro de cartera ni añadir writers económicos.




## 23. Auditoría de implementabilidad del contrato de reservas parciales — 2026-12-10

**Alcance:** revisión documental del contrato 21 contra la migración 0022, modelos ORM, `PaperOrderService.cancel()`, `PortfolioService._active_reserved_cash()`, `PaperReconciliationService` y pruebas de reservas. No se modificaron servicios, modelos, migraciones ni comportamiento económico.

### 23.1 Lo que la estructura ya garantiza

- `paper_cash_reservation_movements` admite `RESERVED`, `CONSUMED`, `RELEASED` y `LEGACY_CLOSED`; todos los importes son positivos y cada reserva tiene secuencia única.
- Existe exactamente un `RESERVED` por reserva, como índice único parcial.
- Un fill solo puede tener un movimiento `CONSUMED`, como índice único parcial por `fill_id`.
- Una misma reserva no puede registrar dos movimientos `RELEASED` para el mismo `execution_event_id`.
- Las FK compuestas exigen que la reserva, fill y evento referenciados pertenezcan a la misma orden; los movimientos son append-only en SQLite y PostgreSQL.
- La migración 0022 backfillea las reservas históricas cerradas con `LEGACY_CLOSED`, sin inventar fills, liquidaciones ni liberaciones económicas.

Estas restricciones prueban identidad y unicidad básicas, pero no prueban por sí solas que los importes acumulados, el evento exacto, el estado de la cabecera y la proyección sean coherentes.

### 23.2 Diferencia entre capacidad de esquema y comportamiento implementado

- La base permite insertar movimientos `CONSUMED`, pero ningún servicio actual consume una reserva por fill.
- `PaperOrderService.cancel()` sigue aceptando únicamente la reserva original intacta: exige un único movimiento `RESERVED`, remanente igual al importe original y lifecycle `AWAITING_PRICE`. No admite historial parcial.
- `PortfolioService._active_reserved_cash()` admite por ahora únicamente lifecycle `AWAITING_PRICE` y movimientos `RESERVED/CONSUMED/RELEASED`; rechaza `LEGACY_CLOSED` dentro de una reserva activa. No debe ampliarse hasta que exista el writer parcial.
- `PaperReconciliationService` reconstruye el remanente e identifica referencias de consumo/liberación, pero su comprobación actual de un consumo solo exige que fill y evento existan y pertenezcan a la misma orden. No exige que `movement.execution_event_id == fill.execution_event_id`.
- El conciliador comprueba que la cabecera `reservation.status` sea ACTIVE cuando hay remanente y no ACTIVE cuando no lo hay, pero no demuestra todavía la correspondencia exacta entre `RELEASED` y `CONSUMED` cuando el remanente llega a cero. La proyección `ACTIVE/RESOLVED` tampoco sustituye esa comprobación semántica.

### 23.3 Invariantes adicionales obligatorios antes de un writer parcial

1. **Evento exacto del fill:** para cada `CONSUMED`, exigir fill existente de la misma orden y `movement.execution_event_id == fill.execution_event_id`; el evento debe ser el evento de ejecución que originó ese fill, no otro evento de la orden.
2. **Importe exacto:** `CONSUMED.amount == fill.quote_quantity + fill.fee_amount`, con quote y fee en USDT, y con la identidad de orden/reserva/cartera coincidente. No redondear ni aceptar tolerancias.
3. **Cardinalidad:** cada fill liquidado tiene exactamente un consumo de la reserva de su orden; ningún fill de otra cartera/orden puede consumirla.
4. **Cierre semántico:** si `remaining > 0`, cabecera y proyección deben permanecer ACTIVE. Si `remaining == 0`, la cabecera debe ser RELEASED cuando hubo liberación terminal de remanente, o CONSUMED cuando el consumo agotó exactamente la reserva sin liberación. La proyección debe ser RESOLVED en ambos casos. Los casos históricos `LEGACY_CLOSED` se interpretan con reglas de backfill separadas y nunca como fill.
5. **Liberación terminal:** cada RELEASED debe referenciar el evento terminal de la misma orden, ocurrir como máximo una vez por ese evento y ser exactamente igual al remanente reconstruido inmediatamente antes de liberar. No se acepta liberación parcial no terminal en esta primera versión.
6. **Secuencia y aritmética:** secuencia contigua desde 1; un solo RESERVED inicial; todos los movimientos en la misma moneda; `0 <= consumed + released <= reserved`; no se permiten movimientos posteriores a la resolución terminal.
7. **Proyección versionada:** el writer debe bloquear lifecycle, reserva, estado y movimientos en el orden global definido en 21.6, comprobar la versión esperada y aumentar la versión de la proyección una sola vez por transacción confirmada. La versión no reemplaza la reconstrucción desde movimientos.
8. **Idempotencia:** repetición exacta devuelve el resultado previo; misma clave con payload, fill o evento distinto produce conflicto sin añadir movimientos.

### 23.4 Plan de pruebas que falta

Antes de permitir OPEN/PARTIALLY_FILLED en cartera o cancelación parcial, añadir pruebas SQLite y PostgreSQL para:

- Un fill parcial con evento exacto, consumo exacto y remanente correcto.
- Un segundo fill parcial y consumo acumulado sin sobregiro.
- Un consumo cuyo evento pertenece a la misma orden pero no coincide con `fill.execution_event_id` (debe ser inconsistente).
- Fill duplicado, fill sin consumo, consumo sin fill y consumo de fill de otra orden.
- Coste del fill superior al remanente; debe bloquearse sin cambios.
- Cancelación después de uno o varios fills: liberar únicamente el remanente y preservar fills/ledger/activo.
- Fill final que agota exactamente la reserva versus fill final con allowance sobrante.
- Estado de cabecera RELEASED/CONSUMED incorrecto aunque remaining sea cero.
- Fallos inyectados tras cada escritura, con rollback completo.
- Carreras entre fill y cancelación, y dos fills concurrentes para la misma orden.
- Conciliador posterior a cada escenario válido e inválido.

### 23.5 Decisión y siguiente secuencia

**No implementar todavía el consumo parcial.** El esquema tiene primitives suficientes para diseñarlo, pero faltan invariantes semánticos en la conciliación y no existe un writer económico que pueda probarse de extremo a extremo.

Secuencia recomendada:

1. Reforzar primero el contrato y el conciliador read-only para exigir la relación exacta fill-evento y el estado terminal correcto de la cabecera.
2. Añadir fixtures de fills y movimientos coherentes/incoherentes en SQLite y PostgreSQL sin habilitar writers.
3. Diseñar el servicio transaccional de consumo de reserva como parte del futuro fill applier, no como una operación independiente que pueda dejar ledger e inventario desincronizados.
4. Implementar cancelación parcial y transiciones lifecycle dentro del mismo contrato transaccional, después de que los tests demuestren atomicidad y concurrencia.
5. Solo entonces ampliar la lectura de efectivo reservado a OPEN/PARTIALLY_FILLED.

No se habilitan fills, matching, expiración, política de riesgo aprobada ni ejecución PAPER. Android y APK no se modifican. PR #3 permanece abierto, draft y sin fusionar.


## 24. Auditoría de frontera transaccional para futuros fills — 2026-12-11

**Alcance:** auditoría de solo lectura de `PaperCashReservationService`, `PortfolioService`, `PaperPositionService`, modelos de fills/ledger/movimientos de activos y composición PAPER. No se implementó ningún fill applier ni writer económico nuevo.

### 24.1 Estado real de las transacciones existentes

- `PaperCashReservationService.reserve()` sí agrupa en una transacción la cabecera de reserva, el movimiento inicial `RESERVED` y la proyección `ACTIVE`. Esto hace atómica la creación de la reserva, pero no la ejecución de una orden.
- `PortfolioService` crea el capital inicial y registra depósitos/retiros en transacciones propias. No existe una operación que combine un asiento de liquidación de fill con consumo de reserva e inventario.
- `PaperPositionService.open_position()` agrupa posición y auditoría en su propia transacción, pero crea una posición a partir de una solicitud independiente. No la deriva de un `PaperFillModel`, no crea movimiento de activo base y no liquida efectivo. No debe reutilizarse como writer del fill applier ni considerarse libro de inventario.
- `PaperFillModel`, `PaperExecutionEventModel`, `LedgerEntryModel`, `PaperAssetMovementModel` y los movimientos/proyección de reserva aportan persistencia y restricciones; no hay un servicio actual que los escriba juntos como una única operación económica.
- Por tanto, hoy no existe atomicidad integral entre orden/lifecycle, evento, fill, consumo de reserva, ledger, inventario y posición. La presencia de transacciones locales en servicios distintos no equivale a atomicidad de extremo a extremo.

### 24.2 Frontera obligatoria del futuro fill applier

Un fill aceptado debe ejecutarse dentro de **una sola sesión y una sola transacción de base de datos**, que incluya como mínimo:

1. Bloqueo/validación de cartera, orden, lifecycle, reserva y proyección; verificar que la orden sigue siendo elegible y que la versión esperada no cambió.
2. Revalidación de la autorización PAPER, cotización/frescura, regla de mercado, política de costes y snapshot de riesgo aprobado. Las consultas de red se hacen antes de abrir la transacción; dentro se valida la evidencia capturada y su vigencia, sin mantener locks durante llamadas externas.
3. Insertar el evento de transición y el fill inmutable con identidad congelada y secuencia única.
4. Insertar exactamente un movimiento `CONSUMED` ligado al fill y al mismo evento; reducir la proyección de reserva y actualizar su versión.
5. Insertar exactamente un asiento `PAPER_BUY_SETTLEMENT` por fill: importe negativo `quote_quantity + fee_amount`, moneda USDT.
6. Insertar exactamente un `FILL_BUY` de activo base, por la cantidad del fill.
7. Actualizar lifecycle/proyección de orden y la proyección de posición derivada de fills, sin crear una segunda fuente económica independiente.
8. Confirmar todo junto. Cualquier validación fallida, excepción, conflicto de unicidad o fallo inyectado debe revertir todas las escrituras de esa operación.

No se permite confirmar el fill y dejar pendiente el ledger, consumir reserva sin inventario, crear inventario sin liquidación ni actualizar la posición fuera de la misma transacción.

### 24.3 Concurrencia, idempotencia y portabilidad

- En PostgreSQL, respetar el orden global de locks ya definido: cartera → orden → lifecycle → reserva → proyección → movimientos. Releer y validar estados/versiones después de adquirir los locks.
- En SQLite, `with_for_update()` no proporciona el mismo bloqueo por fila. La futura implementación Android debe serializar escritores mediante una transacción de escritura temprana (por ejemplo, `BEGIN IMMEDIATE` con una configuración SQLAlchemy validada), más restricciones UNIQUE y relectura dentro de la transacción. No asumir que las pruebas SQLite actuales equivalen a concurrencia PostgreSQL.
- Mantener claves únicas para evento/idempotencia, fill por clave y secuencia de orden, consumo por fill, asiento ledger por fill y movimiento de activo por fill. Un replay exacto debe devolver el resultado ya persistido; una misma clave con payload o referencias distintas debe fallar sin efectos parciales.
- El orden de escrituras debe respetar las FK entre evento, fill, ledger, movimiento de activo y reserva. El diseño no debe depender de commits intermedios ni de compensaciones posteriores.
- El conciliador read-only se ejecutará después de la transacción para comprobar que los libros y proyecciones reconstruidos concuerdan; no forma parte del writer ni corrige datos.

### 24.4 Barreras que permanecen

- La política de riesgo sigue sin aprobación/versionado operativo; las evaluaciones siguen siendo informativas y no autorizan ejecución.
- No hay matching, fill applier, consumo parcial de reserva, ciclo PAPER autónomo ni endpoint que exponga este flujo.
- La posición independiente existente no se convierte en inventario ni se usa para inferir fills históricos.
- El alcance futuro inicial permanece BUY/LONG Spot USDT; SELL queda bloqueado hasta diseñar y probar bloqueo de inventario y liquidación de activos.
- Android continúa fuera de esta modificación; no se cambió APK, servicio en segundo plano ni persistencia local Android.

**Decisión:** la siguiente implementación económica, cuando las barreras de riesgo estén resueltas, debe ser un único coordinador transaccional de fill, no varios servicios independientes que se llamen y confirmen por separado. Antes de escribirlo se deben cerrar pruebas de rollback por cada punto de escritura, replay idempotente, doble fill concurrente, fill frente a cancelación y equivalencia de invariantes PostgreSQL/SQLite.

## 25. Semántica histórica de `LEGACY_CLOSED` en reservas — 2026-12-11

La auditoría de la migración `0022_paper_reservation_movements` confirmó que el backfill crea:
- `RESERVED` en secuencia 1 por el importe original.
- `LEGACY_CLOSED` en secuencia 2, por el importe completo, cuando la cabecera histórica tenía estado `RELEASED` o `CONSUMED`.
- El marcador no tiene `fill_id` ni `execution_event_id`; su razón conserva el estado histórico de la cabecera. La migración no infiere un fill, asiento de ledger, movimiento de activo ni evento de liberación.

Por tanto, `LEGACY_CLOSED` **no es equivalente a** un movimiento runtime `RELEASED` ni `CONSUMED`. Su única función es cerrar la reconstrucción del remanente histórico sin afirmar qué evento económico ocurrió. La cabecera original sigue siendo la fuente del estado histórico (`RELEASED` o `CONSUMED`), y la proyección debe ser `RESOLVED` con remanente cero.

Invariantes del marcador:
1. Solo puede aparecer una vez, en secuencia 2, inmediatamente después del único `RESERVED`.
2. Debe ser igual al importe completo de la reserva y dejar remanente cero.
3. Solo es válido para cabeceras históricas `RELEASED` o `CONSUMED`.
4. No puede coexistir con consumos/liberaciones runtime ni con otros movimientos; no se permiten movimientos posteriores.
5. No se debe sumar a `consumed_total` ni a `released_total`, ni exigir evento terminal, porque no acredita una liquidación o liberación concreta.
6. La procedencia se valida con la clave exacta `migration-0022-closed-{reservation_id}` y la razón de backfill correspondiente al estado original de la cabecera; una fila runtime que imite el tipo sin esa procedencia es inconsistente.
7. Ningún writer runtime debe crear `LEGACY_CLOSED`; es exclusivamente un marcador de backfill/migración.

Se corrigió `PaperReconciliationService` para aplicar esta semántica especial y se añadieron pruebas parametrizadas para preservar ambos estados históricos (`RELEASED` y `CONSUMED`) sin crear fills ni movimientos económicos. La conciliación sigue siendo read-only. La CI del SHA exacto de código/pruebas debe confirmarse antes de dar esta corrección por cerrada.

No se debilitan constraints append-only ni se modifican datos históricos. No se habilitan consumo parcial, cancelación parcial, expiración ni fill applier.


## 26. Auditoría adicional del contrato de fills parciales y estados legacy — 2026-12-11

**Alcance:** comparación del contrato 21 con los modelos y el conciliador read-only actuales. No se modificó código, esquema ni comportamiento económico.

### 26.1 Cantidad acumulada frente a cantidad solicitada

- El conciliador valida identidad del fill, evento de ejecución (PARTIALLY_FILLED o FILLED), posting de ledger, movimiento de activo y consumo de reserva.
- La revisión del código no encontró una comprobación agregada que sume PaperFillModel.quantity por orden y la contraste con PaperOrderModel.quantity.
- Tampoco se encontró una validación global que obligue a que el lifecycle terminal FILLED tenga cantidad acumulada exactamente igual a la cantidad solicitada, o que PARTIALLY_FILLED tenga cantidad acumulada estrictamente menor.
- La unicidad de (order_id, fill_sequence) impide repetir el mismo número, pero no garantiza por sí sola secuencia contigua, orden causal de eventos ni ausencia de fills después de una transición terminal.

### 26.2 Invariantes que deben cerrarse antes del writer parcial

1. Sumar cantidades de fills por orden con Decimal y exigir 0 < cumulative_quantity <= order.quantity; cualquier exceso es inconsistencia y debe bloquear.
2. Para cada fill, el evento referenciado debe pertenecer a la misma orden, tener el tipo esperado y llevar to_status coherente con la acumulación resultante: PARTIALLY_FILLED si queda cantidad pendiente y FILLED solo cuando se alcanza exactamente la cantidad solicitada.
3. El estado actual paper_order_lifecycle.status debe concordar con la suma reconstruida: OPEN sin fills; PARTIALLY_FILLED con cantidad positiva inferior a la solicitada; FILLED con igualdad exacta. Los estados CANCELLED/EXPIRED pueden conservar fills previos, pero no admitir nuevos fills posteriores al evento terminal.
4. La secuencia de fills debe ser contigua desde 1 y su orden debe concordar con los eventos enlazados. No inferir causalidad solo por timestamps que puedan empatar.
5. Los eventos deben formar una cadena válida de transiciones from_status → to_status, sin saltos ni transiciones desde estados terminales. La versión lifecycle debe reflejar las transiciones confirmadas.
6. Cada fill debe corresponder a exactamente un CONSUMED, un posting de ledger y un movimiento de activo base, todos con referencias exactas al mismo fill/orden y confirmados en una única transacción.

### 26.3 Pruebas read-only necesarias

- Fill parcial seguido de otro parcial y finalmente fill completo; validar suma, secuencia y cadena de eventos.
- Suma superior a cantidad de orden, cantidad cero/negativa, secuencia con huecos y secuencia duplicada.
- Evento correcto por orden pero tipo, from_status o to_status incoherente.
- Lifecycle OPEN/PARTIALLY_FILLED/FILLED divergente de la cantidad acumulada.
- Fill posterior a CANCELLED/EXPIRED y evento terminal con fill adicional.
- Orden cancelada/expirada tras uno o varios fills: preservar cantidades y libros anteriores, sin admitir nuevos fills.
- Ejecutar escenarios equivalentes en SQLite y PostgreSQL y confirmar que el conciliador detecta cada inconsistencia sin escribir ni reparar datos.

### 26.4 Decisión

No añadir ahora un writer parcial ni modificar el esquema. La siguiente tarea es reforzar el conciliador read-only y sus pruebas para las cantidades acumuladas, secuencias y coherencia de eventos/lifecycle. Después se puede cerrar el contrato de expiración y revisar la semántica exacta de cancelación parcial. El fill applier seguirá bloqueado por la política de riesgo no aprobada y por la ausencia de pruebas de atomicidad de extremo a extremo.

