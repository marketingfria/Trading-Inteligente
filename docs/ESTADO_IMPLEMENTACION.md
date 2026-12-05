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
| Riesgo | Informativo ampliado | Incluye costes estimados de ida y vuelta y capacidad nocional restante; no está conectado a posiciones persistidas ni autoriza ejecución. |
| Motor Python | Esqueleto | Snapshot inicial detenido; no consume mercado ni genera órdenes. |
| Datos de mercado | Pendiente | Sin conexión a Binance ni a otro proveedor. |
| Órdenes paper | Pendiente | No existen todavía órdenes simuladas ni posiciones. |
| Android | Pendiente | No se ha creado el proyecto móvil. |

## Endpoints disponibles

- `GET /health`: comprueba que la API responde; no verifica por sí solo la base de datos.
- `GET /api/v1/system/status`: devuelve el estado inicial conservador.
- `POST /api/v1/portfolio`: crea la cartera virtual con 1000 USDT por defecto o un capital inicial configurado.
- `GET /api/v1/portfolio`: devuelve cartera y libro contable.
- `POST /api/v1/portfolio/deposits`: registra un depósito virtual idempotente.
- `POST /api/v1/portfolio/withdrawals`: registra un retiro virtual idempotente y rechaza saldo insuficiente.
- `GET /api/v1/portfolio/reconciliation`: comprueba invariantes internas del libro.
- `POST /api/v1/risk/position-size`: cálculo informativo de tamaño; `approved_for_simulation=false`.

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
- La exposición existente todavía no se obtiene de posiciones almacenadas: es un dato de entrada y no debe interpretarse como control de cartera conectado.
- Faltan cotizaciones verificadas, reglas de lote/tick, cálculo automático de exposición de posiciones, validación de costes reales y conexión del gestor al motor.
- Los porcentajes siguen siendo provisionales y no constituyen una política de riesgo aprobada definitivamente.
- No se conectan claves de exchange ni se envían órdenes reales.
- No se habilita trading real ni custodia de fondos.

## Verificación automatizada

- Run #57 terminó correctamente: instalación, migración y pruebas sobre SQLite.
- Run #59 terminó correctamente con PostgreSQL 16, migración Alembic y pruebas de retiros simultáneos.
- Run #61 terminó correctamente con PostgreSQL 16, incluida la prueba de depósitos concurrentes con la misma clave idempotente.
- La ampliación del cálculo de riesgo incluye pruebas para comisiones, spread, deslizamiento, exposición ya utilizada, validación de entradas y bloqueo de aprobación. Su CI está pendiente de confirmación.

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

1. Confirmar CI del gestor de riesgo ampliado.
2. Conectar la exposición agregada a posiciones persistidas y hacer que el motor no pueda omitir la validación.
3. Añadir reglas de precisión de precio/cantidad, comisiones reales del mercado y límites por símbolo.
4. Incorporar datos públicos de mercado en solo lectura y validar calidad/latencia.
5. Diseñar órdenes simuladas y posiciones solo después de conectar y probar todos los controles de riesgo.
6. Crear la aplicación Android y conectarla al backend.

**Regla de estado:** no marcar un componente como funcional por estar documentado o tener estructura. Solo se considera verificado cuando el código está integrado y las pruebas correspondientes pasan.
