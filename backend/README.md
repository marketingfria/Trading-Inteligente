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
- `POST /api/v1/risk/position-size`: calcula tamaño indicativo con costes y exposición recibida; guarda solicitud/resultado como auditoría `INFORMATIONAL_ONLY`, sin crear órdenes ni aprobar simulación.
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
- Las operaciones simuladas aún no están implementadas.
- El cálculo de riesgo aplica límites provisionales del 1% del equity para pérdida estimada hasta stop más costes y del 10% del equity como exposición nocional agregada máxima.
- La petición acepta `round_trip_fee_bps`, `round_trip_spread_bps` y `round_trip_slippage_bps` (puntos básicos estimados de ida y vuelta), además de `existing_exposure`.
- Cada evaluación se persiste en `risk_assessments`, incluyendo solicitud, resultado, decisión informativa e instante de creación; la migración `0002_risk_assessments` crea la tabla.
- La auditoría es trazabilidad operativa básica, no un registro inmutable frente a administradores ni una autorización de ejecución.
- `existing_exposure` lo aporta el llamador: el servicio todavía no consulta posiciones persistidas ni calcula exposición real de cartera.
- El cálculo redondea las pérdidas estimadas de forma conservadora y no permite apalancamiento.
- El resultado siempre devuelve `approved_for_simulation=false`; sigue siendo informativo y no es una barrera conectada a un motor de órdenes.
- El sistema no envía órdenes a exchanges, no requiere claves API y no gestiona dinero real.
- No introducir claves API ni secretos en el repositorio.


## Conciliación del libro virtual

`GET /api/v1/portfolio/reconciliation` comprueba que exista exactamente un asiento inicial, que coincida con el capital configurado, que cada movimiento tenga moneda y signo válidos y que el saldo acumulado no sea negativo. Devuelve `CONSISTENT` o `INCONSISTENT`, el saldo calculado, el número de asientos y una lista de incidencias. Es una comprobación de integridad del libro; no compara contra un saldo materializado independiente porque el libro contable es la fuente de verdad.
