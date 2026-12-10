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
