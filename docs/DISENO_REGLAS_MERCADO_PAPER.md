# Diseño de reglas de mercado para paper trading

## Estado

Diseño de la Entrega 17B-4. Este documento no crea reglas, no aprueba parámetros de ningún símbolo y no habilita reservas, matching, fills ni ejecución.

## Objetivo

Antes de inmovilizar efectivo para una orden LIMIT LONG, el sistema debe comprobar que la cantidad y el precio respetan los filtros del mercado Spot aplicable. La validación debe ser reproducible, versionada, auditable y fail-closed.

Las reglas de mercado son distintas de las políticas de costes:
- La regla de mercado define precisión y límites admitidos por el proveedor: tick size, step size, cantidades mínima/máxima y notional mínimo.
- La política de costes define tasas internas de comisión y colchón de deslizamiento.
- Una no sustituye a la otra. Se requieren ambas para crear una reserva.

## Alcance

- Primera modalidad: Spot LONG, paper trading, cotización USDT.
- Órdenes admitidas en esta fase: LIMIT LONG pendientes.
- SHORT y MARKET continúan sin reserva.
- Servicio interno, sin endpoint HTTP y sin conexión al motor.
- Sin valores de filtros codificados como defaults.
- Sin consulta a endpoints autenticados ni claves privadas.
- No se crean órdenes reales, fills, posiciones ni asientos de ledger.

## Modelo versionado

Tabla propuesta: `paper_trading_rules`.

Campos:
- `id`: UUID/string(36), clave primaria.
- `symbol`: símbolo normalizado en mayúsculas.
- `quote_currency`: moneda cotizada; inicialmente USDT.
- `version`: entero positivo, consecutivo por símbolo y moneda.
- `provider`: origen de las reglas (por ejemplo, proveedor público Spot).
- `source_reference`: referencia textual verificable al endpoint/documento/instantánea de origen; no secreto.
- `captured_at`: fecha UTC de captura de la fuente.
- `tick_size`: incremento mínimo de precio, Decimal positivo.
- `step_size`: incremento mínimo de cantidad, Decimal positivo.
- `min_quantity`: cantidad mínima, Decimal positiva.
- `max_quantity`: cantidad máxima, Decimal positiva.
- `min_notional`: valor nominal mínimo, Decimal positivo.
- `status`: DRAFT, APPROVED o RETIRED.
- `created_at`, `approved_at`, `approved_by`, `approval_reason`.

Restricciones:
- Unicidad de `(symbol, quote_currency, version)`.
- Como máximo una versión APPROVED por `(symbol, quote_currency)`, mediante índice único parcial.
- `version > 0`; incrementos y límites positivos.
- `max_quantity >= min_quantity`.
- Estado y campos de aprobación coherentes: DRAFT sin datos de aprobación; APPROVED/RETIRED con fecha, responsable y motivo.
- Captura y referencia de fuente obligatorias para aprobar. Una regla sin procedencia verificable no puede aprobarse.
- Los datos económicos y de origen son inmutables tras crear DRAFT; solo se permiten transiciones DRAFT → APPROVED y APPROVED → RETIRED. No se permite borrar una regla referenciada.

## Fuente y aprobación

No se deben rellenar reglas con ejemplos, aproximaciones ni valores memorizados. La integración futura debe obtener filtros vigentes desde una fuente pública verificable y conservar:
- proveedor y mercado;
- símbolo y moneda cotizada;
- hora de captura;
- referencia o huella de la respuesta original;
- filtros concretos utilizados.

La captura desde fuente externa y la aprobación son responsabilidades separadas. Un registro capturado nace DRAFT. Solo una revisión explícita puede aprobarlo. El campo `approved_by` en esta fase seguirá siendo una declaración de un llamador interno confiable, no una identidad autenticada; por eso no se expone el servicio a HTTP.

Una actualización crea una nueva versión. La anterior pasa a RETIRED dentro de la misma transacción; no se reescribe ni se elimina.

## Validación Decimal

Para una orden LIMIT LONG:
- Todos los valores deben ser Decimal finitos y positivos.
- `quantity % step_size == 0`.
- `limit_price % tick_size == 0`.
- `min_quantity <= quantity <= max_quantity`.
- `quantity * limit_price >= min_notional`.

La validación usa aritmética Decimal sin convertir a float. No se redondean silenciosamente la cantidad ni el precio: un valor inválido se rechaza para evitar que el sistema cambie la intención persistida de la orden.

Los límites dinámicos o filtros adicionales del proveedor que no estén representados en el modelo deben bloquear la aprobación hasta ampliar el esquema. La ausencia de una regla aprobada, más de una regla aprobada, una regla retirada o una instantánea incompleta produce bloqueo cerrado.

## Integración transaccional con reservas

La reserva debe bloquear y comprobar, en una sola transacción:
1. cartera;
2. orden;
3. política de costes aprobada;
4. reglas de mercado aprobadas;
5. reservas/efectivo.

La secuencia debe respetar el orden de bloqueo global ya documentado. La validación de reglas se realiza antes de crear la reserva y antes de aceptar que la orden pueda avanzar.

Cada reserva nueva debe guardar:
- `trading_rule_id` con FK RESTRICT;
- `trading_rule_version`;
- snapshot de tick size, step size, min/max quantity y min notional.

La base debe verificar que el snapshot está completo y que sus valores coinciden con la regla referenciada en el momento de crear la reserva. Los campos del snapshot serán inmutables. La liberación ACTIVE → RELEASED/CONSUMED no puede alterar el snapshot.

La cancelación seguirá liberando la reserva y cancelando la orden en la misma transacción. No se cambiará el orden de locks.

## Errores de dominio previstos

- Regla no aprobada o inexistente.
- Más de una regla aprobada para el mercado.
- Regla no vigente/retirada.
- Cantidad no alineada con step size.
- Precio no alineado con tick size.
- Cantidad por debajo/encima de límites.
- Notional por debajo del mínimo.
- Fuente/captura insuficiente o no verificable.
- Conflicto de versión/aprobación concurrente.

Cada rechazo debe dejar la orden y el ledger sin cambios y no crear reserva. La auditoría de intentos de reserva puede añadirse después, pero no debe confundirse con un fill ni con una evaluación que autorice ejecución.

## Pruebas obligatorias

- Migraciones SQLite y PostgreSQL 16.
- DRAFT persistente y no aprobada por defecto.
- Rechazo de campos inválidos, no finitos, nulos o límites incoherentes.
- Unicidad de símbolo/moneda/versión y de una única versión APPROVED.
- Inmutabilidad SQL directa y transiciones válidas en ambos motores.
- Aprobación y retirada versionadas, incluidos conflictos concurrentes.
- Ausencia de regla aprobada: reserva bloqueada y sin escrituras.
- Precio fuera de tick, cantidad fuera de step, debajo/encima de min/max y notional mínimo incumplido.
- Valores válidos de borde.
- La regla retirada no puede usarse para una reserva nueva.
- Snapshot de regla en reserva completo, consistente e inmutable.
- Cancelación/liberación conserva snapshots de costes y mercado.
- Concurrencia de reserva para no exceder efectivo.
- Rollback total ante cualquier fallo de validación.
- Conciliación de reservas comprueba FK, versión y snapshot.

## Secuencia de implementación

1. Añadir modelo y migración versionada de reglas con restricciones e inmutabilidad.
2. Implementar servicio interno de creación DRAFT, aprobación, consulta y retirada.
3. Implementar validador Decimal puro y sus pruebas de límites.
4. Añadir FK y snapshot inmutable de reglas a reservas.
5. Integrar la validación en `PaperCashReservationService.reserve()`, bloqueando sin regla aprobada.
6. Extender conciliación y pruebas de cancelación/concurrencia.
7. Ejecutar CI en SQLite y PostgreSQL 16; corregir cualquier fallo antes de declarar éxito.
8. Actualizar estado del proyecto y PR. Mantener el PR en draft y sin merge.

## Criterio de salida

La entrega solo se considera completa cuando las reglas aprobadas proceden de una captura verificable, todas las pruebas de ambos motores pasan y cada reserva conserva el snapshot exacto utilizado. Hasta entonces, el servicio de reservas debe fallar de forma cerrada.

Incluso completada esta entrega, una reserva seguirá siendo únicamente una inmovilización interna de efectivo. No autoriza matching, fills, P&L, liquidación ni ejecución.
