# Nota de continuidad: rentabilidad neta y comparación de mercados

**Proyecto:** Trading Inteligente  
**Fecha:** 2026-12-13  
**Estado:** Decisión de diseño aprobada; pendiente de implementación y pruebas.

## Objetivo

Evitar que Trading Inteligente apruebe operaciones cuya ganancia potencial sea consumida por comisiones, spread o deslizamiento. La prioridad es preservar el capital virtual, validar datos y auditar las decisiones antes de considerar cualquier operación real.

## Alcance y arquitectura

- Mantener el desarrollo en modo **PAPER**.
- Arquitectura objetivo del producto: aplicación Android + motor Python integrado/local + SQLite.
- No introducir un servidor remoto obligatorio para esta funcionalidad.
- No habilitar órdenes reales, retiros, claves privadas ni ejecución con dinero real.
- Binance Spot será el primer mercado de referencia, pero el cálculo de costes debe ser independiente del exchange para permitir incorporar otros proveedores en el futuro.

## Mercados iniciales

Comparar inicialmente estos pares:

- BTC/USDT
- ETH/USDT
- SOL/USDT

La arquitectura debe permitir ampliar la búsqueda a otros pares Spot, siempre que superen filtros de calidad y disponibilidad de datos, liquidez y costes. No asumir que una moneda es mejor por tener mayor volatilidad o popularidad.

## Cálculo obligatorio antes de aprobar una operación

El motor debe estimar por separado:

1. Comisión de entrada.
2. Comisión de salida.
3. Spread.
4. Deslizamiento estimado de entrada y salida.
5. Otros costes aplicables, si existen.
6. Beneficio neto esperado.
7. Pérdida potencial incluyendo costes y relación entre beneficio y riesgo.

Fórmula conceptual:

**Beneficio neto esperado = resultado bruto esperado − comisiones − spread − deslizamiento − otros costes aplicables.**

Las comisiones deben determinarse según el símbolo, tipo de ejecución (Maker/Taker), tarifa efectiva de la cuenta y condiciones vigentes. No asumir descuento BNB: utilizar como referencia inicial la tarifa regular del 0,10 % por ejecución únicamente cuando corresponda y verificar las tarifas particulares antes de tratarlas como reales. Algunos pares o promociones pueden tener condiciones distintas.

La comisión se calcula sobre el activo/importe que corresponda a cada ejecución; no basta con restar siempre un porcentaje fijo del capital inicial. En simulaciones PAPER se debe modelar correctamente el activo recibido y la comisión aplicada.

## Política de decisión

- Aprobar una simulación únicamente si la ventaja neta estimada compensa los costes y supera los controles de riesgo.
- Rechazar oportunidades con beneficio neto insuficiente o datos poco fiables.
- Permitir explícitamente la decisión **WAIT / NO OPERAR** cuando ninguna oportunidad compense.
- No imponer una cuota diaria de operaciones.
- Registrar costes previstos y realizados en PAPER para medir el error de estimación y mejorar los modelos, sin modificar automáticamente las reglas de seguridad.

## Coordinación de agentes

Los seis agentes previstos mantienen estas responsabilidades:

1. Explorador: descubre activos y oportunidades que superen filtros iniciales.
2. Analista: evalúa tendencia, volumen, volatilidad y calidad de mercado.
3. Estratega: compara estrategias y estima resultados netos.
4. Gestor de riesgos: calcula exposición, tamaño de posición y pérdida potencial con costes.
5. Auditor: verifica datos y cálculos; puede bloquear una decisión.
6. Aprendiz: compara estimaciones con resultados PAPER y propone mejoras controladas.

El coordinador central integra los resultados y puede decidir WAIT. Ningún agente ejecuta órdenes por su cuenta.

## Ejemplo ilustrativo ya explicado

Con 100 USDT, comisión hipotética del 0,10 % en compra y 0,10 % en venta, y una subida de precio del 1 %, el beneficio neto aproximado antes de spread y deslizamiento es cercano a 0,80 USDT. Es un ejemplo matemático, no una predicción ni una recomendación de inversión.

Comparar BTC, ETH y SOL bajo la misma subida y los mismos costes produce resultados porcentuales similares; la diferencia real debe surgir de las condiciones observadas de cada mercado (liquidez, spread, deslizamiento, volatilidad, calidad de datos y estrategia).

## Próximos pasos

1. Mantener como prioridad inmediata la revisión pendiente de PR #4 y su CI; no fusionar sin validación completa ni autorización expresa.
2. Después, revisar el diseño del cálculo de costes y su integración con los contratos existentes del motor.
3. Añadir pruebas unitarias para comisiones de entrada/salida, Maker/Taker, tarifas específicas por símbolo, spread, deslizamiento, redondeos y escenarios donde el resultado neto sea negativo.
4. Crear la comparación multi-activo y conectarla progresivamente al coordinador PAPER.
5. Verificar que los registros SQLite permitan auditar cotizaciones, tarifas utilizadas, supuestos, decisión y resultado simulado.

**Regla permanente:** preservar capital, validar datos y auditar decisiones antes de operar. El modo real queda fuera del alcance de esta nota.
