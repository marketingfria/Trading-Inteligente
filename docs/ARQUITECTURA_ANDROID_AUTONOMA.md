# Arquitectura objetivo: Android autónomo y VPS reutilizable

**Estado:** diseño objetivo parcialmente materializado; existe un prototipo Android Kotlin + Chaquopy, pero el Foreground Service y la integración del runtime PAPER siguen sin implementarse.  
**Base de diseño:** rama `feature/paper-execution-orchestration`, commit `e525305f358071cd15ff1188710f2b40a0283795`.  
**Modo de operación:** PAPER exclusivamente.

## 1. Objetivo

Permitir que Trading Inteligente funcione en un teléfono Android sin depender de un servidor externo para ejecutar su lógica local, y que posteriormente pueda trasladarse a un VPS sin reescribir las reglas de negocio.

La aplicación Android será el proceso anfitrión del núcleo local. La conexión a Internet se utilizará para obtener datos públicos de mercado y sincronizar información cuando se diseñe y autorice ese mecanismo; no será necesaria para consultar datos y estado ya guardados localmente.

## 2. Arquitectura por capas

### Núcleo Python compartido

Contendrá reglas de negocio, validación de datos, cálculos, gestión de riesgo, cartera virtual, persistencia mediante interfaces y orquestación PAPER. No importará FastAPI, Uvicorn, Android ni SDKs de infraestructura.

Los servicios deberán recibir explícitamente sus dependencias (fábrica de sesiones, reloj, proveedor de mercado y configuración). Se evitarán conexiones globales creadas al importar módulos.

### Adaptadores de infraestructura

- **Persistencia local:** SQLite en Android.
- **Persistencia de servidor:** PostgreSQL en VPS.
- **Mercado:** adaptador Binance Spot público, solo lectura, separado del núcleo.
- **API:** adaptador FastAPI, exclusivo del despliegue de servidor.
- **Reloj y conectividad:** interfaces inyectables para pruebas y ejecución local.

El núcleo no debe saber si está ejecutándose dentro de Android o en un VPS.

### Aplicación Android

- Interfaz nativa Kotlin.
- Servicio Android en primer plano (Foreground Service) para tareas continuas autorizadas.
- Notificación persistente con estado real: trabajando, pausado, desconectado, detenido o con error.
- Comunicación Kotlin ↔ Python mediante una integración compatible con Android, evaluando Chaquopy y sus restricciones de versión/ABI.
- Almacenamiento privado de la aplicación; no guardar datos operativos en almacenamiento público.

La interfaz no ejecutará directamente ciclos de trading ni será responsable de mantenerlos vivos.

## 3. Ciclo de ejecución en Android

1. El usuario inicia explícitamente el servicio PAPER.
2. Android comprueba permisos, disponibilidad de red y estado de la base local.
3. El servicio carga configuración y estado persistidos.
4. El adaptador de mercado intenta conectar a la fuente pública configurada.
5. El núcleo valida frescura e integridad de los datos.
6. Si faltan datos, están obsoletos o hay una inconsistencia, bloquea nuevas entradas.
7. Se ejecutan únicamente las tareas PAPER que estén implementadas y autorizadas.
8. El estado, eventos y resultados se guardan localmente.
9. La notificación refleja el estado real del servicio.
10. Al detenerse, el servicio cierra conexiones y deja el estado persistido en forma recuperable.

No se debe asumir que Android mantendrá el proceso activo permanentemente. El sistema operativo, el fabricante, el ahorro de batería, la memoria disponible y las restricciones de segundo plano pueden detenerlo. La aplicación debe recuperarse de forma segura y nunca duplicar operaciones al reiniciar.

## 4. Dependencias y empaquetado

El paquete actual `backend/pyproject.toml` mezcla dependencias de API, servidor y base de datos. No se debe instalar completo dentro del APK.

Separación objetivo:

- **core:** SQLAlchemy (si la compatibilidad Android se confirma), lógica de negocio y utilidades Python puras.
- **android:** SQLite y dependencias verificadas para Android/Chaquopy.
- **server:** FastAPI, Uvicorn y PostgreSQL/psycopg.
- **dev/test:** pytest, httpx y herramientas de validación.
- **market-data:** cliente WebSocket compatible con la versión y ABI Android elegidas.

No incluir en el paquete Android `uvicorn[standard]`, `psycopg[binary]` ni dependencias nativas que no hayan sido verificadas para Android. La selección final depende de una prueba mínima de compilación e importación en el dispositivo objetivo.

## 5. Requisitos de seguridad y recuperación

- PAPER-only; sin credenciales privadas de Binance ni envío de órdenes.
- El modo de ejecución debe permanecer desactivado por defecto hasta que el usuario lo inicie.
- La parada de emergencia y la pausa deben persistir y bloquear nuevas entradas tras reinicios.
- Idempotencia para cualquier tarea que pueda reintentarse.
- Transacciones atómicas para ledger, reservas, eventos y fills.
- No duplicar eventos al reconectar ni al restaurar el proceso.
- Si la base local está dañada, no iniciar nuevas entradas; informar y preservar evidencia.
- No sincronizar secretos ni bases de datos sin un diseño explícito de cifrado, autenticación y resolución de conflictos.
- Las notificaciones deben distinguir conectividad de mercado, actividad del proceso y permiso para operar en PAPER.

## 6. Limitaciones del teléfono

El dispositivo de destino es un Infinix X6525B con Android 13, Helio G36 y 4 GB de RAM. El diseño debe limitar símbolos suscritos, frecuencia de tareas, concurrencia, tamaño de cachés y escrituras repetitivas. La interfaz debe poder cerrarse mientras el servicio sigue activo, pero el usuario debe ser informado de que Android puede terminar el servicio.

No se promete ejecución 24/7 en un teléfono ni se recomienda operar dinero real desde esta arquitectura.

## 7. Ruta de implementación

1. **Modularización Python:** extraer configuración, sesiones y servicios del arranque FastAPI; eliminar dependencias globales cuando dificulten la inyección.
2. **Pruebas del núcleo:** ejecutar la misma suite de reglas con SQLite y fábricas de sesiones independientes.
3. **Separación de extras:** definir dependencias instalables por grupos sin arrastrar servidor ni PostgreSQL a Android.
4. **Prueba de compatibilidad Android:** crear un prototipo mínimo Kotlin + integración Python, comprobar imports, SQLite, ciclo de vida y consumo de memoria en el teléfono.
5. **Servicio en primer plano:** implementar notificación, acciones de iniciar/pausar/detener y recuperación segura.
6. **Integración PAPER:** conectar solo los servicios que hayan superado pruebas; mantener matching y ejecución bloqueados hasta completar sus controles.
7. **Adaptador VPS:** conservar el núcleo y añadir FastAPI/Uvicorn con PostgreSQL como otro anfitrión de ejecución.

Cada etapa tendrá commits y CI independientes. No se modifica `main`, no se fusiona PR #1 y no se despliega ni contrata infraestructura como parte de este diseño.

## 8. Criterios para considerar Android preparado

- El APK instala y arranca en el dispositivo objetivo.
- La lógica central se ejecuta sin FastAPI ni Uvicorn.
- SQLite conserva cartera, ledger y auditoría tras cerrar y reiniciar la aplicación.
- El servicio muestra estados correctos y respeta las acciones de pausa/parada.
- Una desconexión o reinicio no crea eventos duplicados ni reanuda entradas sin autorización.
- Las pruebas de memoria, batería y estabilidad se realizan en el teléfono real.
- La suite PAPER sigue pasando en CI.

**Estado actual actualizado (2026-12-09):** ya existe un módulo Android mínimo Kotlin + Chaquopy, con APK de diagnóstico y pruebas locales de compatibilidad Python/SQLite/contratos. No existe todavía Foreground Service, ciclo PAPER autónomo ni integración de los servicios de cartera/riesgo/órdenes con Android. La APK de CI no se considera validada en el teléfono hasta completar la instalación y la prueba real en dispositivo. Este prototipo no cambia el alcance PAPER-only.
