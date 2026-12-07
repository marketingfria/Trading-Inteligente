# Estado del desacoplamiento del runtime

Fecha: 2026-12-07
Rama: `feature/shared-python-persistence-runtime`
Commit validado: `f33a5233743ac1e146e0ec8e76c8eb4aeb9f94a6`

## Validación

El workflow `Python checks` terminó con conclusión `success`:
https://github.com/marketingfria/Trading-Inteligente/actions/runs/47932824807

El job `tests` completó correctamente las validaciones de instalación, migraciones SQLite/PostgreSQL, configuración Docker Compose, construcción de imagen, smoke tests, pruebas PostgreSQL y validación de respaldos.

## Qué quedó demostrado

- `TradingApplicationRuntime` compone cartera, riesgo y servicios PAPER usando una fábrica de sesiones recibida por parámetro.
- Dos instancias creadas con fábricas distintas conservan referencias de persistencia independientes en las pruebas actuales.
- FastAPI obtiene cartera, riesgo y PAPER desde `application.state.runtime`.

## Bloqueos que siguen abiertos

El core todavía no está desacoplado de la persistencia global ni listo para empaquetarse en Android:

- `backend/app/db/session.py` crea `_default_runtime`, `engine` y `SessionLocal` durante la importación.
- `backend/app/main.py` importa `SessionLocal`, lo usa como valor predeterminado de `create_app` y ejecuta `app = create_app()` al importar.
- Los módulos de cartera, riesgo, datos de mercado y servicios PAPER aún conservan constructores con `SessionLocal` predeterminado y/o singletons globales.
- `application_runtime.py` importa esos módulos; por tanto, su composición por instancia no elimina por sí sola los efectos globales de importación.
- El inventario de consumidores de esos singletons y de `SessionLocal` todavía no está completo.

## Siguiente secuencia obligatoria

1. Completar el inventario de referencias e importadores en todo `backend/` y `tests/`, incluyendo rutas, scripts, tareas de fondo y pruebas.
2. Clasificar cada referencia como dependencia del adaptador FastAPI, compatibilidad heredada o dependencia real del core.
3. Migrar consumidores por grupos pequeños, sin eliminar singletons hasta que no queden referencias activas.
4. Hacer que los servicios del core requieran explícitamente una fábrica de sesiones y que el host sea dueño de crear/cerrar `DatabaseRuntime`.
5. Mover la creación de la app FastAPI y su runtime por defecto a un punto de entrada de servidor, evitando construcción de aplicación y base de datos al importar el core.
6. Añadir pruebas de importación sin FastAPI, aislamiento de dos SQLite, cierre independiente y persistencia tras reapertura.
7. Ejecutar toda la batería CI. Solo después iniciar la prueba de empaquetado Python/SQLite en Android.

## Límites que no cambian

- PAPER solamente; Binance pública en solo lectura.
- No activar órdenes reales ni cambiar reglas de riesgo.
- Los valores de riesgo existentes no se consideran aprobados por el usuario.
- No crear infraestructura de pago, credenciales ni secretos.
- No generar APK ni desplegar VPS en esta fase.
- No fusionar PRs sin autorización expresa.

Este documento registra el estado comprobado; no declara completado el desacoplamiento.
