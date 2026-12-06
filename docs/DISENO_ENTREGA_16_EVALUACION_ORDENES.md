# Diseño técnico — Entrega 16: evaluación previa de órdenes paper

**Estado:** implementación inicial en rama del PR #1; auditoría técnica y correcciones adicionales en curso.  
**Base:** entrega 15, rama `feature/market-data-health-monitoring`, PR #1.  
**Objetivo:** establecer una decisión reproducible y auditable sobre una intención paper, sin crear fills ni posiciones.

## 1. Alcance y límites

La entrega 16 será una capa interna de *pre-trade evaluation*. Leerá intenciones `AWAITING_PRICE`, cotizaciones persistidas y frescas, estado del feed y datos de cartera persistidos.

**No hará:** crear fills, abrir/cerrar posiciones, reservar exposición, modificar el saldo, enviar órdenes a Binance, ni habilitar trading real. No se expondrá una ruta HTTP que ejecute operaciones. Tampoco cambiará el estado de la orden original: el resultado será un evento de evaluación independiente.

No se añadirá ni se usará una variable `PAPER_EXECUTION_ENABLED` como autorización en esta entrega. No existe todavía un motor de fills ni una contabilidad completa de cierre. Cualquier ejecución futura requerirá una entrega separada y aprobación explícita.

## 2. Bloqueo de política de riesgo

Los límites actuales de 1% de riesgo y 10% de exposición están codificados en el cálculo informativo existente, pero siguen siendo provisionales y no han sido aprobados por el usuario. Además, el endpoint informativo de riesgo acepta costes en el request del cliente.

Por tanto, la entrega 16 **no puede producir `ELIGIBLE_FOR_SIMULATION_REVIEW`** mientras no exista una política interna aprobada, versionada y configurada. El evaluador podrá registrar un cálculo estrictamente informativo, pero el resultado efectivo será `BLOCKED_RISK_POLICY` (o equivalente) y nunca una señal de autorización. No reutilizará costes enviados por el cliente.

La política futura deberá definir, como mínimo, límites de riesgo y exposición, comisiones, spread y slippage por símbolo, vigencia, versión y tratamiento de símbolos sin configuración. Ausencia, caducidad o inconsistencia de política implica bloqueo.

## 3. Datos de entrada confiables

- Orden paper persistida en `paper_orders`; no se confiará en una copia de la orden enviada por el cliente durante la evaluación.
- Cotización persistida por `MarketDataService`; la frescura máxima actual es 5 segundos y el timestamp futuro tolerado es 2 segundos. La frescura se comprobará de nuevo en el momento de evaluar.
- Estado del feed obtenido del supervisor/runtime y diagnóstico de `MarketDataHealthService`; se requiere feed activo, conectado y salud global/símbolo `HEALTHY`/`FRESH`.
- Equity y exposición se leerán desde libro y posiciones persistidas, nunca desde parámetros del cliente.
- Costes y reglas del mercado procederán de políticas internas versionadas, nunca del request.
- El servicio de evaluación recibirá explícitamente las dependencias de reloj, mercado y estado del feed para poder probarlas sin conexiones externas.

**Consistencia transaccional:** el servicio actual `MarketDataService.get_latest_quote()` abre su propia sesión. No se asumirá que esa lectura comparte snapshot con la transacción que bloquea cartera/orden. La implementación deberá definir y probar un orden único de lectura/bloqueo, o pasar un snapshot inmutable validado al evaluador y persistir exactamente su identificador de origen. No se afirmará atomicidad entre sesiones distintas.

## 4. Reglas de precio

Se utilizará bid/ask, nunca `last_price`, para decidir si existe un precio ejecutable:

| Lado | Referencia conservadora | Condición LIMIT |
|---|---|---|
| LONG | ask | ask <= limit_price |
| SHORT | bid | bid >= limit_price |

Para MARKET se usará el lado correspondiente (ask para LONG, bid para SHORT) y se aplicará un ajuste adverso de slippage de la política interna. El precio estimado y la cotización de origen quedarán auditados. No se evaluará si bid/ask falta, está invertido, es cero o la cotización supera la ventana de frescura.

Los límites tick-size, step-size, min-notional y precisión por símbolo deben cargarse de una fuente de reglas versionada y validada antes de cualquier etapa de fill. No se inventarán filtros ni se redondeará una orden silenciosamente. Si aún no existe esa fuente, el evaluador debe marcar el control como pendiente/bloqueado; no inferir que la orden es ejecutable.

## 5. Estados propuestos para la evaluación

- `WAITING_FOR_FEED`: feed desactivado, detenido, desconectado o aún no saludable.
- `WAITING_FOR_PRICE`: cotización ausente, inválida o no fresca.
- `LIMIT_NOT_MET`: cotización fresca, pero el límite no se ha alcanzado.
- `BLOCKED_RISK_POLICY`: no existe política de riesgo aprobada/activa, faltan costes internos o los controles de riesgo rechazan la orden.
- `BLOCKED_MARKET_RULES`: faltan reglas de tick/lot/min-notional verificadas.
- `BLOCKED_ORDER`: stop inválido, cantidad superior al máximo u otra validación de orden fallida.
- `ELIGIBLE_FOR_SIMULATION_REVIEW`: estado reservado para una futura versión, solo cuando política y reglas estén aprobadas y todos los controles pasen. **No se emitirá en la entrega 16 inicial** y nunca equivaldrá a fill ni a autorización de ejecución.
- `CANCELLED`: la intención fue cancelada antes de la evaluación.

La evaluación será un evento auditable independiente; no cambiará por sí sola el estado de la orden existente ni la posición.

## 6. Idempotencia, concurrencia y auditoría

- Una evaluación se identificará de forma única por orden y evento de cotización (símbolo, proveedor y `source_event_at`). Reprocesar el mismo evento no generará duplicados.
- La cancelación y la evaluación deben serializarse mediante bloqueos transaccionales y un orden de bloqueo consistente: cartera primero, orden después, compatible con `PaperOrderService.cancel()`.
- Si la cancelación gana la carrera, la evaluación registrará `CANCELLED` y no evaluará precio/riesgo.
- Si la evaluación gana, una cancelación posterior debe permanecer posible mientras no exista una ejecución; nunca se permitirá que una evaluación convierta la orden en fill.
- Errores de DB, datos o configuración deben fallar cerrados y dejar diagnóstico sin exponer secretos.
- Cada evento guardará orden, cotización origen, precio de referencia, política/costes si existen, datos de riesgo informativos, resultado, motivo y timestamps.
- La clave única de idempotencia debe ser determinista y estar respaldada por una restricción de base de datos; no dependerá solo de una comprobación previa en Python.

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

- LONG/SHORT MARKET con selección correcta de ask/bid y slippage adverso de política interna.
- LIMIT alcanzada/no alcanzada, con igualdad en el límite.
- Cotización stale, futura, ausente, inválida y feed desconectado.
- Stop en dirección incorrecta y cantidad por encima del riesgo.
- Política ausente/no aprobada y reglas de mercado ausentes: siempre bloquean.
- La entrega 16 inicial nunca devuelve `ELIGIBLE_FOR_SIMULATION_REVIEW`.
- Reprocesamiento idempotente del mismo quote event.
- Dos órdenes concurrentes compitiendo por capacidad de exposición.
- Carrera entre cancelación y evaluación.
- Rollback atómico y ausencia de cambios en órdenes, posiciones y libro.
- SQLite y PostgreSQL 16; pruebas con reloj, estado de feed y proveedor de cotizaciones inyectables, sin depender de Binance real.

## 9. Criterio de aceptación

La entrega 16 inicial se considerará completa solo cuando el evaluador produzca decisiones deterministas, auditables e idempotentes, pase CI SQLite/PostgreSQL y demuestre que no crea fills, posiciones ni movimientos contables. Mientras no exista política aprobada, sus resultados serán informativos/bloqueados y no elegibles. La ejecución simulada seguirá fuera de alcance hasta aprobar y validar una entrega posterior.


## 10. Auditoría de implementación — correcciones adicionales

La revisión de código identificó dos diferencias frente a los criterios de aceptación:

- La evaluación comprobaba enabled/active/connected, pero no exigía evidencia de que el feed hubiera recibido al menos un mensaje en la sesión actual.
- La consulta de cotización abría una segunda sesión de base de datos, separada de la transacción que bloqueaba cartera y orden.

Corrección aplicada en la rama:
- La evaluación exige `last_message_at` además de feed habilitado, activo y conectado; registra ese timestamp y el estado de disponibilidad de la cotización en el payload.
- `MarketDataService.get_latest_quote()` acepta una sesión existente; el evaluador pasa la sesión transaccional que ya bloquea cartera y orden, y registra la evaluación en esa misma transacción.
- La FK de `paper_order_evaluations.order_id` cambia a `ON DELETE RESTRICT` para impedir que borrar una orden elimine en cascada su historial de evaluación.
- Se añade una prueba para impedir evaluación saludable si el feed conectado todavía no ha recibido mensajes.

Estas correcciones requieren CI posterior. La carrera evaluación/cancelación está serializada en PostgreSQL por el bloqueo común de cartera y el orden cartera→orden en ambos servicios, pero aún falta una prueba de concurrencia específica ejecutada contra PostgreSQL. Tampoco se considera validada la integración con Binance real.

## 11. Verificación posterior y endurecimiento del feed

GitHub Actions run #201 terminó **success** para el commit `c7a21f83cddca9ae92af65be3895a88140853105`; incluyó la prueba PostgreSQL de carrera evaluación/cancelación y la retención del historial bajo `ON DELETE RESTRICT`.

En una revisión posterior se añadió frescura temporal explícita de `last_message_at` (máximo 10 segundos, tolerancia futura 2 segundos), pruebas para mensajes obsoletos/futuros y una prueba PostgreSQL de idempotencia bajo dos evaluaciones simultáneas. Esos cambios posteriores están pendientes del CI del SHA `eb8f73e11809545d074c551d218881b775716136`; no deben marcarse como verificados hasta que termine.

La integración con Binance real sigue sin validarse.
