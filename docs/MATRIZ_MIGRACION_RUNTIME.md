# Matriz de migración del runtime compartido

Fecha: 2026-12-07
Rama de trabajo: `feature/shared-python-persistence-runtime`

Este inventario es parcial y deliberadamente conservador. Registra dependencias verificadas en los archivos consultados; no afirma que sean todas las referencias del repositorio.

## Dependencias confirmadas

| Archivo | Hallazgo comprobado | Riesgo para Android/core | Tratamiento |
|---|---|---|---|
| `backend/app/db/session.py` | Crea `_default_runtime`, `engine` y `SessionLocal` durante la importación. | Importar el módulo crea un runtime global de base de datos. | Mantener la fábrica pura; retirar el runtime global solo después de migrar todos sus consumidores. |
| `backend/app/main.py` | Importa `SessionLocal`, lo usa como valor predeterminado y construye `app = create_app()` al importar. | El adaptador HTTP y el runtime del servidor siguen ligados al arranque global. | Convertir el arranque del servidor en un punto explícito; conservar compatibilidad de despliegue hasta validar el nuevo entrypoint. |
| `backend/app/services/portfolio_service.py` | Importa `SessionLocal`, lo usa como argumento predeterminado y crea `portfolio_service` global. | La importación del servicio conserva acoplamiento a la base global. | Migrar primero todos los consumidores; después exigir `session_factory` y retirar singleton. |
| `backend/app/services/risk_service.py` | Importa `SessionLocal`, lo usa como argumento predeterminado y crea `risk_assessment_service` global. | Igual que cartera; riesgo no debe crear persistencia por sí mismo. | Migrar consumidores; mantener reglas y valores de riesgo sin cambios durante este trabajo. |
| `backend/app/services/paper_runtime.py` | Construye los servicios PAPER con una fábrica inyectada, pero importa módulos de servicio heredados. | El grafo PAPER es por instancia, pero sus imports todavía pueden cargar singletons globales. | Mantener la inyección y aislar imports/constructores heredados de forma coordinada. |
| `backend/app/services/application_runtime.py` | Compone cartera, riesgo y PAPER con la fábrica recibida. | La composición es por host, pero no neutraliza efectos secundarios de los módulos importados. | Mantener como composition root provisional; no declarar core independiente todavía. |

## Orden de migración seguro

### Fase A — Inventario exhaustivo antes de borrar compatibilidad

- [ ] Buscar todas las referencias a `SessionLocal`, `engine` y `_default_runtime` en backend, tests, scripts y configuración.
- [ ] Buscar imports y usos de cada singleton de servicio, no solo sus definiciones.
- [ ] Identificar fixtures y pruebas que dependen de singletons o de la app global.
- [ ] Registrar los puntos de entrada de Uvicorn, Alembic, scripts y tareas de fondo.
- [ ] Clasificar cada consumidor como servidor, prueba, herramienta de mantenimiento o core.

**Puerta de salida:** no retirar ningún singleton ni default mientras exista un consumidor sin migrar o una ruta de compatibilidad no documentada.

### Fase B — Servicios por instancia

- [ ] Cambiar consumidores para recibir servicios desde `TradingApplicationRuntime`.
- [ ] Hacer obligatoria la fábrica de sesiones en los constructores del core.
- [ ] Retirar los singletons solo después de que no existan imports/usos activos.
- [ ] Evitar que módulos de dominio creen engines, sesiones o tareas al importarse.

**Puerta de salida:** tests de servicios pasan con dos fábricas SQLite diferentes y sin estado compartido.

### Fase C — Hosts separados

- [ ] Host FastAPI crea su runtime en un punto de entrada/lifespan explícito.
- [ ] Host Android crea SQLite local e inyecta su fábrica directamente al core.
- [ ] Cerrar conexiones y recursos de cada host independientemente.
- [ ] El core puede importarse y probarse sin importar FastAPI.

**Puerta de salida:** pruebas de aislamiento, cierre, reapertura, persistencia y arranque limpio pasan en CI.

### Fase D — Android

- [ ] Verificar compatibilidad real de dependencias Python con Chaquopy/Android ABI.
- [ ] Medir memoria y consumo de CPU en el dispositivo objetivo antes de activar tareas periódicas.
- [ ] Implementar la interfaz Kotlin y el servicio en primer plano solo después de validar el runtime local.

## Límites de esta fase

- No cambiar estrategia, señales, ejecución ni políticas de riesgo.
- No habilitar órdenes reales: PAPER-only y Binance pública de solo lectura.
- No crear APK, VPS, credenciales o servicios de pago todavía.
- No fusionar PRs sin autorización expresa.

## Consumidores heredados confirmados en pruebas

La revisión de los tests confirma que la compatibilidad global no está limitada a producción. Los siguientes tests todavía usan directamente el runtime global, la aplicación global o el singleton de cartera:

| Test | Dependencia observada | Consecuencia para la migración |
|---|---|---|
| `backend/tests/test_portfolio_api.py` | Importa `SessionLocal`, `engine`, `app` y `portfolio_service`; usa `reset_for_tests()`. | Debe pasar a una aplicación y una fábrica de sesiones propias por fixture antes de retirar los globales. |
| `backend/tests/test_risk_api.py` | Importa `SessionLocal`, `engine`, `app` y `portfolio_service`; crea y consulta datos con la sesión global. | Migrar cartera, riesgo y posiciones al runtime de la aplicación de prueba. |
| `backend/tests/test_paper_cash_reservations.py` | Usa `SessionLocal` y `portfolio_service.reset_for_tests()`. | Aislar datos y estado del singleton por test. |
| `backend/tests/test_paper_cash_reservation_service.py` | Usa `SessionLocal` y el singleton de cartera además de servicios PAPER. | Inyectar una misma fábrica y los servicios del runtime en los escenarios. |
| `backend/tests/test_paper_cash_estimate_service.py` | Usa `SessionLocal` y el singleton de cartera. | Migrar fixtures y preparación de cartera. |
| `backend/tests/test_paper_cost_policy_approval_service.py` | Usa `SessionLocal` y el singleton de cartera. | Migrar fixtures y preparación de cartera. |
| `backend/tests/test_paper_trading_rules.py` | Usa `SessionLocal` y `engine`. | Preparar esquema y sesiones desde una fábrica de test aislada. |
| `backend/tests/test_paper_cost_policies.py` | Usa `SessionLocal` y `engine`. | Preparar esquema y sesiones desde una fábrica de test aislada. |
| `backend/tests/test_binance_spot_rule_capture_service.py` | Usa `SessionLocal` y `engine`. | Inyectar persistencia aislada al capturador y al servicio de aprobación. |
| `backend/tests/test_system_api.py` | Importa la aplicación global `app`. | Cambiar a una aplicación creada explícitamente por fixture. |
| `backend/tests/test_app_scoped_database_runtime.py` | Ya crea una aplicación con fábrica de sesiones explícita. | Sirve como patrón para migrar los tests API restantes. |
| `backend/tests/test_application_runtime.py` | Ya crea dos runtimes y dos bases SQLite separadas. | Sirve como patrón de aislamiento de servicios. |

Otros tests importan servicios por clase y no muestran en las líneas inspeccionadas uso directo de los singletons. Deben revisarse sus fixtures y efectos indirectos antes de considerar completa la migración.

## Secuencia revisada para retirar compatibilidad global

1. Introducir fixtures reutilizables que creen `DatabaseRuntime`, creen el esquema y lo cierren al finalizar.
2. Cambiar los tests de API para usar `create_app(session_factory=...)` y los servicios de `application.state.runtime`; dejar de importar la aplicación global.
3. Cambiar los tests de servicios PAPER para construir `create_paper_service_runtime(session_factory)` y compartir la misma fábrica en cada escenario.
4. Retirar el uso de `portfolio_service.reset_for_tests()`; el estado de test debe quedar aislado por base y runtime, no limpiarse mediante singletons globales.
5. Solo cuando todos los consumidores estén migrados, hacer obligatoria la inyección de `session_factory` y retirar los singletons/defaults de servicio.
6. Finalmente, desacoplar la creación del runtime de base de datos y de la aplicación FastAPI del momento de importación.

**Nueva puerta de salida:** todos los tests de API y PAPER deben pasar usando runtimes aislados, sin importar `SessionLocal`, `engine`, `app` global ni singletons de servicio desde sus fixtures.

