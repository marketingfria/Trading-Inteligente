# Diseño técnico — Entrega 16: evaluación previa de órdenes paper

**Estado:** propuesta técnica; no implementada.  
**Base:** entrega 15, rama `feature/market-data-health-monitoring`, PR #1.  
**Objetivo:** establecer una decisión reproducible y auditable sobre si una intención paper puede pasar a una futura etapa de ejecución simulada, sin crear fills ni posiciones en esta entrega.

## 1. Alcance y límites

La entrega 16 será una capa de *pre-trade evaluation* de solo lectura respecto a órdenes y posiciones. Evaluará intenciones `AWAITING_PRICE` usando cotizaciones persistidas y frescas, verificará condiciones MARKET/LIMIT, validará la salud del feed y calculará el riesgo con datos de cartera obtenidos desde la base de datos.

**No hará:** crear fills, abrir/cerrar posiciones, reservar exposición, modificar el saldo, enviar órdenes a Binance, ni habilitar trading real. No se expondrá una ruta HTTP que permita ejecutar operaciones.

La puerta de ejecución permanecerá desactivada por defecto (`PAPER_EXECUTION_ENABLED=false`). Una decisión `ELIGIBLE_FOR_SIMULATION_REVIEW` no será una autorización de ejecución.

## 2. Datos de entrada confiables

- Orden paper persistida en `paper_orders`; no se confiará en una copia de la orden enviada por el cliente durante la evaluación.
- Cotización persistida por `MarketDataService`, consultada mediante `get_latest_quote()`; la frescura máxima actual es 5 segundos y se vuelve a validar en cada evaluación.
- Estado del feed y diagnóstico de `MarketDataHealthService`; el feed debe estar conectado y la salud global/símbolo debe ser `HEALTHY`/`FRESH`.
- Equity y exposición se leerán dentro de una transacción desde el libro y las posiciones persistidas, nunca desde parámetros del cliente.
- Comisiones, spread y slippage deben proceder de una política interna versionada por símbolo. No se aceptarán estimaciones del cliente como fuente de costes de ejecución.

## 3. Reglas de precio

Se utilizará bid/ask, nunca `last_price`, para decidir si existe un precio ejecutable:

| Lado | Entrada estimada conservadora | Condición LIMIT |
|---|---|---|
| LONG | ask | ask <= limit_price |
| SHORT | bid | bid >= limit_price |

Para MARKET se usará el lado ejecutable (ask para LONG, bid para SHORT) y se aplicará un ajuste adverso de slippage de la política interna. El precio estimado y la cotización de origen quedarán auditados. No se simulará ejecución si bid/ask falta, está invertido, es cero, o la cotización supera la ventana de frescura.

Los límites tick-size, step-size, min-notional y precisión por símbolo deben cargarse de una fuente de reglas versionada y validada antes de cualquier etapa de fill. No se inventarán filtros ni se redondeará una orden silenciosamente.

## 4. Evaluación de riesgo

- Reutilizar la función pura `calculate_position_size()` bajo una transacción que bloquee la fila singleton de cartera.
- Obtener equity del libro y exposición de posiciones OPEN desde PostgreSQL.
- Validar dirección del stop frente al precio estimado de entrada.
- Comparar cantidad solicitada con cantidad máxima sugerida; si la supera, el resultado será bloqueado, no se ajustará automáticamente.
- Registrar costes estimados, versión de política y todos los valores de entrada/salida de riesgo.
- Los límites actuales de 1% de riesgo y 10% de exposición son provisionales y **no están aprobados definitivamente**. Hasta que exista política aprobada y configurada, la capa solo podrá informar el cálculo; no habilitará ejecución.

## 5. Estados propuestos para la evaluación

- `WAITING_FOR_FEED`: feed desactivado, detenido, desconectado o aún no saludable.
- `WAITING_FOR_PRICE`: cotización ausente, inválida o no fresca.
- `LIMIT_NOT_MET`: la cotización está fresca, pero el límite no se ha alcanzado.
- `BLOCKED_RISK`: stop inválido, cantidad superior al máximo, exposición insuficiente o política de riesgo no habilitada.
- `ELIGIBLE_FOR_SIMULATION_REVIEW`: precio y controles calculados satisfactoriamente; no equivale a fill ni a autorización.
- `CANCELLED`: la intención fue cancelada antes de la evaluación.

La evaluación será un evento auditable independiente; no cambiará por sí sola el estado de la orden existente ni la posición.

## 6. Idempotencia, concurrencia y auditoría

- Una evaluación se identificará de forma única por orden y evento de cotización (símbolo, proveedor y `source_event_at`). Reprocesar el mismo evento no generará duplicados.
- La cancelación y la evaluación deben serializarse mediante bloqueos transaccionales y un orden de bloqueo consistente: cartera primero, orden después.
- Si la cancelación gana la carrera, la evaluación registrará `CANCELLED` y no evaluará precio/riesgo.
- Si la evaluación gana, una cancelación posterior debe permanecer posible mientras no exista una ejecución; nunca se permitirá que una evaluación convierta la orden en fill.
- Errores de DB, datos o configuración deben fallar cerrados y dejar diagnóstico sin exponer secretos.
- Cada evento guardará orden, cotización origen, precio de referencia, política/costes, datos de riesgo, resultado, motivo y timestamps.

## 7. Separación de una futura entrega de fills

No se deben crear fills hasta diseñar y probar conjuntamente:
1. Política de riesgo aprobada y costes por símbolo.
2. Reglas de tick/lot/min-notional.
3. Reserva de exposición concurrente y liberación al cancelar/rechazar.
4. Modelo de fill (inicialmente se recomienda fill completo o no fill; los parciales requieren un diseño adicional).
5. Contabilidad de comisiones, P&L realizado/no realizado y actualización del libro.
6. Cierre/stop de posiciones y tratamiento de gaps.
7. Reconciliación, recuperación tras reinicio y pruebas de carreras/duplicados.

El servicio actual `PaperPositionService.close_position()` solo cambia el estado de la posición; no calcula precio de salida, P&L ni acredita efectivo. Por ello no debe conectarse a un motor de fills hasta resolver la contabilidad de cierre.

## 8. Pruebas obligatorias

- LONG/SHORT MARKET con selección correcta de ask/bid y slippage adverso.
- LIMIT alcanzada/no alcanzada, con igualdad en el límite.
- Cotización stale, futura, ausente, inválida y feed desconectado.
- Stop en dirección incorrecta y cantidad por encima del riesgo.
- Política de riesgo deshabilitada y ejecución desactivada por defecto.
- Reprocesamiento idempotente del mismo quote event.
- Dos órdenes concurrentes compitiendo por capacidad de exposición.
- Carrera entre cancelación y evaluación.
- Rollback atómico y ausencia de cambios en órdenes, posiciones y libro.
- SQLite y PostgreSQL 16; pruebas con reloj y proveedor de cotizaciones inyectables, sin depender de Binance real.

## 9. Criterio de aceptación

La entrega 16 se considerará completa solo cuando el evaluador produzca decisiones deterministas, auditables e idempotentes, pase CI SQLite/PostgreSQL y demuestre que no crea fills, posiciones ni movimientos contables. La ejecución simulada seguirá fuera de alcance hasta aprobar y validar la entrega posterior.
