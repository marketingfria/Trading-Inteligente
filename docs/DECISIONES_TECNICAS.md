# Registro de decisiones técnicas — Trading Inteligente

**Fecha:** 4 de diciembre de 2026  
**Repositorio:** `marketingfria/Trading-Inteligente`  
**Estado:** decisiones documentales consolidadas para guiar la primera versión.

Este registro mantiene una fuente única para las decisiones que afectan a más de un documento. No sustituye al informe maestro, al catálogo funcional ni al informe de estructura.

## 1. Decisiones aprobadas

| ID | Decisión | Estado |
|---|---|---|
| D-001 | Trading Inteligente es un proyecto independiente de Dinero Inteligente. | Aprobada |
| D-002 | La primera plataforma será Android. | Aprobada |
| D-003 | Android será la plataforma operativa principal: el ciclo de análisis y PAPER se ejecutará localmente en el dispositivo, sin depender de un servidor permanente. | Aprobada |
| D-004 | El motor de dominio y análisis se desarrollará en Python integrado en Android mediante Chaquopy; Kotlin controlará el ciclo de vida, los servicios del sistema y la interfaz. FastAPI queda como backend opcional de desarrollo, investigación o sincronización futura, no como dependencia del ciclo local. | Aprobada como diseño objetivo |
| D-005 | La persistencia local transaccional del dispositivo será la fuente de verdad del modo Android/PAPER. SQLite es la opción inicial a validar; PostgreSQL queda para servicios remotos opcionales, investigación o sincronización futura, sin autoridad sobre el estado local mientras no exista un protocolo de sincronización aprobado. | Aprobada como diseño objetivo |
| D-006 | El mercado inicial propuesto será criptomonedas y la fuente inicial será Binance, comenzando con datos públicos de solo lectura. | Aprobada para el alcance inicial |
| D-007 | La primera operativa será exclusivamente paper trading con saldo virtual. | Obligatoria |
| D-008 | Las operaciones reales, retiros y custodia de fondos quedan fuera del alcance inicial. | Obligatoria |
| D-009 | La gestión de riesgo será centralizada, independiente y no podrá ser anulada por una estrategia. | Obligatoria |
| D-010 | El bot puede decidir no operar; preservar capital prima sobre la frecuencia. | Obligatoria |
| D-011 | El aprendizaje automático no podrá modificar automáticamente una estrategia activa. | Obligatoria |
| D-012 | Ninguna estrategia se considerará rentable sin validación reproducible fuera de muestra y costes incluidos. | Obligatoria |
| D-013 | Una función no se marcará como terminada hasta estar implementada, integrada y probada. | Obligatoria |

## 2. Orden único de desarrollo

1. Fundamentos del repositorio, contratos, backend mínimo y aplicación Android base.
2. Datos reales de mercado en solo lectura, normalización y validación de calidad.
3. Indicadores, clasificación del régimen y señales explicables.
4. Gestor de riesgo, cartera virtual y simulador de ejecución.
5. Backtesting reproducible, con comisiones, spread y deslizamiento.
6. Paper trading prolongado, auditoría, monitorización y recuperación.
7. Evaluación independiente de una cuenta demo, solo tras superar criterios de aceptación.
8. Posible evaluación de operativa real en una fase futura, con autorización explícita y revisión de seguridad independiente. Nunca se activa automáticamente.

## 3. Semántica oficial de los controles

- **Pausar:** impide nuevas entradas; mantiene la supervisión y gestión protectora de las posiciones abiertas.
- **Detener:** detiene el ciclo operativo conforme a una política explícita. No significa cerrar automáticamente las posiciones.
- **Parada de emergencia:** bloquea nuevas entradas, cancela órdenes simuladas pendientes, conserva visibles las posiciones y registra motivo, hora y origen. Reanudar requiere acción explícita.
- La interfaz solo puede confirmar una ejecución, cancelación o cierre cuando el motor lo haya confirmado.

## 4. Jerarquía documental

1. `INFORME_MAESTRO_TRADING_INTELIGENTE.md`: autoridad técnica y de arquitectura.
2. `CARACTERISTICAS_Y_EJEMPLOS.md`: autoridad funcional y experiencia de usuario.
3. `INFORME_ESTRUCTURA_PROYECTO.md`: inventario real del repositorio y estructura técnica propuesta.
4. `DECISIONES_TECNICAS.md`: decisiones transversales y registro de cambios.

Si aparece una contradicción, se debe resolver aquí y actualizar todos los documentos afectados en el mismo cambio.

## 5. Estado de implementación

La documentación define lo que se quiere construir. No demuestra que la aplicación Android, el backend, el motor Python, la integración con Binance o las estrategias estén implementados. El estado de cada módulo debe verificarse en el código y mediante pruebas antes de declararlo funcional.

## 6. Procedimiento para cambiar una decisión

1. Describir la decisión actual y el motivo del cambio.
2. Evaluar impacto en seguridad, arquitectura, experiencia y datos.
3. Aprobar explícitamente el cambio.
4. Actualizar este registro y todos los documentos afectados en un mismo conjunto de commits.
5. Añadir pruebas o criterios de aceptación cuando el cambio afecte al comportamiento del sistema.


### 6.1 Cambio aprobado: arquitectura Android-first (2026-12-10)

**Decisión:** el motor principal funcionará dentro del dispositivo Android. No se exigirá VPS, servidor cloud ni backend remoto para iniciar, analizar o mantener el modo PAPER local.

**Responsabilidades por capa**
- **Kotlin/Android:** interfaz, permisos, notificaciones, controles de inicio/pausa/detención, supervisión del proceso, conectividad, batería, recuperación y coordinación del ciclo.
- **Python/Chaquopy:** lógica de dominio portable, análisis de mercado, indicadores, estrategias, evaluación de riesgo y simulación PAPER. Python no debe controlar directamente componentes Android ni asumir que el proceso permanecerá vivo.
- **Persistencia local:** base transaccional en el dispositivo para cartera virtual, órdenes, cotizaciones necesarias, fills PAPER, ledger, configuración y auditoría. SQLite es la opción inicial; su esquema, migraciones, cifrado/backup y pruebas de recuperación deben diseñarse para Android, sin reutilizar a ciegas las migraciones SQLAlchemy/Alembic del backend.
- **FastAPI/PostgreSQL:** se conservan para desarrollo, pruebas de integración, investigación y posibles servicios remotos futuros. No son requisito de ejecución ni fuente de verdad del estado PAPER local.

**Ejecución en segundo plano y límites Android**
- El ciclo continuo solo podrá iniciarse por acción explícita del usuario y deberá mostrar una notificación persistente y controles claros mientras esté activo.
- Antes de implementar un servicio continuo, se debe verificar el tipo de Foreground Service y permisos aplicables a las versiones Android objetivo y a las políticas de distribución. No declarar dataSync como solución permanente por defecto ni asumir que un Foreground Service garantiza ejecución ininterrumpida.
- La app debe detectar pérdida de red, suspensión, proceso terminado, reinicio del dispositivo, batería baja y restricciones del fabricante. Al recuperar el proceso debe reconstruir el estado desde persistencia y reconciliarlo antes de reanudar; nunca continuar desde memoria volátil ni duplicar eventos.
- Si el dispositivo no puede garantizar condiciones seguras, el sistema debe pasar a PAUSED/STOPPED, registrar la causa y no generar decisiones ejecutables. WorkManager sirve para tareas diferibles de mantenimiento/recuperación, no para mantener un WebSocket de mercado continuo.
- La app debe mostrar claramente si el motor está activo, pausado, desconectado o recuperándose. El modo local no promete operación 24/7 ni disponibilidad comparable a un servidor dedicado.

**Consecuencias y límites aprobados**
- Ventajas: no hay coste obligatorio de hosting; control local de datos; funcionamiento PAPER sin conectividad a un backend propio; menor dependencia de infraestructura externa.
- Costes: autonomía limitada por batería, calor, conectividad y políticas de Android; dependencia del dispositivo encendido y de la app; mayor responsabilidad de Kotlin en supervisión, persistencia y recuperación; pruebas reales necesarias en el teléfono.
- El prototipo Android actual es diagnóstico y no equivale a un motor local operativo. No se afirma que exista ya un Foreground Service, persistencia local de trading ni ciclo PAPER integrado.
- La separación de contratos portables Python se conserva. No se trasladará todo FastAPI/SQLAlchemy a Android ni se duplicará la lógica de negocio en Kotlin.
- Cualquier sincronización remota futura será secundaria, autenticada, idempotente y reconciliable; nunca podrá sobrescribir silenciosamente el ledger o el estado local.

**Criterios previos a declarar operativo el motor Android:** persistencia local transaccional; reinicio y recuperación probados; idempotencia tras muerte del proceso; gestión de sesiones del feed; control explícito de batería/red; notificación y controles del servicio; pruebas prolongadas en el dispositivo; conciliación de cartera y auditoría.

## 7. Parámetros iniciales de la cartera y del cálculo de riesgo

- La cartera de demostración se crea por defecto con **1000 USDT**, pero el importe inicial se puede indicar al crearla. Es un valor de arranque del prototipo, no un capital recomendado ni una previsión de resultados.
- El cálculo de riesgo estima un presupuesto máximo provisional del **1% del equity** para pérdida hasta stop más costes estimados de ida y vuelta. Limita la exposición nocional agregada provisional al **10% del equity**, descontando el nocional de posiciones `OPEN` persistidas. No permite apalancamiento.
- La petición admite estimaciones separadas de comisiones, spread y deslizamiento en puntos básicos de ida y vuelta. El backend obtiene equity desde el saldo disponible del libro y exposición desde la suma de `notional_usdt` en `paper_positions` con estado `OPEN`. Los campos de equity/exposición no son controlables por el cliente.
- El saldo disponible del libro se usa como proxy de equity; no incorpora todavía valoración a mercado ni P&L no realizado. El servicio interno `PaperPositionService` abre/cierra registros de posición con guard transaccional, pero aún no está conectado al motor.
- Estos porcentajes son límites provisionales, no parámetros de estrategia validados ni configuración definitiva del usuario. Antes de habilitar órdenes simuladas deben aprobarse como política, integrarse con posiciones persistidas y probarse con costes y límites de mercado.
- La cartera virtual usa SQLAlchemy/Alembic. GitHub Actions ha validado migración y pruebas sobre PostgreSQL 16, incluidas pruebas de retiros simultáneos y depósitos con idempotencia concurrente (runs #59 y #61). Esto no equivale a una certificación de producción ni a pruebas de recuperación ante fallos.
- El endpoint de dimensionamiento sigue siendo informativo y siempre devuelve `approved_for_simulation=false`. El servicio interno de apertura de posición revalida el riesgo transaccionalmente, pero todavía no está conectado al motor ni a órdenes.
- Las evaluaciones se guardan en `risk_assessments` con solicitud, resultado, decisión `INFORMATIONAL_ONLY` y fecha, y se consultan mediante `GET /api/v1/risk/assessments`. Es una auditoría básica de trazabilidad, no inmutable ni protegida frente a cambios administrativos.
- La migración `0002_risk_assessments` incorpora la auditoría. La migración `0003_paper_positions` crea el registro persistente de posiciones con restricciones de lado, estado, cantidad, precio y nocional.
- El endpoint de riesgo calcula exposición consultando posiciones abiertas en DB y guarda en la auditoría los valores efectivos usados. El endpoint informativo no es una autorización de ejecución. El servicio interno `PaperPositionService` revalida y abre/cierra posiciones de forma atómica, pero no existe aún flujo de fill ni integración con órdenes paper.



## 8. Guard transaccional interno de posiciones

La entrega 10 incorpora un servicio interno para abrir/cerrar registros de posiciones paper, sin endpoint público y sin ejecución de órdenes.

- Toda apertura bloquea la fila singleton de cartera con `SELECT FOR UPDATE`, lee saldo y exposición persistidos, recalcula el tamaño máximo y compara la cantidad solicitada con el tamaño permitido.
- La inserción de posición y su auditoría se confirman en una misma transacción.
- Las aperturas usan clave idempotente única; reutilizarla con datos distintos se rechaza.
- El cierre bloquea la misma fila de cartera, comprueba propiedad y estado, cambia `OPEN` a `CLOSED` y registra auditoría en una transacción.
- Las claves idempotentes de cierre quedan registradas en la tabla de auditoría.
- La migración `0004_position_execution_guard` añade stop, claves y tabla `position_audits`.

El cierre no calcula P&L, no incorpora precio de salida y no acredita saldo. El servicio no crea órdenes paper ni se conecta al motor. No debe añadirse ningún escritor alternativo que modifique `paper_positions` sin adquirir el mismo bloqueo de cartera y aplicar las mismas comprobaciones.

La auditoría es trazabilidad operativa y no es inmutable frente a administradores. La atomicidad entre escritores depende de que todos utilicen el mismo servicio/convención de bloqueo. La migración y pruebas de concurrencia PostgreSQL de esta entrega deben quedar verdes antes de declararla verificada.

Los límites de riesgo de 1% y 10% continúan siendo provisionales; el servicio los aplica como parámetros actuales del prototipo, no como política definitivamente aprobada.


### Verificación de la entrega 10

GitHub Actions run #118 terminó `success` para el SHA `46e158230d10933a2b2569ec30fc7e1e80b3756f`. Se validaron migración SQLite, migración PostgreSQL 16 y pruebas completas contra PostgreSQL, incluida la concurrencia del guard. Referencia: https://github.com/marketingfria/Trading-Inteligente/actions/runs/47458331105. Este resultado no es certificación de producción ni habilita ejecución de órdenes.


## 9. Intenciones de órdenes paper

La entrega 11 añade `PaperOrderService` y la migración `0005_paper_order_intents`. MARKET/LIMIT se registran como intenciones locales `AWAITING_PRICE`; las cancelaciones locales pasan a `CANCELLED`. La creación y cancelación son idempotentes y generan eventos auditables.

La intención no es una orden ejecutable: `risk_decision=NOT_EVALUATED`, no reserva exposición, no crea una posición y no se envía a un exchange. No hay endpoints públicos ni conexión a un feed. El servicio solo conserva el propósito del usuario hasta que exista precio verificable y se pueda revalidar el guard al ejecutar.

Antes de cualquier fill deben existir: fuente de mercado validada, reglas tick/lot, evaluación de riesgo al precio de ejecución, reserva de exposición transaccional, matching limit, fills parciales, costes y reconciliación de posición. No simular ejecuciones usando precios inventados ni marcar `AWAITING_PRICE` como autorizada.

La migración 0005 y las pruebas del ciclo de vida deben quedar verdes en SQLite y PostgreSQL 16 en CI antes de declarar verificada esta entrega.


### Verificación de la entrega 11

GitHub Actions run #130 terminó `success` para el SHA `74c587aaeb8ea96721104ee87f36ee2f41c35955`. Migraciones SQLite y PostgreSQL 16, más las pruebas completas contra PostgreSQL, quedaron correctas. Referencia: https://github.com/marketingfria/Trading-Inteligente/actions/runs/47458932854. El alcance es el registro/cancelación local de intenciones, no ejecución.


## 10. Datos de mercado: contrato de cotización y frescura

La primera capa de datos de mercado usa eventos Binance Spot WebSocket 24hrTicker como contrato de entrada porque el payload documentado incluye timestamp de evento E, símbolo s, mejor bid b, mejor ask a y último precio c. No se asignará al precio un timestamp inventado desde el reloj local. Referencia técnica: https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md.

La aplicación conserva source_event_at y received_at por separado. Los precios se procesan con Decimal y se rechazan si no son finitos/positivos, exceden 8 decimales o el spread está invertido. Una cotización solo se considera utilizable durante 5 segundos desde el timestamp de origen; se tolera como máximo 2 segundos de desviación futura por diferencia de reloj. La consulta revalida la antigüedad y falla de forma cerrada.

La migración 0006_market_quotes persiste snapshots validados. El servicio actual recibe un payload ya obtenido: aún no implementa conexión WebSocket, reconexión, health monitoring ni suscripción. No hay integración con órdenes ni autorización de fills. GitHub Actions run #142 terminó success para SHA 08f0fc3ccf753b45d3b033c45112fcd988907efa, validando migraciones SQLite/PostgreSQL 16 y suite completa en PostgreSQL. Las pruebas usan payloads controlados; no certifican datos en vivo.


## 11. Adaptador de datos Binance Spot en solo lectura

Se añade `BinanceTickerStream`, consumidor asíncrono de streams públicos combinados `@ticker` usando `wss://data-stream.binance.vision`. Se elige este host de datos públicos para no mezclar el canal con flujos privados de cuenta. La biblioteca gestiona ping/pong (20 s / 60 s); el adaptador aplica timeout de 10 s sin eventos y reconexión exponencial acotada de 1 a 30 s. Cada mensaje debe corresponder a uno de los símbolos configurados y pasa por `MarketDataService` antes de persistirse. La documentación oficial confirma el host de datos públicos, los streams combinados y el ciclo de vida de conexión: https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md.

La conexión es inyectable y las pruebas usan sockets falsos. El adaptador aún no se inicia desde FastAPI ni desde un supervisor, por lo que no existe feed activo ni prueba de conectividad real. No se conectan claves API, endpoints privados ni endpoints de órdenes. No hay integración con órdenes paper ni ejecución. Run #154 pasó para la versión base y run #158 (`47461371314`) terminó `success` para el SHA `4b8e939dd607cd0eab33137d25f4736b3a5173af`, con instalación, migraciones SQLite/PostgreSQL 16 y suite completa PostgreSQL. La validación corresponde a pruebas automatizadas con sockets falsos; no certifica conectividad real. El adaptador todavía no está iniciado desde FastAPI.


## 12. Integración del feed público en FastAPI — entrega 14

El adaptador Binance Spot se inicia desde el lifespan de FastAPI solo mediante configuración explícita. `MARKET_DATA_ENABLED` tiene valor predeterminado `false`; si se activa, `MARKET_DATA_SYMBOLS` debe contener al menos un símbolo válido. El estado se consulta por `GET /api/v1/market-data/status`. El apagado debe señalar el evento de parada y finalizar la tarea asíncrona.

La conexión sigue siendo de solo lectura. El feed no evalúa órdenes, no reserva exposición, no altera posiciones y no crea fills. Las pruebas deben inyectar un conector falso y nunca depender de Binance externo. La entrega quedó validada en GitHub Actions run #168 (`47467592204`) para el SHA `cffbb3ac79c5bcb1a10d87a489a53644b3e96bc8`, con migraciones SQLite/PostgreSQL 16 y suite PostgreSQL correctas. Las pruebas usan conector falso; no existe verificación de conectividad real.


## 13. Evaluación previa de órdenes paper — entrega 16

La rama del PR #1 incorpora una evaluación interna y auditable de intenciones paper. La migración `0007_paper_order_evaluations` crea un registro append-only con clave idempotente única. El servicio lee la orden persistida y una cotización fresca: LONG usa ask y SHORT usa bid; una LIMIT LONG se alcanza con ask <= limit_price y una LIMIT SHORT con bid >= limit_price.

La evaluación produce decisiones de espera, límite no alcanzado, bloqueo de política o cancelación. MARKET y LIMIT alcanzadas permanecen en `BLOCKED_RISK_POLICY`: los parámetros 1%/10% no están aprobados como política definitiva y todavía faltan costes internos versionados y reglas verificadas por símbolo. No se permite emitir elegibilidad ni autorización de ejecución en esta entrega.

La evaluación no modifica la orden original, no crea fills ni posiciones, no reserva exposición, no cambia el libro y no se expone mediante endpoint HTTP. Los marcadores de auditoría mantienen explícitamente la ejecución desautorizada y sin efectos contables. El feed público continúa desactivado por defecto y sin prueba de conectividad real.

GitHub Actions run #195 terminó success para el commit `f78d5fd32a83aeb511728cbe8c0a8ec4d51a421f`, con migraciones SQLite/PostgreSQL 16 y suite PostgreSQL. Referencia: https://github.com/marketingfria/Trading-Inteligente/actions/runs/47471370610.

Antes de diseñar fills deben resolverse, como mínimo, la política aprobada, costes, filtros tick/lot/min-notional, reserva concurrente de exposición y contabilidad de cierre. El servicio actual de cierre de posiciones no calcula precio de salida, P&L ni acredita efectivo.

## 14. Procedencia autenticada de datasets históricos

**Estado: base criptográfica y puerta de verificación para walk-forward implementadas y validadas en CI; confianza operativa y protección anti-replay todavía pendientes.** Las huellas SHA-256 del dataset, de cada barra y del plan walk-forward detectan alteraciones respecto de los valores conservados, pero no autentican por sí solas el origen: quien pueda sustituir los datos también podría recalcular las huellas.

### 14.1 Modelo de confianza

- Introducir un manifiesto de ingestión firmado por un servicio de ingestión controlado por el despliegue. La clave privada Ed25519 debe residir fuera del repositorio, preferentemente en KMS/HSM o un gestor de secretos con control de acceso.
- El motor de investigación verificará la firma usando un almacén de claves públicas confiables configurado independientemente del manifiesto. Nunca confiará en una clave pública incluida en el mismo documento que se está verificando.
- La firma demuestra que el servicio identificado emitió ese manifiesto y respalda la declaración de ingestión que contiene. **No demuestra que Binance haya firmado los datos ni que el proveedor no haya entregado datos incorrectos.** Binance Spot público no aporta aquí una firma criptográfica de cada barra.
- Mantener separadas tres afirmaciones: integridad del contenido (hash), autenticidad del emisor del manifiesto (firma) y exactitud/veracidad del dato de mercado (no garantizada por ninguna de las dos anteriores).

### 14.2 Contenido canónico del manifiesto

La representación canónica versionada debe incluir, como mínimo:
- manifest_version, manifest_id e ingestion_id únicos.
- Proveedor, producto/mercado, endpoint o stream, símbolo, intervalo y parámetros/rango solicitados.
- Número de barras, primer/último open_time, lista de huecos y política de huecos aplicada.
- SHA-256 del payload bruto recibido cuando esté disponible y SHA-256 del dataset OHLCV normalizado; esquema y versión del normalizador.
- captured_at, issued_at, versión de software de ingestión y key_id.
- Campos necesarios para detectar repetición o sustitución de manifiestos, sin incluir secretos ni credenciales.

La implementación inicial usa un formato JSON restringido y versionado: claves ASCII ordenadas, UTF-8, separadores compactos, sin números de coma flotante, timestamps UTC con seis decimales y prefijo de separación de dominio `TRADING-INTELIGENTE-SOURCE-MANIFEST-V1`. La firma cubre todos los campos del manifiesto excepto el propio valor de firma. El hash del dataset normalizado debe coincidir con la representación canónica utilizada por el motor. Si se declara una huella del payload bruto, el verificador exige los bytes originales y recalcula SHA-256; no acepta esa huella como afirmación no comprobada.

### 14.3 Verificación y ciclo de vida de claves

- Rechazar manifiestos con versión desconocida, campos requeridos ausentes, firma inválida, clave desconocida/revocada, hash discordante, fechas incoherentes o identificador repetido cuando la política de ingestión requiera unicidad.
- El key_id resuelve exclusivamente a una clave pública ya confiada por configuración. La rotación requiere publicar y desplegar la nueva clave confiable antes de firmar con ella; la revocación debe bloquear verificaciones futuras según política explícita y conservar trazabilidad histórica.
- La verificación debe ser determinista y offline; no debe descargar claves desde URLs indicadas por el manifiesto.
- La envoltura AuthenticatedWalkForwardPlan conserva el manifiesto firmado y el dataset completo de origen junto con el plan. Su binding SHA-256 enlaza el hash del plan, el hash del dataset y la identidad del manifiesto firmado. La validación re-verifica la firma y compara recuento, timestamps y fingerprints de todas las barras de origen.
- La ausencia de manifiesto firmado o de una clave confiable implica estado UNVERIFIED y bloquea cualquier evaluación que exija procedencia autenticada. No se degradará silenciosamente a confianza por SHA-256.

### 14.4 Estado real de implementación y pendientes

La base criptográfica está en engine/trading_engine/source_manifest.py: modelo inmutable versionado, serialización determinista con separación de dominio, firma/verificación Ed25519 contra claves públicas confiables suministradas por el llamador, correspondencia exacta con el dataset normalizado y comprobación del payload bruto cuando el manifiesto declara su hash.

La integración walk-forward está en engine/trading_engine/authenticated_walk_forward.py. Construye el plan solo después de verificar el manifiesto y conserva el dataset de origen y la evidencia firmada. La validación vuelve a comprobar la firma, los fingerprints de todas las barras y el binding entre manifiesto, dataset y plan. La entrada run_authenticated_walk_forward_backtest() del ejecutor verifica esa evidencia antes de ajustar estrategias o simular. El runner normal sigue disponible para investigación no autenticada; por tanto, esta puerta se debe usar expresamente en cualquier evaluación que exija procedencia autenticada.

CI #478 terminó success para ee7fe98bcf1c17261f155e2541a2cd897a76f52a; CI #479 terminó success para d529fa0426e0e4671281ff68d4ede7b60eb37595. Ambos validan instalación, migraciones SQLite/PostgreSQL y suite de pruebas. No se infiere una cantidad exacta de tests a partir del estado del job.

Siguen pendientes: almacén de claves confiables gestionado por despliegue, rotación/revocación con política operativa, registro persistente anti-replay para manifest_id/ingestion_id y política que obligue a usar la entrada autenticada en todos los procesos que declaren requerir procedencia. La verificación de una firma acredita al servicio de ingestión configurado, no a Binance ni a la exactitud económica del dato. Hasta cerrar estos puntos, no se debe etiquetar el sistema completo como autenticado de extremo a extremo.

### 14.5 Secuencia de implementación

1. Aprobar este contrato y fijar serialización canónica, campos y política de rotación/revocación.
2. Añadir modelo inmutable de manifiesto y pruebas de canonicalización, firma válida/inválida, clave desconocida, revocación, replay y discrepancia de hash.
3. Añadir verificador Ed25519 con claves públicas de prueba exclusivamente en tests; ninguna clave privada real ni secreto en Git.
4. Integrar el manifiesto verificado en el dataset y en la identidad del plan walk-forward.
5. Añadir configuración operativa para claves públicas confiables y documentación de despliegue/rotación.

Hasta completar y probar todas las etapas, la procedencia criptográfica seguirá marcada como no disponible. Ningún resultado de backtest debe presentarse como autenticado por proveedor. Esta decisión no habilita trading, órdenes ni uso de dinero real.


### Protección anti-replay persistente del motor autenticado

El runner `run_authenticated_walk_forward_backtest()` exige ahora un almacén
`SQLiteReplayProtectionStore` con una ruta persistente. Tras verificar la firma,
la confianza de la clave y la correspondencia exacta entre manifiesto y dataset,
el runner consume atómicamente `manifest_id` e `ingestion_id` antes de ajustar
estrategias o simular operaciones. Las restricciones UNIQUE de SQLite impiden
reutilizar cualquiera de los dos identificadores, incluso tras reiniciar el proceso
o crear otra instancia del almacén. Un fallo del almacén bloquea el backtest.

La protección es de un solo uso: incluso si el backtest falla después de consumir
el manifiesto, no se permite repetirlo con esos identificadores. Para reintentar
un experimento debe emitirse una nueva ingestión/manifiesto firmado. El archivo
SQLite debe residir en almacenamiento duradero, con permisos restringidos y copias
de seguridad. Esta implementación protege un motor que comparte el mismo archivo
SQLite; no ofrece coordinación entre múltiples hosts ni sustituye un almacén
transaccional compartido para despliegues distribuidos. El backend API todavía no
ingiere manifiestos y no se afirma integración extremo a extremo entre ambos.


### Registro persistente de claves públicas Ed25519

Se añade `engine/trading_engine/trusted_keys.py` con `SQLiteTrustedKeyStore`.
Este registro guarda únicamente claves públicas Ed25519 y su ciclo de vida; nunca
almacena claves privadas. Los identificadores `key_id` son inmutables: no se
pueden sobrescribir ni reutilizar después de una revocación. La revocación exige
una razón, registra instante UTC y hace que la clave deje de aparecer en
`load_active_public_keys()`. La carga solo devuelve claves activas cuya fecha
de alta ya haya llegado. El llamador entrega ese mapa al verificador existente
de manifiestos, que sigue rechazando claves desconocidas.

La rotación se realiza registrando primero un nuevo `key_id`, desplegando el
registro actualizado en los verificadores y cambiando el firmante; después se
revoca la clave anterior. La revocación afecta verificaciones futuras: no
reescribe ni invalida retroactivamente los informes históricos ya aceptados.
Si una clave se compromete, el operador debe revocarla y decidir explícitamente
si revalida los resultados históricos afectados.

El almacén requiere un archivo SQLite duradero con permisos de sistema
restringidos y copias de seguridad protegidas. Comparte decisiones entre
procesos que abren el mismo archivo, pero no es un servicio distribuido para
varios hosts. Para producción multi-host se debe migrar a un registro
transaccional compartido o a un servicio/KMS administrado, con auditoría y
control de acceso. La clave privada permanece en KMS/HSM o gestor de secretos,
fuera del repositorio y fuera de este almacén.

La suite nueva cubre persistencia entre instancias, rechazo de identificadores
duplicados/desconocidos, rotación, revocación efectiva sobre verificación de
manifiestos y timestamps UTC. La implementación no hace que el sistema completo
sea autenticado extremo a extremo: el backend todavía debe cargar el registro
de confianza desde configuración operativa y exigir el runner autenticado en
cada flujo que requiera procedencia.


## 16. Verificación de procedencia mediante almacén de claves confiables

La ruta recomendada para backtests que exigen procedencia autenticada es
`build_authenticated_walk_forward_plan_from_store()` junto con
`run_authenticated_walk_forward_backtest_from_store()`. Ambas consultan
`load_active_public_keys()` en el almacén configurado; el runner vuelve a
cargar las claves en cada ejecución, verifica la firma y el vínculo con el
dataset, y solo entonces consume el recibo anti-replay. El llamador no entrega
un mapa arbitrario de claves a esta ruta.

La ruta anterior que recibe `trusted_public_keys` explícitamente se conserva
para pruebas y compatibilidad de investigación controlada; no debe utilizarse
como frontera de confianza de un servicio de producción. La ruta basada en
almacén aún requiere que el proceso configure el archivo SQLite persistente
con permisos restrictivos y que todos los procesos relevantes compartan la
misma ubicación. SQLite local no constituye un servicio multi-host. Para
despliegue distribuido debe implementarse el mismo contrato contra una base
transaccional compartida o servicio de gestión de claves.

La revocación se aplica a verificaciones futuras: el runner consulta el estado
actual del almacén y rechaza claves revocadas antes de consumir el manifiesto.
El almacén contiene solo claves públicas; las claves privadas de firma deben
permanecer fuera del repositorio, en un gestor de secretos/KMS/HSM. Esta mejora
no añade un endpoint de ingestión, no prueba la veracidad de datos de Binance y
no constituye autenticación extremo a extremo.


## 17. Autenticación de la API backend

**Estado: implementada en la rama de trabajo; pendiente de validación CI y de configuración segura en cualquier despliegue.**

- La API utiliza un único token Bearer de operador, obtenido de la variable de entorno `API_OPERATOR_TOKEN`. No se guarda ningún secreto en el repositorio ni se incorpora al código móvil.
- Todas las rutas bajo `/api/` exigen el token. La ruta pública `/health` se limita a una comprobación básica de disponibilidad.
- Si el token no está configurado, las rutas API responden `503` y no procesan la petición (fail-closed). Si falta o no coincide, responden `401` con el desafío Bearer.
- Se exige una longitud mínima de 32 caracteres y la comparación del token usa `hmac.compare_digest`.
- Esta decisión cubre un operador único para la primera fase. No implementa cuentas, registro público, sesiones ni roles multiusuario.
- El secreto debe generarse fuera del repositorio, configurarse mediante el gestor de secretos del despliegue y transmitirse únicamente sobre HTTPS/TLS. La autenticación no sustituye el cifrado de transporte.
- Las pruebas cubren ausencia de configuración, credencial ausente/incorrecta, aceptación de token válido, longitud mínima y disponibilidad pública de `/health`.
- Los tests utilizan un token ficticio exclusivo del proceso de pruebas; nunca debe reutilizarse como secreto de despliegue.
- La implementación no cambia el modo PAPER, no conecta el motor a órdenes, no habilita endpoints de exchange y no permite trading real.
