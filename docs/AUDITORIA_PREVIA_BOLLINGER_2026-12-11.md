# Auditoría previa de Bollinger Bands — Trading Inteligente

**Fecha:** 2026-12-11  
**Rama:** `feature/platform-neutral-domain-contracts`  
**Estado:** auditoría de integración y especificación propuesta; todavía no se modifica código productivo.

## 1. Estado de partida verificado

- La adquisición `fetch_public_ohlcv` obtiene únicamente velas cerradas y acepta entre 34 y 500 observaciones. El parser valida OHLCV como `Decimal`, continuidad temporal y ausencia de gaps.
- `technical_indicators.py` centraliza RSI, EMA, MACD, ATR y ADX; usa `Decimal` y devuelve campos de indicadores en texto decimal. El resultado prohíbe recomendaciones y mantiene `strategy_evaluation_enabled=False` y `execution_authorized=False`.
- El almacén `SQLiteTechnicalAnalysisStore` valida un conjunto de campos requeridos y opcionales, persiste en `market_analysis_latest` y rechaza análisis que incluyan recomendaciones o autorización.
- SQLite local está en versión 10. Las migraciones anteriores son secuenciales e inmutables; una ampliación de Bollinger requiere migración aditiva v11, sin modificar v1–v10.
- El snapshot coordinado recupera el análisis a través de `SQLiteTechnicalAnalysisStore.snapshot(connection=...)`, usando la misma conexión de solo lectura y transacción. Por tanto, al añadir campos al SELECT del almacén, no hace falta una consulta independiente en `local_snapshot.py`.
- Android presenta indicadores desde `renderTechnicalAnalysis()`. La adquisición ya solicita 500 velas; no es necesario ampliar el límite para una ventana Bollinger de 20.
- No se encontraron campos Bollinger en cálculo, persistencia o UI.

## 2. Especificación recomendada para el primer incremento

Para evitar ambigüedades entre implementaciones:

- Ventana: 20 cierres consecutivos de velas cerradas.
- Precio de entrada: `close` de cada vela.
- Banda central: media aritmética simple (SMA20) de los últimos 20 cierres.
- Desviación: desviación estándar poblacional de esos mismos 20 cierres (divisor 20), no desviación muestral (divisor 19).
- Multiplicador: 2.
- Banda superior: SMA20 + 2 × desviación estándar.
- Banda inferior: SMA20 − 2 × desviación estándar.
- Calentamiento: los tres valores son NULL con 19 velas y se calculan desde la vela 20.
- Serie plana: desviación cero; las tres bandas coinciden con la SMA. No generar error ni inventar anchura.
- Aritmética: Decimal de extremo a extremo; raíz cuadrada Decimal; precisión de cálculo explícita y local para no depender de cambios globales del contexto decimal. No convertir a float.
- Persistir solo las tres bandas en este primer paso: `bollinger_middle_20`, `bollinger_upper_20_2`, `bollinger_lower_20_2`. No añadir todavía %B, bandwidth, alertas ni reglas de cruce.
- La UI debe distinguir NULL por calentamiento de campos ausentes en análisis históricos migrados, siguiendo el tratamiento que ya existe para ADX.
- El indicador es descriptivo. No debe producir recomendaciones, señales ni cambiar el estado de estrategia/ejecución.

## 3. Cambios coordinados previstos si se aprueba esta especificación técnica

1. Cálculo puro en `technical_indicators.py`, sin llamadas de red ni persistencia.
2. Pruebas de límite 19/20, serie constante, dataset determinista conocido, bandas simétricas respecto a SMA y estabilidad ante cambios del contexto decimal global.
3. Almacén: validación de los tres campos como opcionales, finitos y coherentes (inferior ≤ central ≤ superior); persistencia y reapertura.
4. Migración SQLite v11 aditiva con tres columnas TEXT nullable. Pruebas de actualización v10→v11 y v8→v11 conservando todos los indicadores anteriores.
5. Prueba de recorrido completo cálculo→SQLite→snapshot read-only.
6. Android: mostrar las tres bandas y distinguir calentamiento de análisis histórico sin esos campos.
7. Actualizar diagnóstico, tests de esquema/migraciones y documentación de continuidad. Ejecutar Python CI y Android ARM64/ARMv7 sobre el mismo commit.

## 4. Riesgos y controles

- Confundir desviación poblacional con muestral cambia las bandas: se fija divisor 20.
- Usar velas abiertas o saltar intervalos invalida la ventana: se reutiliza el dataset OHLCV ya validado y continuo.
- Desviación cero es un caso válido, no una excepción.
- Los valores de bandas deben ser positivos/consistentes con el precio; el almacén debe validar finitud y orden, sin aceptar datos corruptos.
- No utilizar Bollinger como señal de reversión automática. Las bandas pueden expandirse durante tendencias fuertes y el simple contacto no implica giro.
- No ampliar simultáneamente a VWAP, clasificación de régimen, estrategias o backtesting.

## 5. Siguiente paso

Implementar únicamente el cálculo Bollinger(20, 2) con su suite unitaria y después integrar migración, almacén, snapshot y UI como un solo incremento coordinado. Mantener el sistema en PAPER informativo, sin señales ni ejecución.
