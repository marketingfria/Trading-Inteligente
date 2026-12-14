# Estado de implementación — Trading Inteligente

**Snapshot histórico:** 7 de diciembre de 2026. Para el estado posterior de Android, runtime compartido y contratos portables, consultar `docs/ESTADO_Y_CONTINUIDAD.md` y `docs/AUDITORIA_CONTINUIDAD_2026-12-09.md`.  
**Rama:** feature/market-data-health-monitoring (PR #1; pendiente de integración en main)  
**Plataforma objetivo inicial:** Android + backend Python  
**Modo permitido en esta fase:** PAPER (simulación), sin dinero real.

## Resumen ejecutivo

El repositorio contiene una API FastAPI, persistencia SQLAlchemy/Alembic validada en CI con SQLite y PostgreSQL 16, servicios de cartera/riesgo/reservas PAPER y un motor Python que permanece detenido. Las entregas 18A–18C incorporan descarga histórica OHLCV Binance Spot de solo lectura, firma Ed25519, persistencia/recuperación verificable y backtesting walk-forward autenticado desde datos persistidos. Estas capacidades son internas y no exponen endpoints de ingestión/backtest ni activan un bot autónomo. El feed en vivo sigue desactivado por defecto; no se ha verificado conectividad real con Binance, no hay matching/fills ni órdenes reales. Existe un prototipo Android Kotlin + Chaquopy con APK de diagnóstico en una rama de trabajo; no tiene Foreground Service ni ciclo PAPER integrado. No existe un despliegue permanente.

## Componentes y estado real

| Componente | Estado | Alcance |
|---|---|---|
| FastAPI | Inicial + ciclo de vida del feed opcional | Salud, estado, cartera, movimientos, conciliación, riesgo y estado del feed. |
| SQLAlchemy/Alembic | Implementado inicialmente | Persistencia relacional y migración inicial. |
| SQLite | Validación local/CI | Base por defecto cuando no se configura DATABASE_URL. |
| PostgreSQL | Validado en CI | Migración y pruebas automatizadas contra PostgreSQL 16, incluidas aperturas concurrentes del guard. No equivale a producción. |
| Libro contable virtual | Inicial | Capital inicial, depósitos, retiros, idempotencia y conciliación. |
| Riesgo | Cálculo informativo + guard transaccional interno | El endpoint informativo deriva saldo/exposición de DB; el servicio interno revalida y puede crear/cerrar registros paper atómicamente. No hay API pública ni ejecución de órdenes. |
| Motor Python | Esqueleto | Snapshot inicial detenido; no consume mercado ni genera órdenes. |
| Datos de mercado | Adaptador integrado, activación opt-in | Binance Spot público; desactivado por defecto. Sin conexión real verificada ni integración con órdenes. |
| Registro de posiciones paper | Servicio interno inicial | Apertura/cierre transaccional, idempotencia y auditoría; sin endpoints públicos, sin órdenes ni integración con el motor. |
| Órdenes paper | Intenciones internas iniciales | Registra MARKET/LIMIT como `AWAITING_PRICE` y permite cancelación local; no evalúa riesgo, no reserva exposición ni ejecuta/fill. |
| Android | Prototipo de diagnóstico | Kotlin + Chaquopy y APK de diagnóstico existen en rama de trabajo; no hay Foreground Service ni ciclo PAPER integrado. Ver bitácora actualizada. |

| Proveedores de referencia PERCENT_PRICE | Implementados de forma aislada | Referencia Binance, promedio exacto, última operación y VWAP exacto; todavía sin integración en evaluación ni aprobación. |
| Selector de referencia PERCENT_PRICE | Implementado; CI #332 success | Aplica precedencia de referencia primaria, promedio exacto, VWAP exacto por ventana y última operación cuando avgPriceMins=0. Fail-closed ante fuentes inválidas. |

## Endpoints disponibles

- `GET /health`: comprueba que la API responde; no verifica por sí solo la base de datos.
- `GET /api/v1/system/status`: devuelve el estado inicial conservador.
- `GET /api/v1/market-data/status`: informa el estado y contadores del feed opcional.
- `GET /api/v1/market-data/health`: informa salud y frescura por símbolo; `execution_authorized=false`.
- `POST /api/v1/portfolio`: crea la cartera virtual con 1000 USDT por defecto o un capital inicial configurado.
- `GET /api/v1/portfolio`: devuelve cartera y libro contable.
- `POST /api/v1/portfolio/deposits`: registra un depósito virtual idempotente.
- `POST /api/v1/portfolio/withdrawals`: registra un retiro virtual idempotente y rechaza saldo insuficiente.
- `GET /api/v1/portfolio/reconciliation`: comprueba invariantes internas del libro.
- `POST /api/v1/risk/position-size`: calcula tamaño y registra la evaluación; `approved_for_simulation=false`.
- `GET /api/v1/risk/assessments`: devuelve el historial reciente de evaluaciones informativas.

Estado inicial del sistema: `STOPPED`, modo `PAPER`, `live_trading_enabled=false` y `engine_connected=false`. No representa un motor en ejecución.

## Persistencia y movimientos

- SQLAlchemy 2.x, Alembic y Psycopg 3.
- `DATABASE_URL` permite seleccionar PostgreSQL; sin ella se usa SQLite local.
- La creación de cartera y su asiento inicial ocurren en una transacción.
- Cada movimiento tiene una clave idempotente única.
- Los retiros se registran como importe negativo y no pueden superar el saldo.
- El saldo disponible se deriva de la suma del libro; no hay una segunda cifra materializada independiente.
- La conciliación verifica capital inicial, tipo/signo, moneda y saldo acumulado. No compara contra un saldo externo.

## Riesgo y seguridad

- El cálculo utiliza límites provisionales: 1% del equity para pérdida estimada hasta stop más costes y 10% del equity como exposición nocional agregada máxima.
- Acepta estimaciones de comisión, spread y deslizamiento de ida y vuelta en puntos básicos. El endpoint obtiene equity y exposición desde PostgreSQL/SQLite, no desde valores efectivos enviados por el cliente.
- Calcula el tamaño más restrictivo entre presupuesto de pérdida y capacidad nocional restante; redondea la pérdida estimada de forma conservadora.
- La exposición nocional se obtiene automáticamente sumando `notional_usdt` de posiciones persistidas con estado `OPEN`; las posiciones `CLOSED` quedan excluidas. La API ya no acepta equity ni exposición como parámetros efectivos del cliente.
- El equity usado es el saldo disponible derivado del libro contable. Es un proxy de efectivo y todavía no incorpora valoración a mercado ni P&L no realizado.
- `PaperPositionService` abre/cierra registros internamente, bloqueando la cartera, revalidando riesgo y registrando auditoría en una transacción. No hay endpoint público ni integración con el motor.
- `PaperOrderService` registra intenciones MARKET/LIMIT `AWAITING_PRICE` y cancelaciones locales, pero no evalúa riesgo ni crea posiciones. Faltan cotizaciones verificadas, reglas de lote/tick, valoración mark-to-market, costes reales, P&L de cierre, matching/fills y conexión del guard al motor.
- Los porcentajes siguen siendo provisionales y no constituyen una política de riesgo aprobada definitivamente.
- No se conectan claves de exchange ni se envían órdenes reales.
- No se habilita trading real ni custodia de fondos.

## Verificación automatizada

- Run #57 terminó correctamente: instalación, migración y pruebas sobre SQLite.
- Run #59 terminó correctamente con PostgreSQL 16, migración Alembic y pruebas de retiros simultáneos.
- Run #61 terminó correctamente con PostgreSQL 16, incluida la prueba de depósitos concurrentes con la misma clave idempotente.
- Runs #67–#70 validaron la ampliación del cálculo de riesgo con costes y exposición de entrada.
- La nueva migración `0002_risk_assessments` y el historial de auditoría se están validando en el run #78. No declararlos superados hasta confirmar su resultado.

## Ejecutar localmente

Desde la raíz del repositorio:

```bash
pip install -e "backend[dev]" -e engine
cd backend
alembic upgrade head
uvicorn app.main:app --reload
```

Para PostgreSQL, definir antes `DATABASE_URL` con una cadena `postgresql+psycopg://...`. No guardar credenciales en el repositorio.

Pruebas:

```bash
pytest backend/tests engine/tests
```

## Próximos pasos — orden obligatorio

1. Confirmar CI de la migración de posiciones y la exposición derivada desde PostgreSQL.
2. Validar CI PostgreSQL de la migración 0005 y del ciclo de vida de intenciones paper; mantenerlo sin endpoint público, matching ni conexión al motor.
3. Añadir reglas de precisión de precio/cantidad, comisiones reales del mercado y límites por símbolo.
4. Incorporar datos públicos de mercado en solo lectura y validar calidad/latencia.
5. Diseñar órdenes simuladas y posiciones solo después de conectar y probar todos los controles de riesgo.
6. Crear la aplicación Android y conectarla al backend.

**Regla de estado:** no marcar un componente como funcional por estar documentado o tener estructura. Solo se considera verificado cuando el código está integrado y las pruebas correspondientes pasan.


## Entrega 10 — guard transaccional interno de posiciones

### Código incorporado

- `backend/app/schemas/positions.py`: contratos internos para apertura, cierre y respuesta.
- `backend/app/services/paper_position_service.py`: servicio de apertura/cierre.
- `backend/app/db/models.py`: stop de la posición, claves idempotentes y modelo `PositionAuditModel`.
- `backend/alembic/versions/0004_position_execution_guard.py`: migración de campos y tabla de auditoría.
- `backend/tests/test_risk_api.py`: pruebas de apertura, rechazo por exceso de tamaño, idempotencia, cierre, exclusión de exposición y concurrencia.

### Invariantes de apertura

1. Bloquea la fila singleton de cartera.
2. Lee el saldo del libro y el nocional de posiciones `OPEN` desde la base de datos.
3. Recalcula el tamaño con el gestor de riesgo central.
4. Rechaza una cantidad solicitada superior al máximo sugerido.
5. Inserta posición y auditoría en la misma transacción.
6. Requiere clave idempotente y no acepta equity ni exposición desde el llamador.

### Invariantes de cierre

- Bloquea la misma fila de cartera.
- Comprueba que la posición pertenezca a la cartera y esté `OPEN`.
- Cambia a `CLOSED` y registra auditoría dentro de la misma transacción.
- No calcula precio de salida, P&L ni acredita efectivo; cierre aquí solo retira la exposición del agregado de posiciones abiertas.

### Límites

- El servicio es interno y no tiene endpoints públicos.
- No crea órdenes paper ni conecta con el motor.
- El control solo serializa escritores que usen este servicio y bloqueen la misma fila de cartera. Los futuros componentes no deben insertar directamente en `paper_positions`.
- Los límites del 1% y 10% siguen siendo provisionales.
- La verificación de CI de esta entrega quedó superada en el run #118 para el SHA `46e158230d10933a2b2569ec30fc7e1e80b3756f`.


### Verificación final de la entrega 10

- GitHub Actions run **#118**: [resultado del workflow](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47458331105).
- SHA comprobado: `46e158230d10933a2b2569ec30fc7e1e80b3756f`.
- Resultado: **success**.
- Pasos confirmados: instalación de backend y engine, migración Alembic en SQLite, migración Alembic en PostgreSQL 16 y suite completa de pruebas contra PostgreSQL.
- Las pruebas incluyen apertura permitida, rechazo por exceso del tamaño, idempotencia, cierre, actualización de exposición, reutilización conflictiva de claves, cartera inexistente y dos aperturas concurrentes que no pueden consumir conjuntamente más del límite.

Esto valida el comportamiento automatizado del servicio interno en el entorno CI. No es despliegue productivo, no verifica un exchange ni habilita órdenes paper o reales.


## Entrega 11 — intenciones de órdenes paper

### Componentes añadidos

- `backend/app/schemas/orders.py`: contratos para crear y cancelar una intención de orden.
- `backend/app/services/paper_order_service.py`: servicio interno para registrar y cancelar intenciones.
- `backend/app/db/models.py`: modelos `PaperOrderModel` y `PaperOrderEventModel`.
- `backend/alembic/versions/0005_paper_order_intents.py`: migración de órdenes y eventos.
- `backend/tests/test_risk_api.py`: pruebas de idempotencia, validación MARKET/LIMIT, cancelación, no reserva de exposición y cartera inexistente.

### Semántica actual

- Crear MARKET/LIMIT registra `AWAITING_PRICE`.
- Cada creación queda auditada como `CREATED`.
- Cancelar cambia a `CANCELLED` y registra evento.
- `risk_decision` se devuelve como `NOT_EVALUATED`.
- Las intenciones no consumen exposición, no crean posiciones y no se envían a ningún exchange.
- Los servicios no están expuestos por HTTP.

### Lo que falta antes de simular ejecuciones

Feed de precios fiable, normalización y validación de cotizaciones, reglas tick/lot, evaluación de riesgo al precio de ejecución, reserva de exposición, matching de órdenes limit, modelo de fills parciales, costes y reconciliación de posición. El siguiente paso no debe generar fills ficticios con precios manuales no verificados.

### Verificación de la entrega 11

- GitHub Actions run **#130**: [resultado del workflow](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47458932854).
- SHA de código probado: `74c587aaeb8ea96721104ee87f36ee2f41c35955`.
- Resultado: **success**.
- Pasos confirmados: instalación, migración Alembic en SQLite, migración Alembic en PostgreSQL 16 y suite completa de pruebas PostgreSQL.
- Pruebas nuevas: creación de intención sin aprobación ni reserva de exposición, idempotencia, conflicto por datos distintos, cancelación idempotente, reutilización de claves entre acciones, validación de precios MARKET/LIMIT y cartera inexistente.

El run valida el código de la entrega 11. No acredita ejecución simulada ni conexión con mercado. El commit posterior de documentación no modificó código.


## Entrega 12 — primera capa de datos de mercado (validación y persistencia)

### Código incorporado en main

- backend/app/db/models.py: modelo MarketQuoteModel.
- backend/app/services/market_data_service.py: validación, persistencia y consulta de cotizaciones frescas.
- backend/alembic/versions/0006_market_quotes.py: migración para la tabla market_quotes.
- backend/tests/test_market_data.py: pruebas de payload, precisión decimal, spread, símbolo, timestamp, frescura y ausencia de datos.

### Contrato de esta capa

El servicio acepta un evento Binance Spot 24hrTicker ya recibido por un adaptador, valida el timestamp de evento E, símbolo s, bid b, ask a y último precio c. Conserva timestamp de origen y recepción por separado. Los precios deben ser positivos, finitos, con hasta 8 decimales y bid <= ask. Rechaza datos con más de 5 segundos de antigüedad y timestamps más de 2 segundos en el futuro. La consulta vuelve a comprobar la frescura y falla de forma cerrada si no hay cotización vigente.

### Lo que NO está implementado

Todavía no hay cliente WebSocket/REST conectado a Binance, bucle de suscripción, reconexión, health monitoring del feed, endpoint público ni consumidor conectado a PaperOrderService. Esta entrega no cambia estados de órdenes, no reserva exposición, no evalúa riesgo, no crea posiciones y no simula fills. Las pruebas con payloads controlados no equivalen a una conexión real ni a datos en vivo.

### Verificación

El código y la migración se incorporaron a main. GitHub Actions run #142 terminó en success para el SHA 08f0fc3ccf753b45d3b033c45112fcd988907efa. Se confirmaron instalación, migración SQLite, migración PostgreSQL 16 y suite completa contra PostgreSQL. La validación corresponde al código de la entrega 12; las actualizaciones documentales posteriores no modifican ese código. El siguiente paso es conectar un adaptador WebSocket real de solo lectura y probar desconexión, reconexión y frescura.


## Entrega 13 — adaptador WebSocket Binance Spot (CI verificado)

### Código añadido

- `backend/app/services/binance_ticker_stream.py`: consumidor asíncrono de streams públicos combinados `@ticker`, con estado local del feed, validación de símbolos suscritos, timeout por silencio, cierre mediante evento y reconexión exponencial limitada.
- `backend/pyproject.toml`: dependencia de ejecución `websockets`.
- `backend/tests/test_binance_ticker_stream.py`: pruebas con socket falso para recepción de evento combinado, rechazo de símbolos no suscritos, configuración y reconexión ante silencio.

### Controles y límites

- Usa `wss://data-stream.binance.vision`, host de streams públicos de datos de mercado; no usa API keys ni endpoints de órdenes.
- La librería gestiona ping/pong: ping cada 20 segundos y timeout de 60 segundos.
- Si no llegan eventos durante 10 segundos, el adaptador cierra ese ciclo y reintenta con espera exponencial limitada de 1 a 30 segundos.
- Los eventos recibidos se envían a `MarketDataService`, que aplica validación de timestamp, precios y frescura antes de persistir.
- El adaptador aún no está conectado al ciclo de vida de FastAPI ni a un supervisor de proceso. No hay feed activo, endpoint de estado ni conexión de órdenes. No cambia órdenes, no reserva exposición, no evalúa riesgo ni crea fills/posiciones.
- Las pruebas usan un conector falso. No demuestran disponibilidad de Binance, conectividad real ni recepción de precios en vivo.

### CI

GitHub Actions run #154 (`47461298810`) terminó `success` para la versión base del adaptador. Después se endureció el manejo de payload JSON malformado y se añadió una prueba adicional. GitHub Actions [run #158](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47461371314) (`47461371314`) terminó `success` para el SHA `4b8e939dd607cd0eab33137d25f4736b3a5173af`. Se confirmaron instalación, migración SQLite, migración PostgreSQL 16 y suite completa PostgreSQL. La entrega 13 queda validada en CI. Esto valida el código y las pruebas automatizadas con sockets falsos; no demuestra conectividad real ni un feed en vivo. El adaptador aún no está arrancado por FastAPI ni por un supervisor.


## Entrega 14 — integración del feed con FastAPI (CI verificado)

### Código incorporado en main

- `backend/app/main.py`: añade `create_app()` y un lifespan que crea `MarketDataService`/`BinanceTickerStream` cuando el feed está habilitado; la tarea se detiene ordenadamente durante el shutdown.
- `GET /api/v1/market-data/status`: devuelve enabled/configured, feed_active, connected, símbolos, mensajes recibidos, cotizaciones aceptadas/rechazadas, reconexiones, timestamp del último mensaje y último error.
- `backend/tests/test_market_data_lifecycle.py`: cubre feed desactivado por defecto, arranque con conector falso, apagado y rechazo de configuración habilitada sin símbolos.
- `backend/app/services/binance_ticker_stream.py` y `backend/tests/test_binance_ticker_stream.py`: al cancelar el servicio, se cancelan y esperan también las tareas internas de recepción/espera; una prueba específica verifica que no quede una recepción colgada.

### Configuración y límites

- `MARKET_DATA_ENABLED` acepta true/false y es false por defecto.
- `MARKET_DATA_SYMBOLS` recibe símbolos separados por comas; si el feed está habilitado y no hay símbolos, FastAPI falla al iniciar.
- El conector se inyecta en pruebas. La CI no debe depender de Binance externo.
- El apagado activa el stop event, cancela la tarea y espera su finalización.
- No se cambia estado de órdenes, no se evalúa riesgo desde el feed, no se reserva exposición y no se crean fills ni posiciones.
- No se usan API keys ni endpoints privados/de órdenes.

### Verificación

Los commits de código de esta entrega son `e392daf2298e72628caea788fede959e3c22f7df` y `cffbb3ac79c5bcb1a10d87a489a53644b3e96bc8`. GitHub Actions run #168 (`47467592204`) terminó **success** para el SHA `cffbb3ac79c5bcb1a10d87a489a53644b3e96bc8`. Se confirmaron instalación, migración SQLite, migración PostgreSQL 16 y suite completa contra PostgreSQL. La entrega 14 queda **verificada en CI**. Las pruebas usan un conector falso: no se ha probado conectividad real con Binance ni recepción de precios en vivo. El run valida el código de la entrega y no habilita ejecución de órdenes.


## Entrega 15 — supervisión de calidad y frescura de cotizaciones (CI verificado en rama)

### Código añadido
- `backend/app/services/market_data_health_service.py`: diagnóstico por símbolo a partir de cotizaciones persistidas y validadas.
- `backend/app/main.py`: endpoint `GET /api/v1/market-data/health`.
- `backend/tests/test_market_data_health.py`: pruebas de cotización fresca, ausente, obsoleta, feed desactivado, espera de primer mensaje y feed detenido.
- `backend/tests/test_market_data_lifecycle.py`: prueba del endpoint de salud cuando el feed está desactivado.

### Estados reportados
- `DISABLED`: feed desactivado por configuración.
- `FEED_STOPPED`: tarea del feed no está activa.
- `DISCONNECTED`: la tarea está activa, pero el socket no está conectado.
- `WAITING_FOR_DATA`: conectado, pero todavía no se ha recibido ningún mensaje o faltan cotizaciones frescas.
- `HEALTHY`: todos los símbolos consultados tienen cotizaciones frescas.
- `DEGRADED`: al menos un símbolo está ausente, obsoleto, inválido o produjo un error de consulta.
- `MISCONFIGURED`: feed habilitado sin símbolos (la configuración ya debe fallar durante startup).

El endpoint devuelve por símbolo el estado, timestamp de origen, edad calculada y precios bid/ask/last cuando hay cotización vigente. `execution_authorized` es siempre `false`: este diagnóstico no autoriza órdenes ni fills.

### Límites
- El estado saludable se basa en snapshots almacenados; no demuestra conectividad externa real ni calidad del exchange.
- Una cotización obsoleta no se devuelve como precio utilizable: el servicio subyacente falla de forma cerrada.
- La capa no modifica órdenes, posiciones, exposición ni decisiones de riesgo.
- La disponibilidad de la base de datos se refleja como estado degradado/error por símbolo, sin exponer detalles internos.
- CI usa conectores y fuentes de prueba; no valida conectividad real a Binance.

### Validación CI y estado del PR
GitHub Actions runs #184 (`47469354295`) y #185 (`47469378290`) terminaron **success** para los cambios de código y documentación de esta rama. Ambos ejecutaron instalación, migración SQLite, migración PostgreSQL 16 y la suite completa contra PostgreSQL. El código de la entrega 15 y las correcciones documentales quedaron validados en GitHub Actions run #187 (`47470077924`), con resultado **success**, para el commit `f52afc88cda39f84b36ce78403ccb0d5feff7ea7`. Se confirmaron instalación, migración SQLite, migración PostgreSQL 16 y suite completa contra PostgreSQL. El PR #1 continúa abierto y en borrador; todavía no está incorporado en `main`. No se ha probado conectividad real con Binance.



## Entrega 16 — evaluación previa de órdenes paper (CI verificado)

### Código incorporado en la rama del PR #1

- `backend/app/db/models.py`: modelo append-only `PaperOrderEvaluationModel`, tabla `paper_order_evaluations`, decisión restringida por CHECK e idempotencia única.
- `backend/alembic/versions/0007_paper_order_evaluations.py`: migración que crea la tabla, la relación con `paper_orders`, la clave idempotente única y el índice por orden.
- `backend/app/services/paper_order_evaluation_service.py`: servicio interno que evalúa una intención persistida usando el estado del feed y una cotización vigente obtenida mediante `MarketDataService`.
- `backend/tests/test_paper_order_evaluation.py`: pruebas de selección de precio LONG/SHORT, límites, bloqueos por feed/precio/política, cancelación, idempotencia y ausencia de efectos laterales.

### Comportamiento verificado

- LONG toma el `ask`; SHORT toma el `bid`.
- Para LIMIT, LONG solo alcanza el límite cuando `ask <= limit_price`; SHORT cuando `bid >= limit_price`.
- Si el feed no está habilitado/activo/conectado, la evaluación queda en `WAITING_FOR_FEED`. Si no hay cotización vigente, queda en `WAITING_FOR_PRICE`.
- Un límite no alcanzado produce `LIMIT_NOT_MET`.
- MARKET y LIMIT alcanzadas quedan bloqueadas como `BLOCKED_RISK_POLICY`, porque no existe una política de riesgo interna aprobada y versionada.
- Una intención cancelada se registra como `CANCELLED`.
- La evaluación se guarda como evento independiente e idempotente. No cambia el estado de la orden original.

### Límites de seguridad — no equivale a ejecución

La Entrega 16 implementa una evaluación previa interna, no un motor de ejecución. No existe endpoint HTTP público para evaluar órdenes; no crea fills, no abre/cierra posiciones, no reserva exposición, no modifica el libro ni el saldo, y no envía órdenes a Binance. Los campos auditados declaran `execution_authorized=false`, `fills_created=false`, `positions_changed=false` y `ledger_changed=false`.

Los límites 1%/10% siguen siendo provisionales y no constituyen una política aprobada. Tampoco se han incorporado todavía reglas verificadas tick-size/step-size/min-notional ni costes internos versionados. El feed Binance permanece desactivado por defecto y no se ha verificado conectividad real ni recepción en vivo. Las pruebas utilizan dependencias controladas/fakes.

**Bloqueo previo a una futura fase de fills:** `PaperPositionService.close_position()` solo cambia el estado del registro; no calcula precio de salida, P&L realizado ni acredita efectivo. No conectar matching/fills hasta diseñar y probar la contabilidad de apertura/cierre, comisiones, P&L, reserva/liberación concurrente de exposición, reglas de mercado y reconciliación.

### Corrección y CI

El run #194 falló por datos contradictorios en una prueba SHORT LIMIT: el test esperaba límite no alcanzado aunque el bid cumplía la condición SHORT. Se corrigió el caso para que el límite fuera 101 con bid 100; la lógica del servicio no necesitó alterarse por ese fallo.

GitHub Actions [run #195](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47471370610) terminó **success** para el commit `f78d5fd32a83aeb511728cbe8c0a8ec4d51a421f`. Se confirmó el job de pruebas completado correctamente, incluidas migraciones SQLite, migraciones PostgreSQL 16 y suite completa contra PostgreSQL.

La validación corresponde al commit de código probado. Este documento actualiza el estado de la rama; no significa que la Entrega 16 esté fusionada en `main`.


### Auditoría técnica adicional — CI #201, #204 y #206 superados

GitHub Actions [run #201](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47472398496) terminó **success** para el commit `c7a21f83cddca9ae92af65be3895a88140853105`. Se confirmaron instalación, migraciones SQLite/PostgreSQL 16 y suite completa PostgreSQL. Ese run incluyó:

- Feed habilitado, activo, conectado y con primer mensaje obligatorio.
- Lectura de cotización, locks de cartera/orden y auditoría en una sola sesión/transacción.
- FK `ON DELETE RESTRICT` en modelo y migración.
- Pruebas PostgreSQL de carrera evaluación/cancelación y retención del historial.

Después de #201 se endureció la frescura de `last_message_at`: máximo 10 segundos y tolerancia de futuro de 2 segundos. Se añadieron pruebas para timestamp obsoleto y timestamp demasiado futuro, y una prueba PostgreSQL de dos evaluaciones concurrentes sobre la misma orden/cotización para verificar idempotencia.

**Verificación final de esta revisión documental:** GitHub Actions [run #204](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47472777082) terminó **success** para el código endurecido, incluido el límite de antigüedad de 10 segundos, tolerancia futura de 2 segundos y la prueba de idempotencia concurrente en PostgreSQL. Posteriormente, el documento y el cuerpo del PR se actualizaron en el SHA `ce94d06912cb76428ad79162a5ac27b398b4fec2`. GitHub Actions [run #206](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47472843188) terminó **success** para ese SHA. El job `tests` y sus pasos de instalación, migración SQLite, migración PostgreSQL 16 y suite completa PostgreSQL finalizaron correctamente.

El PR #1 permanece abierto, en borrador y sin merge. No hay conectividad Binance real verificada ni autorización de ejecución. La Entrega 16 no crea fills, posiciones, reservas de exposición ni movimientos contables.


## Entrega 17 — diseño de contabilidad y liquidación de posiciones paper

**Estado: diseño documentado; implementación pendiente.**

Documento: [DISENO_ENTREGA_17_CONTABILIDAD_POSICIONES.md](DISENO_ENTREGA_17_CONTABILIDAD_POSICIONES.md).

La revisión confirmó que la apertura actual de posiciones no descuenta efectivo del ledger y el cierre solo cambia el estado a `CLOSED`: todavía no registra precio de salida, comisiones, P&L ni crédito de efectivo. El equity usado por el cálculo de riesgo tampoco incluye valoración de posiciones abiertas.

El diseño establece una primera versión limitada a LONG Spot en USDT; SHORT permanece bloqueado hasta diseñar préstamo/margen, colateral e intereses. Define efectivo disponible, reservas separadas, valoración de posiciones, P&L realizado neto, ledger append-only, idempotencia, orden de bloqueos, conciliación y pruebas de concurrencia/rollback.

No se ha añadido código de ejecución, fills ni cambios de saldo. No hay autorización para activar simulación automática. La implementación deberá pasar migraciones y pruebas SQLite/PostgreSQL 16 antes de considerar la contabilidad verificada.



### Entrega 17A — fundamento de reservas de efectivo (implementación inicial)

**Estado: esquema de persistencia añadido; sin servicio de reserva ni integración con órdenes.**

- Se añade `PaperCashReservationModel` y la migración `0008_paper_cash_reservations`.
- Una reserva está asociada a una cartera y a una orden paper, con importe positivo, moneda, clave idempotente y estado `ACTIVE`, `RELEASED` o `CONSUMED`.
- La base de datos impide más de una reserva por orden, claves idempotentes duplicadas, importes no positivos y combinaciones incoherentes entre estado y fecha de resolución.
- La reserva es un registro separado del ledger: crear este esquema no debita efectivo ni crea asientos contables.
- No hay todavía servicio público/interno que cree, consuma o libere reservas. No se conectó con evaluación, órdenes, posiciones ni fills.
- Se añadieron pruebas de persistencia y restricciones de base de datos. La migración y la suite PostgreSQL deben aprobar CI antes de marcar esta base como validada.


### Entrega 17A-2 — contrato seguro del servicio de reservas

**Estado: diseño técnico documentado; servicio todavía bloqueado por política de costes pendiente.**

- CI #212 ([run](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47474195168)) terminó **success** para el esquema de reservas, migración 0008 y pruebas de restricciones/persistencia.
- La revisión de `PaperOrderService` confirmó que crear órdenes no reserva efectivo y cancelar ya bloquea cartera antes que orden.
- Se detectó que los retiros actuales calculan el límite usando solo el ledger; antes de activar reservas deberán restar también las reservas activas.
- Se documentó el contrato en [DISENO_SERVICIO_RESERVAS_PAPER.md](DISENO_SERVICIO_RESERVAS_PAPER.md): solo LIMIT LONG USDT; MARKET y SHORT sin reserva; costes internos versionados; efectivo disponible = ledger menos reservas activas; reserva/cancelación y retiro serializados por bloqueo de cartera.
- No se inventan comisiones ni deslizamiento. Mientras no exista política interna versionada por símbolo, el servicio debe fallar de forma cerrada.
- No se crean reservas activas, fills, posiciones ni asientos nuevos. No se habilita ejecución.


### Entrega 17A-3 — esquema de políticas de costes versionadas

**Estado: código y pruebas añadidos; CI #217 y #218 completados con success. No habilita reservas.**

- Se añade la tabla `paper_cost_policies` mediante migración `0009_paper_cost_policies`.
- Cada versión define símbolo, moneda cotizada, tasa de comisión y colchón de deslizamiento como `Decimal/Numeric`.
- Los registros nuevos nacen en estado `DRAFT`; la base exige fecha de aprobación para `APPROVED` y `RETIRED`.
- Se validan versión positiva, tasas en el intervalo [0, 1), estados permitidos y unicidad de símbolo/versión.
- Se añaden pruebas de persistencia, restricciones y duplicidad.
- No se insertan tasas de ejemplo ni políticas activas. No existe todavía servicio de aprobación ni cálculo de reservas; la tabla vacía/draft hace que la reserva deba seguir bloqueada.
- La política aún requiere definición operativa de quién/qué aprueba, cómo se actualiza sin modificar versiones usadas y cómo se verifica contra costes reales del proveedor. Hasta entonces, ninguna reserva puede considerarse autorizada.


### Entrega 17A-4 — estimación interna de efectivo para órdenes LIMIT LONG

**Estado: servicio interno añadido; CI #220 y #221 completados con success. No crea ni activa reservas.**

- Se añade `PaperCashEstimateService`, que recibe el identificador de una orden persistida y lee la cartera, orden y política desde la base de datos. No acepta cantidades, precios ni tasas suministradas por el cliente.
- Solo admite órdenes `LIMIT LONG` Spot con moneda de cotización USDT y cartera USDT. MARKET, SHORT y símbolos que no terminen en USDT se rechazan.
- Solo utiliza una política `APPROVED` que coincida exactamente con símbolo y moneda. Cero políticas aprobadas bloquea el cálculo; la Entrega 17B-1 añade una restricción única en base de datos para impedir más de una.
- Calcula nominal, comisión estimada y colchón de deslizamiento con `Decimal`; cada importe se redondea hacia arriba a 8 decimales para no infravalorar efectivo.
- El servicio es estrictamente de lectura. No crea registros en `paper_cash_reservations`, no modifica el ledger, órdenes, posiciones ni evaluaciones, y no crea fills.
- Se añaden pruebas para política ausente/DRAFT, exclusividad de política aprobada por mercado, órdenes no admitidas, cálculo exacto y ausencia de efectos laterales.
- No se ha creado ninguna política aprobada ni se han introducido tasas predeterminadas. La tabla sigue sin autorizar reservas mientras no exista una aprobación operativa controlada y evidencia de costes.
- La integración de reservas sigue bloqueada: primero hay que implementar y probar aprobación/versionado inmutable, saldo disponible neto de reservas, retiros concurrentes y cancelación/liberación atómica.


**CI Entrega 17A-4:** GitHub Actions [run #220](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47519067474) y [run #221](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47519090883) terminaron **success**. Ambos completaron instalación, migración SQLite, migración PostgreSQL 16 y suite completa de pruebas PostgreSQL. El servicio de estimación queda validado en CI; esta validación no activa reservas ni autoriza fills.


### Entrega 17B-1 — aprobación auditable e inmutabilidad de políticas de costes

**Estado: servicio interno y controles de base de datos añadidos; CI #233 success. No activa reservas.**

- Migración `0010_cost_policy_approval_controls.py` (revision Alembic `0010_cost_policy_approval`): añade `approved_by` y `approval_reason`, endurece las restricciones de coherencia y crea un índice único parcial que permite como máximo una política `APPROVED` por símbolo y moneda cotizada.
- La base de datos impide actualizar o eliminar políticas, salvo las transiciones controladas `DRAFT → APPROVED` y `APPROVED → RETIRED`. Los campos de mercado, versión y tasas no pueden cambiar durante esas transiciones.
- Se implementa `PaperCostPolicyApprovalService` como servicio interno, sin endpoint HTTP: crea versiones DRAFT consecutivas y aprueba una versión dentro de una transacción, retirando la anterior en la misma operación.
- Una nueva versión requiere un nuevo registro. La versión anterior conserva sus tasas, responsable y motivo de aprobación.
- La aprobación requiere responsable y motivo no vacíos. Esos datos son declarados por el llamador interno; todavía no existe autenticación/autorización de operadores ni identidad verificada. Por eso el servicio no se expone a HTTP ni a la aplicación.
- El índice único parcial actúa como última barrera ante dos aprobaciones concurrentes para el mismo mercado. Un conflicto revierte toda la transacción.
- Se añaden pruebas de aprobación, reintento idempotente, sustitución de versión, bloqueo de modificaciones/borrados y validación de entradas.
- No se crean políticas reales, no se asignan tasas por defecto, no se habilitan reservas ni fills. Antes de usar este mecanismo operativamente habrá que conectar identidad autenticada y un proceso de revisión de costes respaldado por evidencia.


**CI Entrega 17B-1:** GitHub Actions [run #233](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47519713227) terminó **success**. Se validaron migraciones SQLite y PostgreSQL 16 y la suite completa de pruebas contra PostgreSQL. El run #230 falló por longitud del identificador de revisión Alembic; se acortó a `0010_cost_policy_approval` y el run #233 confirmó la corrección.


### Entrega 17B-2 — efectivo disponible neto de reservas activas

**Estado: implementado y validado en CI #240. No crea reservas ni habilita fills.**

- `PortfolioResponse` separa `ledger_balance`, `reserved_cash` y `available_balance`.
- El saldo disponible se calcula como `ledger_balance - active_reserved_cash`; las reservas no son gastos y no crean asientos en el ledger.
- Los retiros se validan contra el efectivo disponible neto, no contra el saldo bruto del ledger.
- Lecturas de cartera, conciliación y movimientos bloquean primero la fila de cartera, manteniendo el mismo bloqueo raíz que deberán usar los futuros servicios de reservas.
- La conciliación informa efectivo reservado y disponible, detecta reservas superiores al saldo contable, moneda incompatible y reservas asociadas a órdenes que no son LIMIT LONG pendientes.
- Si una reserva activa es incompatible, la consulta de cartera falla de forma cerrada en vez de presentar efectivo libre incorrecto.
- Se añadieron pruebas de cálculo, retiro rechazado por fondos reservados, retiro permitido dentro del efectivo libre, retiros concurrentes, conciliación y fallo cerrado por moneda incompatible.
- GitHub Actions [run #240](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47520174933) terminó **success**: migraciones SQLite/PostgreSQL 16 y **133 pruebas** PostgreSQL aprobadas.
- Esta entrega reconoce reservas que ya existan en base de datos, pero todavía no implementa el servicio que las crea/libera ni guarda la referencia a la política de costes en cada reserva. No hay reservas activas generadas por el sistema.


### Entrega 17B-3 — reserva paper atómica y liberación al cancelar

**Estado: implementado y validado en CI #257. Servicio interno; sin endpoint ni ejecución.**

- Migración `0011_paper_reservation_cost_snapshot.py`: cada reserva nueva guarda FK a la política de costes, versión, nominal, comisión estimada y colchón de deslizamiento. La base verifica que el importe reservado sea exactamente la suma de esos componentes.
- `PaperCashReservationService` crea reservas únicamente para órdenes LIMIT LONG pendientes, cotizadas en USDT y pertenecientes a la cartera. Usa el cálculo interno y la política APPROVED bloqueada dentro de la misma transacción.
- El orden de bloqueos es cartera → orden → política/reserva. Revalida el ledger y todas las reservas activas antes de inmovilizar efectivo.
- La reserva es idempotente por clave y única por orden. Rechaza políticas ausentes, órdenes SHORT/MARKET/canceladas, claves conflictivas y efectivo insuficiente.
- La reserva conserva una instantánea inmutable de costes. Triggers SQLite/PostgreSQL solo permiten las transiciones ACTIVE → RELEASED o ACTIVE → CONSUMED, sin cambiar importe, moneda, orden ni política.
- `PaperOrderService.cancel()` libera la reserva ACTIVE, cambia la orden a CANCELLED y registra el evento de cancelación dentro de una única transacción. Si la reserva no está ACTIVE, la cancelación falla y revierte.
- La cartera y los retiros descuentan las reservas activas; la conciliación valida la referencia a la política y el cálculo de la instantánea.
- Pruebas nuevas: reserva exitosa, idempotencia, conflicto de clave, segunda reserva por orden, política ausente, SHORT/MARKET/cancelada, efectivo insuficiente, cancelación/liberación atómica, y dos órdenes concurrentes que no pueden sobre-reservar.
- GitHub Actions [run #257](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47521146814) terminó **success**: migraciones SQLite/PostgreSQL 16 y **146 pruebas** PostgreSQL aprobadas.
- El servicio sigue siendo interno y no está conectado al motor ni expuesto por HTTP. No hay políticas de costes aprobadas en el entorno de uso; sin ellas no se crean reservas.
- Esta entrega no implementa filtros de mercado tick/step/min-notional, matching, fills, P&L ni ejecución. No debe conectarse al motor como autorización de operación hasta cerrar esos controles.


### Entrega 17B-4 — reglas de mercado y snapshots en reservas

**Estado: implementación integrada; validación CI de SQLite/PostgreSQL 16 en curso. No autoriza matching ni ejecución.**

- Diseño: [DISENO_REGLAS_MERCADO_PAPER.md](DISENO_REGLAS_MERCADO_PAPER.md).
- `PaperTradingRuleModel` y migración `0012_paper_trading_rules`: filtros versionados por símbolo/moneda, procedencia de fuente, hora de captura y una única versión APPROVED por mercado.
- Triggers SQLite/PostgreSQL impiden borrar reglas o alterar su contenido; solo permiten DRAFT → APPROVED y APPROVED → RETIRED.
- `PaperTradingRuleApprovalService` crea borradores consecutivos y aprueba una versión retirando la anterior en una transacción. La aprobación sigue siendo interna; `approved_by` no es identidad autenticada.
- `PaperTradingRuleValidator` valida tick size, step size, límites mínimo/máximo de cantidad y notional mínimo con Decimal. No redondea ni modifica la orden.
- Migración `0013_resv_market_rules`: añade FK RESTRICT, versión y snapshot de tick size, step size, cantidades mínima/máxima y notional mínimo a las reservas.
- `PaperCashReservationService.reserve()` ahora exige política de costes y regla de mercado APPROVED; bloquea la regla, valida la orden antes de reservar y persiste el snapshot completo. Si no hay regla o la orden incumple un filtro, no crea reserva.
- Un trigger de inserción en SQLite/PostgreSQL verifica que el snapshot corresponda exactamente a una regla APPROVED, símbolo y moneda. Los triggers de actualización impiden alterar el snapshot al liberar/cancelar.
- `PortfolioService` verifica FK, versión, estado y todos los valores del snapshot al calcular efectivo reservado; inconsistencias bloquean el cálculo.
- La migración se detiene si existen reservas ACTIVE heredadas sin snapshot: deben resolverse antes del despliegue. No se inventan filtros históricos.
- Las pruebas incluyen ausencia de reglas, filtros incorrectos, límites, snapshot exacto, rechazo de snapshot manipulado en base de datos, inmutabilidad y liberación al cancelar.
- No se han cargado reglas reales ni se han inventado valores. Los fixtures son sintéticos y solo sirven para pruebas.
- El servicio sigue siendo interno y no está conectado al motor. Una reserva sigue siendo una inmovilización de efectivo, no un fill ni una autorización de ejecución.
- CI: los runs iniciales #276–#285 detectaron y permitieron corregir el identificador Alembic de 32 caracteres y un fixture que ahora es rechazado correctamente por el trigger de integridad. El run final [#286](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47524252397) terminó **success**: migraciones SQLite y PostgreSQL 16 correctas; **174 pruebas aprobadas**.


## Entrega 17B-5 — capturador público de reglas Binance Spot

- Añadido `backend/app/services/binance_spot_rule_capture_service.py`.
- Captura individual de `exchangeInfo` por símbolo mediante endpoint público, sin claves ni autenticación.
- Verifica símbolo `TRADING`, quote asset USDT y permiso Spot cuando está presente.
- Convierte filtros compatibles a Decimal y conserva SHA-256 de la respuesta en la referencia de fuente.
- Rechaza filtros desconocidos/no soportados, filtros duplicados, respuestas inválidas, precisión superior a ocho decimales y límites no representables.
- Crea exclusivamente reglas `DRAFT`; nunca aprueba automáticamente.
- Capturas secuenciales idénticas reutilizan el DRAFT por símbolo y huella.
- La reserva paper rechaza reglas con más de 24 horas de antigüedad o más de 2 segundos en el futuro.
- Tests con fixtures JSON e inyección de fetcher; no dependen de red ni representan filtros reales.
- CI [run #293](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47546483630): **success** en el SHA `80075994dd7cdbec6943e63162a7ef14ebfdeeca`; suite PostgreSQL 16 aprobada. No se ha hecho una captura en vivo ni se han aprobado filtros reales.
- **Límite:** los filtros de precio porcentual y cualquier filtro desconocido bloquean la captura hasta que el modelo/validador pueda aplicarlos fielmente.


## Entrega 17B-6 — estado de validación de reglas (en progreso)

- Se añadió `validation_status` persistido (`PENDING` / `VALIDATED`) a las reglas Spot.
- La migración `0014_rule_validation_state` aplica default seguro `PENDING`, CHECK constraint y trigger de inmutabilidad en SQLite/PostgreSQL.
- Las capturas Binance solo marcan `VALIDATED` después de parsear y validar todos los filtros recibidos que el adaptador reconoce; cualquier filtro no soportado sigue bloqueando la captura.
- `PaperTradingRuleApprovalService.approve()` rechaza reglas `PENDING`; el validador de órdenes también exige estado `VALIDATED`.
- Se añadió prueba de aprobación fail-closed para reglas pendientes.
- La carrera de captura idéntica ahora recupera el borrador ganador y tiene prueba determinista de recuperación.
- La validación CI #297 pasó antes de estos cambios de esquema. Los cambios de migración y aprobación actuales requieren un nuevo CI; no se consideran validados hasta su resultado.
- Límites: `PERCENT_PRICE`, `PERCENT_PRICE_BY_SIDE`, `MAX_POSITION`, `MAX_NUM_ORDERS` y `NOTIONAL.maxNotional` positivo continúan rechazados. No hay ejecución, fills ni trading real.

## Actualización de estado — 6 de diciembre de 2026

### Entrega 17B-6 — validación explícita de reglas de mercado

- La migración `0014_rule_validation_state` incorpora `validation_status` con estados `PENDING` y `VALIDATED`.
- La aprobación rechaza reglas que no estén `VALIDATED`; el validador de órdenes también exige ese estado.
- La captura pública de Binance solo marca `VALIDATED` después de parsear correctamente todos los filtros admitidos. Los filtros desconocidos/no soportados mantienen el bloqueo fail-closed.
- SQLite usa triggers para validar e impedir cambios del estado; PostgreSQL usa CHECK y trigger de inmutabilidad. Se evitó reconstruir la tabla SQLite para no perder triggers anteriores.
- El fixture sintético de reservas se marca explícitamente como validado, solo para pruebas.

**CI final de Entrega 17B-6:** GitHub Actions [run #307](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47596102454) terminó **success** para el SHA `1b800903d5b53a9b51248d89df4f28eb8754a7db`. El job `tests`, migración SQLite, migración PostgreSQL 16 y suite completa contra PostgreSQL finalizaron correctamente.

### Próxima entrega — filtros dinámicos Binance Spot

Diseño documentado en [DISENO_FILTROS_DINAMICOS_BINANCE_SPOT.md](DISENO_FILTROS_DINAMICOS_BINANCE_SPOT.md). Estado: **diseño solamente; sin implementación**.

- PERCENT_PRICE y PERCENT_PRICE_BY_SIDE requieren un precio de referencia VWAP con intervalo coincidente y frescura comprobada; no se permite sustituirlo por `lastPrice` ni por un promedio de 24 horas.
- MAX_POSITION necesita libro de activos base y órdenes BUY abiertas de la cartera virtual.
- MAX_NUM_ORDERS necesita conteo y reserva de cupo atómicos.
- NOTIONAL debe conservar y validar también `maxNotional`.
- Hasta implementar y probar cada filtro, la captura/aprobación debe continuar bloqueada para símbolos que lo contengan.

**Estado de seguridad:** paper solamente. No hay matching, fills, P&L de cierre, trading real, credenciales Binance ni conexión autenticada. El PR #1 permanece abierto, en borrador y sin merge.

### Incremento técnico — proveedor de referencia de precio promedio

- Añadidos `backend/app/services/binance_average_price_service.py` y pruebas unitarias dedicadas.
- Consulta el endpoint público `/api/v3/avgPrice`; exige coincidencia exacta entre `mins` y el intervalo requerido.
- Rechaza precio inválido, timestamp ausente, antigüedad superior a 10 segundos o timestamp más de 2 segundos en el futuro.
- La conversión del timestamp evita pasar por `float`; timestamps fuera del rango admitido se convierten en un error de fuente controlado (`BinanceAveragePriceSourceError`), sin dejar escapar `OverflowError`, `OSError` o `ValueError`.
- La prueba incluye un `closeTime` extremo (`10**30`) y verifica el rechazo controlado.
- No sustituye el promedio por `lastPrice` ni por promedio de 24 horas.
- **No integrado todavía:** el parser de exchangeInfo sigue rechazando `PERCENT_PRICE` y `PERCENT_PRICE_BY_SIDE`. Este componente aislado no modifica reglas, reservas, órdenes, posiciones, ledger ni ejecución.

### Verificación CI posterior

- GitHub Actions [run #313](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47597115065), commit `0e34a2b1ce97282f7c6a7a83aa8cd3fc010a2363`: **success**.
- GitHub Actions [run #314](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47597489576), commit `042c5dca69525c2e8a9186f16bbc1b31680b2a08`: **success**.
- GitHub Actions [run #315](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47597498947), commit `3ca06f835f189c32194be26e6407811dae024185`: **success**.
- En los tres runs finalizaron correctamente instalación, migraciones SQLite, migraciones PostgreSQL 16 y suite de pruebas PostgreSQL.
- El PR #1 continúa abierto y sin merge.

### Próxima etapa — preparación de PERCENT_PRICE para LIMIT BUY

La inspección del código confirma que el validador actual solo aplica `tickSize`, `stepSize`, límites de cantidad y `minNotional`. El capturador rechaza expresamente `PERCENT_PRICE` y `PERCENT_PRICE_BY_SIDE`; por tanto, no existe todavía una ruta que permita aprobarlos por accidente.

Antes de habilitar esos filtros deben ampliarse conjuntamente el modelo versionado, el snapshot de aprobación, la captura Binance, las restricciones de inmutabilidad de base de datos, el snapshot de reserva y la evaluación auditable. El precio promedio aislado no es suficiente: también deben definirse la semántica del intervalo cero, la frescura y la persistencia del dato de referencia usado en cada evaluación.

**Estado de seguridad:** paper solamente. No hay matching, fills, P&L de cierre, trading real, credenciales Binance ni conexión autenticada.

## Actualización — Entrega 17B-7: captura segura de PERCENT_PRICE

**Fecha:** 6 de diciembre de 2026.  
**Commit de código validado:** `c4ec645d4021f40e15e5c7ffb980a033cde0be0a`.

- El capturador Binance Spot reconoce `PERCENT_PRICE` y persiste `multiplierUp`, `multiplierDown` y `avgPriceMins` en la regla versionada.
- Los tres campos deben estar presentes y ser válidos; los multiplicadores deben ser positivos y finitos y la ventana debe ser un entero no negativo.
- La migración `0015_percent_price_rule_parameters` añade restricciones para SQLite y PostgreSQL, además de controles que impiden modificar los parámetros después de su captura.
- Toda regla que incluya `PERCENT_PRICE` permanece `PENDING`, incluso si el llamador intenta crearla como validada. La aprobación y el validador continúan rechazando ese estado.
- `PERCENT_PRICE_BY_SIDE` continúa sin soporte y debe seguir bloqueando la captura/aprobación.
- Se corrigió el fixture de filtros no soportados para que ya no clasifique `PERCENT_PRICE` como desconocido, sin retirar el rechazo de `PERCENT_PRICE_BY_SIDE`.

**Verificación CI:** GitHub Actions [run #321](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47598294731) terminó **success** para el commit indicado. El job completó instalación, migración SQLite, migración PostgreSQL 16 y suite completa contra PostgreSQL.

**Límite funcional:** se captura y conserva la regla, pero todavía no se evalúan límites dinámicos en órdenes. El proveedor `/api/v3/avgPrice` existente no resuelve por sí solo `avgPriceMins=0`, ni demuestra que se haya identificado el precio de referencia alternativo que Binance pueda usar. No se ha habilitado aprobación, reserva adicional, matching, fills ni ejecución. El sistema sigue siendo paper-only.


## Entrega 17B-7 — selector de referencia PERCENT_PRICE

### Componentes añadidos

- `backend/app/services/percent_price_reference_selector.py`: selector aislado e inyectable.
- `backend/tests/test_percent_price_reference_selector.py`: pruebas de precedencia, ventanas exactas, fallback y fail-closed.

### Precedencia aplicada

1. Si Binance devuelve `referencePrice` no nulo, usarlo y conservar metadata de cálculo.
2. Si no existe referencia y `avgPriceMins=0`, usar la última operación pública verificada.
3. Si no existe referencia y `avgPriceMins>0`, usar `/api/v3/avgPrice` solo cuando `mins` coincide exactamente.
4. Si el intervalo del promedio no coincide, calcular VWAP con operaciones agregadas dentro de la ventana exacta.
5. Si una fuente primaria no puede verificarse o ningún fallback acredita la ventana requerida, fallar cerrado.

El selector no aprueba reglas, no evalúa órdenes, no crea fills ni se conecta al motor. La captura de reglas continúa en estado pendiente de aprobación para `PERCENT_PRICE`.

### Verificación

- CI #329: éxito para la corrección del proveedor VWAP, SHA `b9eb1b28d2f4a953cf3f27165bc1dc62fb2fe811`.
- CI #331: **success** para el selector y sus pruebas, SHA `d5180f43c9c3229e34fb660b5e2f49fea0738223`.
- CI #332: **success** para el commit documental `dcbc0f0e2e55f255dd4d9e69fd595e4f5fde50dc`; instalación, migración SQLite, migración PostgreSQL 16 y suite completa PostgreSQL correctas. El selector queda validado en CI.


## Entrega 17B-8 — evaluador aislado PERCENT_PRICE

- Añadido `backend/app/services/percent_price_evaluator.py`: evaluación Decimal de precio límite contra `reference_price × multiplierDown` y `reference_price × multiplierUp`, con fronteras inclusivas.
- Exige regla `APPROVED` y `VALIDATED`, símbolo coincidente, fuente admitida, ventana exacta para promedio/VWAP o última operación, y referencia temporalmente fresca.
- Rechaza de forma cerrada parámetros incompletos, precios inválidos, referencia ausente, caducada o futura, recepción futura y orden temporal incoherente.
- Añadidas pruebas para límites, fuera de rango, regla no aprobada, símbolo/intervalo incorrectos, ventana cero y timestamps de origen/recepción.
- Se corrigió el fixture que marcaba la recepción como futura al probar un timestamp de origen futuro; ahora cada condición se prueba de forma independiente.
- CI GitHub Actions [run #338](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47599994158): **success**, 302 pruebas aprobadas, migraciones SQLite y PostgreSQL 16 correctas.
- **Límite:** el evaluador es puro y aislado; no está conectado a órdenes, reservas, fills, posiciones ni ledger. No autoriza ejecución.

## Entrega 17B-9 — validación auditable de reglas PERCENT_PRICE

- Añadido `PercentPriceRuleValidationService`: toma una versión `DRAFT/PENDING`, consulta el selector público de referencia Binance fuera de la transacción y vuelve a comprobar la versión antes de guardar.
- La validación exige parámetros coherentes (`multiplierDown <= 1 <= multiplierUp`), referencia positiva, símbolo e intervalo compatibles, fuente admitida y timestamps dentro de las ventanas de frescura.
- Se añade `percent_price_rule_validations` para conservar una evidencia inmutable: versión de regla, símbolo, fuente, intervalo, precio de referencia, timestamps y metadata.
- La transición `PENDING -> VALIDATED` solo se permite si existe evidencia correspondiente a esa versión. La aprobación sigue siendo una acción separada y auditada; validar no aprueba automáticamente.
- La validación es idempotente por versión. Si la fuente falla, no coincide la ventana o el dato está caducado/futuro, la regla permanece `PENDING`.
- El validador de reglas de mercado bloquea expresamente cualquier regla con `PERCENT_PRICE` al intentar reservar efectivo: el filtro dinámico aún no está integrado en evaluación y reservas. No se crea ninguna reserva por esta entrega.
- No se conecta al motor, no genera fills, no modifica posiciones ni ledger y no habilita trading real.

### Corrección detectada durante CI

- Los primeros intentos de migración SQLite fallaron porque el trigger de validación de la revisión 0014 ya existía. Se corrigió reemplazándolo explícitamente antes de crear la versión con evidencia.
- GitHub Actions [run #349](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47632879160), SHA `955202add776b2df8730a0e79b3a01dd6a60482e`: **success**.
- Verificados instalación, migración SQLite, migración PostgreSQL 16 y suite completa contra PostgreSQL: **313 pruebas aprobadas, 1 warning**.
- Los runs fallidos anteriores corresponden a revisiones previas a la corrección; no se consideran verificación de la revisión final.

**Límite actual:** PERCENT_PRICE ya puede pasar por una validación de fuente auditable y una aprobación manual posterior, pero sigue bloqueado en reservas hasta conectar el evaluador dinámico y persistir la referencia utilizada en cada decisión.

- Se endureció la idempotencia concurrente: si otra solicitud completa la validación mientras una segunda espera el bloqueo, la segunda devuelve la evidencia ya persistida en vez de informar un falso conflicto.
- GitHub Actions [run #351](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47633079511), SHA `93be28789354290181a5494708975e3f3f9cf7da`: **success**, 313 pruebas aprobadas, migraciones SQLite y PostgreSQL 16 correctas.

## Actualización — evaluación PERCENT_PRICE y protección ante cambios concurrentes

**Fecha:** 6 de diciembre de 2026.

- GitHub Actions [run #47633871360](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47633871360), commit `54a58bafdeee036929d6317268b66db0390f57a6`: **success**. Migraciones SQLite y PostgreSQL 16 correctas; **316 pruebas aprobadas**, 1 warning de deprecación de Starlette/httpx.
- La evaluación de órdenes LIMIT revalida la versión aprobada de PERCENT_PRICE después de consultar la referencia externa, sin mantener transacciones ni bloqueos durante la consulta.
- Se detectó y corrigió una ventana TOCTOU: si no había regla aprobada durante la prelectura, pero aparece una regla aprobada antes de la fase transaccional, el evaluador ahora vuelve a consultar el mercado bajo bloqueo y registra el cambio. Si la regla nueva contiene PERCENT_PRICE, la evaluación queda bloqueada y conserva la versión observada en la evidencia; no intenta reutilizar una referencia que no fue consultada para esa versión.
- Se añadió una prueba determinista que inserta una regla PERCENT_PRICE entre la prelectura y la fase bloqueada y comprueba el bloqueo, la evidencia y la ausencia de efectos laterales.
- Los commits de esta corrección y su prueba están sometidos a GitHub Actions; el resultado del SHA final debe confirmarse antes de considerar validada esta revisión.

**Límites sin cambios:** la decisión continúa en `BLOCKED_RISK_POLICY`; no se crean fills, posiciones, reservas ni asientos de ledger. No hay matching ni trading real. El PR #1 permanece abierto, en borrador y sin merge.

## Actualización — integración PERCENT_PRICE en reservas de efectivo

**Fecha:** 6 de diciembre de 2026.

- Se integró `PercentPriceReferenceSelector` y `PercentPriceEvaluator` en `PaperCashReservationService`.
- La orden y la regla aprobada se leen primero sin bloqueos; la consulta de referencia se ejecuta con la sesión cerrada y antes de adquirir los locks de cartera/orden.
- Después de la consulta se bloquean cartera, orden y regla; se compara el snapshot de orden y la identidad/versión/parámetros/fecha de captura de la regla. Cualquier cambio durante la consulta cancela la reserva.
- Si no había regla en la prelectura y aparece antes de la fase bloqueada, también se falla cerrado. La comprobación de idempotencia se conserva antes de consultar el proveedor, para que un reintento de una reserva existente no dependa de la disponibilidad de Binance.
- Las reglas sin PERCENT_PRICE siguen el flujo anterior y guardan `percent_price_evidence = NULL`. Para reglas con PERCENT_PRICE se exige referencia fresca, fuente/intervalo compatibles y precio LIMIT dentro de los límites inclusivos.
- La reserva conserva evidencia JSON inmutable: ID/versión de regla, símbolo, fuente, intervalo, referencia, timestamps, límites, precio de orden, resultado, motivo y metadatos.
- Migración `0017_pct_resv_evidence`: añade la columna y actualiza las guardas de inserción/inmutabilidad en SQLite y PostgreSQL. Las reservas con PERCENT_PRICE requieren evidencia aceptada que coincida con la regla aprobada. El downgrade restaura las guardas anteriores.
- Se corrigieron incidencias detectadas por CI: JSON `None` se persiste como SQL NULL; comparación de evidencia JSON en PostgreSQL usa representación textual; identificador Alembic reducido a 32 caracteres; se preservó el orden de validación de política de costes cuando falta una regla.
- Nuevas pruebas cubren aceptación y persistencia de evidencia, límites rechazados, proveedor no disponible, cambio concurrente de regla e inmutabilidad de evidencia.

**CI validado:** [run #47634879638](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47634879638), commit `127772d4236b6f47a91930b3ccb54a5514e33bcf`: SQLite y PostgreSQL migrations correctas; **322 pruebas aprobadas**, 1 warning.

**Límites de seguridad:** una reserva de efectivo aceptada no es una orden ejecutada ni un fill. No se crean posiciones, operaciones ni asientos de ledger. El PR sigue sin merge; la integración requiere una fase posterior de revisión y validación antes de cualquier autorización de simulación.

## Actualización — consistencia concurrente de reservas y reglas (6 de diciembre de 2026)

- Se añadió una prueba de concurrencia de aprobación de reglas: dos aprobaciones simultáneas para el mismo mercado dejan exactamente una regla `APPROVED`. CI #377: **success**.
- Se añadió una prueba de concurrencia de reservas para la misma orden: solo una solicitud crea la reserva activa; la otra obtiene conflicto. CI #376: **success**.
- Se añadió una prueba de cancelación tras aceptar PERCENT_PRICE: la reserva cambia a `RELEASED`, se registra `resolved_at`, el efectivo reservado vuelve a cero y la evidencia dinámica aceptada permanece inmutable. Commit `e8610e1`; CI #378: **success**. Se validaron migraciones SQLite, PostgreSQL 16 y suite completa contra PostgreSQL.
- Se añadió una prueba TOCTOU para sustitución de regla: si la regla aprobada se reemplaza mientras se consulta la referencia de precio, la reserva falla cerrado; la anterior queda `RETIRED`, la nueva `APPROVED` y no se inserta ninguna reserva. Commit `a39e2f9`; CI #379: **success**. Migraciones SQLite y PostgreSQL 16 y suite completa contra PostgreSQL: correctas.
- Las pruebas de CI validan el comportamiento en la base de datos de integración; no implican habilitación del motor ni ejecución de órdenes.
- **Estado de seguridad sin cambios:** paper-only; sin matching, fills, posiciones nuevas, operaciones reales, credenciales privadas ni endpoints autenticados. PR #1 permanece abierto y en borrador, sin merge.



## Actualización — persistencia y recuperación verificable de OHLCV histórico (7 de diciembre de 2026)

**Entrega 18B.**

- Se añadió la migración `0018_historical_ohlcv_persistence.py`, validada en SQLite y PostgreSQL 16.
- `historical_datasets` conserva metadatos, identificadores únicos, manifiesto firmado completo, huellas SHA-256, clave de firma, conteo de páginas y bundle binario de las respuestas originales.
- `historical_ohlcv_bars` almacena las velas por ingestión con unicidad de `(ingestion_id, open_time)`. Los valores OHLCV se conservan como cadenas decimales exactas para evitar diferencias de representación y pérdida de precisión entre SQLite y PostgreSQL.
- El descargador conserva las páginas originales en un bundle con prefijo de longitud por página; límite acumulado de 32 MiB, además del límite individual de 2 MiB.
- `HistoricalDatasetPersistenceService` vuelve a validar el dataset, verifica la firma Ed25519 con claves públicas confiables, comprueba las huellas y persiste metadatos, evidencia y velas dentro de una única transacción SQLAlchemy.
- Los identificadores de manifiesto e ingestión tienen restricciones únicas. Los reintentos idénticos secuenciales son idempotentes; contenido distinto con un identificador ya usado se rechaza.
- Triggers SQLite/PostgreSQL bloquean UPDATE y DELETE de manifiestos, evidencia y velas históricas.
- `HistoricalDatasetRecoveryService` reconstruye el manifiesto y las velas, comprueba metadatos relacionales, representación decimal, tamaño y framing del bundle, número de páginas, JSON original, SHA-256 normalizado y bruto, y vuelve a verificar la firma con la clave confiable antes de devolver el dataset.
- Pruebas nuevas cubren persistencia, idempotencia, rechazo de claves no confiables, evidencia alterada, recuperación exacta y rechazo de velas o bundles corruptos.
- CI [run #47731644729](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47731644729), commit `83b091a116e641f0d172db79abbc91e579328737`: **SUCCESS**, migraciones SQLite/PostgreSQL 16 y **518 pruebas aprobadas**, 1 warning. Incluye revalidación defensiva de barras antes de persistir.

**Límites:** no existe endpoint HTTP de ingestión, no se activa descarga automática, no se conecta aún el dataset persistido al backtester y no se habilita trading real. La firma acredita al servicio interno configurado, no a Binance ni a la veracidad económica de los datos.


## Actualización — backtest autenticado desde datasets persistidos (7 de diciembre de 2026)

**Entrega 18C.**

- Se amplió AuthenticatedBacktestService con run_persisted(), un flujo interno que recibe una sesión y un ingestion_id, no un dataset arbitrario ni un mapa de claves aportado por el cliente.
- El servicio recupera el dataset mediante HistoricalDatasetRecoveryService, carga las claves públicas activas del almacén confiable y vuelve a verificar el manifiesto y la evidencia original.
- Solo acepta la procedencia configurada para Binance Spot REST (SPOT, BINANCE_SPOT_REST, /api/v3/klines). Rechaza datasets con huecos porque el runner causal actual no ejecuta a través de discontinuidades.
- Construye el plan walk-forward autenticado desde el almacén de claves; el runner vuelve a cargar la confianza y verifica la firma y el payload inmediatamente antes de reclamar el recibo anti-replay.
- El recibo persistente consume manifest_id e ingestion_id antes de ajustar estrategias. Una repetición se bloquea; si un backtest falla después del claim, se necesita una nueva ingestión firmada.
- Se añadió una prueba de integración que recorre descarga simulada → firma → persistencia → recuperación → plan autenticado → backtest sin señales → rechazo de replay. No utiliza Binance real, claves privadas del exchange ni endpoints HTTP.
- CI [run #47731991758](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47731991758), commit 572935326a45aad5eaaf61d0a68d44f512864775: SUCCESS, migraciones SQLite/PostgreSQL 16 y 519 pruebas aprobadas, 1 warning.

**Límites:** esta es una ruta interna de investigación/backtesting autenticado, no una activación de estrategias ni un endpoint público. No se crean órdenes reales, no se conecta a claves privadas de Binance y no se habilita trading real. El claim anti-replay se consume antes del backtest; un fallo posterior requiere una nueva ingestión.


## Estado operativo consolidado — 7 de diciembre de 2026

- **Código revisado:** rama `feature/market-data-health-monitoring`, commit revisado `4acee53e8751e356e3861cac4e7f4a942bd28e33` antes de esta actualización documental.
- **Entregas de datos:** 18A descarga/firma OHLCV; 18B persistencia atómica y recuperación con verificación; 18C backtest autenticado desde `ingestion_id` persistido y protección anti-replay.
- **CI del commit revisado:** workflow #579, run `47804964393`, SUCCESS. El job `tests` completó instalación, migración SQLite, migración PostgreSQL 16 y pruebas contra PostgreSQL.
- **PR #1:** abierta, en borrador y sin fusionar. Esta documentación no autoriza ni realiza el merge.
- **Despliegue:** todavía no preparado. En la rama revisada no se encontraron `Dockerfile` ni `compose.yaml` en la raíz. No se debe asumir que existe una configuración Docker lista para producción.
- **Runtime:** PAPER/STOPPED; feed público desactivado por defecto; no se ha probado conectividad real con Binance ni ejecución autónoma continua.
- **Seguridad:** sin credenciales privadas de Binance, sin endpoints de órdenes, sin matching/fills, sin custodia y sin trading real. La autenticación de operador protege las rutas `/api/`; el secreto debe suministrarse desde un gestor de secretos/entorno protegido y la API debe exponerse únicamente mediante HTTPS/TLS.
- **Siguiente etapa:** preparar un despliegue reproducible con PostgreSQL persistente, separación API/worker, migraciones explícitas, healthchecks, política de reinicio, almacenamiento persistente de los dos registros SQLite de confianza/anti-replay o su migración planificada, protección de documentación OpenAPI y pruebas de recuperación tras reinicio. Mantener PAPER y no activar el worker de trading hasta validar cada control.

Este consolidado describe el estado comprobado del repositorio y CI; no certifica un entorno de producción ni una disponibilidad 24/7.


## Entrega 19 — preparación inicial de despliegue (7 de diciembre de 2026)

- Se añadió `API_DOCS_ENABLED`, desactivado por defecto. Cuando está desactivado, FastAPI no publica `/docs`, `/redoc` ni `/openapi.json`; para desarrollo local puede habilitarse explícitamente.
- Se añadieron pruebas para verificar documentación desactivada por defecto, habilitación explícita y rechazo de valores de configuración inválidos. CI #588 (`47866845065`) terminó **SUCCESS**: configuración Docker Compose validada, imagen backend construida correctamente, migraciones SQLite/PostgreSQL 16 y **536 pruebas aprobadas**, 1 warning.
- Se añadió un `Dockerfile` inicial basado en Python 3.12 slim, instalación de los paquetes engine/backend y ejecución con usuario no-root.
- Se añadió `compose.yaml` con PostgreSQL 16, healthcheck de base de datos, migración Alembic como servicio de inicialización, API dependiente de la migración y volúmenes persistentes para PostgreSQL y los almacenes SQLite de confianza/anti-replay.
- La API se publica únicamente en loopback (`127.0.0.1`); la composición exige secretos externos en `.env`, mantiene `API_DOCS_ENABLED=false` y `MARKET_DATA_ENABLED=false`.
- Se añadió `.env.example` con marcadores, no secretos reales, y `.dockerignore` para excluir secretos, bases locales y archivos de pruebas del contexto de construcción.
- No se añadió servicio worker: el motor todavía no está integrado como proceso autónomo. No se crean órdenes ni se habilita trading real.

**Validación en CI — ejecución #592 (7 de diciembre de 2026):**
- CI [run #591](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47868674438), commit `f95faa1171ff29688799dc12c3e9ca138f9a44fb`: **SUCCESS**. Arranque Compose completo, healthcheck, token ausente e incorrecto (401), token válido (200), documentación desactivada (404), persistencia de cartera/ledger tras reiniciar API y PostgreSQL; migraciones SQLite/PostgreSQL 16, build Docker y suite PostgreSQL.
- CI [run #592](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47869703415), commit `878ef05d0aaa81f84f020c40c6cc2ad688fcbfe1`: **SUCCESS**. Repite los controles anteriores y añade eliminación/recreación de los contenedores con `docker compose down` (sin `-v`) y `docker compose up`; confirma que la cartera y el ledger sobreviven porque los volúmenes nombrados permanecen.
- Estas pruebas se ejecutan en un runner efímero de GitHub Actions. No son un despliegue en servidor del usuario ni validan disponibilidad 24/7.

**Pendiente antes de producción:** ejecutar el mismo procedimiento en un host real; probar copias de seguridad y restauración de PostgreSQL y del volumen runtime; verificar permisos/rotación de secretos, proxy HTTPS/TLS, firewall, monitorización y recuperación ante fallos. La prueba de persistencia actual verifica la cartera/ledger de PostgreSQL; no certifica por separado recuperación de claves confiables ni del almacén anti-replay SQLite. No hay worker autónomo y no se habilita trading real. La composición sigue siendo una base de despliegue controlado, no una certificación de producción.

## Entrega 20 — validación de recuperación y persistencia (7 de diciembre de 2026)

**CI #595** — [run 47871173629](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47871173629), commit `22dd7bdd3c2cb960a887f265377429ee22e56eeb`: **SUCCESS**. Todos los pasos del job finalizaron correctamente, incluidos build Docker, pruebas runtime Compose y pruebas PostgreSQL.

- **Backup y restauración PostgreSQL:** el smoke test crea una copia `pg_dump --format=custom`, restaura en una base aislada mediante `pg_restore` y compara antes/después el ID de cartera, moneda, balance inicial, número de movimientos y suma de importes del ledger. La base temporal se elimina al terminar.
- **Almacén de claves confiables SQLite:** la prueba registra una clave pública de prueba mediante la interfaz real del almacén; tras recrear todos los contenedores sin eliminar los volúmenes, recupera la clave y verifica una firma Ed25519 de prueba.
- **Registro anti-replay SQLite:** la prueba registra un recibo mediante la interfaz real y, después de recrear los contenedores, comprueba que la misma reclamación continúa rechazada como replay.
- **Persistencia:** se conserva la prueba de cartera/ledger PostgreSQL frente a reinicios y recreación de contenedores.

**Alcance y límites:** son pruebas automatizadas en un runner efímero de GitHub Actions, no una restauración ejecutada en un servidor de producción. Se valida el formato y la restauración lógica de PostgreSQL y la persistencia de ambos registros SQLite dentro del volumen Docker; todavía faltan copias de seguridad programadas y externas, cifrado/retención de backups, restauración completa del volumen runtime, pruebas de desastre en un host independiente y procedimientos operativos documentados. No se ha desplegado la aplicación en un servidor ni se ha habilitado un worker autónomo. El sistema permanece en PAPER, sin órdenes reales. PR #1 sigue abierta, en borrador y sin merge.

## Entrega 20.1 — validación del paquete de backup y recuperación SQLite (7 de diciembre de 2026)

- Se consolidó en el workflow principal `Python checks` la validación del paquete completo generado por `scripts/backup.sh`.
- La prueba prepara datos reales de prueba en los almacenes de claves confiables y anti-replay antes de crear el backup. Utiliza un manifiesto Ed25519 reproducible con fecha fija, clave identificada y recibo anti-replay coherente.
- Tras generar el paquete, CI comprueba hashes SHA-256, inspecciona el dump PostgreSQL con `pg_restore --list`, ejecuta `PRAGMA integrity_check` sobre ambas bases SQLite y verifica los registros de prueba.
- La prueba restaura las copias SQLite en archivos nuevos y verifica mediante las interfaces reales que la clave Ed25519 restaurada sigue validando la firma y que el recibo anti-replay restaurado continúa rechazando el duplicado.
- GitHub Actions [run #608](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47876188603), commit `6db4266f45beadb34dfb8dc272b9a0851f3fd726`: **SUCCESS**. Finalizaron correctamente instalación, migraciones SQLite/PostgreSQL 16, configuración Compose, build Docker, smoke tests runtime, suite PostgreSQL y validación del paquete completo de backup.
- Se corrigió durante esta iteración una preparación incompleta del dataset de prueba: el manifiesto/recibo esperado por la verificación no coincidía con el sembrado antes del backup. La prueba ahora usa identificadores y datos coherentes y fecha determinista.

**Límites:** CI valida creación e integridad del paquete y recuperación aislada de los almacenes SQLite; la restauración PostgreSQL ya se prueba en una base temporal en CI. Todavía no existe una restauración integral coordinada de PostgreSQL y ambos SQLite en un deployment limpio e independiente. No hay backup remoto, cifrado, retención ni programación automática; el script genera el paquete en el host donde se ejecuta y no lo transfiere fuera. No se ha probado en un servidor real. PAPER permanece activo, sin worker autónomo ni órdenes reales. PR #1 sigue abierta, en borrador y sin merge.

### Verificación documental — CI #596 (7 de diciembre de 2026)

- [CI #596](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47871796901), commit `09d70e619d94b503bcbdcbd4c7e7e12b1f12024c`: **SUCCESS**.
- Todos los pasos del job finalizaron correctamente: instalación, migraciones SQLite/PostgreSQL, validación Compose, build Docker, smoke tests runtime y suite PostgreSQL.
- La documentación de Entrega 20 quedó validada por CI.

### Siguiente fase — preparación de backups operativos (no desplegada)

Las pruebas de CI demuestran que los procedimientos de backup/restauración y la persistencia de los almacenes SQLite funcionan dentro de un entorno temporal. No generan copias de seguridad de datos de producción.

Antes de implementar una tarea programada de backup se debe definir el host de despliegue y un destino externo independiente del host. La solución operativa deberá:
- crear snapshots consistentes de PostgreSQL y usar la API SQLite `backup()` para ambos registros, evitando copiar archivos SQLite activos directamente;
- cifrar los artefactos antes de transferirlos fuera del servidor y mantener las claves de descifrado fuera del host;
- aplicar retención, permisos mínimos, verificación de integridad y alertas ante fallos;
- probar restauración completa en un entorno aislado y medir RPO/RTO;
- no utilizar GitHub Actions como destino de backups ni almacenar secretos o datos persistentes de producción en el repositorio.

**Decisión técnica:** no añadir aún un cron, un workflow programado ni un destino cloud ficticio. No existe servidor ni proveedor de almacenamiento elegido; automatizar antes de conocer esos límites produciría una falsa garantía de backup. La fase sigue siendo PAPER y no incluye worker de trading.
