# Trading Inteligente

Proyecto de una aplicación Android conectada a un motor de análisis y trading desarrollado en Python y ejecutado en un servidor independiente.

## Estado del proyecto

**Etapa actual: especificación y preparación de la primera versión.** La documentación define el producto y la arquitectura prevista; no significa que los módulos estén implementados ni que exista rentabilidad demostrada.

## Decisiones principales

- Proyecto independiente de Dinero Inteligente.
- Aplicación inicial para Android, con interfaz oscura, minimalista y acentos vibrantes.
- Motor Python y backend independientes de la aplicación móvil.
- Mercado inicial propuesto: criptomonedas.
- Integración inicial propuesta: Binance para datos públicos de mercado.
- Datos reales de mercado, inicialmente en modo de solo lectura.
- Primera operativa: saldo virtual y paper trading, sin dinero real.
- Después: validación prolongada y posible cuenta demo.
- Operaciones reales: fuera del alcance inicial, deshabilitadas por defecto y sujetas a autorización explícita y revisión de seguridad.
- Gestión de riesgo centralizada, límites duros, trazabilidad y parada de emergencia.
- El bot puede decidir no operar; preservar capital prima sobre la frecuencia.

## Documentación principal

- [Catálogo completo de características y ejemplos](docs/CARACTERISTICAS_Y_EJEMPLOS.md): pantallas, funciones, estados, ejemplos de uso, arquitectura, seguridad y etapas.
- [Informe maestro del proyecto](docs/INFORME_MAESTRO_TRADING_INTELIGENTE.md): especificación de producto y arquitectura, módulos, datos, estrategias, gestión de riesgo, simulación, backtesting, seguridad, API y plan de desarrollo.\n- [Informe de estructura del proyecto](docs/INFORME_ESTRUCTURA_PROYECTO.md): inventario documental verificado, arquitectura propuesta, responsabilidades de módulos y plan de construcción.
- [Registro de decisiones técnicas](docs/DECISIONES_TECNICAS.md): decisiones transversales oficiales, orden de desarrollo y reglas de control.

## Orden de desarrollo previsto

1. Fundamentos: estructura, backend mínimo, API, modelo de datos y aplicación Android.
2. Datos de mercado reales de solo lectura y validación de calidad.
3. Indicadores, análisis y señales explicables.
4. Gestión de riesgo y simulador de operaciones.
5. Backtesting reproducible y laboratorio de estrategias.
6. Estabilidad, auditoría y paper trading prolongado.
7. Evaluación independiente de una posible fase real; nunca se habilita automáticamente.

## Principios no negociables

- Ninguna estrategia puede saltarse los controles de riesgo.
- Datos atrasados o inconsistentes bloquean nuevas operaciones.
- Los resultados incluyen comisiones y deslizamiento.
- Toda decisión debe poder auditarse.
- No se prometen ganancias ni se declara rentable una estrategia sin evidencia reproducible fuera de muestra.
- No se guardan secretos ni claves API en el código fuente.
- No marcar funciones como terminadas hasta implementarlas, probarlas y conectarlas a la interfaz.

## Próximo paso

Construir la estructura mínima ejecutable del proyecto y verificar cada componente con pruebas antes de declararlo terminado.


## Gobierno de la documentación

Los cuatro documentos de `docs/` tienen responsabilidades complementarias. El informe maestro es la autoridad técnica; el catálogo es la autoridad funcional; el informe de estructura describe el estado real del repositorio; y `DECISIONES_TECNICAS.md` registra decisiones transversales. Ninguna característica documentada se considera implementada sin código integrado y pruebas.
