# Trading Inteligente — Registro de continuidad: rollback de cancelación

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- Commit de prueba: `2084c64d2353b5794d32ed87f38589d45589b2a2`.
- Archivo: `backend/tests/test_paper_order_service.py`.
- Prueba: `test_cancel_paper_order_rolls_back_if_failure_occurs_after_execution_event_insert`.
- Escenario: se inyecta una excepción tras el primer flush de `PaperOrderService.cancel()`, después de insertar el evento de ejecución CANCELLED y antes de completar la actualización del lifecycle, orden y auditoría.
- Aserciones: la orden permanece `AWAITING_PRICE`, `cancelled_at` permanece NULL, el lifecycle permanece `AWAITING_PRICE` versión 1, no queda evento de ejecución de cancelación y el único evento de orden sigue siendo `CREATED`.
- CI exacto: [run 48428352130](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48428352130), workflow `Python checks`, `completed / success`, sobre el SHA exacto `2084c64d2353b5794d32ed87f38589d45589b2a2`.
- Job `tests`: success. Pasaron migraciones SQLite/PostgreSQL, configuración Docker Compose, build de imagen, runtime smoke tests, suite contra PostgreSQL y validación del bundle de backup.
- Interpretación: la cancelación es atómica ante el fallo inyectado. No se modificó lógica de producción.
- Límites sin cambios: PAPER solamente; riesgo `NOT_APPROVED`; evaluación read-only; sin fill applier, matching, ciclo automático, órdenes reales, claves privadas ni dinero real. No se tocaron Android/Kotlin/APK ni migraciones.
- Registro previo relacionado: `docs/REGISTRO_ROLLBACK_RESERVA_2026-12-09.md`, prueba de rollback de creación de reserva, commit de prueba `dc4c7962c303f721b5ee55bb8d490cc643d0c6e9`, CI run `48427678336` success.
- Próximo trabajo: ampliar pruebas de fallo inducido en ledger/posiciones y revisar atomicidad de escrituras compuestas antes de cualquier fill applier. No implementar ejecución mientras la política de riesgo versionada y las relaciones fill-ledger-inventario sigan pendientes.
