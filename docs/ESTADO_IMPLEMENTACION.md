# Estado de implementación — Trading Inteligente

**Actualizado:** 4 de diciembre de 2026  
**Rama:** main  
**Alcance del repositorio:** fundamentos del backend y motor Python, cartera virtual persistente con depósitos/retiros y cálculo informativo de riesgo.

## Resumen

El repositorio contiene una base inicial de código Python. La API incorpora cartera virtual persistente mediante SQLAlchemy/Alembic; no constituye todavía un bot de trading operativo ni una aplicación Android.

## Componentes creados

| Componente | Estado | Alcance real |
|---|---|---|
| Backend FastAPI | Inicial | API de salud, estado del sistema, cartera virtual y cálculo informativo de riesgo. |
| Contrato de estado | Inicial | Estados tipados; modo PAPER y trading real deshabilitado. |
| Motor Python | Esqueleto | Snapshot inicial detenido; todavía no procesa mercado ni órdenes. |
| Pruebas backend | Creadas | Verifican salud, estado seguro, cartera virtual, persistencia básica y cálculo de riesgo. |
| Pruebas motor | Creadas | Verifican modo PAPER y estado STOPPED. |
| GitHub Actions | Configurado | Ejecuta pruebas Python en push y pull request. |
| Android | Pendiente | No se ha creado todavía el proyecto móvil. |
| Datos de mercado | Pendiente | No hay conexión a Binance ni a otro proveedor. |
| Persistencia | Inicial | SQLAlchemy/Alembic; PostgreSQL se configura mediante `DATABASE_URL`; CI valida migración en SQLite. Falta prueba contra PostgreSQL real. |
| Libro virtual | Inicial | Depósitos/retiros persistentes, idempotencia y protección contra saldo negativo; sin transferencias reales. |

## Endpoints disponibles

- GET /health: comprueba que la API responde.
- GET /api/v1/system/status: devuelve el estado inicial del sistema.
- POST /api/v1/portfolio: crea la cartera virtual y registra el capital inicial.
- GET /api/v1/portfolio: consulta cartera y libro contable.
- GET /api/v1/portfolio/reconciliation: verifica integridad de asientos, capital inicial, signos, moneda y saldo acumulado.
- POST /api/v1/portfolio/deposits: registra depósitos virtuales idempotentes.
- POST /api/v1/portfolio/withdrawals: registra retiros virtuales idempotentes y bloquea saldo negativo.
- POST /api/v1/risk/position-size: cálculo informativo de tamaño; nunca aprueba ejecución.

El estado inicial es deliberadamente conservador:

- status = STOPPED
- mode = PAPER
- live_trading_enabled = false
- engine_connected = false

Estos valores no representan una sesión de simulación activa. Indican que el servicio está levantado, pero el motor aún no está conectado.

## Ejecutar el backend localmente

Requiere Python 3.11 o superior.

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
uvicorn app.main:app --reload
```

En Windows, activar el entorno con:

```powershell
.venv\\Scripts\\activate
```

Abrir http://127.0.0.1:8000/docs para consultar la documentación interactiva.

## Ejecutar pruebas

Desde la raíz del repositorio:

```bash
pip install -e "backend[dev]" -e engine
pytest backend/tests engine/tests
```

## Siguiente etapa

1. Ejecutar y revisar CI de esta entrega; añadir conciliación explícita del libro contable.
2. Probar PostgreSQL real, incluidas concurrencia, migraciones y recuperación.
3. Ampliar el gestor de riesgo con costes, límites de cartera y exposición agregada.
4. Conectar datos públicos de mercado en solo lectura y validar su calidad.
5. Crear la aplicación Android y conectarla a la API.

## Restricciones de seguridad

- No se envían órdenes a exchanges.
- No se requieren claves API.
- No se gestiona dinero real.
- No se declara funcional ningún módulo que solo tenga estructura o documentación.


## Verificación de integración continua

La primera ejecución de GitHub Actions detectó un error de sintaxis en el modelo Pydantic del contrato de estado. Se corrigió el archivo backend/app/schemas/system.py en el commit abd699c2ce3f0e3f11f7084e2930ea496cf519a9. La ejecución posterior de GitHub Actions confirmó la corrección; las ejecuciones recientes también verifican migración y pruebas.


---

## Etapa 2 — Cartera virtual y cálculo inicial de riesgo

Se añadieron los siguientes elementos al backend:

- `POST /api/v1/portfolio`: crea una cartera virtual con 1000 USDT por defecto; el saldo inicial puede configurarse.
- `GET /api/v1/portfolio`: consulta el saldo y el libro contable.
- Registro inicial de capital como entrada de libro mayor, con identificador y fecha UTC.
- Prevención de crear dos carteras en la misma instancia.
- `POST /api/v1/risk/position-size`: cálculo de cantidad orientativa por distancia al stop.
- Límite de riesgo de cálculo del 1% del equity y exposición nocional máxima del 10%.
- Sin apalancamiento y sin aprobación de ejecución; la respuesta siempre indica `approved_for_simulation=false`.
- Pruebas para creación de cartera, saldo configurable, duplicados, cartera inexistente, límites de riesgo y endpoint de cálculo.

### Limitación importante

La cartera se guarda en la base de datos configurada mediante SQLAlchemy. PostgreSQL se selecciona con `DATABASE_URL`; si no se define, se utiliza SQLite local. La migración inicial se aplica con Alembic. La validación CI cubre SQLite, pero todavía no se ha probado contra un servidor PostgreSQL real ni bajo concurrencia.

El cálculo de riesgo tampoco es todavía un control de ejecución: no recibe cotizaciones reales, comisiones, deslizamiento, tamaño mínimo de lote ni restricciones del mercado. No crea órdenes ni permite operar.

### Siguiente etapa técnica

1. Implementar movimientos virtuales idempotentes y conciliación del saldo.
2. Probar PostgreSQL real y concurrencia.
3. Ampliar el gestor de riesgo con costes, límites de cartera y exposición agregada.
4. Implementar órdenes simuladas únicamente después de validar los controles anteriores.


### Verificación de la etapa 2

Los endpoints y pruebas de cartera y cálculo de riesgo están incorporados en `main`. Las ejecuciones recientes de GitHub Actions completaron correctamente la suite Python; la etapa de persistencia también completó la migración Alembic sobre SQLite. Esto no sustituye una prueba contra PostgreSQL real.


---

## Etapa 3 — Persistencia de cartera y libro contable

**Alcance incorporado en código:**

- SQLAlchemy 2.x como capa de persistencia.
- Modelos relacionales para cartera virtual y movimientos del libro contable.
- Migración inicial Alembic: `0001_portfolio_ledger`.
- Restricción única para permitir una sola cartera por instancia.
- Clave de idempotencia única en cada movimiento contable.
- Creación de cartera y depósito inicial dentro de una transacción.
- Conexión configurable mediante `DATABASE_URL`.
- PostgreSQL con driver Psycopg 3 como destino de despliegue.
- SQLite local como alternativa de desarrollo y base de las pruebas automatizadas.
- Prueba añadida para comprobar que una nueva instancia del servicio recupera la cartera almacenada.

**Configuración PostgreSQL:**

```bash
export DATABASE_URL="postgresql+psycopg://usuario:contraseña@localhost:5432/trading_inteligente"
cd backend
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

**Límites de esta entrega:**

- La persistencia PostgreSQL está implementada mediante configuración y modelos, pero no se ha conectado a un servidor PostgreSQL real en esta ejecución.
- Las pruebas locales/CI usan SQLite y no demuestran todavía el comportamiento de concurrencia específico de PostgreSQL.
- No se han implementado depósitos adicionales, retiros, órdenes, posiciones ni P&L.
- La API no ejecuta operaciones reales ni simuladas.
- La migración debe aplicarse explícitamente antes de iniciar una instalación PostgreSQL nueva.
- No se crean tablas automáticamente al arrancar la API.

**Verificación:** GitHub Actions ejecutó correctamente la instalación, la migración Alembic sobre SQLite y la suite de pruebas Python. No equivale a una validación con PostgreSQL real.


---

## Etapa 4 — Movimientos de cartera virtual

**Implementado en código:**

- `POST /api/v1/portfolio/deposits` registra depósitos virtuales.
- `POST /api/v1/portfolio/withdrawals` registra retiros virtuales.
- Cada movimiento exige una clave de idempotencia única.
- Repetir exactamente la misma operación devuelve el estado actual sin duplicar el asiento.
- Reutilizar la misma clave con datos diferentes devuelve HTTP 409.
- Los depósitos se registran como importes positivos; los retiros, como importes negativos.
- Se rechazan importes no positivos, importes fuera del rango decimal admitido y retiros superiores al saldo disponible.
- La actualización del libro se realiza dentro de una transacción SQLAlchemy y bloquea la fila de cartera con `SELECT FOR UPDATE` en bases de datos que lo soportan.
- Se añadieron pruebas para depósitos, retiros, repetición idempotente, conflictos, saldo insuficiente, cartera inexistente y validación de importes.

**Límites de validación:** esta entrega debe pasar el workflow CI antes de considerarse verificada. Las pruebas SQLite no demuestran todavía bloqueo concurrente ni aislamiento en PostgreSQL. No hay transferencias bancarias, depósitos de exchange ni movimientos de dinero real.


---

## Etapa 5 — Conciliación del libro contable

- Se añadió `GET /api/v1/portfolio/reconciliation`, de solo lectura.
- Comprueba que exista exactamente un asiento inicial y que su importe coincida con `initial_balance`.
- Verifica moneda, tipo/signo de cada asiento y que el saldo acumulado nunca sea negativo.
- Devuelve estado `CONSISTENT` o `INCONSISTENT`, saldo calculado, número de asientos e incidencias identificadas.
- Se añadieron pruebas para libro consistente, capital inicial alterado y cartera inexistente.

**Nota de diseño:** el saldo disponible se deriva del libro mayor; no existe un segundo saldo materializado que permita una comparación independiente. Esta conciliación verifica invariantes contables del propio libro, no una réplica de saldo externa.

**Pendiente:** ejecutar el pipeline de GitHub Actions y, posteriormente, validar bloqueos y concurrencia contra PostgreSQL real.
