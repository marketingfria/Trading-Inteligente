# Trading Inteligente — Catálogo funcional de la aplicación

> Documento funcional de producto. Describe las características previstas, su comportamiento y ejemplos de uso. Es una especificación: una característica documentada no debe considerarse implementada hasta que exista código, pruebas y conexión funcional con la interfaz.

- Producto: Trading Inteligente
- Repositorio: marketingfria/Trading-Inteligente
- Plataforma inicial: Android
- Mercado inicial propuesto: criptomonedas
- Fuente inicial propuesta: Binance, primero con datos públicos y de solo lectura
- Motor: Python en servidor independiente
- Backend propuesto: FastAPI
- Persistencia propuesta: PostgreSQL
- Modo inicial obligatorio: simulación con saldo virtual (paper trading)
- Operativa real: deshabilitada en la primera versión

## 1. Propósito de la aplicación

Trading Inteligente será una aplicación móvil para supervisar y controlar un sistema automatizado de análisis de mercados. La aplicación Android será el centro de visualización y control; el motor Python trabajará en un servidor independiente, de modo que el análisis pueda continuar aunque el teléfono esté apagado o la aplicación esté cerrada.

El sistema analizará el mercado, buscará oportunidades según estrategias definidas, calculará el riesgo, decidirá si una operación cumple las reglas y, en la primera etapa, la ejecutará únicamente en un entorno simulado.

**Regla principal:** proteger el capital tiene prioridad sobre operar mucho. El bot debe poder esperar y no hacer nada cuando no encuentre una oportunidad suficientemente válida.

No se promete rentabilidad, precisión perfecta ni ausencia de errores.

## 2. Tipos de usuario y permisos

La primera versión está pensada para el propietario del sistema. La arquitectura podrá permitir usuarios autorizados en el futuro.

- Propietario: configura el bot, los límites, los mercados y las estrategias; puede iniciar, pausar y detener.
- Usuario autorizado (futuro): consulta paneles y operaciones según los permisos concedidos.
- Servicio del sistema: ejecuta análisis, aplica controles, registra eventos y comunica el estado.

Las acciones críticas deben quedar registradas. La autenticación y los permisos se implementarán antes de exponer funciones de escritura.

## 3. Diseño y navegación

### Estilo visual

- Interfaz oscura, moderna y minimalista.
- Acentos de colores vibrantes para diferenciar estados, métricas y acciones.
- Tarjetas visuales, iconos claros y jerarquía tipográfica legible.
- Gráficos sencillos y datos importantes visibles sin saturar la pantalla.
- Estados diferenciados para activo, pausado, detenido, conexión perdida y riesgo bloqueado.
- Diseño adaptable a distintos tamaños de pantalla Android.

### Navegación principal propuesta

1. Inicio
2. Inteligencia
3. Mercados
4. Mi bot
5. Operaciones
6. Protección
7. Laboratorio
8. Aprendizaje
9. Historial
10. Configuración

La navegación y los nombres podrán ajustarse durante el prototipo, sin alterar los controles de seguridad.

## 4. Inicio — Dashboard

El panel principal ofrece una vista rápida del estado del sistema.

### Información mostrada

- Saldo virtual total.
- Efectivo virtual disponible.
- Valor de posiciones abiertas.
- Patrimonio virtual.
- Ganancias y pérdidas realizadas.
- Ganancias y pérdidas no realizadas.
- Resultado del día y acumulado, neto de costes.
- Drawdown actual.
- Límite diario consumido y restante.
- Número de posiciones abiertas.
- Exposición total.
- Estrategia activa.
- Activos supervisados.
- Estado del bot, del servidor y de los datos.
- Hora de la última actualización.
- Señales recientes y operaciones abiertas.

### Ejemplo

El usuario abre Inicio y ve:

- Saldo virtual inicial: 1.000 USDT.
- Efectivo disponible: 820 USDT.
- Valor de posiciones: 180 USDT.
- Patrimonio virtual: 1.000 USDT.
- Resultado realizado: +4 USDT.
- Resultado no realizado: -1 USDT.
- Resultado neto mostrado: +3 USDT.
- Bot: En simulación.
- Datos: Conectados y actualizados.

Las cifras anteriores son ilustrativas. La aplicación debe explicar si una cifra incluye comisiones y distinguir efectivo, posiciones y patrimonio para evitar confusiones.

## 5. Inteligencia — Centro de análisis

Muestra qué está observando el motor y por qué considera válida o inválida una oportunidad.

### Funciones

- Clasificar el régimen del mercado: tendencia alcista, tendencia bajista o rango lateral.
- Analizar momentum, volatilidad, volumen y liquidez.
- Evaluar indicadores técnicos.
- Calcular una puntuación interna de calidad de señal.
- Mostrar factores a favor y en contra.
- Explicar por qué una señal se acepta o se rechaza.
- Mostrar activo, temporalidad, fecha y versión de estrategia.
- Indicar nivel de confianza solo si está calibrado y validado estadísticamente.

### Ejemplo

BTC/USDT — temporalidad 15 minutos:

- Tendencia: alcista.
- Momentum: favorable.
- Volumen: superior a su referencia reciente.
- Volatilidad: dentro del límite permitido.
- Spread: aceptable.
- Puntuación interna: 82/100.
- Decisión: oportunidad candidata; pendiente de validación por riesgo.

Una puntuación 82/100 es un índice interno, no significa 82 % de probabilidad de ganar. El motor todavía debe calcular tamaño, stop, costes y exposición. Si una regla falla, rechaza la operación.

## 6. Mercados

Permite consultar los activos que el bot puede supervisar.

### Funciones

- Lista configurable de pares, por ejemplo BTC/USDT y ETH/USDT.
- Precio actual.
- Variación porcentual.
- Volumen.
- Spread, cuando esté disponible.
- Gráficos de velas OHLCV.
- Volumen por periodo.
- Selección de temporalidades.
- Indicadores técnicos seleccionables.
- Estado y antigüedad de los datos.
- Búsqueda y favoritos.

### Ejemplo

El usuario abre Mercados, selecciona ETH/USDT y cambia el gráfico de 1 hora a 15 minutos. Puede consultar RSI, medias móviles y volumen. El sistema muestra cuándo recibió el último dato.

Si el proveedor deja de actualizar los datos, el activo se marca como desactualizado y el motor bloquea nuevas entradas relacionadas. No se debe mostrar un precio antiguo como si fuera actual.

## 7. Mi bot — Control de funcionamiento

Es el centro de control del proceso automático.

### Estados

- Detenido: no realiza análisis operativo ni abre posiciones.
- En análisis: recibe datos y evalúa oportunidades.
- En simulación: puede abrir y gestionar operaciones virtuales si se cumplen todas las reglas.
- Pausado: no abre nuevas operaciones; la política de seguimiento de posiciones existentes debe seguir activa y claramente indicada.
- Bloqueado por riesgo: se impide abrir nuevas operaciones por un límite o condición de seguridad.
- Sin conexión / error: no se permiten nuevas entradas hasta recuperar y validar el servicio.

### Controles

- Iniciar simulación.
- Pausar nuevas entradas.
- Reanudar con confirmación.
- Detener el bot.
- Consultar estrategia y parámetros activos.
- Ver último ciclo de análisis.
- Ver causa de pausa o bloqueo.
- Consultar salud del servidor y conexión de mercado.

### Ejemplo

El usuario pulsa “Iniciar simulación”. El servidor comprueba conexión, calidad de datos, configuración y límites. Si todo está correcto, cambia el estado a “En simulación”. Si faltan datos o hay un límite inválido, no inicia y explica el motivo.

Cerrar la aplicación Android no debe detener el motor alojado en el servidor.

## 8. Operaciones y cartera virtual

Registra el ciclo de vida de cada operación simulada.

### Funciones

- Lista de posiciones abiertas.
- Historial de posiciones cerradas.
- Activo y dirección.
- Precio de entrada y salida.
- Cantidad y valor nocional.
- Stop Loss y Take Profit.
- Comisiones y deslizamiento estimado.
- Resultado bruto y neto.
- Hora de apertura y cierre.
- Motivo de entrada y salida.
- Estrategia y versión que generaron la operación.
- Identificador único de operación.
- Filtros por fecha, activo, estrategia y resultado.

### Ejemplo

El simulador abre una posición virtual en BTC/USDT:

- Entrada simulada: 60.000 USDT.
- Stop propuesto: 59.400 USDT.
- Tamaño calculado por el gestor de riesgo.
- Costes estimados: registrados por separado.
- Motivo: señal de tendencia válida y límites respetados.

Más tarde la posición se cierra. La ficha muestra resultado bruto, comisiones, deslizamiento y resultado neto. Los precios son un ejemplo didáctico, no una señal ni una recomendación.

El saldo se deriva de movimientos contables virtuales. Cada movimiento debe ser transaccional e idempotente para evitar duplicaciones.

## 9. Protección — Gestión de riesgo

Es un módulo independiente y obligatorio. Ninguna estrategia puede saltarse sus controles.

### Límites configurables

- Riesgo máximo por operación.
- Pérdida máxima diaria.
- Drawdown máximo de cartera.
- Exposición máxima total.
- Exposición máxima por activo.
- Número máximo de posiciones simultáneas.
- Tamaño mínimo y máximo de orden.
- Spread máximo permitido.
- Volatilidad máxima permitida.
- Stop Loss obligatorio.
- Condiciones de bloqueo por datos atrasados o errores.

### Cálculo del tamaño

El tamaño se calcula a partir del presupuesto de riesgo y la distancia entre entrada e invalidación, incluyendo comisiones, deslizamiento, precisión y mínimos del mercado.

Ejemplo ilustrativo:

- Patrimonio virtual: 1.000 USDT.
- Riesgo configurado: 0,5 %.
- Presupuesto de pérdida teórico: 5 USDT antes de costes.
- Distancia al stop: determinada por la estrategia.
- Tamaño de posición: calculado por el motor, nunca elegido arbitrariamente.

Si el tamaño mínimo del mercado excede el presupuesto de riesgo, el bot rechaza la operación.

### Parada de emergencia

Al activarla:

1. Bloquea nuevas entradas inmediatamente.
2. Cancela órdenes simuladas pendientes.
3. Conserva visible el estado de las posiciones.
4. Registra hora, origen y motivo.
5. Exige una acción explícita para reanudar.

### Ejemplo

Si se alcanza la pérdida máxima diaria, el bot cambia a “Bloqueado por riesgo”, deja de abrir operaciones y muestra cuánto se perdió y qué límite se activó. No debe reanudar automáticamente al cambiar el día sin aplicar la política de reinicio aprobada.

## 10. Estrategias de trading

El motor podrá alojar estrategias separadas, identificadas y versionadas.

### Familias candidatas

- Seguimiento de tendencia.
- Reversión a la media.
- Ruptura de rango.
- Momentum.

Cada estrategia define:

- Identificador y versión.
- Activos y temporalidades permitidos.
- Indicadores y parámetros.
- Condiciones de entrada.
- Condiciones de salida.
- Condiciones para no operar.
- Stop e invalidación.
- Supuestos de costes.
- Resultados de backtesting y validación.

### Ejemplo

Una estrategia de seguimiento de tendencia puede buscar una tendencia confirmada por medias móviles y momentum. Antes de proponer una entrada, debe comprobar spread, volatilidad, datos recientes y relación entre entrada y stop.

Si dos estrategias producen señales opuestas y no existe una regla validada para resolver el conflicto, la opción segura es no abrir posición.

Las familias mencionadas son candidatas de diseño, no estrategias probadas ni recomendaciones de inversión.

## 11. Motor de indicadores y contexto

Indicadores posibles:

- SMA y EMA.
- RSI.
- MACD.
- ATR.
- Bandas de Bollinger.
- VWAP cuando los datos lo permitan.
- Niveles calculados de soporte y resistencia.

El motor también puede analizar:

- Tendencia o rango.
- Momentum.
- Volatilidad.
- Volumen relativo.
- Liquidez y spread.
- Profundidad y desequilibrio del libro si hay datos fiables.

Los indicadores no son señales por sí solos. Sus parámetros y uso deben quedar documentados y probados.

En fases futuras podrán añadirse calendario económico o noticias, siempre con fuentes verificables. No se inventarán noticias ni se presentarán datos no confirmados.

## 12. Laboratorio — Backtesting

Permite evaluar estrategias con datos históricos antes de considerarlas para simulación en vivo.

### Funciones

- Seleccionar activo y periodo histórico.
- Elegir temporalidad.
- Configurar parámetros de estrategia.
- Incluir comisiones, spread y deslizamiento.
- Ejecutar pruebas reproducibles.
- Mostrar curva de patrimonio.
- Mostrar operaciones y drawdown.
- Comparar estrategias y versiones.
- Exportar resultados y configuración usada.

### Métricas

- Rentabilidad neta.
- Expectativa por operación.
- Porcentaje de operaciones ganadoras.
- Ganancia media y pérdida media.
- Profit factor.
- Drawdown máximo.
- Sharpe y Sortino cuando sean apropiados.
- Costes totales.
- Número de operaciones.
- Exposición y rotación.
- Rendimiento por activo, estrategia y régimen.

### Ejemplo

El usuario prueba una estrategia sobre ETH/USDT durante un periodo histórico. El informe indica que obtuvo un resultado neto determinado después de costes, con cierto drawdown y número de operaciones. El resultado solo es válido para ese conjunto de datos y supuestos; no garantiza resultados futuros.

El backtesting debe evitar look-ahead bias, survivorship bias, sobreajuste y filtración de datos entre entrenamiento y prueba. Se separarán periodos cronológicamente y se validará fuera de muestra.

## 13. Aprendizaje y mejora controlada

El sistema podrá experimentar con estadística y machine learning para evaluar mejoras, pero no cambiará por sí solo una estrategia activa en producción.

### Flujo

1. Recopilar señales, contexto y resultados.
2. Crear conjunto de datos versionado.
3. Entrenar candidato en entorno aislado.
4. Compararlo con una línea base.
5. Validar fuera de muestra y con costes.
6. Ejecutar pruebas de robustez.
7. Probar en paper trading.
8. Solicitar aprobación manual.
9. Mantener opción de volver a la versión anterior.

### Ejemplo

Un modelo candidato parece mejorar una estrategia en datos históricos. El sistema lo marca como “pendiente de validación”, lo prueba en periodos no usados para entrenar y después en simulación. No sustituye a la estrategia activa hasta que una persona apruebe la versión.

Si el rendimiento se degrada o los datos cambian, se alerta y puede desactivarse el candidato.

## 14. Historial, alertas y notificaciones

### Historial

Registro cronológico de:

- Señales aceptadas y rechazadas.
- Operaciones simuladas.
- Cambios de estrategia y parámetros.
- Inicio, pausa y detención.
- Límites de riesgo activados.
- Errores de datos, conexión y ejecución.
- Paradas de emergencia.
- Resultados de backtesting.

### Alertas previstas

- Bot iniciado, pausado o detenido.
- Señal detectada.
- Operación virtual abierta o cerrada.
- Límite de riesgo alcanzado.
- Datos atrasados.
- Pérdida de conexión.
- Error del servidor.
- Resultado de una prueba completada.

### Ejemplo

El usuario recibe una notificación: “Trading Inteligente: nuevas entradas bloqueadas. Motivo: datos de mercado desactualizados”. La alerta debe incluir hora y estado actual, sin afirmar que se ejecutó una operación.

## 15. Configuración

Opciones previstas:

- Pares que se supervisan.
- Temporalidades.
- Estrategias habilitadas.
- Parámetros de análisis.
- Saldo inicial virtual.
- Comisiones y deslizamiento del simulador.
- Límites de riesgo.
- Preferencias de notificación.
- Zona horaria y formato de datos.
- Conexión con proveedor de mercado.
- Exportación y respaldo de información.

Los cambios críticos deben validarse, versionarse y quedar registrados. Una modificación de riesgo o estrategia no debe alterar retroactivamente operaciones ya registradas.

## 16. Arquitectura técnica y funcionamiento continuo

### Aplicación Android

Tecnología propuesta: Kotlin y Jetpack Compose, arquitectura por capas, ViewModel y estado observable. Se comunica por HTTPS y WebSocket seguro.

La app presenta el estado confirmado por el servidor. No calcula por su cuenta el saldo financiero definitivo ni ejecuta el ciclo de trading.

### Backend

Tecnología propuesta: Python y FastAPI. Proporciona API REST, eventos por WebSocket, autenticación, autorización, validación y auditoría.

### Motor Python

Módulos propuestos:

- market_data: conexión y normalización de datos.
- data_quality: frescura, huecos, duplicados y coherencia.
- indicators: indicadores técnicos.
- market_regime: clasificación del mercado.
- strategies: estrategias versionadas.
- signal_engine: evaluación y explicación de señales.
- risk_manager: límites y tamaño de posición.
- execution: simulador y futura abstracción de órdenes.
- portfolio: saldo, posiciones y exposición.
- backtesting: pruebas históricas.
- evaluation: métricas y comparaciones.
- learning: experimentación controlada.

### Base de datos

PostgreSQL como fuente de verdad para usuarios, configuración, señales, órdenes simuladas, ejecuciones, posiciones, movimientos de saldo, pruebas y auditoría.

### Ejemplo de ciclo completo

1. El proveedor publica una vela nueva.
2. El adaptador recibe y normaliza los datos.
3. El validador comprueba timestamp, duplicados y coherencia.
4. Los indicadores y el clasificador analizan el mercado.
5. La estrategia genera una señal explicable o decide no operar.
6. El gestor de riesgo valida exposición, tamaño, stop y límites.
7. El simulador acepta o rechaza la orden.
8. El libro virtual registra el movimiento.
9. El backend actualiza la aplicación y genera eventos.
10. El historial conserva los datos y razones para auditar el ciclo.

## 17. Seguridad, privacidad y recuperación

- No guardar claves API en el código ni en la aplicación.
- Primera etapa con endpoints públicos de mercado y sin claves de trading.
- Nunca solicitar permisos de retiro.
- Secretos en variables de entorno o gestor de secretos.
- HTTPS y WebSocket seguro.
- Autenticación y autorización.
- Protección contra repetición de peticiones.
- Límites de frecuencia.
- No registrar tokens ni secretos.
- Separar desarrollo, pruebas y producción.
- Copias de seguridad y pruebas de restauración.
- Auditoría de cambios y eventos críticos.

### Comportamiento ante fallos

- Sin conexión de mercado: bloquear nuevas entradas.
- Datos obsoletos: invalidar señales.
- Base de datos sin confirmar: no asumir que cambió el saldo.
- Reinicio del motor: reconstruir desde estado persistido.
- Reintento de orden: usar identificador idempotente.
- Error no controlado: detener nuevas entradas y alertar.
- Discrepancia de estado: detener ejecución y requerir conciliación.

El servidor podrá operar de forma continua, pero no se promete disponibilidad absoluta.

## 18. Modos y etapas de operación

### Etapa A — Prototipo

Interfaz Android, backend mínimo, datos de demostración claramente identificados y navegación funcional.

### Etapa B — Datos reales de solo lectura

Conexión a mercado real, gráficos y validación de datos. No hay órdenes.

### Etapa C — Análisis y señales

Indicadores, estrategias iniciales y explicación de decisiones. No hay dinero real.

### Etapa D — Paper trading

Saldo virtual, simulación de costes, posiciones, historial, gestión de riesgo y parada de emergencia.

### Etapa E — Backtesting y validación prolongada

Pruebas reproducibles, evaluación fuera de muestra, robustez y simulación en vivo prolongada.

### Etapa F — Evaluación de cuenta demo

Solo después de superar controles y pruebas; cualquier integración se hará con permisos mínimos y sin retiros.

### Etapa G — Posible operación real

No está habilitada ni forma parte de la primera versión. Requeriría autorización explícita, revisión de seguridad independiente, claves con permisos mínimos, límites estrictos, monitorización, reconciliación y mecanismo de parada probado.

## 19. API orientativa

- GET /health
- GET /api/v1/dashboard
- GET /api/v1/markets
- GET /api/v1/market-data/{symbol}
- GET /api/v1/signals
- GET /api/v1/positions
- GET /api/v1/trades
- GET /api/v1/risk
- POST /api/v1/bot/start
- POST /api/v1/bot/pause
- POST /api/v1/bot/stop
- POST /api/v1/emergency-stop
- GET /api/v1/backtests
- POST /api/v1/backtests

Las rutas son orientativas. Toda escritura requiere autenticación, autorización, validación, protección contra duplicados y auditoría.

## 20. Criterios para considerar una función terminada

Una función solo se marca como terminada cuando:

- Está implementada y conectada con la interfaz correspondiente.
- Tiene pruebas automatizadas apropiadas.
- Maneja errores y estados de desconexión.
- No permite saltarse límites de riesgo.
- Registra las decisiones relevantes.
- Distingue datos reales, simulados y estimados.
- No duplica órdenes ni movimientos ante reintentos.
- Su comportamiento coincide con la documentación.

## 21. Ejemplo de una sesión de uso completa

1. El usuario abre la app y comprueba el estado del servidor.
2. En Configuración elige BTC/USDT y ETH/USDT y define límites conservadores para el entorno virtual.
3. En Mercados revisa precios y frescura de datos.
4. En Mi bot inicia el modo simulación.
5. El motor analiza los mercados y publica una señal explicada.
6. El gestor de riesgo calcula el tamaño y verifica los límites.
7. Si todo es válido, el simulador registra la operación virtual; si no, explica el rechazo.
8. En Operaciones el usuario revisa entrada, stop, costes y resultado.
9. En Laboratorio compara el comportamiento histórico de la estrategia.
10. En Historial puede reconstruir qué datos y reglas llevaron a cada decisión.

## 22. Principios que no deben cambiarse sin aprobación

1. El proyecto es independiente de la aplicación Dinero Inteligente.
2. La aplicación móvil controla y visualiza; el motor de trading funciona en servidor independiente.
3. El motor principal se desarrolla en Python.
4. La primera etapa usa datos reales de mercado en modo de solo lectura y dinero virtual.
5. No habilitar operaciones reales por defecto.
6. Gestión de riesgo centralizada y obligatoria.
7. El bot puede decidir no operar.
8. No confundir puntuaciones internas con probabilidades de éxito.
9. No declarar rentabilidad sin evidencia reproducible fuera de muestra.
10. No marcar funcionalidades como terminadas si no están implementadas y probadas.

## 23. Próxima entrega de desarrollo

Construir la base funcional por incrementos: estructura del repositorio, README, backend con health check, configuración segura, modelo de datos inicial y aplicación Android con navegación y dashboard de demostración. Después se conectarán los datos públicos, el análisis, el gestor de riesgo y el simulador, en ese orden.

---

**Este catálogo es la referencia funcional del producto.** Cualquier cambio de alcance, arquitectura, seguridad o comportamiento debe reflejarse en este documento y en el informe maestro.


---

## Anexo de consolidación — comportamiento funcional oficial

Este catálogo se alinea con el informe maestro y con `docs/DECISIONES_TECNICAS.md`.

### Orden oficial de desarrollo

La secuencia única es: fundamentos Android/backend; datos reales de solo lectura y control de calidad; análisis y señales; gestión de riesgo y simulador; backtesting; paper trading prolongado; evaluación de cuenta demo; y, solo en una fase futura y autorizada, evaluación de operativa real.

### Comportamiento inequívoco de los controles

- **Pausar:** no se abren nuevas posiciones. El motor sigue supervisando y gestionando las posiciones abiertas según sus reglas de protección.
- **Detener:** detiene el ciclo operativo de acuerdo con la política definida, pero no implica cerrar posiciones automáticamente.
- **Parada de emergencia:** bloquea nuevas entradas, cancela órdenes simuladas pendientes, mantiene visible el estado de las posiciones y exige confirmación explícita para reanudar.

La interfaz solo mostrará una operación como ejecutada, cancelada o cerrada cuando exista confirmación del motor. El estado de la aplicación debe distinguir siempre entre detenido, pausado, bloqueado por riesgo y sin conexión.

### Regla de coherencia

Cualquier nueva pantalla, función o estado debe respetar los límites del informe maestro. Ninguna característica documentada se considera implementada hasta que exista código integrado, pruebas y verificación funcional.
