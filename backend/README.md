# Backend — Trading Inteligente

API FastAPI para el proyecto Trading Inteligente. Incluye estado del sistema, cartera virtual persistente y cálculo informativo de riesgo. No envía órdenes ni opera con dinero real.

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
- `POST /api/v1/portfolio`: crea una cartera virtual; saldo inicial por defecto 1000 USDT, configurable.
- `GET /api/v1/portfolio`: consulta la cartera y su libro de movimientos.
- `GET /api/v1/portfolio/reconciliation`: verifica la coherencia del libro sin modificar datos.
- `POST /api/v1/portfolio/deposits`: registra un depósito virtual positivo.
- `POST /api/v1/portfolio/withdrawals`: registra un retiro virtual; rechaza importes superiores al saldo disponible.
- `POST /api/v1/risk/position-size`: calcula tamaño usando el saldo contable y la exposición de posiciones `OPEN` persistidas; guarda la evaluación `INFORMATIONAL_ONLY`. No crea ni aprueba órdenes.
- `GET /api/v1/risk/assessments`: consulta las últimas 50 evaluaciones auditadas.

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
- Existe el registro SQL `paper_positions` para posiciones virtuales `OPEN`/`CLOSED`, con restricciones de integridad. Aún no hay endpoint ni motor de ejecución que cree, actualice o cierre estas posiciones; por ahora se cargan únicamente desde servicios internos/pruebas.
- El cálculo de riesgo usa el saldo disponible del libro como proxy conservador de equity (no incluye valoración de posiciones ni P&L no realizado) y suma el nocional USDT de posiciones `OPEN`. Las posiciones `CLOSED` no cuentan.
- Los campos `equity` y `existing_exposure` enviados por clientes ya no forman parte del contrato de riesgo y no controlan el cálculo; los valores efectivos se obtienen en el backend.
- El servicio de evaluación sigue siendo informativo: no es aún una autorización transaccional vinculada a la creación de posiciones, porque todavía no existe el escritor de posiciones/ejecutor paper.
- Las operaciones simuladas aún no están implementadas.
- El cálculo de riesgo aplica límites provisionales del 1% del equity para pérdida estimada hasta stop más costes y del 10% del equity como exposición nocional agregada máxima.
- La petición acepta `round_trip_fee_bps`, `round_trip_spread_bps` y `round_trip_slippage_bps` (puntos básicos estimados de ida y vuelta); equity y exposición se calculan internamente.
- Cada evaluación se persiste en `risk_assessments`, incluyendo solicitud, resultado, decisión informativa e instante de creación; la migración `0002_risk_assessments` crea la tabla.
- La migración `0003_paper_positions` crea el registro de posiciones, con restricciones de lado, estado, cantidad, precio y nocional.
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

La serialización concurrente depende de que todos los escritores futuros bloqueen la misma fila de cartera y usen este servicio. Las pruebas PostgreSQL de aperturas concurrentes deben demostrar que dos peticiones que individualmente caben, pero juntas exceden el tope, no pueden aprobarse ambas. La migración y la suite de pruebas deben quedar verdes en GitHub Actions antes de considerar verificada esta entrega.
