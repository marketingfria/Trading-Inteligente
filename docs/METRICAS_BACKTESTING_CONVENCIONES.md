# Convenciones de métricas del backtesting

**Estado:** implementado en `engine/trading_engine/metrics.py`.  
**Ámbito:** cálculo offline sobre `BacktestResult`; no autoriza órdenes ni evalúa rentabilidad futura.

## Retornos por periodo

- Se calcula un retorno simple por barra: el primer valor compara la primera equity al cierre con el capital inicial; los siguientes comparan cierres consecutivos.
- La frecuencia anualizada no se infiere: el llamador debe proporcionar `periods_per_year` según el intervalo y calendario de mercado usados.
- La tasa libre de riesgo y la rentabilidad mínima aceptable (MAR) se expresan por periodo, como `Decimal`, y quedan incluidas en el objeto de métricas.
- No se convierten retornos a logarítmicos ni se rellenan barras ausentes.

## Sharpe

`mean(period_return - risk_free_rate) / sample_standard_deviation(excess_returns) * sqrt(periods_per_year)`

- Usa desviación estándar muestral (denominador n-1).
- Se informa `INSUFFICIENT_OBSERVATIONS` por debajo del mínimo configurado.
- Si la desviación es cero, el ratio queda nulo con estado `ZERO_VOLATILITY`; no se informa infinito ni cero artificial.

## Sortino

`mean(period_return - MAR) / downside_deviation * sqrt(periods_per_year)`

- Downside deviation es la raíz del promedio, sobre todos los periodos, de `min(period_return - MAR, 0)^2`.
- Si no hay desviaciones por debajo del MAR, el ratio queda nulo con estado `NO_DOWNSIDE_DEVIATION`.
- La tasa libre de riesgo no sustituye al MAR en Sortino.

## Estadísticas por operación

- Un trade es un ciclo LONG completo BUY→SELL.
- El P&L neto incluye la comisión del BUY y la del SELL; spread y slippage ya están incorporados en los precios de fill, no se descuentan por segunda vez.
- Las posiciones abiertas se excluyen del conteo de trades cerrados, pero permanecen reflejadas en equity.
- Win rate = operaciones ganadoras / operaciones cerradas.
- Profit factor = suma de P&L netos positivos / valor absoluto de la suma de P&L netos negativos.
- Payoff = ganancia neta media / pérdida neta media absoluta.
- Si no hay operaciones perdedoras, profit factor y payoff quedan nulos; estado del profit factor: `NO_LOSING_TRADES`. No se presenta un infinito como ventaja.
- Si no hay operaciones cerradas, estado: `NO_CLOSED_TRADES`.

## Interpretación y límites

- Los mínimos de observaciones y operaciones se configuran explícitamente y se conservan en el resultado de métricas.
- Los ratios no son evidencia de rentabilidad futura y no corrigen sesgo de selección, overfitting, gaps, calidad de datos ni realismo del modelo de ejecución.
- La frecuencia anual debe corresponder al periodo real de las barras. Usar una frecuencia incorrecta distorsiona Sharpe y Sortino.
- La métrica no se conecta al backend, al ledger de cartera, a reservas, al feed ni a una API de exchange.


## Particiones cronológicas implementadas

El módulo `engine/trading_engine/validation.py` genera segmentos train, validation y test en orden temporal, sin barajar barras. Las fracciones train y validation son explícitas; test recibe el resto nominal.

- `purge_bars`: elimina barras al final del segmento anterior a cada frontera.
- `embargo_bars`: elimina barras al principio del segmento siguiente a cada frontera.
- Las barras excluidas se devuelven con sus timestamps para auditoría.
- Cada segmento genera su propio `ValidatedDataset` y SHA-256.
- Si las fracciones y márgenes dejan un segmento vacío o insuficiente, la función falla de forma explícita.

Esta separación por barras es una protección temporal básica. En estrategias con etiquetas o ventanas de características solapadas, los tamaños de purge/embargo deben derivarse del horizonte real de información; no se deben elegir arbitrariamente. El periodo test debe permanecer fuera de la selección de parámetros.


## Walk-forward rolling implementado

`build_walk_forward_plan` crea ventanas de entrenamiento de longitud fija y validaciones posteriores. El llamador declara `train_bars`, `validation_bars`, `step_bars`, `purge_bars` y `embargo_bars`; la función no optimiza parámetros ni ejecuta estrategias.

- Cada ventana conserva índices de origen, datasets validados y hashes de train, validation, ventana y plan.
- El holdout final debe separarse antes de llamar a la función; nunca se entrega al plan walk-forward.
- Purge elimina barras al final de train; embargo elimina barras entre el límite nominal y el comienzo de validation.
- Si `step_bars < validation_bars`, las ventanas de validación se solapan. No deben tratarse como muestras independientes al agregar resultados. Para ventanas no solapadas, usar un step al menos igual a validation_bars.
- La longitud de entrenamiento es fija (rolling), no expanding.
- El plan no elige la mejor configuración. Toda selección basada en varias ventanas sigue teniendo riesgo de sobreajuste por pruebas múltiples; registrar el número de configuraciones intentadas y limitar la búsqueda.
- Tras congelar la configuración usando solo train/validation, ejecutar una única evaluación final sobre el holdout reservado. No reajustar tras ver ese resultado.


## Evaluación agregada walk-forward implementada

El módulo `engine/trading_engine/walk_forward.py` agrega resultados `BacktestResult` ya calculados, uno por cada ventana del plan. No ejecuta estrategias ni selecciona parámetros.

- Exige correspondencia exacta entre cada resultado y el SHA-256 del dataset de validación de su ventana; faltantes, duplicados por orden incorrecto o resultados de otro tramo se rechazan.
- Informa retorno mediano, dispersión (desviación estándar poblacional), mínimo, máximo, proporción de ventanas positivas, drawdown mediano y peor drawdown.
- Conserva métricas y hashes por ventana y calcula un SHA-256 del informe agregado para reproducibilidad.
- La etiqueta `OVERLAPPING_VALIDATION_WINDOWS` prevalece cuando `step_bars < validation_bars`: los segmentos solapados no deben interpretarse como observaciones independientes ni como evidencia de tamaño muestral equivalente.
- Si no hay solapamiento pero hay menos de `minimum_windows`, el estado es `INSUFFICIENT_WINDOWS`; las estadísticas descriptivas se muestran, pero la muestra se marca insuficiente.
- `configuration_count` y `maximum_configurations` hacen visible y limitan el número declarado de configuraciones probadas. El contador debe incluir todos los intentos de la investigación; el módulo no puede detectar configuraciones ensayadas fuera de este proceso.
- Un resultado agregado no demuestra rentabilidad futura. La selección de una configuración debe concluirse sin consultar el holdout; después se realiza una única evaluación final sobre ese holdout, sin reajustes posteriores.


## Ejecutor walk-forward offline

`engine/trading_engine/walk_forward_runner.py` conecta el planificador, el simulador causal y el agregador sin tocar el backend ni el motor de producción.

- Crea una instancia nueva de estrategia por ventana y llama a `fit` exclusivamente con el dataset train de esa ventana.
- La estrategia ajustada recibe una sola barra cerrada cada vez y el estado booleano de posición; no recibe el dataset de validación completo ni barras futuras.
- Las señales deben estar fechadas al cierre de la barra y se ejecutan, como pronto, en el open de la barra siguiente.
- Cada ventana empieza con el mismo capital inicial y el mismo modelo de comisiones, spread y slippage; las posiciones no se liquidan artificialmente al final.
- El resultado de cada ventana se valida y agrega con el evaluador walk-forward existente. El holdout final sigue fuera del plan y fuera de este ejecutor.
- La interfaz es un contrato de código, no una sandbox de seguridad: las estrategias personalizadas deben revisarse para asegurar que no acceden a datos externos o a estado global con información futura.


## Estrategia de referencia sin optimización

`engine/trading_engine/reference_strategies.py` incorpora `TrainingMeanThresholdFactory`, una baseline determinista: calcula la media aritmética de los cierres del train y usa ese valor fijo como umbral de entrada/salida durante validation. No optimiza parámetros ni afirma rentabilidad. Sirve para probar el contrato de ajuste y ejecución, no como estrategia recomendada.

La suite del runner también comprueba que aumentar comisiones, spread y slippage no mejora el equity final en el escenario determinista de prueba, y que una posición abierta al final de validation permanece abierta en el resultado: no se inventa un cierre ni se cuenta como operación cerrada. La posición se reinicia en la siguiente ventana, que comienza con un ledger independiente y capital inicial declarado.
