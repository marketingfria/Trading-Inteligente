# Plan de desacoplamiento del núcleo de Trading Inteligente

Estado: diseño técnico; todavía no implementado ni validado en Android.

## Objetivo

Permitir que el mismo núcleo de dominio y servicios PAPER sea invocado por dos anfitriones distintos:

1. Android: interfaz Kotlin + servicio en primer plano, con ejecución local y persistencia SQLite privada.
2. Servidor futuro: FastAPI/Uvicorn + PostgreSQL.

La API HTTP no debe ser un requisito para ejecutar el motor localmente. Ambos anfitriones deben reutilizar las mismas reglas de cartera, riesgo, evaluación y ejecución PAPER.

## Situación comprobada en la rama

- `backend/app/main.py` construye FastAPI y crea servicios de cartera, riesgo y PAPER en `application.state`.
- `backend/app/services/paper_runtime.py` ya agrupa los servicios PAPER y recibe una `session_factory`.
- `backend/app/db/session.py` ofrece `create_database_runtime(database_url)`, pero también crea `_default_runtime`, `engine` y `SessionLocal` globales para compatibilidad del servidor.
- `backend/app/main.py` importa `SessionLocal` como valor predeterminado de `create_app`; por ello, importar la aplicación también importa el runtime global de persistencia.
- `engine/trading_engine/runtime.py` contiene actualmente un esqueleto de estado PAPER, no el orquestador operativo.
- `engine/pyproject.toml` declara una dependencia de criptografía; `backend/pyproject.toml` incluye FastAPI, Uvicorn y SQLAlchemy. Los servicios de cartera/PAPER están en el paquete backend, no en el paquete engine.

## Arquitectura objetivo

```text
Android (Kotlin UI + Foreground Service)     Servidor (FastAPI/Uvicorn)
                    |                                   |
                    +---------- Runtime Host ----------+
                                    |
                       TradingApplicationRuntime
                                    |
                 Servicios de dominio y orquestación PAPER
                                    |
                 Interfaces/adaptadores de persistencia
                                    |
                      SQLite local / PostgreSQL
                                    |
                   Binance pública, solo lectura
```

FastAPI debe limitarse a validar solicitudes HTTP, autenticar, traducir DTOs y llamar al runtime. El runtime no debe importar FastAPI, Request, HTTPException, TestClient ni Uvicorn.

## Secuencia de implementación obligatoria

### Fase 1 — Runtime independiente del transporte

- Crear un contenedor de aplicación que reciba explícitamente `session_factory` y dependencias externas.
- Incorporar en él cartera, riesgo y el contenedor PAPER existente.
- No leer variables de entorno dentro del runtime; la configuración la resuelve cada anfitrión.
- No crear motores ni sesiones globales al importar el runtime.
- Mantener temporalmente las rutas FastAPI actuales como adaptador, sin cambiar contratos HTTP.

### Fase 2 — Eliminar dependencias globales de persistencia

- Cambiar el valor predeterminado global `SessionLocal` por una fábrica construida explícitamente por el anfitrión.
- Mantener una ruta de compatibilidad para despliegues existentes hasta migrar todos los consumidores.
- Auditar todos los servicios, tareas, comandos, migraciones y pruebas que importen `SessionLocal`, `engine` o `DATABASE_URL`.
- No eliminar compatibilidad hasta que la búsqueda y las pruebas demuestren que no quedan consumidores.

### Fase 3 — Pruebas de aislamiento

- Instanciar dos runtimes SQLite distintos en el mismo proceso.
- Verificar que cada runtime solo ve sus propios datos y que cerrar uno no afecta al otro.
- Verificar que importar el runtime no crea conexiones, no lee configuración ambiental y no importa FastAPI.
- Ejecutar las pruebas existentes de cartera, ledger, riesgo, reservas, órdenes y persistencia PAPER.
- Mantener pruebas de migración y PostgreSQL en CI.

### Fase 4 — Viabilidad real de Android

Antes de construir la aplicación móvil, realizar una prueba mínima reproducible de empaquetado en Android para validar:
- Python y dependencias nativas requeridas.
- SQLAlchemy y el driver SQLite en el dispositivo/entorno de empaquetado elegido.
- Apertura, escritura, cierre y reapertura de una base SQLite dentro del almacenamiento privado de la app.
- Ciclo de vida del servicio en primer plano y recuperación tras cierre del proceso.

No asumir que Chaquopy soporta automáticamente todas las dependencias. Si SQLAlchemy o alguna dependencia crítica no funciona en Android, diseñar un adaptador SQLite nativo sin duplicar reglas de negocio; no sustituir silenciosamente la persistencia.

### Fase 5 — Integración Android

- Kotlin administra UI, permisos, notificaciones, servicio en primer plano y ciclo de vida.
- El runtime Python ejecuta análisis y PAPER mediante llamadas directas; no levanta FastAPI/Uvicorn local.
- El motor permanece PAPER-only y Binance se consulta únicamente mediante endpoints públicos de lectura.
- La parada de emergencia y la pausa deben persistir y bloquear nuevas entradas.
- La aplicación debe mostrar claramente cuándo está detenida, pausada, analizando, desconectada o recuperándose.

## Criterios para considerar completado el desacoplamiento

- El runtime se instancia sin importar FastAPI.
- Ningún servicio del runtime depende de `SessionLocal` global.
- Dos instancias aisladas pasan pruebas de separación de datos.
- Todas las pruebas existentes y CI pasan.
- Hay una prueba de empaquetado Android satisfactoria; hasta entonces, la compatibilidad móvil no se declara validada.
- No se ha habilitado ejecución con dinero real ni envío de órdenes reales.

## Fuera de alcance de este cambio

No crear APK, no contratar VPS, no configurar buckets ni secretos, no fusionar PRs y no activar trading real. Los límites de riesgo que requieren aprobación del usuario siguen pendientes.
