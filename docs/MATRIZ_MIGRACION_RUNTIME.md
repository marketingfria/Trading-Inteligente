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
