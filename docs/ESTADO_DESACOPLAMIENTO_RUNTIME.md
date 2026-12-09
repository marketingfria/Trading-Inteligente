# Estado del desacoplamiento del runtime

> **Snapshot histórico:** este informe refleja la revisión del 8 de diciembre de 2026. Para el estado vigente y los CI posteriores, consultar `docs/ESTADO_Y_CONTINUIDAD.md`. El runtime desacoplado y su composición de servicios ya tienen pruebas específicas posteriores; no usar los estados `in_progress` de esta captura como estado actual.

Fecha: 2026-12-08
Rama: `feature/shared-python-persistence-runtime`
Último cambio documental: `af87da95376ca75ea1912d319e295a8d97ac8538`

## Estado validado

- `TradingApplicationRuntime` compone cartera, riesgo y servicios PAPER mediante una `session_factory` recibida por parámetro.
- `PortfolioService` y `RiskAssessmentService` requieren una fábrica explícita; ya no importan `SessionLocal`, no usan esa fábrica como valor predeterminado y no exponen instancias globales.
- Los servicios PAPER revisados reciben la fábrica explícita.
- Las pruebas de aislamiento construyen runtimes SQLite separados y comprueban que cada grupo de servicios conserva su propia fábrica.
- Los módulos de ingesta, datos de mercado, almacenamiento, backtesting y servicios PAPER inspeccionados no muestran nuevas importaciones directas de `SessionLocal`.
- La API conserva pruebas heredadas que usan explícitamente `SessionLocal` como runtime de compatibilidad del servidor. Eso no debe confundirse con una dependencia del núcleo.

## CI

- El CI anterior del commit `3d8c69163eba` terminó correctamente: [ejecución 48069022700](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48069022700).
- La corrección documental del commit `af87da95376ca75ea1912d319e295a8d97ac8538` tiene la ejecución [48078485639](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48078485639), que en la última consulta seguía `in_progress`. No declarar aprobada esa revisión hasta que GitHub informe `success`.

## Acoplamientos globales restantes

1. `backend/app/db/session.py` crea `_default_runtime`, `engine` y `SessionLocal` al importar el módulo. También resuelve la URL desde variables de entorno.
2. `backend/app/main.py` importa `SessionLocal`, la usa como valor predeterminado de `create_app` y ejecuta `app = create_app()` al importar el módulo ASGI.
3. `backend/alembic/env.py` importa `DATABASE_URL` desde el módulo de sesión. Alembic es una herramienta del anfitrión de servidor/desarrollo, no debe convertirse en dependencia del runtime Android.
4. Las pruebas API heredadas importan `app` y usan deliberadamente la base de datos global de compatibilidad. Deben conservarse como pruebas del adaptador servidor o migrarse explícitamente a fixtures aisladas; no se deben borrar para hacer pasar el desacoplamiento.

## Decisión de arquitectura

No eliminar todavía el runtime global de `session.py`: el módulo ASGI y las pruebas heredadas lo consumen. El núcleo de servicios ya recibe la fábrica explícita, pero el siguiente cambio debe separar la construcción del runtime por anfitrión:

- La creación de `DatabaseRuntime` debe permanecer explícita y ser propiedad del anfitrión.
- El runtime de dominio debe poder importarse y probarse sin FastAPI, Uvicorn, variables de entorno ni creación automática de motores.
- El adaptador FastAPI puede conservar temporalmente un punto de entrada ASGI compatible, pero su creación de base de datos debe quedar claramente confinada al anfitrión servidor.
- Alembic seguirá obteniendo configuración desde el entorno de migraciones, sin forzar al núcleo a importar el módulo de sesión global.

## Próximos pasos

1. Comprobar el resultado del CI #48078485639.
2. Añadir pruebas que demuestren que importar `app.services.application_runtime` no importa FastAPI ni crea un motor global.
3. Separar el proveedor de runtime del servidor de la composición del núcleo, manteniendo el entrypoint ASGI compatible.
4. Añadir pruebas de creación/cierre independiente de dos runtimes SQLite y persistencia tras cerrar y reabrir.
5. Ejecutar toda la suite, migraciones SQLite/PostgreSQL y smoke tests antes de tocar Android.
6. Solo después probar en un entorno Android la compatibilidad real de Python, SQLAlchemy y SQLite.

## Límites de seguridad y alcance

- PAPER únicamente; Binance pública en solo lectura.
- No activar órdenes reales ni cambiar estrategia o políticas de riesgo.
- No asumir que los límites de riesgo existentes están aprobados por el usuario.
- No generar APK ni desplegar VPS durante esta fase.
- No crear infraestructura de pago, credenciales ni secretos.
- No fusionar PRs sin autorización expresa.

Este documento no declara terminado el desacoplamiento ni validada la ejecución en Android.
