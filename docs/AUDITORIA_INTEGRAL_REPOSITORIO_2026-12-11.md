# Auditoría integral del repositorio — Trading Inteligente

**Fecha de corte:** 11 de diciembre de 2026  
**Repositorio:** marketingfria/Trading-Inteligente  
**Rama revisada:** feature/platform-neutral-domain-contracts  
**HEAD de esta revisión:** df338d1fed43b1e9a2b119f5d61dc2b9ac99454a  
**PR:** #3, abierto, en borrador y sin fusionar. La rama base sigue siendo feature/shared-python-persistence-runtime.

## 1. Alcance y método

Se inventarió el árbol del repositorio, que contenía 226 archivos en el snapshot revisado. La revisión técnica se concentró en las rutas que pueden comprometer integridad contable, autorización, datos de mercado, persistencia, recuperación, backtesting y compilación Android: modelos y migraciones, servicios PAPER, contratos del motor, almacenes SQLite, API, pruebas y workflows.

Este informe distingue:
- **Defecto confirmado:** comportamiento incorrecto demostrado por código o prueba.
- **Corrección aplicada:** cambio comprometido y con CI indicada.
- **Brecha pendiente:** comportamiento todavía no implementado o cuya semántica debe cerrarse antes de escribir código.
- **Decisión de arquitectura:** condición deliberada del proyecto, no un fallo.

No es una certificación formal de cada línea ni una prueba de operación continua en un teléfono. Los resultados de CI se identifican por ejecución y commit para evitar confundir una prueba automatizada con una validación física.

## 2. Conclusión ejecutiva

El repositorio tiene bases reales de backend, persistencia, datos de mercado y backtesting. Sin embargo, todavía no constituye un bot PAPER autónomo operativo en Android. Existen servicios y modelos para órdenes, reservas, fills y ledger, pero no existe el escritor transaccional que conecte todas esas piezas en una ejecución completa.

La principal decisión correcta es mantener la ejecución bloqueada. La evaluación de órdenes continúa siendo de solo lectura y la política de riesgo no está aprobada. No debe habilitarse matching, fill applier, consumo parcial ni órdenes reales.

Durante esta auditoría se corrigieron defectos de conciliación, tipado de respuestas, límites decimales, validación de acciones, timestamps y etiquetado de métricas de riesgo. También se corrigieron fixtures que representaban estados imposibles. Se añadieron pruebas de regresión para impedir que vuelvan a aparecer.

## 3. Mapa funcional del repositorio

### 3.1 Backend

Componentes principales:
- FastAPI y autenticación por token de operador.
- SQLAlchemy y Alembic con validación en SQLite y PostgreSQL.
- Cartera virtual y ledger de efectivo.
- Reservas de efectivo con movimientos append-only, proyección y referencias a órdenes.
- Políticas de costes versionadas y reglas de mercado Spot versionadas.
- Evaluación de órdenes PAPER, sin autorización de ejecución.
- Persistencia de eventos y fills, sin fill applier productivo.
- Conciliador PAPER de solo lectura.
- Ingesta de ticker público y salud del feed.
- Ingesta histórica OHLCV, evidencia y validación de datasets.
- Almacenamiento y validación de backups.

### 3.2 Motor Python

Componentes revisados:
- Contratos de dominio portables.
- Runtime y estados del motor.
- Validación OHLCV y backtesting con costes.
- Walk-forward y separación temporal de entrenamiento/validación.
- Manifiestos firmados Ed25519.
- Almacén de claves públicas y revocación.
- Registro anti-replay persistente.

El motor contiene lógica útil y portable, pero el runtime todavía no representa un ciclo de trading integrado y persistente.

### 3.3 Android

Componentes revisados:
- Aplicación Kotlin.
- Integración Chaquopy/Python 3.11.
- SQLite local, migraciones y almacenamiento PAPER local.
- Prueba diagnóstica y workflow de compilación.

El APK actual es un prototipo de diagnóstico/compatibilidad. No hay todavía Foreground Service integrado al runtime PAPER, ciclo continuo autorizado, restauración completa de órdenes/reservas/fills ni validación prolongada en dispositivo.

### 3.4 Documentación y CI

Se encontraron documentos de producto y arquitectura que describen objetivos futuros, además de snapshots históricos. El README raíz estaba desactualizado: señalaba la rama y el PR #1 y presentaba el backend/motor como ejecución principal en servidor. Se actualizó para reflejar la decisión Android-first y el estado real del prototipo.

## 4. Defectos confirmados y correcciones

| Área | Defecto confirmado | Corrección aplicada |
|---|---|---|
| Conciliación de órdenes | El conciliador no comparaba la cantidad acumulada de fills con la cantidad solicitada ni con el lifecycle. | Integra validate_paper_fill_progress y emite ORDER_FILL_PROGRESS_MISMATCH. |
| Secuencia de fills | No se detectaban huecos en fill_sequence. | Exige secuencia continua desde 1 y emite FILL_SEQUENCE_GAP. |
| Eventos de ejecución | No se comprobaba que event_type y to_status fueran coherentes ni que el último evento de fill coincidiera con PARTIALLY_FILLED/FILLED del lifecycle. | Añadidas comprobaciones FILL_EXECUTION_EVENT_MISMATCH y ORDER_FINAL_EVENT_LIFECYCLE_MISMATCH. |
| Fixture de fill | Una prueba declaraba PARTIALLY_FILLED aunque la cantidad del fill completaba exactamente la orden. | Fixture corregido a FILLED; el validador no se relajó. |
| Métricas de riesgo | El servicio llamaba equity_used al saldo de efectivo del ledger. | Renombrado a ledger_cash_used y se añaden valuation_basis=LEDGER_CASH_ONLY y exposure_basis=RECORDED_POSITION_NOTIONAL. |
| Llamada al cálculo de riesgo | PaperPositionService conservaba el nombre antiguo del parámetro equity. | Actualizado a ledger_cash; auditoría de posición registra la base de valoración explícita. |
| Regla de mercado | El validador de reglas no rechazaba por sí mismo trade_action SELL, aunque el estimador superior lo rechazaba. | El validador exige BUY para el alcance Spot LONG inicial. |
| Timestamps de reglas | Los servicios de aprobación aceptaban datetimes sin zona y los interpretaban silenciosamente como UTC. | Los servicios de reglas de mercado y políticas de costes exigen timestamps con zona explícita. |
| Precisión de mercado | Cotizaciones y filtros podían superar la precisión Numeric(24,8) y depender del redondeo/rechazo distinto de cada base de datos. | Validación de escala, dígitos totales y máximo de 16 dígitos enteros. |
| Precisión de costes | Las tasas podían exceder los 10 decimales de Numeric(12,10). | Rechazo explícito de escalas superiores a 10 decimales. |
| Ledger PAPER | PortfolioService trataba PAPER_BUY_SETTLEMENT como tipo inválido. | Acepta solo el settlement BUY negativo en USDT, con order_id y fill_id. |
| Respuesta de cartera | El Literal de LedgerEntry no incluía PAPER_BUY_SETTLEMENT. | El esquema de respuesta ahora admite el asiento de liquidación BUY. |
| Anti-replay | El almacén comprobaba que el hash tuviera 64 caracteres, pero no que fueran caracteres SHA-256 hexadecimales. | Valida 64 caracteres hexadecimales en minúsculas. |
| Android diagnóstico | Dos cadenas mostraban los caracteres literales \n en lugar de saltos de línea. | Corregidos los escapes Kotlin. |

### 4.1 Evidencia CI de correcciones

- **48695682032 — SUCCESS:** conciliación de cantidad/estado, secuencias y fixture FILLED.
- **48696191883 — SUCCESS:** base de riesgo ledger_cash y llamada desde PaperPositionService.
- **48696297601 — SUCCESS:** límites de precisión para cotizaciones y reglas.
- **48696382946 — SUCCESS:** precisión de políticas de costes.
- **48696433447 — SUCCESS:** timestamps explícitos en aprobación de políticas de costes.
- **48696690194 — SUCCESS:** ledger y respuesta API admiten PAPER_BUY_SETTLEMENT; depósito posterior probado.
- **48695949729 — SUCCESS:** compilación APK diagnóstico ARM64/ARMv7.
- **48696936697:** validación de evento fill/lifecycle en curso en el momento de este corte.
- **48697087511 y 48697087509:** validación Python y compilación Android del cambio anti-replay en curso en el momento de este corte.

Hubo ejecuciones intermedias fallidas durante el proceso de corrección. Se documentan como fallos de integración detectados por CI, no se ocultan ni se presentan como éxitos. Las correcciones posteriores se sometieron a nuevas ejecuciones.

## 5. Brechas técnicas que siguen abiertas

### 5.1 Conciliador PAPER

Aunque ahora verifica cantidades, secuencias y parte de la coherencia de eventos, aún debe cerrar:
1. Coherencia completa de la cadena from_status/to_status y la semántica de si un evento puede agrupar varios fills o si cada fill requiere su propio evento.
2. Validación de snapshots de políticas de costes y reglas de mercado asociados a cada reserva.
3. Verificación de notional, fee allowance y slippage allowance contra la versión exacta de la política aprobada.
4. Verificación de min_price, max_price y demás filtros congelados en la reserva.
5. Verificación completa de evidencia PERCENT_PRICE y su referencia a la regla/version exacta.

No conviene inventar cardinalidad de eventos ni reglas históricas. Primero debe quedar documentado el contrato y luego añadirse prueba de regresión.

### 5.2 Ledger, reservas e inventario

- No existe fill applier transaccional que actualice evento, fill, consumo de reserva, ledger de efectivo, movimiento de activo base, lifecycle y proyecciones en una sola transacción.
- No hay escritor de consumo parcial de reservas.
- No hay writer de inventario derivado exclusivamente de fills contabilizados.
- La conciliación antigua de PortfolioService valida efectivo y reservas; no equivale a la conciliación económica completa PaperReconciliationService.
- PaperReconciliationService todavía no está expuesto como endpoint HTTP.
- La ordenación histórica del ledger usa created_at e id; no hay secuencia económica monotónica explícita. Si dos movimientos comparten timestamp, el ID no representa necesariamente su orden real. Antes de depender de una cronología estricta, debe definirse una secuencia transaccional o una política conservadora para timestamps empatados.

### 5.3 Riesgo

- No existe RiskPolicyModel ni una tabla de políticas de riesgo aprobadas/versionadas.
- Los porcentajes provisionales siguen siendo informativos.
- ledger_cash no es equity total.
- El notional de PaperPositionModel no equivale a inventario respaldado por fills.
- Las reservas activas deben tratarse como exposición pendiente, no sumarse como patrimonio.
- No se debe habilitar ejecución hasta definir equity, exposición, fees, inventario, frescura y conciliación.

### 5.4 Android

- No hay Foreground Service integrado al runtime PAPER.
- No hay ciclo continuo de análisis/ejecución simulada conectado a persistencia local.
- No se han completado órdenes, reservas parciales, fills, inventario y conciliación en SQLite Android.
- No se ha demostrado recuperación completa después de cierre forzado, reboot, pérdida de red o ahorro de batería.
- La compilación del APK no equivale a prueba física ni garantiza ejecución 24/7.

### 5.5 Datos, seguridad y operación

- El feed Binance es público y de solo lectura; no hay claves privadas ni órdenes reales.
- La sincronización Android/backend aún necesita contrato de autenticación, idempotencia, reconciliación y resolución de conflictos.
- El backend no está desplegado en un VPS contratado; no es necesario para PAPER local cuando el runtime Android esté terminado.
- El workflow valida bundles de backup, pero eso no demuestra que exista una política de backup/restauración operativa programada en el dispositivo.

## 6. Priorización recomendada

1. **P0 — Cerrar conciliación:** completar snapshots de reserva, políticas, reglas, evidencia PERCENT_PRICE y semántica de eventos.
2. **P0 — Cerrar contratos contables:** liquidación BUY, fees, consumo parcial, remanente y rollback atómico. Mantener fill applier deshabilitado hasta que todo esté probado.
3. **P1 — Política de riesgo:** definir equity y exposición sin confundir efectivo, posiciones independientes e inventario de fills; versionar y exigir aprobación humana.
4. **P1 — Persistencia Android:** diseñar el store completo local y probar recuperación, idempotencia y migraciones.
5. **P1 — Runtime Android:** integrar servicio en primer plano con controles persistentes, restricciones modernas de Android y recuperación fail-closed.
6. **P2 — API/sincronización:** exponer conciliación solo cuando su contrato esté cerrado; sincronización remota secundaria.
7. **P2 — Seguridad y operación:** política de backup/restauración, protección de datos locales, observabilidad y pruebas prolongadas.

## 7. Criterios para permitir una futura fase PAPER integrada

No avanzar hasta que:
- El conciliador no detecte discrepancias en efectivo, fills, eventos, reservas ni inventario.
- El fill applier sea atómico e idempotente en SQLite y PostgreSQL.
- Los fallos inyectados reviertan todas las escrituras relacionadas.
- La política de riesgo esté versionada y aprobada explícitamente.
- Las reservas parciales y liberaciones terminales estén demostradas.
- Android pueda restaurar el estado desde SQLite sin duplicar operaciones.
- El servicio muestre estado real y permita pausa/parada persistentes.
- Existan pruebas prolongadas en dispositivo real y recuperación tras reinicio.

## 8. Decisión final

La dirección técnica se mantiene: Android como plataforma operativa local futura, Python como núcleo portable, SQLite como persistencia local y backend PostgreSQL como soporte opcional. Se mantiene PAPER-only. No se fusiona el PR #3, no se cambia su base y no se habilita ejecución.

La siguiente prioridad no es añadir estrategias ni operar: es terminar la integridad del conciliador y de los contratos de reservas/fills/riesgo.

## 9. Addendum posterior al corte

La ejecución 48697087511 falló con 851 pruebas correctas y una prueba fallida. La causa no fue el algoritmo de estado, sino el orden de las validaciones: el conciliador clasificaba un fill sin identidad congelada como LEGACY y continuaba antes de comprobar su evento. Se movió la comprobación del evento antes de esa clasificación. El fill sigue excluido del inventario calculable, pero ya no queda exento de validación de evento.

El cambio está en da208847c27d82f9a7e6865412edaf22bea46f74. La nueva ejecución 48697309109 estaba en curso; no se declara éxito hasta que finalice.
