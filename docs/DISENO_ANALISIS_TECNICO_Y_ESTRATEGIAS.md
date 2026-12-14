# Diseño de análisis técnico y estrategias — Trading Inteligente

**Estado:** indicadores técnicos, VWAP de sesión, volumen relativo y rango previo implementados; clasificación de régimen en diseño  
**Alcance actual:** Android local + motor Python portable, solo PAPER informativo  
**Principio:** primero validar datos, cálculos y persistencia; después evaluar estrategias; nunca inferir autorización de ejecución.

## 1. Estado real del código

Ya implementado:
- Adquisición pública y de solo lectura de velas Binance Spot OHLCV.
- Validación estricta de esquema, precios/volumen, velas cerradas, tiempos, continuidad y ausencia de huecos.
- Persistencia local del último análisis por proveedor, símbolo e intervalo.
- Cálculo determinista con Decimal de RSI Wilder 14, EMA 12/26/50/200, MACD 12/26/9 e histograma, ATR Wilder 14, ADX Wilder 14 con DI+/DI− y DX, y Bollinger 20/2.
- EMA50/EMA200 usan semilla SMA y solo producen valor al completar su periodo; antes se persisten como NULL y Android los muestra como «Calentando».
- ATR14 usa True Range y suavizado Wilder; requiere 15 cierres para formar sus 14 rangos iniciales.
- ADX14 usa movimientos direccionales exclusivos (+DM/−DM), True Range, sumas suavizadas Wilder, DI+/DI−, DX y una semilla ADX como SMA de 14 valores DX; el primer ADX aparece con 28 velas cerradas.
- VWAP técnico de sesión UTC se calcula con precio típico y volumen base, desde medianoche UTC hasta la última vela cerrada, en un dataset independiente de hasta 1439 velas. Su adquisición manual, persistencia v12 y presentación Android están conectadas.
- El resultado no incluye recomendación y mantiene strategy_evaluation_enabled=False y execution_authorized=False.

Todavía no implementado:
- Métricas de volumen relativo y rango/ruptura.
- Contexto estructurado y clasificación descriptiva de régimen de mercado.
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
- ADX 14: +DM = upMove cuando upMove supera downMove y es positivo; −DM = downMove cuando supera upMove y es positivo; si hay empate o ninguno es positivo, ambos valen cero. El TR y los tres movimientos se suman en las primeras 14 observaciones direccionales y después se suavizan con Wilder: suma previa − suma previa/14 + valor actual. DI+/DI− = 100 × DM suavizado / TR suavizado. DX = 100 × abs(DI+ − DI−)/(DI+ + DI−); si el denominador es cero, DX=0. ADX inicial = SMA de los primeros 14 DX y luego Wilder smoothing. DI+/DI−/DX aparecen tras 15 velas; el primer ADX tras 28. No usar umbrales de ADX para operar: en esta fase solo se presentan métricas descriptivas.
- El mínimo de velas debe derivarse del mayor calentamiento real, no fijarse arbitrariamente en 34. Para EMA 200, 200 velas son el mínimo matemático para producir un primer valor; la estabilidad requiere más historial. Propuesta inicial de adquisición: hasta 500 velas permitidas por el proveedor, con un umbral de calentamiento más exigente documentado y probado antes de activar la salida.

### Fase B — Contexto de precio y volumen

- Bollinger 20/2 ya está implementado con desviación estándar poblacional y Decimal.
- VWAP diario de sesión UTC ya está implementado y conectado a persistencia v12, snapshot y acción manual Android. No se mezcla con la ventana de 500 velas.
- Pendiente: volumen medio y relativo de la última vela frente a las 20 velas cerradas anteriores; la vela evaluada se excluye de la línea base.
- Pendiente: rango previo de máximos/mínimos de 20 velas, también excluyendo la vela evaluada, para medir cierre fuera del rango sin look-ahead.

### Fase C — Régimen de mercado

La primera entrega será un contexto estructurado, no una etiqueta predictiva. Separará estructura EMA, presión direccional DI+/DI−, fuerza ADX, volatilidad normalizada y posición respecto al rango previo. No se fijarán umbrales de ADX, ATR%, ancho Bollinger ni volumen relativo por intuición.

Hasta calibrar umbrales con datos históricos y validación fuera de muestra, el régimen global será INDETERMINATE; se podrán mostrar componentes como sesgo estructural alcista/bajista/mixto y ruptura candidata, siempre con razones y métricas. Si falta un indicador, hay contradicción o los datos están stale, se abstiene. Una ruptura solo se considera después del cierre de la vela evaluada.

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

1. **Completado:** adquisición pública OHLCV, validación de velas cerradas y ventana técnica de hasta 500 barras.
2. **Completado:** EMA50/EMA200 y ATR14, con calentamiento explícito.
3. **Completado:** ADX14, DI+/DI− y DX, con casos límite.
4. **Completado:** persistencia local aditiva v9–v11 para EMA/ATR, ADX y Bollinger; VWAP usa tabla separada v12.
5. **Completado:** Bollinger 20/2 y VWAP de sesión UTC, incluido almacén, snapshot y acción manual Android.
6. **En diseño:** volumen relativo, rango previo y contexto estructurado de régimen; propuesta de migración v13 aditiva.
7. **Pendiente:** confirmación multitemporal, después de estabilizar métricas y contexto de régimen.
8. **Pendiente:** contratos de estrategia, primero seguimiento de tendencia y reversión a la media.
9. **Pendiente:** backtesting cronológico, walk-forward y validación fuera de muestra antes de exponer evaluación de estrategias.

Cada incremento de código debe pasar pruebas Python, migraciones y compilación Android. No instalar otra APK sin autorización expresa.

## 8. Auditoría actual de límites y puntos de integración

La revisión de consumidores confirma el estado vigente:
- `fetch_public_ohlcv` admite 34–500 velas cerradas; el parser de respuesta puede procesar páginas de hasta 1000. La adquisición técnica Android solicita 500 velas de 1m.
- `calculate_technical_indicators` valida nuevamente el dataset, calcula indicadores con Decimal y conserva NULL cuando EMA50/EMA200, ADX o Bollinger no completan su calentamiento.
- `market_analysis_latest` conserva una fila latest por proveedor/símbolo/intervalo. Las migraciones v9, v10 y v11 agregaron EMA50/EMA200/ATR14, ADX/DI/DX y Bollinger; v12 añadió la tabla independiente de VWAP de sesión.
- `SQLiteTechnicalAnalysisStore` valida indicadores, persiste en transacción y no permite que una vela más antigua reemplace una más reciente. Su snapshot deriva FRESH/STALE usando el intervalo.
- `local_snapshot.py` lee el análisis técnico a través de la misma conexión read-only/transacción que el resto del dashboard. Android presenta RSI, EMA, MACD, ATR, ADX/DI y Bollinger; el VWAP se presenta en su sección separada.
- La propuesta de volumen y contexto pertenece a la misma ventana OHLCV técnica, no al dataset VWAP de sesión. Antes de programarla se debe revisar de nuevo cada consumidor y añadir migración local v13 exclusivamente aditiva, manteniendo compatibilidad con bases v12 y anteriores.

No se modificó código de ejecución durante esta auditoría. El siguiente incremento de código debe limitarse a volumen relativo y rango previo, con cálculo Decimal, persistencia v13, snapshot y pruebas; la clasificación global del régimen permanecerá INDETERMINATE hasta validar umbrales.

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


## 10. Segunda ampliación implementada: ADX14 y migración SQLite v10

En la rama `feature/platform-neutral-domain-contracts` se incorporó ADX14 como indicador descriptivo:

- `technical_indicators.py` calcula +DM y −DM con la regla de máximo movimiento direccional exclusivo; los empates producen ambos movimientos en cero.
- True Range y movimientos direccionales se suavizan con sumas Wilder. DI+/DI− se expresan en escala 0–100; DX usa la diferencia absoluta relativa y devuelve cero si la suma de DI es cero. ADX se inicializa con la media simple de los primeros 14 DX y después usa suavizado Wilder.
- DI+/DI−/DX pueden calcularse desde 15 velas; ADX14 aparece por primera vez con 28 velas cerradas. El pipeline principal sigue exigiendo 34 velas por el calentamiento de MACD, así que los análisis nuevos admitidos ya superan el calentamiento inicial de ADX.
- La migración SQLite v10 añade columnas nullable `di_plus_14`, `di_minus_14`, `dx_14` y `adx_14`; no modifica las migraciones anteriores. Los análisis históricos v9 conservan todos sus campos y reciben NULL en los cuatro campos nuevos hasta un nuevo análisis.
- El almacén valida que las cuatro métricas sean finitas y estén entre 0 y 100. El snapshot coordinado las recupera desde la misma transacción read-only.
- Android muestra DI+, DI−, DX y ADX. Los campos nuevos quedan NULL en análisis históricos migrados desde v9; la UI los identifica como «Sin calcular; vuelve a analizar» para no confundir ausencia histórica con calentamiento real. ADX informa explícitamente el umbral inicial de 28 velas.
- Se añadieron pruebas para el límite exacto 27/28 velas, tendencias ascendentes y descendentes, mercado plano, validación de rango, persistencia, snapshot coordinado y migración v8→v10.

Este incremento no clasifica todavía el régimen, no usa ADX como filtro de estrategia y no genera señales de compra/venta. No se han añadido Bollinger, VWAP, estrategias, backtesting ni autorización de ejecución. La CI del commit final debe completarse antes de considerar consolidado este bloque.


## 11. Tercera ampliación implementada: Bollinger 20, 2 y migración SQLite v11

La sección de estado inicial y la secuencia histórica de este documento preceden a esta ampliación; este apartado registra el estado posterior y prevalece cuando exista contradicción.

- Bollinger usa SMA de 20 cierres y desviación estándar **poblacional** (divisor N), con bandas superior/inferior a dos desviaciones de la media. La elección poblacional queda fijada para que los cálculos sean reproducibles.
- El cálculo usa Decimal y devuelve los tres valores juntos: `bollinger_middle_20`, `bollinger_upper_20_2` y `bollinger_lower_20_2`. Antes de 20 cierres, los tres permanecen ausentes; no se mezclan bandas parciales.
- El almacén SQLite valida presencia conjunta, valores finitos y orden inferior <= media <= superior. La migración local v11 añade las columnas sin modificar migraciones anteriores.
- Android presenta la media y las bandas superior/inferior. Los valores históricos NULL se muestran como no calculados y requieren un nuevo análisis para poblarlos.
- La prueba de snapshot `test_snapshot_exposes_persisted_ema50_ema200_and_atr14` se amplió para verificar también DI+/DI−/DX/ADX y las tres bandas Bollinger a través de la lectura coordinada SQLite→snapshot. Se mantiene la comprobación de ausencia de recomendación y de autorización de ejecución.
- Pruebas de cálculo: 19/20 velas, serie plana, desviación poblacional y precisión independiente del contexto Decimal global.
- CI del commit exacto `fd82798fe64559d7757e074d19d1dd9f3de6d2bf`: Python [48830108806 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48830108806), incluidas pruebas PostgreSQL y validación del bundle de backup; Android [48830108822 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48830108822), compilación ARM64/ARMv7.

Bollinger continúa siendo un indicador descriptivo. No genera señal, recomendación ni autorización. El siguiente incremento de análisis será auditar y diseñar VWAP, definiendo de antemano su ventana/sesión, precio típico, volumen válido y comportamiento cuando no exista una sesión completa; no mezclarlo con volumen relativo, régimen o estrategias.


## 12. Auditoría y contrato propuesto para VWAP técnico (sin implementación)

La inspección de la rama distingue dos mecanismos que no deben confundirse:

1. Existe `backend/app/services/binance_trade_vwap_service.py`, que calcula un VWAP rolling de operaciones agregadas (`aggTrades`) para el fallback de referencia PERCENT_PRICE. Admite ventanas de 1–1440 minutos, pagina por ID y falla cerrado si no demuestra completitud. Es un servicio del backend; no está integrado en el motor Python portable de Android ni es el indicador VWAP del panel técnico.
2. El motor Android usa velas OHLCV de Binance Spot. `market_history.fetch_public_ohlcv` limita la petición a 34–500 velas y hace una sola consulta; el parser de esa ruta admite como máximo 1000. El helper `binance_klines_pagination` ya construye páginas de hasta 1000 y cursores sin solapamiento, pero todavía no está conectado a una adquisición de sesión completa.

### Definición seleccionada

- VWAP técnico anclado a la sesión diaria UTC, no rolling 24h ni VWAP de operaciones aggTrades.
- Inicio de sesión: 00:00:00 UTC del día de la vela más reciente cerrada.
- Fin: apertura de la siguiente vela que todavía no ha cerrado; se incluyen únicamente velas de 1m cerradas desde el inicio UTC hasta la última vela cerrada disponible.
- Precio típico por vela: `(high + low + close) / 3`.
- VWAP: `sum(precio_típico × volumen_base) / sum(volumen_base)`, con Decimal de extremo a extremo.
- No se incluyen velas abiertas. No se usa quote volume como sustituto del volumen base ni se aproxima con el precio de cierre.
- La sesión solo es válida si la primera vela empieza exactamente a las 00:00 UTC, todas las velas esperadas están presentes en orden y sin duplicados/huecos, todas están cerradas y el volumen base agregado es estrictamente positivo. Si falta una vela, el proveedor falla, el rango está incompleto o el volumen total es cero, VWAP queda NULL/no disponible; no se rellena ni se reutiliza el VWAP anterior.
- La sesión diaria en curso no necesita tener 1440 velas: debe contener todas las velas de 1m transcurridas desde medianoche UTC hasta la última cerrada. La cantidad esperada se calcula con el tiempo del servidor de Binance, no con el reloj local del teléfono.

### Consecuencias de integración

- No aumentar silenciosamente el límite general de 500 velas ni cambiar el comportamiento de los indicadores existentes.
- Crear una adquisición específica de sesión que use el reloj del servidor y el helper de paginación existente. Para una sesión completa de 1440 velas de 1m se requieren, como mínimo, dos páginas (1000 + 440); cada página debe avanzar con el cursor derivado de la última apertura recibida, sin huecos ni solapamientos.
- Validar el conjunto completo de sesión en conjunto antes de calcular: símbolo/intervalo constantes, timestamps alineados, cierre temporal correcto, OHLCV válido, cierre de vela anterior al instante de captura, unicidad y continuidad exacta desde 00:00 UTC. No calcular sobre la primera página si la segunda falla.
- La ventana normal de 500 velas para RSI/EMA/MACD/ATR/ADX/Bollinger permanece separada. El VWAP recibe el dataset de sesión completo, evitando forzar el límite `bar_count <= 500` del análisis general.
- Persistir el resultado VWAP y sus metadatos de sesión de forma explícita (inicio UTC, última vela cerrada, número de velas, volumen base acumulado y estado de completitud). La ampliación debe ser aditiva, con migración nueva; el snapshot coordinado debe leer valor y metadatos en la misma transacción read-only. Un VWAP sin metadatos verificables no se presenta como válido.
- Android debe mostrar el anclaje de sesión UTC y la hora de última vela; los estados INCOMPLETE/STALE/NO_VOLUME deben ser visibles y nunca sustituirse por cero.
- Las pruebas deben cubrir límites de cambio de día UTC, una y varias páginas, 1000+440, vela ausente/duplicada/desordenada, segunda página fallida, vela abierta, volumen cero, volumen positivo, volumen base frente a quote volume, Decimal y snapshot/persistencia/migración.
- El servicio backend aggTrades puede seguir sirviendo exclusivamente como referencia PERCENT_PRICE. No se comparte ni se reutiliza como indicador técnico hasta definir un contrato de dominio común explícito y demostrar que su semántica es idéntica, cosa que hoy no ocurre.

Este apartado es una decisión de diseño/auditoría, no una implementación. No cambia código, migraciones, UI ni comportamiento. VWAP seguirá deshabilitado hasta que se implemente y valide la adquisición completa de sesión.


## 13. VWAP de sesión UTC: adquisición y cálculo puro

- `market_history.fetch_public_ohlcv_session(symbol)` obtiene hora de servidor Binance Spot y descarga las velas 1m cerradas desde medianoche UTC mediante paginación de hasta 1000 velas por página.
- Exige sesión completa, continuidad, orden, ausencia de duplicados y cierre de todas las velas. La sesión en curso tiene como máximo 1439 velas cerradas.
- `session_vwap.calculate_session_vwap(dataset)` consume el dataset validado y calcula precio típico `(high + low + close) / 3` ponderado por volumen base, usando Decimal. Rechaza huecos, sesión que no empieza a medianoche UTC, velas abiertas y volumen agregado no positivo.
- La adquisición y el cálculo puros no escriben SQLite ni crean señales o recomendaciones.

CI del cálculo puro:
- Python checks [run 48903645488 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48903645488).
- Android prototype checks [run 48903645516 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48903645516).

## 14. Persistencia VWAP local v12, snapshot y acción Android

- La migración local v12 creó `market_session_vwap_latest`, separada de `market_analysis_latest`; las migraciones 1–11 permanecen intactas.
- `SQLiteSessionVWAPStore` valida estados READY, INCOMPLETE, NO_VOLUME y ERROR, metadatos de sesión, cantidades, volumen y valor. Las escrituras son transaccionales, idempotentes y monotónicas por sesión.
- `local_snapshot.py` consulta solo la sesión UTC actual en la misma conexión read-only/transacción que el resto del dashboard. STALE se deriva al leer; no se persiste ni se escribe durante la lectura. Una base ausente no se crea.
- `android_app.fetch_and_store_session_vwap` conecta descarga, cálculo y persistencia. Captura y número esperado proceden del manifiesto validado del servidor; si falla adquisición/cálculo, no se guarda un resultado parcial ni un estado de error con metadatos inventados.
- MainActivity incorpora «Calcular VWAP de sesión UTC». La acción se ejecuta en worker, persiste el resultado completo y vuelve a leer el snapshot. No hay actualización continua en segundo plano.
- El valor solo se muestra si el registro está READY y FRESH. NO_VOLUME conserva valor NULL; sesión anterior no se presenta tras medianoche UTC. Si la actualización falla, el snapshot anterior solo se muestra si todavía corresponde a la última vela cerrada actual.
- Si falla el snapshot, Android invalida los datos visibles y bloquea acciones dependientes del dashboard.

CI de persistencia, snapshot y UI:
- Python checks [run 48965841600 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48965841600), incluidas pruebas de persistencia, snapshot, PostgreSQL, Docker y backup.
- Python checks [run 48966287635 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966287635) y Android prototype checks [run 48966287671 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966287671), para el recorrido manual completo.
- Auditoría de estados y cambio de día: Python checks [run 48966658958 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966658958) y Android prototype checks [run 48966658912 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966658912).

La actualización real contra Binance desde el teléfono y la prueba física de la nueva acción aún no se han realizado. VWAP sigue siendo informativo: no alimenta señales, estrategias, riesgo ni ejecución.

## 15. Diseño de volumen descriptivo y contexto de régimen (sin señales)

### 15.1 Fuente y semántica de volumen

- La fuente es `OHLCVBar.volume`, que en el contrato Binance Spot corresponde a cantidad negociada del activo base. Se mantiene como `Decimal` finito y no negativo.
- No se dispone actualmente de quote-volume ni número de operaciones en `OHLCVBar`; no se inferirán a partir del volumen base ni del precio.
- Solo se usan velas cerradas del mismo símbolo, proveedor e intervalo. No se mezclan BTCUSDT con otros símbolos ni 1m con intervalos superiores.
- Un volumen cero es un dato válido; no se sustituye por epsilon ni se transforma en volumen positivo.

### 15.2 Volumen medio y relativo (ventana 20)

Para la última vela cerrada (t):
- Línea base: media aritmética del volumen base de las 20 velas anteriores, (t-20) a (t-1). La vela (t) queda excluida para evitar que se diluya su propia comparación.
- Volumen actual: volumen base de la vela (t).
- Volumen relativo: volumen actual dividido por la media de las 20 velas anteriores.
- Se requieren 21 velas cerradas para el cálculo. Con menos datos, estado `INSUFFICIENT_HISTORY` y valores NULL.
- Si la media previa es cero, el ratio es NULL con estado `NO_BASELINE_VOLUME`; no se divide entre cero ni se inventa una señal. Si la media es positiva y el volumen actual es cero, el ratio es cero.
- Se conservan valores Decimal sin redondear para cálculo; la UI podrá formatear visualmente sin alterar el valor persistido.
- Un ratio superior a 1 solo significa que el volumen de la última vela supera su media de referencia. No se llamará «volumen fuerte» ni «confirmación» hasta validar un umbral empírico.

Campos propuestos: `volume_base_last`, `volume_base_sma20_previous`, `relative_volume20` y `volume_status`.

### 15.3 Rango previo y ruptura candidata

- Calcular `range_high20` como el máximo de high y `range_low20` como el mínimo de low de las 20 velas anteriores a (t), excluyendo siempre la vela evaluada.
- Comparar el close de (t) con esos niveles: cierre estrictamente superior al máximo = `CLOSE_ABOVE_PRIOR_RANGE`; cierre estrictamente inferior al mínimo = `CLOSE_BELOW_PRIOR_RANGE`; en otro caso = `INSIDE_PRIOR_RANGE`.
- El cierre, no un simple máximo/mínimo intravela, determina la condición. La condición solo se calcula después de confirmar que (t) está cerrada.
- La salida es una observación histórica descriptiva, no una orden ni una señal. El volumen relativo se muestra por separado; no se etiqueta automáticamente como ruptura confirmada.

### 15.4 Componentes del contexto de mercado

La primera versión devolverá componentes independientes para evitar una clasificación opaca:

- `directional_structure`: `UP` si close > EMA50 y EMA50 > EMA200; `DOWN` si close < EMA50 y EMA50 < EMA200; `MIXED` en los demás casos; `UNAVAILABLE` si falta EMA50/EMA200.
- `directional_pressure`: `UP` si DI+ > DI−; `DOWN` si DI− > DI+; `NEUTRAL` si son iguales; `UNAVAILABLE` si DI no está disponible.
- `adx14`: valor numérico existente, sin umbral de clasificación inicial.
- `atr_percent`: ATR14 / último close × 100.
- `bollinger_bandwidth_percent`: (banda superior − banda inferior) / banda media × 100, si las tres bandas existen y la media es positiva.
- `range_position`: estado de cierre respecto al rango previo de 20 velas.
- `relative_volume20`: relación cuantitativa definida en 15.2.

No se emitirá una etiqueta definitiva TRENDING/RANGING ni una etiqueta «ruptura confirmada» hasta que los umbrales y reglas combinadas estén versionados y validados con backtesting cronológico y walk-forward. Mientras tanto, `market_regime` permanecerá `INDETERMINATE`; la app mostrará los componentes y los motivos de indisponibilidad.

### 15.5 Persistencia y compatibilidad

- **Implementación completada:** migración SQLite local v13 aditiva. Los nuevos campos pertenecen al análisis técnico de la misma ventana OHLCV (34–500 barras), no al dataset VWAP de sesión. Se mantendrá la clave actual proveedor/símbolo/intervalo.
- Se auditaron las columnas y consumidores de `market_analysis_latest`, `SQLiteTechnicalAnalysisStore`, snapshot Android y tests. La migración local v13 es exclusivamente aditiva; no se reescribieron migraciones 1–12.
- Campos nullable hasta completar calentamiento o disponer de baseline. Estados de volumen explícitos evitan confundir cero real con dato ausente.
- El snapshot leerá indicadores, volumen y contexto en la misma transacción read-only. No se almacenará una etiqueta de régimen derivada con datos stale.
- No se alterará el contrato de evaluación PAPER, las órdenes, el ledger, riesgo, reservas, fills ni ejecución.

### 15.6 Pruebas obligatorias

- 20/21 velas: calentamiento y primera salida exacta.
- Volumen previo cero, volumen actual cero, media positiva, ratio exacto y precisión Decimal.
- Verificar que la vela evaluada no entra en su propia media ni en el rango previo.
- Cierres iguales al high/low del rango no son ruptura; solo comparación estricta.
- Símbolo/intervalo mezclados, vela abierta, gaps, datos stale y valores no finitos se rechazan.
- EMA/DI/ADX/ATR/Bollinger insuficientes producen componentes UNAVAILABLE/INDETERMINATE, nunca defaults inventados.
- Migración v12→v13 conserva los datos previos; las pruebas de compatibilidad de bases antiguas y los consumidores Android se actualizaron al esquema v13.
- Pruebas Android verifican que se muestran métricas descriptivas, nunca texto de compra/venta ni autorización.



### 15.7 Implementación y validación de volumen/rango — 2026-12-12

- Implementado en `engine/trading_engine/market_context.py` y conectado a `technical_indicators.py`: volumen base de última vela, media de las 20 velas previas, ratio relativo, high/low del rango previo y posición del cierre.
- Integrado en persistencia SQLite v13, snapshot coordinado y presentación Android. Los campos se almacenan junto al análisis técnico de ventana; no se mezclan con VWAP diario.
- Estados y límites: 21 velas para primera salida; media previa cero produce `NO_BASELINE_VOLUME` y ratio NULL; volumen actual cero con baseline positivo produce ratio cero; menos de 21 velas produce calentamiento. La vela evaluada no forma parte de su propia referencia.
- La comparación de ruptura es estricta y descriptiva. No confirma rupturas ni genera señales.
- Se corrigió el formateo Decimal para evitar redondeo accidental por `normalize()` bajo el contexto activo.
- CI del commit `7ca6fc6e63d70dcbc905c4ca168ec74dabee1a4c`: Python [run 48977155990 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48977155990) y Android [run 48977155937 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48977155937), incluida compilación ARM64/ARMv7.
- Siguiente incremento: auditoría de consistencia matemática y presentación de los componentes EMA, DI/ADX, ATR porcentual, amplitud Bollinger, volumen y rango. La etiqueta global de régimen seguirá `INDETERMINATE` hasta disponer de umbrales versionados y validación cronológica/walk-forward.


### 15.8 Precisión de serialización Decimal

- Se sustituyó `Decimal.normalize()` por `format(value, "f")` en la serialización de indicadores técnicos. `normalize()` puede redondear bajo el contexto decimal activo y alterar dígitos de salida.
- Prueba de regresión verifica que `123.123456789123456789` conserva su representación bajo precisión de contexto 6.
- No cambia ninguna fórmula ni los datos históricos; se trata únicamente de preservar la precisión al convertir los resultados a texto.
- Validación pendiente sobre el HEAD que incluye tanto la corrección como su test. No considerar CI superada hasta confirmar los dos workflows de ese commit.


## 16. Métricas descriptivas derivadas de estructura — implementación v14

- ATR porcentual: ATR(14) dividido por el último cierre y multiplicado por 100. Se calcula solo con precio de cierre positivo y ATR disponible.
- Amplitud Bollinger porcentual: (banda superior − banda inferior) / banda media × 100. Queda NULL si la banda media no está disponible o no es positiva.
- Estructura direccional: UP si cierre > EMA50 > EMA200; DOWN si cierre < EMA50 < EMA200; MIXED si ambas EMA existen y no se cumplen las relaciones estrictas; UNAVAILABLE durante calentamiento.
- Presión direccional: UP si DI+ > DI−; DOWN si DI− > DI+; NEUTRAL si son iguales; UNAVAILABLE si faltan DI.
- ADX permanece como valor numérico; no se inventa un umbral de tendencia. El régimen global permanece INDETERMINATE hasta calibración con backtesting cronológico y walk-forward.
- Persistencia SQLite v14 aditiva con columnas de ATR%, amplitud Bollinger, estructura y presión. Las migraciones anteriores permanecen inmutables. Snapshot utiliza la misma conexión read-only y Android presenta los estados.
- Estas métricas son descriptivas; no constituyen señales, recomendaciones, evaluación de estrategia ni autorización de ejecución.


## 17. Análisis multitemporal descriptivo — auditoría y diseño

### 17.1 Estado real auditado

- La adquisición pública ya admite los intervalos Binance Spot necesarios para la primera etapa, incluidos `1m`, `5m` y `15m`. `fetch_public_ohlcv` valida cada conjunto por separado, consulta hora del servidor, solicita hasta 500 velas cerradas y rechaza huecos, duplicados, velas abiertas y cierres temporales incorrectos.
- `technical_indicators.calculate_technical_indicators` recibe un único `ValidatedDataset` y deriva el intervalo del manifiesto. Por tanto, las fórmulas se calculan sobre un solo intervalo; no hay una función que mezcle barras de distintos intervalos.
- `market_analysis_latest` ya tiene clave única `(provider, symbol, interval)`. `SQLiteTechnicalAnalysisStore.save` y `snapshot` escriben/leen cada intervalo por separado. No hace falta cambiar esa clave para guardar 1m, 5m y 15m como registros distintos.
- La lectura coordinada actual solo solicita un intervalo (por defecto 1m) en `read_local_snapshot`; `dashboard_snapshot` devuelve un único análisis técnico y Android solo solicita 1m. Por eso los datos 5m/15m todavía no se muestran como conjunto.
- La frescura actual se calcula por intervalo, a partir de `last_closed_at`, con límite `2 × duración_intervalo + 5 segundos`. No debe usarse la frescura de 1m para declarar fresco un registro 5m/15m.

### 17.2 Primera etapa propuesta

Intervalos iniciales: **1m, 5m y 15m**, mismo símbolo (BTCUSDT), proveedor (BINANCE_SPOT), fuente pública Spot y cálculo independiente por intervalo. No se añadirán 1h ni más intervalos hasta validar este recorrido.

Para impedir que los tres análisis representen capturas incompatibles, la adquisición coordinada deberá:

1. Consultar una sola vez el reloj de servidor Binance y fijar un `captured_at` UTC común.
2. Para cada intervalo, calcular su propia frontera de última vela cerrada a partir de ese mismo instante y solicitar una ventana independiente de hasta 500 velas.
3. Validar cada dataset con su intervalo, símbolo, límites temporales y continuidad propios. No convertir velas 1m a 5m/15m ni agregar localmente OHLCV en esta primera etapa.
4. Rechazar el lote completo si cualquier intervalo falla o no puede demostrar la última vela cerrada esperada. No actualizar solo dos de los tres intervalos dejando una mezcla de capturas.
5. Calcular los indicadores por separado, usando las fórmulas y periodos existentes dentro de cada intervalo. EMA50/EMA200, RSI, MACD, ATR, ADX, Bollinger, volumen y rango pertenecen siempre a su propio dataset.

La adquisición deberá exponer el instante común de captura como metadato verificable. Los tres registros tendrán que demostrar ese mismo instante, aunque sus `last_closed_at` sean distintos por la duración y alineación de sus velas.

### 17.3 Persistencia y snapshot

- La clave actual por proveedor/símbolo/intervalo se conserva. No se sobrescribe 1m con resultados de 5m ni se crea una fila agregada que mezcle indicadores.
- Se requiere una operación de guardado de lote en una sola transacción SQLite: validar los tres resultados antes de escribir; escribir los tres o ninguno; conservar los registros anteriores si falla cualquier paso.
- Antes de implementar, se decidirá el metadato mínimo para demostrar que los tres registros pertenecen al mismo lote (por ejemplo, un identificador de captura o un `captured_at` de servidor común persistido). No basta con comparar `calculated_at` local, porque las escrituras pueden ocurrir en momentos distintos.
- El snapshot read-only leerá los tres intervalos dentro de la misma transacción WAL que ya coordina cartera, mercado, órdenes y demás dominios. La respuesta tendrá una colección indexada por intervalo, sin cambiar la semántica de la lectura 1m que consumen los componentes actuales.
- Cada intervalo conservará su propio `last_closed_at`, `age_ms`, `freshness_status` y motivo de indisponibilidad. Si uno está STALE/MISSING, no se copiará ni inferirá desde otro intervalo. Un fallo de snapshot completo seguirá siendo fail-closed.
- Una captura parcial, con identificador de lote desigual o con intervalos desalineados, no se presentará como un análisis multitemporal completo. Los registros individuales podrán permanecer almacenados como historial latest por intervalo, pero el estado conjunto será INCOMPLETE.

### 17.4 Presentación y límites de interpretación

- Android presentará bloques separados 1m, 5m y 15m, con hora de última vela cerrada, edad, frescura e indicadores propios de cada uno.
- No se combinarán automáticamente indicadores de los tres intervalos en un score, régimen, recomendación o señal. La primera etapa es de observación y comparación visual.
- Una estructura UP en 15m y DOWN en 1m se mostrará como divergencia entre horizontes, no como contradicción del dato ni como instrucción de operar.
- No se asignará prioridad automática a un intervalo ni se tratará 15m como confirmación de 1m. Esas reglas requieren definición, versionado, pruebas y backtesting independiente.
- El evaluador PAPER por orden no consumirá el resumen multitemporal en esta etapa. No se cambia el contrato de readiness, las órdenes, el riesgo, reservas, fills, ledger ni ejecución.

### 17.5 Pruebas obligatorias antes de integrar

- Captura de hora de servidor única y fronteras correctas de cierre para 1m/5m/15m.
- Ventanas con distinta cantidad de velas y validación estricta sin mezclar símbolos o intervalos.
- Vela abierta, hueco, duplicado, orden incorrecto, respuesta incompleta y fallo de cualquiera de las tres solicitudes: el lote no se guarda parcialmente.
- Cálculo de cada intervalo idéntico al cálculo individual existente para el mismo dataset.
- Persistencia atómica: fallo en segunda/tercera escritura revierte el lote completo y conserva la captura anterior.
- Snapshot read-only entrega los tres registros desde una misma transacción y calcula freshness independientemente.
- Un intervalo stale/missing/incomplete no se oculta ni se reemplaza con el valor de otro.
- Migración aditiva solo si el metadato de lote elegido la requiere; nunca reescribir migraciones v1–v14.
- Android presenta los tres bloques y estados sin lenguaje de compra/venta ni autorización.

Este apartado registra una auditoría y un diseño; **no implementa todavía adquisición multitemporal, cambios SQLite, snapshot ni UI**. El alcance operativo continúa PAPER informativo y sin ejecución real.


## 18. Implementación de captura multitemporal coordinada y store v15

La primera fase del diseño de la sección 17 ya está implementada:

- `build_coordinated_ohlcv_windows` genera ventanas 1m/5m/15m alineadas desde un único timestamp del servidor. Cada intervalo conserva sus propias fronteras y su propio historial; no se resamplea 1m para fabricar 5m o 15m.
- `fetch_public_ohlcv_multi_interval` obtiene una única hora de servidor y valida de forma independiente las tres respuestas. Exige cantidad completa, continuidad y cierre correcto de cada vela. Devuelve el lote completo o falla; nunca devuelve resultados parciales.
- La migración local v15 incorpora `capture_id` y `captured_at` en `market_analysis_latest`, sin reescribir migraciones v1–v14.
- `SQLiteTechnicalAnalysisStore.save_batch` exige 1m, 5m y 15m del mismo símbolo y captura UTC común; valida todo antes de escribir y persiste con una única transacción. Si una fila no puede actualizarse, el lote se revierte.
- `snapshot_batch` lee las tres filas en una sola transacción y determina READY/INCOMPLETE según presencia, identidad de captura y frescura individual. Los registros anteriores a v15 sin metadatos de lote se consideran INCOMPLETE, no se agrupan por inferencia.
- La operación individual `save` invalida los metadatos de lote del intervalo escrito para impedir falsas afirmaciones de coherencia.

**CI del commit validado** `7c4a47b99564797564d5eb900e1513fc736a6258`: Python checks [run 48991438955 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48991438955) y Android prototype checks [run 48991438876 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48991438876).

**Pendiente de integración:** la fachada `android_app.py` aún debe calcular los indicadores de cada dataset y guardar el lote con `save_batch`; el dashboard debe exponer el snapshot multitemporal y MainActivity debe mostrar 1m, 5m y 15m en bloques separados. Hasta completar y validar esas etapas, el análisis visible sigue siendo de un solo intervalo. No se habilitan score, señales, estrategias ni ejecución.


## 19. Integración del lote multitemporal en Android

La captura coordinada de la sección 18 ya está conectada al flujo de la aplicación:

- La fachada Android adquiere los tres datasets con una sola captura de reloj de servidor, calcula cada intervalo por separado y llama una única vez a `SQLiteTechnicalAnalysisStore.save_batch`.
- La fachada no persiste nada si falla una descarga, validación o cálculo. El store conserva la atomicidad y rechaza intervalos antiguos/duplicados como lote completo.
- El dashboard lee `technical_analysis_batch` dentro del mismo snapshot read-only y transacción WAL que el resto de los dominios. Un primer arranque sin archivo devuelve un lote vacío INCOMPLETE sin crear la base.
- La ausencia de identidad de captura común impide READY aunque existan tres filas frescas heredadas de escrituras individuales.
- MainActivity ofrece una acción separada para capturar 1m/5m/15m y presenta cada intervalo en su propio bloque. Se muestran frescura, último cierre, RSI, EMA50/EMA200, ADX, estructura y presión; no se combinan los valores ni se crea un score.

CI del commit `ca2c0dabdc378ad17020bb6f05c57bbbdf46cb71`: Python checks [run 48994719050 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48994719050) y Android prototype checks [run 48994719005 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48994719005).

La validación de CI no sustituye una prueba real de red ni una prueba física en el teléfono. No se ha instalado APK. La aplicación continúa PAPER informativa, sin señales ni ejecución. El siguiente trabajo es auditar estados READY/INCOMPLETE/STALE y errores en el panel antes de diseñar una clasificación de régimen con validación cronológica.


## 20. Validación de regresiones de identidad de captura

Las pruebas de la identidad del lote coordinado distinguen dos casos importantes:

- Una escritura individual con `last_closed_at` igual al registro existente no reemplaza la fila por la condición estricta de actualización temporal; por tanto, la prueba no debe esperar una excepción ni una invalidación que no ocurrió.
- Para probar una mezcla real, la escritura individual debe ser posterior al registro coordinado. En ese caso se invalida la identidad de captura de ese intervalo y `snapshot_batch` informa INCOMPLETE con el intervalo no correlacionado.

Commit de pruebas `120603ea041f0512e26c514e9697b069dc56ca07`: Python checks [run 48996482995 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48996482995) y Android prototype checks [run 48996482950 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48996482950). El primer intento Android tuvo un fallo de resolución de Chaquopy 17.2.0; se reintentó solo el job fallido y compiló correctamente sin cambios de configuración ni código.

La siguiente auditoría debe cubrir desconexión, frescura, captura parcial y reconexión, asegurando que READY solo se recupere mediante una captura coordinada nueva y completa. No se habilitan score, señales, estrategias ni ejecución.


## 21. Presentación fail-closed de datos desactualizados

La auditoría del feed encontró que los contratos de persistencia y readiness ya distinguían `FRESH`, `STALE` y `ERROR`, pero la UI podía seguir imprimiendo los valores anteriores. Se corrigió la presentación Android:

- Cotización: los precios bid/ask/last solo se muestran como vigentes si tanto la fila de cotización como la salud del feed son `FRESH`. En cualquier otro estado se ocultan los precios y se presenta explícitamente «NO VIGENTE», conservando únicamente antigüedad, hora de evento, estado y código de error.
- Análisis técnico individual y multitemporal: si el análisis individual no es `FRESH`, o un intervalo multitemporal no es `FRESH`, no se muestran sus indicadores ni el último cierre. Se conserva el estado y la antigüedad para explicar por qué falta información.
- Un lote multitemporal `INCOMPLETE` sigue identificado como tal; la corrección no convierte intervalos frescos pero no correlacionados en un lote READY.

Commit `1d4b57a3b9c99710d3ee92a2f1fa4a96ccadad9c`: Android prototype checks [run 48998867014 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48998867014) y Python checks [run 48998867061 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48998867061).

Esta corrección es de presentación; no cambia el modelo de datos ni sustituye las pruebas físicas de desconexión/reconexión. La siguiente etapa debe probar transiciones de feed y lote: error → cotización nueva válida, duplicado/fuera de orden, cruce del umbral de frescura y recuperación tras captura coordinada completa. No se habilitan señales, estrategias ni ejecución.


## 22. Pruebas de transición de salud del feed

La cobertura automatizada existente confirma:

- `record_failure` conserva la última cotización aceptada, pero marca la salud como ERROR y bloquea readiness.
- Un evento duplicado o fuera de orden no sustituye la cotización ni recupera el feed.
- Una cotización posterior, válida y aceptada restaura FRESH, reinicia el contador de errores y devuelve readiness a DATA_READY.
- La fachada Android y el dashboard se prueban ahora juntos: error de red → dashboard ERROR con el dato anterior conservado → cotización posterior → dashboard FRESH.
- El lote multitemporal conserva sus propias pruebas de frescura por intervalo, miembros stale, lote incompleto, rollback y pérdida de identidad por escritura individual.

Commit de integración `20b9af339156a8df2e3e26e0e9144ad2f1c47d81`: Python checks [run 48999607753 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48999607753) y Android prototype checks [run 48999607740 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48999607740).

La cobertura no reemplaza la prueba física de red y render Android. No se instala APK ni se habilita ejecución. El próximo hito debe ser validar esos estados en el dispositivo cuando exista autorización expresa para una nueva instalación/prueba.


## 23. Preparación de la clasificación de régimen: límites de investigación

La auditoría confirma que los componentes necesarios existen, pero no hay todavía un clasificador global:

- `market_context.py` calcula observaciones independientes; no asigna TRENDING/RANGING ni etiquetas predictivas.
- `backtest.py` implementa ejecución causal: señal al cierre y fill en la apertura siguiente, sin atravesar huecos, con comisión, spread y slippage explícitos.
- `validation.py` ofrece particiones cronológicas train/validation/test con purge y embargo, además de planes walk-forward rolling. El holdout final no debe incluirse en el plan usado para ajustar o seleccionar parámetros.
- `walk_forward_runner.py` crea una instancia nueva por ventana, ajusta exclusivamente con train y ejecuta validation. `walk_forward.py` verifica la correspondencia de datasets/resultados, reconstruye los resultados y agrega métricas entre ventanas.
- `metrics.py` calcula métricas de retornos y trades con mínimos de observaciones; los resultados insuficientes quedan identificados por estado en lugar de producir ratios engañosos.
- `reference_strategies.py` incluye una estrategia media de train como baseline experimental. No constituye una estrategia operativa ni debe confundirse con un clasificador de régimen.

### Contrato que deberá cumplir un futuro clasificador

1. Consumir solo indicadores de velas cerradas y datos FRESH, con fuente/símbolo/intervalo identificados.
2. Mantener como entradas separadas estructura EMA, presión DI, ADX, ATR%, amplitud Bollinger, volumen relativo y posición frente al rango; no convertir un indicador aislado en etiqueta.
3. Ajustar umbrales/parámetros exclusivamente con train. La validación walk-forward sirve para evaluar estabilidad, no para reentrenar retrospectivamente cada ventana con datos futuros.
4. Reservar un holdout final no consultado durante diseño, selección ni ajuste. Evitar solapamiento de ventanas de validación o etiquetarlo explícitamente; controlar múltiples configuraciones y sobreajuste.
5. Reportar métricas por ventana, distribución/dispersion, drawdown, número de operaciones, costes y comparación con baseline pasivo y no operar.
6. Si hay indicadores faltantes, contradicción no resuelta, datos stale o muestra insuficiente, abstenerse y devolver INDETERMINATE con razones.
7. Mantener el clasificador en investigación offline hasta que su reproducibilidad, estabilidad y evidencia fuera de muestra sean revisadas. No alimentar recomendaciones ni ejecución en esta etapa.

No se implementa todavía la clasificación global ni se fijan umbrales. El estado permanece `INDETERMINATE`; la aplicación sigue PAPER informativa.


## 24. Aislamiento estructural del holdout: hallazgo previo al clasificador

La auditoría del flujo actual identifica una limitación relevante:

- `split_dataset_chronologically` genera tres datasets separados: train, validation y test.
- `build_walk_forward_plan` recibe un `ValidatedDataset` genérico. Su docstring indica que debe recibir solo el tramo de desarrollo, pero la firma no puede distinguirlo del dataset original completo.
- `run_walk_forward_backtest` valida el plan, crea una instancia de estrategia nueva por ventana y ajusta con `fit(window.train)`; el backtest de cada ventana consume solo `window.validation`.
- Por tanto, el ajuste dentro de cada ventana es temporalmente aislado, pero la API no impide que el caller construya el plan con barras del holdout final. La prevención del uso del holdout depende de disciplina del caller.

### Corrección requerida antes de calibrar regímenes

1. Introducir tipos/contratos diferenciados para el tramo de desarrollo y el holdout final, construidos por el split validado y ligados a identidad/hash de origen.
2. Hacer que el constructor del plan walk-forward acepte únicamente el tramo de desarrollo, no un dataset arbitrario.
3. Mantener el holdout fuera de la selección de parámetros, número de configuraciones, umbrales, reglas de clasificación y decisiones de diseño.
4. Crear un evaluador final separado para el holdout, con una sola configuración congelada, identidad verificable y sin retorno de información al proceso de ajuste.
5. Probar rechazo de mezcla, reutilización indebida, hashes incorrectos y cualquier intento de incluir las barras del holdout en ventanas de entrenamiento/validación.

Este hallazgo no invalida automáticamente los backtests anteriores; delimita lo que la API puede garantizar. Hasta cerrar la frontera estructural, no se debe calibrar ni seleccionar un clasificador de régimen ni presentar métricas walk-forward como prueba independiente final.


## 25. Contrato de separación DevelopmentSet/HoldoutSet — implementado

La primera barrera de tipos quedó implementada en `validation.py`:

1. `split_dataset_chronologically` genera `DevelopmentSet` y `HoldoutSet` diferenciados, con identidad del dataset fuente, hash del desarrollo, hash del holdout, hash del split y frontera UTC del holdout.
2. Los wrappers son frozen y su construcción requiere el token interno del módulo. No se aceptan como sustituto objetos `ValidatedDataset` arbitrarios.
3. `build_walk_forward_plan` exige `DevelopmentSet`; rechaza datasets completos y `HoldoutSet`.
4. El plan conserva `development_split_sha256`, `reserved_holdout_sha256` y `reserved_holdout_start`. `validate_walk_forward_plan` rechaza timestamps de origen que alcancen o superen el inicio reservado.
5. El flujo autenticado verifica el manifiesto sobre el dataset fuente, deriva el split y construye el plan únicamente con el tramo de desarrollo. En cada verificación posterior confirma hashes, identidad y frontera del holdout.

La CI quedó verde en commit `707eb7e55dd5d2ae804d952e79fdd6d57415ebca`: Python [run 49003853362 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49003853362) y Android [run 49003853358 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49003853358).

### Siguiente barrera: evaluación final de una sola ejecución

El wrapper separado no debe tratarse todavía como una garantía de consumo único. Antes de usar holdout para cualquier conclusión se requiere un evaluador final que acepte exclusivamente `HoldoutSet` más una estrategia ya ajustada/configuración congelada, consuma un recibo persistente anti-replay ligado a split/hash/configuración, ejecute una sola vez y emita un informe inmutable sin exponer barras ni retornar datos al proceso de ajuste. La repetición debe fallar incluso tras reiniciar proceso. Hasta entonces el holdout permanece reservado y no se usa para selección.


## 26. Evaluación final aislada de holdout — implementada

La etapa de consumo único queda implementada en `engine/trading_engine/holdout_evaluation.py`.

### Entrada admisible

- `AuthenticatedWalkForwardPlan` lleva `DevelopmentSet` y `HoldoutSet` derivados del mismo dataset con manifiesto firmado.
- En cada validación se reconstruye el split desde la fuente firmada y se comparan datasets, hashes, parámetros temporales y frontera del holdout. Un holdout sustituido o desacoplado no pasa.
- `FrozenStrategyConfig` fija identificador, versión, parámetros JSON canónicos, identidad del desarrollo y hash de la evaluación walk-forward usada como evidencia de selección.
- La evidencia debe corresponder al mismo plan autenticado, tener estado `OK` y no usar ventanas de validación solapadas.
- La estrategia final declara el mismo identificador, versión, parámetros y hash, y no ofrece método `fit` invocable. El evaluador no entrena ni reajusta la estrategia.

### Ejecución y recibo

1. Revalidar firma Ed25519, estado de clave confiable, dataset y split exactos.
2. Validar la configuración congelada y su evidencia walk-forward.
3. Reclamar atómicamente el holdout en un registro SQLite independiente, con unicidad por holdout, manifiesto e ingestión. El recibo incluye hashes del manifiesto firmado, desarrollo, split, configuración, evidencia y política.
4. Confirmar el recibo antes de leer la primera barra para la simulación. Un fallo posterior deja la muestra consumida; no hay reintento.
5. Simular señales al cierre y fills en la apertura siguiente, sin cruzar huecos.
6. Devolver únicamente `HoldoutEvaluationReport`: resumen de métricas, costes e identidades. No se devuelven barras, fills ni curva de equity.

El almacén usa transacción `BEGIN IMMEDIATE`, restricciones únicas, `synchronous=FULL`, espera de bloqueo y permisos POSIX 0600 cuando aplica.

### Validación

Commit `f1630b467a99541ebf382a719a15369571de66fe`: Python [run 49045669309 — SUCCESS, 1135 pruebas](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49045669309) y Android [run 49045669328 — SUCCESS, ARM64/ARMv7](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49045669328).

### Restricciones

La protección anti-repetición es persistente mientras el archivo SQLite no sea eliminado, restaurado a una copia anterior o manipulado; no equivale a almacenamiento inviolable. La identidad de la implementación se declara y verifica por hash, pero Python no aísla código malicioso. La integración con Android/PAPER, la estrategia real y la auditoría de la estrategia congelada siguen pendientes. Si el holdout se usa para cambiar la estrategia, debe descartarse como evaluación final y reservarse otra muestra independiente.
