# Backend — Trading Inteligente

API FastAPI para Trading Inteligente. Incluye cartera virtual, cálculo informativo de riesgo y un feed Binance Spot opcional de solo lectura conectado al ciclo de vida de la aplicación. No envía órdenes ni opera con dinero real.

## Requisitos

- Python 3.11 o superior.
- PostgreSQL 15 o superior para un entorno persistente compartido.
- SQLite local se utiliza por defecto únicamente para desarrollo y pruebas básicas.

## Instalación y ejecución

Desde esta carpeta:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Configura la conexión PostgreSQL mediante la variable de entorno `DATABASE_URL`. Ejemplo:

```bash
export DATABASE_URL="postgresql+psycopg://usuario:contraseña@localhost:5432/trading_inteligente"
alembic upgrade head
uvicorn app.main:app --reload
```

No guardes credenciales en el repositorio. En Windows, configura `DATABASE_URL` desde el entorno de ejecución antes de iniciar la API.

Si no se define `DATABASE_URL`, se utiliza `sqlite:///./trading_inteligente.db` en la carpeta desde la que se inicia el backend. Este modo es local y no sustituye PostgreSQL en un despliegue.

Documentación interactiva: `/docs`.

## Endpoints

- `GET /health`
- `GET /api/v1/system/status`
- `GET /api/v1/market-data/status`: informa configuración, conexión y contadores del feed público.
- `GET /api/v1/market-data/health`: informa salud y frescura por símbolo; nunca autoriza ejecución.
- `POST /api/v1/portfolio`: crea una cartera virtual; saldo inicial por defecto 1000 USDT, configurable.
- `GET /api/v1/portfolio`: consulta la cartera y su libro de movimientos.
- `GET /api/v1/portfolio/reconciliation`: verifica la coherencia del libro sin modificar datos.
- `POST /api/v1/portfolio/deposits`: registra un depósito virtual positivo.
- `POST /api/v1/portfolio/withdrawals`: registra un retiro virtual; rechaza importes superiores al saldo disponible.
- `POST /api/v1/risk/position-size`: calcula tamaño usando el saldo contable y la exposición de posiciones `OPEN` persistidas; guarda la evaluación `INFORMATIONAL_ONLY`. No crea ni aprueba órdenes.
- `GET /api/v1/risk/assessments`: consulta las últimas 50 evaluaciones auditadas.

No hay endpoints HTTP para crear, cancelar o ejecutar órdenes paper. El servicio interno `PaperOrderService` solo registra intenciones `AWAITING_PRICE` y permite cancelarlas; no evalúa riesgo, no reserva exposición y no simula fills.

## Base de datos y migraciones

- SQLAlchemy 2.x gestiona las sesiones y modelos.
- Alembic mantiene el esquema versionado.
- La cartera tiene una clave única de instancia para impedir carteras duplicadas.
- El libro contable utiliza una clave de idempotencia única por movimiento.
- La creación de la cartera y su depósito inicial se confirman dentro de una única transacción.
- Ejecuta `alembic upgrade head` antes de iniciar una instalación PostgreSQL nueva.
- No se crean tablas automáticamente al arrancar la API; las migraciones son explícitas.

## Pruebas

```bash
pytest
```

Las pruebas de persistencia usan SQLite local. Esto comprueba la lógica transaccional básica, pero no sustituye pruebas de concurrencia, bloqueos y recuperación ejecutadas contra PostgreSQL real.

## Limitaciones y seguridad

- La cartera y todos los movimientos virtuales se guardan en el libro contable persistente.
- Depósitos y retiros requieren una clave de idempotencia (8–128 caracteres); repetir la misma petición no duplica el movimiento y reutilizar la clave con datos diferentes devuelve conflicto.
- Los retiros se registran como importes negativos y no pueden reducir el saldo por debajo de cero.
- Los movimientos virtuales no representan transferencias bancarias ni movimientos de criptoactivos reales.
- Existe el registro SQL `paper_positions` para posiciones virtuales `OPEN`/`CLOSED`. Las aperturas y cierres internos pasan por `PaperPositionService`, que bloquea la cartera, revalida el riesgo y registra posición más auditoría en una transacción. No hay endpoint público ni integración con el motor.
- El cálculo de riesgo usa el saldo disponible del libro como proxy conservador de equity (no incluye valoración de posiciones ni P&L no realizado) y suma el nocional USDT de posiciones `OPEN`. Las posiciones `CLOSED` no cuentan.
- Los campos `equity` y `existing_exposure` enviados por clientes ya no forman parte del contrato de riesgo y no controlan el cálculo; los valores efectivos se obtienen en el backend.
- El endpoint de evaluación de riesgo sigue siendo informativo (`approved_for_simulation=false`). El guard transaccional interno sí vuelve a calcular el riesgo al abrir una posición, pero todavía no está conectado a órdenes ni a un motor.
- Las órdenes paper solo existen como intenciones internas `AWAITING_PRICE` o `CANCELLED`. El feed de mercado no cambia estados de órdenes, no evalúa riesgo, no reserva exposición y no genera fills.
- El cálculo de riesgo aplica límites provisionales del 1% del equity para pérdida estimada hasta stop más costes y del 10% del equity como exposición nocional agregada máxima.
- La petición acepta `round_trip_fee_bps`, `round_trip_spread_bps` y `round_trip_slippage_bps` (puntos básicos estimados de ida y vuelta); equity y exposición se calculan internamente.
- Cada evaluación se persiste en `risk_assessments`, incluyendo solicitud, resultado, decisión informativa e instante de creación; la migración `0002_risk_assessments` crea la tabla.
- La migración `0003_paper_positions` crea el registro de posiciones; `0004_position_execution_guard` incorpora el guard interno y su auditoría; `0005_paper_order_intents` crea el registro de intenciones de órdenes y eventos.
- La auditoría es trazabilidad operativa básica, no un registro inmutable frente a administradores ni una autorización de ejecución.
- La exposición actual se calcula sumando `notional_usdt` de posiciones abiertas en `paper_positions`; no depende de una cifra de exposición enviada por el cliente.
- El cálculo redondea las pérdidas estimadas de forma conservadora y no permite apalancamiento.
- El resultado siempre devuelve `approved_for_simulation=false`; sigue siendo informativo y no es una barrera conectada a un motor de órdenes.
- El sistema no envía órdenes a exchanges, no requiere claves API y no gestiona dinero real.
- No introducir claves API ni secretos en el repositorio.


## Conciliación del libro virtual

`GET /api/v1/portfolio/reconciliation` comprueba que exista exactamente un asiento inicial, que coincida con el capital configurado, que cada movimiento tenga moneda y signo válidos y que el saldo acumulado no sea negativo. Devuelve `CONSISTENT` o `INCONSISTENT`, el saldo calculado, el número de asientos y una lista de incidencias. Es una comprobación de integridad del libro; no compara contra un saldo materializado independiente porque el libro contable es la fuente de verdad.


## Guard transaccional interno de posiciones — entrega 10

Se añadió `PaperPositionService` como componente **interno**, sin rutas HTTP públicas y sin conexión al motor de trading. Toda apertura y cierre de posiciones nuevas debe pasar por este servicio; no se debe escribir directamente en `paper_positions` desde estrategias o controladores.

- Apertura: bloquea la fila singleton de cartera con `SELECT FOR UPDATE`, obtiene el saldo del libro y la exposición de posiciones abiertas, recalcula el tamaño permitido con los límites de riesgo y costes, y rechaza la cantidad solicitada si supera `suggested_quantity`.
- Si la cantidad pasa, inserta la posición `OPEN` y su auditoría `OPEN` dentro de la misma transacción.
- Idempotencia de apertura: `idempotency_key` única; repetir los mismos datos devuelve la misma posición y reutilizar la clave con datos diferentes produce conflicto.
- Cierre: bloquea la misma fila de cartera, valida que la posición pertenezca a la cartera y siga abierta, cambia su estado a `CLOSED` y registra auditoría en una sola transacción.
- Idempotencia de cierre: la clave de cierre queda registrada en `position_audits`; repetirla sobre la misma posición devuelve el resultado ya cerrado.
- La migración `0004_position_execution_guard` añade stop, claves idempotentes y `position_audits`.

El cierre **no calcula P&L**, no acredita efectivo y no representa una ejecución de mercado: solo cambia el estado del registro de exposición. No hay endpoints de apertura/cierre, órdenes paper, precios de salida ni ejecución. El servicio interno no equivale todavía a un simulador de órdenes.

La serialización concurrente depende de que todos los escritores futuros bloqueen la misma fila de cartera y usen este servicio. GitHub Actions run #118 validó la migración SQLite, la migración PostgreSQL 16 y las pruebas de aperturas concurrentes: dos peticiones que individualmente caben, pero juntas exceden el tope, no pueden aprobarse ambas. Esta verificación es de CI, no de producción.


## Intenciones de órdenes paper — entrega 11

Se añadió `PaperOrderService` como componente interno. Registra órdenes MARKET/LIMIT en estado `AWAITING_PRICE`, conserva símbolo, lado, cantidad, stop y, para LIMIT, precio límite. Las órdenes pueden cancelarse y cada transición se registra en `paper_order_events`.

**Importante:** `AWAITING_PRICE` no significa que la orden esté autorizada ni enviada al mercado. La creación devuelve `risk_decision=NOT_EVALUATED`, no reserva exposición y no crea una posición. La cancelación tampoco representa una cancelación en exchange: solo cambia el registro local. La migración 0005 y la suite de pruebas quedaron verificadas en GitHub Actions run #130 contra SQLite y PostgreSQL 16: https://github.com/marketingfria/Trading-Inteligente/actions/runs/47458932854.

No hay endpoint público, feed de cotizaciones, evaluación final de riesgo, motor de matching ni fills. Antes de implementar fills se necesita una fuente de precios validada y un flujo que vuelva a ejecutar el guard de riesgo atómicamente justo antes de crear la posición.


## Datos de mercado de solo lectura — primera capa de validación

Se incorporó MarketDataService y el modelo MarketQuoteModel para recibir eventos de ticker público de Binance Spot (24hrTicker), validar y persistir snapshots. La migración 0006_market_quotes crea la tabla market_quotes.

- Exige tipo de evento 24hrTicker, símbolo con formato válido y timestamp de evento en milisegundos.
- Valida bid, ask y last como decimales positivos, finitos y con máximo 8 decimales; rechaza un spread invertido.
- Conserva por separado el timestamp de origen y el instante de recepción.
- Rechaza eventos con más de 5 segundos de antigüedad y timestamps más de 2 segundos en el futuro.
- get_latest_quote() vuelve a comprobar frescura; si no existe cotización o está obsoleta, falla de forma cerrada.
- `MarketDataService` no abre conexiones de red ni tiene endpoint público: valida y persiste eventos que recibe un adaptador. La conexión de red está separada en `BinanceTickerStream`, descrito más abajo. Ninguna de las dos capas modifica órdenes, evalúa riesgo ni crea fills/posiciones.

El evento 24hrTicker de Binance WebSocket publica E (event time), s (symbol), b (best bid), a (best ask) y c (last price), por lo que se usa el timestamp de origen y no se inventa uno desde el reloj local. Documentación: https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md.

**Límite importante:** las pruebas automatizadas usan eventos controlados y base de datos de prueba. No demuestran que exista una conexión real a Binance ni que el sistema esté recibiendo precios en vivo.


## Adaptador WebSocket público Binance Spot — en validación

Se añadió `BinanceTickerStream` como adaptador asíncrono de solo lectura. Construye una suscripción combinada `@ticker` para los símbolos configurados y consume el stream público `data-stream.binance.vision`; cada evento se pasa al `MarketDataService` existente, que conserva la validación y persistencia.

- No requiere API key ni firma solicitudes; el host se limita a streams de datos públicos.
- Usa la gestión de ping/pong de la biblioteca WebSocket (ping cada 20 segundos, timeout 60 segundos).
- Tiene timeout de 10 segundos sin eventos, cierre ordenado mediante `stop_event` y reconexión exponencial limitada entre 1 y 30 segundos.
- Rechaza símbolos que no estén en la suscripción y contabiliza mensajes recibidos, cotizaciones aceptadas/rechazadas y reconexiones.
- La conexión es inyectable para pruebas; la suite usa un stream falso y no depende de Binance externo.

**Estado operativo:** el adaptador está incorporado como componente y su CI terminó correctamente en el run #158 (`47461371314`), que validó instalación, migraciones SQLite/PostgreSQL 16 y pruebas completas PostgreSQL. Sin embargo, todavía no está iniciado desde FastAPI ni desde un supervisor de proceso. Por tanto, no hay feed en vivo activo ni endpoint de estado. Las pruebas usan sockets falsos y no verifican conectividad real. No actualiza órdenes, no evalúa riesgo, no crea fills ni posiciones.


## Feed Binance Spot opcional — entrega 14

El adaptador `BinanceTickerStream` se inicia desde el lifespan de FastAPI únicamente cuando `MARKET_DATA_ENABLED=true`. Por defecto está desactivado y no abre conexiones de red.

Configura los símbolos separados por comas, por ejemplo:

```bash
export MARKET_DATA_ENABLED=true
export MARKET_DATA_SYMBOLS="BTCUSDT,ETHUSDT"
```

Si se activa el feed sin símbolos, el inicio falla con un error explícito. El apagado de FastAPI señala el evento de parada, cancela la tarea y espera su finalización. El adaptador también cancela y recoge las tareas internas de recepción y espera si el proceso se interrumpe durante una lectura. El endpoint `GET /api/v1/market-data/status` informa si está habilitado/configurado, si la tarea sigue activa, conexión, símbolos, mensajes, cotizaciones aceptadas/rechazadas, reconexiones, último mensaje y último error.

Las pruebas de ciclo de vida inyectan un conector falso: comprueban el valor seguro por defecto, arranque con símbolos y apagado ordenado, y rechazo de configuración vacía. Esto no demuestra conectividad real ni recepción de datos en vivo. El feed sigue separado de PaperOrderService, PaperPositionService y el gestor de riesgo; no puede crear órdenes, fills ni posiciones. GitHub Actions run #168 terminó success para el SHA `cffbb3ac79c5bcb1a10d87a489a53644b3e96bc8`; validó instalación, migración SQLite, migración PostgreSQL 16 y suite completa contra PostgreSQL. Las pruebas usan un conector falso y no verifican conectividad real.


## Evaluación previa de órdenes paper — entrega 16

Se añadió `PaperOrderEvaluationModel`, la migración `0007_paper_order_evaluations` y el servicio interno `PaperOrderEvaluationService`. La evaluación lee la intención persistida, consulta una cotización vigente y registra una decisión independiente e idempotente. LONG usa ask y SHORT usa bid; LIMIT LONG requiere ask <= límite y LIMIT SHORT requiere bid >= límite.

Decisiones posibles verificadas: `WAITING_FOR_FEED`, `WAITING_FOR_PRICE`, `LIMIT_NOT_MET`, `BLOCKED_RISK_POLICY` y `CANCELLED`. MARKET y LIMIT alcanzadas siguen bloqueadas porque los límites 1%/10% son provisionales y no hay una política interna versionada y aprobada. La evaluación no cambia el estado de la orden.

El servicio no tiene endpoint HTTP público y no crea fills, posiciones, reservas de exposición ni movimientos contables; tampoco envía órdenes a Binance. Los campos de auditoría mantienen `execution_authorized=false`, `fills_created=false`, `positions_changed=false` y `ledger_changed=false`.

GitHub Actions [run #195](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47471370610) terminó success para el commit `f78d5fd32a83aeb511728cbe8c0a8ec4d51a421f`, con migraciones SQLite/PostgreSQL 16 y suite completa PostgreSQL. El feed continúa desactivado por defecto y no se ha probado conectividad real. Tampoco están implementadas reglas verificadas tick/lot/min-notional ni costes internos versionados.

Antes de cualquier fill deben resolverse política de riesgo, costes, reglas del mercado, reserva/liberación concurrente de exposición y contabilidad completa de cierre: el servicio actual de cierre solo cambia el estado de posición, sin precio de salida, P&L ni abono de efectivo.


### Correcciones de auditoría posteriores a CI #195

La evaluación exige ahora `last_message_at` además de feed habilitado/activo/conectado. La lectura de cotización acepta la sesión transaccional del evaluador para que el bloqueo de cartera/orden, la lectura del snapshot y la escritura de auditoría compartan transacción. La FK del historial de evaluaciones impide borrar órdenes con auditorías asociadas mediante `ON DELETE RESTRICT`.

Estas correcciones son posteriores al commit probado por CI #195 y están pendientes de una nueva ejecución de GitHub Actions. Aunque evaluación y cancelación bloquean cartera→orden en el mismo orden, falta todavía una prueba específica de carrera contra PostgreSQL.


### Verificación adicional tras CI #201

GitHub Actions [run #201](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47472398496) terminó success para el commit `c7a21f83cddca9ae92af65be3895a88140853105`; incluyó pruebas PostgreSQL de carrera evaluación/cancelación y retención de auditoría con `ON DELETE RESTRICT`.

La revisión siguiente exige que `last_message_at` no supere 10 segundos de antigüedad ni 2 segundos hacia el futuro. Añade pruebas para ambos límites y una prueba PostgreSQL de idempotencia con dos evaluaciones concurrentes de la misma cotización. Estos últimos cambios están pendientes de CI para el SHA `eb8f73e11809545d074c551d218881b775716136`.

El feed real Binance sigue sin verificarse; la evaluación no ejecuta órdenes ni genera fills.
