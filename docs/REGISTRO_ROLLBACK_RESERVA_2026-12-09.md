# Trading Inteligente — Registro de continuidad: rollback de reserva

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- Commit de prueba: `dc4c7962c303f721b5ee55bb8d490cc643d0c6e9`.
- Motivo: cubrir explícitamente el rollback integral cuando falla una reserva PAPER después de insertar la fila de reserva.
- Archivo modificado: `backend/tests/test_paper_cash_reservation_service.py`.
- Prueba añadida: `test_reservation_rolls_back_if_failure_occurs_after_reservation_insert`. Inyecta una excepción después del primer flush y verifica que no queden filas en las tablas de reservas, movimientos ni estado lateral, y que la orden conserve lifecycle `AWAITING_PRICE`, versión 1.
- Resultado de CI exacto: [run 48427678336](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48427678336), workflow `Python checks`, `completed / success`, sobre el SHA exacto `dc4c7962c303f721b5ee55bb8d490cc643d0c6e9`.
- Job `tests`: success. Pasaron migraciones SQLite y PostgreSQL, validación Docker Compose, build de imagen, runtime smoke tests, `Run tests against PostgreSQL` y validación del bundle completo de backup.
- Interpretación: se confirmó rollback de la reserva en el escenario inducido. Esta prueba no demuestra todavía rollback inducido de cada escritura intermedia de cartera, ledger, orden y cancelación; esas rutas siguen como cobertura pendiente antes del futuro fill applier.
- No se modificó lógica de producción, migraciones, Android/Kotlin/APK ni políticas. No se conectó el evaluador al runtime ni se habilitó ejecución.
- Seguridad: PAPER sigue sin ejecución autorizada; riesgo `NOT_APPROVED`; sin matching/fill applier, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- PR #3 verificado después del commit: abierto, draft, no fusionado; head `dc4c7962c303f721b5ee55bb8d490cc643d0c6e9`; base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`, sin cambios.
- Limitación documental: el archivo maestro `docs/ESTADO_Y_CONTINUIDAD.md` no se reescribió en este bloque para evitar sustituir su contenido completo con una copia parcial. Este registro separado conserva el resultado exacto y debe incorporarse al historial maestro en la próxima actualización documental controlada.
- Siguiente paso: auditar rollback inducido de cancelación y de los movimientos de ledger/posición donde una escritura intermedia pueda afectar integridad; no implementar fill applier hasta cerrar política de riesgo versionada y vínculos contables/inventario atómicos.
