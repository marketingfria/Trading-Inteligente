# Trading Inteligente — Informe maestro del proyecto

> **Documento de producto y arquitectura.** Define el alcance, el comportamiento esperado, la arquitectura técnica, los controles de seguridad y los criterios de aceptación de Trading Inteligente. Es una especificación de construcción, no una afirmación de que la aplicación o las estrategias ya estén implementadas ni de que puedan generar beneficios.

- **Repositorio:** `marketingfria/Trading-Inteligente`
- **Nombre del producto:** Trading Inteligente
- **Plataforma inicial:** Android
- **Mercado inicial propuesto:** criptomonedas
- **Integración inicial propuesta:** Binance, comenzando por datos de mercado
- **Modo inicial obligatorio:** simulación (paper trading), sin dinero real
- **Motor de análisis:** Python
- **Estado de este documento:** especificación inicial; las decisiones técnicas podrán ajustarse durante la implementación.

---

## 1. Visión y objetivo

Construir una aplicación Android conectada a un motor de análisis independiente que pueda:

1. Recibir y validar datos de mercado.
2. Analizar tendencias, momentum, volumen, liquidez y volatilidad.
3. Evaluar oportunidades mediante reglas explícitas y modelos estadísticos verificables.
4. Calcular el riesgo antes de cada operación.
5. Ejecutar operaciones simuladas y registrar cada decisión.
6. Medir resultados netos de comisiones y deslizamiento estimado.
7. Comparar estrategias y evaluar mejoras sin modificar automáticamente una estrategia activa.
8. Informar al usuario del estado del sistema, las señales, las operaciones y los riesgos.

**Principio rector:** preservar el capital y evitar operaciones de baja calidad tiene prioridad sobre la frecuencia de operación. El bot debe poder decidir no operar.

No existe un bot sin errores ni un método que garantice ganancias. El objetivo de ingeniería es reducir fallos, limitar daños, medir el rendimiento con rigor y comunicar claramente la incertidumbre.

## 2. Alcance por etapas

### Incluido en la primera versión

- Aplicación Android con panel de control.
- Servicio backend y motor Python desplegables de forma independiente.
- Datos de mercado reales en modo de solo lectura.
- Lista configurable de pares y marcos temporales.
- Indicadores técnicos y análisis estadístico.
- Motor de señales con explicación de cada decisión.
- Simulador de órdenes con comisiones y deslizamiento configurables.
- Saldo virtual, posiciones, operaciones e historial.
- Gestión de riesgo con límites duros.
- Backtesting reproducible y métricas de rendimiento.
- Registro, monitorización, alertas y pruebas automatizadas.

### Fuera del alcance inicial

- Envío de órdenes con dinero real.
- Retiros, transferencias o custodia de fondos.
- Promesas de rentabilidad o de porcentaje de acierto.
- Aprendizaje autónomo que cambie estrategias en producción.
- Ejecución sin límites de riesgo o sin trazabilidad.

La operación real solo podrá considerarse en una fase posterior, con autorización explícita, revisión de seguridad, permisos mínimos y un periodo de validación satisfactorio en simulación.

## 3. Experiencia de usuario y pantallas

La interfaz será moderna, oscura, minimalista y con acentos vibrantes. Debe priorizar legibilidad, jerarquía visual y controles claros; no debe saturar la pantalla.

### 3.1 Inicio / Dashboard

Mostrar:
- Saldo virtual total y efectivo virtual disponible.
- Patrimonio virtual, posiciones abiertas y exposición.
- Resultado diario y acumulado, neto de costes.
- Drawdown actual y límite diario restante.
- Estado del motor y última actualización de datos.
- Estrategia activa y universo de activos supervisados.
- Señales recientes y operaciones abiertas.
- Acciones claras para iniciar, pausar y detener el bot.

Los resultados deben distinguir siempre entre valores realizados y no realizados.

### 3.2 Inteligencia

- Resumen de tendencia y régimen de mercado.
- Señales por activo y marco temporal.
- Componentes que contribuyeron a la puntuación.
- Nivel de confianza calibrado, si existe validación suficiente.
- Razones para aceptar o rechazar una oportunidad.
- Datos usados y hora de cálculo.

Una puntuación de 0 a 100 es un índice interno de calidad, no una probabilidad de ganar, salvo que haya sido calibrada y validada expresamente como tal.

### 3.3 Mercados

- Lista de pares supervisados.
- Precio, variación, volumen y spread cuando estén disponibles.
- Gráficos de velas y volumen.
- Indicadores seleccionables.
- Estado de conexión y frescura de los datos.

### 3.4 Mi bot

- Iniciar, pausar y detener.
- Modo actual: simulación.
- Estrategia y parámetros activos.
- Último ciclo de análisis.
- Motivo de pausa o bloqueo.
- Estado de conexión y salud del servicio.

### 3.5 Operaciones

- Posiciones abiertas y cerradas.
- Precio de entrada y salida.
- Tamaño, comisiones y deslizamiento.
- Stop Loss y Take Profit simulados.
- Resultado bruto y neto.
- Motivo de entrada y salida.
- Identificador único de operación.

### 3.6 Protección

- Riesgo máximo por operación.
- Pérdida máxima diaria.
- Drawdown máximo permitido.
- Exposición máxima total y por activo.
- Número máximo de posiciones simultáneas.
- Botón de parada de emergencia.
- Registro de eventos de seguridad.

### 3.7 Laboratorio

- Backtesting por estrategia y activo.
- Periodo, marco temporal y costes configurables.
- Separación entre entrenamiento, validación y prueba.
- Comparación de curvas de capital.
- Métricas, operaciones y drawdown.
- Exportación de resultados reproducibles.

### 3.8 Aprendizaje

- Historial de versiones de estrategias.
- Comparación de modelos y parámetros.
- Resultados fuera de muestra.
- Detección de degradación.
- Propuestas de mejora pendientes de aprobación.

### 3.9 Historial y configuración

- Registro cronológico de señales, órdenes simuladas, errores y cambios de configuración.
- Preferencias de usuario.
- Gestión de conexiones y credenciales.
- Exportación y respaldo de datos.

## 4. Arquitectura general

La aplicación móvil no será responsable de ejecutar el ciclo de trading. El motor deberá funcionar en un servidor independiente para que pueda continuar aunque Android esté cerrado.

Flujo lógico:

```text
Proveedor de mercado
       |
       v
Adaptador de datos -> Validación y normalización
       |
       v
Motor de análisis -> Estrategias -> Evaluador de señales
       |                              |
       |                              v
       +----------------------> Motor de riesgo
                                      |
                                      v
                              Simulador de ejecución
                                      |
                                      v
                          Libro de posiciones y saldo
                                      |
                       +--------------+--------------+
                       |                             |
                       v                             v
                 Base de datos                API / WebSocket
                                                     |
                                                     v
                                             Aplicación Android
```

### 4.1 Aplicación Android

Tecnología propuesta:
- Kotlin.
- Jetpack Compose.
- Arquitectura por capas (UI, dominio, datos).
- ViewModel y flujo de estado observable.
- Cliente HTTPS para API y WebSocket seguro.
- Almacenamiento local solo para caché y preferencias no sensibles.

La aplicación debe representar el estado confirmado por el servidor; no debe inventar saldos ni ejecutar cálculos financieros críticos localmente.

### 4.2 Backend

Tecnología propuesta:
- Python y FastAPI.
- API REST para consultas y configuración.
- WebSocket para eventos y actualizaciones.
- Autenticación y autorización.
- Validación estricta de entradas.
- Registro de auditoría.

### 4.3 Motor de trading

Módulos separados:
- `market_data`: conectores, velas, ticker, profundidad y normalización.
- `data_quality`: frescura, huecos, duplicados y coherencia.
- `indicators`: indicadores técnicos.
- `market_regime`: tendencia, rango y volatilidad.
- `strategies`: estrategias independientes y versionadas.
- `signal_engine`: agregación y explicación de señales.
- `risk_manager`: límites duros y tamaño de posición.
- `execution`: simulador y abstracción de órdenes.
- `portfolio`: efectivo, posiciones y exposición.
- `backtesting`: simulación histórica sin sesgos conocidos.
- `evaluation`: métricas y comparación.
- `learning`: entrenamiento experimental y control de versiones.

### 4.4 Persistencia

PostgreSQL será la fuente de verdad para:
- Usuarios y preferencias.
- Configuración versionada.
- Datos de mercado necesarios para reproducibilidad.
- Señales y decisiones.
- Órdenes simuladas y ejecuciones.
- Posiciones y movimientos de saldo.
- Resultados de backtesting.
- Auditoría y eventos del sistema.

Los movimientos del libro virtual deben ser transaccionales e idempotentes. El saldo no se actualizará mediante operaciones ambiguas o duplicadas.

## 5. Datos de mercado

La primera integración propuesta es Binance para lectura de datos públicos. La implementación debe consultar la documentación oficial vigente y respetar límites de uso del proveedor.

Datos posibles:
- Velas OHLCV.
- Último precio y ticker.
- Volumen.
- Spread y libro de órdenes, si se integra correctamente.
- Estado de conexión y hora de recepción.

### Validaciones obligatorias

Antes de permitir que los datos alimenten una señal:
- Comprobar que el símbolo esté permitido.
- Validar tipos, rangos y timestamps.
- Detectar velas duplicadas o fuera de orden.
- Detectar huecos en series.
- Rechazar datos incompletos o atrasados.
- Comprobar coherencia OHLC.
- Registrar origen y hora de recepción.

Si los datos son obsoletos, inconsistentes o la conexión está degradada, el motor debe bloquear nuevas operaciones y mostrar el motivo. Nunca debe interpretar la ausencia de datos como una señal de compra o venta.

## 6. Motor de inteligencia

El motor combinará módulos independientes. Cada módulo produce una evaluación estructurada y explicable; el evaluador central aplica reglas de elegibilidad.

### 6.1 Análisis técnico

Indicadores posibles:
- Medias móviles simples y exponenciales.
- RSI.
- MACD.
- ATR.
- Bandas de Bollinger.
- VWAP cuando los datos lo permitan.
- Máximos, mínimos y niveles de soporte/resistencia calculados.

Los indicadores no son señales por sí solos. Sus parámetros y uso deben quedar documentados y probados.

### 6.2 Análisis de mercado

- Tendencia frente a rango lateral.
- Momentum.
- Volatilidad.
- Volumen relativo.
- Liquidez y spread.
- Profundidad y desequilibrio del libro, si hay datos fiables.

### 6.3 Contexto y eventos

La arquitectura podrá incorporar calendario económico o noticias en una fase posterior. La ausencia de una fuente fiable debe ser explícita; no se deben inventar titulares ni inferir eventos no verificados.

### 6.4 Evaluación de oportunidades

Cada señal debe incluir:
- Activo y marco temporal.
- Dirección propuesta.
- Timestamp y datos de origen.
- Versión de estrategia.
- Componentes y puntuaciones.
- Condiciones cumplidas y fallidas.
- Entrada, invalidación y salida propuestas.
- Riesgo estimado y costes.
- Decisión final: aceptar o rechazar.
- Motivo legible.

La puntuación interna debe validarse con datos fuera de muestra. No se etiquetará como probabilidad de éxito sin calibración estadística.

## 7. Estrategias

El sistema admitirá varias estrategias desacopladas, por ejemplo:
- Seguimiento de tendencia.
- Reversión a la media.
- Ruptura de rango.
- Momentum.

Estas son familias candidatas, no estrategias probadas ni recomendaciones de inversión. Cada estrategia tendrá:
- Identificador y versión.
- Parámetros explícitos.
- Activos y marcos permitidos.
- Condiciones de entrada y salida.
- Condiciones de no operación.
- Costes y supuestos.
- Resultados de pruebas y fecha de validación.

El motor no debe mezclar señales incompatibles sin una regla definida. Si existe conflicto o falta de consenso, la decisión segura por defecto será no abrir una operación.

## 8. Gestión de riesgo

La gestión de riesgo es un componente obligatorio e independiente de las estrategias. Ninguna estrategia podrá saltarse sus límites.

Controles mínimos:
- Riesgo máximo por operación.
- Pérdida máxima diaria.
- Drawdown máximo de cartera.
- Exposición máxima total.
- Exposición máxima por activo.
- Número máximo de posiciones.
- Tamaño mínimo y máximo de orden.
- Spread máximo permitido.
- Volatilidad máxima permitida.
- Stop Loss requerido.
- Bloqueo ante datos atrasados o fallos de ejecución.

### 8.1 Cálculo de tamaño

El tamaño de posición se calculará a partir del presupuesto de riesgo y la distancia entre entrada e invalidación, ajustado por comisiones y deslizamiento estimado.

Ejemplo meramente ilustrativo:
- Saldo virtual: 1.000 USDT.
- Riesgo configurado: 0,5 %.
- Presupuesto de pérdida: 5 USDT antes de ajustes.
- Distancia al stop: debe determinarse según la estrategia.
- Tamaño: se calcula, no se fija arbitrariamente.

No confundir el valor nocional de una posición con la cantidad que se arriesga. El motor debe contemplar redondeos, mínimos del mercado y costes. Si no puede cumplir los límites, debe rechazar la operación.

### 8.2 Interruptor de emergencia

La parada de emergencia debe:
1. Bloquear inmediatamente nuevas entradas.
2. Cancelar órdenes simuladas pendientes.
3. Mantener el estado de posiciones visible.
4. Registrar quién o qué activó la parada y por qué.
5. Requerir una acción explícita para reanudar.

En la primera versión no existen órdenes reales que liquidar. En una futura integración real, la política de manejo de posiciones abiertas deberá definirse y probarse antes de habilitarla.

## 9. Simulación y ejecución

La primera versión utilizará exclusivamente paper trading.

El simulador debe modelar:
- Comisiones maker/taker configurables.
- Spread.
- Deslizamiento.
- Latencia simulada, si procede.
- Reglas de precisión y tamaño mínimo.
- Ejecuciones parciales cuando el modelo las soporte.
- Stop Loss y Take Profit.
- Rechazos y errores de orden.

No se debe asumir que una orden se ejecuta al precio exacto de una vela histórica. El modelo de ejecución debe documentar sus supuestos y evitar usar información futura.

Cada orden tendrá un identificador idempotente para impedir duplicaciones en reintentos.

## 10. Backtesting y validación

El backtesting debe ser reproducible y evitar:
- Look-ahead bias (uso de información futura).
- Survivorship bias.
- Sobreajuste de parámetros.
- Leakage entre entrenamiento y prueba.
- Optimización sobre el mismo periodo usado para reportar resultados.

Proceso mínimo:
1. Definir hipótesis y estrategia antes de probar.
2. Separar datos cronológicamente en entrenamiento, validación y prueba.
3. Incluir comisiones, spread y deslizamiento.
4. Ejecutar pruebas en diferentes regímenes de mercado.
5. Realizar análisis de sensibilidad.
6. Registrar versión de datos, código y parámetros.
7. Pasar a paper trading en tiempo real.
8. Comparar resultados simulados con los resultados esperados.

### Métricas

- Rentabilidad neta.
- Expectativa por operación.
- Porcentaje de operaciones ganadoras.
- Ganancia media y pérdida media.
- Profit factor.
- Drawdown máximo.
- Sharpe y Sortino cuando sean estadísticamente apropiados.
- Exposición y rotación.
- Número de operaciones.
- Costes totales.
- Rendimiento por activo, estrategia y régimen.

No se aceptará una estrategia por una racha corta ni por una sola métrica. Los umbrales de aprobación se definirán antes de evaluar los resultados, no después de verlos.

## 11. Aprendizaje y mejora controlada

El sistema podrá experimentar con modelos estadísticos o de machine learning, pero el aprendizaje no modificará directamente una estrategia en producción.

Ciclo propuesto:
1. Registrar señales, contexto y resultados.
2. Crear un conjunto de datos versionado.
3. Entrenar un candidato en entorno aislado.
4. Compararlo con una línea base.
5. Validarlo fuera de muestra y con costes.
6. Ejecutar pruebas de robustez.
7. Someterlo a paper trading.
8. Aprobar manualmente una versión nueva.
9. Mantener la posibilidad de volver a la versión anterior.

Se vigilarán degradación de datos, cambios de distribución y pérdida de rendimiento. Si el modelo no demuestra mejora robusta, se conserva la versión actual o se desactiva.

## 12. API propuesta

Rutas iniciales orientativas:
- `GET /health`: salud del backend.
- `GET /api/v1/dashboard`: resumen de cartera y bot.
- `GET /api/v1/markets`: mercados disponibles.
- `GET /api/v1/market-data/{symbol}`: datos de mercado.
- `GET /api/v1/signals`: señales recientes.
- `GET /api/v1/positions`: posiciones virtuales.
- `GET /api/v1/trades`: operaciones.
- `GET /api/v1/risk`: límites y estado de riesgo.
- `POST /api/v1/bot/start`: iniciar simulación.
- `POST /api/v1/bot/pause`: pausar entradas.
- `POST /api/v1/bot/stop`: detener el bot.
- `POST /api/v1/emergency-stop`: activar parada de emergencia.
- `GET /api/v1/backtests`: consultar pruebas.
- `POST /api/v1/backtests`: lanzar backtest autorizado.

Todas las rutas de escritura requieren autenticación, autorización, validación, protección contra repetición y registro de auditoría. Los nombres podrán cambiar al implementar el contrato definitivo.

## 13. Seguridad y privacidad

- No almacenar claves API en el código fuente ni en la aplicación móvil.
- Usar variables de entorno o un gestor de secretos.
- No solicitar permisos de retiro.
- En la primera versión, usar únicamente endpoints públicos de mercado.
- HTTPS obligatorio y WebSocket seguro.
- Autenticación robusta y autorización por rol.
- Limitar frecuencia de peticiones.
- Validar y sanear entradas.
- No registrar secretos ni tokens.
- Mantener dependencias actualizadas.
- Separar entornos de desarrollo, pruebas y producción.
- Copias de seguridad y pruebas de restauración.
- Registrar cambios de configuración y eventos críticos.

## 14. Disponibilidad y manejo de fallos

El motor podrá funcionar 24/7 en un servidor, pero no se prometerá disponibilidad absoluta.

Comportamientos seguros:
- Si se pierde conexión, bloquear nuevas operaciones.
- Si los datos se atrasan, invalidar señales.
- Si la base de datos no confirma una transacción, no asumir que el saldo cambió.
- Si se reinicia el proceso, reconstruir el estado desde datos persistidos.
- Si hay una orden duplicada, detectarla por su clave idempotente.
- Si hay una excepción no controlada, detener el flujo de nuevas operaciones y emitir una alerta.
- Si se alcanza un límite de riesgo, bloquear nuevas entradas.
- Si hay discrepancia de estado, detener la ejecución y requerir reconciliación.

## 15. Observabilidad y auditoría

Cada ciclo debe permitir reconstruir:
- Qué datos recibió el sistema.
- Qué estrategia y versión evaluó.
- Qué condiciones comprobó.
- Qué puntuaciones calculó.
- Qué decisión tomó y por qué.
- Qué límites de riesgo aplicó.
- Qué orden simuló.
- Qué resultado obtuvo.
- Qué error o alerta ocurrió.

Métricas operativas:
- Estado de conectores.
- Latencia de datos.
- Edad del último dato.
- Errores por módulo.
- Tiempo de ciclo.
- Estado de base de datos.
- Uso de recursos.
- Estado del bot y última actividad.

## 16. Estructura propuesta del repositorio

```text
Trading-Inteligente/
├── android/
│   └── app/
├── backend/
│   ├── api/
│   ├── auth/
│   ├── database/
│   ├── schemas/
│   └── websocket/
├── engine/
│   ├── market_data/
│   ├── data_quality/
│   ├── indicators/
│   ├── market_regime/
│   ├── strategies/
│   ├── signal_engine/
│   ├── risk_manager/
│   ├── execution/
│   ├── portfolio/
│   ├── backtesting/
│   ├── evaluation/
│   └── learning/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── security/
│   └── simulation/
├── docs/
│   ├── INFORME_MAESTRO_TRADING_INTELIGENTE.md
│   ├── ARQUITECTURA.md
│   ├── GESTION_DE_RIESGO.md
│   └── PLAN_DE_PRUEBAS.md
├── .env.example
├── .gitignore
├── docker-compose.yml
├── README.md
└── requirements.txt
```

Esta estructura es una propuesta objetivo. Los directorios se crearán conforme se implemente cada componente; no se deben presentar como código funcional hasta que existan y pasen pruebas.

## 17. Plan de desarrollo

### Fase 1 — Fundamentos y prototipo funcional
- Confirmar estructura del repositorio.
- Definir contrato API y modelo de datos.
- Crear backend y health check.
- Crear aplicación Android y navegación.
- Implementar dashboard con datos simulados claramente etiquetados.

**Salida:** aplicación instalable que muestra datos de demostración sin confundirlos con datos reales.

### Fase 2 — Datos de mercado
- Implementar adaptador de datos públicos.
- Validar velas y timestamps.
- Gestionar desconexiones y límites del proveedor.
- Mostrar mercados y gráficos.

**Salida:** datos reales de solo lectura con indicador de frescura y estado de conexión.

### Fase 3 — Análisis y señales
- Implementar indicadores.
- Implementar estrategias iniciales.
- Crear evaluador de señales explicable.
- Registrar decisiones y motivos de rechazo.

**Salida:** señales reproducibles; todavía sin dinero real.

### Fase 4 — Riesgo y paper trading
- Libro virtual transaccional.
- Simulador con costes.
- Stop Loss y Take Profit.
- Límites de riesgo y parada de emergencia.
- Operaciones e historial.

**Salida:** bot autónomo en simulación con trazabilidad completa.

### Fase 5 — Backtesting y laboratorio
- Motor histórico sin sesgo de futuro.
- Métricas y comparación.
- Validación fuera de muestra.
- Pruebas de robustez y sensibilidad.

**Salida:** evidencia reproducible del comportamiento de cada estrategia.

### Fase 6 — Estabilidad y evaluación prolongada
- Pruebas de fallos y recuperación.
- Auditoría de seguridad.
- Paper trading prolongado.
- Revisión de resultados y costes.
- Corrección de defectos.

**Salida:** informe de estabilidad y rendimiento, sin prometer beneficios futuros.

### Fase 7 — Evaluación de operación real (no habilitada por defecto)
Solo se podrá considerar tras autorización expresa y revisión independiente. Requerirá claves con permisos mínimos, sin retiros, límites estrictos, monitorización, pruebas de reconciliación y mecanismo de parada. La decisión de habilitarla será separada de este documento.

## 18. Criterios globales de aceptación

La aplicación no se considerará lista para una fase hasta que:
- El código compile y las pruebas correspondientes pasen.
- Los datos inválidos o atrasados bloqueen nuevas operaciones.
- Los límites de riesgo no puedan ser omitidos por una estrategia.
- Los reintentos no dupliquen órdenes ni movimientos.
- El saldo virtual concilie con el libro de movimientos.
- El sistema sobreviva a reinicios sin perder el estado confirmado.
- Cada decisión pueda auditarse.
- Los costes estén incluidos en resultados.
- El backtesting tenga controles contra sesgos.
- La interfaz distinga datos reales, simulados y estimados.
- Los errores se comuniquen sin ocultarlos.

## 19. Decisiones iniciales del producto

| Elemento | Decisión inicial |
|---|---|
| Nombre | Trading Inteligente |
| Plataforma | Android |
| Interfaz | Oscura, minimalista y visual |
| Motor | Python independiente |
| Backend | FastAPI |
| Base de datos | PostgreSQL |
| Mercado inicial | Criptomonedas |
| Proveedor inicial | Binance, datos públicos |
| Modo inicial | Paper trading |
| Funcionamiento | Servicio continuo en servidor |
| Estrategias | Múltiples, versionadas |
| Decisiones | Automáticas dentro de límites |
| Riesgo | Obligatorio y centralizado |
| Aprendizaje | Experimental y aprobado antes de desplegar |
| Trading real | Deshabilitado inicialmente |

## 20. Próximo paso técnico

El siguiente trabajo debe comenzar por inspeccionar el repositorio y crear la base del proyecto: README, documentación de arquitectura, backend mínimo con health check, configuración segura y pruebas iniciales. Después se construirá cada módulo de forma incremental.

**Regla de entrega:** no marcar una función como terminada hasta que esté implementada, probada y conectada a la interfaz correspondiente. No afirmar que el bot es rentable sin resultados reproducibles y evidencia fuera de muestra.

---

*Fin del informe maestro. Este documento debe actualizarse cuando se aprueben cambios de alcance, arquitectura, seguridad o criterios de aceptación.*


---

## Anexo de consolidación — versión oficial

Este anexo unifica las decisiones compartidas por el catálogo funcional y el informe de estructura. En caso de diferencias de redacción, prevalecen estas reglas y el registro de decisiones de `docs/DECISIONES_TECNICAS.md`.

### Orden oficial de construcción y validación

1. Fundamentos del repositorio, contratos, backend mínimo y aplicación Android base.
2. Conexión a datos públicos de mercado en solo lectura y validación de calidad.
3. Indicadores, régimen de mercado y señales explicables.
4. Gestor de riesgo centralizado, cartera virtual y simulador de ejecución.
5. Backtesting reproducible con costes y separación cronológica de datos.
6. Paper trading prolongado, auditoría, monitorización y recuperación.
7. Evaluación independiente de una cuenta demo, únicamente tras superar criterios documentados.
8. Posible evaluación de operativa real en una fase futura, con autorización explícita y revisión de seguridad independiente. Nunca se activa automáticamente.

### Semántica oficial de los controles del bot

- **Pausar:** bloquea nuevas entradas. El servicio continúa supervisando y gestionando las posiciones existentes conforme a sus reglas de protección. La interfaz debe mostrar claramente esta condición.
- **Detener:** detiene el ciclo operativo según una política explícita y deja visible el estado de las posiciones; no debe interpretarse como liquidación automática.
- **Parada de emergencia:** bloquea inmediatamente nuevas entradas, cancela órdenes simuladas pendientes, conserva visibles las posiciones y registra motivo, hora y origen. Reanudar requiere acción explícita.
- Ningún control debe comunicar que una posición fue cerrada si el motor no confirmó ese cierre.

### Autoridad documental

- Este informe define la arquitectura, los requisitos técnicos y los controles del sistema.
- `CARACTERISTICAS_Y_EJEMPLOS.md` define las pantallas y el comportamiento observable por el usuario.
- `INFORME_ESTRUCTURA_PROYECTO.md` registra el estado real del repositorio y la organización prevista.
- `DECISIONES_TECNICAS.md` registra las decisiones transversales aprobadas y sus cambios.

La documentación describe el producto previsto; no demuestra implementación, funcionamiento en producción ni rentabilidad.
