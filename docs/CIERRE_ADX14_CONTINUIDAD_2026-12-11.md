# Trading Inteligente — Cierre de ADX14 y continuidad (11 dic 2026)

**Rama:** `feature/platform-neutral-domain-contracts`  
**Commit de código validado:** `b927c12df07a34354f135a880e455ec5c7375589`.

## Resultado de CI del commit exacto

- Python checks: [run 48828365026 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48828365026).
- Android prototype checks: [run 48828365022 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48828365022).

Python completó instalación, migración SQLite, migración PostgreSQL, validación de Docker Compose, construcción de imagen, smoke tests del runtime Docker, pruebas contra PostgreSQL y validación del bundle completo de backup. Android completó la compilación del APK debug para ARM64 y ARMv7. Ambos workflows terminaron en SUCCESS sobre el mismo commit.

## Alcance ADX14 verificado en el código

- Cálculo ADX Wilder 14 con aritmética Decimal; expone DI+, DI−, DX y ADX.
- La primera lectura de DI/DX requiere 15 velas; la primera lectura ADX requiere 28 velas cerradas.
- Migración SQLite local aditiva v10; se conservan migraciones anteriores.
- Persistencia, validación de rango y lectura coordinada mediante snapshot.
- UI Android presenta DI+, DI−, DX y ADX; los valores NULL de registros históricos se distinguen del calentamiento.
- Pruebas de límites 27/28 velas, tendencias ascendentes/descendentes, mercado plano, persistencia, snapshot y migraciones v8→v10 y v9→v10.
- Los ajustes del commit `b927c12` actualizaron expectativas de esquema/migración v10 en el smoke probe Android y tests históricos. No se eliminaron ni relajaron validaciones.

## Límites que permanecen

- ADX es un indicador descriptivo; todavía no clasifica el régimen ni habilita un filtro de estrategia.
- No se generan señales de compra/venta ni recomendaciones.
- `strategy_evaluation_enabled=False` y `execution_authorized=False`.
- Solo PAPER informativo. No se crean reservas, fills, posiciones ni movimientos; no hay claves privadas ni órdenes reales.
- No instalar otra APK; no tocar `.test2` ni sus datos.
- PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.

## Siguiente paso técnico

Antes de programar otro indicador, auditar el diseño y los puntos de integración de Bollinger Bands: definición de ventana y desviación estándar poblacional/muestral, aritmética Decimal y precisión, calentamiento, comportamiento con series constantes, persistencia SQLite y presentación Android. Si la especificación no fija esos detalles, documentarlos antes de implementar. Mantener el trabajo separado de VWAP, clasificación de régimen, estrategias y backtesting. No producir señales ni habilitar ejecución.
