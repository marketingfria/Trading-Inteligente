# Diseño técnico — Entrega 17: contabilidad y liquidación de posiciones paper

**Estado:** diseño propuesto; no implementado.  
**Base:** rama `feature/market-data-health-monitoring`, PR #1.  
**Objetivo:** definir un modelo contable consistente antes de conectar órdenes, fills o cierres automáticos.

## 1. Hallazgo que bloquea la ejecución

El servicio actual `PaperPositionService.close_position()` cambia `status` a `CLOSED`, asigna `closed_at` y registra auditoría. No recibe precio de salida, no calcula comisiones ni P&L y no crea movimientos en el libro. La apertura también crea una posición y su auditoría, pero no descuenta efectivo del libro.

Por tanto, el saldo actual no representa correctamente el efectivo libre después de abrir una posición. El cálculo de riesgo que utiliza la suma del libro como equity tampoco representa todavía el patrimonio total de una cartera con posiciones abiertas.

**No conectar fills ni ejecución paper hasta resolver este diseño e implementarlo con pruebas transaccionales.**

## 2. Alcance de la primera versión

La primera implementación contable deberá limitarse a **LONG spot en USDT**. El feed existente es Binance Spot público y de solo lectura. Una posición SHORT no puede liquidarse como una operación Spot ordinaria: requiere préstamo/margen, colateral, intereses y reglas de liquidación específicas. Aunque el modelo actual admita `SHORT`, la futura ejecución debe bloquear SHORT hasta que exista un diseño separado de margen. No simular SHORT Spot como si fuera una venta de activos propios.

No incluye trading real, claves privadas, custodia, apalancamiento, margin trading ni conexión a endpoints privados.

## 3. Modelo de saldos y valoración

Separar tres conceptos:

- **Efectivo disponible:** saldo de USDT derivado de todos los asientos contables confirmados. No incluye el valor de posiciones abiertas.
- **Valor de mercado de posiciones:** suma de cantidad abierta multiplicada por un precio conservador y fresco de liquidación. Para LONG, usar bid, no last ni ask.
- **Equity estimado:** efectivo disponible + valor de liquidación de posiciones abiertas - costes estimados de salida. Debe identificarse como estimación, con timestamp y fuente de precios.

La reserva de una orden pendiente no es un gasto ni un fill. Debe registrarse como reserva separada y reducir el efectivo disponible para nuevas órdenes, sin alterar el libro contable. Al cancelar o expirar una orden, liberar su reserva una sola vez.

No confundir equity con efectivo disponible. Los retiros solo podrán utilizar efectivo disponible no reservado; no deben consumir el valor no realizado de una posición abierta.

## 4. Flujos contables LONG

Todos los importes se expresan en USDT y se calculan con `Decimal`, sin float.

### Apertura (solo cuando exista un fill confirmado en una futura entrega)

Para cantidad (q), precio de entrada (p_e) y comisión de entrada (f_e):

- Débito de compra: (-q \times p_e)
- Débito de comisión: (-f_e)
- Efectivo disponible posterior = efectivo anterior - compra - comisión.

La posición conserva cantidad, precio medio de entrada, nocional de entrada, comisión de entrada acumulada y referencia al fill. La operación completa debe ser atómica: asiento(s), fill, posición y auditoría se confirman juntos o ninguno se confirma.

### Cierre

Para cantidad cerrada (q_c), precio de salida (p_s) y comisión de salida (f_s):

- Crédito bruto de venta: (+q_c \times p_s)
- Débito de comisión de salida: (-f_s)
- P&L realizado neto de la parte cerrada:
  (q_c \times (p_s - p_e) - f_{e,alloc} - f_s)

La comisión de entrada se asigna proporcionalmente a la cantidad cerrada. Si el cierre es parcial, la posición mantiene la cantidad restante y la parte proporcional de la comisión de entrada pendiente. La primera versión de ejecución puede optar por **fill completo o no fill** para evitar complejidad de parciales; si se admiten cierres parciales, deben probarse explícitamente.

El cierre completo solo se marca `CLOSED` después de que los asientos, el resultado realizado, el fill y la auditoría se hayan guardado en la misma transacción.

## 5. Libro contable append-only

Ampliar el ledger con tipos explícitos y validados, como mínimo:

- `INITIAL_DEPOSIT`, `DEPOSIT`, `WITHDRAWAL`
- `PAPER_BUY_NOTIONAL`
- `PAPER_ENTRY_FEE`
- `PAPER_SELL_PROCEEDS`
- `PAPER_EXIT_FEE`

Cada asiento de trading debe incluir referencia estable al fill/operación, moneda, importe firmado, timestamp, clave idempotente y metadatos de cálculo. La clave debe tener restricción UNIQUE en la base de datos. No actualizar ni borrar asientos para corregir operaciones; las correcciones futuras serán asientos compensatorios auditados.

La suma de los asientos es el efectivo contable. Las reservas no se escriben como gasto en este ledger: se mantienen en un registro separado de reservas, con estados y liberación idempotente.

## 6. Datos que deberá conservar la posición

Como mínimo:

- cantidad inicial y cantidad abierta restante;
- lado y símbolo;
- precio medio de entrada;
- nocional de entrada;
- comisiones de entrada acumuladas y comisión aún no asignada;
- estado y timestamps;
- referencia a los fills de entrada y salida;
- P&L realizado acumulado;
- clave idempotente de apertura/cierre o relación con los eventos idempotentes.

No sobrescribir el precio de entrada original al cerrar. Los precios de salida y cantidades ejecutadas pertenecen a registros inmutables de fill/cierre.

## 7. Reservas y concurrencia

Todas las operaciones que afecten saldo, reservas, órdenes o posiciones deben adquirir bloqueos en un orden uniforme:

1. cartera;
2. orden (si aplica);
3. reserva;
4. posición;
5. insertar fills, asientos y auditoría.

La apertura de una orden no ejecutada reserva fondos/exposición, pero no crea una posición. La ejecución convierte la reserva en movimiento contable y posición dentro de una transacción. Cancelación, rechazo, expiración y fill deben competir por la misma reserva y solo una transición puede consumirla/liberarla.

La capacidad de exposición debe derivarse de posiciones y reservas activas; nunca de datos enviados por el cliente. Las pruebas PostgreSQL deben cubrir dos órdenes simultáneas que compiten por el mismo efectivo/exposición y carrera entre fill y cancelación.

## 8. Precio, costes y valoración

- Apertura LONG: referencia de compra ask; salida LONG: referencia de venta bid.
- Cotización debe ser fresca, válida y estar ligada a un evento fuente persistido.
- Registrar precio solicitado, precio simulado de fill, bid/ask de origen, timestamp, slippage aplicado y versión de la política de costes.
- Las comisiones se obtienen de configuración interna versionada, no del payload del usuario.
- Sin cotización fresca, reglas de mercado o política de costes aprobada: no fill.
- Los filtros `tickSize`, `stepSize` y `minNotional` deben proceder de reglas verificadas por símbolo; no redondear silenciosamente.
- Equity no realizado debe calcularse por separado del P&L realizado y nunca crear asientos de efectivo.

## 9. Reconciliación obligatoria

La conciliación debe verificar al menos:

1. Efectivo disponible = suma del libro contable.
2. Ningún asiento de trading duplicado por fill/clave idempotente.
3. Cada fill de entrada corresponde a una posición o a una asignación de posición válida.
4. Cada fill de salida no supera la cantidad abierta previa.
5. Cantidad abierta = cantidad de entrada - suma de cantidades de salida.
6. Comisiones asignadas + pendientes = comisiones de entrada/salida registradas.
7. P&L realizado guardado = cálculo reproducido desde fills y comisiones.
8. Reservas activas corresponden a órdenes pendientes y no se liberan/consumen dos veces.
9. Efectivo disponible no es negativo y retiros respetan reservas.
10. No se puede borrar una posición/fill con historial contable asociado.

La conciliación debe ser de solo lectura y devolver discrepancias concretas; no reparar automáticamente.

## 10. Pruebas de aceptación antes de fills

- Apertura LONG: débito de notional y comisión exactos.
- Cierre LONG con ganancia, pérdida y break-even.
- Comisión de entrada/salida incluida correctamente en P&L neto.
- Cierre parcial, si se soporta, con asignación proporcional exacta.
- Rechazo de cierre superior a cantidad abierta.
- Cotización ausente, stale, futura o inválida: sin fill ni asiento.
- Repetición del mismo evento: un solo fill y un solo conjunto de asientos.
- Fallo entre escrituras: rollback completo.
- Dos aperturas concurrentes no pueden gastar el mismo efectivo ni superar límites.
- Carrera fill/cancelación: una sola transición válida.
- Retiro no puede gastar efectivo reservado.
- SHORT se bloquea mientras no exista modelo de margen separado.
- Reconciliación correcta y detección de asientos/fills inconsistentes.
- Migraciones y suite completa en SQLite y PostgreSQL 16.

## 11. Secuencia de implementación propuesta

1. Aprobar explícitamente el alcance LONG Spot y mantener SHORT bloqueado.
2. Diseñar migraciones de fills, reservas, campos contables y tipos de ledger.
3. Implementar servicios transaccionales de apertura/cierre paper sin conectar el motor.
4. Implementar equity/valoración y adaptar el servicio de riesgo para no confundir efectivo con equity.
5. Ampliar conciliación contable y pruebas de fallos/concurrencia PostgreSQL.
6. Solo después, diseñar la conexión entre evaluación de órdenes y fills simulados en una entrega separada.

**Criterio de salida:** no declarar lista la contabilidad hasta que las invariantes anteriores estén implementadas, auditables y superen CI SQLite/PostgreSQL. Este documento es diseño, no implementación ni autorización de ejecución.
