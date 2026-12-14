# Diseño — motor de backtesting reproducible

**Estado:** propuesta técnica; no implementada.  
**Ámbito:** evaluación histórica aislada de estrategias sobre datos de mercado públicos, sin conexión con órdenes paper, reservas, posiciones ni ledger.

## 1. Objetivo y límites

Construir un motor histórico determinista que permita comparar hipótesis de estrategia con supuestos de ejecución explícitos y costes completos. El resultado debe poder reproducirse a partir de una versión identificable del código, datos, parámetros y configuración de costes.

El backtester no es un simulador de cuenta real ni una autorización para operar. No debe reutilizar ni mutar la cartera virtual de la API. No se conectará a Binance Trading API, no utilizará credenciales y no generará órdenes externas.

La primera versión debe ser pequeña y verificable: datos OHLCV de un solo mercado spot, estrategia determinista, una posición LONG como máximo por símbolo, sin apalancamiento, sin SHORT ejecutable, sin financiación ni borrowing. Ampliar el alcance exige una decisión documentada.

## 2. Contratos de datos

### 2.1 Barra OHLCV

Cada barra debe incluir:
- símbolo, intervalo y open_time UTC.
- close_time UTC, con semántica de intervalo documentada.
- open, high, low, close y volume como Decimal.
- Fuente, instante de ingestión y estado de validación.
- Identificador o hash del conjunto de datos de origen.

Validaciones:
- Todos los precios deben ser positivos y finitos; volumen no negativo.
- low <= min(open, close) <= max(open, close) <= high.
- Clave única por símbolo, intervalo y open_time.
- Orden temporal estricto, sin duplicados.
- Detectar huecos; no interpolar barras ni fabricar precios.
- Las barras aún abiertas no se usan para señales ni ejecución histórica.
- Zona horaria interna UTC; no usar timestamps naive.

El motor debe recibir un dataset ya validado. La descarga y el almacenamiento histórico son una etapa separada; el feed WebSocket actual no constituye un histórico apto para backtesting.

### 2.2 Integridad y versionado

Un DatasetManifest debe registrar fuente, símbolo(s), intervalo(s), rango solicitado y efectivo, cantidad de barras, huecos detectados, política de corrección, fecha de captura y SHA-256 del contenido normalizado. Un dataset con huecos no resueltos queda rechazado por defecto; cualquier excepción debe ser explícita y visible en el informe.

No mezclar datos de fuentes o metodologías distintas dentro de una ejecución sin declararlo en el manifiesto.

## 3. Semántica temporal anti-look-ahead

- Una señal calculada con una barra solo puede utilizar información disponible al cierre de esa barra.
- Una orden derivada de esa señal no puede ejecutarse antes de la siguiente barra disponible.
- El modelo inicial ejecuta MARKET al open de la barra siguiente más costes adversos.
- Una orden LIMIT solo puede considerarse ejecutable si el rango de la barra posterior alcanza el límite. Para evitar optimismo con OHLC, si stop y objetivo pueden haberse tocado dentro de la misma barra y no hay datos intrabar, aplicar el escenario adverso o marcar el resultado como ambiguo y no atribuir el mejor desenlace.
- Indicadores deben calcularse causalmente: ninguna ventana puede leer barras posteriores.
- El warm-up de indicadores no genera señales.
- Los timestamps y el orden de procesamiento se fijan y se prueban con casos de frontera.

No se permite rellenar una orden usando el cierre de la misma barra que produjo la señal, salvo que un modelo de datos de mayor resolución demuestre que el evento ocurrió después del cálculo y antes del cierre; esa excepción no forma parte de la primera versión.

## 4. Modelo de ejecución y costes

Toda ejecución debe registrar precio de referencia, precio de fill simulado, cantidad, comisión, spread, slippage y motivo del modelo de fill.

Configuración de costes versionada:
- Comisión por lado, expresada en bps y con mínimo si la fuente del mercado lo exige.
- Spread explícito o estimado desde datos bid/ask históricos. Si no existe bid/ask, usar un supuesto conservador configurable y marcarlo como estimado.
- Slippage adverso, con modelo explícito por lado y tamaño; nunca asumir slippage cero silenciosamente.
- Redondeo y filtros tick/lot/min-notional de la versión de reglas de mercado aplicable.
- Costes de entrada y salida separados y totalizados.

La configuración de costes forma parte del hash de ejecución. Los costes no se pueden modificar a mitad de una corrida.

Primera versión: comisión bps por lado, spread bps y slippage bps adverso constantes. El modelo es deliberadamente simple; no debe presentarse como una simulación de profundidad de libro o impacto de mercado real.

## 5. Contabilidad de la simulación

El backtester tendrá un ledger interno propio, aislado de PortfolioService:
- Efectivo inicial y moneda.
- Fill de entrada y salida.
- Comisión y costes por fill.
- Cantidad abierta/cerrada.
- P&L realizado y no realizado por marca temporal.
- Equity y exposición después de cada evento.

Invariantes:
- Efectivo, cantidad y precios finitos; no se permite efectivo negativo.
- No apalancamiento ni posiciones SHORT en la primera versión.
- Cada fill referencia una orden simulada y cada orden tiene un identificador determinista.
- El P&L neto debe reconciliar con cash flows, inventario y costes.
- La curva de equity se calcula en cada cierre de barra usando únicamente el último precio disponible en ese instante.
- No sumar dos veces comisiones ni contabilizar spread/slippage tanto en el precio como como débito separado: el modelo debe elegir una convención y documentarla.

## 6. Estrategia y determinismo

Contrato mínimo de estrategia:
- Identificador y versión inmutables.
- Parámetros validados y serializables.
- Método causal de actualización por barra cerrada.
- Salida estructurada: NO_ACTION, ENTER_LONG o EXIT_LONG, con razones y referencias a datos.
- Sin acceso a red, reloj del sistema, base de datos ni estado global.
- Sin capacidad de modificar costes, límites de riesgo o modelo de ejecución.

La misma combinación de dataset, versión de estrategia, parámetros, semilla y configuración debe producir el mismo hash de resultados. Si hay aleatoriedad, debe ser opcional, con semilla obligatoria y guardada.

## 7. Separación de datos y validación

Separar cronológicamente, nunca aleatoriamente:
1. Entrenamiento: desarrollo de hipótesis y parámetros.
2. Validación: selección limitada de candidatos.
3. Prueba final: periodo reservado, no usado para elegir estrategia ni parámetros.

Para estrategias con ventanas o etiquetas solapadas, aplicar purge/embargo adecuado para impedir que información de un segmento contamine el siguiente. Documentar límites exactos y zona temporal de cada segmento.

La prueba final se ejecuta una sola vez por versión candidata. Cualquier ajuste posterior crea una nueva versión y requiere un nuevo periodo de prueba no observado.

Además:
- Walk-forward con ventanas rodantes como análisis de estabilidad.
- Sensibilidad a comisiones, spread y slippage.
- Comparación con baseline simple (buy-and-hold del mismo activo/periodo y efectivo).
- Resultados separados por activo, régimen y subperiodo.
- No seleccionar una estrategia únicamente por Sharpe o rentabilidad máxima.

## 8. Métricas mínimas

Informar al menos:
- Retorno neto y curva de equity.
- P&L bruto, comisiones, spread y slippage por separado.
- Drawdown máximo absoluto y porcentual, con duración.
- Número de operaciones cerradas y exposición temporal.
- Win rate, ganancia media, pérdida media y payoff medio.
- Expectativa neta por operación.
- Profit factor; indicar indefinido si no hay pérdidas.
- Rotación y tiempo en mercado.
- Sharpe/Sortino solo con frecuencia de retornos y tasa libre de riesgo declaradas; no calcular si la muestra es insuficiente.
- Número de barras omitidas, operaciones rechazadas y ejecuciones ambiguas.

No anualizar métricas si el periodo, la frecuencia o el número de observaciones no justifican la operación. No ocultar resultados negativos ni periodos sin operaciones.

## 9. Artefacto de ejecución reproducible

Cada ejecución produce un BacktestManifest inmutable:
- run_id, fecha de creación y versión del motor.
- Hash de commit/código y versión de estrategia.
- Parámetros normalizados.
- Dataset manifest/hash.
- Ventana temporal y partición train/validation/test.
- Configuración de costes, fills y capital inicial.
- Reglas de mercado y versión aplicadas.
- Semilla aleatoria, si existe.
- Métricas, resumen de operaciones y hash del resultado.
- Advertencias, exclusiones y errores.

Exportación inicial JSON/CSV; persistencia en PostgreSQL podrá añadirse después, con esquema y migraciones propias. Los resultados deben poder recalcularse sin conectarse a servicios externos.

## 10. Plan de implementación y puertas de aceptación

### Etapa A — contratos y validadores
- Modelos tipados para barras, dataset manifest, estrategia, costes y fills.
- Validación Decimal, UTC, OHLCV, duplicados, orden y huecos.
- Pruebas de datos corruptos y límites temporales.

### Etapa B — motor determinista sin estrategia real
- Iterador causal de barras.
- Ledger aislado y cálculo de equity.
- Modelo de fill MARKET siguiente apertura.
- Costes por lado y reconciliación contable.
- Fixtures pequeños con resultados calculados a mano.

### Etapa C — primera estrategia de referencia
- Estrategia simple, versionada y explicable.
- Pruebas anti-look-ahead y de no ejecución en la misma barra.
- No declarar rentabilidad ni conectar a órdenes paper.

### Etapa D — validación y métricas
- Particiones cronológicas, walk-forward y sensibilidad de costes.
- Métricas con casos de cero operaciones, cero pérdidas y drawdown.
- Exportación reproducible y hashes estables.

### Criterios para aceptar cada etapa
- Determinismo reproducido en dos ejecuciones.
- Pruebas unitarias e integración sin red.
- Reconciliación del ledger simulado exacta.
- Ningún acceso a servicios de órdenes, reservas o cartera de producción.
- Pruebas específicas de look-ahead, barras incompletas, gaps y fills ambiguos.
- CI verde para el SHA exacto de la entrega.

## 11. Riesgos abiertos

- Todavía no existe una fuente histórica OHLCV persistida y validada en el repositorio.
- No hay profundidad histórica bid/ask para estimar spread real.
- El modelo de fill OHLC no captura latencia, colas ni impacto de mercado.
- No hay estrategia operativa validada.
- La calidad de resultados depende de la integridad y cobertura del dataset.
- El diseño no autoriza paper trading autónomo ni ejecución real.

**Conclusión:** primero construir y validar el motor determinista con datos pequeños controlados; después incorporar histórico validado y costes. No conectar el backtester con el ciclo de órdenes hasta superar revisiones separadas de riesgo, contabilidad y seguridad.
