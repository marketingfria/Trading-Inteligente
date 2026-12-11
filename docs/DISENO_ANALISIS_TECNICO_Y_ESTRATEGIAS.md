# Diseño de análisis técnico y estrategias — Trading Inteligente

**Estado:** primera ampliación de indicadores implementada; diseño restante pendiente  
**Alcance actual:** Android local + motor Python portable, solo PAPER informativo  
**Principio:** primero validar datos, cálculos y persistencia; después evaluar estrategias; nunca inferir autorización de ejecución.

## 1. Estado real del código

Ya implementado:
- Adquisición pública y de solo lectura de velas Binance Spot OHLCV.
- Validación estricta de esquema, precios/volumen, velas cerradas, tiempos, continuidad y ausencia de huecos.
- Persistencia local del último análisis por proveedor, símbolo e intervalo.
- Cálculo determinista con Decimal de RSI Wilder 14, EMA 12/26/50/200, MACD 12/26/9 e histograma, y ATR Wilder 14.
- EMA50/EMA200 usan semilla SMA y solo producen valor al completar su periodo; antes se persisten como NULL y Android los muestra como «Calentando».
- ATR14 usa True Range y suavizado Wilder; requiere 15 cierres para formar sus 14 rangos iniciales.
- El resultado no incluye recomendación y mantiene strategy_evaluation_enabled=False y execution_authorized=False.

Todavía no implementado:
- ADX, Bandas de Bollinger y VWAP.
- Métricas de volumen/ruptura y clasificación de régimen.
- Confirmación multitemporal.
- Selector y evaluación de estrategias.
- Backtesting y validación fuera de muestra.

## 2. Reglas generales de cálculo

1. Consumir exclusivamente ValidatedDataset con velas cerradas, ordenadas y continuas.
2. Mantener Decimal de extremo a extremo; no convertir precios/volúmenes a float.
3. Definir explícitamente el periodo, método de suavizado, semilla y número de velas de calentamiento de cada indicador.
4. No presentar valores como disponibles hasta completar el calentamiento requerido.
5. No rellenar huecos, interpolar velas ni reutilizar resultados de otro símbolo o intervalo.
6. Recalcular y validar el dataset en el límite del cálculo, como hace hoy calculate_technical_indicators.
7. Mantener salidas descriptivas; un indicador aislado no es una señal de compra o venta.
8. Versionar el contrato/esquema del análisis al ampliar columnas persistidas; diseñar migración SQLite Android compatible y pruebas de migración antes de integrar la UI.

## 3. Indicadores por fases

### Fase A — Tendencia y volatilidad

- EMA 50 y EMA 200: misma definición EMA ya utilizada, semilla SMA inicial. La salida permanece null hasta completar el periodo.
- ATR 14: True Range por vela = máximo de (high-low), abs(high-cierre anterior), abs(low-cierre anterior); Wilder smoothing con inicialización SMA de 14 TR.
- ADX 14: calcular +DM/-DM, True Range, suavizados Wilder, +DI/-DI, DX y ADX; documentar semilla y calentamiento completo. No publicar ADX antes de disponer de suficientes observaciones para estabilizar la cadena de suavizados.
- El mínimo de velas debe derivarse del mayor calentamiento real, no fijarse arbitrariamente en 34. Para EMA 200, 200 velas son el mínimo matemático para producir un primer valor; la estabilidad requiere más historial. Propuesta inicial de adquisición: hasta 500 velas permitidas por el proveedor, con un umbral de calentamiento más exigente documentado y probado antes de activar la salida.

### Fase B — Contexto de precio y volumen

- Bollinger 20, desviación estándar poblacional o muestral elegida explícitamente y fijada en contrato; bandas superior/media/inferior.
- VWAP calculado sobre el conjunto/ventana temporal claramente definido. No llamar VWAP a un promedio de cierres; usar precio típico ponderado por volumen y definir reinicio de sesión/ventana.
- Volumen: media y relación de volumen contra ventana histórica; evitar calificar una ruptura con volumen sin definir comparación y disponibilidad.
- Métricas de ruptura: niveles de máximos/mínimos de velas anteriores, excluyendo la vela que se evalúa para evitar sesgo retrospectivo.

### Fase C — Régimen de mercado

Clasificador descriptivo, no predictor:
- Tendencia alcista/bajista: combinación coherente de estructura EMA y fuerza direccional ADX.
- Lateral: baja fuerza direccional y rango/volatilidad compatibles.
- Ruptura potencial: precio fuera de rango previo con confirmación de volumen; debe permanecer como estado provisional hasta cierre de vela.
- Indeterminado: datos insuficientes, indicadores en calentamiento, señales contradictorias o frescura vencida.

El clasificador debe devolver razones y métricas que justifican el estado. Si hay contradicción o falta de datos, abstenerse y devolver INDETERMINATE.

### Fase D — Confirmación multitemporal

- Cada intervalo se descarga, valida y persiste de forma independiente.
- No mezclar velas ni indicadores de distintos intervalos en un mismo cálculo.
- La estrategia define qué intervalo es contexto y cuál es disparador; la vela de cada intervalo debe estar cerrada.
- Si falta un intervalo, está desactualizado o sus cierres no son temporalmente coherentes, bloquear la evaluación.
- Evitar look-ahead: una vela superior solo está disponible después de su cierre real.

## 4. Estrategias a investigar primero

### Seguimiento de tendencia
Combinar régimen tendencial, estructura EMA, fuerza ADX y confirmación de momentum. Evitar operar en régimen lateral o indeterminado. Los umbrales no se fijan por intuición: deben ser parámetros explícitos, versionados y evaluados fuera de muestra.

### Reversión a la media
Evaluar desviación respecto a media/bandas, RSI y contexto de régimen. Bloquear si existe tendencia fuerte contraria o si la volatilidad/datos no permiten una hipótesis estadística razonable.

Más adelante se podrán estudiar rupturas y rangos, pero no se implementarán a la vez que las dos primeras. Cada estrategia tendrá contrato de entrada, salida, invalidación, costes, deslizamiento, horizonte, parámetros y motivos de abstención.

## 5. Evaluación y backtesting — requisitos obligatorios

- Separación cronológica train/validation/test; nunca partición aleatoria de series temporales.
- Walk-forward y periodo fuera de muestra.
- Incluir comisiones, spread y deslizamiento; no usar fills ideales por defecto.
- Medir expectancy, drawdown máximo, profit factor, win rate, exposición, rotación y número de operaciones.
- Controlar sesgo de supervivencia, look-ahead y sobreajuste de parámetros.
- Comparar contra baseline pasivo y estrategia sin operar.
- Registrar versión de datos, indicadores, estrategia y parámetros para reproducibilidad.
- Resultados históricos no garantizan resultados futuros.

## 6. Contrato de salida y seguridad

Mientras esta fase sea informativa:
- No crear órdenes, reservas, fills, posiciones ni movimientos contables.
- No producir una recomendación accionable ni llamar a endpoints privados.
- Mantener execution_authorized=False.
- Mantener strategy_evaluation_enabled=False hasta que exista contrato de estrategia y pruebas aprobadas; al habilitar evaluación, será solo PAPER y no ejecución.
- La ausencia de datos o cualquier error debe bloquear el resultado, nunca sustituir datos ni inventar valores.

## 7. Secuencia de implementación

1. Auditar límites de adquisición, manifest, almacenamiento y migraciones para 200–500 velas.
2. Diseñar y probar EMA 50/200 y ATR 14 como primer incremento pequeño.
3. Diseñar ADX 14 con pruebas de calentamiento y casos límite.
4. Extender persistencia SQLite mediante migración compatible y pruebas de lectura de versiones anteriores.
5. Incorporar Bollinger, VWAP y volumen en incrementos separados.
6. Implementar régimen descriptivo y luego confirmación multitemporal.
7. Definir contratos de estrategia; empezar por tendencia y reversión a la media.
8. Implementar backtesting y validación fuera de muestra antes de exponer resultados en la app.

Cada incremento debe pasar pruebas Python, migraciones y compilación Android. No instalar otra APK sin autorización expresa.


## 8. Auditoría de límites y puntos de integración existentes

La inspección del código confirma:
- fetch_public_ohlcv acepta entre 34 y 500 velas; el parser de respuesta admite hasta 1000.
- calculate_technical_indicators exige actualmente 34 velas por el calentamiento de MACD, sin EMA 200.
- La tabla SQLite market_analysis_latest admite bar_count entre 34 y 500, pero solo tiene columnas para RSI 14, EMA 12/26 y MACD.
- SQLite local está en migración v8. La ampliación de indicadores persistidos necesita una nueva migración aditiva (v9 o la siguiente disponible), sin reescribir migraciones ya aplicadas.
- La función Python de Android tiene limit=100 por defecto y MainActivity.kt solicita explícitamente 100 velas y lo muestra en el botón. Para EMA 200, la integración Android deberá solicitar una ventana mayor, dentro del límite soportado, y reflejarla en el texto de UI.
- La prueba actual de indicadores usa datasets de 33/40 velas; deberán añadirse casos 199/200 y 500, además de pruebas de migración desde bases v8 existentes.

No se ha cambiado código de ejecución durante esta auditoría. El siguiente cambio de implementación debe coordinar cálculo, persistencia, migración y tamaño de ventana Android en un mismo incremento controlado; no basta con añadir la fórmula EMA 200 al módulo Python.



## 9. Primera ampliación implementada: EMA50/EMA200 y ATR14

En la rama `feature/platform-neutral-domain-contracts` se incorporó el primer incremento coordinado:

- `technical_indicators.py` calcula EMA50 y EMA200 con la misma definición EMA y semilla SMA existente. Con menos de 50/200 velas, respectivamente, devuelve `null`; no usa cero ni arrastra un valor anterior.
- ATR14 usa True Range con el cierre anterior y suavizado Wilder inicializado con la media simple de los primeros 14 rangos.
- La migración SQLite v9 añade tres columnas nullable (`ema_50`, `ema_200`, `atr_14`) mediante `ALTER TABLE`; no modifica las migraciones 1–8 ni elimina los análisis previos.
- El almacén valida que ATR sea finito y no negativo y conserva NULL cuando una EMA aún está en calentamiento.
- Android solicita 500 velas cerradas y muestra EMA50, EMA200 y ATR14 junto a los indicadores existentes. El valor EMA200 que aparece justo al alcanzar 200 velas es su semilla SMA; las observaciones posteriores actualizan la EMA recursivamente. No debe interpretarse como una garantía de estabilidad estadística.
- Antes del primer snapshot de solo lectura, Android ejecuta `prepare_local_database`: migra una base existente por la cadena normal y no crea una base si todavía no existe. Así se conserva la lectura fail-closed y se evita que una base v8 instalada anteriormente quede bloqueada al actualizar a v9.
- Se añadieron pruebas de límites 199/200/500 velas, ATR en serie determinista, persistencia de los tres campos, migración aditiva v8→v9 conservando datos y preparación de base en el arranque.

Este incremento no añade ADX, Bollinger, VWAP, clasificación de régimen, estrategias ni backtesting. Tampoco crea señales, órdenes, reservas, fills, posiciones o autorización de ejecución. La validación CI del commit final debe completarse antes de considerar consolidado este bloque.
