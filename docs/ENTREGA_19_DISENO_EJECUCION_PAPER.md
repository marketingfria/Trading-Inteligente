# Entrega 19 — diseño de orquestación y ejecución PAPER

**Estado:** diseño técnico; no habilita ejecución ni cambia el comportamiento actual.  
**Base:** `feature/market-data-health-monitoring` en `bf51f5e2d7fa51e4a2bc5bce441651a779609598`.  
**Objetivo:** definir el contrato que conectará datos de mercado, evaluación de riesgo, reservas y ejecución simulada sin introducir una ruta hacia órdenes reales.

## 1. Hallazgos de la auditoría

La rama base ya contiene:
- `PaperOrderService`: crea intenciones `AWAITING_PRICE` y las cancela; devuelve `risk_decision=NOT_EVALUATED`.
- `PaperCashReservationService`: reserva efectivo para el alcance limitado de órdenes `LIMIT LONG USDT`, con políticas de costes y reglas de mercado aprobadas, snapshots inmutables e idempotencia.
- `PaperTradingRuleValidator`: valida tick, step, límites de cantidad y nominal; el filtro porcentual requiere evidencia adicional.
- `RiskAssessmentService`: cálculo informativo. No es una autorización de ejecución.
- `PaperPositionService`: apertura/cierre interna protegida por transacción, pero todavía no está conectada a fills ni al motor.
- `TradingEngine`: solo devuelve un snapshot inicial `STOPPED`; no consume cotizaciones ni genera órdenes.
- La API no expone todavía rutas de órdenes, reservas ni ejecución.

Por tanto, no se debe conectar el motor directamente a `PaperOrderService.create()` y considerar la orden ejecutable: el servicio crea una intención, no una aprobación.

## 2. Alcance inicial deliberadamente limitado

La primera versión ejecutable seguirá estas restricciones:
- Solo PAPER, Spot, LONG y pares cotizados en USDT.
- Solo órdenes LIMIT para el primer ciclo de matching.
- Ningún secreto, clave privada, endpoint de trading ni orden real de Binance.
- Ningún SHORT, apalancamiento, margen, futuros, préstamo ni venta en corto.
- MARKET queda bloqueado hasta definir un contrato de precio ejecutable y controles específicos.
- Ningún fill si faltan una política de riesgo explícitamente aprobada, una política de costes aprobada, reglas de mercado vigentes y cotización válida.
- Los porcentajes históricos provisionales (1% de riesgo y 10% de exposición) no se convierten en límites operativos por defecto. La ausencia de política aprobada debe bloquear nuevas entradas.

## 3. Flujo transaccional propuesto

1. **Crear intención:** persistir la orden con clave idempotente. Estado inicial no ejecutable.
2. **Validar elegibilidad:** confirmar cartera, símbolo, lado, tipo, cantidad, precio límite, estado y moneda.
3. **Validar mercado:** comprobar conexión, frescura, secuencia/tiempo de la cotización, bid/ask coherentes y símbolo exacto. No usar precios enviados por el cliente.
4. **Validar reglas:** verificar tick/step, límites, nominal mínimo y filtros dinámicos aplicables. Si un filtro requerido no puede calcularse, rechazar de forma cerrada.
5. **Evaluar riesgo:** invocar un guard transaccional central que lea equity, reservas y exposición desde la base de datos. El cálculo informativo existente no es suficiente.
6. **Reservar:** inmovilizar efectivo y costes estimados de forma atómica; no permitir doble reserva ni saldo disponible negativo.
7. **Matching:** comparar la orden LIMIT LONG con el lado ejecutable de la cotización (ask), aplicando la política de precio y protección contra cotizaciones obsoletas. No usar el último precio como sustituto del ask.
8. **Crear fill:** insertar fill, evento, cambios de reserva y actualización contable/posición en una transacción idempotente. Si el fill es parcial, conservar el remanente y su reserva.
9. **Conciliar:** verificar invariantes de ledger, reservas, órdenes, fills, posiciones, comisiones y efectivo disponible.
10. **Auditar:** registrar fuente y timestamps de cotización, regla y política versionadas, decisión de riesgo, cantidades, precio, coste y motivo de rechazo/ejecución.

## 4. Máquina de estados que debe implementarse

Estados de orden propuestos:
- `AWAITING_VALIDATION`: intención recibida; no ejecutable.
- `REJECTED`: validación o riesgo rechazados; terminal.
- `OPEN`: validada y reservada; esperando precio elegible.
- `PARTIALLY_FILLED`: existe al menos un fill y queda cantidad abierta.
- `FILLED`: cantidad completa ejecutada; terminal.
- `CANCELLED`: cancelada; terminal y reserva liberada.
- `EXPIRED`: expiró por política; terminal y reserva liberada.

Transiciones permitidas:
- `AWAITING_VALIDATION -> REJECTED | OPEN | CANCELLED`
- `OPEN -> PARTIALLY_FILLED | FILLED | CANCELLED | EXPIRED`
- `PARTIALLY_FILLED -> PARTIALLY_FILLED | FILLED | CANCELLED | EXPIRED`

No se permiten transiciones desde estados terminales. La cancelación y liberación de la reserva deben ocurrir en la misma transacción. Cada transición debe emitir un evento auditable e idempotente.

## 5. Controles obligatorios

- **Riesgo central:** un solo servicio de autorización; ningún endpoint o worker puede insertar posiciones o fills saltándose el guard.
- **Política aprobada:** límites y parámetros versionados con aprobación autenticada. Hasta disponer de identidad de operador y política aprobada, las entradas permanecen bloqueadas.
- **Concurrencia:** bloquear la cartera como raíz de serialización y luego las filas de orden/reserva; definir un orden único de locks para evitar deadlocks.
- **Idempotencia:** claves únicas para crear, reservar, cancelar y procesar cada evento de mercado/fill; una repetición no duplica efectos.
- **Decimal:** no usar float para precio, cantidad, comisión, nominal o saldos.
- **Fail closed:** cotización ausente/obsoleta, mercado desconectado, regla no aprobada, coste no aprobado, filtro desconocido, estado inconsistente o error de DB => ningún fill.
- **Kill switch:** parada de emergencia bloquea nuevas entradas y matching; conserva posiciones y evidencia, sin liquidarlas automáticamente.
- **Separación:** el paquete del motor no recibe credenciales de exchange ni puede importar clientes de trading privado.

## 6. Secuencia de implementación y pruebas

### 19A — contratos y persistencia
- Definir modelos de fills, eventos de ejecución y estados de orden.
- Migración reversible/compatible para SQLite y PostgreSQL 16.
- Restricciones únicas, claves foráneas, snapshots de reglas/costes y precisión decimal.
- Pruebas de transiciones inválidas, idempotencia y concurrencia.

### 19B — guard de riesgo y reserva
- Crear un servicio de autorización que no confíe en equity, exposición, precio ni costes enviados por el cliente.
- Exigir política de riesgo explícitamente aprobada y autenticada.
- Reutilizar reglas y reservas existentes sin duplicar lógica.
- Probar dos órdenes concurrentes que compiten por el mismo efectivo/exposición.

### 19C — cotización y matching LIMIT
- Definir contrato interno de cotización verificable; no asumir que el feed actual ya lo satisface.
- Validar frescura, bid/ask, símbolo y continuidad.
- Implementar matching conservador LIMIT LONG con fills parciales.
- Probar gaps, desconexión, quote stale, spread inválido, duplicados y cancelación concurrente.

### 19D — contabilidad, API y controles
- Aplicar fills, comisiones, posiciones y reservas de forma atómica.
- Conciliar saldo, reservas, exposición, posición y P&L.
- Exponer endpoints autenticados solo después de pasar pruebas de servicio.
- Integrar pause/stop/emergency-stop y auditoría.
- Ejecutar suite completa en SQLite y PostgreSQL 16 y pruebas de runtime Docker.

## 7. Criterios de aceptación

La entrega no se considera completa hasta que:
1. Ningún fill se crea con riesgo `NOT_EVALUATED`.
2. No existe fill sin cotización validada, política de riesgo aprobada, costes aprobados, reglas vigentes y reserva.
3. Repetir una petición o evento no duplica fill, ledger, posición ni reserva.
4. Dos ejecuciones concurrentes no pueden sobreutilizar el mismo efectivo ni superar la exposición autorizada.
5. La cancelación libera exactamente el remanente reservado y no altera fills ya confirmados.
6. Un error de base de datos revierte todos los efectos de la operación.
7. El kill switch bloquea nuevas ejecuciones y conserva posiciones abiertas.
8. Las pruebas SQLite y PostgreSQL 16 pasan.
9. La configuración y los tests demuestran que no existe ruta de órdenes reales.

## 8. No incluido en esta entrega

- Estrategias rentables o promesas de rendimiento.
- Trading real, API keys privadas o custodia.
- Activación automática del feed en producción.
- Aplicación Android (se abordará después de estabilizar la API).
- Despliegue VPS o servicios de pago.

**Decisión de seguridad:** la primera implementación de matching se limita a LIMIT LONG USDT en PAPER. No se amplía a MARKET/SHORT ni se activa un worker autónomo hasta cerrar y probar los controles anteriores.
