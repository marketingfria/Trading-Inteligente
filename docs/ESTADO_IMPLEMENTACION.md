# Estado de implementación — Trading Inteligente

**Actualizado:** 4 de diciembre de 2026  
**Rama:** main  
**Alcance de esta entrega:** fundamentos iniciales del backend y del motor Python.

## Resumen

El repositorio ha pasado de ser exclusivamente documental a contener una primera base de código Python. Esta entrega no constituye todavía un bot de trading operativo ni una aplicación Android.

## Componentes creados

| Componente | Estado | Alcance real |
|---|---|---|
| Backend FastAPI | Inicial | API de salud y consulta del estado del sistema. |
| Contrato de estado | Inicial | Estados tipados; modo PAPER y trading real deshabilitado. |
| Motor Python | Esqueleto | Snapshot inicial detenido; todavía no procesa mercado ni órdenes. |
| Pruebas backend | Creadas | Verifican salud y estado seguro inicial. |
| Pruebas motor | Creadas | Verifican modo PAPER y estado STOPPED. |
| GitHub Actions | Configurado | Ejecuta pruebas Python en push y pull request. |
| Android | Pendiente | No se ha creado todavía el proyecto móvil. |
| Datos de mercado | Pendiente | No hay conexión a Binance ni a otro proveedor. |
| Persistencia | Pendiente | PostgreSQL todavía no está conectado. |

## Endpoints disponibles

- GET /health: comprueba que la API responde.
- GET /api/v1/system/status: devuelve el estado inicial del sistema.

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

1. Definir contratos de API versionados para cuenta virtual, mercado y controles.
2. Crear el libro contable de saldo virtual con movimientos idempotentes.
3. Implementar gestor de riesgo independiente y probado antes de permitir cualquier orden simulada.
4. Conectar datos públicos de mercado en solo lectura.
5. Crear la aplicación Android y conectarla a la API.

## Restricciones de seguridad

- No se envían órdenes a exchanges.
- No se requieren claves API.
- No se gestiona dinero real.
- No se declara funcional ningún módulo que solo tenga estructura o documentación.


## Verificación de integración continua

La primera ejecución de GitHub Actions detectó un error de sintaxis en el modelo Pydantic del contrato de estado. Se corrigió el archivo backend/app/schemas/system.py en el commit abd699c2ce3f0e3f11f7084e2930ea496cf519a9. La nueva ejecución automática debe confirmarse antes de considerar cerrada esta verificación.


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

La cartera actual usa almacenamiento temporal en memoria. Si el backend se reinicia, el saldo y el libro se pierden. Esto es únicamente una base de desarrollo para validar contratos y lógica. Antes de usarla como cartera de simulación real del proyecto, se debe migrar a PostgreSQL con transacciones, restricciones de unicidad, idempotencia y auditoría persistente.

El cálculo de riesgo tampoco es todavía un control de ejecución: no recibe cotizaciones reales, comisiones, deslizamiento, tamaño mínimo de lote ni restricciones del mercado. No crea órdenes ni permite operar.

### Siguiente etapa técnica

1. Diseñar persistencia PostgreSQL y migraciones.
2. Implementar movimientos virtuales idempotentes y conciliación del saldo.
3. Ampliar el gestor de riesgo con costes, límites de cartera y exposición agregada.
4. Implementar órdenes simuladas únicamente después de validar los controles anteriores.


### Verificación de la etapa 2

Los archivos y endpoints de cartera y cálculo de riesgo están incorporados en main. Se añadieron pruebas automatizadas para los escenarios principales. La consulta de ejecuciones de GitHub Actions no devolvió una ejecución asociada a los últimos commits, por lo que **la nueva suite todavía no se considera verificada en CI**. La ejecución inicial de CI anterior había fallado por un error de sintaxis ya corregido en el contrato de estado; no se debe confundir esa ejecución con una validación satisfactoria de esta etapa.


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

**Verificación:** pendiente de la ejecución de GitHub Actions correspondiente a los commits de esta etapa. No declarar esta etapa validada hasta que el workflow termine correctamente.
