# Auditoría de dependencias globales — runtime compartido

Fecha de revisión: 2026-12-07
Rama revisada: `feature/shared-python-persistence-runtime`
Commit base revisado: `67cd06ce3ec784d791dcc9304612ebef180cf9cb`

## Resultado

El runtime PAPER con fábrica de sesiones por aplicación mejora el aislamiento de las instancias FastAPI, pero el núcleo todavía NO está desacoplado de FastAPI ni de la persistencia global. No debe iniciarse todavía el trabajo de empaquetado Android.

## Hallazgos verificados en el código

| Archivo | Hallazgo | Consecuencia |
|---|---|---|
| `backend/app/db/session.py` | Crea `_default_runtime`, `engine` y `SessionLocal` al importar el módulo | Importar consumidores puede crear un runtime de base de datos global |
| `backend/app/main.py` | Importa `SessionLocal` y lo usa como valor predeterminado de `create_app`; al final ejecuta `app = create_app()` | Importar el módulo construye una aplicación FastAPI y el runtime por defecto |
| `backend/app/services/portfolio_service.py` | Importa `SessionLocal`, el constructor la usa como valor predeterminado y crea `portfolio_service = PortfolioService()` | Hay servicio singleton vinculado al runtime global |
| `backend/app/services/risk_service.py` | Importa `SessionLocal`, el constructor la usa como valor predeterminado y crea `risk_assessment_service = RiskAssessmentService()` | Hay servicio singleton vinculado al runtime global |
| `backend/app/services/paper_order_service.py` | Importa `SessionLocal`, lo usa como valor predeterminado y crea `paper_order_service = PaperOrderService()` | El módulo crea un servicio PAPER global |
| `backend/app/services/paper_cash_reservation_service.py` | Importa `SessionLocal`, lo usa como valor predeterminado y crea `paper_cash_reservation_service = PaperCashReservationService()` | El módulo crea un servicio PAPER global |
| `backend/app/services/paper_runtime.py` | Construye instancias por aplicación con la fábrica recibida | Correcto como contenedor, pero sus imports aún cargan módulos con dependencias globales |

La auditoría anterior es una lista de hallazgos confirmados, no una afirmación de que sean los únicos. Debe completarse una búsqueda sistemática de todos los consumidores antes de eliminar compatibilidad.

## Riesgo adicional: límites de riesgo

`backend/app/services/risk_service.py` define `RISK_LIMIT_PERCENT = Decimal("1.00")` y `MAX_EXPOSURE_PERCENT = Decimal("10.00")`. Estos valores están presentes en el cálculo informativo. No se consideran límites aprobados por el usuario y no deben convertirse en autorización de órdenes ni en política de producción. Mantenerlos sin cambios hasta que exista una política versionada y aprobación explícita.

## Corrección propuesta (no ejecutada en esta auditoría)

1. Inventariar todas las importaciones de `SessionLocal`, `engine`, singletons de servicio y llamadas a `create_database_runtime`.
2. Hacer que los constructores de servicios reciban explícitamente `session_factory`; retirar los singletons globales y migrar cada consumidor a contenedores por instancia.
3. Separar configuración y creación de persistencia del import de módulos. El anfitrión (FastAPI o Android) debe crear y cerrar su propio `DatabaseRuntime`.
4. Extraer interfaces de persistencia y servicios de dominio a un paquete sin imports de FastAPI. No se debe importar `app.main` desde el runtime.
5. Mantener FastAPI como adaptador HTTP. Las rutas llaman al runtime de aplicación mediante `request.app.state`.
6. Añadir pruebas que importen el núcleo sin FastAPI y sin crear conexión global; crear dos runtimes SQLite y comprobar aislamiento, cierre independiente y reapertura de datos.
7. Ejecutar toda la batería existente, incluyendo PAPER, ledger, riesgo, migraciones y PostgreSQL.

## Condición de salida

No declarar el core desacoplado hasta que:
- el runtime se pueda importar y crear sin FastAPI;
- no existan singletons de servicios conectados a una base global;
- las pruebas de aislamiento con dos SQLite pasen;
- CI esté verde;
- se haya demostrado la compatibilidad de empaquetado SQLite/Python en Android.

## Alcance

Esta auditoría no modifica reglas de trading, saldos, datos, migraciones ni límites de riesgo. No habilita órdenes reales. No fusiona ramas ni configura infraestructura de pago.
