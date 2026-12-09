# Diseño de política de riesgo persistente para PAPER Spot

## Estado de este documento

Diseño técnico previo a implementación. No crea una política activa, no aprueba parámetros y no autoriza ejecución. La ejecución PAPER y real permanecen bloqueadas.

## Hallazgo que motiva el diseño

La evaluación PAPER actual es de solo lectura y falla de forma cerrada cuando no existe una política de riesgo aprobada. El servicio de riesgo actual produce resultados `INFORMATIONAL_ONLY`; las constantes informativas de 1 % de riesgo y 10 % de exposición no son parámetros aprobados. No existe todavía una entidad persistente/versionada de política de riesgo ni un vínculo de su versión con evaluaciones y reservas.

Las políticas de costes y reglas de mercado existentes aportan patrones útiles: borrador, aprobación, retiro, versión, responsable/motivo, constraints de base de datos, inmutabilidad y unicidad de la versión aprobada.

## Alcance de la primera política

La primera implementación debe limitarse a PAPER Spot LONG USDT LIMIT, sin habilitar el ejecutor.

La política será específica para una cartera virtual y un símbolo Spot USDT. No se debe reutilizar una aprobación de otra cartera o mercado. La primera versión debe contener únicamente límites que el sistema ya puede calcular y comprobar correctamente:

- `max_risk_percent`: pérdida planificada máxima como porcentaje del equity vigente de la cartera, calculada desde la entrada hasta el stop e incluyendo los costes estimados disponibles.
- `max_exposure_percent`: exposición agregada máxima como porcentaje del equity vigente, considerando posiciones y reservas relevantes sin doble contabilización.

Ambos valores son obligatorios, positivos, finitos y dentro de un rango técnico validado. No deben tener defaults operativos. Las cifras actuales 1 % y 10 % no se copian como defaults ni se aprueban automáticamente. La creación de un borrador exige que un operador configure expresamente los valores en una futura interfaz autorizada.

No incluir en esta primera versión límites diarios, apalancamiento, SHORT, derivados ni parámetros que el runtime actual no pueda medir de forma fiable.

## Entidad propuesta

Tabla nueva `paper_risk_policies`:

- `id`: UUID/string único.
- `portfolio_id`: FK restrictiva a la cartera virtual.
- `symbol`, `quote_currency`: mercado exacto; quote restringida a USDT.
- `version`: entero positivo, único por cartera y mercado.
- `max_risk_percent`, `max_exposure_percent`: Decimal/Numeric, sin valores predeterminados.
- `status`: DRAFT, APPROVED o RETIRED.
- `created_at`, `approved_at`, `approved_by`, `approval_reason`.

Constraints:
- porcentajes finitos y dentro del rango técnico definido por el dominio; nunca cero, negativos, NaN o infinitos.
- versión positiva y única por cartera/mercado.
- aprobación auditada: DRAFT no tiene datos de aprobación; APPROVED/RETIRED conserva responsable, motivo y fecha.
- índice único parcial para una sola política APPROVED por cartera y mercado.
- triggers SQLite y PostgreSQL para impedir modificar o borrar políticas, permitiendo solo DRAFT→APPROVED y APPROVED→RETIRED sin cambiar sus parámetros ni metadatos originales.
- no permitir RETIRED→APPROVED ni editar una política aprobada para “actualizarla”; crear una versión nueva.

## Servicio y autorización

Crear un servicio análogo a `PaperCostPolicyApprovalService`, con creación de borradores, aprobación, consulta de política activa y retiro controlado.

Importante: los servicios de aprobación existentes reciben `approved_by` como texto y son operaciones internas de confianza. Eso no demuestra la identidad del operador. La primera implementación de riesgo no debe exponer un endpoint público que permita al cliente enviar libremente `approved_by` o aprobar sus propios parámetros.

La aprobación desde interfaz queda pendiente hasta implementar identidad autenticada, autorización explícita de rol/permisos, registro del actor obtenido del contexto autenticado y protección contra autoaprobación si el modelo de roles futuro lo exige. No simular autenticación ni usar un nombre fijo como sustituto. Mientras no exista esa frontera segura, la política no puede considerarse operativamente aprobada para ejecutar.

## Integración y snapshots

1. El evaluador pre-trade consulta la política exacta por cartera y símbolo.
2. Ausencia, estado distinto de APPROVED, mercado/cartera no coincidente o inconsistencia de versiones produce bloqueo.
3. La evaluación guarda un snapshot inmutable de `risk_policy_id`, versión, límites, equity usado, riesgo monetario estimado, exposición existente/propuesta y resultado de cada límite.
4. La reserva de efectivo vuelve a leer la política bajo el mismo control transaccional/locks usados para cartera y orden; comprueba que sigue APPROVED y que la versión coincide con la evaluación aceptada.
5. La reserva guarda FK y snapshot de la política, sin que reservar equivalga a ejecutar.
6. Antes de cualquier futuro fill, el ejecutor tendrá que volver a comprobar la versión vigente y los límites bajo locks; una política retirada, sustituida o no coincidente bloquea.
7. No borrar ni alterar snapshots históricos al retirar una política.

La primera entrega de integración solo puede producir decisiones auditadas y snapshots. Debe mantener siempre `execution_authorized=false`, `fills_created=false`, `positions_changed=false` y `ledger_changed=false`.

## Pruebas obligatorias

- sin política; DRAFT; RETIRED; mercado o cartera incorrectos: bloquear.
- valores ausentes, cero, negativos, excesivos, no finitos o precisión inválida: rechazar.
- versión inicial, siguiente versión, unicidad y concurrencia al crear borradores.
- aprobación conserva actor, fecha y motivo; idempotencia de reintento solo para la misma aprobación.
- no aprobar política inválida; no reaprobar RETIRED.
- impedir modificación de parámetros aprobados y borrado en SQLite y PostgreSQL.
- aprobar una nueva versión retira la anterior de forma atómica; nunca dos APPROVED simultáneas.
- evaluación captura exactamente la versión y los datos usados; cambio de política durante evaluación invalida el resultado.
- reserva exige coincidencia con snapshot de evaluación y vuelve a comprobar estado/versión bajo locks.
- concurrencia entre aprobación/retiro, evaluación y reserva; claves idempotentes y constraints.
- no hay fills, movimientos de ledger ni cambios de posición por crear/aprobar/evaluar/reservar.
- todos los casos no autorizados permanecen fail-closed.

## Secuencia de implementación

1. Revisar el esquema de cartera, las consultas de equity/exposición y el cálculo de costes para definir fórmulas sin doble contabilización.
2. Añadir modelo, migración reversible y constraints/immutability para SQLite y PostgreSQL.
3. Añadir servicio y pruebas unitarias/integridad equivalentes a las políticas existentes.
4. Añadir snapshot de política a evaluación y reserva, con tests transaccionales y de concurrencia.
5. Ejecutar CI en el SHA exacto y revisar anotaciones.
6. Mantener el ejecutor y el fill applier fuera de alcance hasta que la autenticación/aprobación segura y las pruebas de integración estén completas.

## Decisión de seguridad

No activar ejecución por el mero hecho de que exista una política APPROVED en la base de datos. La identidad/autorización del aprobador es un requisito independiente. La reserva no es autorización de ejecución. La prueba Android actual no se repite ni se cambia en esta etapa porque este trabajo es backend/documentación y no modifica el paquete Android.


## Auditoría contable previa a implementar la política — 2026-12-09

La inspección de `risk_service.py`, `paper_position_service.py`, `portfolio_service.py`, `paper_cash_estimate_service.py` y `paper_cash_reservation_service.py` detectó límites importantes que condicionan la fórmula definitiva:

1. **El valor llamado equity hoy es saldo neto del ledger.** `RiskAssessmentService.assess()` y `PaperPositionService.open_position()` suman los asientos de `ledger_entries`. No incorporan valoración a mercado de activos abiertos, PnL no realizado ni una conciliación de efectivo invertido. Por tanto, es saldo contable de efectivo, no equity total de una cartera Spot con posiciones.
2. **La exposición actual es nominal histórico de posiciones abiertas.** Se suma `PaperPositionModel.notional_usdt`, calculado al abrir como cantidad × precio de entrada. No se revalúa con cotización vigente. No debe presentarse como exposición marcada a mercado.
3. **Las reservas activas sí reducen efectivo disponible**, usando `amount = notional + fee_allowance + slippage_allowance`. La validación contable confirma que reservas no superen el ledger. Sin embargo, el cálculo de exposición de riesgo no agrega el nominal de órdenes LIMIT pendientes con reservas activas. La futura política debe contar el nominal pendiente como exposición comprometida, sin sumar las provisiones de comisiones/slippage como nominal de activo.
4. **Las posiciones internas no liquidan efectivo.** `PaperPositionService.open_position()` registra una posición y auditoría, pero no genera asiento de ledger ni consume una reserva. Es una guarda/registro interno, no una operación PAPER ejecutada y contabilizada. No se debe tratar ese flujo como prueba de ciclo completo de cartera.
5. **No existe aún un modelo contable integrado de fills.** No se debe implementar un ejecutor o calcular equity total como si los fills, comisiones, activos base y PnL ya estuvieran contabilizados.

### Consecuencia de diseño

No es correcto aprobar todavía una fórmula de `equity total` para una cartera Spot. Antes se necesita definir e implementar, con pruebas, una fuente coherente de valoración:

- efectivo USDT conciliado;
- activos base mantenidos por símbolo, derivados exclusivamente de fills contabilizados;
- cotización verificable y suficientemente reciente para valorar cada activo;
- PnL realizado/no realizado y comisiones contabilizadas sin duplicarlas;
- conciliación entre ledger, reservas, órdenes, fills y posiciones.

Hasta entonces, cualquier cálculo de riesgo puede etiquetar explícitamente `ledger_cash` y `committed_exposure` como métricas parciales/informativas, pero no debe llamarlas equity ni autorizar ejecución. Las reservas activas deben entrar en exposición comprometida; al convertirse en fills, la transición debe ser atómica para no contar simultáneamente la misma orden como reserva y posición.

### Decisión

Se pausa la implementación del modelo de política de riesgo hasta completar el diseño contable de cartera y exposición. Crear una tabla de política antes de resolver el denominador de riesgo y la exposición comprometida consolidaría una fórmula potencialmente incorrecta. No se modifica código de ejecución ni se habilita ninguna operación.
