# Estado del desacoplamiento del runtime

Fecha: 2026-12-08 (actualización posterior a CI #677)
Rama: `feature/shared-python-persistence-runtime`
Último commit de código validado: `9d904307859d6bc54da2f20d142efb8ce901f615`

## Validación CI

El workflow `Python checks` terminó correctamente en la ejecución #671:
https://github.com/marketingfria/Trading-Inteligente/actions/runs/47967085938

La CI #667 anterior registró **568 pruebas aprobadas, 0 fallidas y 40 advertencias**. La CI #671 también terminó con conclusión `success`; el resumen de ejecución confirma el éxito global del workflow. También pasaron instalación, migraciones SQLite/PostgreSQL, construcción de imagen, smoke tests Docker Compose (incluida persistencia tras recrear contenedores), pruebas PostgreSQL y validación del paquete de backup.

La corrección de la prueba de aprobaciones concurrentes establece el invariante correcto: las operaciones se serializan; al final debe existir una sola regla `APPROVED` por mercado y la anterior queda `RETIRED`. No se exige que la segunda petición devuelva necesariamente `CONFLICT`.

## Validación posterior: CI #677

La ejecución #677 terminó con conclusión `success` sobre el commit `9d904307859d6bc54da2f20d142efb8ce901f615`:
https://github.com/marketingfria/Trading-Inteligente/actions/runs/47972799011

Todos los pasos del job `tests` finalizaron correctamente: instalación, migraciones SQLite/PostgreSQL, configuración y construcción Docker, smoke tests de runtime, pruebas PostgreSQL y validación del backup. El resultado confirma la estabilidad de la rama en el backend; no equivale a una validación Android ni demuestra que el core ya esté desacoplado.

Desde CI #671 se avanzó en la inyección de persistencia para estimación de efectivo PAPER y en la adaptación de pruebas para usar fábricas aisladas. El servicio de reservas PAPER, cartera y riesgo todavía conservan compatibilidad global y siguen pendientes de migración coordinada.

## Qué está demostrado

- `TradingApplicationRuntime` compone cartera, riesgo y servicios PAPER con una fábrica de sesiones recibida por parámetro.
- Las pruebas existentes verifican runtimes SQLite separados con fábricas distintas.
- FastAPI obtiene cartera, riesgo y PAPER desde `application.state.runtime`.
- El flujo validado continúa siendo PAPER; no demuestra capacidad de operar con fondos reales.

## Bloqueos técnicos abiertos

El core aún no está desacoplado de la persistencia global ni preparado para Android:

- `backend/app/db/session.py` crea `_default_runtime`, `engine` y `SessionLocal` durante la importación.
- `backend/app/main.py` importa `SessionLocal`, lo usa como valor predeterminado de `create_app` y ejecuta `app = create_app()` al importar.
- `PortfolioService` y `RiskAssessmentService` conservan `SessionLocal` como valor predeterminado.
- `risk_service.py` crea además el singleton global `risk_assessment_service`.
- `application_runtime.py` inyecta una fábrica explícita, pero importa módulos que aún contienen esos defaults/singletons; por tanto, la composición aislada no elimina los efectos globales de importación.
- El inventario completo de consumidores de `SessionLocal`, `engine` y singletons aún no se ha cerrado.

## Próximos pasos obligatorios

1. Completar el inventario final de referencias e importadores en todo `backend/`, scripts y pruebas, incluyendo usos indirectos desde rutas y fixtures.
2. Clasificar cada uso como adaptador del servidor, compatibilidad heredada o dependencia del core.
3. Migrar consumidores por grupos pequeños y adaptar sus pruebas antes de retirar defaults o singletons.
4. Hacer que los servicios del core requieran una fábrica de sesiones explícita.
5. Separar la creación/cierre del runtime de base de datos y la construcción de FastAPI del import del core.
6. Añadir pruebas de importación sin FastAPI ni creación de DB global, aislamiento de dos SQLite, cierre independiente y persistencia tras reapertura.
7. Ejecutar toda la CI. Solo después iniciar una prueba mínima de compatibilidad Python/SQLite en Android (Chaquopy u otra alternativa).

## Inventario parcial confirmado (auditoría de imports)

La auditoría actual confirma 10 servicios que todavía conservan defaults de `SessionLocal`, incluidos `PortfolioService` y `RiskAssessmentService`. `paper_cash_estimate_service.py` ya fue migrado para exigir fábrica explícita:

- `binance_spot_rule_capture_service.py`
- `paper_cash_reservation_service.py`
- `paper_cost_policy_approval_service.py`
- `paper_order_evaluation_service.py`
- `paper_order_service.py`
- `paper_position_service.py`
- `paper_trading_rule_approval_service.py`
- `percent_price_rule_validation_service.py`
- `portfolio_service.py` (también crea `portfolio_service`)
- `risk_service.py` (también crea `risk_assessment_service`)

`paper_runtime.py` sí compone el grafo PAPER pasando la fábrica explícita, pero importa servicios cuyos módulos conservan compatibilidad global. La auditoría de consumidores en rutas, scripts y pruebas todavía está pendiente; por eso no se han eliminado defaults ni singletons. La migración de `MarketDataService` ya está aplicada y pasó CI #671. Los cambios posteriores de estimación de efectivo y pruebas aisladas están incluidos en el commit validado por CI #677. Antes de migrar el siguiente servicio, se debe completar el inventario de consumidores de los restantes servicios y adaptar pruebas heredadas de forma coordinada.

## Consumidores heredados localizados en pruebas

La auditoría de `backend/tests/` confirma que no basta con cambiar los constructores: varias pruebas todavía ejercitan deliberadamente la compatibilidad global.

- `test_paper_cash_estimate_service.py` y `test_paper_cost_policy_approval_service.py` usan `SessionLocal`/ `engine`, el singleton `portfolio_service` y crean servicios sin fábrica explícita.
- `test_paper_order_evaluation_postgres.py`, `test_portfolio_api.py` y `test_risk_api.py` también usan directamente los globals y/o instancian servicios sin inyección.
- Las pruebas nuevas de runtime aislado y varias pruebas de servicios PAPER ya inyectan una fábrica independiente.

Por tanto, la migración debe separar primero las pruebas de compatibilidad del servidor de las pruebas del core aislado. No se debe borrar el singleton de cartera ni cambiar los defaults mientras esas pruebas sigan dependiendo de ellos. El siguiente grupo de trabajo será migrar los servicios PAPER de menor acoplamiento junto con sus pruebas; después se retirarán los globals de cartera/riesgo y finalmente el runtime por defecto del módulo de persistencia.

## Límites que no cambian

- PAPER solamente; Binance pública en solo lectura.
- No activar órdenes reales ni modificar estrategia o políticas de riesgo.
- Los valores de riesgo existentes no se consideran aprobados por el usuario.
- No crear infraestructura de pago, credenciales ni secretos.
- No generar APK ni desplegar VPS en esta fase.
- No fusionar PRs sin autorización expresa.

Este documento refleja el estado validado y **no declara completado el desacoplamiento ni la aplicación Android**.
