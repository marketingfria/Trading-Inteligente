# Trading Inteligente

Proyecto de una aplicación Android conectada a un motor de análisis y trading desarrollado en Python y ejecutado en un servidor independiente.

## Estado del proyecto

**Etapa actual: especificación y preparación de la primera versión.** Este repositorio contiene el informe maestro que reúne la visión, alcance, arquitectura propuesta, seguridad, gestión de riesgo, simulación, validación y plan de desarrollo. La documentación describe el diseño previsto; no significa que los módulos estén implementados ni que exista rentabilidad demostrada.

## Decisiones principales

- Aplicación inicial para Android.
- Motor Python y backend independientes de la aplicación móvil.
- Mercado inicial propuesto: criptomonedas.
- Integración inicial propuesta: Binance para datos públicos de mercado.
- Datos reales de mercado, inicialmente en modo de solo lectura.
- Primera operativa: saldo virtual y paper trading, sin dinero real.
- Después: validación prolongada y cuenta demo.
- Operaciones reales: fuera del alcance inicial, deshabilitadas por defecto y sujetas a autorización explícita y revisión de seguridad.
- Gestión de riesgo centralizada, límites duros, trazabilidad y parada de emergencia.

## Documentación principal

- [Informe maestro del proyecto](docs/INFORME_MAESTRO_TRADING_INTELIGENTE.md): especificación de producto y arquitectura, pantallas, módulos, datos, estrategias, gestión de riesgo, simulación, backtesting, seguridad, API y fases de desarrollo.

## Orden de desarrollo previsto

1. Fundamentos: estructura, backend mínimo, API, modelo de datos y aplicación Android.
2. Datos de mercado reales de solo lectura y validación de calidad.
3. Indicadores, análisis y señales explicables.
4. Gestión de riesgo y simulador de operaciones.
5. Backtesting reproducible y laboratorio de estrategias.
6. Estabilidad, auditoría y paper trading prolongado.
7. Evaluación independiente de una posible fase real; nunca se habilita automáticamente.

## Principios no negociables

- El bot puede y debe abstenerse de operar.
- Ninguna estrategia puede saltarse los controles de riesgo.
- Datos atrasados o inconsistentes bloquean nuevas operaciones.
- Los resultados incluyen comisiones y deslizamiento.
- Toda decisión debe poder auditarse.
- No se prometen ganancias ni se declara rentable una estrategia sin evidencia reproducible fuera de muestra.
- No se guardan secretos ni claves API en el código fuente.

## Próximo paso

Construir la estructura mínima ejecutable del proyecto y verificar cada componente con pruebas antes de declararlo terminado.
