# Diseño de reglas de mercado para paper trading

## Estado

Contrato de diseño e implementación de la Entrega 17B-4. El modelo, la migración de reglas, el servicio de aprobación, el validador Decimal y la integración fail-closed con reservas están implementados en la rama de trabajo. No existen filtros reales cargados ni se habilitan matching, fills o ejecución.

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

**Implementado y validado en CI:** [run #286](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47524252397), migraciones SQLite/PostgreSQL 16 correctas y 174 pruebas aprobadas. `PaperCashReservationService.reserve()` bloquea y comprueba, en una sola transacción:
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

La base verifica que el snapshot está completo y coincide con una regla APPROVED, símbolo y moneda mediante un trigger de inserción en SQLite/PostgreSQL. La FK es RESTRICT. Los campos del snapshot son inmutables. La liberación ACTIVE → RELEASED/CONSUMED no puede alterar el snapshot. La conciliación también compara el snapshot con la regla referenciada.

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

1. Modelo y migración versionada de reglas con restricciones e inmutabilidad: implementado.
2. Servicio interno de creación DRAFT, aprobación y consulta: implementado.
3. Validador Decimal y pruebas de límites: implementado.
4. FK y snapshot inmutable de reglas en reservas: implementado en migración `0013_resv_market_rules`.
5. Integración fail-closed en `PaperCashReservationService.reserve()`: implementada.
6. Conciliación, cancelación, pruebas de snapshot y validación de base de datos: implementadas.
7. CI SQLite/PostgreSQL 16: validado en run #286; 174 pruebas aprobadas.
8. Actualizar estado y PR; mantener el PR en draft y sin merge.

## Criterio de salida

La implementación de software está integrada, pero la entrega solo se considera validada cuando las migraciones y todas las pruebas de ambos motores pasan. No se han importado filtros reales; por tanto, el sistema no dispone de reglas operativas y la reserva falla de forma cerrada para cualquier símbolo sin regla aprobada. Antes de desplegar esta migración deben cancelarse/resolverse las reservas ACTIVE heredadas, ya que no es posible reconstruir sus filtros históricos sin evidencia.

Incluso completada esta entrega, una reserva seguirá siendo únicamente una inmovilización interna de efectivo. No autoriza matching, fills, P&L, liquidación ni ejecución.


## Entrega 17B-5 — captura pública verificable de Binance Spot

**Implementación incorporada y validada en CI.**

- Nuevo `BinanceSpotRuleCaptureService`: consulta individual de `GET https://api.binance.com/api/v3/exchangeInfo?symbol=...` mediante HTTP público, sin claves ni autenticación.
- Límite de respuesta de 2 MiB y timeout de 10 segundos; la respuesta se decodifica como UTF-8/JSON y se calcula SHA-256 sobre los bytes recibidos.
- Solo acepta símbolos `TRADING`, cotizados en USDT y con permiso Spot cuando Binance informa permisos.
- Extrae `PRICE_FILTER.tickSize`, `LOT_SIZE.stepSize/minQty/maxQty` y `MIN_NOTIONAL.minNotional` o `NOTIONAL.minNotional`. Si ambos filtros de notional existen, conserva el mayor mínimo.
- Convierte valores directamente a `Decimal`; rechaza valores no finitos, inválidos o con más de ocho decimales.
- Rechaza filtros duplicados, desconocidos o no representables por el validador actual, incluidos límites de precio porcentuales y `NOTIONAL.maxNotional` positivo. No ignora silenciosamente restricciones que el motor no puede aplicar.
- La referencia de origen guarda el endpoint, símbolo y SHA-256. La captura repetida del mismo contenido reutiliza el mismo DRAFT en ejecuciones secuenciales.
- Las reglas capturadas nacen siempre `DRAFT`; la captura no llama a `approve()`, no activa reglas y no cambia órdenes.
- Las reservas ahora rechazan reglas capturadas hace más de 24 horas o con timestamp más de 2 segundos en el futuro. La ventana de 24 horas es un límite técnico conservador inicial, configurable en el servicio; debe revisarse antes de cualquier uso operativo.

### Validación y límites pendientes

- CI usa fixtures JSON congelados e inyección de fetcher; no necesita red ni llama a Binance. Run [#293](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47546483630): success en el SHA `80075994dd7cdbec6943e63162a7ef14ebfdeeca`; suite PostgreSQL 16 completada.
- No se ha ejecutado una captura en vivo. No hay filtros reales aprobados y la conectividad pública del endpoint no queda verificada por estas pruebas.
- La implementación bloquea filtros que el modelo paper no puede representar; por tanto, un símbolo con restricciones adicionales no podrá capturarse hasta ampliar el modelo y el validador.
- La idempotencia cubre capturas secuenciales del mismo hash; la carrera de dos capturas simultáneas aún requiere una restricción única de base de datos si se habilita captura concurrente.
- No se incorpora aprobación automática, endpoint HTTP, integración con motor, matching, fills, P&L ni trading real.
