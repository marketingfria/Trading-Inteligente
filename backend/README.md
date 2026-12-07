# Backend — Trading Inteligente

API FastAPI y servicios internos de cartera virtual, riesgo, datos públicos de mercado y preparación de órdenes paper. El backend y el motor Python están separados. **El proyecto sigue en modo seguro: no envía órdenes a exchanges, no usa credenciales privadas y no opera con dinero real.**

## Requisitos

- Python 3.11 o superior.
- PostgreSQL 16 recomendado para integración y despliegues compartidos.
- SQLite se utiliza en desarrollo y pruebas locales; no sustituye PostgreSQL para validar concurrencia y bloqueos.

## Instalación y ejecución

Desde la raíz del repositorio:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e "backend[dev]" -e engine
```

Configura PostgreSQL mediante `DATABASE_URL` antes de ejecutar las migraciones:

```bash
export DATABASE_URL="postgresql+psycopg://usuario:contraseña@localhost:5432/trading_inteligente"
cd backend
alembic upgrade head
uvicorn app.main:app --reload
```

Si no se define `DATABASE_URL`, el backend usa SQLite local según su configuración. No guardes contraseñas, claves API ni secretos en el repositorio.

La documentación interactiva está **desactivada por defecto** (`/docs`, `/redoc` y `/openapi.json`). Para desarrollo local únicamente, puedes activarla explícitamente con `API_DOCS_ENABLED=true` antes de iniciar Uvicorn. No la habilites en una instancia pública de producción.

## Despliegue reproducible con Docker Compose (PAPER)

El repositorio incluye un contenedor de backend no-root y una composición inicial
con PostgreSQL 16, migración previa al arranque de la API y volúmenes persistentes.
No incluye un worker de trading: el motor sigue detenido y desacoplado.

Desde la raíz del repositorio, en un host con Docker Engine y Docker Compose:

```bash
cp .env.example .env
```

Genera dos secretos distintos con el generador criptográfico de Python:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Copia un valor en `POSTGRES_PASSWORD` y otro en `API_OPERATOR_TOKEN` dentro de
`.env`. Usa el alfabeto URL-safe generado, conserva el archivo fuera de Git y
restringe sus permisos. No reutilices contraseñas ni tokens de otros servicios.

Valida la configuración y arranca:

```bash
docker compose config
docker compose up --build -d
docker compose ps
docker compose logs -f api
```

La API se publica solo en `127.0.0.1:8000`; no queda expuesta directamente a
Internet. Para acceso remoto, coloca delante un proxy inverso con HTTPS/TLS,
autenticación/controles de red y gestión segura de certificados. No abras el
puerto de la API públicamente ni reenvíes el puerto PostgreSQL.

La migración `alembic upgrade head` se ejecuta como servicio de inicialización
y la API espera a que termine correctamente. PostgreSQL usa healthcheck y sus
datos quedan en el volumen `postgres_data`. Los almacenes SQLite de claves
confiables y anti-replay quedan en `runtime_data`. Ambos volúmenes sobreviven
a `docker compose down`; **no uses `docker compose down -v` salvo que quieras
eliminar permanentemente los datos**.

Comprobación básica:

```bash
curl -fsS http://127.0.0.1:8000/health
```

`/health` es una comprobación de vida del proceso, no una prueba completa de
conectividad de negocio ni de disponibilidad de Binance. La configuración
mantiene `MARKET_DATA_ENABLED=false`, `API_DOCS_ENABLED=false` y no arranca
ningún worker ni genera órdenes. Esta composición es una base de despliegue
para pruebas controladas; todavía requiere validación real de build, arranque,
migración, persistencia y recuperación en un host Docker antes de considerarse
apta para producción.

## Autenticación de la API

La API usa un único token de operador para esta fase inicial. Configúralo en el
entorno del proceso; no lo guardes en Git, en el APK, en archivos compartidos ni
en logs:

```bash
export API_OPERATOR_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
# Solo para desarrollo local: export API_DOCS_ENABLED=true
uvicorn app.main:app --app-dir backend
```

Todas las rutas bajo `/api/` requieren
`Authorization: Bearer <token>`. La ruta `/health` permanece pública para
comprobaciones básicas de disponibilidad. Si el token no está configurado, las
rutas API responden `503` y no procesan solicitudes; si falta o no coincide,
responden `401`. El token debe tener al menos 32 caracteres. La comparación
se realiza con una función de tiempo constante.

En despliegues, configura el secreto directamente en el gestor de secretos o
en las variables protegidas del entorno y sirve la API únicamente mediante
HTTPS/TLS. No incluyas el token en URLs, parámetros, cuerpos de petición,
capturas ni mensajes de diagnóstico. Esta autenticación es un control de
operador único, no un sistema multiusuario ni una sustitución de TLS.

## Superficie HTTP

Rutas de salud y estado:
- `GET /health`
- `GET /api/v1/system/status`
- `GET /api/v1/market-data/status`: configuración y estado del adaptador público.
- `GET /api/v1/market-data/health`: salud y frescura por símbolo; no autoriza ejecución.

Cartera virtual:
- `POST /api/v1/portfolio`: crea la cartera y el asiento inicial en una transacción.
- `GET /api/v1/portfolio`: consulta la cartera y sus movimientos.
- `GET /api/v1/portfolio/reconciliation`: concilia el libro y las reservas sin mutar datos.
- `POST /api/v1/portfolio/deposits`: registra depósitos virtuales idempotentes.
- `POST /api/v1/portfolio/withdrawals`: registra retiros virtuales idempotentes, respetando efectivo reservado.

Riesgo:
- `POST /api/v1/risk/position-size`: cálculo informativo de tamaño a partir de datos persistidos; no crea ni aprueba órdenes.
- `GET /api/v1/risk/assessments`: consulta evaluaciones de riesgo auditadas.

La creación/cancelación de intenciones paper, la evaluación previa, la captura/aprobación de reglas y la reserva de efectivo se implementan como servicios internos. No deben confundirse con endpoints de ejecución. La documentación OpenAPI está desactivada por defecto; habilítala solo en desarrollo para inspeccionar el esquema.

## Arquitectura y límites funcionales actuales

### Cartera y ledger

- PostgreSQL/SQLite persisten la cartera virtual y sus movimientos.
- El ledger es la fuente de verdad del efectivo; no se mantiene un saldo materializado independiente.
- Los movimientos usan claves de idempotencia y restricciones de moneda, signo e importes.
- Depósitos y retiros validan invariantes contables antes de insertar movimientos nuevos.
- Los retiros consideran el efectivo reservado activo y no pueden consumirlo.
- La conciliación es de solo lectura y reporta incidencias del ledger, reservas y snapshots de reglas.
- Si se detecta corrupción o incoherencia relevante, las operaciones sensibles fallan cerrado; los endpoints de mutación devuelven conflicto en lugar de alterar el libro.

### Reservas de efectivo paper

- `PaperCashReservationService` reserva efectivo para intenciones LIMIT LONG bajo políticas de costes y reglas de mercado versionadas.
- La reserva tiene idempotencia, snapshot de la política y de la regla de mercado, y estados de ciclo de vida; la cancelación libera la reserva de forma transaccional.
- La consulta de referencia de precio se realiza fuera de la transacción/bloqueos; después se bloquean cartera, orden y regla y se revalidan los snapshots para evitar TOCTOU.
- La evidencia dinámica aceptada de `PERCENT_PRICE` queda persistida e inmutable junto a la reserva.
- Una reserva **no es** un fill, una posición abierta ni una orden enviada al exchange. No acredita P&L ni modifica el ledger como si hubiera ocurrido una operación.

### Reglas Binance Spot y PERCENT_PRICE

- La captura usa el endpoint público `/api/v3/exchangeInfo`, sin autenticación.
- Se validan los filtros admitidos y sus parámetros con Decimal; filtros desconocidos o no soportados bloquean la validación.
- Las reglas tienen versiones y estados de validación/aprobación separados. Capturar o validar una regla no equivale a aprobarla.
- `PERCENT_PRICE` conserva multiplicadores y ventana de promedio; la validación de la regla guarda evidencia de referencia de precio.
- El selector/evaluador de referencia aplica frescura, fuente e intervalo compatibles. La reserva exige evidencia aceptada y congruente con la versión aprobada.
- `PERCENT_PRICE_BY_SIDE` y otros filtros no implementados siguen bloqueados; no deben aprobarse mediante fixtures o atajos de producción.

### Datos de mercado

- El adaptador Binance Spot usa streams públicos y es opcional.
- `MARKET_DATA_ENABLED=false` por defecto; si se activa, `MARKET_DATA_SYMBOLS` debe contener símbolos permitidos.
- El servicio valida formato, bid/ask/last, precisión y timestamps, y rechaza datos obsoletos o incoherentes.
- La salud del feed no equivale a autorización de trading.
- CI usa conectores y eventos controlados; no certifica que Binance esté conectado en un entorno desplegado.

### Órdenes, riesgo y motor

- Las intenciones MARKET/LIMIT y sus evaluaciones previas se conservan para auditoría, pero una evaluación puede quedar bloqueada por política de riesgo no aprobada.
- El endpoint de tamaño de posición es informativo; los límites históricos del 1%/10% son provisionales y no constituyen una política aprobada para ejecutar.
- El servicio interno de posiciones paper no es un motor de matching: su cierre histórico no calcula P&L ni acredita efectivo.
- El runtime del paquete `engine` mantiene un snapshot seguro: modo PAPER, estado STOPPED, sin conexión y `live_trading_enabled=false`; no consume un feed en vivo ni genera órdenes. Por separado, el motor incluye validación OHLCV y backtesting walk-forward **offline** para investigación reproducible; ese runner no está conectado a la API ni al ciclo de trading paper.
- No hay todavía una estrategia operativa validada ni paper trading autónomo prolongado. El backtesting walk-forward offline está implementado, pero no acredita rentabilidad ni autoriza una estrategia para operar.

## Migraciones y pruebas

Las migraciones Alembic son explícitas; ejecuta `alembic upgrade head` antes de iniciar una instalación nueva. No se crean tablas automáticamente al arrancar.

Desde la raíz del repositorio:

```bash
pytest backend/tests engine/tests
```

El workflow de GitHub Actions instala ambos paquetes, aplica migraciones sobre SQLite y PostgreSQL 16 y ejecuta la suite contra PostgreSQL 16. El run #392 validó el commit `fd8c643cd9d89713a12299e55c2a6cef9a501798`: instalación, ambas migraciones y suite PostgreSQL terminaron correctamente. Este resultado corresponde a ese SHA y no sustituye el CI de commits posteriores.

## Seguridad y criterios para avanzar

- Mantener paper-only; no añadir claves privadas ni endpoints autenticados de exchange.
- No habilitar fills hasta tener política de riesgo aprobada, reglas de mercado completas, reserva transaccional de exposición, matching determinista y contabilidad de apertura/cierre con P&L.
- Antes de usar el backtesting para evaluar una estrategia: documentar y validar la fuente histórica, granularidad, tratamiento de velas incompletas, zona horaria, comisiones, spread, deslizamiento, latencia y reglas de ejecución; conservar la procedencia de los datos y separar cronológicamente train, validation y holdout.
- Separar cronológicamente entrenamiento, validación y prueba; evitar look-ahead, survivorship bias y selección retrospectiva de parámetros.
- Reportar al menos retorno neto, drawdown máximo, exposición, número de operaciones, tasa de acierto junto con payoff, profit factor y estabilidad por periodo; no declarar rentabilidad sin resultados reproducibles fuera de muestra.
- Toda nueva autorización debe ser explícita, versionada, auditable y protegida por controles centrales que ninguna estrategia pueda sobreescribir.


### Registro de claves confiables para procedencia histórica

El backend puede inicializar el registro local de claves públicas del motor
mediante `TRUSTED_SOURCE_KEYS_DB_PATH`. La variable debe contener una ruta
absoluta a un archivo persistente; si no se configura, el registro permanece
desactivado. Al iniciar, el backend abre el almacén y restringe los permisos
del archivo SQLite a lectura/escritura del propietario en sistemas POSIX.

Ejemplo de desarrollo (desde la raíz del repositorio):

```bash
mkdir -p ./var
chmod 700 ./var
export TRUSTED_SOURCE_KEYS_DB_PATH="$(pwd)/var/trusted-source-keys.sqlite3"
uvicorn app.main:app --app-dir backend
```

El estado se consulta en `GET /api/v1/source-provenance/status`; solo informa
si el almacén está configurado y cuántas claves activas existen. No expone
identificadores ni material criptográfico. La ausencia de claves se informa
como `EMPTY`, nunca se sustituye por claves aportadas por una petición.

La provisión y revocación de claves se realiza fuera de HTTP mediante una
operación administrativa controlada sobre `SQLiteTrustedKeyStore`. No existe
endpoint público para registrar claves. Las claves privadas permanecen fuera
del backend y del repositorio, en un KMS/HSM o gestor de secretos.

**Estado actualizado — entregas 18A, 18B y 18C**

El pipeline interno de OHLCV histórico ya está implementado en tres etapas:

- **18A — descarga y firma:** descarga de solo lectura desde el endpoint fijo público de Binance Spot, valida las velas y firma con Ed25519 el manifiesto y las huellas de los datos/evidencia. No usa claves privadas de Binance.
- **18B — persistencia y recuperación:** guarda metadatos, manifiesto firmado, evidencia original y velas normalizadas en una única transacción SQLAlchemy. La recuperación vuelve a comprobar integridad, huellas, clave confiable y firma antes de devolver los datos.
- **18C — backtest autenticado:** `AuthenticatedBacktestService.run_persisted()` recupera por `ingestion_id`, exige procedencia Binance Spot REST configurada, verifica el manifiesto y consume los identificadores anti-replay antes de ejecutar el runner walk-forward autenticado.

Para el servicio autenticado se requieren los dos almacenes persistentes y separados descritos arriba. El flujo es interno: **no existe endpoint HTTP para descargar, ingerir o lanzar este backtest**, no hay ingestión automática y no se conecta al ciclo operativo del motor. La descarga/firma requiere una clave privada de ingestión configurada externamente; nunca debe incorporarse al repositorio. La firma acredita al servicio de ingestión configurado, no a Binance ni a la veracidad económica de los datos.

La CI documentada para la entrega 18C aprobó migraciones SQLite/PostgreSQL 16 y 519 pruebas (1 warning). El workflow posterior #579 también terminó correctamente, con instalación, migraciones SQLite/PostgreSQL 16 y suite de pruebas PostgreSQL. Estas pruebas no equivalen a una conexión real con Binance ni a una validación de producción.

**Límites operativos:** el runtime continúa en PAPER/STOPPED; no hay matching, fills, P&L realizado, órdenes al exchange ni trading real. La procedencia autenticada permite investigar/backtestear datos persistidos, pero no activa estrategias ni autoriza ejecución.
