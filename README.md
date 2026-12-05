# Trading Inteligente

Proyecto de una aplicación Android conectada a un backend y a un motor de análisis/trading desarrollado en Python y ejecutado en un servidor independiente.

## Estado actual

**Fundamentos iniciales en desarrollo.** El repositorio contiene una API FastAPI, un esqueleto del motor Python, una cartera virtual persistente, un registro inicial de posiciones paper y un cálculo informativo de riesgo que obtiene saldo y exposición desde PostgreSQL/SQLite. GitHub Actions valida migraciones y pruebas contra PostgreSQL 16.

Se incorporó un servicio interno transaccional que revalida el riesgo y abre/cierra registros de posiciones paper con auditoría e idempotencia. También existe un registro interno de intenciones MARKET/LIMIT (`AWAITING_PRICE`) con cancelación local e idempotencia. Estas intenciones no están autorizadas, no reservan exposición y no se ejecutan. Ninguno de estos servicios tiene endpoints públicos ni está conectado al motor. El saldo disponible del libro se usa como proxy de equity; no incorpora valoración a mercado ni P&L no realizado. El endpoint de cálculo de riesgo sigue siendo informativo.

Se añadió validación/persistencia de cotizaciones Binance Spot y un adaptador WebSocket público. La entrega 14 conecta ese adaptador al ciclo de vida de FastAPI de forma opcional: `MARKET_DATA_ENABLED=false` por defecto y `MARKET_DATA_SYMBOLS` obligatorio si se activa. `GET /api/v1/market-data/status` expone métricas del feed. La entrega 15 añade `GET /api/v1/market-data/health`, un diagnóstico de frescura por símbolo. El feed aún no se ha verificado con conexión real y no está conectado a órdenes, riesgo ni fills. La entrega 16 añade una evaluación previa interna e idempotente de órdenes paper, pero no un motor de ejecución: no crea fills, posiciones, reservas de exposición ni movimientos contables. Todavía no existe una aplicación Android funcional ni estrategia operativa. El sistema continúa en modo seguro: no opera con dinero real ni envía órdenes a exchanges.

La migración y las pruebas del guard transaccional interno pasaron en GitHub Actions run [#118](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47458331105), contra SQLite y PostgreSQL 16 en CI. La entrega 14 está incorporada en `main` y validada en GitHub Actions run [#168](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47467592204), incluida la suite PostgreSQL 16. Las entregas 15 y 16 están en el PR [#1](https://github.com/marketingfria/Trading-Inteligente/pull/1), todavía abierto, en borrador y sin fusionar. La Entrega 16 quedó validada en GitHub Actions [run #195](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47471370610) para el commit de código correspondiente. La evaluación permanece bloqueada por política de riesgo no aprobada y no ejecuta órdenes. Consulta el [estado detallado de implementación](docs/ESTADO_IMPLEMENTACION.md) y el [manual del backend](backend/README.md).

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
