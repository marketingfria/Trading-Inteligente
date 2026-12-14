# Contrato de política de riesgo PAPER — diseño previo a implementación

**Estado:** propuesta técnica pendiente de aprobación; no habilita ejecución.  
**Fecha:** 10 de diciembre de 2026.  
**Rama:** `feature/platform-neutral-domain-contracts`.  
**Alcance:** primera versión Spot LONG USDT en simulación PAPER local/portable.

## 1. Objetivo y frontera de seguridad

Este documento define qué deberá significar una política de riesgo persistente, versionada y aprobada, y qué evidencia deberá acompañar una evaluación. No aprueba porcentajes, importes, límites ni estrategias. Tampoco autoriza fills, ejecución autónoma ni operaciones reales.

La gestión de riesgo será centralizada y fail-closed: una estrategia puede proponer una operación, pero no puede rebajar, sustituir ni omitir la política. Si falta evidencia, hay incoherencias o una dependencia no está disponible, la decisión será rechazar o dejar en espera, nunca asumir aprobación.

El endpoint actual de dimensionamiento seguirá siendo informativo. Las constantes actuales del 1 % y 10 % no se consideran una política aprobada. El servicio interno de posiciones que hoy usa esos valores no deberá conectarse al ciclo de órdenes ni reutilizarse como autoridad hasta que lea una política aprobada y su evidencia.

## 2. Entidad de política y ciclo de vida

Cada versión de política será un registro independiente e inmutable después de aprobarse.

Campos conceptuales mínimos:

- `policy_id`: identificador estable y único.
- `version`: entero positivo, único dentro de su ámbito.
- `status`: `DRAFT`, `APPROVED` o `RETIRED`.
- `scope`: cartera, estrategia y conjunto de mercados/símbolos a los que aplica. La primera implementación deberá expresar explícitamente el alcance Spot LONG USDT; no inferirlo del símbolo.
- `parameters`: límites y reglas de riesgo con unidades, precisión, moneda, semántica y validación de rango. Ningún parámetro numérico se da por aprobado en este documento.
- `created_at`, `approved_at`, `effective_from`, `effective_until`, `retired_at`.
- `approved_by`, `approval_reason`: actor identificable y motivo no vacío. La aprobación debe ser una acción explícita del usuario autorizado; una migración, importación o creación automática no equivale a aprobación.
- `content_hash`: huella determinista del contenido canónico aprobado, excluyendo campos mutables de estado/retirada según una regla documentada.
- `source_revision`: versión del contrato/cálculo que interpreta los parámetros.

Restricciones:

1. Una política DRAFT no puede autorizar evaluaciones.
2. Una política APPROVED debe tener actor, motivo, fecha de aprobación y ventana de vigencia coherentes.
3. No se permite editar parámetros, ámbito, versión, actor ni motivo después de aprobar.
4. La transición permitida es DRAFT → APPROVED → RETIRED. No se reactiva una versión retirada; se crea una nueva versión.
5. Debe existir como máximo una política APPROVED aplicable para una combinación inequívoca de cartera, estrategia y ámbito de mercado en un instante dado.
6. La ausencia, duplicidad, caducidad, hash incorrecto o ambigüedad de ámbito bloquea la autorización.
7. La base de datos debe proteger la inmutabilidad y las transiciones, no depender únicamente de convenciones del servicio.

La política de riesgo es distinta de las políticas de costes y reglas de mercado. Una evaluación autorizable debe fijar las tres versiones exactas que utilizó; aprobar una política de costes o una regla de mercado no aprueba el riesgo.

## 3. Separación de parámetros y métricas

La política contiene límites configurados y aprobados. No contiene saldos, precios, cantidades ni métricas de cartera que cambian con el mercado.

Cada evaluación obtiene por separado:

- versión de política de riesgo;
- versión de reglas de mercado;
- versión de política de costes;
- snapshot de cartera/ledger/inventario;
- cotización y evidencia de frescura;
- intención de orden y estrategia que la originó;
- versión del motor de cálculo.

No llamar `equity` a un saldo parcial. Los nombres `ledger_cash`, `available_cash`, `reserved_cash`, `inventory_quantity`, `inventory_market_value`, `committed_exposure` y `equity` deben tener semánticas distintas y no intercambiables.

## 4. Definición de patrimonio PAPER (equity)

Para la primera versión Spot LONG USDT, el patrimonio económico deberá calcularse sin doble contabilización:

`equity = ledger_cash + inventory_liquidation_value - liabilities`

- `ledger_cash`: suma íntegra y conciliada de asientos USDT del ledger, incluidos los efectos ya contabilizados de comisiones. Las reservas no son asientos y no reducen el patrimonio.
- `inventory_quantity`: suma neta de movimientos de activo base derivados exclusivamente de fills contabilizados y conciliados. No incluir órdenes pendientes, reservas, registros legacy no reconciliados ni posiciones manuales sin respaldo.
- `inventory_liquidation_value`: valoración conservadora de inventario con cotización válida para liquidación (como mínimo bid para vender Spot), descontando costes de salida si la política de valoración así lo define. La regla exacta de valoración, frescura y costes debe ser versionada y explícita.
- `liabilities`: pasivos reconocidos por el modelo contable. En el primer alcance Spot sin préstamo/apalancamiento se espera cero, pero debe comprobarse, no suponerse si el modelo incorpora nuevas obligaciones.

La valoración de inventario requiere conocer base/quote desde reglas de mercado explícitas; nunca se dividirá o recortará el símbolo para inferir activos.

La suma de efectivo e inventario debe proceder de libros independientes conciliados: ledger USDT y movimientos append-only del activo base. Los dos libros deben actualizarse atómicamente por cada fill. Un fill no contabilizado o una divergencia entre libro y proyección bloquea la evaluación autorizable.

### 4.1 Efectivo disponible y reservas

`available_cash = ledger_cash - active_cash_reservations`

Las reservas limitan efectivo disponible, pero no son una pérdida y no deben restarse de equity. Las reservas activas representan compromisos de órdenes no ejecutadas y deben contarse en el cálculo de exposición/escenario adverso según su importe restante. Al convertirse en fill, el consumo de reserva y los movimientos económicos deberán ocurrir atómicamente, evitando contar dos veces el mismo compromiso.

### 4.2 Exposición y riesgo de cartera

No equiparar exposición nocional con pérdida potencial:

- `inventory_exposure`: valor de mercado conservador del inventario abierto.
- `pending_order_exposure`: compromiso máximo restante de órdenes con reserva activa, evaluado sin duplicar fills ya aplicados.
- `committed_exposure`: medida explícita de inventario más compromisos pendientes; su fórmula y unidad deben documentarse.
- `portfolio_stop_risk`: pérdida potencial estimada hasta stops válidos más costes, para inventario y órdenes que puedan convertirse en exposición.

El motor debe comprobar límites agregados de cartera y límites por operación. La suma de riesgo abierto y riesgo incremental de la orden debe compararse con la política. Si falta stop, coste, inventario o cotización necesaria, no se puede asumir riesgo cero.

El método de coste base para PnL realizado/no realizado (por ejemplo FIFO o coste medio) requiere una decisión contable separada antes de producir métricas de PnL. No se calculará PnL restando valores de fuentes incompatibles ni se sumará un PnL a una equity que ya incluya la valoración de inventario.

## 5. Evidencia y snapshot inmutable de cada evaluación

Cada evaluación deberá guardar, como mínimo:

- ID de evaluación, fecha UTC, decisión y motivos/códigos de rechazo;
- ID, versión y hash de política de riesgo;
- IDs/versiones de regla de mercado y política de costes;
- scope efectivo (cartera, estrategia, símbolo, Spot, LONG, USDT);
- snapshot de ledger y saldo, reservas activas y movimientos relevantes;
- cantidades de inventario y referencia a movimientos/fills que las respaldan;
- equity calculada y componentes separados;
- exposición y riesgo existentes, riesgo incremental y límites comparados;
- cotización usada, bid/ask/last aplicable, timestamp de origen, recepción, antigüedad y fuente;
- parámetros de entrada, cálculo, redondeos y versión del algoritmo;
- resultado final: `INFORMATIONAL_ONLY`, `REJECTED`, `PAPER_APPROVED` u otro estado cerrado definido por el contrato. No introducir una aprobación hasta que toda la cadena de precondiciones esté implementada.

El snapshot deberá ser append-only, con claves idempotentes y protección de base de datos contra UPDATE/DELETE. Una huella de integridad permite detectar cambios, pero no sustituye controles de acceso, backups ni auditoría.

## 6. Reglas fail-closed para autorizar

Una evaluación no podrá ser autorizable si ocurre cualquiera de estas condiciones:

- no existe una única política APPROVED y vigente para el scope exacto;
- la política o su hash no coincide, está retirada o caducada;
- faltan reglas de mercado o política de costes aprobadas, o sus versiones no coinciden con la intención/reserva;
- la cotización es inexistente, obsoleta, futura fuera de tolerancia, invertida o de símbolo/fuente incorrectos;
- ledger, reservas, inventario, fills o proyecciones no concilian;
- equity no puede calcularse con componentes completos y trazables;
- una cantidad, precio, coste, stop o precisión incumple reglas;
- la evaluación usa un contrato/cálculo no compatible con la versión declarada;
- existe una operación/orden pendiente que no se ha incorporado al escenario de exposición;
- hay error de persistencia, bloqueo, concurrencia o incertidumbre en la transacción.

No degradar silenciosamente a saldo de ledger como equity, ni a cero para un dato ausente. El rechazo debe registrar un código específico y los datos disponibles sin inventar valores.

## 7. Aprobación, cambios y alcance humano

La aprobación de una política debe ser explícita, autenticada y auditable. La primera versión no tendrá aprobación automática por estrategia, modelo de IA, señal de mercado, migración ni proceso de arranque. Un cambio de parámetro exige nueva versión DRAFT y nueva aprobación. Retirar una política impide nuevas autorizaciones con ella; las evaluaciones pasadas conservan su snapshot.

Este documento no decide quién será el actor autenticado ni cómo se protegerá la credencial de aprobación en Android; ambos puntos deben resolverse en el diseño de seguridad de la app antes de implementar el flujo.

## 8. Secuencia de implementación propuesta

1. Cerrar las decisiones de contabilidad y valoración que afectan a equity e inventario.
2. Definir los contratos portables de política, scope, snapshot y decisión, sin Pydantic en el dominio.
3. Diseñar migraciones SQLite Android y PostgreSQL backend con restricciones equivalentes, historial inmutable y transiciones controladas.
4. Implementar repositorio/servicio de aprobación explícita y selección inequívoca de política vigente.
5. Implementar un proveedor de snapshot de cartera que concilie ledger, reservas, fills y libro de activos.
6. Implementar cálculo puro determinista con pruebas de precisión, frescura, límites y escenarios.
7. Integrar el servicio solo como evaluación PAPER bloqueada; mantener la salida informativa hasta superar las pruebas.
8. Probar concurrencia, idempotencia, corrupción, fallos parciales, reinicio de proceso y reconciliación en SQLite Android real y PostgreSQL.
9. Solo después de una revisión independiente podrá decidirse si se habilita una fase PAPER de ejecución simulada. Este documento por sí solo no la habilita.

## 9. Decisiones pendientes — no inferir

- Valores de límites por operación, cartera, exposición y pérdida diaria.
- Método de valoración conservadora y haircut/costes de liquidación.
- Política de coste base para PnL.
- Política de stop ausente, modificación y gaps.
- Ventana de vigencia y política de expiración de cotizaciones para cada uso.
- Identidad/autenticación del aprobador en Android.
- Si el scope inicial es una única cartera y una estrategia o múltiples ámbitos.
- Qué hacer con posiciones legacy no respaldadas por fills (propuesta: no vendibles ni computables como inventario hasta reconciliación auditada).

Hasta resolver las decisiones necesarias, el estado debe permanecer `NOT_APPROVED`/informativo y no crear fills, posiciones ni cambios de ledger por evaluación de riesgo.


## 10. Auditoría del código actual frente al contrato (10-12-2026)

Se contrastó este diseño con las implementaciones actuales de riesgo, posiciones, cartera, reservas, evaluación de órdenes y modelos SQLAlchemy. Resultado: el sistema sigue sin tener una política de riesgo persistente; la evaluación de órdenes permanece bloqueada. No se modificó código.

### 10.1 Riesgo informativo actual

En `backend/app/services/risk_service.py`:

- `RISK_LIMIT_PERCENT = 1.00` y `MAX_EXPOSURE_PERCENT = 10.00` son constantes del cálculo informativo, no registros de política aprobada.
- `RiskAssessmentService.assess()` obtiene `equity` sumando `LedgerEntryModel.amount`; esa cifra es efectivo contable, no patrimonio total Spot cuando exista inventario.
- `existing_exposure` se obtiene sumando `PaperPositionModel.notional_usdt` de posiciones OPEN. No incorpora reservas activas ni compromisos pendientes de órdenes.
- La evaluación se guarda como `INFORMATIONAL_ONLY`; el response declara `approved_for_simulation=False`.
- El contrato de entrada permite LONG y SHORT para cálculo informativo. Eso no habilita SHORT: el servicio de posiciones lo rechaza y el alcance de ejecución continúa siendo Spot LONG.

Conclusión: este resultado no puede alimentar autorización de órdenes ni utilizarse como cálculo de equity definitivo. En la futura implementación, separar `ledger_cash`, inventario valorado, efectivo disponible, exposición de inventario y exposición pendiente.

### 10.2 Posiciones no equivalen a inventario liquidado

En `backend/app/services/paper_position_service.py` y `PaperPositionModel`:

- `open_position()` crea un registro de posición y una auditoría después de calcular el tamaño con las mismas constantes informativas.
- La tabla de posiciones no tiene referencia a fill ni a movimientos del activo base.
- `close_position()` cambia el estado a CLOSED y registra auditoría; no genera un fill, asiento de ledger ni movimiento de activo.
- SHORT se rechaza, pero LONG todavía es un registro de posición independiente de una liquidación.

Por tanto, `paper_positions` no es una fuente válida de inventario ni de patrimonio. No se debe sumar su notional a equity ni inferir unidades vendibles desde esas filas. Mantener el servicio aislado; no conectarlo al futuro ciclo de órdenes ni reutilizarlo como aplicador de fills.

### 10.3 Reservas y órdenes pendientes

En `backend/app/services/portfolio_service.py`:

- El efectivo reservado se deriva de movimientos append-only y se compara con la proyección de reserva; ante incoherencias se bloquea el cálculo.
- La validación actual exige lifecycle `AWAITING_PRICE`. No representa todavía OPEN/PARTIALLY_FILLED ni permite consumo parcial.
- `RiskAssessmentService` no incorpora ese importe reservado ni la exposición pendiente al cálculo de exposición actual.

Antes de autorizar una evaluación futura, se debe derivar el remanente desde `RESERVED - CONSUMED - RELEASED`, comprobarlo contra la proyección y contabilizar el compromiso pendiente sin duplicar la parte ya convertida en fill. Este trabajo pertenece al contrato transaccional de reservas/liquidación, no debe simularse con un porcentaje.

### 10.4 Evidencia de mercado y valoración

El modelo `MarketQuoteModel` conserva bid, ask, last, proveedor, timestamp de origen y recepción; además impone precios positivos y bid <= ask. Es una base de evidencia, pero no basta por sí sola para valorar inventario:

- El snapshot debe corresponder al símbolo y a la identidad base/quote de la regla aprobada.
- Debe validarse la frescura y el desfase futuro para el uso concreto de valoración.
- Para inventario Spot que se valora como liquidable, usar bid, no last ni ask.
- Aplicar costes de salida de una política versionada, sin descontar una comisión dos veces si ya fue contabilizada en el ledger.
- Si no existe libro de activos conciliado o falta una cotización válida, equity no está disponible y la evaluación debe bloquearse.

### 10.5 Ausencias confirmadas en el esquema

En `backend/app/db/models.py` no existe actualmente `RiskPolicyModel`, tabla `risk_policies` ni campo `risk_policy_version`. `RiskAssessmentModel` guarda request/result/decision, pero no vincula una política aprobada versionada ni contiene por sí mismo el snapshot económico completo definido en este contrato.

No existe vínculo directo fill→`PaperPositionModel`; esa tabla sigue siendo una proyección independiente y no evidencia de inventario. Sin embargo, el libro append-only `paper_asset_movements` sí fue incorporado por la migración `0028_paper_asset_ledger_foundation`, con identidad congelada en fill y restricciones de integridad. Su existencia estructural no significa que haya un writer de fills ni inventario contabilizado: no hay fill applier y el conciliador read-only es quien verifica la correspondencia cuando existan datos. Por tanto, el esquema ya contiene la base pasiva para inventario derivado de fills, pero todavía no permite autorizar riesgo ni calcular equity operativo completo.

### 10.6 Orden de trabajo corregido

El contrato de riesgo y el libro de activos dependen uno del otro a nivel de datos, pero no es necesario aprobar riesgo antes de preparar el esquema contable. Para evitar un bloqueo circular, separar preparación, validación y autorización:

1. Cerrar conjuntamente el diseño de libro de activos, identidad congelada del fill, ledger quote, fees, reservas parciales y fórmula de equity.
2. Crear y probar el esquema pasivo y sus garantías en SQLite/PostgreSQL; todavía sin fill applier ni escrituras económicas de fills.
3. Implementar snapshots de solo lectura y conciliación para ledger, reservas, fills legacy e inventario; discrepancias o legacy no conciliados deben bloquear.
4. Validar la valoración conservadora y la fórmula de equity con fixtures, cotizaciones frescas y costes versionados.
5. Definir parámetros de riesgo y sus unidades; no aprobar valores provisionales ni asignar defaults cuantitativos.
6. Implementar el registro/versionado de política, aprobación autenticada y snapshots inmutables. Una política aprobada no basta por sí sola para autorizar una orden.
7. Mantener la evaluación fail-closed y sin ejecución hasta que coincidan política, cotización, reglas, costes, ledger, inventario, reservas y conciliación.
8. Construir y habilitar cualquier fill applier PAPER solo después de una revisión separada de todas las invariantes contables, de riesgo, concurrencia e idempotencia.

La preparación del esquema y las pruebas contables no autorizan fills. A la inversa, aprobar parámetros tampoco autoriza ejecución si faltan libros conciliados o evidencia vigente.

No usar el 1 % ni el 10 % como defaults aprobados, ni inferir límites por defecto. Hasta completar y aprobar la cadena, `risk_policy=NOT_APPROVED` y `execution_authorized=false` siguen siendo invariantes.


## 11. Actualización tras la fundación del libro y el conciliador read-only — 2026-12-11

La auditoría inicial de la sección 10 precede a la migración 0028 y a la implementación del conciliador. Para evitar usar conclusiones históricas como estado actual:

- **Ya implementado:** `paper_asset_movements` append-only, identidad congelada en `PaperFillModel`, referencias de liquidación quote y movimiento base, y guards de integridad SQLite/PostgreSQL.
- **Ya implementado:** `PaperReconciliationService` read-only con snapshot consistente y controles de ledger, fill/evento, settlement, movimiento base y reservas. Se reforzaron las invariantes de consumo y liberación de reserva; la CI del commit `d6b01727a9fe6a41216ca3c35687c599047d7b67` terminó SUCCESS en la ejecución `48684701316`.
- **Todavía ausente:** `RiskPolicyModel`, almacenamiento versionado y flujo autenticado de aprobación; snapshots de riesgo completos vinculados a las tres versiones de política; fórmula operativa de equity basada en libros conciliados; consumo parcial de reservas; matching/fill applier; writer que actualice en una única transacción fill, reserva, ledger, inventario y proyecciones.
- **Todavía no debe utilizarse:** `PaperPositionModel` como inventario o fuente de equity. No tiene vínculo económico a fill y sus registros no son evidencia de activos liquidables.
- **Orden de trabajo vigente:** cerrar contrato de reserva parcial y sus transiciones; completar pruebas del conciliador ante discrepancias/rollback del futuro writer; definir valoración conservadora y fees sin doble contabilización; después implementar política de riesgo versionada y aprobación humana. La preparación contable no autoriza fills y la política aprobada no basta sin conciliación y evidencia vigente.
- Las decisiones cuantitativas siguen pendientes. No aprobar por defecto 1 %, 10 % ni otros límites. Mantener `NOT_APPROVED` y `execution_authorized=false`.



## 12. Nomenclatura obligatoria de métricas informativas (11 dic 2026)

El servicio informativo no puede denominar equity al saldo agregado del ledger de efectivo. La respuesta utiliza ledger_cash_used y valuation_basis=LEDGER_CASH_ONLY. El notional de posiciones independientes se identifica mediante exposure_basis=RECORDED_POSITION_NOTIONAL.

Estas etiquetas describen la base de cálculo, no una valoración completa del patrimonio ni del inventario. No existe todavía fórmula de equity total validada. La decisión continúa siendo INFORMATIONAL_ONLY y approved_for_simulation=false; ninguna métrica informativa autoriza órdenes, fills ni cambios de posición.
