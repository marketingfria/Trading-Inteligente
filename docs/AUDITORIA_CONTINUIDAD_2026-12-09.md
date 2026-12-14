# Auditoría de continuidad — Trading Inteligente

**Fecha:** 2026-12-09  
**Rama auditada:** `feature/platform-neutral-domain-contracts`  
**Estado de auditoría:** revisión de árboles, ramas, PR, documentación y código Android completada; CI de las correcciones lanzado y pendiente al momento de registrar esta versión.  
**Alcance:** detectar pérdida de archivos/capacidades, regresiones al cambiar de rama, documentación contradictoria y pruebas cuyo alcance se haya reducido.

## 1. Conclusión ejecutiva

**No se ha encontrado pérdida de archivos de proyecto entre las ramas históricas revisadas y la rama actual.** Se compararon los árboles de `main`, `feature/shared-python-persistence-runtime`, `feature/paper-execution-orchestration`, `feature/market-data-health-monitoring`, `feature/android-runtime-dependency-probe`, `fix/android-persistence-fingerprint`, `docs/android-autonomous-runtime-architecture` y `feature/platform-neutral-domain-contracts`.

La rama actual contiene todas las rutas de archivos que aparecen en las demás ramas comparadas. Esto prueba conservación de archivos, no que todos los cambios estén fusionados en `main` ni que todas las funciones estén integradas/operativas.

**Sí se encontraron regresiones y desactualizaciones:**
- La versión Android actual había pasado el probe Python al hilo principal de interfaz, en vez de ejecutarlo en segundo plano.
- La interfaz no mostraba el resultado individual de SQLAlchemy/SQLite, aunque Python sí lo calculaba.
- El probe anti-repetición había dejado de comprobar la reutilización de una identidad guardada por un proceso anterior; solo repetía el mismo registro dentro de una ejecución.
- Varios documentos describían estados antiguos de Android y de los contratos portables.

Las tres primeras regresiones se corrigieron en la rama auditada. También se actualizaron las guías afectadas. Se añadió una prueba host en `engine/tests/test_android_smoke.py` que ejecuta el probe dos veces con IDs de proceso distintos y exige persistencia/anti-replay entre ambas ejecuciones. La compilación/CI de ese último cambio sigue pendiente.

## 2. Estado de ramas e integración

Ramas existentes al auditar:

- `main`: `19c868304c605d3f8332c7f59e55a62f27251eff`
- `feature/platform-neutral-domain-contracts`: rama de trabajo auditada.
- `feature/shared-python-persistence-runtime`: runtime compartido.
- `feature/paper-execution-orchestration`: diseño y servicios de ejecución PAPER.
- `feature/market-data-health-monitoring`: mercado, ingestión y controles PAPER.
- `feature/android-runtime-dependency-probe`: diagnóstico Android previo.
- `fix/android-persistence-fingerprint`: pruebas de persistencia Android.
- `docs/android-autonomous-runtime-architecture`: diseño Android/VPS.

PRs encontrados:
- PR #1: abierto, draft, base `main`.
- PR #2: abierto, draft, base `feature/shared-python-persistence-runtime`.
- PR #3: abierto, draft, base `feature/shared-python-persistence-runtime`.

No se fusionó ningún PR durante la auditoría. La rama `main` tiene una historia y un árbol más pequeños: 64 archivos frente a 215 en la rama auditada en el momento de la comparación. Por ello, **el trabajo de las ramas sigue sin estar consolidado en `main`**. No equivale a pérdida, pero sí es un riesgo de integración si se olvida cuál rama contiene cada entrega.

La rama actual está dos commits detrás de `main` por una secuencia que añadió y luego eliminó de `main` el archivo `engine/tests/test_walk_forward.py`. Ese test permanece en la rama de trabajo. No se encontró una función de producto perdida por esa diferencia.

## 3. Qué se conservó

La rama auditada conserva las rutas y componentes principales revisados:

- Migraciones Alembic hasta `0021_paper_execution_records.py`.
- Servicios de mercado, histórico OHLCV, salud del feed, reglas Binance Spot, costes, reservas y evaluación de órdenes PAPER.
- Runtime de persistencia aislado y composición de servicios mediante `create_database_runtime()` y `create_application_runtime()`.
- Pruebas de aislamiento y persistencia de runtimes.
- Motor Python, backtesting, walk-forward, manifiestos de fuente, claves confiables y protección anti-replay.
- Prototipo Android Kotlin + Chaquopy, probe Python y requisitos Android.
- Contratos portables `CreatePaperOrder`, `RiskCheck` y `CreateVirtualPortfolio`, sus adaptadores y pruebas de compatibilidad.

No se encontró un archivo exclusivo de las ramas comparadas que falte en el árbol de la rama auditada.

## 4. Cambios de ramas que no deben confundirse con pérdida

### PR #2 y el runtime compartido en Android

La rama `feature/android-runtime-dependency-probe` contenía un probe que intentaba importar y ejecutar `create_application_runtime()`, DTOs Pydantic y servicios backend desde Chaquopy. También añadió Pydantic v2 a los requisitos Android como experimento. Esa dependencia falló por `pydantic-core`, que no tenía un wheel compatible para el entorno Android/Chaquopy.

La rama actual quitó Pydantic del paquete Android y reemplazó esa comprobación por contratos portables basados en biblioteca estándar. El runtime compartido y sus servicios siguen en el repositorio y pasan sus pruebas de backend; **la prueba de integración completa de esos servicios dentro del APK quedó diferida**, no se debe describir como función Android que ya hubiera quedado operativa.

### Identificador y firma de APK

El paquete de diagnóstico cambió de `.test2` a `.test3` para instalar en paralelo sin borrar los datos de la instalación anterior cuando la firma de debug dejó de coincidir. Es una separación deliberada, no pérdida del motor ni de datos. No desinstalar `.test2` para instalar `.test3`.

### SQLAlchemy

`SQLAlchemy==2.0.59` está presente de nuevo en `engine/requirements-android.txt`. Su ausencia en una compilación anterior redujo el APK y dejó fuera el ORM. La dependencia y la prueba de SQLAlchemy/SQLite fueron restauradas; la validación real en teléfono todavía depende de ejecutar el APK.

## 5. Regresiones encontradas y correcciones aplicadas

| Hallazgo | Efecto | Corrección en rama auditada |
|---|---|---|
| Probe ejecutado en hilo principal | La interfaz podía quedarse bloqueada durante importaciones Python, criptografía y SQLite. | Restaurado executor de un solo hilo, desactivación temporal del botón y actualización de UI en hilo principal. |
| Resultado SQLAlchemy no visible | La prueba podía ejecutarse pero el usuario no veía su estado individual. | Añadido `SQLAlchemy SQLite` al resultado mostrado. |
| Anti-replay solo duplicaba el manifiesto dentro de la misma ejecución | No probaba rechazo de una identidad almacenada por un proceso anterior. | El probe consulta un recibo persistido, vuelve a reclamar su identidad y exige rechazo; luego guarda la identidad nueva. |
| README Android no describía contratos ni ORM y listaba solo un ABI | Instrucciones y alcance de prueba desactualizados. | README actualizado con ambas ABI, pruebas actuales y limitaciones reales. |
| Documentación de contratos decía que los adaptadores aún no existían | Contradicción con `backend/app/adapters/domain_contracts.py` y sus tests. | Documento actualizado; se aclara que adaptadores existen pero no migran aún los servicios transaccionales. |
| Arquitectura decía que no existía APK/módulo Android | Estado documental incorrecto. | Se aclara que hay prototipo y APK de diagnóstico, pero no Foreground Service ni ciclo PAPER autónomo. |
| Estado de implementación afirmaba que Android no existía | Snapshot histórico podía confundirse con estado vigente. | Marcado como snapshot histórico y actualizado el estado de Android. |
| Workflow decía que la build era ARM64 aunque Gradle incluye ARM64 y ARMv7 | Nombre del paso incorrecto. | Nombre del paso actualizado. |
| Informe de estructura inicial afirmaba que no existía código Android/backend/engine | Una revisión histórica podía confundirse con el estado presente. | Marcado como informe histórico y enlazado a la bitácora vigente. |

## 6. Funciones que siguen pendientes — no son pérdidas

Estas capacidades no están integradas/terminadas y no deben darse por hechas:

1. Foreground Service Android con notificación persistente y ciclo de vida robusto.
2. Conexión del runtime compartido de cartera/riesgo/PAPER al proceso Android.
3. Separación de DTO Pydantic del núcleo transaccional para poder probar servicios backend en Chaquopy sin Pydantic/FastAPI.
4. Flujo PAPER completo de principio a fin: política de riesgo aprobada, quote fresca, validación de reglas, reserva, matching, fills, ledger, posiciones, P&L y conciliación atómica.
5. Conexión real verificada al feed público Binance; el feed continúa opt-in y no se debe asumir que la red del dispositivo está validada.
6. Pruebas físicas de instalación, cierre forzado, reinicio del teléfono, batería, memoria y recuperación.
7. Despliegue permanente/VPS; no se ha contratado ni configurado infraestructura de producción.
8. Estrategias validadas fuera de muestra; no hay promesa de rentabilidad.
9. Operativa real, credenciales privadas y órdenes reales: fuera de alcance y deshabilitadas.

## 7. Seguridad y decisiones que se mantienen

- PAPER únicamente.
- Sin claves privadas Binance ni órdenes reales.
- No fusionar PRs ni cambiar la base de las ramas sin autorización.
- No activar entradas sin política de riesgo aprobada y controles completos.
- Pause bloquea nuevas entradas; Stop detiene el ciclo; Emergency bloquea nuevas entradas y conserva posiciones/evidencia sin liquidarlas automáticamente.
- No aplicar límites provisionales de 1% riesgo / 10% exposición como políticas aprobadas.
- No repetir pruebas de teléfono ya confirmadas salvo que una modificación las afecte.

## 8. CI y validación posterior

Para el commit `08fd396cb9e3972d6d17b103038e1e905fa92685`, CI terminó correctamente:
- Android run: [48217271757](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217271757) — `success`.
- Python run: [48217271823](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217271823) — `success`.

Después se añadió la comprobación de que el recibo anti-replay persistido conserva su clave pública confiable y un test host de dos procesos. Para el commit `2cbc2ccef43048b14e879dd09fcbe5ddee552f19`, ambos CI terminaron correctamente:
- Android run: [48217747905](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217747905) — `success`.
- Python run: [48217747949](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217747949) — `success`.

El run Android publicó el artefacto ID `16242794523` (ZIP de 26,344,303 bytes; SHA-256 `81f6bd50d1f63a52319ea80d0701c8d2b629f29ec74c43fccb577fed013ebe10`). El APK extraído pesa 39,958,117 bytes y su SHA-256 es `7a5647e1c035ddc0d71b3ff250cc1fd6f357ce250be779f7f33e16222a996ca8`. La inspección del APK confirmó `classes.dex`, CPython 3.11 y bibliotecas nativas para `arm64-v8a` y `armeabi-v7a`. El build.gradle de la rama configura el paquete paralelo `.test3` y la versión `0.1.2-diagnostic`. La instalación y prueba en el teléfono todavía no están verificadas.

Un run intermedio [48217260980](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217260980) falló al resolver el plugin de Chaquopy desde los repositorios Gradle, antes de compilar el código. Los runs posteriores terminaron correctamente; ese fallo intermedio no fue una regresión del código.

## 9. Próximo paso recomendado

1. Confirmar CI Android y Python para el último commit de la rama auditada.
2. Descargar e inspeccionar el APK del run Android correcto; verificar paquete `.test3`, versionName, ABIs, firma, tamaño y SHA-256.
3. Entregar la APK solo después de verificar el artefacto.
4. En el teléfono, comprobar los resultados nuevos del probe. No repetir pruebas anteriores que ya se confirmaron, excepto las afectadas por estos cambios.
5. Después, abordar la separación de DTOs del runtime para integrar los servicios compartidos en Android; no implementar todavía un ciclo PAPER autónomo.

---

**Resultado de auditoría:** no se detecta pérdida de archivos entre ramas. Sí había regresiones de diagnóstico Android y documentación obsoleta; las correcciones están aplicadas y esperan validación CI. El mayor riesgo actual es de integración: las entregas están repartidas entre ramas y los PR siguen sin fusionarse.
