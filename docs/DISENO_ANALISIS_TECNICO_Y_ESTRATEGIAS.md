# Diseño de análisis técnico y estrategias — Trading Inteligente

**Estado:** indicadores técnicos y VWAP de sesión implementados; volumen descriptivo y contexto de régimen en diseño  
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


## 13. VWAP de sesión UTC: adquisición y cálculo puro implementados

La adquisición y el cálculo de VWAP se implementaron como dos pasos independientes, todavía sin persistencia ni presentación Android.

- `market_history.fetch_public_ohlcv_session(symbol)` obtiene una referencia temporal del servidor Binance Spot y solicita las velas 1m cerradas desde las 00:00 UTC. Usa paginación de hasta 1000 velas, exige continuidad y rechaza páginas incompletas, errores de la segunda página, duplicados, desorden y sesiones sin velas cerradas.
- La sesión en curso puede contener como máximo 1439 velas cerradas: la vela del minuto actual todavía no ha cerrado. No se fuerza una sesión artificial de 1440 velas.
- `session_vwap.calculate_session_vwap(dataset)` es una función pura que consume el dataset validado. Calcula el precio típico `(high + low + close) / 3`, ponderado por volumen base, con Decimal y precisión local controlada. Devuelve valor y metadatos: símbolo, inicio UTC, cierre de última vela, número de velas y volumen base acumulado.
- Rechaza sesión que no empieza a medianoche UTC, intervalo distinto de 1m, huecos, cantidad de velas incompleta, barras fuera de orden/abiertas y volumen base agregado no positivo.
- La adquisición y el cálculo no escriben SQLite, no crean señales ni recomendaciones, no evalúan estrategias y no autorizan operaciones.

CI del commit de cálculo `a07575dc7ac44d576d927160309ce70ab01b1cf0`:
- Python checks [run 48903645488 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48903645488).
- Android prototype checks [run 48903645516 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48903645516).

La validación de CI cubre las pruebas automatizadas y la compilación Android; no significa que VWAP ya aparezca en la app. El siguiente paso separado será diseñar e implementar persistencia SQLite aditiva (v12) y lectura desde el snapshot coordinado, conservando compatibilidad con bases v11. La UI se conectará solo después de validar persistencia y snapshot.


## 14. Persistencia VWAP local (migración v12), snapshot y UI Android

La auditoría de la base v11 confirma que `market_analysis_latest` está diseñada para indicadores de ventanas OHLCV de 34–500 barras, con clave por proveedor/símbolo/intervalo. No debe reutilizarse para VWAP diario: su dataset de sesión puede contener hasta 1439 velas 1m y tiene una semántica distinta.

### Persistencia separada

- Añadir una tabla independiente, por ejemplo `market_session_vwap_latest`, con clave primaria `(provider, symbol, session_start)`; proveedor restringido a `BINANCE_SPOT`.
- Guardar como mínimo: estado, inicio UTC de sesión, última vela cerrada, instante de captura, número de velas recibidas, número esperado de velas, volumen base acumulado, valor VWAP nullable y código de error acotado nullable.
- Estados persistidos: `READY`, `INCOMPLETE`, `NO_VOLUME` y `ERROR`. `STALE` no se persiste: se deriva al leer comparando la última vela cerrada con el reloj de snapshot. Solo `READY` puede contener VWAP positivo y metadatos completos; los estados no válidos no deben conservar un valor anterior como si fuera el actual.
- La escritura será transaccional y monotónica por sesión: un resultado más antiguo no puede reemplazar uno más reciente. No se almacenarán velas individuales ni se ampliará la tabla de análisis general.
- Migración local v12 exclusivamente aditiva. No editar las migraciones 1–11 ni alterar datos históricos. La base v11 debe migrar sin perder cartera, ledger, cotizaciones, órdenes, políticas ni indicadores.

### Lectura y flujo Android

- El snapshot coordinado leerá la fila VWAP en la misma conexión read-only y transacción que cartera, feed, políticas, órdenes e indicadores. La lectura no ejecutará migraciones ni actualizará estados.
- El VWAP se incorporará por símbolo dentro de los datos del snapshot; la frescura se calculará en memoria. Si la fila está ausente, se mostrará «Sin VWAP de sesión», nunca cero.
- El flujo Android será explícito y puntual: solicitar sesión pública, validar dataset completo, calcular VWAP y persistir resultado/estado; después volver a leer el snapshot coordinado. No se añadirá trabajo continuo en segundo plano.
- Un fallo de adquisición registrará `INCOMPLETE` o `ERROR` sin guardar un VWAP parcial. Una sesión completa con volumen base cero registrará `NO_VOLUME`. Un fallo nunca debe hacer pasar el último VWAP de otro día por actual.
- La UI mostrará estado, valor solo si está READY y FRESH, anclaje 00:00 UTC, última vela, cantidad/esperadas y volumen base. `STALE`, `INCOMPLETE`, `NO_VOLUME` y `ERROR` tendrán mensajes diferenciados.

### Pruebas necesarias antes de UI

- Migración v11→v12 con conservación exacta de todos los datos y checksums previos; apertura de base v12 y rechazo de historial de migraciones manipulado.
- Validación de restricciones de estado/columnas: READY completo y positivo; INCOMPLETE sin valor; NO_VOLUME con volumen cero; ERROR sin resultado parcial.
- Escritura idempotente, no regresión temporal, separación por símbolo y sesión UTC.
- Snapshot read-only: valor y metadatos proceden de una sola transacción; ausencia de fila no crea tablas ni base; cálculo de STALE en lectura sin escrituras.
- Fallos SQLite, sesión anterior, cambio de día UTC, adquisición incompleta y volumen cero no pueden mostrar un valor previo como VWAP actual.
- La capa Android y el panel se conectarán solo después de superar estas pruebas y CI.

La migración v12, el almacén SQLite, la lectura read-only coordinada y la presentación Android descritos en este apartado ya están implementados. La integración está cubierta por Python checks [run 48909852905 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48909852905) y Android prototype checks [run 48909852911 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48909852911). La suite Python posterior, incluidos los tests de fixtures completos y el paquete de backup, terminó en [run 48965841600 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48965841600).\n\nEl recorrido puntual de adquisición de sesión Binance → cálculo → persistencia → refresco del panel ya está conectado mediante `android_app.fetch_and_store_session_vwap` y el botón Android «Calcular VWAP de sesión UTC». El flujo toma captura/esperados del manifiesto validado, persiste únicamente resultados completos y vuelve a leer el snapshot coordinado. Ante fallo sin metadatos de sesión fiables, no persiste un estado ficticio ni un cálculo parcial; el registro previo se mostrará STALE si corresponde.\n\nCI del commit final `21822ea17f430efba74f06c1cc17543eda3ef34c`: Python checks [run 48966287635 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966287635) y Android prototype checks [run 48966287671 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966287671). La actualización real contra Binance y la prueba física en el teléfono quedan fuera de la validación automatizada. La auditoría posterior también verificó que el snapshot no reutiliza la sesión anterior tras el cambio de día UTC y que NO_VOLUME conserva estado explícito con valor NULL. Pruebas y compilación del commit de auditoría: Python checks [run 48966658958 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966658958) y Android prototype checks [run 48966658912 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966658912). VWAP sigue siendo informativo y no alimenta señales, estrategias, riesgo ni ejecución.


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

- Los nuevos campos pertenecen al análisis técnico de la misma ventana OHLCV (34–500 barras), no al dataset VWAP de sesión. Se mantendrá la clave actual proveedor/símbolo/intervalo.
- Antes de implementar, se auditarán todas las columnas y consumidores de `market_analysis_latest`, `SQLiteTechnicalAnalysisStore`, snapshot Android y tests. La propuesta es una migración local v13 exclusivamente aditiva; no se reescriben migraciones 1–12.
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
- Migración v12→v13 conserva todos los datos y la lectura de snapshots v8–v12 sigue siendo compatible.
- Pruebas Android verifican que se muestran métricas descriptivas, nunca texto de compra/venta ni autorización.

