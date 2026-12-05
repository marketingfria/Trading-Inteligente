# Trading Inteligente

Proyecto de una aplicación Android conectada a un motor de análisis y trading desarrollado en Python y ejecutado en un servidor independiente.

## Estado del proyecto

**Etapa actual: fundamentos iniciales implementados.** El repositorio contiene una API FastAPI inicial, un esqueleto del motor Python, una cartera virtual temporal de demostración y un cálculo informativo de tamaño de posición. Todavía no existe una aplicación Android funcional, conexión a mercado, base de datos ni ejecución de operaciones. La documentación define el alcance; no demuestra rentabilidad.

Consulta el [estado detallado de implementación](docs/ESTADO_IMPLEMENTACION.md). El saldo inicial de demostración es 1000 USDT por defecto y se puede configurar al crear la cartera.

## Decisiones principales

- Proyecto independiente de Dinero Inteligente.
- Aplicación inicial para Android, con interfaz oscura, minimalista y acentos vibrantes.
- Motor Python y backend independientes de la aplicación móvil.
- Mercado inicial propuesto: criptomonedas.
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

El informe maestro es la autoridad técnica; el catálogo es la autoridad funcional; el informe de estructura describe el repositorio; y DECISIONES_TECNICAS.md registra decisiones transversales. Ninguna característica documentada se considera implementada sin código integrado y pruebas.
