# Plan maestro de construcción — Trading Inteligente Android + servidor

**Estado:** plan de ejecución aprobado como guía técnica; no implica que las fases estén implementadas.
**Arquitectura:** Android-first, núcleo Python portable, servidor FastAPI/PostgreSQL opcional.
**Alcance operativo inicial:** Binance Spot público, PAPER exclusivamente, LONG/BUY USDT.
**Regla de seguridad:** preservar capital, validar datos y auditar decisiones antes de permitir cualquier simulación económica; nunca habilitar dinero real ni órdenes privadas durante estas fases.

## 1. Objetivo del producto

Construir una aplicación Android que pueda ejecutar localmente el análisis y la simulación PAPER sin depender de un VPS. Un servidor separado ofrecerá API, almacenamiento remoto, investigación, administración y sincronización futura. Ambos entornos compartirán contratos y reglas de dominio, pero tendrán adaptadores de persistencia e infraestructura propios.

El teléfono será la autoridad del estado PAPER local. El servidor no podrá sobrescribir silenciosamente cartera, ledger, inventario ni auditoría local.

## 2. Arquitectura objetivo

### Android
- Kotlin: interfaz, ciclo de vida, permisos, notificación persistente, conectividad, batería, controles de inicio/pausa/detención y recuperación.
- Python/Chaquopy: dominio portable, datos de mercado, indicadores, estrategias, backtesting y servicios PAPER.
- SQLite privada: fuente de verdad local, transacciones ACID, migraciones versionadas y almacenamiento de importes decimales canónicos como TEXT.
- WorkManager: mantenimiento y tareas diferibles; no mantener conexiones WebSocket continuas.
- Foreground Service: solo después de verificar permisos y restricciones de la versión Android objetivo. Inicio explícito del usuario, notificación persistente y parada visible.

### Servidor
- FastAPI: API autenticada, administración y operaciones remotas permitidas.
- PostgreSQL: persistencia transaccional del entorno servidor.
- Alembic: migraciones exclusivas del backend.
- Procesos de mercado: ingesta pública de Binance, health checks, reconexión y validación de frescura.
- Docker: despliegue reproducible; VPS opcional. Se conservará un perfil local gratuito para desarrollo y pruebas.
- Seguridad: secretos en variables de entorno/secret manager; nunca en el APK ni en el repositorio.

### Núcleo compartido
- Python sin dependencias de Android, FastAPI ni proveedores de infraestructura.
- Contratos portables y reglas de dominio.
- Interfaces explícitas para reloj, persistencia, mercado y configuración.
- No duplicar reglas económicas en Kotlin.

## 3. Fases, orden y criterios de aceptación

### Fase 0 — Congelar y verificar la base
**Trabajo**
- Confirmar SHA, CI y estado del PR.
- Inventariar código existente y documentación autoritativa.
- Mantener límites PAPER, rama y datos existentes.
- Resolver fallos reproducibles antes de añadir módulos.

**Aceptación**
- CI verde en el SHA exacto.
- Sin cambios destructivos ni fusión automática.
- Matriz de componentes: existente, parcial, pendiente y bloqueado.

### Fase 1 — Contratos y precisión económica
**Trabajo**
- Consolidar contratos Python independientes de plataforma.
- Alinear API y dominio en tipos, límites, escala y validación.
- Decimal desde texto; rechazar float, bool, NaN e infinito en entradas económicas.
- Política de redondeo explícita y vinculada a reglas de mercado versionadas.
- Evitar redondeo silencioso y conversiones de importe a float.

**Aceptación**
- Pruebas de límites, escala, serialización, round-trip y compatibilidad Android.
- Misma semántica entre API, core y persistencia.
- CI verde.

### Fase 2 — Persistencia PAPER local Android
**Trabajo**
- Diseñar SQLite local versionado y transaccional.
- Tablas mínimas: cartera, ledger append-only, reglas de mercado versionadas, políticas de costes/riesgo, cotizaciones referenciadas, órdenes, eventos, reservas y movimientos de reserva, evaluaciones, fills y movimientos de activos.
- TEXT decimal canónico y validación estricta en Python.
- Idempotencia y claves únicas para cada movimiento económico.
- Backup, restauración, integridad y migraciones.
- No reutilizar a ciegas Alembic ni asumir que la persistencia diagnóstica existente ya es una cartera PAPER.

**Aceptación**
- Transacciones atómicas verificadas.
- Pruebas de migración desde cada versión soportada.
- Cierre abrupto y recuperación sin duplicación ni pérdida.
- Conciliación de ledger, reservas e inventario.
- Pruebas ejecutadas en el Android real.

### Fase 3 — Adaptador Android y experiencia de aplicación
**Trabajo**
- Sustituir pantalla diagnóstica por navegación y paneles reales.
- Kotlin coordina el motor Python por una interfaz acotada.
- Panel: estado del motor, conexión, cotizaciones, cartera PAPER, saldo disponible, reservas, órdenes, posiciones, auditoría y alertas.
- Controles explícitos: iniciar, pausar, reanudar después de reconciliar y detener.
- Foreground Service con tipo y permisos adecuados para el target SDK.
- Notificación persistente con estado real; WorkManager para mantenimiento.

**Aceptación**
- La interfaz nunca afirma una operación que el motor no confirmó.
- El motor puede recuperarse desde SQLite después de terminar el proceso.
- Parada de emergencia persistente y efectiva.
- Pruebas de permisos, batería, red, suspensión y reinicio del dispositivo.

### Fase 4 — Datos de mercado
**Trabajo**
- Feed público Binance Spot, inicialmente solo lectura.
- Validar símbolo, base/quote, timestamp, bid/ask/last, spread, frescura, secuencia y procedencia.
- Reconexión con backoff y resuscripción.
- Persistir snapshots necesarios para auditoría; retención sin borrar datos referenciados.
- Bloquear nuevas decisiones ante datos obsoletos, incompletos o contradictorios.
- El servidor y Android usarán adaptadores separados.

**Aceptación**
- Pruebas de desconexión, duplicados, mensajes fuera de orden, desfase horario y datos corruptos.
- No se usa cotización no validada para evaluar órdenes.
- La pérdida de red no deja el motor en estado engañoso.

### Fase 5 — Estrategias, indicadores y backtesting
**Trabajo**
- Indicadores deterministas con convenciones documentadas.
- Estrategias versionadas, parámetros y señales auditables.
- Backtesting con costes, spread y slippage; sin look-ahead ni survivorship bias cuando aplique.
- Separación temporal train/validation/test y walk-forward.
- Registro de dataset, fuente, hash, versión de estrategia y configuración.

**Aceptación**
- Resultados reproducibles con el mismo dataset y parámetros.
- Pruebas contra sesgos y datos faltantes.
- Ninguna estrategia se habilita solo por un resultado favorable aislado.

### Fase 6 — Política de riesgo y contabilidad PAPER
**Trabajo**
- Definir, revisar y aprobar una política de riesgo persistente, versionada y verificable; no convertir automáticamente los límites informativos 1%/10% en límites aprobados.
- Definir equity únicamente cuando efectivo, inventario, valoración, PnL y fees puedan conciliarse.
- BUY consume efectivo/reserva y crea inventario base; SELL consume inventario base y acredita efectivo.
- Fee inicial solo en USDT; rechazar fees en otros activos hasta implementar su contabilidad.
- Reservas y fills con transición atómica; no permitir ejecución si la política no está aprobada.

**Aceptación**
- Pruebas de invariantes económicos y concurrencia.
- Conciliación ledger/activo/reserva/fill sin diferencias.
- Ninguna orden puede crear fill antes de superar todas las puertas de seguridad.

### Fase 7 — Simulador PAPER
**Trabajo**
- Evaluador de órdenes de solo lectura.
- Matching y fill applier deterministas, con idempotencia y transacción atómica.
- Estados de ciclo de vida y eventos append-only.
- Parciales, cancelaciones parciales, expiración y rechazo.
- Reconciliación después de fallos.

**Aceptación**
- No doble fill ni doble posting.
- Reserva remanente correcta en fill parcial/cancelación.
- Posiciones e inventario coinciden con fills contabilizados.
- Sin política aprobada, el evaluador bloquea y no cambia dinero ni inventario.

### Fase 8 — Backend y servidor desplegable
**Trabajo**
- Completar API autenticada, roles mínimos, límites de tasa, health/readiness y auditoría.
- PostgreSQL y migraciones revisadas.
- Docker Compose para desarrollo; despliegue VPS opcional y documentado.
- Copias de seguridad cifradas, restauración probada y monitorización.
- Sincronización Android-servidor autenticada, idempotente, con cursor/versionado y resolución explícita de conflictos.

**Aceptación**
- Tests SQLite/PostgreSQL y migraciones desde base limpia y versiones previas.
- Restauración de backup demostrada.
- La caída del servidor no impide consultar ni mantener el estado local PAPER.
- El servidor nunca modifica ledger local sin un protocolo explícito y auditable.

### Fase 9 — Validación operativa y publicación
**Trabajo**
- CI para Python, backend, Android build, análisis estático, dependencias y migraciones.
- Pruebas en dispositivo durante periodos prolongados, incluyendo red irregular, batería baja, cierre forzado y reboot.
- Pruebas de carga y latencia del servidor.
- Guía de instalación, operación, diagnóstico y recuperación.
- APK firmado de forma segura; credenciales de firma fuera del repositorio.

**Aceptación**
- Todos los criterios de aceptación anteriores demostrados.
- No se declara 24/7 en Android.
- No se habilita trading real como parte de este plan.

## 4. Modelo de despliegue recomendado

1. **Desarrollo gratuito:** GitHub Actions, SQLite local y Docker Compose en entorno de desarrollo cuando haya un equipo disponible.
2. **Uso Android autónomo:** el teléfono ejecuta core y PAPER local; requiere Internet solo para fuentes públicas de mercado.
3. **Servidor opcional:** empezar con despliegue de bajo coste o gratuito que no requiera introducir tarjeta; verificar límites, suspensión, almacenamiento y disponibilidad antes de depender de él.
4. **VPS futuro:** solo cuando exista presupuesto y necesidad real de disponibilidad continua. El servidor será complementario, no requisito del motor Android.

No se prometerá hosting gratuito permanente: los planes gratuitos pueden suspender servicios, limitar horas, almacenamiento o conexiones.

## 5. Seguridad no negociable

- No guardar claves privadas de exchange en el APK, GitHub ni logs.
- No solicitar permisos de trading/withdrawal de Binance.
- No enviar órdenes reales ni habilitar LIVE.
- PAPER detenido por defecto y arranque explícito.
- Política de riesgo no aprobada = ejecución PAPER bloqueada.
- Datos inválidos/obsoletos = nuevas entradas bloqueadas.
- Estado no conciliado = PAUSED/BLOCKED.
- Todas las decisiones económicas deben poder reconstruirse y auditarse.

## 6. Forma de trabajo en el repositorio

- Continuar en la rama `feature/platform-neutral-domain-contracts` y mantener el PR #3 sin fusionar hasta revisión explícita.
- Cada entrega debe ser pequeña, con código, pruebas y documentación coherentes.
- No hacer commits de código que no puedan justificarse por un requisito o defecto.
- Ejecutar y consultar CI sobre el SHA exacto después de cada entrega.
- Un CI verde no sustituye pruebas en Android real.
- No instalar ni modificar el APK durante cambios exclusivos del backend.
- Mantener actualizados `docs/ESTADO_IMPLEMENTACION.md` y `docs/ESTADO_Y_CONTINUIDAD.md`.

## 7. Primera entrega a ejecutar

La primera implementación funcional será la **Fase 1 y el diseño físico de Fase 2**: cerrar el contrato decimal y crear el almacén local Android con migraciones y pruebas. No se conectará aún el feed a un ciclo de trading ni se implementará matching/fills hasta que la persistencia, política de riesgo y contabilidad estén aprobadas y probadas.
