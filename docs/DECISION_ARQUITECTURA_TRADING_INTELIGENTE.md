# Decisión de arquitectura — Trading Inteligente

**Estado:** aprobada por delegación del propietario del proyecto.  
**Fecha:** 5 de diciembre de 2026.  
**Rama:** `feature/market-data-health-monitoring`.  
**Base técnica:** diseño de Entrega 17 y auditoría del código existente.

## Decisión principal

La primera modalidad de ejecución será **LONG Spot con USDT**, inicialmente y exclusivamente en **paper trading**. La arquitectura debe preservar la posibilidad de ampliar modalidades más adelante sin simular capacidades que todavía no existen.

### Alcance permitido

- Compra y venta simulada de activos Spot con saldo virtual USDT.
- Sin apalancamiento, préstamo, margen ni custodia.
- Solo se permitirá LONG en el flujo que eventualmente pueda crear fills.
- SHORT queda bloqueado para ejecución y simulación de fills.
- El análisis estadístico de señales SHORT puede existir como investigación, pero no puede producir una orden ejecutable ni una posición.
- No se conectarán claves privadas ni endpoints autenticados de exchanges.
- El feed Binance Spot seguirá siendo público, de solo lectura y desactivado por defecto hasta validar su operación.

## Principios obligatorios del bot

1. **Capital primero:** preservar capital y evitar pérdidas no controladas tiene prioridad sobre la frecuencia de operaciones.
2. **No operar es una decisión válida:** si faltan datos, liquidez, reglas de mercado, política de riesgo o consistencia contable, el bot debe abstenerse.
3. **Riesgo centralizado:** ninguna estrategia puede omitir ni modificar los controles globales.
4. **Trazabilidad:** cada decisión debe conservar datos de entrada, versión de estrategia, versión de política y motivo.
5. **Idempotencia y atomicidad:** no duplicar fills, asientos, reservas ni transiciones ante reintentos o concurrencia.
6. **Separación de responsabilidades:** señal, evaluación, autorización, reserva, fill, contabilidad y valoración son etapas diferentes.
7. **Aprendizaje controlado:** modelos adaptativos no podrán desplegar cambios automáticamente en estrategias activas; requieren validación fuera de muestra, costes incluidos y aprobación explícita.
8. **Fail closed:** errores, precios obsoletos, discrepancias contables o estados ambiguos bloquean nuevas operaciones.

## Decisiones de riesgo

- Los límites actuales de 1% de riesgo por operación y 10% de exposición agregada son provisionales. No se consideran aprobados ni deben convertirse en autorización de ejecución por el solo hecho de existir en código.
- Antes de habilitar fills se definirá una política versionada con límites por operación, exposición total, pérdida diaria, drawdown, concentración por activo, costes y condiciones de parada.
- La política debe tener pruebas de límites, fronteras y concurrencia.
- La parada de emergencia bloquea entradas nuevas, cancela órdenes simuladas pendientes de acuerdo con reglas explícitas, conserva las posiciones visibles y exige reanudación explícita.

## Orden de implementación

### Fase 17A — fundamento contable, sin fills

- Ampliar el ledger con tipos de movimientos paper firmados, referencias e idempotencia.
- Separar efectivo contable, reservas, valor de posiciones y equity estimado.
- Definir migraciones compatibles con carteras ya existentes.
- Mantener la apertura/cierre legacy de posiciones fuera de cualquier flujo ejecutable hasta que tenga precio de fill y contabilidad completa.
- Mejorar conciliación sin reparar automáticamente datos.

### Fase 17B — reservas y reglas Spot

- Crear reservas de efectivo para órdenes LONG pendientes, sin contabilizarlas como gasto.
- Liberar o consumir cada reserva una sola vez.
- Incorporar filtros verificados por símbolo: tick size, step size y min notional.
- Incorporar costes y slippage desde una política interna versionada.

### Fase 17C — fills paper y liquidación contable

- Solo LONG Spot.
- Compra: débito de notional y comisión.
- Venta: crédito de proceeds y comisión.
- Guardar fills inmutables y asignación de comisiones.
- Calcular P&L realizado desde fills.
- La transición de orden, fill, posición, ledger, reserva y auditoría debe ser atómica.
- Primera versión: fills completos o no fill; no parciales hasta disponer de pruebas específicas.

### Fase 17D — valoración y control de cartera

- Valor de mercado LONG basado en bid fresco.
- Equity estimado separado del efectivo disponible.
- P&L no realizado separado del realizado.
- Riesgo calculado sobre equity definido por política, con valoración conservadora y marca temporal.
- Conciliación de fills, cantidades, comisiones, P&L, reservas y ledger.

### Fase posterior — inteligencia y automatización

- Backtesting reproducible con costes, slippage y datos sin sesgo de anticipación.
- Validación fuera de muestra y walk-forward.
- Comparación con benchmarks y control de sobreajuste.
- Despliegue gradual de estrategias y monitorización de degradación.
- Ningún aprendizaje automático tendrá autoridad para saltarse controles de riesgo.

## Criterios de bloqueo

No habilitar fills si se cumple cualquiera de estas condiciones:

- política de riesgo no aprobada/versionada;
- precio ausente, obsoleto o inválido;
- reglas de mercado desconocidas;
- reserva no confirmada;
- saldo disponible insuficiente;
- SHORT en cualquier flujo de ejecución;
- error o discrepancia de conciliación;
- reintento no idempotente o carrera no cubierta por pruebas;
- cálculo de comisiones/P&L no reproducible.

## Estado actual

Esta decisión aprueba el alcance arquitectónico y el orden de trabajo. **No habilita ejecución, no crea fills y no convierte el sistema en un bot operativo.** La Entrega 17 continúa como implementación por fases, comenzando por 17A. Cada fase debe pasar CI con SQLite y PostgreSQL 16 antes de avanzar.
