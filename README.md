# Trading Inteligente

Trading Inteligente es un proyecto de trading algorítmico en desarrollo. Su alcance actual es PAPER: datos públicos, simulación y auditoría; no opera con dinero real ni envía órdenes a exchanges.

## Estado actual verificado

- Rama de trabajo: feature/platform-neutral-domain-contracts.
- PR #3: abierto, en borrador y sin fusionar. La rama base se mantiene sin cambios.
- Arquitectura elegida: Android será la plataforma operativa local prevista; Kotlin supervisará el ciclo de vida y Python/Chaquopy contendrá la lógica portable.
- Backend FastAPI/PostgreSQL: se conserva para desarrollo, pruebas, investigación y una posible sincronización remota futura. No es requisito para ejecutar PAPER local cuando esa capacidad esté terminada.
- La aplicación Android actual sigue siendo un prototipo diagnóstico. La compilación de APK no demuestra que exista un motor operativo en segundo plano.

Consulta el [informe de auditoría integral](docs/AUDITORIA_INTEGRAL_REPOSITORIO_2026-12-11.md) y el [registro de continuidad](docs/ESTADO_Y_CONTINUIDAD.md) para el estado técnico y los defectos pendientes.

## Componentes del repositorio

### Android
- Aplicación Kotlin con integración Python mediante Chaquopy.
- Base SQLite local y utilidades de persistencia PAPER.
- Pruebas de compatibilidad y compilación de APK de depuración para ARM64 y ARMv7.

### Motor Python
- Contratos de dominio portables.
- Validación de datos OHLCV, backtesting y evaluación walk-forward.
- Manifiestos de datasets firmados, almacén de claves públicas y protección anti-replay.
- Fundaciones de persistencia SQLite para Android.

### Backend
- API FastAPI, SQLAlchemy y migraciones Alembic.
- Libro de efectivo virtual, depósitos, retiros y reservas PAPER.
- Ingesta de datos públicos de mercado y validación de reglas Spot.
- Evaluación de órdenes de solo lectura y conciliación contable.
- Pruebas SQLite/PostgreSQL, Docker y validación de backups.

## Qué está implementado y qué no

Hay servicios, modelos y pruebas para carteras, reglas de mercado, políticas de costes, intenciones de órdenes, reservas, fills persistibles, ledger de activos y conciliación. Eso no significa que exista todavía un ciclo completo de ejecución PAPER.

Siguen bloqueados o pendientes:
- Política de riesgo versionada y aprobada.
- Matching y fill applier transaccional.
- Consumo parcial de reservas y liquidación integrada de fills.
- Actualización de inventario derivada exclusivamente de fills contabilizados.
- Validación completa de la secuencia de eventos y de los snapshots de reglas/políticas dentro del conciliador.
- Integración del runtime local Android, servicio en primer plano, controles persistentes y recuperación tras cierre/reinicio.
- Pruebas prolongadas en el teléfono y reconciliación entre sesiones.

El servicio PaperOrderEvaluationService es de solo lectura y mantiene la autorización de ejecución desactivada. La presencia de modelos de fills o movimientos no habilita su escritura.

## Límites de seguridad

- Solo PAPER; no claves privadas de exchange ni órdenes reales.
- LONG Spot USDT es el alcance inicial de ejecución simulada.
- SHORT puede ser informativo, pero debe rechazarse para ejecución.
- La política de riesgo continúa sin aprobarse. Los porcentajes provisionales son informativos, no límites operativos autorizados.
- No se debe implementar matching, fill applier ni reanudación automática hasta cerrar los contratos de riesgo, reservas, ledger, inventario y recuperación.
- No se requiere contratar un VPS para la futura operación PAPER local. El backend remoto será complementario.

## Validación

GitHub Actions comprueba código Python, migraciones SQLite/PostgreSQL, Docker y el bundle de backup. El flujo Android compila un APK de depuración. Estas pruebas no equivalen a una prueba física del motor en un dispositivo ni garantizan ejecución 24/7.

## Principios de desarrollo

1. Preservar capital, validar datos y auditar decisiones antes de operar.
2. Corregir defectos con pruebas de regresión; no relajar constraints para hacer pasar CI.
3. Mantener una única fuente de verdad para cada estado y cada movimiento económico.
4. No duplicar lógica de dominio entre Kotlin y Python.
5. No declarar una función terminada hasta integrarla y probarla en el entorno que realmente la ejecutará.
