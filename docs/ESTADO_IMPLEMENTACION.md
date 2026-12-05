# Estado de implementación — Trading Inteligente

**Actualizado:** 4 de diciembre de 2026  
**Rama:** main  
**Plataforma objetivo inicial:** Android + backend Python  
**Modo permitido en esta fase:** PAPER (simulación), sin dinero real.

## Resumen ejecutivo

El repositorio contiene una base inicial de backend y motor Python. La API ofrece estado del sistema, cartera virtual persistente, depósitos/retiros virtuales, conciliación contable y cálculo informativo de tamaño de posición. Todavía no existe un bot operativo, conexión a mercado, ejecución simulada de órdenes ni aplicación Android.

## Componentes y estado real

| Componente | Estado | Alcance |
|---|---|---|
| FastAPI | Inicial | Salud, estado, cartera, movimientos, conciliación y cálculo de riesgo. |
| SQLAlchemy/Alembic | Implementado inicialmente | Persistencia relacional y migración inicial. |
| SQLite | Validación local/CI | Base por defecto cuando no se configura DATABASE_URL. |
| PostgreSQL | En validación CI | Workflow con servicio PostgreSQL, migración y pruebas de concurrencia. No equivale aún a producción. |
| Libro contable virtual | Inicial | Capital inicial, depósitos, retiros, idempotencia y conciliación. |
| Riesgo | Cálculo informativo con exposición persistida | Usa saldo del libro y suma posiciones `OPEN`; no crea posiciones ni autoriza ejecución. CI de esta entrega pendiente. |
| Motor Python | Esqueleto | Snapshot inicial detenido; no consume mercado ni genera órdenes. |
| Datos de mercado | Pendiente | Sin conexión a Binance ni a otro proveedor. |
| Registro de posiciones paper | Modelo/migración inicial | Tabla `paper_positions` con estados OPEN/CLOSED; aún no existe flujo de alta/cierre desde el motor. |
| Órdenes paper | Pendiente | No existen todavía órdenes simuladas ni ejecución paper. |
| Android | Pendiente | No se ha creado el proyecto móvil. |

## Endpoints disponibles

- `GET /health`: comprueba que la API responde; no verifica por sí solo la base de datos.
- `GET /api/v1/system/status`: devuelve el estado inicial conservador.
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
- Acepta estimaciones de comisión, spread y deslizamiento de ida y vuelta en puntos básicos, más la exposición ya utilizada suministrada por el llamador.
- Calcula el tamaño más restrictivo entre presupuesto de pérdida y capacidad nocional restante; redondea la pérdida estimada de forma conservadora.
- La exposición nocional se obtiene automáticamente sumando `notional_usdt` de posiciones persistidas con estado `OPEN`; las posiciones `CLOSED` quedan excluidas. La API ya no acepta equity ni exposición como parámetros efectivos del cliente.
- El equity usado es el saldo disponible derivado del libro contable. Es un proxy de efectivo y todavía no incorpora valoración a mercado ni P&L no realizado.
- La tabla de posiciones existe, pero no hay aún endpoint ni ejecutor paper que registre aperturas/cierres. La prueba siembra registros directamente en PostgreSQL para validar el cálculo.
- Faltan cotizaciones verificadas, reglas de lote/tick, valoración mark-to-market, validación de costes reales, escritura transaccional de posiciones y conexión del guard al motor.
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
2. Implementar un servicio transaccional interno para abrir/cerrar posiciones y serializarlo con la evaluación de riesgo; mantener sin endpoint público hasta completar el guard.
3. Añadir reglas de precisión de precio/cantidad, comisiones reales del mercado y límites por símbolo.
4. Incorporar datos públicos de mercado en solo lectura y validar calidad/latencia.
5. Diseñar órdenes simuladas y posiciones solo después de conectar y probar todos los controles de riesgo.
6. Crear la aplicación Android y conectarla al backend.

**Regla de estado:** no marcar un componente como funcional por estar documentado o tener estructura. Solo se considera verificado cuando el código está integrado y las pruebas correspondientes pasan.
