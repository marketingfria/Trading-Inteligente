# Trading Inteligente

Proyecto de una aplicación Android conectada a un backend y a un motor de análisis/trading desarrollado en Python y ejecutado en un servidor independiente.

## Estado actual

**Fundamentos de backend y seguridad paper en desarrollo.** La rama `feature/market-data-health-monitoring` contiene las entregas 15–17B: monitorización de salud/frescura del feed; evaluación previa de órdenes; libro contable virtual y conciliación; políticas de costes versionadas; reservas de efectivo paper; captura y validación de reglas Binance Spot; y evaluación/evidencia dinámica para `PERCENT_PRICE`.

Las reservas son límites contables de efectivo para intenciones LIMIT LONG simuladas. Se crean con snapshots de costes y reglas de mercado, idempotencia, bloqueos transaccionales y evidencia inmutable. Las cancelaciones liberan la reserva y registran la auditoría en una transacción. Los movimientos del ledger y las lecturas que calculan efectivo disponible fallan de forma cerrada ante inconsistencias detectadas. Las pruebas recientes cubren concurrencia, corrupción del ledger, reservas incompatibles y respuestas HTTP `409` sin movimientos contables indebidos.

**Estado de integración:** estas entregas siguen en el PR [#1](https://github.com/marketingfria/Trading-Inteligente/pull/1), que permanece abierto, en borrador y sin fusionar. GitHub Actions [run #390](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47655798400) terminó `success` para el commit `39360290522c1fac52b339001ce2e3635445cd91`; [run #391](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47657160289) terminó `success` para el SHA más reciente comprobado, `f2a3c0fa43048c494203e4d6640daa0981ed829a`. Ambos validaron instalación, migraciones SQLite y PostgreSQL 16, y la suite completa contra PostgreSQL.

**Límites funcionales y de seguridad:** la evaluación de órdenes continúa bloqueada por la política de riesgo no aprobada. Las reservas no son fills ni órdenes enviadas a Binance. No existe todavía un motor de matching integrado, P&L completo de posiciones, estrategia operativa validada ni aplicación Android funcional. El feed público está desactivado por defecto y las pruebas automatizadas no certifican conectividad real. El sistema continúa en paper-only: no usa claves privadas, no envía órdenes a exchanges y no opera con dinero real. Consulta el [estado detallado de implementación](docs/ESTADO_IMPLEMENTACION.md), el [informe maestro](docs/INFORME_MAESTRO_TRADING_INTELIGENTE.md) y el [manual del backend](backend/README.md).

## Decisiones principales

- Proyecto independiente de Dinero Inteligente.
- Aplicación inicial para Android, con interfaz oscura, minimalista y acentos vibrantes.
- Motor Python y backend independientes de la aplicación móvil.
- Mercado inicial: criptomonedas.
- Integración inicial propuesta: Binance para datos públicos de mercado.
- Datos reales de mercado, inicialmente en modo de solo lectura.
- Primera operativa: saldo virtual y paper trading, sin dinero real.
- Operaciones reales fuera del alcance inicial y deshabilitadas.
- Gestión de riesgo centralizada, límites duros, trazabilidad y parada de emergencia.
- El bot puede decidir no operar; preservar capital prima sobre la frecuencia.

## Documentación principal

- [Catálogo de características y ejemplos](docs/CARACTERISTICAS_Y_EJEMPLOS.md).
- [Informe maestro del proyecto](docs/INFORME_MAESTRO_TRADING_INTELIGENTE.md).
- [Informe de estructura del proyecto](docs/INFORME_ESTRUCTURA_PROYECTO.md).
- [Registro de decisiones técnicas](docs/DECISIONES_TECNICAS.md).
- [Estado de implementación](docs/ESTADO_IMPLEMENTACION.md).

## Orden de desarrollo

1. Fundamentos del repositorio, backend mínimo, contratos y aplicación Android base.
2. Datos de mercado reales en solo lectura y validación de calidad.
3. Indicadores, análisis y señales explicables.
4. Gestión de riesgo, cartera virtual y simulador de ejecución.
5. Backtesting reproducible con costes.
6. Paper trading prolongado, auditoría y monitorización.
7. Evaluación independiente de una posible fase real; nunca se habilita automáticamente.

## Principios no negociables

- Ninguna estrategia puede saltarse los controles de riesgo.
- Datos atrasados o inconsistentes bloquean nuevas operaciones.
- Los resultados incluyen comisiones y deslizamiento.
- Toda decisión debe poder auditarse.
- No se prometen ganancias ni se declara rentable una estrategia sin evidencia reproducible fuera de muestra.
- No se guardan secretos ni claves API en el código fuente.
- No marcar funciones como terminadas hasta implementarlas, integrarlas y probarlas.

## Gobierno documental

El informe maestro es la autoridad técnica; el catálogo es la autoridad funcional; el informe de estructura describe el repositorio; y `DECISIONES_TECNICAS.md` registra decisiones transversales. Ninguna característica documentada se considera implementada sin código integrado y pruebas.

### Guard transaccional interno

El servicio interno de posiciones serializa aperturas/cierres mediante bloqueo de la fila de cartera, deriva saldo y exposición desde la base de datos, aplica el cálculo central de riesgo y registra posición más auditoría en la misma transacción. No habilita ejecución de órdenes ni trading real. Consulta `docs/ESTADO_IMPLEMENTACION.md` para el estado de CI y los límites exactos.

El registro de órdenes paper conserva intenciones y evaluaciones previas auditables. La Entrega 16 evalúa precios y registra bloqueos, pero no simula ejecuciones: sin política de riesgo aprobada, reglas de mercado, matching, validación al fill, reserva transaccional y contabilidad completa, no se crean operaciones desde órdenes.
