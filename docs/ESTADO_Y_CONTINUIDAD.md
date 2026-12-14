# Trading Inteligente — Estado y continuidad

> Documento operativo para retomar el proyecto desde cualquier chat. Es la referencia de continuidad; no sustituye los archivos fuente, los tests ni los resultados de CI.
>
> **Regla de mantenimiento:** actualizar este documento al terminar cada bloque de trabajo que cambie el estado real del proyecto. Registrar solo cambios comprobados. Si no hubo cambios necesarios, anotarlo sin modificar código.

**Última actualización:** 2026-12-11  
**Rama de trabajo documentada:** `feature/platform-neutral-domain-contracts`  
**Última referencia CI verificada:** [Python run 48806391679 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48806391679) y [Android run 48806391719 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48806391719), sobre el commit `940ec4e1943b38f7d815155381a85891f3e24cc2`.
**HEAD de la rama:** consultar GitHub al retomar; no usar hashes históricos de esta cabecera como HEAD vigente.  
**PR asociado:** [#3 — Extract platform-neutral trading domain contracts](https://github.com/marketingfria/Trading-Inteligente/pull/3) (abierto, draft; no fusionado).

## 1. Objetivo y límites de seguridad

Trading Inteligente es un sistema de trading algorítmico para criptomonedas, inicialmente Binance Spot. El desarrollo actual es de infraestructura, compatibilidad y simulación.

- Operación PAPER únicamente; no usar dinero real.
- No conectar claves privadas ni endpoints de órdenes reales de Binance.
- No activar trading real, apalancamiento, margen ni futuros.
- Preservar capital: validar datos, política de riesgo y estado antes de permitir cualquier acción simulada.
- El gestor de riesgo central no puede saltarse. Si falta una política aprobada o evidencia necesaria, bloquear la entrada.
- No inventar límites de riesgo/exposición como si estuvieran aprobados.
- No afirmar que una función está operativa por el mero hecho de compilar.

## 2. Estado actual verificado

### Android / APK de diagnóstico

- La aplicación es un prototipo Android nativo Kotlin + Chaquopy con Python 3.11.
- El paquete de esta compilación se configura como `com.marketingfria.tradinginteligente.test3`.
- Versión configurada: `0.1.2-diagnostic`, `versionCode 1`.
- El sufijo `.test3` se eligió para instalar la nueva app en paralelo y no tocar la instalación anterior `.test2` ni sus datos privados.
- La dependencia `SQLAlchemy==2.0.59` fue restaurada en `engine/requirements-android.txt`; el smoke probe incluye una comprobación ORM/SQLite de cierre y reapertura.
- El botón de diagnóstico debe informar, entre otras comprobaciones, `Contratos dominio: PASS` y `SQLAlchemy SQLite: PASS` si esas pruebas se ejecutan correctamente en el teléfono.
- **Validación física completada por el usuario el 2026-12-08:** la captura de `.test3` muestra `PRUEBA SUPERADA` y `PASS` para Python 3.11.17, contratos de dominio, SQLAlchemy SQLite, Ed25519, claves SQLite, anti-repetición y persistencia tras reinicio. El mensaje confirma que no se conectó a Binance ni se generaron órdenes.
- Conservar la app anterior `.test2`; no desinstalarla ni borrar sus datos.

### CI de la revisión actual

La compilación previa del commit `1949a0860acad26db87fc51215ad81599c65d98d` terminó correctamente, pero las correcciones de la auditoría generaron una build nueva. Para el commit `08fd396cb9e3972d6d17b103038e1e905fa92685`, CI Android [48217271757](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217271757) y Python [48217271823](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217271823) terminaron `success`. El último cambio de código (`2cbc2ccef43048b14e879dd09fcbe5ddee552f19`) añade verificación de clave asociada al recibo anti-replay y un test host de dos procesos; sus runs Android [48217747905](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217747905) y Python [48217747949](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217747949) también terminaron `success`.

Artefacto Android de esa revisión: ID `16242794523`, ZIP SHA-256 `81f6bd50d1f63a52319ea80d0701c8d2b629f29ec74c43fccb577fed013ebe10`. APK extraído: 39,958,117 bytes; SHA-256 `7a5647e1c035ddc0d71b3ff250cc1fd6f357ce250be779f7f33e16222a996ca8`. Se confirmó CPython 3.11, `classes.dex` y bibliotecas ARM64/ARMv7. El Gradle configura el paquete `.test3` y versión `0.1.2-diagnostic`. Falta únicamente la validación física en el teléfono; no confundir CI con instalación real.

La auditoría completa está en [AUDITORIA_CONTINUIDAD_2026-12-09.md](AUDITORIA_CONTINUIDAD_2026-12-09.md).

Para el commit `1949a0860acad26db87fc51215ad81599c65d98d`:

| Comprobación | Run | Resultado |
|---|---:|---|
| Android prototype checks | [48215948198](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48215948198) | **completed / success** |
| Python checks | [48215948190](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48215948190) | **completed / success** |

El run Android publicó un artefacto:
- ID: `16243995155`
- Nombre: `trading-inteligente-android-debug`
- ZIP: 26,343,589 bytes
- SHA-256 del artefacto ZIP: `4146a4ceeb07e04f031a4b3c0d49f6eb095df823c92195842844275c3478e037`
- Expira: 2026-12-16

**Artefacto anterior:** esta build fue descargada, extraída, inspeccionada y entregada. La validación en dispositivo quedó completada el 2026-12-08, según la captura del usuario.

## 3. Arquitectura y trabajo ya realizado

### Runtime de persistencia compartido

En la rama `feature/shared-python-persistence-runtime` ya se implementó y probó:

- `create_database_runtime()` crea runtimes SQLite aislados.
- `create_application_runtime()` conecta servicios de cartera, riesgo, mercado y PAPER mediante una fábrica de sesiones compartida.
- Pruebas de aislamiento entre dos bases de datos.
- Persistencia tras cerrar y reabrir runtimes.
- El núcleo puede importarse sin cargar FastAPI ni la sesión global `SessionLocal`.
- Pruebas Alembic con conexión anfitrión.
- CI Python/PostgreSQL anterior: run `48114949522`, job `147649722456`, exitoso.

No reconstruir este desacoplamiento básico salvo que una prueba nueva demuestre un defecto.

### Contratos portables de dominio (PR #3)

- Módulo: `engine/trading_engine/domain_contracts.py`; adaptadores HTTP: `backend/app/adapters/domain_contracts.py`.
- Contratos: `CreatePaperOrder`, `RiskCheck`, `CreateVirtualPortfolio`, `LedgerMovement`, `CancelPaperOrder`, `OpenPaperPosition` y `ClosePaperPosition`.
- Servicios que ya reciben contratos portables: `PortfolioService.create()`, `PortfolioService.deposit()`, `PortfolioService.withdraw()`, `RiskAssessmentService.assess()`, `calculate_position_size()`, `PaperOrderService.create()`, `PaperOrderService.cancel()`, `PaperPositionService.open_position()` y `PaperPositionService.close_position()`.
- FastAPI conserva los DTO Pydantic y convierte las solicitudes mediante adaptadores; las respuestas HTTP siguen siendo Pydantic.
- La migración de posiciones conserva la idempotencia, auditoría y bloqueo de SHORT. La serialización del snapshot de apertura se mantiene con campos explícitos y decimales como texto.
- CI Python del commit `b3b2cc649d84e9934052dfd39f2b5809674c5d69`: [48228250355](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48228250355), `completed / success`. CI Android [48226388076](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48226388076), `completed / success`, corresponde al commit `30560988...` anterior a la última corrección de pruebas; el último cambio solo tocó `backend/tests/test_risk_api.py`.
- El usuario ya validó físicamente el probe Android `.test3`, pero eso no demuestra que Android ejecute el runtime PAPER.
- Los servicios de dominio ya usan contratos portables en las áreas enumeradas, pero esto **no equivale a integrar ni habilitar un ciclo PAPER automático en Android**.

### Ejecución PAPER

Existe diseño y trabajo previo en la rama `feature/paper-execution-orchestration`, pero no se debe confundir diseño/servicios aislados con un flujo operativo integrado. El diseño exige, entre otros puntos:

- Política de riesgo aprobada y guard central.
- Cotización válida y fresca, reglas de mercado vigentes.
- Reserva atómica de efectivo y costes.
- Idempotencia, transacciones, conciliación y auditoría.
- Ningún fill si el riesgo está `NOT_EVALUATED` o faltan precondiciones.
- Spot, LONG, pares USDT y LIMIT como alcance inicial del flujo propuesto.

El motor no debe declararse como ciclo PAPER funcional en Android: aún falta integrar el runtime compartido y los servicios de cartera/riesgo/ejecución en la aplicación.

## 4. Ramas y PR que deben conservarse

- PR #1: `feature/market-data-health-monitoring`, draft, no fusionado.
- PR #2: `feature/android-runtime-dependency-probe`, draft; falló por incompatibilidad de `pydantic-core` con Chaquopy Android. No reintroducir Pydantic v2 en Android.
- PR #3: `feature/platform-neutral-domain-contracts`, draft, abierto y no fusionado. Base: `feature/shared-python-persistence-runtime`.
- `feature/shared-python-persistence-runtime`: base técnica del runtime desacoplado.
- `feature/paper-execution-orchestration`: trabajo de orquestación PAPER aún separado.
- `docs/android-autonomous-runtime-architecture`: diseño de arquitectura Android autónoma; revisar sus secciones obsoletas antes de usarlo como estado actual.

**No fusionar PRs, cambiar la rama base ni fusionar ramas entre sí sin autorización explícita del usuario.**

## 5. Pruebas del teléfono confirmadas

El usuario confirmó como superadas en la app anterior:

- Python 3.11.17.
- Ed25519: PASS.
- Claves SQLite: PASS.
- Anti-repetición: PASS.
- Persistencia tras reinicio: PASS.
- Registros existentes permanecieron intactos.

No repetir estas pruebas sin una razón técnica concreta. En `.test3`, el usuario confirmó además `Contratos dominio: PASS` y `SQLAlchemy SQLite: PASS`, junto con Ed25519, claves SQLite, anti-repetición y persistencia tras reinicio.

## 6. Problemas y decisiones relevantes

1. Una build anterior redujo su tamaño porque se había perdido SQLAlchemy de los requisitos Android. Se restauró `SQLAlchemy==2.0.59`; por eso el APK volvió a crecer aproximadamente 4.8 MB frente a aquella build reducida.
2. Las builds antiguas `.test2` usaron claves de firma debug efímeras distintas. Aunque se añadió caché de keystore para builds futuras, no se puede asumir compatibilidad de firma con la instalación `.test2` existente.
3. Para evitar pedir que se desinstale la app anterior y arriesgar sus datos, se cambió a un identificador paralelo `.test3`.
4. No entregar una APK hasta descargar y verificar el artefacto exacto de la compilación correspondiente.

## 7. Próximo paso exacto

1. **Cerrado:** APK `.test3` del run Android [48217747905](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217747905), artefacto `16242794523`, instalado y validado por el usuario.
2. **Resultado:** todas las comprobaciones visibles en la captura pasaron: Python 3.11.17, contratos de dominio, SQLAlchemy SQLite, Ed25519, claves SQLite, anti-repetición y persistencia tras reinicio.
3. Conservar `.test2` y sus datos; no es necesario desinstalarla.
4. Primera migración implementada y validada: `PortfolioService.create()` recibe `CreateVirtualPortfolio`; FastAPI conserva `CreatePortfolioRequest` y aplica `virtual_portfolio_to_domain()`. CI Python [48222305889](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48222305889) pasó. Se mantienen transacción, asiento inicial, respuesta HTTP y rechazo de duplicados.
5. Segunda migración implementada: `RiskAssessmentService.assess()` y `calculate_position_size()` reciben `RiskCheck`; FastAPI conserva `RiskCheckRequest` y aplica `risk_check_to_domain()`. La auditoría serializa explícitamente los seis campos del contrato más equity y exposición. Se añadió una prueba del adaptador que verifica valores exactos y no mutación de la solicitud. CI del commit `0d01fbcc06280ef599bdba1ed81fa804052c0912` está en curso [48222800826](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48222800826).
6. Tercera migración implementada: `PaperOrderService.create()` recibe `CreatePaperOrder` portable. La cancelación mantiene `CancelPaperOrderRequest` y no se modificó. El snapshot JSON de idempotencia conserva las mismas claves y representación decimal para que los eventos existentes sigan comparando correctamente. Se añadió `backend/tests/test_paper_order_service.py` con pruebas de creación pendiente sin aprobación/reserva, repetición idempotente y conflicto de clave con payload diferente. CI Python [48223411818](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48223411818) está en curso. No se conectó ningún endpoint nuevo ni se habilitó ejecución.
6. No integrar todavía un ciclo PAPER automático. Primero deben estar integrados y probados los servicios de cartera, riesgo, datos de mercado, reservas, ejecución, fills, posiciones y conciliación.

## 8. Auditoría de continuidad

Se revisaron los árboles de las ramas históricas: no se detectaron rutas de archivos exclusivas de otras ramas ausentes en la rama actual. Sí se identificaron y corrigieron regresiones del probe Android (ejecución en hilo principal, resultado SQLAlchemy no mostrado y anti-replay no probado contra un recibo de proceso anterior), además de documentación obsoleta. CI Android/Python pasó y el usuario confirmó la validación física de `.test3` con todos los controles en PASS. El detalle está en `docs/AUDITORIA_CONTINUIDAD_2026-12-09.md`.

## 9. Protocolo para continuar desde cualquier chat

Al retomar el proyecto:

1. Leer primero este documento y comprobar si la rama/commit siguen siendo los mismos.
2. Consultar el estado actual de GitHub, PRs y CI; este documento es una bitácora, no una garantía de que el repositorio no haya cambiado.
3. Identificar el último paso verificado y continuar desde ahí, sin repetir pruebas superadas.
4. Antes de editar, explicar internamente el defecto o necesidad concreta; no cambiar código por limpieza, preferencia o especulación.
5. Mantener los cambios pequeños, aislados y con pruebas específicas.
6. No fusionar PRs ni activar operaciones reales sin autorización.
7. Al terminar cada bloque, actualizar este documento con fecha, commit, archivos tocados, pruebas/resultados, pendientes y siguiente paso.
8. Si no se necesita ningún cambio, no modificar archivos: informar que se revisó y que no hay acción necesaria.

### Formato mínimo para cada entrada futura del historial

- Fecha:
- Rama y commit:
- Motivo:
- Archivos modificados:
- Pruebas ejecutadas y resultado:
- Pruebas no ejecutadas / limitaciones:
- Riesgos o pendientes:
- Siguiente paso:

---

**Estado resumido:** CI Android y Python del commit de código `2cbc2c...` están en verde. APK `.test3` validado físicamente por el usuario: todos los controles mostrados pasaron. Conservar `.test2` y sus datos. Android todavía no tiene un ciclo PAPER integrado y operativo.


## 10. Historial de continuidad — validación Android

- Fecha: 2026-12-08.
- Rama: `feature/platform-neutral-domain-contracts`.
- Motivo: registrar la prueba física de la APK diagnóstica `.test3`.
- Archivos modificados: solo este documento de continuidad.
- Pruebas/resultados: captura aportada por el usuario; Python 3.11.17, contratos de dominio, SQLAlchemy SQLite, Ed25519, claves SQLite, anti-repetición y persistencia tras reinicio: PASS.
- Seguridad: el propio resultado indica que no se conectó a Binance ni se generaron órdenes.
- Limitaciones: esta prueba valida compatibilidad local y persistencia; no valida el runtime de aplicación completo ni un ciclo PAPER.
- Siguiente paso: migración incremental de servicios transaccionales para que dependan de contratos portables y no de DTO Pydantic.


## 11. Historial de continuidad — primer servicio usa contrato portable

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- Commit de código: `4cd87ff4ba2474a2dab3e490a4ccdad08aff9d71`.
- Motivo: iniciar el desacoplamiento de solicitudes Pydantic del servicio transaccional de cartera.
- Archivos modificados: `backend/app/services/portfolio_service.py`, `backend/app/main.py`.
- Cambio: `PortfolioService.create()` recibe `CreateVirtualPortfolio`; FastAPI valida con `CreatePortfolioRequest` y transforma mediante `virtual_portfolio_to_domain()`.
- Compatibilidad: se conservan la respuesta `PortfolioResponse`, el asiento inicial, la transacción y el error de cartera duplicada. Tests API ya existentes cubren valores predeterminados, valor personalizado y duplicados.
- CI: Python run [48222305889](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48222305889), en curso al registrar.
- No se migraron depósitos, retiros, riesgo, órdenes ni servicios PAPER. No se conectó Binance ni se habilitó ejecución.
- Siguiente paso: esperar CI; si pasa, evaluar por separado el contrato de entrada de `RiskAssessmentService.assess()`, preservando auditoría y semántica informativa.


## 12. Historial de continuidad — evaluación de riesgo con contrato portable

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- Commits: `07bdd1f07720423a0cc44714a2e05a1c76cc4af8` (servicio), `f0e41a8e53dbb3646c27adb291954a507f401268` (adaptador HTTP), `0d01fbcc06280ef599bdba1ed81fa804052c0912` (prueba del adaptador).
- Archivos modificados: `backend/app/services/risk_service.py`, `backend/app/main.py`, `backend/tests/test_domain_contract_adapters.py`.
- Cambio: `RiskAssessmentService.assess()` y `calculate_position_size()` reciben `RiskCheck` portable; FastAPI conserva Pydantic y usa `risk_check_to_domain()`.
- Auditoría: payload de entrada serializado explícitamente a JSON con los mismos campos originales, equity y exposición; resultado continúa guardándose con el esquema de respuesta existente.
- Pruebas existentes: endpoint informativo, persistencia de auditoría, historial, límite de riesgo, exposición persistida y rechazo de entradas inválidas. Se añadió prueba de fidelidad/no mutación del adaptador.
- CI: [48222800826](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48222800826) en curso al registrar.
- No se alteraron límites, cálculos, posiciones, órdenes, aprobaciones ni ejecución.
- Siguiente paso: esperar CI; después evaluar el servicio de órdenes PAPER.


## 13. Historial de continuidad — creación de orden PAPER usa contrato portable

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- Commit: `a6f71ca3fe0e5e11822e5e41cd8c9a2066221070`.
- Archivo de servicio: `backend/app/services/paper_order_service.py`; nueva suite: `backend/tests/test_paper_order_service.py`.
- Cambio: `PaperOrderService.create()` recibe `CreatePaperOrder`, sin importar `CreatePaperOrderRequest` ni usar `model_dump()` del DTO HTTP. La respuesta `PaperOrderResponse` sigue siendo Pydantic para la capa backend; cancelación sin cambios.
- Compatibilidad: se conserva el snapshot de idempotencia con claves y decimales como cadenas, compatible con los eventos `CREATED` ya persistidos. No se cambió la transacción, bloqueo de cartera, estado `AWAITING_PRICE`, evento de auditoría ni manejo de colisiones.
- Pruebas nuevas: creación no evaluada ni reservada, repetición de la misma clave devuelve la orden existente y reutilización de clave con datos diferentes falla.
- CI Python: [48223411818](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48223411818), completado correctamente.
- No se migró cancelación, no se creó una ruta HTTP, no se reservaron fondos, no se generaron fills y no se ejecutó una orden.
- Próximo paso: esperar CI; después revisar depósitos/retiros del libro mayor y decidir si sus comandos deben pasar a contratos portables, preservando invariantes contables e idempotencia.


## 14. Historial de continuidad — depósitos y retiros usan contrato portable

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- Commits: `ca6923f678a3a7f09e34ba7032abac303b0ef994` (contrato), `fb4ad54aaea482246d13a5bfeb42bcd744297c3e` (adaptador), `ee3a1d66373f52397de5fae937f7eb61c14af5e4` (servicio), `1ccf15f167225f5dbb664f97b1d414c0539b92fd` (rutas), `9a3088cc88180f966bdea378cc0ccb259c1ba88b` (prueba de adaptador), `0a284dd3207e2297398dc5f3b7bb01abeaca90d7` (pruebas directas de servicio).
- Cambio: se creó `LedgerMovement` con validaciones de importe, precisión, clave de idempotencia y descripción. `PortfolioService.deposit()` y `.withdraw()` reciben ahora el contrato portable. FastAPI sigue validando `LedgerMovementRequest` y convierte mediante `ledger_movement_to_domain()`.
- Pruebas: se actualizan llamadas directas al servicio a `LedgerMovement`; se añade prueba del adaptador que verifica valores exactos y no mutación. Se mantienen tests API de depósitos/retiros, duplicados, conflictos, saldo insuficiente, reservas activas, concurrencia PostgreSQL y conciliación.
- CI de creación PAPER [48223411818](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48223411818) pasó.
- CI de esta migración: [48223941375](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48223941375) en curso al registrar.
- No se alteró la lógica transaccional, los signos contables, reservas, locks, conciliación ni idempotencia. No se conectó Binance ni se habilitó ejecución real.
- Siguiente paso: esperar CI; si pasa, revisar contratos de cancelación PAPER y su auditoría, sin mezclarlo con fills ni liquidaciones.


## 15. Historial de continuidad — cancelación PAPER usa contrato portable

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- Commits de código: `262be2bdbaad570d28b848adff829a922cf20e89` (contrato), `9aced4822cfaeb4c2fcfa929bb1f06667c608b56` (adaptador), `19a6650c26ef24fc41826e31c771afad38f3b0d8` (servicio), `edf221ff3fe8bcdd3438c84d054e9f66b77d1790` (prueba de adaptador), `ab47827d01fc3242856eac2819ccb1e06f8f5fd6` (pruebas de servicio), `d4dc92042791b08e226a3f2a9a7baca03d914098` (corrección de import duplicado).
- Archivos modificados: `engine/trading_engine/domain_contracts.py`, `backend/app/adapters/domain_contracts.py`, `backend/app/services/paper_order_service.py`, `backend/tests/test_domain_contract_adapters.py`, `backend/tests/test_paper_order_service.py`.
- Cambio: se creó el contrato inmutable `CancelPaperOrder`; el adaptador convierte el DTO Pydantic validado; `PaperOrderService.cancel()` recibe ahora el contrato portable. La respuesta continúa siendo `PaperOrderResponse`.
- Compatibilidad y seguridad: se conserva la validación de longitud de la clave (8–128), los bloqueos transaccionales, la idempotencia, el estado pendiente requerido, la liberación de reservas activas y el evento de auditoría de cancelación. No se creó endpoint HTTP de cancelación.
- Pruebas nuevas: adaptador conserva la clave y no modifica la solicitud original; cancelar dos veces con la misma clave produce un solo evento; reutilizar la clave para otra orden se rechaza.
- CI Python del commit exacto `d4dc92042791b08e226a3f2a9a7baca03d914098`: [run 48224639991](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48224639991), completado con `success`.
- No se reservaron fondos, no se generaron fills, no se alteraron posiciones y no se habilitó ejecución PAPER ni real.
- Siguiente paso: auditar el próximo servicio de ejecución/mercado y sus contratos de entrada, pero no migrar fills/liquidaciones sin revisar primero sus invariantes y pruebas transaccionales.


## 16. Historial de continuidad — contratos portables de posiciones PAPER

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`; PR #3 abierto, draft y sin fusionar.
- Commits de implementación: `30560988cd38c010105db30a9216e09ef3beb519` (contratos), `ab5f13dabf451e48c658aad2cd1b740accc9e884` (adaptadores), `1cdc5c869437bb85cd034cc3a13c0eaa6c5ae754` (servicio), `de20e1c79b4cb5b21c546e7a3bd09a6e7083696c` y `5b075ada51212df40407875d0d701b41d4442f85` (pruebas).
- Corrección adicional de prueba: commit `b3b2cc649d84e9934052dfd39f2b5809674c5d69`; se eliminó una conversión redundante del adaptador de cierre.
- Archivos: `engine/trading_engine/domain_contracts.py`, `backend/app/adapters/domain_contracts.py`, `backend/app/services/paper_position_service.py`, `backend/tests/test_risk_api.py`.
- Cambio: se añadieron `OpenPaperPosition` y `ClosePaperPosition`; el servicio ahora recibe estos contratos portables y no los DTO Pydantic. FastAPI mantiene la frontera Pydantic mediante adaptadores.
- Seguridad e invariantes: se conserva el rechazo de SHORT antes de escribir; LONG continúa sujeto al cálculo de riesgo, equity y exposición persistidos, bloqueo transaccional, idempotencia y auditoría.
- Compatibilidad: se mantiene el snapshot de apertura con los mismos nombres de campo y valores Decimal serializados como texto. La prueba existente verifica campos y formato de cantidad.
- Pruebas: suite existente en `backend/tests/test_risk_api.py` cubre apertura LONG, rechazo SHORT, límite de riesgo, idempotencia, cierre, concurrencia y auditoría. CI Python del commit final [48228250355](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48228250355) terminó `success`. CI Android [48226388076](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48226388076) pasó en el commit previo de contratos; la última corrección solo afectó pruebas backend.
- No se conectó Binance, no se generaron órdenes, no se integró un ciclo PAPER en Android y no se fusionó el PR.
- Siguiente paso: auditar el servicio/flujo de fills o ejecución y sus invariantes antes de decidir una migración; no implementar hasta tener cobertura transaccional suficiente.

## 17. Auditoría inicial — autorización de riesgo y límites de PAPER

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`; PR #3 sigue abierto, draft y sin fusionar.
- CI documental previo: run [48229529863](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48229529863), SHA `6a5d375f49aa91897d41e695096eb5e2d6ad9f37`, completado con `success`.
- Resultado: la evaluación de órdenes PAPER es de solo lectura y registra explícitamente `risk_policy=NOT_APPROVED`, `execution_authorized=false`, `fills_created=false`, `positions_changed=false` y `ledger_changed=false`. Las pruebas de evaluación verifican que incluso una orden LIMIT cuyo precio se cumple sigue bloqueada por falta de política de riesgo aprobada.
- Se confirmó que `RiskAssessmentService` solo genera evaluaciones `INFORMATIONAL_ONLY`; no constituye autorización de ejecución ni crea una política aprobada persistente.
- `risk_service.py` contiene constantes informativas `RISK_LIMIT_PERCENT=1.00` y `MAX_EXPOSURE_PERCENT=10.00`. No deben interpretarse como parámetros aprobados para operar ni reutilizarse como autorización automática.
- Las políticas de costes y reglas de mercado sí tienen flujos internos de borrador/aprobación, versiones, responsable/motivo y snapshots en reservas. Sin embargo, esos aprobadores son operaciones internas de confianza y todavía no hay autenticación/autorización de operador expuesta para aprobarlas de forma segura desde una interfaz.
- La reserva de efectivo comprueba política de costes, regla de mercado, frescura, límites y saldo; no autoriza una ejecución ni crea fills.
- No se encontró una política de riesgo persistente y versionada equivalente a las políticas de costes/reglas de mercado. Por tanto, no existe todavía una base suficiente para habilitar un ejecutor PAPER.
- Recomendación: diseñar primero una política de riesgo explícita, versionada e inmutable, con límites configurables y aprobación autenticada, separando evaluación informativa de autorización. Después definir cómo cada evaluación y reserva captura la versión exacta de esa política y cómo el ejecutor verifica que sigue vigente bajo bloqueo transaccional.
- No se modificó lógica de trading ni se crearon fills. No se conectó Binance, no se habilitó ejecución PAPER/real y no se cambió el APK.
- Próximo bloque: especificar el contrato/modelo de política de riesgo y sus invariantes, revisar migraciones/constraints y pruebas de concurrencia antes de implementar. Mantener el ejecutor bloqueado hasta que ese control exista.


## 18. Diseño de política de riesgo persistente PAPER

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`; PR #3 permanece abierto, draft y sin fusionar.
- Verificación de CI del commit documental anterior `2598b2fa1e5a819496fb8bef545053475a0868fa`: run [48231448100](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48231448100), `completed/success`; check `tests` del SHA exacto también `success`.
- Se creó `docs/DISENO_POLITICA_RIESGO_PAPER.md`, commit `d51d262b116b230f9b091af817428a5bc14159ac`.
- Diseño: política versionada por cartera virtual y símbolo Spot USDT; límites explícitos `max_risk_percent` y `max_exposure_percent`, sin defaults operativos ni aprobación automática de los valores informativos actuales 1 %/10 %.
- Se especifican estados DRAFT/APPROVED/RETIRED, auditoría de actor/fecha/motivo, unicidad de política activa, inmutabilidad, snapshots en evaluación/reserva, validación de versión bajo locks y fail-closed ante ausencia/cambio/retiro.
- La aprobación interna con `approved_by` textual no equivale a autenticación. No se debe exponer aprobación desde API/UI hasta implementar identidad y autorización reales; no aceptar un actor arbitrario enviado por cliente.
- Primera entrega futura debe limitarse a decisiones/snapshots y mantener `execution_authorized=false`, sin fills, posiciones ni cambios de ledger. El ejecutor/fill applier queda fuera de alcance.
- No se modificó código de trading, migraciones, APK ni pruebas Android en este bloque. No se conectó Binance ni se ejecutaron órdenes.
- Próximo paso: revisar las fórmulas reales de equity/exposición y cómo las reservas se contabilizan, después implementar modelo/migración/servicio y pruebas. Antes de continuar, verificar CI del nuevo SHA documental exacto.


## 19. Auditoría contable previa a la política de riesgo — 2026-12-09

- CI del commit anterior `edfde96bc78fa5028474e38d2dd08467dfa29487`: run [48232379548](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48232379548), `completed/success`.
- Auditoría de `risk_service.py`, `paper_position_service.py`, `portfolio_service.py`, `paper_cash_estimate_service.py` y `paper_cash_reservation_service.py`.
- Hallazgos: el campo llamado equity en el servicio de riesgo es realmente saldo neto del ledger; no suma activos Spot ni PnL no realizado. La exposición suma nominal de entrada histórico de posiciones abiertas y no cotización actual. Las reservas activas restan efectivo disponible, pero sus nominales no se incluyen en el cálculo actual de exposición. La apertura interna de posiciones no consume ledger ni reserva ni genera fills.
- Por tanto, las posiciones actuales son registros/guardas internos, no un ciclo contable PAPER completo. No se debe usar el ledger como equity total ni habilitar riesgo/ejecución basándose en exposición histórica.
- Se actualizó `docs/DISENO_POLITICA_RIESGO_PAPER.md` para exigir una base contable completa: efectivo conciliado, activos base derivados de fills, cotización reciente, PnL y comisiones, conciliación de órdenes/reservas/fills/posiciones y transición atómica reserva→fill.
- Decisión: pausar la creación del modelo de política de riesgo hasta resolver valoración/equity y exposición comprometida. Las reservas deben contarse como exposición pendiente y no duplicarse al convertirse en fills.
- No se cambió código, APK, migraciones ni pruebas del teléfono. No Binance, claves ni órdenes.
- Próximo paso: diseñar el modelo contable PAPER (ledger de efectivo + inventario por activo + valoración de mercado + conciliación) y definir transición atómica de reserva/fill. Solo después implementar política de riesgo.


## 20. Diseño de arquitectura contable PAPER Spot — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; PR #3 sigue abierto, draft y sin fusionar.
- Verificación CI del commit previo `f3ed0e6ef3b085f59029b232c048699347cdacbe`: run [48232965781](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48232965781), `completed/success` (workflow Python checks, evento push, SHA exacto).
- Inspección directa de `models.py`, migración `0021_paper_execution_records.py`, `market_data_service.py`, `paper_runtime.py`, evaluador, reserva y estimador.
- Confirmado: existen ledger USDT, cotizaciones con validación de frescura (5 s por defecto), reservas con snapshots de coste/reglas, eventos/fills append-only y registros de posición; no existe aún aplicación integrada de fills, inventario derivado, PnL/equity completo, conciliación integral ni ciclo PAPER.
- Se creó `docs/ARQUITECTURA_CONTABLE_PAPER.md` con diseño de efectivo, inventario, valoración, PnL, exposición comprometida, transición atómica reserva→fill, conciliación, precisión, idempotencia, locks y secuencia segura.
- Decisiones: fills serán el hecho económico de origen; el ledger y los movimientos de activos serán append-only; posiciones serán proyecciones; no se contará dos veces reserva y activo; comisión no USDT se bloquea en el primer alcance salvo soporte explícito; no se fijan límites de riesgo.
- Se detectó además que la reserva actual no representa consumo parcial y que el estado de orden actual solo admite `AWAITING_PRICE/CANCELLED`; ambos deben diseñarse antes de permitir fills parciales.
- No se modificó código operativo, modelos, migraciones, APK ni pruebas Android. No se crearon fills ni se conectó Binance ni se habilitó ejecución.
- Siguiente paso: auditar la semántica exacta de signos/tipos del ledger y diseñar el contrato/máquina de estados de fill con pruebas, antes de modificar tablas o servicios.


## 21. Auditoría de semántica del ledger y contrato de liquidación — 2026-12-09

- CI del commit documental `5f57c65c962a6b2521e697364d4dc544fdcc30f8`: run [48288669319](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48288669319), `completed/success` (evento push, SHA exacto).
- PR #3 verificado: abierto, draft, sin fusionar; rama `feature/platform-neutral-domain-contracts`.
- Inspeccionados `0001_create_portfolio_ledger.py`, `PortfolioService`, esquemas HTTP y `test_portfolio_api.py`.
- Semántica confirmada: INITIAL_DEPOSIT y DEPOSIT positivos; WITHDRAWAL negativo; el cliente envía monto positivo y el servicio aplica el signo; saldo = suma del ledger; retiros restan reservas ACTIVE; lock raíz de cartera, idempotencia única, validación de saldo y conciliación de signos/tipos.
- Hallazgo: la base de datos no impone CHECK de tipo/signo y el esquema HTTP limita los tipos a INITIAL_DEPOSIT/DEPOSIT/WITHDRAWAL. El servicio y la conciliación rechazan cualquier tipo/signo no reconocido. Cualquier nuevo tipo PAPER exige migración/constraint, esquema, validadores, conciliación y pruebas coordinadas.
- Refinamiento recomendado para primera versión: una línea neta de efectivo por fill (compra = -(nominal + fee USDT); venta = +(nominal - fee USDT)), con fee bruto separado en el fill y referencia única al fill. Así se evita doble cargo y orden ambiguo de múltiples postings. Comisión no USDT bloqueada en el alcance inicial.
- La reserva no es un movimiento de ledger. Consumo parcial de reserva y posting de fill deben ocurrir atómicamente; no descontar reserva y fill dos veces. Para fills parciales se necesita remanente explícito y secuencia determinista.
- No se modificó código, modelo, migración, endpoints ni Android. No se crearon fills ni se habilitó ejecución.
- Próximo bloque: especificar contrato portable del fill, máquina de estados de órdenes y libro de movimientos de activos; revisar migración y rollback antes de implementar.


## 22. Auditoría de estados PAPER y diseño del contrato de fill — 2026-12-09

- Inspeccionados `engine/trading_engine/domain_contracts.py`, `PaperOrderService`, modelos de orden/eventos/fills y migraciones 0005 y 0021.
- Confirmado: el contrato de creación permite MARKET/LIMIT y LONG/SHORT, pero crear una intención no la autoriza. El primer alcance de liquidación será exclusivamente LONG LIMIT Spot USDT.
- La orden solo admite actualmente AWAITING_PRICE/CANCELLED; el servicio de cancelación solo procesa AWAITING_PRICE y libera una reserva completa. Los eventos de ejecución ya contemplan OPEN/PARTIALLY_FILLED/FILLED/CANCELLED/EXPIRED, pero esos estados no están implementados en la entidad de orden.
- Los fills son append-only con secuencia única, pero no hay aplicación contable; no actualizan orden, ledger, inventario ni reserva.
- Se añadió al diseño la máquina de estados propuesta, contrato portable `ApplyPaperFill`, cantidades acumuladas, reservas parciales append-only, cancelación después de fills parciales y pruebas transaccionales/concurrencia obligatorias.
- Decisión: primer cambio futuro de código limitado a contrato portable y tests puros; no conectar servicio ni persistir fills todavía. Después diseñar migración de estados, movimientos de activos y eventos de reserva.
- No se modificó código, migraciones, endpoints ni Android. No se crearon fills ni se habilitó ejecución PAPER/real.
- CI del commit documental anterior `25138218701c9fea45242c2e0c4766798903f324`: no se encontró run asociado ni por evento push ni pull_request al momento de revisar. No declarar CI aprobado para ese SHA.
- PR #3 permanece abierto, draft y sin fusionar.


## 23. Contrato portable de fill PAPER y endurecimiento de fecha — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; PR #3 permanece abierto, draft y sin fusionar.
- Commit inicial del contrato: `ba5f6cf76803f058444504cc1bc26bf2acbf9601`. CI Python [48290195921](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48290195921) y Android [48290196373](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48290196373) terminaron ambos `completed/success` sobre ese SHA exacto.
- Se incorporó `ApplyPaperFill` como dataclass inmutable de biblioteca estándar: UUID de orden/cotización, secuencia positiva, cantidad/precio/nominal, comisión solo USDT, clave de idempotencia y fecha de ejecución con zona horaria. El contrato valida coherencia aritmética y no autoriza por sí solo la aplicación de un fill.
- La revisión detectó un borde: un objeto `datetime` puede tener `tzinfo` no nulo pero devolver `utcoffset() = None`; eso no representa una fecha/hora consciente de zona horaria. Se endureció la validación para exigir offset efectivo y se añadió una prueba específica.
- Este ajuste es una validación de contrato; todavía no hay servicio que aplique fills, transición de estados, consumo parcial de reservas, posting de ledger ni inventario. No se conectó Binance ni se generaron operaciones.
- Resultado: CI Python y Android de ambos commits correctivos, más CI Python del documento de continuidad, finalizaron correctamente. La siguiente etapa es probar funciones puras de estados y remanente; no persistir ni ejecutar fills hasta cerrar invariantes contables y autorización de riesgo.


## 24. Verificación CI y auditoría de reservas PAPER — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; PR #3 sigue abierto, draft y sin fusionar. HEAD verificado antes de este bloque: `353525d0e76ebf6348993bd84446c5847c33a424`.
- Los cinco trabajos pendientes terminaron `completed/success`: Python [48291744341](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48291744341) y Android [48291744135](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48291744135) para el ajuste de código `413b2520f24e7e1a8f525d8dda88a3733b336f30`; Python [48291749279](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48291749279) y Android [48291749361](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48291749361) para las pruebas `95c6cc969e1f343d12c55a56c9f9dec116821acd`; Python [48291757121](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48291757121) para la documentación `353525d0e76ebf6348993bd84446c5847c33a424`. Todos los jobs asociados reportan `success`.
- Auditoría directa de modelos, servicios y migración 0021: la reserva actual es indivisible, con una fila por orden y un importe total mutable solo por estado/resolución. No conserva movimientos de consumo/liberación parciales. La cancelación actual solo permite `AWAITING_PRICE`, y resuelve la reserva ACTIVE completa en la misma transacción.
- Confirmado: eventos de ejecución y fills tienen triggers append-only SQLite/PostgreSQL; la cabecera de reserva y el estado de orden son proyecciones mutables. La orden todavía restringe estados a `AWAITING_PRICE/CANCELLED`; 0021 no implementa matching ni liquidación.
- Se amplió `docs/ARQUITECTURA_CONTABLE_PAPER.md` con sección 13: diseño append-only de movimientos RESERVED/CONSUMED/RELEASED, remanente calculado, orden global de locks, atomicidad y secuencia de implementación.
- No se modificaron servicios, modelos, migraciones, endpoints ni Android. No se crearon fills, no se consumieron reservas y no se conectó Binance.
- Siguiente paso: implementar y probar funciones puras de máquina de estados y cálculo de remanente, antes de añadir tablas o ampliar estados persistidos. Mantener riesgo y ejecución cerrados.


## 25. Funciones puras de estados y remanente de reserva — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; PR #3 permanece abierto, draft y sin fusionar.
- Se añadió `engine/trading_engine/paper_lifecycle.py` con dos funciones puras sin dependencias externas: validación del grafo de estados PAPER y cálculo del remanente a partir de la reserva original menos movimientos CONSUMED/RELEASED.
- Se añadió `engine/tests/test_paper_lifecycle.py` con pruebas parametrizadas de transiciones válidas e inválidas, estados terminales, nuevos fills parciales, importes negativos/no finitos, exceso de movimientos y no mutación de entradas.
- Commits de código: `14aef635ae92903b1eab90ce8dcba94959a4fab2` (módulo) y `1425ab9df540c7922676bdaa3f03bdb7ea015f5d` (tests).
- CI lanzado para ambos SHA: Python [48292677895](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48292677895) y Android [48292678293](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48292678293) sobre el módulo; Python [48292685934](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48292685934) y Android [48292685962](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48292685962) sobre las pruebas. Al registrar esta entrada, los cuatro runs seguían en curso; no declarar PASS todavía.
- Se actualizó también `docs/ARQUITECTURA_CONTABLE_PAPER.md` con secciones 13–14 (auditoría de reserva indivisible y funciones puras). No se modificaron modelos, migraciones, servicios, endpoints ni Android.
- El contrato no conecta ni crea fills, no mueve efectivo ni inventario y no habilita ejecución. No se conectó Binance.
- Próximo paso: verificar CI exacto; corregir únicamente fallos reales. Si todo pasa, completar tests puros de consistencia de cantidad ejecutada/remanente y especificar la migración/eventos de reserva antes de persistirlos.


## 26. Coherencia de cantidades de fills — 2026-12-09

- Se añadieron `calculate_filled_quantity()` y `validate_paper_fill_progress()` al módulo puro `engine/trading_engine/paper_lifecycle.py`.
- La suma de cantidades se calcula con `Decimal`, exige valores positivos/finito y hasta 8 decimales, y rechaza sobre-ejecución. No se redondea ni se aplica tolerancia; el `stepSize` se valida por separado contra las reglas de mercado.
- Se validó la coherencia entre acumulado y estado: OPEN=0; PARTIALLY_FILLED entre 0 y solicitado; FILLED=igualdad exacta; CANCELLED/EXPIRED permiten cero o fills parciales, nunca cantidad completa; AWAITING_PRICE/REJECTED=0.
- Tests añadidos para sumas exactas, sobre-ejecución, decimales no admitidos y combinaciones estado/cantidad.
- Este bloque sigue siendo de dominio puro. No se tocaron modelos, migraciones, servicios, endpoints ni Android; no se crean fills ni se habilita ejecución.
- CI de este cambio debe verificarse por SHA exacto antes de declarar el bloque superado.


## 27. Diseño de migración de movimientos de reserva — 2026-12-09

- Inspección directa confirmó que `PaperCashReservationModel` conserva importe original y estado, pero no importes consumidos/liberados parciales ni historial de movimientos. La cancelación actual solo libera la reserva completa de una orden AWAITING_PRICE.
- `PaperOrderModel.status` sigue limitado por CHECK a AWAITING_PRICE/CANCELLED. Los eventos/fills existentes son append-only, pero no hay servicio que aplique fills a reserva, ledger e inventario.
- Se documentó en sección 16 de `docs/ARQUITECTURA_CONTABLE_PAPER.md` un diseño aditivo de `paper_cash_reservation_movements`, referencias compuestas a orden/reserva/fill, idempotencia, secuencias, índices parciales y triggers append-only.
- El backfill propuesto crea RESERVED para todas las reservas existentes y LEGACY_CLOSED para las ya resueltas. Este marcador no afirma liquidación, fill, débito de ledger ni inventario; solo conserva la resolución histórica sin reinterpretarla.
- No se ejecutó migración ni se modificaron modelos/servicios/endpoints/Android. No se crearon fills ni se conectó Binance.
- Próximo paso: revisión de la especificación y pruebas de migración/downgrade antes de crear tablas. Después, diseñar de forma coordinada estados de orden, movimientos, ledger e inventario para que el fill sea atómico.
- CI documental debe verificarse por SHA exacto antes de dar el bloque por cerrado.


## 28. Movimientos append-only de reserva — implementación inicial — 2026-12-09

- Se añadió `PaperCashReservationMovementModel` en `backend/app/db/models.py` y migración Alembic `0022_paper_reservation_movements`.
- La tabla conserva movimientos RESERVED/CONSUMED/RELEASED y marcador exclusivo de backfill LEGACY_CLOSED. Tiene secuencia/idempotencia, FKs compuestas para asegurar la misma orden, índices parciales de unicidad y triggers append-only SQLite/PostgreSQL.
- El backfill crea RESERVED para cada cabecera antigua; las ya RELEASED/CONSUMED reciben LEGACY_CLOSED por el importe completo. No se deduce que hubo fill, liquidación, asiento de ledger ni inventario.
- Se añadió `backend/tests/test_paper_reservation_movement_migration.py` para backfill ACTIVE/RELEASED/CONSUMED, inmutabilidad y reversibilidad. Se corrigió el helper para ejecutar downgrade explícito.
- Commits: modelo `db82a181477112807c5cf5596e1b1b610e826d09`; migración `3fe276b918ec5ee50e5dbc9bdac7e3d23be6b4cf`; prueba `189e2a75cae99438ce99227edd7f6321b99e46f0`; corrección `fe16af10fdeea10e03688ab3dad78584708c892c`.
- CI para SHA final `fe16af10fdeea10e03688ab3dad78584708c892c`: **completed/success**, run [48295210029](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48295210029). Pasaron instalación backend/engine, migración SQLite, validación de migración PostgreSQL, configuración Docker Compose, construcción de imagen, smoke tests de runtime Docker Compose, pruebas PostgreSQL y validación del paquete completo de backup.
- Los servicios actuales siguen sin escribir movimientos nuevos. No se modificaron estados de órdenes, ledger, inventario, API, matching ni Android. No se habilitó ejecución ni se conectó Binance.
- Rama `feature/platform-neutral-domain-contracts`; PR #3 sigue abierto, draft y sin fusionar.


## 29. Validación final de movimientos de reserva — 2026-12-09

- El CI exacto del commit `fe16af10fdeea10e03688ab3dad78584708c892c` terminó `completed/success` (run [48295210029](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48295210029)). Todos los pasos del job `tests` finalizaron correctamente: instalación, migración de base de datos, validación PostgreSQL, Docker Compose, construcción de imagen, smoke tests, suite PostgreSQL y backup bundle.
- También quedó en `completed/success` el CI del commit documental `db66d3ed260920fcb27870ac666fdbfa63289617` (run [48295349285](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48295349285)).
- PR #3 permanece `open`, `draft=true`, `merged=false`; rama `feature/platform-neutral-domain-contracts`, HEAD `db66d3ed260920fcb27870ac666fdbfa63289617`. No se fusionó ni desplegó la migración en una base activa.
- La migración 0022 y su prueba están validadas por CI, pero los movimientos solo contienen backfill histórico. Los servicios no emiten aún CONSUMED/RELEASED nuevos y no existe todavía fill applier transaccional.
- Próximo bloque: diseñar y probar la ampliación compatible de estados de orden y cancelación parcial; después coordinar fill, movimiento de reserva, ledger e inventario en una única transacción. Mantener política de riesgo y ejecución cerradas.


## 30. Auditoría de estados de orden y cancelación — 2026-12-09

- Inspección directa de `PaperOrderModel`, `PaperOrderService.cancel()`, `PaperOrderEventModel`, `PaperExecutionEventModel`, `PaperFillModel` y migración 0019.
- Hecho: el CHECK persistido de `paper_orders.status` solo permite AWAITING_PRICE/CANCELLED. El servicio de cancelación solo acepta AWAITING_PRICE y libera la cabecera de reserva completa; no escribe todavía movimientos en la tabla 0022.
- Hecho: la tabla append-only `paper_execution_events` ya contempla eventos ORDER_OPENED, PARTIALLY_FILLED, FILLED, CANCELLED, EXPIRED y VALIDATION_REJECTED, con from_status/to_status. Los fills son append-only pero no actualizan estado, ledger, inventario ni reserva.
- Decisión de diseño: ampliar el CHECK de estados sin promover órdenes antiguas; usar eventos de ejecución para nuevas transiciones; cancelar OPEN liberando el remanente y cancelar PARTIALLY_FILLED conservando fills liquidados y liberando solo el remanente. Los eventos legacy de creación/cancelación se preservan para idempotencia histórica. Para la cabecera de reserva, mantener ACTIVE mientras exista remanente y añadir RESOLVED al llegar a cero; los servicios de cartera ya calculan reservas activas filtrando status=ACTIVE. Los movimientos append-only siguen siendo la fuente de verdad para separar consumo y liberación.
- No se modificó código operativo ni se cambió la APK. No se crearon fills, no se consumieron/liberaron nuevas reservas, no se conectó Binance y no se habilitó ejecución.
- Próximo paso: revisar el estado de la cabecera de reserva y especificar la migración compatible de estados/proyección antes de modificar el servicio de cancelación. Después implementar pruebas de migración, idempotencia, rollback y concurrencia; el fill applier permanece bloqueado hasta resolver riesgo y contabilidad atómica.
- PR #3 permanece draft, abierto y sin fusionar. CI de los commits documentales de este bloque debe verificarse por SHA exacto.


## 31. Corrección de diseño: proyecciones laterales para estados — 2026-12-09

- La auditoría de FKs confirmó que ampliar directamente los CHECK de paper_orders.status y paper_cash_reservations.status exige reconstruir tablas padre referenciadas. En SQLite, diferir FKs no garantiza que un DROP/recreate no dispare acciones ON DELETE; no se debe usar esa estrategia sin una prueba concluyente.
- Se corrigió la propuesta anterior: no se añadirá RESOLVED al CHECK de la cabecera de reserva. Tampoco se ampliará directamente el CHECK de la orden en esta etapa.
- Diseño adoptado: migración aditiva con paper_order_lifecycle (proyección de estados de orden) y paper_cash_reservation_state (proyección ACTIVE/RESOLVED y remanente). Las tablas legacy quedan intactas.
- paper_execution_events y paper_cash_reservation_movements siguen siendo los historiales append-only; las tablas laterales solo mantienen proyecciones/versiones para lectura y locking. El remanente se concilia siempre con RESERVED menos CONSUMED/RELEASED/LEGACY_CLOSED.
- Backfill sin inferencias: órdenes copian AWAITING_PRICE/CANCELLED; reservas ACTIVE heredan el importe completo como remanente; reservas RELEASED/CONSUMED históricas quedan RESOLVED con remanente cero, sin reinterpretar su liquidación.
- No se ha modificado código operativo ni se ha ejecutado una migración. Siguiente paso: implementar migración aditiva con tests SQLite/PostgreSQL, FKs activas, upgrade/downgrade y preservación de registros legacy. Después adaptar servicios; el fill applier permanece bloqueado.
- CI exacto de la rama HEAD 9fba83d3c91771e9a13bbd75e26d07df6c74d6d9: run 48297766606 completed/success. PR #3 permanece abierto, draft y sin fusionar.


## 32. Implementación inicial de proyecciones laterales — 2026-12-09

- Se añadieron los modelos PaperOrderLifecycleModel y PaperCashReservationStateModel.
- Se creó la migración Alembic 0023_paper_lifecycle_projections, aditiva y dependiente de 0022. No reconstruye paper_orders ni paper_cash_reservations y no cambia sus CHECK/FKs/triggers.
- Backfill: estados legacy de órdenes AWAITING_PRICE/CANCELLED se copian literalmente. Reservas ACTIVE conservan su importe como remanente; RELEASED/CONSUMED pasan a proyección RESOLVED con remanente cero, sin reinterpretar su ledger ni inventar movimientos.
- Se amplió la prueba de migración existente para verificar las proyecciones y su eliminación en downgrade a 0021, preservando las cabeceras legacy.
- Los servicios no consumen todavía estas proyecciones; no cambia el comportamiento de reserva/cancelación. No se crean fills, no se habilita matching ni ejecución.
- Commits de implementación: modelos aa364676da068b88031c69ee4cc5bc2650a4d7f4; migración 27ced5028ce191c3532b3bac1cf2a1cf043dc5c0; backfill test edba6c6581c65ca7961b61102be237356a5493c6; downgrade assertion 8d65427d590afb8201bdde267935d8bcdbecd375.
- CI pendiente de verificación para el SHA final. Deben pasar migraciones SQLite/PostgreSQL, runtime y pruebas de integridad. No fusionar PR #3.


## 32. Historial de continuidad — CI de proyecciones laterales aprobado y auditoría de servicios

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- HEAD comprobado antes de esta actualización documental: `0de55b63b82131176602b02482479a89093a4c5f`.
- PR #3: abierto, draft, `merged=false`; base `feature/shared-python-persistence-runtime`. No se fusionó ni se cambió la base.
- Migración 0023: CI Python del SHA exacto [48299728654](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48299728654), `completed/success`. Pasaron SQLite, PostgreSQL, Docker Compose, build, runtime smoke tests, suite PostgreSQL y backup bundle.
- Fallo previo [48299719570](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48299719570): PostgreSQL rechazó el nombre largo de FK. Corrección aplicada en modelo y migración con nombre corto `fk_pcr_state_reservation`; el CI del SHA final pasó.
- Auditoría de servicios:
  - `PaperCashReservationService.reserve()` todavía crea solo la cabecera ACTIVE; no escribe RESERVED ni `paper_cash_reservation_state`.
  - `PaperOrderService.create()` todavía no crea `paper_order_lifecycle`.
  - `PaperOrderService.cancel()` todavía resuelve solo cabecera legacy y evento `PaperOrderEventModel`; no escribe RELEASED ni actualiza las proyecciones.
  - No hay consumo parcial de reservas ni fill applier contable.
- Decisión: el siguiente bloque será integrar orden/reserva/cancelación con las proyecciones laterales y movimientos append-only, con locks, idempotencia, secuencias, conciliación y rollback. No se debe pasar la orden a OPEN por reservar efectivo: la política de riesgo continúa NOT_APPROVED.
- Seguridad: no se habilita matching, fills, ciclo PAPER autónomo, conexión Binance ni órdenes reales. No se modifica APK ni se pide repetir pruebas físicas del teléfono.
- Commits documentales: la actualización de arquitectura y esta entrada de continuidad se registran en los commits generados por esta actualización.
- Siguiente paso: implementar primero el ciclo transaccional de creación/reserva/cancelación sin ejecución; validar SQLite y PostgreSQL antes de avanzar al diseño de fills.


## 33. Continuidad — integración inicial de proyecciones y movimientos validada

- Fecha: 2026-12-09.
- Rama: `feature/platform-neutral-domain-contracts`.
- HEAD validado: `50212206cd3c3094f71a6b6bd8b4ee302a92586f`.
- CI exacto [48303141090](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48303141090): `completed/success`. Migraciones SQLite/PostgreSQL, Docker Compose, build, runtime smoke tests, pruebas PostgreSQL y backup bundle: PASS.
- `PaperOrderService.create()`: crea lifecycle AWAITING_PRICE v1 en la transacción de creación.
- `PaperCashReservationService.reserve()`: registra RESERVED seq. 1 y estado ACTIVE con remanente original en la misma transacción de reserva.
- `PaperOrderService.cancel()`: solo cancela órdenes aún no ejecutadas; comprueba estado y movimiento inicial, registra evento CANCELLED y RELEASED seq. 2, resuelve reserva y lifecycle atómicamente. Reintentos no duplican liberaciones.
- `PortfolioService._active_reserved_cash()`: deriva remanente desde movimientos y verifica contra la proyección. La conciliación diagnóstica marca deriva como INCONSISTENT y retiene conservadoramente el importe original.
- `reset_for_tests()`: adaptado a FKs y triggers append-only: TRUNCATE en PostgreSQL de pruebas y recreación temporal de triggers en SQLite.
- Pruebas añadidas/actualizadas: creación lifecycle, movimiento RESERVED, cancelación RELEASED, estado RESOLVED/versionado, evento CANCELLED, deriva de proyección y fixtures de reserva.
- Se corrigieron los fallos intermedios de integración: importaciones incompletas y reset que intentaba borrar órdenes con eventos append-only referenciados. El CI del SHA final pasó completo.
- PR #3 sigue open/draft/merged=false; no se fusionó ni se cambió su base.
- Seguridad: no se habilitó OPEN, matching, fills, ciclo PAPER autónomo, Binance ni trading real. No se modificó APK ni se pidió prueba física.
- Próximo bloque: diseñar consumo parcial de reserva y servicio de aplicación de fills, sin implementarlos hasta tener estados/transiciones, idempotencia, ledger, fees, inventario y política de riesgo formalmente conciliados.


## 34. Verificación de CI y continuidad tras integración inicial — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; HEAD comprobado: `9ecd4fdaaf98a68fe2b4b5c2023aacedd877e611`.
- CI del commit de integración `6f663f27e39e73a0ecabcd17c849b47165742f41`: [run 48303635500](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48303635500), `completed/success`; job `tests` success.
- CI de este documento/commit `9ecd4fdaaf98a68fe2b4b5c2023aacedd877e611`: [run 48303642714](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48303642714), `completed/success`; job `tests` success.
- PR #3 verificado: `open`, `draft`, `merged=false`; base sigue `feature/shared-python-persistence-runtime`. No se fusionó, cerró ni cambió base.
- La inspección confirma que las reservas activas se concilian desde el libro append-only y la proyección lateral; una discrepancia bloquea el cálculo normal de disponibilidad y el diagnóstico retiene conservadoramente el importe original.
- La integración solo cubre creación de orden, reserva completa y cancelación de orden sin fills. No soporta consumo parcial ni cancelación de remanentes después de fills.
- Próximo paso: diseñar el libro append-only de inventario/movimientos de activo base Spot y sus constraints, backfill (sin inventar inventario histórico), signos, comisiones USDT, idempotencia, prevención de saldo negativo y conciliación. No implementar todavía el fill applier hasta completar el diseño contable y de autorización.
- Seguridad: política de riesgo continúa `NOT_APPROVED`; sin OPEN, matching, fills, ciclo autónomo, conexión Binance ni trading real. Android permanece diagnóstico; no se modificó APK ni se solicita repetir pruebas físicas.


## 35. Diseño del inventario Spot — hallazgos y decisiones pendientes de implementación

- Fecha: 2026-12-09. Rama: `feature/platform-neutral-domain-contracts`.
- CI de los dos documentos del checkpoint anterior confirmado: run 48306615199 para `9abf2c84f2a12a24bec2a68bf3bdbbff075d02b3` y run 48306621204 para `07a425afe6c2b0b9a6177ba6dc5f7bb2880919a0`; ambos `completed/success`.
- PR #3 permanece open/draft/merged=false; base `feature/shared-python-persistence-runtime`.
- Inspección real: reglas de mercado no guardan `base_asset`; fills no congelan base/quote ni versión de regla; órdenes distinguen LONG/SHORT, no BUY/SELL; el cierre actual de posición no registra venta ni fill. No se puede inferir el activo base recortando el símbolo.
- Decisión: identidad base/quote explícita y versionada desde metadatos autorizados; BUY/SELL explícito y separado de LONG/SHORT; libro append-only de movimientos base; ledger existente para efectivo USDT; comisiones USDT solamente en la primera versión; venta bloqueada si el saldo base calculado desde movimientos es insuficiente.
- BUY contabiliza base positiva y débito neto USDT; SELL contabiliza base negativa y crédito neto USDT. Reserva BUY consume el coste real y libera solo remanente; SELL no usa reserva de compra.
- No hacer backfill de posiciones manuales existentes como inventario: no están respaldadas por fills. Mantenerlas legacy/no conciliadas y fuera del inventario vendible hasta reconciliación auditada.
- El diseño completo, constraints, atomicidad, conciliación, pruebas y orden de implementación está en la sección 24 de `docs/ARQUITECTURA_CONTABLE_PAPER.md`.
- No se modificó código operativo. No se habilita riesgo, OPEN, fills, matching, ciclo PAPER autónomo, Binance ni trading real. No tocar APK ni pedir pruebas físicas.
- Siguiente etapa: implementar solo identidad explícita base/quote en reglas y snapshots, tras definir fuente de metadatos y pruebas; después acción BUY/SELL. No implementar fill applier todavía.


## 36. Identidad explícita base/quote implementada y CI aprobado — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; HEAD comprobado: `484830736a97309b6580afdef0c395454aa79ef8`.
- Migración `0024_paper_rule_asset_identity` añade `base_asset` nullable para conservar reglas legacy. Las nuevas reglas exigen base explícita; se valida formato, normalización, diferencia frente a quote y snapshot completo.
- La captura Spot toma `baseAsset`/`quoteAsset` de los metadatos `exchangeInfo`; no se infiere base desde el símbolo. La validación rechaza reglas históricas sin identidad completa.
- La migración preserva históricos sin inventar su identidad y protege inserciones nuevas e inmutabilidad de la identidad mediante triggers SQLite/PostgreSQL. Tests cubren upgrade, legacy, restricciones, inmutabilidad y downgrade.
- Fallos de CI anteriores se debían a fixtures y sustituciones de reglas que omitían `base_asset`; se corrigieron las rutas detectadas.
- CI del SHA exacto [48311774301](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48311774301): `completed/success`. No declarar este resultado para otros SHA sin verificar sus runs.
- PR #3 sigue `open`, `draft=true`, `merged=false`; base `feature/shared-python-persistence-runtime`. No se fusionó ni se cambió la base.
- Seguridad: no se habilitó ejecución, no se crearon fills, no se conectó Binance privado, no hay dinero real ni órdenes reales. Política de riesgo sigue `NOT_APPROVED`. Android no se modificó.
- Siguiente paso: implementar contrato de acción Spot BUY/SELL separado de LONG/SHORT y rechazar SHORT para ejecución; añadir pruebas de contratos y adaptadores. Mantener el fill applier bloqueado hasta aprobar política de riesgo versionada y cerrar la contabilidad/inventario atómicos.


## 37. Auditoría previa del bloque BUY/SELL — 2026-12-09

- Los CI documentales del checkpoint anterior terminaron correctamente: run 48312658801 para `781035eccc9f481fdb2a4b306e10a917f91f6874` y run 48312668244 para `8ada78966f8b12602b0b26afa7b2aab5cb000708`, ambos `completed/success`.
- Se inspeccionaron contratos portables, adaptadores, esquema HTTP, modelo de órdenes, servicio de órdenes y evaluador.
- Hallazgo importante: `side` no solo se persiste; también decide ask/bid y la comparación de precio límite. Añadir `trade_action` sin reemplazar esas dependencias sería un error funcional.
- Decisión de dominio: Spot inicial LONG-only; `trade_action=BUY/SELL` independiente de `side=LONG/SHORT`. BUY usa ask y límite ask <= limit; SELL usa bid y límite bid >= limit. SHORT no ejecutable. No deducir acción para órdenes legacy.
- SELL queda bloqueada hasta resolver semántica de `stop_price` y demostrar inventario base conciliado; no reinterpretar stop como trigger. Las órdenes históricas sin acción explícita permanecen legacy/no ejecutables.
- La implementación requiere cambio coordinado de contratos, adaptadores, API, persistencia/migración, servicio, evaluador, auditoría y tests SQLite/PostgreSQL. No modificar Android salvo evidencia de dependencia.
- No se modificó código operativo en esta auditoría. Riesgo sigue `NOT_APPROVED`; no se autoriza matching, fill applier, ejecución PAPER autónoma ni trading real.
- Siguiente paso: implementar el contrato/migración de forma aditiva, preservar legacy sin backfill inferido y probar que la evaluación usa trade_action. Mantener SELL bloqueada hasta cerrar los prerrequisitos contables.


## 38. Auditoría de integración del contrato de órdenes — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; HEAD verificado antes de esta auditoría: `f25b274256bd821d4a067c96f4debe65c8ed4886`.
- CI del SHA exacto: run [48317515036](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48317515036), `completed/success`. PR #3 permanece `open/draft/merged=false`, base `feature/shared-python-persistence-runtime`; no se fusionó ni cambió la base.
- La inspección de `backend/app/main.py` confirma que no hay rutas HTTP de creación, cancelación o evaluación de órdenes PAPER. Existen los esquemas Pydantic y el adaptador, y los servicios están compuestos en `PaperServiceRuntime`, pero la superficie HTTP actual no los expone.
- Esta ausencia es relevante: no se debe inventar un endpoint ni ampliar la API como efecto colateral del campo BUY/SELL. La eventual exposición HTTP será una decisión separada y deberá respetar el middleware `API_OPERATOR_TOKEN`.
- El evaluador sí necesita cambiar: hoy usa `side` para seleccionar ask/bid y comprobar el límite. La futura implementación debe usar `trade_action` y preservar la evaluación read-only.
- `stop_price` sigue acoplado a `side` en los contratos existentes. No se reinterpretará como trigger de venta; SELL permanece bloqueada hasta resolver ese contrato y conciliar inventario base.
- No se modificó código operativo ni Android. No se crearon órdenes, reservas, fills ni movimientos contables.
- Próximo bloque: implementar la acción explícita de forma aditiva en contrato portable, modelo, migración, servicio, payload de auditoría/idempotencia y evaluador; mantener las órdenes legacy sin acción y no ejecutables; validar SQLite/PostgreSQL antes de tocar una superficie HTTP.
- Seguridad sin cambios: riesgo `NOT_APPROVED`; sin matching, fill applier, ciclo PAPER autónomo, Binance privado ni trading real.


## 39. Corrección: el probe Android sí consume el contrato portable de órdenes — 2026-12-09

- La auditoría directa de `android/app/src/main/python/android_smoke.py` demuestra que Android importa e instancia `CreatePaperOrder` para probar contratos dentro de Chaquopy. La afirmación previa de que el cambio BUY/SELL no tenía dependencia Android era incompleta: Android no usa `PaperServiceRuntime`, pero sí depende del constructor portable.
- Si `trade_action` pasa a ser obligatorio, el probe debe declarar `BUY` explícitamente y deben actualizarse las pruebas de `engine` y backend. No se permitirá default implícito BUY para conservar compatibilidad, porque ocultaría la intención Spot.
- Cambiar `engine/**` activa el workflow Android de construcción. Es CI de compilación/empaquetado, no validación física; no implica instalar APK ni repetir pruebas en el teléfono. No se tocarán Kotlin, package ID ni datos de la app.
- No hay endpoint HTTP de órdenes, y esta corrección no autoriza crear uno.
- No se modificó código operativo en esta auditoría. Siguiente paso: implementar el campo explícito coordinadamente en contrato portable, probe Android, adaptador, esquema, persistencia/migración, servicio, evaluador, payload idempotente y tests SQLite/PostgreSQL. SELL permanece bloqueada; SHORT no ejecutable; stop_price no se reinterpreta.


## 40. Contrato Spot BUY/SELL implementado y CI completo aprobado — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`.
- HEAD de código validado: `47a79b6066b17ac42f2d0b474472bd32a6478309`.
- CI del SHA exacto [48385607198](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48385607198): `completed/success`. El job completo terminó correctamente: migraciones SQLite y PostgreSQL, configuración Docker Compose, build de imagen backend, runtime smoke tests Docker, suite de pruebas PostgreSQL y validación del bundle de backup.
- El contrato portable y la request API exigen `trade_action=BUY/SELL`; solo se admite `BUY + LONG` en la fase inicial. La respuesta permite NULL únicamente para registros históricos.
- Migración `0025_paper_order_trade_action`: conserva órdenes legacy con acción NULL sin inferir BUY/SELL; las nuevas inserciones requieren acción válida y la acción persistida es inmutable mediante triggers SQLite/PostgreSQL.
- El servicio persiste la acción en orden y auditoría/idempotencia. El evaluador usa ask para BUY, bloquea SELL, SHORT y legacy sin acción, y sigue siendo de solo lectura: no crea fills ni cambia posiciones/ledger.
- Se actualizó el probe Android/Chaquopy para declarar BUY explícitamente. No se modificaron Kotlin ni APK y no se pidió prueba física adicional.
- Los fallos intermedios de CI se corrigieron en fixtures de requests y en una prueba de migración que debía insertar usando el esquema histórico, sin debilitar validaciones.
- PR #3 permanece abierto, draft y sin fusionar; no se cambió su rama base.
- Seguridad: riesgo `NOT_APPROVED`; no matching, fill applier, ejecución PAPER autónoma, Binance privado, claves ni operaciones reales.
- Siguiente paso recomendado: auditar en detalle el contrato `stop_price` y la coherencia de las órdenes BUY con las reglas de mercado, sin habilitar SELL. Después, cerrar una política de riesgo persistente/versionada y la contabilidad/inventario conciliables antes de diseñar la aplicación atómica de fills. No fusionar el PR sin autorización explícita.


## 41. Resultado de auditoría de `stop_price` — 2026-12-09

- Auditoría realizada sin cambios de código en `feature/platform-neutral-domain-contracts`.
- La request API y el contrato portable requieren `stop_price` positivo para MARKET y LIMIT. En LIMIT LONG solo se valida que quede por debajo de `limit_price`; MARKET no relaciona ese campo con un precio de entrada.
- La orden persiste `stop_price` y lo incluye en idempotencia. El evaluador no lo usa como trigger: BUY se evalúa con ask y LIMIT compara ask con `limit_price`.
- El cálculo de riesgo usa un `RiskCheck.stop_price` independiente junto a `entry_price`; genera una estimación `INFORMATIONAL_ONLY`, no conecta ese stop con la orden ni autoriza ejecución.
- Conclusión: el `stop_price` de la orden no es un Stop Loss operativo ni garantiza limitar pérdidas. No hay trigger ni mecanismo de protección automática. No debe anunciarse como protección activa.
- No se cambia el contrato actual para evitar romper compatibilidad o snapshots de idempotencia sin diseño/migración. Para una fase futura se deben separar precio de entrada, stop de riesgo y mecanismo de activación; definir referencias, gaps, datos obsoletos, persistencia, auditoría, idempotencia y revalidación TOCTOU antes de ejecutar.
- Se mantiene SELL y SHORT bloqueados, política de riesgo `NOT_APPROVED`, sin fills ni ejecución autónoma. No se habilita trading real ni acceso privado al exchange.
- Próximo bloque recomendado: auditar coherencia de BUY con filtros de mercado y cantidades (tickSize, stepSize, minQty/maxQty, minNotional y precisión) para confirmar que los datos aprobados se aplican al mismo snapshot de la orden; después, diseñar la política de riesgo persistente/versionada.


## 42. Auditoría de filtros de mercado: límite de precio faltante — 2026-12-09

- CI documental previo al bloque: run [48387836882](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48387836882), `completed/success` en el SHA exacto `b83bd97b14f51af6b37d25c27ea6222c22108ec3`. Pasaron migraciones SQLite/PostgreSQL, Docker, runtime smoke, suite PostgreSQL y validación del backup bundle.
- PR #3 sigue abierto, draft, sin fusionar; rama `feature/platform-neutral-domain-contracts`, base `feature/shared-python-persistence-runtime`.
- Se inspeccionaron la captura `BinanceSpotRuleCaptureService`, `PaperTradingRuleModel`, `TradingRuleSnapshot`, `PaperTradingRuleValidator` y `PaperCashReservationService`.
- Hallazgo: `PRICE_FILTER.minPrice` y `PRICE_FILTER.maxPrice` no se capturan, persisten ni validan. Solo se conserva `tickSize`. Una orden LIMIT alineada al tick pero fuera del rango de precio de Binance podría superar el validador y la validación previa a la reserva.
- LOT_SIZE sí valida `stepSize`, `minQty` y `maxQty`; no hay redondeo silencioso. El nominal mínimo se valida. `NOTIONAL.maxNotional` positivo y filtros desconocidos se rechazan conservadoramente. `MARKET_LOT_SIZE` se ignora hoy porque el alcance actual es LIMIT; no habilitar MARKET hasta incorporarlo.
- `PERCENT_PRICE` se trata separadamente con referencia dinámica fail-closed y regla pendiente hasta validación. `PERCENT_PRICE_BY_SIDE` se rechaza como filtro no soportado.
- Decisión: auditoría sin cambios de código. Antes de aceptar reservas nuevas como seguras, implementar minPrice/maxPrice de forma coordinada en modelo, migración, aprobación/snapshot, captura, validador, snapshot de reserva y pruebas SQLite/PostgreSQL. Las reglas históricas no deben recibir límites inventados; mantenerlas bloqueadas hasta recaptura y aprobación verificable.
- No se habilitan PAPER execution, fills, SELL, SHORT ni MARKET. Riesgo sigue `NOT_APPROVED`; no se toca Android/APK.
- Siguiente paso: implementar únicamente el soporte persistente y fail-closed de `PRICE_FILTER.minPrice/maxPrice`, con migración compatible y pruebas completas; luego reauditar. No avanzar a fill applier ni fusionar PR #3 sin autorización.


## 43. Implementación de PRICE_FILTER.minPrice/maxPrice — 2026-12-09

- Corrección añadida en `feature/platform-neutral-domain-contracts`, sin tocar Android/Kotlin/APK.
- Migración nueva `0026_paper_rule_price_bounds`: añade `min_price`/`max_price` nullable a `paper_trading_rules` y `paper_cash_reservations`. Los registros históricos quedan NULL, sin inferir valores.
- Las nuevas reglas requieren ambos valores explícitos. Binance `0` se conserva como límite desactivado; los valores positivos se aplican como límites inclusivos. La captura valida formato, coherencia y precisión de ocho decimales.
- El validador LIMIT rechaza reglas legacy sin límites capturados y precios fuera de rango; tickSize y LOT_SIZE continúan validándose sin redondeo.
- La reserva congela ambos límites y compara la misma versión/regla durante la revalidación TOCTOU. Triggers SQLite/PostgreSQL protegen la presencia e inmutabilidad de los campos nuevos.
- Se añadieron pruebas para captura, rangos, valores cero, legacy y migración reversible. Primera CI ejecutó migraciones SQLite/PostgreSQL, Docker Compose, build de backend y runtime smoke con éxito; la suite PostgreSQL detectó un argumento duplicado en un fixture de prueba (no un defecto de producción). Corregido en `1b896f6736a55d31141fb2649f72e0a5457d3486`.
- CI del SHA corregido aún pendiente; no se declara aprobado hasta que terminen las pruebas completas y backup bundle.
- PR #3 permanece abierto, draft, sin merge. Seguridad sin cambios: riesgo `NOT_APPROVED`, sin matching/fill applier, SELL/SHORT, MARKET, Binance privado, claves ni trading real.
- Próximo paso: revisar y corregir cualquier fallo del CI del SHA corregido; solo después de CI verde reauditar el contrato completo de reglas y reservas.

## 44. Frescura del feed por símbolo y bloqueo del evaluador PAPER — 2026-12-09

- El stream Binance registra last_message_at_by_symbol únicamente después de aceptar y persistir una cotización válida. Al iniciar una nueva sesión WebSocket limpia las marcas global y por símbolo; no borra el histórico de cotizaciones.
- El endpoint de salud entrega el mapa de frescura por símbolo. MarketDataHealthService exige que cada símbolo configurado tenga un mensaje aceptado en la sesión actual; una cotización histórica todavía dentro de su TTL no basta para declarar saludable el feed.
- Auditoría posterior encontró que PaperOrderEvaluationService aún usaba la marca global. Se corrigió para exigir last_message_at_by_symbol y consultar la marca correspondiente a initial_order.symbol. La marca se selecciona después de cargar la orden; si falta, el evaluador devuelve WAITING_FOR_FEED. Un mensaje de otro símbolo no puede refrescar la orden evaluada.
- Se actualizaron pruebas SQLite y PostgreSQL y se añadió una prueba explícita: un mensaje reciente de ETHUSDT no habilita la evaluación de una orden BTCUSDT. El evaluador sigue siendo de solo lectura y devuelve execution_authorized=false, sin crear fills ni modificar posiciones o ledger.
- CI del SHA f6a979ab2e16ac4913cd0365b172c11d23f2718f: completed/success; job tests superado. Ejecución: https://github.com/marketingfria/Trading-Inteligente/actions/runs/48406501522.
- PR #3 permanece abierto, draft, sin merge; base feature/shared-python-persistence-runtime intacta. No se modificó Android/APK ni se habilitó ejecución.
- Límite pendiente: el evaluador todavía recibe el estado del feed como argumentos de su llamador; antes de integrarlo en un ciclo de runtime debe alimentarse con un snapshot coherente y reciente de conexión/sesión y frescura por símbolo, y revalidarse ante desconexión o reconexión concurrente. No hay un ciclo de trading conectado actualmente.
- Próximo paso: auditar la coherencia temporal del snapshot de estado del feed y el comportamiento de reconexión/desconexión concurrente. No avanzar a fill applier, matching, política de riesgo ejecutable ni fusión del PR.


## 45. Orden atómico de invalidación al reconectar el feed — 2026-12-09

- La auditoría de la reconexión identificó una ventana pequeña: el stream publicaba `connected=True` antes de limpiar las marcas de frescura global y por símbolo de la sesión anterior. Un lector concurrente podía observar temporalmente conexión nueva junto con timestamps antiguos.
- Se corrigió el orden en `backend/app/services/binance_ticker_stream.py`: primero se limpian `last_message_at` y `last_message_at_by_symbol`; después se publica `connected=True`. No se elimina el histórico de cotizaciones ni se cambia la validación de datos.
- Commit: `2731a1150b09e92f3c7d72854ce59afc68ae0ed7`. CI exacto: run [48408369825](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48408369825), `completed/success`; job `tests` superado.
- PR #3 permanece abierto, draft, sin merge; base `feature/shared-python-persistence-runtime` intacta.
- Auditoría de integración: `main.py` captura un estado del stream para la API de salud, mientras que `PaperOrderEvaluationService.evaluate()` recibe flags y mapa de frescura como argumentos separados. El evaluador aún no tiene endpoint ni llamador de ciclo de trading. Por tanto, no se debe conectar todavía a un runtime que conserve esos argumentos a través de esperas externas: una desconexión/reconexión concurrente podría invalidar el snapshot mientras la evaluación sigue en curso.
- Próximo paso seguro: definir un contrato único e inmutable de estado del feed con identificador de sesión/generación y exigir revalidación de esa generación antes de devolver cualquier evaluación utilizable. Implementarlo solo cuando haya un consumidor concreto y pruebas de concurrencia que lo justifiquen; no introducir ahora un ciclo automático.
- Seguridad sin cambios: evaluación PAPER de solo lectura, política de riesgo `NOT_APPROVED`, sin fills/matching, sin SELL/SHORT ejecutables, sin claves privadas ni trading real. No modificar Android/APK ni fusionar PR #3.


## 46. Snapshot coherente del estado del feed entre hilos — 2026-12-09

- Auditoría: los endpoints síncronos de FastAPI pueden ejecutarse en worker threads mientras la tarea asyncio de Binance actualiza el stream. Un snapshot sin sincronización podía combinar valores de momentos distintos, aunque cada asignación individual fuera correcta.
- Se añadió un `threading.Lock` dedicado al estado observable del stream. `status()` copia bajo el mismo lock conexión, contadores, error y timestamps globales/por símbolo; el mapa de frescura se devuelve como copia independiente.
- Las publicaciones relacionadas ahora son atómicas para los lectores: apertura de sesión e invalidación de frescura; aceptación de cotización y actualización de timestamps/contador; rechazo y error; desconexión, error de conexión y contador de reconexiones. La ingestión de mercado permanece fuera del lock para no bloquear lectores durante su trabajo.
- Se añadió una prueba concurrente que retiene el lock durante una publicación y verifica que el lector de estado no termina hasta poder obtener el snapshot completo.
- Commits de código: `4d0afe48d59cf5e65fbb742483ed1d689061d67c` y `59305d1476f5366f847e1ccd2d13edcf0dc9fbee`.
- CI exacto del cambio de sincronización: run [48410274002](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48410274002), `completed/success`. CI exacto del commit con prueba: run [48410310239](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48410310239), `completed/success`.
- PR #3 permanece abierto y draft, sin merge; la rama base `feature/shared-python-persistence-runtime` no se ha cambiado. No se modificó Android/Kotlin/APK.
- Este cambio solo hace coherente la lectura del estado expuesto. No introduce identificador de sesión/generación ni conecta el evaluador a un ciclo automático; esa integración sigue bloqueada hasta tener un consumidor concreto y revalidación ante desconexiones concurrentes.
- Seguridad sin cambios: evaluación PAPER de solo lectura, riesgo `NOT_APPROVED`, sin fills/matching, sin SELL/SHORT ejecutables, sin MARKET, claves privadas ni trading real.
- Próximo paso: mantener separado el evaluador hasta diseñar un contrato de sesión/generación verificable para un consumidor real. Antes de ello, continuar auditoría del feed y sus límites; no crear un runtime automático ni avanzar a fill applier.


## 47. Auditoría de concurrencia entre snapshot del feed y evaluación PAPER — 2026-12-09

- Se releyeron `BinanceTickerStream`, `MarketDataHealthService`, `MarketDataService`, `PaperOrderEvaluationService`, `main.py` y las pruebas de stream, salud y evaluación.
- Confirmado: el stream publica snapshots coherentes entre hilos bajo `_status_lock`; limpia las marcas globales y por símbolo al abrir una conexión; solo actualiza frescura después de ingerir correctamente una cotización; y cancela la recepción pendiente al detener la tarea.
- Confirmado: la salud exige frescura por símbolo de la sesión actual. Una cotización persistida que aún esté dentro de su TTL no basta si el símbolo no recibió un evento aceptado en la conexión actual. La desconexión, feed detenido, mensajes antiguos y timestamps futuros degradan el estado.
- Las pruebas del evaluador verifican que otro símbolo no refresca la orden, que la ausencia/antigüedad/desfase futuro del mensaje bloquea la evaluación y que el resultado sigue siendo estrictamente read-only: `risk_policy=NOT_APPROVED`, `execution_authorized=false`, sin fills, posiciones ni cambios de ledger.
- Límite arquitectónico confirmado: el evaluador recibe `feed_enabled`, `feed_active`, `connected` y `last_message_at_by_symbol` como argumentos independientes. El snapshot atómico del endpoint de salud no se pasa directamente al evaluador y no existe todavía un consumidor de runtime para evaluarlo.
- Riesgo futuro, no fallo activo: si un consumidor captura esos argumentos y luego espera una consulta externa mientras el feed se desconecta/reconecta, el conjunto capturado podría seguir pareciendo reciente durante parte de la ventana de frescura aunque pertenezca a la sesión anterior. La comprobación de antigüedad no identifica por sí sola la generación de conexión.
- Decisión: auditoría sin cambios de código. No introducir ahora un identificador de sesión ni conectar el evaluador sin un consumidor real; evitar infraestructura sin uso. Cuando exista ese consumidor, pasar un único snapshot inmutable con generación de sesión y revalidar que la generación siga activa después de cada espera externa y antes de registrar una evaluación utilizable. Si cambia, descartar el resultado y volver a evaluar con un snapshot nuevo.
- No se conectó el evaluador al runtime ni se creó ciclo PAPER automático. No se modificó Android/Kotlin/APK. No se habilitaron matching/fills, SELL, SHORT, MARKET ni órdenes reales. La política de riesgo permanece `NOT_APPROVED`.
- PR #3 permanece abierto, draft y sin fusionar; no se modificó su rama base.
- Próximo paso: continuar auditoría de componentes con fallos reales y mantener el contrato de sesión como requisito de integración futura; no implementar hasta que exista un llamador concreto y pruebas de carrera reproducibles.


## 48. Revalidación de CI y auditoría de las métricas de riesgo — 2026-12-09

- HEAD comprobado en GitHub: `657fff615d571f4f606c41a5aa9d19993e03864e`, rama `feature/platform-neutral-domain-contracts`.
- CI exacto del commit: run [48414543461](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48414543461), `completed/success`. El job `tests` y todos sus pasos terminaron correctamente, incluidas migraciones SQLite/PostgreSQL, Docker/runtime smoke, suite PostgreSQL y validación del backup bundle.
- PR #3 sigue abierto, draft y sin fusionar. Base `feature/shared-python-persistence-runtime` sin cambios.
- Auditoría de solo lectura: se reexaminaron `risk_service.py`, `paper_position_service.py`, `portfolio_service.py`, los esquemas de riesgo, las rutas HTTP y `DISENO_POLITICA_RIESGO_PAPER.md`.
- Confirmado: `RiskAssessmentService.assess()` calcula `equity_used` con la suma del ledger de efectivo y `existing_exposure` con el nominal histórico de posiciones OPEN. No incorpora valoración de activos, PnL no realizado ni órdenes pendientes con reservas como exposición. La ruta `/api/v1/risk/position-size` devuelve una estimación `INFORMATIONAL_ONLY`; no aprueba simulación ni ejecución.
- Confirmado: `PaperPositionService.open_position()` reutiliza las constantes informativas 1 %/10 % como guarda interna para registrar posiciones, pero no es un endpoint de órdenes ni un flujo de ejecución/contabilidad PAPER; no genera fills, asientos de ledger ni consume reservas.
- Estos límites ya están explicados en la auditoría contable de `DISENO_POLITICA_RIESGO_PAPER.md`. No se encontró una regresión nueva que justifique cambiar código en este bloque. No se renombraron campos ni se alteraron fórmulas para evitar cambios de API antes de resolver el modelo contable.
- Decisión: mantener cualquier resultado como parcial e informativo; no aprobar la política de riesgo ni usar `equity_used` como equity total. La implementación de política versionada sigue pausada hasta disponer de efectivo conciliado, inventario derivado de fills, valoración fresca, PnL/comisiones sin duplicación y exposición que incluya reservas sin doble contabilización.
- No se conectó el evaluador al runtime; no se habilitaron matching/fills, SELL, SHORT, MARKET ni órdenes reales. No se modificó Android/Kotlin/APK.
- Siguiente paso: continuar auditoría de la integridad del ciclo de reservas y sus snapshots frente a reglas de mercado y costes; no avanzar a fill applier ni a ejecución hasta resolver política de riesgo y contabilidad.


## 49. Auditoría del ciclo de reservas y snapshots — 2026-12-09

- HEAD comprobado en GitHub: `9038bc06afcc6f14997c21e0be3d1db00068caf6`, rama `feature/platform-neutral-domain-contracts`.
- CI exacto: run [48416808453](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48416808453), `completed/success`; job `tests` completado.
- PR #3 permanece abierto, draft y sin fusionar. Base `feature/shared-python-persistence-runtime` sin cambios.
- Auditoría de solo lectura: `PaperCashReservationService.reserve()`, `PaperOrderService.cancel()`, `PortfolioService._active_reserved_cash()`, `PortfolioService.reconcile()`, modelos, migraciones 0013/0017/0022/0026 y pruebas de reservas.
- Confirmado: reservar bloquea primero la cartera y después la orden; cancela con el mismo orden de locks. La reserva, movimiento inicial `RESERVED`, proyección ACTIVE y snapshot de costes/reglas se crean en una transacción. La cancelación íntegra sin fills registra evento, movimiento `RELEASED`, resuelve la proyección, cierra la reserva y cancela la orden en una única transacción.
- Confirmado: los movimientos de reserva son append-only; la secuencia es única por reserva, el movimiento inicial es único, y referencias de fill/evento están ligadas a la misma orden mediante claves foráneas compuestas. La migración 0022 conserva cierres legacy como `LEGACY_CLOSED` sin inventar fills, postings ni liberaciones históricas.
- Confirmado: el cálculo de efectivo reservado deriva el remanente de movimientos `RESERVED - CONSUMED - RELEASED` y lo compara con la proyección mutable; inconsistencias bloquean el cálculo de efectivo disponible. La conciliación conserva el importe original como retención conservadora si falla la comprobación de reservas activas.
- Pruebas existentes cubren: idempotencia, claves reutilizadas entre órdenes, reserva duplicada, fondos insuficientes, snapshots inmutables, cambios de regla durante consulta externa, cancelación durante consulta PERCENT_PRICE, sobre-reserva concurrente, doble reserva concurrente, cancelaciones concurrentes y cancelación aunque el ledger esté corrupto.
- No se encontró una divergencia activa que justifique cambiar el código. Los límites de alcance permanecen explícitos: no existe consumo parcial ni fill applier; la conciliación actual valida reservas activas y el ledger, no pretende ser todavía una conciliación histórica integral de fills/inventario.
- No se modificó código operativo, Android/Kotlin/APK, reglas, políticas ni PR. No se conectó el evaluador al runtime ni se habilitó ejecución.
- Seguridad: PAPER continúa sin ejecución; riesgo `NOT_APPROVED`; sin fills/matching, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- Siguiente paso: auditar la frontera de cambios de estado de orden y reserva para asegurar que ningún estado legacy o ruta interna pueda dejar una reserva ACTIVE sin orden elegible, o cerrar una reserva sin movimiento correspondiente. Mantener el fill applier bloqueado hasta cerrar política de riesgo y contabilidad/inventario.


## 50. Auditoría de transiciones de órdenes y reservas — 2026-12-09

- HEAD comprobado antes de esta entrada: `28422dfb2811d041a2014f65c9ffb6f03ee8174f`, rama `feature/platform-neutral-domain-contracts`.
- PR #3 permanece abierto, draft y sin fusionar; base `feature/shared-python-persistence-runtime` sin cambios.
- Auditoría de solo lectura: `PaperOrderService.create/cancel`, `PaperCashReservationService.reserve`, `PortfolioService._active_reserved_cash/reconcile`, rutas FastAPI, modelos, migraciones 0022/0023 y pruebas de servicio.
- La superficie de escritura actual es limitada: creación de orden inicializa legacy y proyección en `AWAITING_PRICE`; reserva solo admite esa orden y crea cabecera ACTIVE, movimiento `RESERVED` secuencia 1 y proyección ACTIVE en una transacción; cancelación solo admite legacy y proyección `AWAITING_PRICE`, y si hay reserva exige ACTIVE, remanente íntegro y exactamente el movimiento inicial antes de crear `RELEASED` y resolverla atómicamente.
- Las pruebas existentes cubren cancelación con/sin reserva, cancelación idempotente y concurrente, colisión de clave, cancelación durante consulta PERCENT_PRICE, reserva concurrente y rechazo de órdenes canceladas/no elegibles. La reserva vuelve a comprobar estado y snapshot después de las esperas externas.
- `PortfolioService._active_reserved_cash()` actúa como barrera conservadora: para cada reserva ACTIVE exige orden legacy y proyección `AWAITING_PRICE`, proyección de reserva ACTIVE, movimiento inicial correcto, secuencia/moneda válidas y saldo remanente coincidente. Si algo no concuerda, bloquea el cálculo de efectivo disponible; la conciliación conserva la retención completa como fallback conservador.
- Migración 0022 representa las reservas históricas cerradas con `LEGACY_CLOSED`, sin inferir fills, asientos ni liberaciones. Migración 0023 reconstruye las proyecciones laterales a partir de los estados legacy. No se halló evidencia en el código de una ruta HTTP que exponga `reserve()` o una transición adicional del ciclo de órdenes; tampoco existe runtime automático que avance OPEN/PARTIALLY_FILLED/FILLED/EXPIRED/REJECTED.
- Limitación estructural, no fallo activo: las proyecciones de lifecycle y reservation-state son tablas mutables con checks de dominio, no una máquina de estados completa impuesta por triggers de base de datos. Actualmente solo las escriben los servicios auditados y las divergencias de reservas ACTIVE se detectan fail-closed al calcular efectivo. Antes de introducir nuevas transiciones (fills, expiración, rechazo, consumo parcial), será necesario centralizar el cambio de estado, registrar evento/movimiento y proyección en una transacción, y añadir constraints/pruebas de transición por backend.
- La función `PortfolioService.clear_for_tests()` elimina triggers append-only solo en su ruta de limpieza de bases SQLite aisladas y los restaura; PostgreSQL usa TRUNCATE solo en esa utilidad de pruebas. No es una ruta operativa ni un bypass accesible por API.
- Resultado: no se encontró un estado alcanzable por las rutas/servicios actuales que deje una reserva ACTIVE sin orden elegible o cierre una reserva sin movimiento correspondiente. No se modificó código ni Android/APK; no hay cambio funcional que justifique nueva implementación.
- Seguridad: PAPER sigue sin ejecución, riesgo `NOT_APPROVED`, evaluador read-only; sin matching/fills, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- Siguiente paso: auditar la frontera de idempotencia y atomicidad entre futuros eventos/fills y los libros de efectivo/base antes de diseñar el fill applier. No implementar transiciones futuras ni modificar el PR/base sin necesidad y autorización.


## 51. Auditoría de idempotencia y atomicidad de fills frente a los libros contables — 2026-12-09

- HEAD comprobado al iniciar este bloque: `0e6e8ee3997c1dcadea7fa298b148310235c68c2`, rama `feature/platform-neutral-domain-contracts`.
- PR #3 permanece abierto, draft y sin fusionar; head coincide con la rama y base `feature/shared-python-persistence-runtime` sigue en `292431d19f8a9213833ef1b6c4a2b83b22e16291`.
- Último CI de código verificado en este bloque anterior: run [48416808453](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48416808453), `completed/success`, SHA `9038bc06afcc6f14997c21e0be3d1db00068caf6`. El HEAD actual `0e6e8ee...` es un commit documental posterior; no se atribuye ese CI a dicho commit.
- Auditoría de solo lectura de `PaperFillModel`, `PaperExecutionEventModel`, `PaperCashReservationMovementModel`, `LedgerEntryModel`, migración 0021/0022, `PortfolioService`, `PaperPositionService` y arquitectura contable.
- Protecciones existentes: fill con clave idempotente única y secuencia única por orden; evento de ejecución con clave idempotente única; ambos historiales de ejecución son append-only mediante triggers SQLite/PostgreSQL. El movimiento de reserva `CONSUMED` exige fill y evento de la misma orden mediante FKs compuestas; índices únicos parciales impiden consumir dos veces un fill y duplicar liberación por evento/reserva.
- Límite importante: esas restricciones prueban unicidad y referencias, pero no garantizan por sí solas liquidación integral. `LedgerEntryModel` solo tiene una clave idempotente global; no tiene `fill_id`, FK compuesta al fill ni unicidad de posting por fill. Por tanto, la base de datos no puede demostrar actualmente que cada fill tenga exactamente un posting quote, ni impedir dos postings con claves diferentes para el mismo fill.
- Límite adicional: no existe `paper_asset_movements` ni un libro append-only de inventario base. `PaperFillModel` tampoco congela explícitamente `base_asset`, `quote_asset` y versión de regla de mercado. La arquitectura ya especifica que esas identidades deben quedar congeladas en fill y que el libro base y el posting quote se creen juntos.
- No se encontró servicio/applier que inserte fills ni que aplique movimientos a ledger/inventario. Las tablas de fill y evento son infraestructura persistente, no una ruta operativa activa. No se halló un defecto de producción actual ni un cambio de código justificado; la ausencia de FK/posting por fill y del libro base son dependencias estructurales para el futuro fill applier, no errores de una función actualmente habilitada.
- Requisitos previos al fill applier: (1) congelar acción, base/quote y rule id/version en fill; (2) introducir vínculo inequívoco fill↔posting quote, con unicidad y FK; (3) crear libro base append-only con un movimiento por fill; (4) consumir reserva BUY por importe liquidado exacto y liberar solo remanente; (5) bloquear inventario insuficiente para SELL; (6) coordinar fill, evento, reserva, ledger, inventario y proyecciones en una transacción, bajo orden fijo de locks; (7) probar duplicados, reintentos, concurrencia, rollback y conciliación en SQLite/PostgreSQL.
- No se implementó nada de lo anterior en este bloque. No se modificó código operativo, Android/Kotlin/APK, reglas ni PR. No se conectó el evaluador al runtime; riesgo sigue `NOT_APPROVED`; no matching/fills aplicados, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- Siguiente paso: revisar las pruebas y garantías de atomicidad transaccional/rollback en PostgreSQL y SQLite de los servicios actuales, y traducir los requisitos del fill applier en un contrato técnico comprobable. No implementar el applier ni alterar la base del PR.



## 52. Auditoría de atomicidad transaccional y rollback en SQLite/PostgreSQL — 2026-12-09

- HEAD comprobado al iniciar este bloque: `de3a0428b3f43b6e11c5afd1f43fe737ce8a60db`, rama `feature/platform-neutral-domain-contracts`.
- PR #3 permanece abierto, draft y sin fusionar; base `feature/shared-python-persistence-runtime` sin cambios.
- Auditoría de solo lectura de `DatabaseRuntime`, `PortfolioService`, `PaperOrderService`, `PaperCashReservationService`, `PaperPositionService`, pruebas de cartera/reservas/órdenes y fixture PostgreSQL.
- Confirmado: creación de cartera + asiento inicial, depósitos/retiros, creación/cancelación de órdenes, reserva + movimiento inicial + proyección, cancelación + movimiento RELEASED + evento + cierre de reserva, y apertura/cierre de posición usan `session_factory.begin()`. Las excepciones que salen del bloque hacen rollback de todas las escrituras de esa transacción; las colisiones de unicidad que se capturan se capturan fuera del bloque, después del rollback.
- Reserva obtiene primero snapshots de lectura y realiza PERCENT_PRICE/red externa fuera de la transacción; luego vuelve a abrir transacción, bloquea cartera y orden, y revalida elegibilidad, política/regla aprobada, snapshot, saldo y reservas antes de insertar. No mantiene una transacción abierta durante la llamada externa.
- Orden de locks observado: cartera antes de orden; cancelación sigue cartera → orden → reserva → proyección de reserva. Los movimientos de ledger también bloquean cartera primero. Esto mantiene una jerarquía coherente para los caminos auditados.
- PostgreSQL: `FOR UPDATE` proporciona serialización de filas; las pruebas dedicadas cubren retiros concurrentes, depósitos idempotentes, sobre-reserva, reserva duplicada y cancelación concurrente. El fixture de reservas crea un esquema aislado y aplica la cadena real de migraciones cuando `DATABASE_URL` es PostgreSQL.
- SQLite: el runtime configura `check_same_thread=False`, pero `FOR UPDATE` no bloquea filas en SQLite. Las transacciones siguen siendo atómicas, aunque la contención entre escritores puede producir errores de base de datos/bloqueo en vez de la espera serializada de PostgreSQL. No se debe tratar la prueba SQLite como sustituto de las pruebas de locks PostgreSQL.
- Cobertura faltante detectada: hay pruebas de invariantes, restricciones, idempotencia, concurrencia y fallos de validación; no se identificó una suite explícita de inyección de fallo después de cada escritura intermedia que compruebe el rollback integral de cada servicio. La semántica transaccional de SQLAlchemy sustenta el comportamiento, pero esa garantía merece pruebas de fallo inducido antes de introducir el fill applier.
- Resultado: no se encontró una ruta activa que confirme parcialmente los cambios contables auditados ni una divergencia de producción reproducible. No se modificó código operativo. La falta de pruebas de fallo inducido es una carencia de cobertura, no evidencia de corrupción. No se cambió Android/Kotlin/APK, políticas ni PR.
- Decisión: no añadir ahora cambios de locking específicos de SQLite ni introducir infraestructura de rollback sin un fallo reproducible. Antes del fill applier, añadir pruebas de fallo inducido que verifiquen atomicidad de orden, reserva, cancelación y ledger en SQLite y PostgreSQL; conservar pruebas de concurrencia reales PostgreSQL.
- Seguridad: PAPER sigue sin ejecución; riesgo `NOT_APPROVED`; sin fill applier, matching, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- Siguiente paso: auditar la atomicidad de las operaciones de ledger y posición y la integridad de las transacciones de migración/constraints; después consolidar un contrato de rollback para el futuro fill applier. No implementar ejecución ni modificar la base del PR.



## 53. Auditoría de atomicidad del ledger, evaluación de riesgo y posiciones internas — 2026-12-09

- HEAD al iniciar este bloque: `5ea817812995fd02712d2c9425409dd91f91f0ac`; rama `feature/platform-neutral-domain-contracts`.
- `PortfolioService.create()` inserta cartera y asiento `INITIAL_DEPOSIT` en la misma transacción. `deposit()`/`withdraw()` validan idempotencia, integridad del ledger, reservas activas y efectivo disponible bajo bloqueo de cartera; el asiento firmado se inserta en la misma transacción.
- `RiskAssessmentService.assess()` obtiene bloqueo de cartera, lee ledger y posiciones OPEN, calcula el resultado informativo e inserta `RiskAssessmentModel` dentro de una transacción. La decisión persistida continúa siendo `INFORMATIONAL_ONLY`; el endpoint no aprueba órdenes.
- `PaperPositionService.open_position()` bloquea cartera, comprueba clave idempotente y capacidad informativa, y escribe posición + auditoría OPEN en la misma transacción. `close_position()` bloquea cartera y posición y actualiza estado + auditoría CLOSE en la misma transacción. Las pruebas existentes cubren repetición idempotente, payload conflictivo, cierre repetido, rechazo de SHORT y aperturas concurrentes.
- Las pruebas de ledger cubren depósito/retiro, saldo negativo, repetición idempotente, clave conflictiva, reservas que no se pueden retirar, ledger corrupto y concurrencia PostgreSQL. Las restricciones de FK impiden borrar una posición con historial de auditoría.
- No se encontró una ruta parcial activa ni una inconsistencia reproducible que justifique cambiar estos servicios. La carencia de pruebas de fallo inducido a mitad de transacción identificada en la sección 52 también aplica aquí; se conserva como requisito de cobertura antes de integrar operaciones compuestas futuras.
- Límite de alcance: las posiciones internas no son fills ni inventario liquidado, no tienen endpoint de ejecución y no se conectan a órdenes PAPER. El cálculo de riesgo sigue usando ledger cash y nominal de posiciones internas como métricas parciales; no equivale a equity total ni a política de riesgo aprobada.
- Resultado: auditoría sin cambios de código operativo. No se modificó Android/Kotlin/APK, reglas ni PR. No se conectó el evaluador al runtime ni se habilitó ejecución.
- Seguridad: PAPER sin ejecución; riesgo `NOT_APPROVED`; sin fill applier, matching, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- Siguiente paso: auditar la cadena de migraciones y restricciones SQLite/PostgreSQL que protegen estos límites, especialmente diferencias de triggers, FKs, índices parciales y comportamiento de rollback. No implementar el fill applier ni alterar la base del PR.



## 54. Auditoría de migraciones y corrección de integridad referencial SQLite — 2026-12-09

- HEAD antes de la corrección: `8c84f494d0f6c6b12e1a41b2eaab92b173b6202a`; PR #3 abierto/draft/sin fusionar, base `feature/shared-python-persistence-runtime` SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`.
- Se revisó la cadena Alembic completa `0001`–`0026`, configuración `env.py`, modelos, índices parciales, FKs compuestas, triggers append-only/immutability, guards de identidad de activo, trade_action y PRICE_FILTER.
- Confirmado: índices parciales relevantes declaran predicados equivalentes para SQLite y PostgreSQL mediante `sqlite_where` y `postgresql_where`. Migraciones `0021`–`0026` crean triggers de inmutabilidad/validación específicos por dialecto; las migraciones 24–26 conservan NULL históricos sin inferir datos y protegen nuevas escrituras.
- Tests de migración específicos 0025, 0022, 0024 y 0026 prueban SQLite, datos legacy, rechazo de nuevas filas inválidas, inmutabilidad y downgrade. CI ejecuta además `alembic upgrade head` en SQLite y PostgreSQL; la suite PostgreSQL cubre restricciones/locks de ejecución. No se encontró una diferencia concreta en los predicados de índices o lógica de triggers revisados.
- **Defecto real encontrado:** `create_database_runtime()` no activaba `PRAGMA foreign_keys=ON` en conexiones SQLite. SQLAlchemy/SQLite no aplican FKs por defecto sin ese pragma. Los tests de migración habilitaban la opción manualmente, por lo que no representaban el runtime normal. En producción/local SQLite podían quedar inactivas FKs, FKs compuestas y políticas ON DELETE RESTRICT/CASCADE.
- Corrección aplicada en `backend/app/db/runtime.py`: listener SQLAlchemy `connect` exclusivo para dialecto SQLite que activa `PRAGMA foreign_keys=ON` en cada conexión DBAPI, incluidas reconexiones del pool. PostgreSQL no cambia.
- Test añadido en `backend/tests/test_database_runtime_factory.py`: verifica pragma activo, rechazo real de una referencia huérfana y persistencia de la activación después de disponer/reconectar el engine.
- Commits de código/test: `d31ebc05b88939eb62dc440c85a9ebf50869d463` y `4a45639c64bfbe6f1068ea729a866c5b9c0db286`. Pendiente CI del HEAD final.
- No se habilitó ejecución PAPER, no se creó fill applier, no se tocó Android/Kotlin/APK, no se aprobaron políticas de riesgo/costes ni se modificó la rama base/estado del PR.
- Siguiente paso: verificar CI completo del HEAD final exacto; si pasa, continuar con auditoría de FKs compuestas y triggers en ejecución, incluyendo la cobertura PostgreSQL directa de invariantes SQLite probadas en migraciones.


## 55. Auditoría de FKs compuestas y triggers PostgreSQL/SQLite — 2026-12-09

- HEAD auditado: `28949165fb2c2277abd07ef79d29e419a6d2eeae`; CI exacto `48422607676` completado con `success` sobre ese SHA. PR #3 sigue abierto, draft y sin fusionar; base `feature/shared-python-persistence-runtime` SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`, sin cambios.
- Revisión directa de migraciones `0021`–`0026`: FKs compuestas de movimientos de reserva hacia reserva/orden, fill/orden y evento/orden; FKs de fill hacia evento/orden; restricciones de unicidad para id+orden, secuencia, idempotencia, consumo por fill y liberación por evento/reserva.
- Confirmado en código: los índices únicos compuestos referenciados se crean antes de las FKs que dependen de ellos. Los índices parciales declaran expresamente predicados para SQLite y PostgreSQL. Las migraciones usan triggers SQLite y funciones/triggers PL/pgSQL separados para inmutabilidad de eventos/fills/movimientos, identidad base, trade_action y límites PRICE_FILTER.
- No se detectó una diferencia lógica concreta entre las ramas SQLite y PostgreSQL revisadas: las guardas de INSERT/UPDATE validan los mismos invariantes; PostgreSQL usa `IS DISTINCT FROM` para detectar cambios incluyendo NULL; las ramas de downgrade eliminan triggers y funciones correspondientes.
- CI del HEAD exacto ejecutó correctamente `alembic upgrade head` en SQLite y PostgreSQL y la suite completa con PostgreSQL 16. Esto valida sintaxis/aplicación de la cadena y compatibilidad de las pruebas existentes con PostgreSQL.
- Límite de cobertura confirmado: las pruebas específicas de migraciones 0022, 0024, 0025 y 0026 prueban directamente las guardas y la inmutabilidad en SQLite; no hay una batería equivalente de aserciones directas de esos triggers PL/pgSQL en PostgreSQL. La suite PostgreSQL actual cubre locks, restricciones/FKs y operaciones de servicios, pero no demuestra por sí sola cada rechazo de trigger de las migraciones 0021–0026. Se registra como brecha de cobertura, no como fallo observado.
- Resultado: no se encontró un defecto activo en las FKs compuestas, predicados de índices o lógica de triggers examinada. No se modificó código operativo, modelos, migraciones, Android/Kotlin/APK, reglas ni PR. No se habilitó ejecución ni se creó fill applier.
- Seguridad permanece sin cambios: PAPER sin ejecución; riesgo `NOT_APPROVED`; sin matching/fills aplicados, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- Próximo paso técnico recomendado: añadir pruebas PostgreSQL específicas, ejecutadas sobre las migraciones reales, que intenten insertar referencias cruzadas entre órdenes, mutar/borrar registros append-only y modificar base_asset/trade_action/PRICE_FILTER; verificar rechazo y rollback. Hacerlo antes de usar estos triggers como barrera del futuro fill applier. No implementar ejecución ni alterar la base del PR.


## 56. Pruebas directas de integridad PostgreSQL — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; commit de corrección de pruebas: `0d115cb7e275edc8d55eefd8ac9635e5fd6481e5`.
- CI exacto: [run 48426282761](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48426282761), asociado al SHA anterior, terminó `completed / success`.
- Job `tests`: `completed / success`. Pasaron la migración SQLite, migración PostgreSQL, validación de Docker Compose, build de imagen, smoke tests de runtime, suite PostgreSQL y validación del paquete completo de backup.
- La suite PostgreSQL falló en el intento anterior porque las pruebas esperaban solo `IntegrityError` al activar triggers PL/pgSQL con `RAISE EXCEPTION`; para esos rechazos PostgreSQL puede reportar `ProgrammingError`. La corrección limita el cambio a las expectativas de excepción de las pruebas, aceptando ambos tipos. No modifica triggers, migraciones ni lógica de producción.
- Resultado: las tres pruebas directas de integridad PostgreSQL quedaron validadas por CI. No se alteró el comportamiento de producción.

- Verificación adicional del HEAD vigente del PR: commit `2c2db20f0e85f143cb54457a10b519d50cb18978`; CI exacto [run 48426868702](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48426868702), `completed / success`. El job `tests` y todos sus pasos, incluido `Run tests against PostgreSQL`, terminaron `success`. Esta es la validación que corresponde al HEAD actual del PR; no se extrapola el resultado de un commit anterior.
- PR #3 permanece abierto, draft y sin fusionar. Base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`, sin cambios.
- Seguridad: PAPER sigue sin autorización de ejecución; evaluador read-only y riesgo `NOT_APPROVED`; sin fills aplicados, matching, órdenes reales, claves privadas ni dinero real.
- Siguiente paso: auditar la cobertura de rollback inducido en servicios transaccionales existentes (cartera, ledger, orden, reserva y cancelación) y añadir pruebas solo donde una brecha concreta pueda afectar la atomicidad. No implementar fill applier ni ciclo automático hasta aprobar política de riesgo y cerrar dependencias contables.

## 57. Pruebas de rollback inducido en reserva, cancelación y creación de órdenes — 2026-12-09

- Rama: `feature/platform-neutral-domain-contracts`; PR #3 permanece abierto, draft y sin fusionar. Base: `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`, sin cambios.
- Reserva: se añadió `test_reservation_rolls_back_if_failure_occurs_after_reservation_insert` en `backend/tests/test_paper_cash_reservation_service.py`. Inyecta un fallo después de insertar la reserva y comprueba que la transacción no deja reserva, movimiento ni proyección parciales y que la orden conserva AWAITING_PRICE. CI exacto [48427678336](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48427678336), SHA `dc4c7962c303f721b5ee55bb8d490cc643d0c6e9`: completed/success.
- Cancelación: se añadió `test_cancel_paper_order_rolls_back_if_failure_occurs_after_execution_event_insert` en `backend/tests/test_paper_order_service.py`. Inyecta el fallo después del evento y verifica rollback del evento y conservación de orden/lifecycle AWAITING_PRICE, sin evento CANCELLED ni cierre parcial de reserva. CI exacto [48428352130](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48428352130), SHA `2084c64d2353b5794d32ed87f38589d45589b2a2`: completed/success.
- Creación de orden: se añadió `test_create_paper_order_rolls_back_if_failure_occurs_after_order_insert` en el mismo archivo de pruebas; comprueba que el fallo tras insertar la orden no deja orden, lifecycle ni auditoría parcial. El primer CI [48429721286](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48429721286) detectó un defecto en otra prueba de cartera: faltaba importar `select` en `backend/tests/test_portfolio_api.py`. Se corrigió únicamente el import en el commit `f79e4ff279dd340bd53c9f20373c7411a8034d09`.
- **CI final del HEAD exacto:** [run 48430601471](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48430601471), SHA `f79e4ff279dd340bd53c9f20373c7411a8034d09`, completed/success. El job `tests` y todos sus pasos pasaron: migración SQLite, migración PostgreSQL, Docker Compose, build de imagen, runtime smoke, suite PostgreSQL y validación de backup.
- Alcance de los cambios: pruebas y un import de prueba; no se modificó lógica de producción, modelos, migraciones, reglas de trading ni Android/APK.
- Verificación PR #3 tras la corrección: head `f79e4ff279dd340bd53c9f20373c7411a8034d09`; abierto, draft, no fusionado; base sin cambios.
- Seguridad: PAPER sigue sin ejecución autorizada; riesgo `NOT_APPROVED`; sin fill applier, matching, órdenes reales, Binance privado, claves ni dinero real.
- Siguiente paso: continuar la auditoría de atomicidad/rollback de otros caminos transaccionales únicamente donde falten garantías relevantes; no implementar fill applier ni ciclo automático hasta aprobar política de riesgo y cerrar dependencias contables.


## 58. Cobertura de rollback de cartera y ledger; CI del HEAD actualizado — 2026-12-09

- Se añadieron pruebas de fallo inducido en `backend/tests/test_portfolio_api.py` para comprobar rollback de:
  - depósito, después de insertar y hacer flush del asiento de ledger;
  - retiro, después de insertar y hacer flush del asiento negativo;
  - creación de cartera, después del segundo flush, cuando ya se insertó el depósito inicial. La prueba verifica que no permanezcan ni la cartera ni el asiento inicial.
- La cobertura de retiro quedó validada en el commit `bf07ff2806fedc3453e31822eb8de176592048b7`, CI exacto [48432443456](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48432443456), completed/success.
- La prueba de creación de cartera quedó validada en el commit `740085bd84aba10d6d1fead52fcf46049ea48909`, CI exacto [48433367908](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48433367908), completed/success. No hubo ejecución pull_request ni estados combinados adicionales, pero la ejecución push vinculada al SHA exacto terminó success.
- Se comprobó después el HEAD del PR #3: `f392dc658f171952534f57c5928ad43935f9cd4f`. Su CI exacto [48434823770](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48434823770) terminó completed/success. El job `tests` y todos los pasos pasaron, incluidas migraciones SQLite/PostgreSQL, Docker Compose, build de imagen, runtime smoke, suite PostgreSQL y validación completa de backup.
- PR #3 continúa abierto, draft y sin fusionar. Rama `feature/platform-neutral-domain-contracts`; base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`, sin cambios.
- Resultado: las pruebas inducen excepciones después de escrituras intermedias y verifican que las transacciones no dejen datos parciales. No se modificó lógica operativa de producción, modelos, migraciones, reglas de trading ni Android/Kotlin/APK.
- Seguridad sin cambios: PAPER sin ejecución autorizada; riesgo `NOT_APPROVED`; el evaluador continúa read-only; sin matching/fill applier, SELL/SHORT/MARKET ejecutables, Binance privado, claves ni dinero real.
- Siguiente paso: revisar si apertura/cierre de posiciones internas necesitan pruebas de rollback inducido equivalentes. Solo añadirlas si existe una brecha real de cobertura; no implementar ejecución ni fill applier y no cambiar la base ni fusionar el PR.


## 59. Auditoría de exposición HTTP y arranque del runtime PAPER — 2026-12-10

- HEAD comprobado al iniciar: `4168a16027fc7840b9bf9986d5e0295f6a7ca217`; CI exacto [48435788182](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48435788182), completed/success.
- PR #3 permanece abierto, draft y sin fusionar. Base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`, sin cambios.
- Revisión de `backend/app/main.py`, `application_runtime.py`, `paper_runtime.py`, `PaperOrderEvaluationService` y rutas HTTP registradas.
- Confirmado: la API registra endpoints de estado, procedencia, salud de mercado, cartera virtual y evaluación/historial informativo de riesgo. No registra endpoints HTTP para crear/cancelar/evaluar órdenes PAPER ni para abrir/cerrar posiciones internas.
- `create_application_runtime()` y `create_paper_service_runtime()` construyen un grafo de servicios a partir de una fábrica de sesiones; no crean motores de base de datos, no leen configuración de ejecución, no inician tareas ni bucles de trading.
- `main.py` crea el runtime de aplicación, pero su lifespan solo inicia/paraliza el stream público de cotizaciones cuando está habilitado. No llama a `PaperOrderEvaluationService.evaluate()`, no inicia matching, fill applier ni ciclo PAPER.
- El evaluador sigue devolviendo explícitamente `execution_authorized=false`, `fills_created=false`, `positions_changed=false` y `ledger_changed=false`. Su presencia en el contenedor de servicios no equivale a una autorización ni a una ruta de ejecución.
- La API versionada exige token de operador Bearer de al menos 32 caracteres; si no está configurado responde 503 y si no coincide responde 401. El health check `/health` permanece público. Esta autenticación no habilita ejecución.
- Resultado: no se encontró exposición HTTP de operaciones PAPER ni arranque automático del evaluador/ciclo de trading. No se modificó código, configuración, Android/Kotlin/APK, reglas ni servicios. Auditoría de solo lectura.
- Límites de seguridad intactos: PAPER sin ejecución autorizada; riesgo `NOT_APPROVED`; sin matching/fill applier, SELL/SHORT/MARKET ejecutables, Binance privado, claves privadas ni dinero real.
- Siguiente paso: continuar auditoría de configuración de despliegue y secretos para confirmar que los modos por defecto permanecen seguros; no habilitar servicios de ejecución ni cambiar la base/fusión del PR.



## 60. Auditoría de despliegue, variables de entorno y protección de secretos — 2026-12-10

- HEAD auditado antes de los cambios: `7a12e32eb5932cbd802f31b4bb7874d024274664`; PR #3 abierto, draft y sin fusionar. Base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`.
- Archivos revisados: `.gitignore`, `.dockerignore`, `.env.example`, `Dockerfile`, `compose.yaml`, `backend/app/main.py`, `backend/app/db/runtime.py`, workflows Python y Android.
- Secretos/configuración: `.env` y `.env.*` están ignorados por Git y Docker; solo `.env.example` se permite explícitamente y contiene campos vacíos, no credenciales operativas. La plantilla indica generar valores aleatorios URL-safe. Compose exige `POSTGRES_PASSWORD` y `API_OPERATOR_TOKEN`; el token debe tener al menos 32 caracteres. No se encontró en el árbol de archivos ningún archivo con extensión de clave privada/keystore ni nombres típicos de credenciales; la búsqueda por rutas no sustituye un escaneo histórico de secretos.
- Docker: ejecuta como usuario no root `app`; persiste datos en volúmenes separados; publica el puerto solo en `127.0.0.1`; desactiva explícitamente `API_DOCS_ENABLED` y `MARKET_DATA_ENABLED`. La contraseña de PostgreSQL se usa en la URL de conexión; la plantilla recomienda caracteres URL-safe para evitar errores de parsing.
- Aplicación: `MARKET_DATA_ENABLED` tiene valor predeterminado `false`; documentación OpenAPI también queda desactivada por defecto. Si falta el token, rutas `/api/` responden 503; el token se compara con `hmac.compare_digest`. `/health` es el único endpoint público revisado. No se detectó una clave privada de Binance ni un endpoint de órdenes reales en esta configuración.
- CI: el workflow Android ya declara `permissions: contents: read`. El workflow Python no declaraba permisos explícitos; se endureció con `permissions: contents: read` en el commit `6a142379027dc2f6bc1bc8908fd2e77877850e9c`. Las credenciales visibles en el workflow son valores sintéticos de pruebas, no secretos de producción.
- Resultado: no se encontró un secreto operativo expuesto ni un modo de trading real activable desde la configuración revisada. Se aplicó únicamente el principio de mínimo privilegio al token de GitHub Actions. No se cambiaron Docker, Compose, variables de aplicación, Android ni la lógica de trading.
- Limitaciones: esta auditoría estática no puede demostrar la configuración de secretos/variables privadas de GitHub Actions ni de un futuro proveedor de hosting; tampoco equivale a un escaneo completo del historial Git. Antes de desplegar públicamente, usar secretos del proveedor, rotación, HTTPS/reverse proxy, firewall, copias de seguridad y nunca publicar el puerto directamente sin una capa de acceso segura.
- Seguridad permanece: PAPER sin ejecución; riesgo `NOT_APPROVED`; sin Binance privado, claves API, órdenes reales ni dinero real.
- Siguiente paso: verificar CI del commit de endurecimiento y del HEAD resultante exactos, y comprobar que PR #3 continúa abierto/draft con la rama base intacta. Después, auditar gestión de backups/restauración y exposición de red; no desplegar ni activar ejecución.



## 61. Auditoría del ciclo de backup y recuperación — 2026-12-10

- HEAD de código/documentación antes de este registro: `4f52d57a85a744330360aaedaa524b3b54742efd`; CI exacto [48437387880](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48437387880), `completed / success`. El workflow Python pasó incluyendo migraciones SQLite/PostgreSQL, Docker, suite PostgreSQL y validación del paquete de backup.
- Archivos revisados: `scripts/backup.sh`, `docs/BACKUP_RUNBOOK.md`, `docs/OFFSITE_BACKUP_DESIGN.md`, `backend/app/services/backup_storage.py`, `backend/app/services/backup_storage_r2.py`, pruebas de ambos adaptadores y el job `Validate complete backup bundle`.
- Generación local: `scripts/backup.sh` crea dump PostgreSQL custom y copias online SQLite mediante `sqlite3.Connection.backup()`; comprueba integridad SQLite, calcula SHA-256, empaqueta y cifra con `age` antes de publicar el archivo `.tar.age`. Usa `umask 077`, directorios restrictivos y elimina staging al terminar. El script requiere destinatario público age; la identidad privada no se pasa al servidor.
- CI de restauración: el workflow crea datos de prueba reales en PostgreSQL y ambos almacenes SQLite, genera identidad age efímera, ejecuta el script real, descifra el paquete, verifica `SHA256SUMS`, inspecciona el dump, restaura PostgreSQL en una base aislada y compara cartera/ledger. Restaura SQLite en archivos nuevos, comprueba `integrity_check`, verifica la firma Ed25519 con la clave recuperada y confirma que el anti-replay sigue rechazando un recibo duplicado. La ejecución exacta anterior terminó SUCCESS.
- Almacenamiento externo: el uploader provider-neutral solo acepta archivos regulares no vacíos `.tar.age`, usa escritura create-only, reintentos limitados de errores transitorios y descarga posterior para verificar tamaño y SHA-256. El adaptador R2 exige HTTPS al hostname oficial, usa `If-None-Match: *`, limita PutObject a 5 GiB y no implementa sobrescritura, listado ni borrado. Sus pruebas son simuladas/Stubber; no demuestran conectividad real con una cuenta Cloudflare.
- Límites importantes confirmados: no existe proveedor R2 conectado, transferencia off-site activa, programación automática, alertas, retención ni servidor de producción. Tampoco existe todavía un procedimiento automatizado único que restaure PostgreSQL y ambos SQLite juntos en un host independiente. La restauración CI valida los almacenes en entornos aislados, pero no equivale a un ensayo de recuperación ante desastre fuera del host.
- Resultado: no se encontró un defecto reproducible en el script local, verificación criptográfica, uploader o adaptador R2 que justifique cambiar código. Auditoría sin cambios operativos.
- Riesgo residual/decisión: antes de depender de estos backups, realizar un ensayo manual de restauración integral desde un objeto realmente almacenado fuera del host, medir RPO/RTO y definir retención/alertas. Mantener la copia privada age separada. No activar borrado automático ni dar por operativo el backup externo.
- Seguridad: PAPER sin ejecución; riesgo `NOT_APPROVED`; sin Binance privado, claves API, órdenes reales ni dinero real.
- Siguiente paso: auditar exposición de red, persistencia y recuperación de volúmenes del despliegue; no conectar R2 ni programar tareas hasta que exista un host/proveedor elegido y autorización explícita.



## 62. Auditoría de exposición de red y persistencia de volúmenes — 2026-12-10

- HEAD auditado: `aff0130a840e2770cd2975b448cc4247d8cfd6c3`; PR #3 permanece abierto, draft y sin fusionar. Base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`.
- Archivos revisados: `compose.yaml`, `Dockerfile`, `.dockerignore`, `.gitignore`, `scripts/backup.sh`, `docs/BACKUP_RUNBOOK.md` y workflow Python.
- Red Docker: PostgreSQL no declara `ports`, por lo que no se publica directamente en el host; la API publica `127.0.0.1:${APP_PORT:-8000}:8000`, no todas las interfaces. El API escucha `0.0.0.0` dentro del contenedor, que es necesario para la red Docker; no significa que el puerto del host esté expuesto globalmente. PostgreSQL se alcanza por el nombre interno `db`.
- Contenedores: la API corre como usuario no root `app`; no se observan modos `privileged`, montajes del socket Docker ni publicación de puertos para DB. La API y DB tienen política `restart: unless-stopped`; la migración es un servicio puntual.
- Persistencia: `postgres_data` monta `/var/lib/postgresql/data`; `runtime_data` monta `/var/lib/trading`, que aloja los dos registros SQLite. Son volúmenes nombrados de Docker Compose y sobreviven a la recreación normal de contenedores. El workflow CI ya elimina/recrea contenedores y confirma que ambos registros SQLite persisten; el job de backup prueba la copia y restauración en archivos nuevos.
- Hallazgo operativo importante (no defecto de código): `docker compose down -v` elimina los volúmenes nombrados y puede destruir PostgreSQL y ambos registros SQLite. No usarlo para reiniciar/actualizar el sistema ni ejecutar `docker volume prune` sin identificar y respaldar los volúmenes correctos. Para apagado ordinario, usar `docker compose down` sin `-v`; para reinicio, `docker compose restart`. Antes de migraciones o mantenimiento, crear y verificar un backup cifrado.
- Límites: los volúmenes nombrados no equivalen a almacenamiento externo ni garantizan supervivencia ante pérdida del host/disco. No se verificó un host real ni configuración de firewall, TLS/reverse proxy, cifrado del disco, snapshots o política del proveedor. La API solo está ligada a localhost; para acceso remoto futuro se necesitará un reverse proxy HTTPS autenticado y firewall restrictivo, no cambiar el bind a `0.0.0.0` directamente.
- Resultado: no se encontró una exposición de red o defecto de persistencia que requiera cambios de código/Compose. No se modificaron archivos de despliegue, volúmenes, Android, lógica PAPER ni secretos.
- Seguridad: PAPER sin ejecución; riesgo `NOT_APPROVED`; sin Binance privado, claves API, órdenes reales ni dinero real.
- Siguiente paso: mantener despliegue local/no desplegado hasta elegir host/proveedor. Si el usuario decide desplegar, preparar un procedimiento seguro de instalación y recuperación con prueba de restauración y acceso HTTPS; no publicar puertos ni borrar volúmenes.



## 63. Auditoría del recorrido de cotizaciones y conflicto de eventos duplicados — 2026-12-10

- HEAD inicial: `9beb4da9b572a9636108ae2ddd2f0f1c924418d2`; CI exacto [48438414301](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48438414301), completed/success. PR #3 abierto, draft y sin fusionar; base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`.
- Archivos auditados: `market_data_service.py`, `binance_ticker_stream.py`, `market_data_health_service.py`, `paper_order_evaluation_service.py`, `db/models.py`, pruebas de market data/feed/health/evaluación y selector PERCENT_PRICE.
- Ingesta: solo admite evento `24hrTicker`, símbolo con formato válido, timestamp de evento entero positivo, precios bid/ask/last positivos, finitos y con máximo 8 decimales; rechaza spread invertido, datos de más de 5 s y desfase futuro superior a 2 s. La persistencia usa Decimal y una clave única por símbolo/proveedor/timestamp de evento.
- Lectura: obtiene el evento de timestamp más reciente por símbolo y vuelve a comprobar antigüedad y tolerancia futura. El evaluador lee la cotización dentro de su transacción de auditoría; BUY LONG usa ask. El evaluador no crea fills ni modifica orden, posición o ledger.
- Feed: solo acepta símbolos suscritos y actualiza la frescura por símbolo después de que `MarketDataService.ingest_binance_ticker()` haya terminado correctamente. La apertura de una conexión invalida frescura anterior antes de marcar conexión activa. Estado y timestamps se publican como snapshot bajo lock para lectores FastAPI en otros hilos.
- Salud: combina conexión/actividad, mensaje reciente por símbolo y snapshot persistido; los estados desconectado, detenido, sin datos, obsoleto o inválido no se presentan como saludables. La salud nunca autoriza ejecución.
- Evaluación: requiere mensaje de feed del símbolo de la orden con ventana máxima de 10 s y tolerancia futura de 2 s; la cotización persistida mantiene su TTL de 5 s. PERCENT_PRICE se consulta fuera de la transacción, luego orden/regla se vuelven a leer bajo lock y la evidencia se revalida al momento de decisión.
- Hallazgo corregido: si un mismo símbolo/proveedor/timestamp se recibía con precios diferentes, la inserción anterior encontraba la fila existente y devolvía la nueva cotización como aceptada aunque la base conservara los precios anteriores. El stream podía marcar como aceptado un evento que no coincidía con el snapshot persistido. Ahora el replay idéntico sigue siendo idempotente, pero precios distintos para la misma identidad temporal levantan `InvalidMarketQuoteError`; el stream lo cuenta como rechazado y no renueva frescura. Añadida prueba `test_same_source_event_with_different_prices_is_rejected`.
- Commits de código/prueba: `c69e4d4189f0862334c5f546c0ca6c7b5d07b20a` y `7dd367df7396e901f80c24e89762b08178832bee`.
- Limitación futura, no defecto activo: el evaluador recibe por separado flags de conexión y mapa de timestamps; no lleva un identificador inmutable de generación de sesión. Como actualmente no tiene endpoint ni caller conectado al runtime, no existe ciclo de evaluación activo que explote esa ventana. Antes de conectarlo a un consumidor real, pasar snapshot de sesión/generación y comprobar que no cambió tras cada espera externa y antes de aceptar la evaluación.
- Resultado de seguridad: permanece `risk_policy=NOT_APPROVED`, `execution_authorized=false`, sin fills, cambios de posiciones o ledger. No se conectó el evaluador al runtime; sin matching/fill applier, Binance privado, claves API ni dinero real.
- CI: al consultar push, pull_request y estados combinados del HEAD `7dd367df7396e901f80c24e89762b08178832bee`, todavía no había ejecución ni status asociado. No declarar superada la nueva prueba hasta verificar CI del SHA exacto. La CI exitosa anterior [48438414301](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48438414301) corresponde al HEAD previo, no incluye esta corrección.
- Siguiente paso: verificar que CI se inicia y termina sobre el SHA exacto; si pasa, continuar con auditoría de trazabilidad de fuente/tiempos y contrato entre snapshot del feed y decisión, sin conectar ejecución.



## 64. Auditoría de fuentes externas PERCENT_PRICE y trazabilidad temporal — 2026-12-10

- Revisión sobre HEAD posterior a la corrección de cotizaciones, cuya prueba de código CI pasó en run `48439043590` (SHA `7dd367df7396e901f80c24e89762b08178832bee`) y documentación CI en run `48439122426` (SHA `56c5301f71058b5ebbe8e487cc2d2804681d60d9`).
- Servicios revisados: `binance_reference_price_service.py`, `binance_average_price_service.py`, `binance_last_trade_service.py`, `binance_trade_vwap_service.py`, `percent_price_reference_selector.py`, `percent_price_evaluator.py` y la integración read-only en `paper_order_evaluation_service.py`.
- Referencia primaria: valida símbolo de respuesta, timestamp entero en milisegundos, precio Decimal positivo/finito, metadata de cálculo reconocida (`ARITHMETIC_MEAN` con bucketCount/width válidos o `EXTERNAL` con ID), tamaño/JSON de respuesta y frescura 5 s con tolerancia futura 2 s. La ausencia explícita -2043 permite fallback; errores de red, formato o metadata desconocida no se tratan como ausencia.
- Promedio Binance: valida intervalo exacto `mins`, `closeTime`, precio positivo/finito y frescura 10 s con tolerancia futura 2 s. Nunca sustituye un intervalo distinto ni utiliza `lastPrice` o VWAP 24h.
- Última operación: solo fallback para `avgPriceMins=0`; exige exactamente un registro, ID/timestamp válidos, precio positivo/finito y timestamp dentro de 5 s/2 s.
- VWAP aggTrades: ventana rolling exacta de hasta 1440 minutos, IDs y tiempos monotónicos, sin duplicados, precio/cantidad positivos y finitos, operaciones dentro de la ventana, límite de 100 páginas y fallo cerrado si no demuestra completitud o no hay operaciones. Una página posterior que excede el fin fijo de ventana se rechaza; puede provocar falso negativo, pero no se acepta una ventana incompleta.
- Selector: prioridad referencePrice → avgPrice de intervalo exacto → last trade para intervalo cero o VWAP completo para intervalo positivo. No transforma errores de red/validación en un fallback permisivo; solo la ausencia explícita o mismatch exacto del intervalo conduce al fallback previsto.
- Evaluador PERCENT_PRICE: comprueba estado y versión validada de regla, símbolo de referencia, fuente admitida, intervalo compatible, precio Decimal positivo/finito, orden temporal source/received y antigüedad en momento de decisión. Multiplicadores y límites se calculan con Decimal.
- Integración: consulta externa fuera de transacción/locks; después reabre transacción, bloquea cartera/orden y vuelve a comprobar snapshot de orden y regla aprobada/versionada. Recalcula frescura de referencia con el reloj de decisión tras espera externa. Una fuente no verificable bloquea; no autoriza ejecución.
- No se encontró un defecto reproducible adicional en estos proveedores. No se hicieron cambios de código ni de configuración. No se conectó el evaluador al runtime.
- Limitación operativa conocida: el evaluador aún recibe estado del feed como argumentos separados y no incluye generación inmutable de sesión. Como sigue sin endpoint/caller activo, no es un fallo activo. Antes de cualquier integración futura, exigir snapshot de sesión/generación y descartar evaluación si cambia tras I/O externo o antes de confirmar resultado.
- Estado inmutable: `risk_policy=NOT_APPROVED`, `execution_authorized=false`, sin fills, sin cambios de posición/ledger, sin Binance privado, sin claves API ni dinero real.
- Resultado: auditoría sin cambios; la última CI completa disponible cubre SHA `56c5301f71058b5ebbe8e487cc2d2804681d60d9`, run `48439122426`, SUCCESS. Esta sección documental nueva requiere su propia verificación CI antes de declararse validada.
- Siguiente paso: auditar la persistencia y trazabilidad de cada evaluación (snapshot de orden/regla/cotización, clave idempotente, payload append-only y consulta histórica) sin activar ciclo automático.

## 65. Auditoría de persistencia, idempotencia y trazabilidad de evaluaciones PAPER

- Verificación de continuidad: el commit previo de auditoría e17d8de85d4ca771365a523d7a32ed85efedef66 sí obtuvo CI después de la comprobación inicial: run 48440044619, push, completed/success. PR #3 permanece abierto, draft y sin merge; base feature/shared-python-persistence-runtime sin cambios.
- Persistencia existente: paper_order_evaluations guarda order_id, decisión, clave idempotente, created_at y un payload JSON. Tiene FK restrictiva a la orden e índice por order_id. La unicidad de idempotency_key evita duplicados, y los tests existentes cubren repetición de la misma cotización y concurrencia PostgreSQL.
- Evidencia incluida en el payload: identidad de orden, símbolo, side, trade_action, tipo, límite, decisión/motivo, proveedor y timestamp de evento de cotización, bid/ask y precio de referencia, evidencia PERCENT_PRICE (fuente, intervalo, precio, timestamps, límites, resultado, metadata y versión de regla cuando existe), timestamp de último mensaje por símbolo y flags explícitos de no autorización/no fill/no cambios contables.
- Límite de trazabilidad identificado: el payload no conserva todavía cantidad ni stop_price, ID de la fila market_quotes, last_price ni received_at de esa cotización; tampoco congela el snapshot completo de filtros de regla (por ejemplo base/quote, tick/step y límites). La clave idempotente deriva de orden, acción, side, evento de cotización o estado sin cotización, evidencia PERCENT_PRICE y decisión; no incorpora cantidad/stop_price. Los servicios actuales no modifican esos campos de una orden ya creada, pero el snapshot incompleto debe corregirse antes de usar este historial como evidencia suficiente para reconstrucción o integración futura. No se amplió este contrato en este bloque para evitar cambios de alcance sin necesidad operativa.
- Consulta histórica: no se encontró un servicio/endpoint HTTP de lectura de historial de evaluaciones. La persistencia permite consultar por order_id, pero no existe una API de historial expuesta. Esto es una capacidad futura, no un fallo del modo actual de diagnóstico.
- Defecto corregido: aunque el modelo y el evaluador describían las evaluaciones como append-only, la migración 0007_paper_order_evaluations.py no creaba triggers de inmutabilidad. Por tanto UPDATE/DELETE directos sobre el historial no estaban bloqueados por la base de datos.
- Corrección: nueva migración 0027_paper_order_evaluations_append_only.py, con triggers SQLite BEFORE UPDATE/DELETE y trigger PostgreSQL BEFORE UPDATE OR DELETE, más downgrade que elimina exactamente esas protecciones. Se agregó prueba de migración SQLite y prueba directa PostgreSQL para ambos tipos de mutación.
- El historial sigue sin ser un registro de ejecución: las decisiones continúan NOT_APPROVED; no se crean fills, no cambian posiciones ni ledger y no se conecta el evaluador a runtime/ciclo automático.
- Resultado de este bloque: corrección de integridad aplicada; pendiente CI del nuevo HEAD exacto. No declarar superada hasta comprobar el run de ese SHA y verificar los pasos SQLite, PostgreSQL, Docker, runtime y backup.
- Siguiente auditoría, después de CI: revisar cómo completar el snapshot de evaluación (cantidad/stop, identidad de cotización y snapshot de regla) sin crear endpoint ni conectar ejecución.
## 66. Corrección complementaria de idempotencia y snapshot completo de evaluación — 2026-12-10

- Seguimiento de la sección 65: la revisión del código detectó que una orden podía cambiar limit_price, quantity o stop_price entre evaluaciones manteniendo el mismo evento de mercado y decisión. Como esos campos no formaban parte de la clave SHA-256, la segunda llamada podía devolver el payload anterior y ocultar el snapshot nuevo.
- Corrección de servicio en db370578ef3570131b956d6c1a801a0ac6ca7848: el snapshot de TOCTOU ahora también compara quantity y stop_price; la clave idempotente incorpora identidad/símbolo/acción/dirección/tipo/cantidad/stop/límite de orden, identidad y parámetros de regla, y valores y timestamps de cotización.
- Payload ampliado: quantity y stop_price; snapshot completo de regla de mercado con identidad, activos, versión, filtros y datos de aprobación; last_price y quote_received_at; estado enabled/active/connected del feed. Se conservan las evidencias PERCENT_PRICE y los flags de no ejecución.
- Prueba nueva en test_paper_order_evaluation.py: cambia límite, cantidad y stop manteniendo la misma cotización y decisión; exige IDs de evaluación distintos, payloads con los valores respectivos y dos filas persistidas.
- Las protecciones append-only SQLite/PostgreSQL ya estaban cubiertas por la migración 0027 y su prueba específica SQLite, además de la prueba PostgreSQL; no se modificaron en este seguimiento.
- No se creó endpoint/servicio de consulta histórica. El historial sigue siendo interno y no se conectó el evaluador al runtime. La generación inmutable de sesión del feed continúa como requisito antes de una futura integración.
- Commits de código/prueba: db370578ef3570131b956d6c1a801a0ac6ca7848 y 6173cf29794e60e7acf69086e2dfaf25a7480172. CI del SHA de prueba estaba en curso al registrar esta sección; verificar el resultado exacto antes de declarar superado.
- Estado operativo inmutable: risk_policy=NOT_APPROVED, execution_authorized=false, sin fills, sin cambios de posición/ledger, sin ciclo automático, sin claves privadas ni dinero real.
- Siguiente paso: verificar CI del código y de esta documentación; luego auditar coherencia entre generación de sesión del feed, cotización aceptada y decisión persistida. No implementar matching/fill applier.


## 67. Idempotencia de evaluación: evidencia de frescura del feed — 2026-12-10

- HEAD de código/prueba: `2f1405f97d02c137abbb9e44b922f83df8748f2d`. CI exacto [48442241814](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48442241814), evento push, `completed / success`. Se verificó el SHA exacto y el job completo: instalación, migraciones SQLite/PostgreSQL, configuración y build Docker, runtime smoke, suite PostgreSQL y validación del paquete de backup, todo SUCCESS.
- Hallazgo: la clave idempotente de `PaperOrderEvaluationService` ya incorporaba orden, cotización, regla, evidencia PERCENT_PRICE y decisión, pero no incorporaba `feed_enabled`, `feed_active`, `connected` ni `last_message_at`. Dos evaluaciones con el mismo resto de evidencia, pero con distinta frescura/estado del feed, podían reutilizar una fila previa y devolver un payload con evidencia de feed obsoleta.
- Corrección en `backend/app/services/paper_order_evaluation_service.py`: se incorpora a la clave un componente estable `feed_key` con los tres flags booleanos y el timestamp ISO del último mensaje; cuando no existe timestamp se usa el marcador `NO_FEED_MESSAGE`. Así, cambios en estado o frescura del feed producen una identidad idempotente distinta.
- Prueba añadida: `test_changed_feed_freshness_snapshot_creates_distinct_evaluation`. Mantiene la misma orden y cotización, cambia el timestamp del último mensaje manteniendo la decisión, y comprueba IDs diferentes, timestamps respectivos y dos filas persistidas.
- Commits de implementación y prueba: `b402bed42346468ebd914aa0bec6b0785815df49` y `2f1405f97d02c137abbb9e44b922f83df8748f2d`. CI exacto del segundo commit: run `48442241814`, SUCCESS.
- Esta corrección completa la trazabilidad de los flags/timestamp del feed en la identidad idempotente, pero no introduce una generación inmutable de sesión. Antes de conectar el evaluador a cualquier consumidor/runtime futuro, seguirá siendo obligatorio capturar un identificador de generación y descartar/repetir la evaluación si cambia tras I/O externo o antes de confirmar el resultado.
- El evaluador permanece estrictamente read-only: `risk_policy=NOT_APPROVED`, `execution_authorized=false`, sin fills, cambios de posiciones o ledger. No hay endpoint ni ciclo automático de evaluación; sin matching/fill applier, Binance privado, claves API ni dinero real.
- PR #3 permanece abierto, draft y sin fusionar. La rama base no se modifica. No se ha realizado merge ni activación operativa.
- Siguiente paso: auditar la coherencia entre generación de sesión del feed, cotización aceptada y decisión persistida. No implementar matching/fill applier ni conectar el evaluador al runtime.


## 68. Auditoría de coherencia entre sesión del feed, cotización y evaluación — 2026-12-10

- HEAD auditado: `d38eae5db029fbf3032a69fe999e417f493a9fd6`; CI exacto [48442780487](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48442780487), completed/success. PR #3 permanece abierto, draft y sin fusionar; base `feature/shared-python-persistence-runtime`, SHA `292431d19f8a9213833ef1b6c4a2b83b22e16291`.
- Archivos revisados: `binance_ticker_stream.py`, `paper_order_evaluation_service.py`, `paper_runtime.py`, `main.py`, pruebas de stream y evaluación, y `MarketDataService`.
- Protección existente: al abrir una nueva conexión, el stream borra `last_message_at` y `last_message_at_by_symbol` antes de publicar `connected=True`, todo bajo `_status_lock`. `status()` devuelve una copia coherente del estado y del mapa por símbolo. Los mensajes solo renuevan frescura después de que la ingesta y persistencia de la cotización terminan correctamente.
- Límite detectado: `MarketFeedStatus` no contiene un identificador monotónico de sesión/generación. `PaperOrderEvaluationService.evaluate()` recibe `feed_enabled`, `feed_active`, `connected` y `last_message_at_by_symbol` como argumentos independientes; no puede comprobar si pertenecen a la misma generación cuando la evaluación termina.
- Ventana potencial: un consumidor futuro podría capturar un snapshot válido, iniciar la consulta externa PERCENT_PRICE y, durante esa espera, el stream podría desconectarse/reconectarse. El evaluador revalida el reloj, la cotización y la regla, pero no puede saber que cambió la generación de conexión; por ello no puede descartar de forma explícita la evidencia capturada antes de la reconexión.
- Comprobación de alcance: `paper_runtime.py` únicamente compone `PaperOrderEvaluationService`; no llama a `.evaluate()`. `main.py` no expone endpoint de evaluación ni ciclo PAPER automático. Por tanto, la ventana es una dependencia de diseño para una futura integración, no un fallo activo alcanzable por el flujo actual.
- Decisión: no cambiar código en esta auditoría. Añadir generación ahora, sin consumidor que la capture y revalide, no cerraría por sí sola la ventana TOCTOU y ampliaría el alcance innecesariamente.
- Requisito obligatorio antes de futura integración: exponer un snapshot inmutable de feed que incluya `session_generation` y timestamps por símbolo; incrementar la generación en cada nueva conexión; capturar ese snapshot de forma atómica; después de cada espera externa y justo antes de persistir la evaluación, comparar la generación actual con la capturada. Si difiere, descartar la evidencia y volver a evaluar desde un snapshot nuevo. El contrato debe evitar mezclar flags de una sesión con timestamps de otra.
- No se conectó el evaluador al runtime, no se creó ciclo automático y no se implementó matching/fill applier. Se mantienen `risk_policy=NOT_APPROVED`, `execution_authorized=false`, sin fills, cambios de posiciones o ledger, sin Binance privado, claves API ni dinero real.
- Siguiente paso: auditar la relación de identidad entre la cotización persistida y el mensaje de feed que la declara fresca; exigir que el timestamp/evento y la generación de sesión correspondan antes de cualquier integración futura.

## 69. Cambio aprobado de arquitectura: motor principal local en Android — 2026-12-10

- Decisión explícita del usuario: prefiere que el motor principal funcione dentro de Android.
- D-003 pasa a Android como plataforma operativa local; D-004 define Python/Chaquopy para dominio y análisis, con Kotlin como supervisor Android; D-005 establece persistencia local transaccional como fuente de verdad del modo PAPER. FastAPI/PostgreSQL se conservan para desarrollo, pruebas e integración remota opcional, no como dependencia operativa.
- Arquitectura objetivo: Kotlin gestiona interfaz, permisos, notificaciones, ciclo de vida, conectividad y recuperación; Python/Chaquopy ejecuta dominio, análisis, estrategia, riesgo y simulación PAPER; SQLite local es la opción inicial de persistencia a validar.
- El cambio elimina la necesidad de contratar un servidor para el ciclo local. A cambio, el sistema depende de que el dispositivo esté disponible y Android puede limitar procesos, red y ejecución en segundo plano. No se promete funcionamiento 24/7.
- El ciclo continuo deberá iniciarse por acción explícita, con notificación persistente y controles visibles. Antes de programarlo hay que validar el tipo de Foreground Service y permisos para las versiones Android objetivo y políticas de distribución. WorkManager queda reservado para tareas diferibles, no para mantener el feed WebSocket.
- Recuperación obligatoria: al perder red, morir el proceso, reiniciar el teléfono o volver de suspensión, reconstruir desde persistencia, reconciliar estado y reanudar solo si todas las comprobaciones son válidas; de lo contrario permanecer PAUSED/STOPPED.
- No se ha modificado código Android ni se ha afirmado que exista ya un servicio continuo o un ciclo PAPER local. El prototipo actual sigue siendo diagnóstico. Tampoco se ha trasladado FastAPI/SQLAlchemy íntegramente a Android ni se ha habilitado ejecución real.
- Límites inmutables: solo PAPER; sin claves privadas de exchange ni órdenes reales; política de riesgo sigue NOT_APPROVED; no matching/fill applier ni ciclo autónomo hasta resolver las puertas contables y de riesgo ya documentadas.
- Criterios de aceptación antes de declarar operativo: persistencia SQLite transaccional y migraciones; recuperación tras muerte del proceso/reinicio; idempotencia; sesiones del feed; notificación y controles del servicio; gestión de batería/red; pruebas prolongadas en dispositivo; conciliación de ledger e inventario.
- Base técnica consultada: documentación oficial Android sobre servicios en primer plano, restricciones de inicio y tipos/permisos. Android 14+ exige declarar tipo y permisos adecuados; Android 12+ restringe iniciar FGS desde segundo plano; el servicio sigue sujeto a terminación/restricciones del sistema. Referencias: https://developer.android.com/develop/background-work/services/fgs y https://developer.android.com/develop/background-work/services/fgs/service-types.
- Este cambio es una decisión de arquitectura/documentación; requiere CI de los documentos actualizados. PR #3 permanece abierto, draft y sin merge; no cambiar rama base.

## 70. Validación estricta de decimales y prueba PAPER SQLite en Android — 2026-12-10

- Commit de código: `e8f21b7fb25408ecf98a7149396d4bd3932cc620`.
- CI del SHA exacto: Python checks [48557737206](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48557737206) **SUCCESS**; Android prototype checks [48557737268](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48557737268) **SUCCESS**. Ambos jobs terminaron sin pasos fallidos.
- En `engine/trading_engine/local_store.py`, el parser de importes en texto ahora exige dígitos ASCII y punto decimal; rechaza espacios, signo `+`, coma, notación exponencial y caracteres Unicode visualmente similares. La lectura del ledger también valida que el dato persistido sea texto decimal canónico; si detecta corrupción, bloquea la lectura económica en lugar de reparar o reinterpretar el valor.
- Se añadieron pruebas para entradas inválidas y para importes persistidos manipulados.
- El smoke Android de `android/app/src/main/python/android_smoke.py` ahora crea una cartera en `SQLitePaperStore`, registra un depósito de `0.00000001` USDT con clave idempotente, cierra/reabre el almacén, comprueba el saldo exacto mediante `Decimal`, verifica almacenamiento SQLite como `TEXT` y rechaza formatos no canónicos. La prueba host también ejecuta este escenario.
- Se sustituyó un UPSERT que podía no estar disponible en SQLite antiguo por INSERT/UPDATE compatible con el mínimo Android declarado.
- Artefacto Android generado por la ejecución SUCCESS: `trading-inteligente-android-debug`, artefacto ID `16411500593`, ZIP 26.37 MB, asociado al SHA exacto anterior. Caduca el 2026-12-17. [Abrir ejecución y artefacto](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48557737268).
- Alcance de la evidencia: CI valida build y smoke automatizado en el entorno de Actions; **no acredita ejecución del APK en el teléfono físico**. La validación Chaquopy/SQLite del dispositivo sigue pendiente, incluyendo cierre forzado/reinicio y lectura del resultado `decimal_persistence`.
- No se habilitó ciclo PAPER automático, matching/fill applier, Binance privado, claves API ni operaciones reales. La política de riesgo continúa `NOT_APPROVED`; `execution_authorized=false`.
- PR #3 permanece abierto, draft y sin fusionar. Base `feature/shared-python-persistence-runtime`; no se ha hecho merge.
- Siguiente paso: instalar el APK de este artefacto en el Android objetivo y ejecutar la comprobación diagnóstica. No declarar validada la persistencia PAPER real hasta observar el resultado del dispositivo.


## 71. Auditoría de inventario, fills y reservas de efectivo — 2026-12-10

- HEAD de código auditado: `272a9d4c7c77ae173ca4d0d40ab54d7020cdeffb`. PR #3 continúa abierto, draft y sin fusionar; base `feature/shared-python-persistence-runtime` sin cambios.
- Evidencia de CI para el HEAD exacto: Python checks [48584801542](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48584801542), push, completed/success. La corrección intermedia `8e261219` tuvo un intento fallido; el test fue completado en el commit posterior y el HEAD final quedó SUCCESS. No se declara CI de Android para este cambio porque el diff fue exclusivamente backend/tests/documentación.
- Fills: `PaperFillModel` conserva quantity, price, quote_quantity, fee_amount/currency, source_quote_id, execution_event_id, fill_sequence e idempotency_key. Tiene unicidad por clave idempotente y por (order_id, fill_sequence), FK compuesta fill→evento/orden, checks de cantidades/precio/fee y triggers append-only SQLite/PostgreSQL.
- Límite del contrato actual de fill: no congela explícitamente `trade_action`, `base_asset`, `quote_asset` ni la identidad/versión de la regla de mercado. El símbolo por sí solo no sustituye esa identidad.
- Inventario: no existe modelo, migración ni tabla `paper_asset_movements` implementada. Por tanto, no hay libro append-only del activo base ni forma fiable de derivar unidades disponibles exclusivamente desde fills contabilizados.
- Efectivo: `LedgerEntryModel` tiene idempotencia global, pero no una FK `fill_id` ni unicidad de posting por fill. La base no puede demostrar actualmente una relación uno-a-uno entre cada fill y su posting de efectivo.
- Posiciones: `PaperPositionService` abre posición a partir de una solicitud interna y escribe posición + auditoría; el cierre solo cambia estado y añade auditoría. No consume reserva, no crea fill, no mueve efectivo ni activo base. Las posiciones son registros/proyecciones internas, no prueba de inventario ni fuente de patrimonio.
- Reservas: la tabla append-only `paper_cash_reservation_movements` ya tiene RESERVED/CONSUMED/RELEASED, secuencia/idempotencia, FKs compuestas e índices para impedir doble consumo de un fill. Sin embargo, los servicios actuales solo generan reserva inicial y liberación íntegra sin fills; no hay consumo parcial ni liberación parcial conectado a un aplicador.
- Orden: el estado persistido de `paper_orders` continúa limitado a `AWAITING_PRICE/CANCELLED`. La tabla de eventos admite más estados, pero no existe máquina operativa que los aplique ni ciclo de matching/fills.
- Corrección concreta durante esta auditoría: `PaperCashEstimateService` no verificaba `trade_action` y podía estimar una reserva de efectivo para una orden SELL. Se añadió condición explícita BUY y prueba de rechazo SELL. El servicio de reserva ya rechazaba SELL y se reforzó su prueba parametrizada. Commit de servicio `8e261219c3b6944de97f62fd0d3272181b519830`; test del estimador `4a5aad4e0ac39ee2b6656e8fccb767d2a4f79e83`; HEAD final `272a9d4c7c77ae173ca4d0d40ab54d7020cdeffb`, CI SUCCESS.
- Decisión contable: no usar posiciones ni reservas como inventario; un fill futuro deberá congelar acción/base/quote/regla, crear exactamente un posting quote y un movimiento base con referencias únicas al fill, consumir reserva BUY por importe liquidado y liberar solo remanente. SELL deberá comprobar inventario disponible bajo lock. Fill, evento, reserva, ledger, inventario y proyecciones deberán escribirse en una sola transacción con rollback completo.
- No se implementó fill applier, libro base, matching ni ejecución. No se conectó Binance privado, no se añadieron claves ni se habilitó dinero real. `risk_policy=NOT_APPROVED`; `execution_authorized=false`.
- Siguiente paso: especificar el esquema/migración del libro de activos y los vínculos fill↔ledger/fill↔asset movement, incluyendo backfill sin inferir inventario histórico, y probar constraints/rollback en SQLite y PostgreSQL antes de implementar cualquier servicio de aplicación de fills.


## 72. Fundación del libro de activos PAPER y validación PostgreSQL — 2026-12-10

- Commit de migración/fundación: `5bfd395d940ca79ef0ad18eead5dddc442349a84`. La migración `0028_paper_asset_ledger_foundation` y los modelos relacionados incorporan identidad congelada en fills (acción, base/quote y regla/version), referencias fill↔orden en el ledger y el libro append-only `paper_asset_movements`.
- La fundación es estructural y pasiva: no añade un servicio que aplique fills, matching, conciliación económica, política de riesgo aprobada ni ciclo de ejecución PAPER. Las restricciones admiten únicamente el alcance inicial documentado: BUY/LONG Spot, quote USDT y fee USDT.
- El diseño y sus límites se documentaron en `docs/DISENO_LIBRO_ACTIVOS_PAPER.md`, commit `bd06a76517243640fe17524f1f31794fbcc747cb`. La sección 17 distingue la migración ya implementada de los servicios y pruebas que siguen pendientes.
- Se añadió cobertura PostgreSQL de los guards de settlement en `backend/tests/test_paper_order_evaluation_postgres.py`: rechazos de referencias/tipos/importes/activo base inconsistentes, inserciones válidas de posting `PAPER_BUY_SETTLEMENT` y movimiento `FILL_BUY`, y protección append-only frente a UPDATE/DELETE. Commit de pruebas: `a813b2860a29ec6cdfb82774e3fef93625caf021`.
- CI del SHA exacto `a813b2860a29ec6cdfb82774e3fef93625caf021`: Python checks [48603478314](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48603478314), completed/**SUCCESS**. Los 13 pasos principales pasaron: migraciones SQLite/PostgreSQL, configuración y runtime smoke de Docker, suite PostgreSQL y validación del paquete completo de backup.
- PR #3 sigue abierto, draft y sin fusionar; head `a813b2860a29ec6cdfb82774e3fef93625caf021`, base `feature/shared-python-persistence-runtime`. No se cambió la rama base.
- Límites sin cambios: no fill applier, no matching, no ciclo PAPER operativo, no claves privadas ni órdenes reales. La política de riesgo sigue `NOT_APPROVED`; `execution_authorized=false`. La validación CI no sustituye pruebas prolongadas del APK en el teléfono.
- Pendientes antes de cualquier aplicación de fills: cerrar contrato y pruebas de conciliación read-only entre fill, posting quote, movimiento base, reserva y proyecciones; validar cálculos de efectivo/inventario/equity con quotes frescas y reglas identificadas; resolver consumo parcial de reservas y lifecycle OPEN/PARTIALLY_FILLED; definir y aprobar política de riesgo versionada. Después, una implementación transaccional de fill applier requerirá revisión separada y barreras fail-closed.
- Siguiente paso inmediato: auditar la migración 0028 y los invariantes de conciliación para diseñar una primera capa **read-only**, sin escrituras económicas ni ejecución. Mantener Android como destino operativo local; su SQLite PAPER aún no contiene la implementación completa del libro económico ni está conectada al backend.


## 73. Auditoría del contrato de conciliación read-only — 2026-12-10

- CI del commit de auditoría documental `9bf93ac97944f1ba3be2ee25df4880a6d512b2dd`: ejecución [48605106811](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48605106811), **SUCCESS**. Pasaron los 13 pasos principales, incluidas migraciones, pruebas PostgreSQL, Docker runtime smoke y backup bundle. Esta CI valida el repositorio actual, no un conciliador nuevo, que sigue pendiente.

- Se revisaron `PortfolioService.reconcile()`, `_validate_ledger_invariants()`, `_active_reserved_cash()`, los modelos de fills/ledger/movimientos de activo/reservas y la migración 0028.
- Hallazgo confirmado: el reconciliador actual no consulta fills ni `paper_asset_movements`; solo entiende INITIAL_DEPOSIT, DEPOSIT y WITHDRAWAL. Un asiento PAPER_BUY_SETTLEMENT válido sería reportado como `INVALID_ENTRY`. No se cambió código para aceptar el tipo sin las comprobaciones económicas completas.
- `_active_reserved_cash()` ya calcula RESERVED menos CONSUMED y RELEASED y compara el estado proyectado, pero exige orden y lifecycle AWAITING_PRICE, reserva ACTIVE y remanente positivo. El servicio actual no soporta aún OPEN/PARTIALLY_FILLED ni reserva parcialmente consumida. No modificar ese filtro de forma aislada.
- La estructura de 0028 garantiza relaciones y formas básicas; el futuro lector debe comprobar aritmética exacta: posting quote = `-(fill.quote_quantity + fill.fee_amount)`, movimiento base = `fill.quantity`, consumo de reserva = efectivo del mismo fill. Debe exigir fee USDT y activos/orden/cartera coincidentes.
- Los fills legacy con identidad NULL deben seguir fuera del inventario calculable y reportarse como no resueltos; no inferir base/quote desde el símbolo. `PaperPositionModel` no es evidencia de inventario.
- `reconcile()` usa `SELECT ... FOR UPDATE`: no escribe filas, pero puede bloquear escritores. El futuro conciliador debe usar snapshot transaccional consistente sin locks de filas de negocio, con comportamiento definido para PostgreSQL y SQLite.
- Se actualizó `docs/DISENO_LIBRO_ACTIVOS_PAPER.md`, sección 18, con el contrato mínimo read-only, controles por fill, ledger, inventario y reserva, tratamiento legacy, snapshot/concurrencia y límites. Commit: `64510d89b24a4446f77a0e21abe1bf062f54b1a7`.
- No se modificó código de ejecución ni de contabilidad; no se añadieron writers, fill applier, matching, cálculo de equity, política de riesgo aprobada ni ciclo PAPER operativo.
- Próximo paso: implementar y probar un lector de conciliación aislado, SQLite y PostgreSQL, solo lectura y fail-closed. No ampliar todavía el writer del ledger ni el servicio de reservas.



## 74. Primera implementación del conciliador PAPER read-only — 2026-12-10

- Se crearon los contratos de informe en backend/app/schemas/paper_reconciliation.py y el servicio independiente backend/app/services/paper_reconciliation_service.py.
- Se mantuvo intacto PortfolioService.reconcile() y no se tocó ningún writer económico.
- El lector toma un snapshot único: REPEATABLE READ en PostgreSQL y transacción de lectura explícita en SQLite. No usa FOR UPDATE ni contiene escrituras.
- Comprueba capital inicial, saldo no negativo, fills legacy/incompletos, identidad orden/evento, liquidación USDT exacta, movimiento base exacto, cardinalidad/huérfanos y secuencia/proyección/lifecycle de reservas.
- Se añadieron cuatro pruebas iniciales: libro vacío consistente, solo lectura sin locks, reserva activa consistente y divergencia de proyección.
- Commits de implementación en la rama feature/platform-neutral-domain-contracts: contrato 2e6fcdd1; servicio a6005d17; pruebas iniciales f7225bcf/eb97eb4f; validaciones adicionales b3fc586e/b126d16c/faf231ba. La documentación de diseño quedó actualizada en c1dc9074.
- **CI de la implementación aún no está confirmada.** La consulta de ejecuciones para el último SHA no devolvió runs ni estados; no se interpreta como SUCCESS. Revisar la asociación del workflow y ejecutar/esperar la CI correspondiente antes de declarar superada esta fase.
- La cobertura aún no incluye un fill completo contabilizado con su posting, movimiento base y consumo de reserva, ni pruebas de concurrencia del snapshot. No exponer endpoint todavía.
- No se calculan equity/PnL; no se habilita fill applier, matching, SELL/SHORT ni ejecución PAPER autónoma. PR #3 sigue abierto, draft y sin fusionar.



### 74.1 Ajustes de cierre de la primera implementación

- Último ajuste del lector: commit 9074f9cb0db15099d28be022649f58b7ee2aacb6. Añade detección de saldo acumulado negativo, suma reconstruida de reservas activas superior al efectivo contable y cardinalidad del movimiento RESERVED inicial.
- También se valida que el fill coincida con su orden y evento de ejecución, y que una reserva con saldo activo no pertenezca a una orden terminal.
- Se confirmó que PR #3 sigue abierto, draft, sin fusionar y con la misma rama base.
- Para el SHA 9074f9cb0db15099d28be022649f58b7ee2aacb6, GitHub no devuelve todavía ejecuciones de workflow ni estados de commit. Por tanto, las pruebas nuevas siguen **pendientes de CI**; el éxito anterior 48605106811 no cubre estos cambios.


## 75. Cierre de invariantes de liberación y auditoría de atomicidad futura — 2026-12-11

- Se cerró una brecha del conciliador read-only: una liberación `RELEASED` ahora debe corresponder a un evento terminal y su estado (`FILLED`, `CANCELLED`, `EXPIRED` o `REJECTED`) debe coincidir con el estado final del lifecycle. También se comprueban importe exacto del remanente liberado y ausencia de movimientos posteriores a la liberación.
- Se añadieron pruebas para rechazar liberación no terminal/inexacta y discrepancia entre el estado terminal del evento y el lifecycle.
- CI del commit exacto `d6b01727a9fe6a41216ca3c35687c599047d7b67`: ejecución [48684701316](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48684701316), **SUCCESS**. Pasaron instalación, migraciones SQLite/PostgreSQL, Docker Compose, runtime smoke, suite PostgreSQL y validación del paquete completo de backup.
- La auditoría de atomicidad confirmó que la reserva inicial se crea de forma atómica (cabecera + movimiento RESERVED + proyección ACTIVE), pero no existe una transacción económica integral de fill. Los servicios de cartera, reserva y posición tienen transacciones separadas; la posición actual no deriva de fills ni crea inventario base.
- Se documentó la frontera obligatoria del futuro coordinador transaccional en `docs/DISENO_LIBRO_ACTIVOS_PAPER.md`, sección 24, commit `d6b01727a9fe6a41216ca3c35687c599047d7b67`: evento, fill, consumo de reserva, liquidación USDT, movimiento de activo base, lifecycle y proyecciones deben confirmar juntos o revertir juntos. Incluye idempotencia, orden de locks PostgreSQL, estrategia de escritura SQLite y pruebas de rollback/concurrencia.
- PR #3 permanece abierto, draft, sin fusionar; head `d6b01727a9fe6a41216ca3c35687c599047d7b67`, base `feature/shared-python-persistence-runtime`. No modificar base ni fusionar.
- Límites sin cambios: riesgo `NOT_APPROVED`; evaluación `execution_authorized=false`; no matching/fill applier, consumo parcial de reservas, endpoint de ejecución, ciclo PAPER operativo ni cambios Android/APK. No se conectaron credenciales privadas ni dinero real.
- Siguiente trabajo recomendado: revisar la propuesta de política de riesgo versionada y su evidencia requerida, manteniendo decisiones pendientes explícitas; después cerrar el contrato de reservas parciales y preparar pruebas de transacción/rollback. No implementar fill applier hasta aprobar la política y todos los contratos contables.


## 76. Actualización del contrato de riesgo tras migración 0028 — 2026-12-11

- Se detectó que la auditoría histórica de `docs/CONTRATO_POLITICA_RIESGO_PAPER.md` todavía afirmaba que no existía `paper_asset_movements`, aunque la migración 0028 ya había creado ese libro. Se corrigió la conclusión para distinguir esquema pasivo existente de writer económico todavía inexistente.
- Se añadió la sección 11 al contrato de riesgo para registrar el estado actual: libro append-only e identidad congelada implementados; conciliador read-only implementado y reforzado; todavía no hay política de riesgo persistente/versionada, aprobación autenticada, consumo parcial de reservas ni fill applier transaccional.
- La corrección no cambia parámetros, fórmula de riesgo, límites ni autorizaciones. No se aprueba 1 %, 10 % ni otro valor. Se mantienen `risk_policy=NOT_APPROVED` y `execution_authorized=false`.
- Commit de corrección del contrato: `d25b67e421d6409120502fd95ff18e77c2d50bf6`. La CI específica de este SHA debe verificarse antes de dar por validado el último cambio documental.
- PR #3 permanece abierto, draft, sin fusionar y con base `feature/shared-python-persistence-runtime`.
- Próxima tarea: cerrar el contrato de reservas parciales y transiciones OPEN/PARTIALLY_FILLED sin ampliar todavía el writer ni la ejecución. Después, definir pruebas transaccionales y revisar valoración/equity antes de implementar la política de riesgo.



## 77. Cierre de semántica histórica LEGACY_CLOSED y CI — 2026-12-11

- Se corrigió el conciliador PAPER read-only para tratar `LEGACY_CLOSED` exclusivamente como marcador histórico creado por el backfill de la migración 0022. No representa una liberación ni un consumo económico real y no incrementa los acumulados `released_total` o `consumed_total`.
- El marcador solo se acepta con la forma y procedencia exactas del backfill: secuencia 2 tras el movimiento RESERVED, importe igual a la reserva completa/remanente, clave idempotente `migration-0022-closed-{reservation_id}`, motivo histórico exacto, sin fill ni evento asociados y sin movimientos posteriores. La cabecera histórica debe conservar estado RELEASED o CONSUMED y la proyección permanecer resuelta.
- Se añadieron pruebas positivas para cabeceras históricas RELEASED y CONSUMED sin inventar liquidaciones, y una prueba negativa que rechaza una clave de idempotencia que no corresponde al backfill.
- Código y pruebas: commit `6463c71ff08dc6fe443efc2cbe7eccf07c56b6b4`; CI [48687089694](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48687089694), **SUCCESS**. Pasaron migraciones SQLite/PostgreSQL, configuración Docker, build, runtime smoke, suite PostgreSQL y validación del backup.
- Documentación de diseño actualizada en commit `09963c7c895e06103cb9cc9dbdcda6d182bf467c`; CI [48687117108](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48687117108), **SUCCESS**.
- PR #3 permanece abierto, draft, sin fusionar; head `09963c7c895e06103cb9cc9dbdcda6d182bf467c`, base `feature/shared-python-persistence-runtime`. No se cambió la rama base ni se habilitó ejecución.
- Límites sin cambios: conciliador solo lectura; no writer de consumo/liberación parcial, no fill applier, no matching, no endpoints de ejecución, no política de riesgo aprobada, no ciclo PAPER operativo ni cambios Android/APK. `risk_policy=NOT_APPROVED` y `execution_authorized=false`.
- Siguiente trabajo: terminar el contrato de reservas parciales y transiciones OPEN/PARTIALLY_FILLED, incluyendo importes acumulados, remanente, cancelación parcial y expiración. Mantener el writer bloqueado hasta cerrar contratos de riesgo y contabilidad.


## 78. Auditoría integral del repositorio y correcciones de integridad (11 dic 2026)

Se realizó inventario del árbol (226 archivos en el snapshot) y revisión profunda de rutas críticas de backend, motor Python, Android, persistencia, seguridad, datos y CI. Informe detallado: docs/AUDITORIA_INTEGRAL_REPOSITORIO_2026-12-11.md.

Rama: feature/platform-neutral-domain-contracts. PR #3 sigue abierto, draft y sin fusionar; base feature/shared-python-persistence-runtime. HEAD al iniciar el corte: df338d1fed43b1e9a2b119f5d61dc2b9ac99454a.

Correcciones comprometidas:
- PaperReconciliationService valida cantidades acumuladas vs lifecycle, secuencia de fills, coherencia event_type/to_status y evento final de fills.
- Fixture antiguo corregido: fill total debe terminar en FILLED, no PARTIALLY_FILLED.
- RiskCheckResponse usa ledger_cash_used y explicita LEDGER_CASH_ONLY / RECORDED_POSITION_NOTIONAL. PaperPositionService usa el parámetro ledger_cash.
- PaperTradingRuleValidator rechaza SELL; servicios de aprobación rechazan timestamps sin zona horaria.
- Cotizaciones y reglas respetan Numeric(24,8); tasas de coste respetan Numeric(12,10).
- PortfolioService reconoce PAPER_BUY_SETTLEMENT BUY negativo en USDT y el esquema LedgerEntry lo devuelve en la API.
- Almacén anti-replay valida hash SHA-256 hexadecimal.
- Se corrigieron escapes de salto de línea en la pantalla diagnóstica Android.
- README raíz actualizado para reflejar Android-first y el estado real del prototipo.

CI confirmada:
- 48695682032 SUCCESS (conciliación de fills/lifecycle).
- 48696191883 SUCCESS (base de riesgo y PaperPositionService).
- 48696297601 SUCCESS (precisión de cotizaciones y reglas).
- 48696382946 SUCCESS (precisión de políticas de costes).
- 48696433447 SUCCESS (timestamp de aprobación de costes).
- 48696690194 SUCCESS (PAPER_BUY_SETTLEMENT y respuesta de cartera).
- 48695949729 SUCCESS (APK diagnóstico ARM64/ARMv7).
- Las ejecuciones 48696936697 (eventos/lifecycle) y 48697087511/48697087509 (anti-replay, Python y Android) estaban en curso al redactar esta sección; verificar sus resultados antes de declarar el HEAD actual validado.

Brechas pendientes:
- Conciliador todavía debe validar snapshots de política de costes, regla de mercado y evidencia PERCENT_PRICE de reservas.
- Falta cerrar cardinalidad/event history from_status y si un evento puede agrupar varios fills.
- No hay fill applier, consumo parcial, inventario derivado de fills ni endpoint HTTP del nuevo PaperReconciliationService.
- Política de riesgo versionada no aprobada.
- Android sigue siendo prototipo diagnóstico: sin Foreground Service integrado ni ciclo PAPER autónomo recuperable.

No se habilitó ejecución, no se modificó la rama base, no se fusionó el PR y no se alteró el alcance PAPER-only.


## 79. Corrección de validación de eventos para fills históricos (11 dic 2026)

La CI 48697087511 detectó un fallo: el conciliador omitía la validación del evento de un fill histórico sin identidad congelada porque la clasificación LEGACY ejecutaba continue antes del check. El fill debe seguir excluido del inventario calculable, pero el evento de ejecución siempre debe validarse.

Corrección: la comprobación de existencia, orden, event_type y to_status se movió antes de la clasificación de identidad. Commit da208847c27d82f9a7e6865412edaf22bea46f74. La ejecución 48697309109 estaba en curso; verificar su resultado antes de darla por superada.

El workflow Android 48697087509 terminó SUCCESS. La rama y PR #3 siguen sin fusionarse y sin cambios de base.


## Actualización de continuidad — 2026-12-11 (Android .test3 y diagnóstico)

**HEAD verificado de la rama:** `9e91516a7a2b99d5ac3754d181ebfdcc31e78633`.
**PR #3:** sigue abierto, draft y sin fusionar. Base sin cambios: `feature/shared-python-persistence-runtime`.
**Instalación física:** el usuario ya instaló `.test3` una vez y mostró el panel principal. No volver a solicitar instalación en este bloque; el usuario pidió que la instalación se haga solo cuando él la autorice expresamente. No tocar `.test2` ni sus datos.

### Cambios recientes verificados

- Commit `ab456467461185429f1dc0fbf86415f866c24e43`: restauró en la interfaz Android una sección de diagnóstico Python y un botón para ejecutar `android_smoke.run_probe(filesDir.absolutePath)` en el executor de trabajo, mostrando resultados individuales en el panel. Comprueba Python, contratos portables, SQLAlchemy/SQLite, SQLite PAPER, persistencia entre procesos, Decimal, Ed25519, claves confiables, anti-repetición y persistencia.
- Commit `9e91516a7a2b99d5ac3754d181ebfdcc31e78633`: corrigió el texto de error de la prueba de versión de SQLite PAPER para que informe versión 8 (la condición ya comprobaba 8; el mensaje decía erróneamente 6).
- Ambos cambios están en la rama documentada. No se fusionó el PR ni se cambió su base.
- La pantalla principal actual muestra dashboard PAPER, cartera virtual, cotización/feed, validación de mercado, indicadores, órdenes locales y reglas. El estado `PAPER · STOPPED` significa detenido; no demuestra ejecución continua.
- La captura del usuario mostró una cotización guardada con estado `STALE`, análisis bloqueado por controles de mercado, cartera todavía no creada y ninguna orden local. Son estados observados en esa instalación, no defectos demostrados por sí solos.
- La pantalla anterior era un probe de compatibilidad; la pantalla nueva es el panel. La restauración del botón de diagnóstico conserva ambas funciones sin reemplazar el dashboard.

### CI del HEAD actual

Para el commit exacto `9e91516a7a2b99d5ac3754d181ebfdcc31e78633`:
- Python checks: [run 48776786818 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48776786818).
- Android prototype checks: [run 48776786795 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48776786795).
- La compilación Android `android-debug` terminó correctamente y publicó el artefacto `trading-inteligente-android-debug`.
- Artefacto ID: `16518712266`; tamaño ZIP: 26,747,078 bytes; SHA-256: `fc7a0c79ed2b17ee4a601207703c46766cbd318374c03c482f3c0266626c02f6`; expira el 2026-12-18 11:52:23 UTC.
- Descarga del artefacto: https://github.com/marketingfria/Trading-Inteligente/actions/runs/48776786795/artifacts/16518712266
- Estos resultados verifican pruebas y compilación; no son una prueba física del botón de diagnóstico restaurado ni del ciclo PAPER completo.

### Límites funcionales que siguen vigentes

- El PR #3 declara expresamente que Android todavía ejecuta el probe de compatibilidad y no el runtime PAPER backend integrado.
- El runtime Android `TradingEngine.snapshot()` continúa en `PAPER/STOPPED`; no debe describirse como bot autónomo ni como motor en ejecución.
- La base local y las operaciones implementadas (cartera, intenciones de órdenes, reglas y políticas) son capacidades parciales; no hay matching/fill applier ni ciclo PAPER completo.
- No activar reservas/fills/ejecución hasta completar política de riesgo versionada y aprobada, controles de frescura, reglas/costes, contabilidad, inventario, idempotencia, atomicidad y conciliación.
- Exclusivamente PAPER; sin claves privadas ni órdenes reales.
- No solicitar otra instalación de APK salvo autorización expresa del usuario y solo después de un hito funcional con CI verde.

### Próximo trabajo técnico

1. Verificar el código real de la ruta de diagnóstico restaurada, sus imports Chaquopy, ejecución en segundo plano y representación de resultados; conservar las pruebas previas.
2. Añadir/ajustar pruebas host que cubran el contrato de respuesta del diagnóstico y la compatibilidad con el esquema SQLite v8.
3. Auditar el estado de cotizaciones/feed: timestamps, zona horaria, frescura y transición conectividad/reconexión. No permitir análisis con datos STALE.
4. Continuar la implementación de la política de riesgo local versionada desde su esquema v8, empezando por validación semántica estricta; no aprobar valores predeterminados ni inventar límites.
5. Mantener el panel Android como interfaz principal y el diagnóstico como sección auxiliar; no volver a convertir la aplicación en una pantalla de prueba solamente.

**Regla de protección añadida:** antes de cada cambio, inspeccionar los archivos actuales y sus consumidores; limitar el diff a la causa concreta; ejecutar pruebas afectadas y CI Python/Android; documentar SHA y resultados. Si una validación falla, detener el avance y corregir la causa sin relajar controles.


## Auditoría feed público — 2026-12-11

**Commit:** `fc277b1663fa94b9fe83e64f75a5689ae5f225a8` — `Test market feed failure and recovery transitions`.

### Revisión del código existente

- `market_data.py` acepta solo eventos ticker Binance Spot del símbolo esperado, precios positivos/finitos, bid ≤ ask y timestamps dentro de 15 segundos (con tolerancia futura de 3 segundos).
- `market_data_store.py` persiste solo cotizaciones FRESH, conserva precisión decimal, rechaza antigüedad inconsistente, evita reemplazos por eventos duplicados o fuera de orden y conserva la última cotización buena ante fallos.
- `record_failure` pone el feed en ERROR e incrementa errores consecutivos.
- Una cotización nueva y válida vuelve el feed a FRESH y reinicia el contador.
- `snapshot` recalcula la edad usando hora UTC actual; al superar 15 segundos marca la cotización STALE y cambia health FRESH→STALE.
- `evaluate_market_data_readiness` exige simultáneamente cotización FRESH, edad válida y feed FRESH. Cualquier fallo bloquea análisis y nunca autoriza estrategia ni ejecución.
- La interfaz muestra edad de la última cotización guardada y estado del feed. El usuario debe pulsar consulta para obtener un snapshot nuevo; esta versión no mantiene streaming continuo en segundo plano.

### Pruebas añadidas

- Un evento duplicado o antiguo no puede limpiar un estado ERROR.
- Tras un fallo, readiness permanece BLOCKED.
- Una cotización posterior, más nueva y válida restaura FRESH, reinicia errores y permite DATA_READY (solo puerta de calidad de datos, no estrategia).

### CI

- Python checks run: [48779704331](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48779704331).
- Última consulta: workflow en ejecución; migraciones, configuración Docker, build, smoke tests Docker y tests PostgreSQL completados correctamente; validación del bundle de backup todavía en curso.
- No se modificó lógica productiva de mercado porque la auditoría no encontró defecto demostrado; el cambio añade cobertura de regresión.
- Android no requiere reconstrucción por este cambio: solo se modificó un test Python.

### Próximo paso

Esperar el resultado final del workflow Python. Si termina SUCCESS, cerrar esta auditoría y continuar con la validación semántica de la política de riesgo SQLite v8. Si falla, inspeccionar logs y corregir solo la causa demostrada.


## Política de riesgo local SQLite — implementación inicial (11 dic 2026)

**HEAD verificado:** `f7dfd57b59968210bccbcf46ece19d12be3ff2eb`.
**Commits funcionales:** `6a891ce43be62f1676a5e165dcc3d845438cab1c` (almacén) y `f7dfd57b59968210bccbcf46ece19d12be3ff2eb` (pruebas).
**CI Python:** [run 48780803440 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48780803440). Job `tests` completado sin fallos.

### Implementación

- Nuevo módulo `engine/trading_engine/local_risk_policy.py`, clase `SQLiteRiskPolicyStore`.
- Crea borradores versionados en `paper_local_risk_policies`, scope `GLOBAL_PAPER`, estado inicial `DRAFT/PENDING`.
- Valida decimales finitos, rango técnico 0–100 para porcentajes, 0–10.000 bps para spread y hasta 10 decimales.
- Exige enteros positivos para máximo de órdenes y antigüedad de cotización.
- Normaliza y valida lista no vacía de símbolos Spot USDT y tipos MARKET/LIMIT, rechazando duplicados.
- Validación semántica y transición a `VALIDATED` separada de la creación.
- Aprobación requiere actor, motivo y fecha con zona horaria. La sustitución de una versión APPROVED retira la anterior en la misma transacción.
- Versiones aprobadas no permiten cambios de contenido; las pruebas también verifican que la base impide aprobación directa sin validar.

### Alcance y cautelas

- Los rangos numéricos son límites técnicos de validación del formato, no recomendaciones de riesgo ni parámetros elegidos por el usuario.
- No se crean valores por defecto, no se aprueba ninguna política automáticamente y no se habilitan órdenes, reservas, fills ni ejecución.
- El módulo todavía no está conectado al dashboard Android ni al evaluador PAPER.
- El campo `max_quote_age_seconds` solo exige entero positivo en esta primera implementación; antes de integrarlo debe contrastarse con el límite de frescura global del feed (actualmente 15 segundos) para impedir que una política amplíe una puerta de seguridad más estricta.
- La validación SQLite se hace desde el almacén; el trigger de esquema protege la transición de estados, pero no sustituye la validación semántica si otro código escribe SQL directamente. Mantener el almacén como única interfaz de escritura y añadir controles DB si aparece otra ruta de escritura.

### Pruebas añadidas

- Versionado, persistencia, estado inicial no aprobado.
- Rechazo de NaN/Infinity, negativos, valores fuera de rango, precisión excesiva, enteros inválidos, símbolos/tipos inválidos y duplicados.
- Validación separada, aprobación auditada e idempotencia.
- Retiro atómico de la versión anterior e inmutabilidad.
- Rechazo en SQLite de aprobación directa sin validar.

### Próximo paso seguro

Auditar límites semánticos contra los controles reales de feed y cartera, inspeccionar los consumidores Android/Python y después diseñar una fachada de lectura/escritura para Android. No conectar todavía esta política a reservas o ejecución. No solicitar ni instalar APK; el usuario ya hizo la instalación autorizada de `.test3`. PR #3 permanece draft, abierto y sin fusionar.


## Política de riesgo SQLite — límite de frescura alineado y CI verificada (11 dic 2026)

**Commit funcional:** `623afe1be292805d7ecabe376d546e86e0f80fda` limita `max_quote_age_seconds` a un máximo de 15 segundos, coherente con el feed público.
**Prueba de regresión:** `06ca395d4bce1b48c5a9819374133281df60428c` verifica que una política con 16 segundos sea rechazada.
**HEAD validado de este bloque:** `06ca395d4bce1b48c5a9819374133281df60428c`.

CI del commit exacto:
- Python checks: [run 48785519179 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48785519179).
- Android prototype checks: [run 48785519193 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48785519193).
- Python completó migraciones, validación PostgreSQL, configuración/build/smoke tests Docker, pruebas PostgreSQL y validación del bundle completo de backup.
- Android prototype checks terminó SUCCESS.

La política de riesgo sigue sin estar conectada al dashboard Android ni al evaluador PAPER. Este bloque solo alinea su máximo de frescura con la puerta de datos existente; no crea defaults, no aprueba políticas y no habilita reservas, fills ni ejecución.

**Siguiente trabajo:** integrar primero una vista de solo lectura del estado de política en el dashboard, después de inspeccionar los contratos de la fachada y la UI. La pantalla debe distinguir ausencia de política, borrador pendiente, validada y aprobada; no debe permitir crear ni aprobar límites sin valores y autorización explícita del usuario. Mantener el motor detenido y PAPER-only.


## Integración de política de riesgo en el dashboard Android — CI superada (11 dic 2026)

**Cambios de implementación:**
- `a4c091ef2ea9aef02ff7c6a97b85d6c8506f500d`: la fachada `android_app.dashboard_snapshot` expone `risk_policy.latest`, `risk_policy.approved` y `execution_authorized=false`. Lectura de SQLite; no modifica ni aprueba políticas.
- `114e8114dd5fcd761f6ad879fc7618585850f756`: pruebas para dashboard sin política y para política borrador/validada/aprobada; comprueba que la autorización de ejecución siga siendo falsa.
- `3ecb043646ae4077afb552b82e4c2bca74d82a0a` y `031f22100217eccc4d8cfa40cb6697f841cc1ba9`: sección Android de solo lectura que muestra estado, límites, símbolos, tipos de orden y auditoría de aprobación.

**CI del commit final de este bloque `031f22100217eccc4d8cfa40cb6697f841cc1ba9`:**
- Android prototype checks: [run 48786498311 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48786498311).
- Python checks: [run 48786498318 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48786498318).

**Límites mantenidos:** PAPER, motor STOPPED, sin claves de exchange ni órdenes reales. Mostrar una política APPROVED no autoriza reservas, fills ni ejecución; la fachada informa explícitamente `execution_authorized=false`. No se añadió formulario ni se inventaron límites. No se instaló APK ni se modificó `.test2`.

**Siguiente auditoría:** revisar la frontera entre política de riesgo aprobada y evaluación/reserva PAPER. Primero mapear todos los puntos donde se crean reservas y se evalúan órdenes; comprobar que no haya camino que ignore los límites, que la política aplicada quede identificada por versión y que la ausencia de política aprobada bloquee cualquier evaluación que dependa de ella. No habilitar fills ni ejecución como parte de esta auditoría.


## Auditoría inicial: órdenes locales Android y frontera de reservas (11 dic 2026)

Revisión de `engine/trading_engine/local_order_store.py`, `paper_lifecycle.py`, `android_app.py` y pruebas locales:

- `SQLitePaperOrderStore.create` persiste únicamente intenciones Spot `BUY/LONG`, exige cartera PAPER inicializada y utiliza idempotencia transaccional.
- La orden nace en `AWAITING_PRICE`; cancelación solo desde ese estado y con evento append-only.
- El módulo declara explícitamente que no reserva efectivo, no evalúa riesgo, no crea fills/posiciones y no ejecuta órdenes.
- Las pruebas verifican que crear/cancelar intenciones no cambia el libro de efectivo y que las tablas de reservas/fills no existen en esta fase.
- `paper_lifecycle.py` contiene aritmética pura para remanentes y validación de progreso de fills, pero no persiste movimientos ni autoriza su aplicación.
- Por tanto, la política local de riesgo recién mostrada en el dashboard no tiene aún un consumidor de reservas Android. No debe conectarse a una ruta inexistente ni inferirse que una orden `AWAITING_PRICE` ha sido evaluada o aprobada.

**Decisión técnica:** mantener el estado actual. No crear reservas, fills, posiciones ni un evaluador parcial como parte de esta auditoría. El siguiente diseño deberá hacer que toda evaluación/reserva PAPER lea una versión aprobada e identificable de política de riesgo dentro de la misma frontera transaccional que valide cartera, cotización, reglas de mercado y costes. La ausencia, obsolescencia o incompatibilidad de la política debe bloquear la operación. La evaluación deberá registrar la versión exacta aplicada y no habilitar ejecución real.

No se ha cambiado el código funcional en esta auditoría. PR #3 permanece sin fusionar; no se ha instalado APK ni tocado `.test2`.


## Auditoría de integración: contratos PAPER backend y Android (11 dic 2026)

**HEAD inspeccionado antes de esta auditoría:** `db572bedfef24072a99239f096d85e4aa24ebc83`.
**Alcance:** lectura de `paper_order_evaluation_service.py`, `paper_cash_reservation_service.py`, `portfolio_service.py`, `local_order_store.py`, `market_rules.py`, `market_data_store.py`, `local_cost_policy.py`, `local_risk_policy.py`, `android_database.py` y `android_app.py`. No se modificó lógica funcional.

### Hallazgos confirmados

1. **Android y backend aún no comparten un evaluador ejecutable.** Android conserva la cartera/ledger, cotización/feed, reglas, política de costes, política de riesgo e intenciones de órdenes en SQLite, pero `android_app.py` solo expone creación/cancelación de intenciones y snapshots de lectura. `SQLitePaperOrderStore` no evalúa riesgo ni crea reservas, fills o posiciones.
2. **La evaluación backend es deliberadamente read-only.** `PaperOrderEvaluationService` audita lifecycle, BUY/LONG, estado del feed, quote y regla aprobada; si el precio/filtros pasan, todavía bloquea porque no existe una política de riesgo interna aprobada conectada a esa evaluación. No reserva efectivo ni ejecuta.
3. **La reserva backend es una capacidad separada.** `PaperCashReservationService` exige una orden y lifecycle verificables, política de costes para estimar efectivo, regla de mercado aprobada y validada, controles de frescura/reglas, libro contable coherente y efectivo disponible. Escribe la reserva y su movimiento/proyección de estado en una transacción. Su existencia no convierte por sí sola la evaluación read-only en una autorización completa ni crea fills.
4. **Las políticas locales Android tienen almacenes distintos.** Riesgo, coste y reglas de mercado se versionan por separado. El dashboard muestra la política de riesgo, pero no existe aún un servicio local que reúna esas tres versiones con cartera, quote y orden en una única evaluación transaccional. La aprobación individual de una política no debe confundirse con aprobación de una orden.
5. **Hay dos ventanas de frescura distintas que deben resolverse antes de integrar.** El almacén Android admite y recalcula cotizaciones hasta 15 segundos; el evaluador backend además exige un mensaje de feed dentro de 10 segundos (con tolerancia futura de 2 segundos). La política local de riesgo limita su antigüedad máxima a 15 segundos. No se debe escoger un límite por intuición: el contrato futuro debe declarar qué timestamp se mide, cuál es la puerta más estricta y cómo se audita la diferencia entre recepción y evento de origen.
6. **Reglas y costes también requieren snapshot identificable.** Las reglas Android se capturan como DRAFT/PENDING y pasan por validación/aprobación separada; los costes Android se versionan por símbolo y se aprueban con auditoría. Una evaluación futura debe fijar los IDs/versiones exactos usados y bloquear si alguno falta, está retirado, no aprobado, vencido o cambia durante la operación.

### Decisión y siguiente diseño

No añadir todavía un evaluador, reserva, fills ni cambios de lifecycle Android. Primero redactar el contrato de evaluación PAPER como una operación atómica y fail-closed, con una única fotografía coherente de: orden + lifecycle, cartera + ledger + reservas activas, quote + salud del feed, regla de mercado, política de costes y política de riesgo. Definir explícitamente:

- estados terminales/no evaluables y causas de bloqueo auditables;
- versión/ID y hash de cada snapshot aplicado;
- límite de frescura y tratamiento de timestamps futuros;
- orden global de adquisición de locks y protección frente a cambios entre prelectura y commit;
- clave idempotente que incluya el contenido/versiones de todos los inputs;
- separación entre decisión de evaluación y creación/resolución de reserva;
- invariantes de saldo, exposición, pérdida diaria y máximo de órdenes, sin inventar valores predeterminados.

**No se implementó ni habilitó ejecución.** PAPER continúa detenido; sin credenciales privadas ni órdenes reales. No se instaló APK, no se tocó `.test2` y PR #3 permanece abierto/draft/sin fusionar.


## Revisión de diseños existentes antes de crear otro contrato (11 dic 2026)

Se revisaron además los documentos ya existentes:
- `docs/CONTRATO_POLITICA_RIESGO_PAPER.md`
- `docs/DISENO_ENTREGA_16_EVALUACION_ORDENES.md`
- `docs/DISENO_SERVICIO_RESERVAS_PAPER.md`
- `docs/ENTREGA_19_DISENO_EJECUCION_PAPER.md`
- `docs/ARQUITECTURA_CONTABLE_PAPER.md`
- `docs/DISENO_PERSISTENCIA_PAPER_ANDROID.md`
- `docs/CONTRATOS_DOMINIO_MULTIPLATAFORMA.md`

**Conclusión:** no conviene crear un segundo documento general de diseño que duplique decisiones ya escritas. Los documentos existentes ya definen, entre otros puntos, evaluación informativa sin efectos económicos, reserva separada, orden de locks cartera→orden→reserva, idempotencia respaldada por constraints, separación entre saldo contable/reservado/disponible, snapshots versionados y límites de la futura aplicación de fills.

### Aclaraciones para evitar contradicciones

1. El diseño de Entrega 16 contiene una ventana histórica de frescura de 5 segundos en su sección original; la auditoría posterior documenta el control vigente de `last_message_at` de 10 segundos con tolerancia futura de 2 segundos. El almacén Android y su política local de riesgo trabajan con máximo 15 segundos. Son contratos/implementaciones de capas distintas y no deben mezclarse como si fueran un único valor ya acordado.
2. El contrato de riesgo documenta que el backend todavía no tiene una `RiskPolicyModel` ni un flujo autenticado de aprobación. Android sí tiene su almacenamiento SQLite local de políticas de riesgo. No asumir que una política Android se encuentra automáticamente disponible en backend, ni al revés.
3. El backend tiene servicio de reserva de efectivo y sus snapshots de coste/regla; Android todavía no tiene el equivalente integrado. No copiar el servicio backend directamente a SQLite sin adaptar y probar las garantías de transacción y locking.
4. La tabla/proyección `PaperPositionModel` no es inventario contable. La valoración patrimonial debe apoyarse en ledger, fills y libro append-only de activos conciliados; mientras no exista writer de fills, no se puede presentar equity completo.
5. Los diseños de ejecución de Entrega 19 son un plan futuro, no evidencia de que matching, fills parciales, aplicación contable o ciclo autónomo estén implementados.

### Orden técnico recomendado actualizado

Antes de programar un evaluador Android unificado, cerrar primero el contrato de datos y de lectura coherente:
- determinar qué libros y proyecciones son autoridad y qué conciliación debe pasar;
- fijar un único orden de locks SQLite (un solo escritor/transacción propietaria) y las condiciones de `SQLITE_BUSY`, rollback y reintento;
- fijar qué timestamps de quote/feed se exigen por uso y qué umbral se aplica; no armonizar 10/15 segundos sin una decisión explícita sustentada en el proveedor y el uso;
- definir cómo el snapshot captura IDs/versiones/hash de riesgo, costes y reglas, junto con cartera/ledger/reservas y quote;
- distinguir resultado informativo/bloqueado de cualquier estado futuro elegible; la evaluación no cambia la orden ni crea reserva/fill.

Después se podrán implementar primero contratos puros y pruebas deterministas; solo cuando el contrato y las garantías SQLite estén probados se añadirá un servicio de lectura/evaluación sin efectos económicos. Reserva, lifecycle ejecutable y fills seguirán siendo entregas separadas.

**No se creó un documento duplicado ni se cambió código funcional.** La revisión solo actualiza la guía de continuidad.


## Contrato de lectura coherente SQLite — auditoría y diseño (11 dic 2026)

**HEAD antes del bloque:** `8741438620cd703bd8cf5b59c6a5afc5b7af3f14`.

### Hallazgo

La fachada `android_app.dashboard_snapshot` construye su respuesta consultando sucesivamente varios almacenes. Cartera, quote/feed, análisis, reglas, costes, riesgo y órdenes abren conexiones independientes. Cada consulta aislada es válida, pero el conjunto no representa necesariamente un mismo instante: una escritura concurrente podría confirmar entre dos lecturas y producir una pantalla con datos de versiones temporales distintas.

La lectura de quote/feed también puede cambiar `market_feed_health` al detectar STALE; ese comportamiento es razonable para un método de snapshot individual, pero no debe ejecutarse dentro de un lector coordinado que promete no escribir.

### Decisión documentada

Se amplió `docs/DISENO_PERSISTENCIA_PAPER_ANDROID.md` con el contrato de lectura coherente:

- Una conexión y una transacción diferida `BEGIN` para todos los datos del snapshot; primera lectura inmediata y `COMMIT` solo tras validar el conjunto completo.
- En WAL, el lector mantiene una vista consistente aunque otro escritor confirme cambios posteriores; la siguiente lectura verá esos cambios.
- El lector no escribe, no actualiza health, no realiza red ni cálculos pesados dentro de la transacción.
- Las escrituras siguen siendo propiedad de Python y usan transacciones `BEGIN IMMEDIATE`; WAL no elimina la serialización de escritores.
- `SQLITE_BUSY`/timeout produce rollback, cierre y snapshot descartado. No se reutiliza una conexión fallida ni se reintenta dentro de la transacción.
- Se detectó una diferencia de configuración que debe resolverse en implementación: varios almacenes pasan `timeout_seconds=15`, mientras la conexión común establece `PRAGMA busy_timeout=10000`; el valor efectivo debe centralizarse y probarse.
- Los dominios todavía inexistentes (reservas, fills e inventario contabilizado) se marcarán no implementados, nunca como cero o lista vacía.
- No se define hash hasta fijar serialización canónica versionada. Los IDs/versiones y la transacción son necesarios por separado.

### Archivos

- `docs/DISENO_PERSISTENCIA_PAPER_ANDROID.md`: nueva sección 9, contrato de lectura coherente y criterios de aceptación.
- `docs/ESTADO_Y_CONTINUIDAD.md`: registro de auditoría, límites y siguiente paso.

### Pruebas y alcance

- Cambio documental únicamente; no se modificó código ni esquema SQLite.
- No se ejecutó CI porque no hubo cambios de código.
- No se instaló APK, no se tocó `.test2`, no se creó evaluador, reserva, fill ni ejecución.

### Siguiente paso exacto

Implementar un lector Android dedicado que acepte una única conexión SQLite y construya un snapshot inmutable de los dominios que ya existen. Reutilizar las validaciones de ledger y lifecycle donde sea posible; leer quote/feed sin efectos secundarios; identificar IDs/versiones de reglas y políticas. Añadir primero pruebas WAL de dos conexiones, rollback, timeout, ausencia de escrituras y dominios no implementados. Integrarlo en el dashboard solo después de que esas pruebas pasen. Mantener sin resolver los umbrales 5/10/15 segundos hasta revisar el contrato de frescura por uso.


## Integración del snapshot coherente en dashboard Android (11 dic 2026)

**Commits de código:** `0332ff286eb20cf24315b25a349797231c93c607` y `672a095151e05a47e0563bd5f345e90cd057413f`.

### Resultado

- `dashboard_snapshot` utiliza `read_local_snapshot` para leer cartera/ledger, feed y quote, reglas, costes, riesgo, órdenes/lifecycle y análisis técnico desde una única transacción SQLite de solo lectura.
- El snapshot es inmutable en profundidad. Una cotización cuya frescura ya venció se presenta como STALE sin escribir ese estado en SQLite.
- Se incluyen las órdenes PAPER de todos los símbolos, no únicamente BTC/USDT.
- El lector rechaza bases existentes con migraciones o checksums incompatibles; también descarta la lectura ante SQLITE_BUSY/locked y no devuelve resultados parciales.
- Se corrigió el primer arranque: si el archivo SQLite todavía no existe, el dashboard devuelve estado vacío explícito (cartera NOT_INITIALIZED, feed NOT_CONNECTED y colecciones sin registros). No crea la base, no ejecuta migraciones y no inventa saldo, quote, políticas ni órdenes.
- La prueba de primer arranque comprueba además que el dashboard no crea el archivo SQLite.

### Validación CI

Para el commit `672a095151e05a47e0563bd5f345e90cd057413f`:

- Python checks: run `48799116502` — **SUCCESS**. Incluyó instalación backend/engine, migraciones SQLite y PostgreSQL, configuración Docker Compose, construcción de imagen, smoke tests, suite PostgreSQL y validación del bundle completo de backup.
- Android prototype checks: run `48799116621` — **SUCCESS**. Compilación APK debug ARM64/ARMv7 y subida del artefacto completadas.

El fallo anterior del test `test_dashboard_does_not_invent_wallet_balance` era una incompatibilidad del comportamiento de primer arranque con el nuevo lector read-only. Se corrigió preservando el contrato read-only y se añadió una aserción para impedir que vuelva a crear SQLite durante una lectura inicial.

### Límites que permanecen

- Este resultado valida el lector y su integración de dashboard; no demuestra que el ciclo de trading PAPER esté completo ni que la app ejecute estrategias.
- No hay todavía reservas de efectivo, fills aplicados, inventario contable ni evaluador PAPER Android integrado.
- No se crean reservas/fills/posiciones/movimientos desde el dashboard y `execution_authorized` continúa en `false`.
- El motor sigue detenido y sin conexión privada ni órdenes reales.
- No se instaló otra APK, no se modificó `.test2`, no se fusionó PR #3 y no se cambió la rama base.

### Siguiente paso

Antes de programar evaluación PAPER, revisar el manejo Android de errores de snapshot (en particular SQLITE_BUSY, esquema incompatible y corrupción) para que la interfaz muestre indisponibilidad explícita sin convertirla en datos vacíos ni perder el diagnóstico. Después, formalizar y probar contratos puros de evaluación informativa; no conectar todavía reservas ni lifecycle ejecutable.


## Protección Android ante snapshot local no disponible (11 dic 2026)

**Commit:** `c34cc15205fe42a6c9b40efb8971b6530bc7ead8` en `feature/platform-neutral-domain-contracts`.

### Hallazgo y corrección

La revisión de `MainActivity.kt` detectó que, si fallaba la actualización del dashboard, la interfaz conservaba visibles los valores del snapshot anterior. Aunque se notificaba el error, esos valores podían confundirse con información vigente.

Se añadió un estado explícito de disponibilidad del dashboard y una ruta de fallo cerrado:

- Ante error de lectura, los paneles de motor, cartera, mercado, análisis, órdenes y políticas pasan a `NO DISPONIBLE`.
- El análisis muestra `BLOQUEADO · snapshot local no validado`.
- Se limpian las referencias de regla y política que podrían haber quedado obsoletas.
- Se ocultan las acciones de validación/aprobación dependientes del estado local y se deshabilita la cancelación de órdenes.
- La actualización y el diagnóstico permanecen disponibles para permitir recuperación y comprobación.
- Un dashboard solo vuelve a estar disponible después de recibir y representar un snapshot validado.

El cambio evita presentar datos anteriores como actuales cuando SQLite no puede proporcionar una lectura coherente. No altera datos persistidos ni introduce escrituras de negocio.

### Validación CI del commit exacto

- Android prototype checks: [run 48800048505 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48800048505). Compilación debug APK ARM64/ARMv7 y subida de artefacto completadas.
- Python checks: [run 48800048534 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48800048534). Instalación backend/engine, migraciones SQLite/PostgreSQL, configuración y smoke tests Docker, pruebas PostgreSQL y validación del bundle de backup completadas.

### Límites y siguiente paso

- La validación CI no sustituye una prueba física del comportamiento en el teléfono; no se solicita instalar otra APK.
- No se tocó `.test2` ni sus datos. No se fusionó PR #3 ni se cambió su rama base.
- PAPER continúa detenido; sin dinero real, claves privadas ni órdenes reales.
- No se añadieron reservas, fills, inventario contable ni ejecución.
- **Siguiente paso:** auditar los demás flujos de acciones Android que refrescan el dashboard para asegurar que un error posterior a una operación tampoco deje datos anteriores presentados como vigentes. Después, avanzar con contratos puros y pruebas deterministas de evaluación PAPER informativa, sin efectos económicos.


## Manejo uniforme de fallos de snapshot desde acciones Android (11 dic 2026)

**Commit de código:** `4298bdcd9013b06d82acfbf9856a36b690eea145`.

### Auditoría y cambio

Se revisaron las rutas Android que ejecutan una acción y después vuelven a leer `dashboard_snapshot`: consulta de mercado, reglas, validación/aprobación de reglas, borrador/aprobación de costes, análisis técnico, creación de cartera, creación/cancelación de órdenes y actualización manual.

Antes, algunas de esas rutas mostraban un error de acción pero dejaban los valores del dashboard anterior sin distinguir si la lectura posterior había fallado. También había un mensaje que decía que se conservaba el último registro de reglas, aunque el estado de snapshot podía no haberse podido verificar.

Se añadió un wrapper `readDashboardSnapshot` que identifica específicamente las excepciones producidas al leer el snapshot:

- Si falla la lectura del snapshot, la interfaz llama a `showDashboardUnavailable`, limpia identificadores operativos y bloquea acciones dependientes.
- Si falla la acción previa (por ejemplo, una consulta de red o una validación rechazada por error), conserva el último snapshot que sí se había validado y muestra el error de esa acción.
- Las llamadas a `dashboard_snapshot` de la actividad pasan por el wrapper; la actualización manual también utiliza el mismo mecanismo.
- Se retiró el mensaje que sugería conservar reglas previas en una ruta donde el nuevo snapshot no podía verificarse.

Este ajuste es deliberadamente conservador: no cambia reglas, políticas, cartera ni órdenes, y no crea movimientos ni efectos económicos.

### CI

Al registrar esta entrada, los runs del commit exacto están en ejecución:
- Android prototype checks: [run 48801024760](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48801024760).
- Python checks: [run 48801024656](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48801024656).

No declarar el cambio validado hasta comprobar la conclusión de ambos runs. Android está compilando el APK debug ARM64/ARMv7; Python ya superó migraciones SQLite/PostgreSQL y configuración Docker, y está construyendo la imagen de backend.

### Límites y siguiente paso

- No se solicita instalar APK ni repetir pruebas físicas.
- No se modifica `.test2` ni sus datos; PR #3 permanece abierto/draft y sin fusionar.
- PAPER continúa detenido; sin dinero real, claves privadas ni órdenes reales.
- Tras CI, actualizar este registro con el resultado real y continuar con el contrato puro de evaluación PAPER informativa y sus pruebas deterministas. No conectar reservas, fills ni lifecycle ejecutable.


## Primer contrato puro de evaluación informativa PAPER (11 dic 2026)

**Código:** `engine/trading_engine/paper_evaluation.py`  
**Pruebas:** `engine/tests/test_paper_evaluation.py`  
**Commits:** contrato `49a8e85a2dd24f9e373e46ecf0cdd30f6ea733eb`; pruebas `cc36353830449554976c3f3335249e5091ec2687`; endurecimiento de resultado no autorizante `8fbea5ec36b39fe48817eefc463e774bfcdb3d62`; prueba de no constructibilidad de autorización `af898e055a3c641a4e0b2e8d68f7b09c0ecf14ca`.

### Alcance implementado

Se creó un módulo puro de biblioteca estándar, sin SQLite, SQLAlchemy, Pydantic, red ni acceso al exchange. Recibe hechos explícitos derivados de un snapshot validado y devuelve un informe inmutable de preparación.

Comprueba:
- orden en estado `AWAITING_PRICE` (o identifica cancelación/estado no evaluable);
- disponibilidad del feed y frescura de cotización;
- política de riesgo aprobada;
- política de costes aprobada;
- reglas de mercado aprobadas;
- contabilidad completa disponible.

Devuelve todos los bloqueos en orden estable. Si todos los indicadores se presentan como disponibles, devuelve igualmente `BLOCKED_EXECUTION_NOT_IMPLEMENTED`. Los campos que podrían confundirse con permisos —autorización, reserva, fill o mutación de orden— están fijados a `False` y no se pueden proporcionar al construir el resultado.

### Pruebas añadidas

- Cada prerrequisito ausente bloquea por separado.
- Todos los bloqueos se reportan de forma determinista.
- Orden cancelada y estados distintos de `AWAITING_PRICE` se bloquean.
- Incluso con todos los prerrequisitos en `True`, no existe resultado elegible ni autorizante.
- Contrato inmutable, booleanos explícitos, estado desconocido e intento de construir un resultado con autorización.

### Límites expresos

Esta es solo la primera capa de preparación, no una evaluación completa de precio, stop, tamaño, riesgo, exposición o matching. Todavía no está conectada al dashboard ni a órdenes persistidas. El llamador futuro deberá derivar los hechos exclusivamente del snapshot coherente y fail-closed; nunca de datos enviados por el cliente.

La contabilidad actual sigue incompleta: el snapshot identifica como no disponibles reservas de efectivo, fills e inventario de activos. Las reglas capturadas se mantienen pendientes y la aprobación local de una política no sustituye un guard transaccional ni la contabilidad. Por ello, no se puede convertir este contrato en una autorización ni conectarlo a reservas/fills.

### CI del commit más reciente

En el momento de esta actualización:
- Python checks: [run 48802011151](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48802011151), en ejecución.
- Android prototype checks: [run 48802011150](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48802011150), en ejecución.

No declarar el bloque validado hasta comprobar ambos resultados. No se ha solicitado ni realizado instalación de APK; no se ha tocado `.test2`; PR #3 permanece sin fusionar.

## CI del contrato PAPER y auditoría previa a su integración (11 dic 2026)

**Contrato y pruebas:** commit `af898e055a3c641a4e0b2e8d68f7b09c0ecf14ca`.

### CI verificada del commit exacto

- Python checks: [run 48802011151 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48802011151). Completó instalación, migraciones SQLite/PostgreSQL, configuración y smoke tests Docker, pruebas PostgreSQL y validación del bundle de backup.
- Android prototype checks: [run 48802011150 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48802011150). Compiló el APK debug para ARM64 y ARMv7 y publicó el artefacto.

Esto valida contrato, suite y compilación; no demuestra evaluación PAPER integrada ni comportamiento físico nuevo en el teléfono. No se solicita instalar APK.

### Auditoría antes de conectar el evaluador

Se inspeccionaron `paper_evaluation.py`, `local_snapshot.py`, `android_app.dashboard_snapshot`, los almacenes de reglas/costes/riesgo y sus estados.

**Hallazgo que impide una integración general segura en este momento:**

- El snapshot lee cotización/feed, reglas de mercado y políticas de costes para un único símbolo solicitado (actualmente `BTCUSDT`).
- La misma lectura devuelve todas las órdenes PAPER, incluidas las de otros símbolos (por ejemplo, `ETHUSDT`).
- La política de riesgo es global PAPER, pero reglas y costes son específicos del símbolo.
- Por tanto, no es correcto aplicar a todas las órdenes la cotización, reglas o política de costes de BTCUSDT. Hacerlo podría atribuir evidencia de un símbolo a otro.
- Los dominios `cash_reservations`, `fills` y `asset_inventory` siguen sin estar implementados. En consecuencia, `accounting_ready` debe permanecer `False`, y ninguna orden puede superar el bloqueo contable.

No se modificó código para evitar integrar una evaluación con evidencia incompleta.

### Siguiente paso técnico exacto

Ampliar el lector coordinado, manteniendo una sola conexión/transacción read-only, para obtener quote/feed y reglas/costes de cada símbolo que aparezca en las órdenes del snapshot (además del símbolo principal del dashboard). Mantener la política de riesgo global. Si falta cualquier dato de un símbolo, su evaluación debe fallar cerrada y no reutilizar datos de otro.

Añadir primero pruebas con órdenes BTCUSDT y ETHUSDT simultáneas, políticas distintas por símbolo, quote ausente o STALE en uno de ellos, y verificación de que ninguna lectura escribe en SQLite. Después se podrá conectar el contrato de readiness al dashboard como informe estrictamente informativo, conservando `accounting_ready=False` y `BLOCKED_EXECUTION_NOT_IMPLEMENTED`. No implementar reservas, fills, inventario ni matching en ese paso.

### Límites conservados

- PAPER detenido; sin dinero real, claves privadas ni órdenes reales.
- No se instala otra APK ni se repiten pruebas físicas.
- No tocar `.test2` ni sus datos.
- PR #3 permanece abierto/draft, sin fusionar y sin cambiar su rama base.


## Integración informativa del evaluador PAPER por orden (11 dic 2026)

**Rama:** `feature/platform-neutral-domain-contracts`  
**Commits de código:** `0a0df56438d8774daeebadd4e171f96fb1c84ca9` (evaluación por símbolo) y `940ec4e1943b38f7d815155381a85891f3e24cc2` (alcance de política de riesgo).  

### Resultado implementado

El dashboard Android existente conecta ahora el contrato puro `evaluate_paper_readiness` con las órdenes obtenidas del snapshot SQLite coherente. Cada orden se evalúa con la evidencia de su propio símbolo; la política de riesgo se trata como global y se comprueba que la política aprobada permita el símbolo y tipo de orden correspondientes.

La evaluación exige evidencia vigente y aprobación efectiva:
- Para reglas de mercado se comprueba el estado aprobado, la versión más reciente y su vigencia de captura de 15 minutos.
- Para costes y riesgo se comprueba que la versión aprobada sea también la versión más reciente; una versión posterior pendiente impide reutilizar una aprobación anterior.
- La política de riesgo también debe incluir el símbolo y tipo de orden evaluados.
- Cotización y feed se toman del bloque de datos del símbolo de esa orden. La ausencia o antigüedad de datos de ETH, por ejemplo, no se sustituye con los datos de BTC.
- La contabilidad permanece no disponible porque todavía no existen reservas de efectivo, fills aplicados e inventario de activos conciliado. Por tanto, la evaluación no puede superar el bloqueo contable; incluso si todos los hechos estuvieran disponibles, el contrato conserva el bloqueo `BLOCKED_EXECUTION_NOT_IMPLEMENTED`.

El dashboard presenta el estado y los bloqueos por orden. La ruta es informativa y de solo lectura: no cambia órdenes, no crea reservas, fills, posiciones ni movimientos, y no autoriza ejecución.

### Validación CI del commit exacto

- Python checks: [run 48806391679 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48806391679). Completó instalación, migraciones SQLite/PostgreSQL, validación Docker Compose, construcción y smoke tests del backend, pruebas PostgreSQL y validación del bundle de backup.
- Android prototype checks: [run 48806391719 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48806391719). Compiló el APK debug para ARM64 y ARMv7 y publicó el artefacto.

### Límites y siguiente paso

- CI valida la suite y la compilación, no sustituye una prueba física del dashboard en el teléfono. No se solicita instalar otra APK.
- No hay ciclo PAPER automático ni ejecución de órdenes; el motor sigue sin autorización económica.
- No se tocó `.test2` ni sus datos. No se fusionó PR #3 ni se cambió su rama base.
- Siguiente paso: auditar la integración recién conectada y sus pruebas por símbolo/estado de aprobación, buscando falsos positivos y casos de fail-closed antes de avanzar hacia cualquier componente transaccional. No implementar reservas, fills, inventario ni matching en esa auditoría.


## Corrección de prueba de invalidación de reglas y CI verificada (11 dic 2026)

**Commit correctivo:** `6cc7b9af58a8ae73cd3e392e8bd24bf3d81b3aaf`.

### Causa y corrección

La prueba que comprueba que un borrador posterior invalida la aprobación anterior de reglas de mercado intentaba guardar una captura idéntica a la ya aprobada: mismos filtros y misma fecha de captura. El almacén deduplica capturas idénticas y devuelve el registro existente, por lo que la prueba no estaba creando una nueva versión. El test esperaba incorrectamente que la aprobación anterior quedara invalidada.

Se corrigió únicamente el escenario de prueba: la nueva captura usa un `tickSize` diferente (`0.02` frente a `0.01`). Ahora se crea una versión nueva real y se verifica que las evidencias de aprobación de riesgo, costes y reglas anteriores dejan de considerarse vigentes cuando existe un borrador posterior. No se modificó lógica productiva ni se relajaron validaciones.

### Incidencia previa

El commit `a153eaaf983e632f4de0b933ed55b93e1cc59c05` había dejado Android en SUCCESS, pero Python falló en esa aserción de la prueba de integración. El fallo era del escenario de prueba descrito arriba; no se ocultó ni se cambió la expectativa de seguridad.

### CI del commit correctivo exacto

- Python checks: [run 48810063367 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48810063367). Completó instalación backend/engine, migraciones SQLite y PostgreSQL, Docker Compose, construcción y smoke tests, pruebas PostgreSQL y validación del bundle completo de backup.
- Android prototype checks: [run 48810063139 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48810063139). Compiló el APK debug para ARM64 y ARMv7 y publicó el artefacto.

### Estado y límites

La prueba de invalidación por nueva versión ahora está correctamente planteada y ambos workflows del commit exacto finalizaron en SUCCESS. Esto valida la suite y la compilación, no una prueba física nueva en el teléfono ni el funcionamiento completo de un ciclo PAPER.

- No instalar otra APK; la instalación anterior sigue siendo la única autorizada.
- No tocar `.test2` ni sus datos.
- No fusionar PR #3 ni cambiar su rama base.
- PAPER continúa sin ejecución real, claves privadas, reservas, fills aplicados ni inventario conciliado.
- No conectar matching ni autorización de ejecución.

### Siguiente paso

Auditar con pruebas específicas la selección de versiones y la semántica de aprobación para riesgo, costes y reglas, incluidos estados retirados, borradores posteriores, duplicados y datos inconsistentes. Mantener el evaluador como informe de solo lectura y fail-closed.



## Auditoría de vigencia de aprobaciones PAPER y CI verificada (11 dic 2026)

**Commits de auditoría/corrección:** `a159e4e39201ada3ff59508707da81c2ff08df1d`, `e95ee322e49d4775054d0e0488e93cb5c677ff68`, `062d94952a5f8cdb9b735f9caedc121a8f8ce991`, `5bafbf28ec6617711aef115f9c2f82002e19b08e`, `f6a73fd442d29bb0ad060b815b454ce82697ab67`, `5f059d5752aa0b36361c35e4b3ec1cf7392c8c31`, `731e178d5588716ab5036ee3b1074dcf83fe462d`, `84c6748e155a9664f6eaaac335c9a97e1c70220e`, `0d93aec938535635e32d1c9ea05a75442fcc8498`, `d46e7f4194227394b14ed856a8e8f6692c949eef`, `928ee241aa42792e9bbbf4b2dcee0ab3ae7633dd`.

### Hallazgo y cambios

La auditoría encontró que algunas consultas directas de aprobación podían devolver una versión aprobada antigua aunque existiera un borrador posterior. También se detectó que las validaciones de reglas y riesgo podían retornar por estado VALIDATED antes de comprobar que la versión siguiera siendo la más reciente.

Se ajustaron los almacenes SQLite de riesgo, costes y reglas de mercado para exigir que la aprobación activa corresponda a la versión más reciente. Los métodos de validación y aprobación comprueban esa condición dentro de la transacción antes de aceptar cambios. Las consultas `approved()` no presentan como vigente una aprobación anterior cuando existe una versión más reciente pendiente o en otro estado. Se añadieron pruebas de regresión para borradores/capturas posteriores y aprobaciones obsoletas.

La primera ejecución Python detectó un caso de orden de comprobaciones en la validación de reglas ya aprobadas: el método rechazaba correctamente la operación, pero informaba primero el estado y no que la versión era obsoleta. El commit `928ee241aa42792e9bbbf4b2dcee0ab3ae7633dd` cambió el orden para comprobar primero que el registro fuera la versión más reciente. No se retiraron restricciones ni se relajaron pruebas.

### CI del commit correctivo exacto

- Python checks: [run 48813884172 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48813884172).
- Android prototype checks: [run 48813884080 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48813884080).

Ambos workflows finalizaron en SUCCESS sobre el mismo commit `928ee241`. Esto valida la suite Python y la compilación Android ARM64/ARMv7; no equivale a una nueva prueba física en el teléfono ni habilita ejecución PAPER.

### Estado y límites

- La selección de la aprobación activa queda protegida frente a versiones posteriores en riesgo, costes y reglas.
- La evaluación por orden continúa siendo informativa, de solo lectura y fail-closed.
- No se crean reservas, fills, posiciones ni movimientos; contabilidad no está lista y ejecución no está autorizada.
- No se instalará otra APK sin autorización expresa; no se toca `.test2` ni sus datos.
- PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- El sistema sigue exclusivamente en PAPER; no hay claves privadas ni órdenes reales.

### Próximo paso técnico

Consolidar el contrato de análisis técnico antes de ampliar indicadores o estrategias. El estado implementado es: descarga pública de velas OHLCV cerradas, validación de continuidad/tiempos y persistencia local; RSI 14, EMA 12/26 y MACD 12/26/9. Pendiente: EMA 50/200, ATR, ADX, Bollinger, VWAP, análisis de volumen, clasificación de régimen, confirmación multitemporal, selector de estrategias y backtesting. Esos componentes se añadirán incrementalmente con aritmética determinista, suficientes velas de calentamiento y pruebas; no se producirán señales de compra/venta hasta validar el diseño y los datos. Las primeras familias a estudiar serán seguimiento de tendencia y reversión a la media, siempre en simulación PAPER y sin autorización de ejecución.


## Diseño de análisis técnico registrado (11 dic 2026)

Se creó `docs/DISENO_ANALISIS_TECNICO_Y_ESTRATEGIAS.md` en el commit `43494e71af5b22ace303b7a6da447d876a3d7abd`. El documento separa lo ya implementado (OHLCV público validado, RSI 14, EMA 12/26 y MACD 12/26/9) de lo pendiente. Define incrementos para EMA 50/200, ATR, ADX, Bollinger, VWAP, volumen, régimen, multitemporal, estrategias de tendencia/reversión y backtesting. También fija calentamiento, aritmética Decimal, ausencia de look-ahead, migraciones SQLite compatibles y límites PAPER. Es documentación de diseño; no añade señales ni cambia el comportamiento de la aplicación.


### Auditoría de límites para ampliar indicadores

La revisión de integración quedó registrada en `docs/DISENO_ANALISIS_TECNICO_Y_ESTRATEGIAS.md`, commit `89c8e23f85915d5cbe72f5b422d56d6b2707e251`. La API pública acepta 34–500 velas y SQLite ya permite almacenar hasta 500, pero el botón Android sigue solicitando explícitamente 100. La tabla de análisis solo contiene las columnas de indicadores actuales y el esquema local está en migración v8. Por ello, EMA 200/ATR no deben añadirse solo al cálculo Python: el incremento deberá incluir migración aditiva, validación del almacenamiento, pruebas con 199/200/500 velas y actualización coordinada de la solicitud Android. No se modificó código de ejecución en esta auditoría.


## Primera ampliación de indicadores técnicos y migración SQLite v9 (11 dic 2026)

**Rama:** `feature/platform-neutral-domain-contracts`  
**Commit final de implementación y compatibilidad:** `ed1466eb405de8a173cdef3007a6c9981adbdef5`.

### Cambios implementados

- `engine/trading_engine/technical_indicators.py` calcula EMA50 y EMA200 con semilla SMA, y ATR14 mediante True Range y suavizado Wilder.
- EMA50/EMA200 devuelven `null` hasta disponer de 50/200 velas. La primera EMA200 es su semilla SMA; observaciones posteriores actualizan el valor recursivamente.
- ATR14 requiere 15 velas para formar los primeros 14 True Range, usando el cierre anterior.
- `engine/trading_engine/technical_analysis_store.py` valida y persiste los tres campos; permite NULL durante el calentamiento y rechaza ATR negativo/no finito.
- `engine/trading_engine/android_database.py` añade migración v9 aditiva con columnas nullable `ema_50`, `ema_200` y `atr_14`. No se alteraron las migraciones 1–8.
- `android_app.py` solicita 500 velas por defecto. Android también solicita 500 y presenta EMA50, EMA200 y ATR14 en el panel.
- Antes de la lectura inicial del dashboard, Android ejecuta `prepare_local_database`. Si ya existe una base v8, la cadena normal la actualiza a v9 antes de abrir el snapshot read-only. Si la base no existe, la función no crea una base vacía.
- El diagnóstico Android y las pruebas de historial local se actualizaron para reconocer v9.

### Pruebas añadidas o actualizadas

- Límites EMA50: 49/50 velas.
- Límites EMA200: 199/200 velas y ventana de 500.
- ATR14 determinista en serie OHLCV conocida y rechazo de valores negativos en persistencia.
- Persistencia y reapertura de EMA50/EMA200/ATR14.
- Migración v8→v9 conservando los valores históricos y dejando NULL los nuevos campos no calculados.
- Preparación de base v8 durante el arranque y comprobación de que una base ausente no se crea.
- Historial compartido de migraciones, test de rollback y diagnóstico Android actualizados a v9.

### Incidencia de validación y corrección

La primera ejecución completa encontró cuatro fallos de compatibilidad porque algunos tests y el probe Android seguían esperando el esquema v8; además, el test de rollback reutilizaba el número 9 ya asignado a la migración real. Se corrigieron esas referencias y el test de rollback pasó a usar una migración de prueba v10. No se relajaron restricciones ni se ocultaron fallos.

### CI del commit final exacto

- Python checks: [run 48816829565 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48816829565).
- Android prototype checks: [run 48816829549 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48816829549). Compilación APK debug ARM64 y ARMv7 superada.

La CI valida la suite y la compilación, pero no sustituye una prueba física en el teléfono. No se ha solicitado ni realizado otra instalación.

### Límites conservados y siguiente paso

- Solo PAPER informativo: no se generan recomendaciones, señales, órdenes, reservas, fills, posiciones ni movimientos; `strategy_evaluation_enabled=False` y `execution_authorized=False`.
- No se ha habilitado conexión privada ni ejecución en Binance.
- No se instaló otro APK ni se modificó `.test2` o sus datos.
- PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: auditar la integración de EMA50/EMA200/ATR14 y sus resultados persistidos en snapshots v9; después abordar ADX14 en un incremento separado, con calentamiento documentado y pruebas. No mezclar todavía Bollinger, VWAP, estrategias o backtesting.


## Auditoría de snapshot de indicadores y CI verificada (11 dic 2026)

**Rama:** `feature/platform-neutral-domain-contracts`  
**Commit de prueba:** `56b7e21f597a42f67c6c416fcf62b874630ab5ae`.

### Cobertura añadida

Se añadió `test_snapshot_exposes_persisted_ema50_ema200_and_atr14` en `engine/tests/test_local_snapshot.py`. La prueba guarda un análisis técnico de 500 velas en SQLite, lo recupera mediante `read_local_snapshot` y verifica que el snapshot expone EMA50, EMA200 y ATR14 con estado FRESH. También comprueba que la lectura no genera recomendación, no activa evaluación de estrategia y no autoriza ejecución.

### CI del commit exacto

- Python checks: [run 48825255320 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48825255320).
- Android prototype checks: [run 48825255284 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48825255284), compilación ARM64 y ARMv7 superada.

Ambos workflows finalizaron correctamente. Esto valida la prueba Python y la compilación Android; no sustituye una prueba física ni implica que exista un ciclo PAPER automático.

### Estado y límites

- La ruta de lectura coordinada recupera EMA50, EMA200 y ATR14 persistidos en el snapshot.
- Se conserva SQLite v9; esta prueba no requiere migración adicional.
- No se modificó lógica de ejecución ni se añadieron señales.
- No se instalará otra APK; `.test2` y sus datos permanecen intactos.
- PR #3 sigue abierto/draft, sin fusionar y con su rama base intacta.
- El sistema continúa en PAPER informativo, sin claves privadas ni órdenes reales.

### Siguiente paso

Auditar el cálculo e integración de ADX14 antes de implementarlo: revisar la metodología de suavizado Wilder y calentamiento, la interfaz de indicadores, los límites OHLCV, la persistencia SQLite y la presentación Android. Después definir un incremento aislado con migración aditiva v10 y pruebas de bordes y series conocidas. No mezclar todavía Bollinger, VWAP, estrategias, señales ni backtesting.


## Implementación ADX14 y migración SQLite v10 — CI pendiente (11 dic 2026)

**Rama:** `feature/platform-neutral-domain-contracts`  
**Último commit de código:** `2e407facf84538281a323002fde8e436a749692d`.  
**Prueba adicional de migración v9→v10:** `c9b84a71799ef515abf140b674c452abdc6f0e9d`.  
**Diseño:** `docs/DISENO_ANALISIS_TECNICO_Y_ESTRATEGIAS.md`, actualización `2d026dd055c13a80111b1cc07769ce2ff03907ec`.

### Cambios incorporados

- `technical_indicators.py`: ADX Wilder 14, +DI, −DI y DX, con aritmética Decimal. Los movimientos direccionales se seleccionan de forma exclusiva; los empates producen cero. La inicialización usa 14 observaciones direccionales y ADX se inicializa con la media de 14 DX: primera lectura ADX en 28 velas cerradas. Si DI+ + DI− es cero, DX queda en cero.
- `android_database.py`: migración aditiva v10 con cuatro columnas nullable: `di_plus_14`, `di_minus_14`, `dx_14`, `adx_14`. No se reescribieron migraciones previas.
- `technical_analysis_store.py`: valida las cuatro métricas como finitas y dentro de 0–100; inserta, actualiza y lee los campos.
- `local_snapshot.py`: reutiliza la lectura técnica ya coordinada; la prueba confirma que los campos nuevos atraviesan SQLite→snapshot sin pérdida.
- `MainActivity.kt`: presenta DI+, DI−, DX y ADX. Los campos NULL de análisis históricos migrados se muestran como «Sin calcular; vuelve a analizar», para no confundirlos con un calentamiento activo.
- Pruebas: límites 27/28 velas, tendencias ascendentes/descendentes, mercado plano, validación de rango, persistencia, snapshot coordinado, migración v8→v10 y conservación explícita de EMA50/EMA200/ATR14 en migración v9→v10.

### CI del commit final de código

Pendiente de terminar al registrar esta entrada:
- Python checks: [run 48827322783](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48827322783) — IN_PROGRESS.
- Android prototype checks: [run 48827322774](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48827322774) — IN_PROGRESS.

No declarar el incremento validado hasta comprobar ambos workflows del commit exacto. Los runs previos de commits intermedios no sustituyen esta validación final.

### Límites y siguiente paso

- No se activa clasificación de régimen, filtro de estrategia, señal de compra/venta, reserva, fill ni ejecución.
- PAPER continúa informativo; `strategy_evaluation_enabled=False` y `execution_authorized=False`.
- No instalar otra APK; no tocar `.test2` ni sus datos.
- PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: verificar Python y Android CI del commit `2e407fac`; corregir solo fallos demostrados. Si ambos pasan, registrar el resultado definitivo y continuar con el siguiente indicador independiente, sin mezclar Bollinger, VWAP o estrategias.


## 78. Bollinger Bands (20, 2) implementado y CI verificada — 2026-12-11

- Rama: `feature/platform-neutral-domain-contracts`.
- Commit de código validado: `fd82798fe64559d7757e074d19d1dd9f3de6d2bf`.
- Se incorporaron Bandas de Bollinger (20, 2): media móvil simple de 20 cierres, desviación estándar poblacional y multiplicador 2, con aritmética Decimal y cálculo determinista.
- El indicador se integra en el cálculo técnico, almacenamiento SQLite, snapshot coordinado y presentación Android. La migración local v11 es aditiva; no se reescribieron migraciones anteriores.
- Las pruebas cubren calentamiento (19/20 velas), serie plana, desviación poblacional, precisión independiente del contexto Decimal global, persistencia/lectura y compatibilidad de datos existentes.
- CI del commit exacto:
  - Python checks [run 48830108806 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48830108806). Incluye migraciones, Docker runtime, pruebas PostgreSQL y validación del paquete completo de backup.
  - Android prototype checks [run 48830108822 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48830108822). Compilación ARM64/ARMv7 superada.
- La CI valida las pruebas automatizadas y la compilación; no sustituye una prueba física del APK. No se solicitó ni realizó otra instalación.
- Límites conservados: PAPER informativo; no se generan recomendaciones/señales automáticas ni se autoriza ejecución. No se conectaron credenciales privadas ni órdenes reales. No se tocó `.test2` ni sus datos. PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: auditar la integración de Bollinger en el snapshot y la interpretación de sus valores en Android; después revisar VWAP como incremento separado. No crear un selector de estrategias ni señales hasta completar y validar el diseño de régimen, volumen y multitemporal.


## 79. Auditoría previa de VWAP técnico — 2026-12-11

- Se revisó el historial OHLCV local, paginación Binance, cálculo técnico, almacenamiento SQLite, UI Android y el servicio backend VWAP existente.
- Hallazgo clave: `backend/app/services/binance_trade_vwap_service.py` calcula VWAP rolling de `aggTrades` (1–1440 minutos) para el fallback de PERCENT_PRICE. Es backend, tiene otra semántica y no está integrado en el indicador técnico Android; no debe confundirse ni reutilizarse como VWAP de sesión del panel.
- El motor Android obtiene OHLCV con `fetch_public_ohlcv`, limitado a 34–500 velas en una sola petición; el parser de esa ruta admite hasta 1000. El helper `binance_klines_pagination` soporta páginas de hasta 1000 y cursor no solapado, pero no está conectado a descarga de sesión.
- Definición acordada para el futuro indicador: VWAP diario anclado a 00:00 UTC, calculado sobre velas 1m cerradas de la sesión en curso; precio típico `(high+low+close)/3), ponderado por volumen base. Nunca sustituir volumen base por quote volume ni precio típico por close.
- Se exige continuidad completa desde 00:00 UTC hasta la última vela cerrada, sin huecos, duplicados ni velas abiertas. Si falta historial, falla una página o volumen base agregado es cero, resultado NULL/no disponible; no usar el último valor ni rellenar huecos.
- Una sesión de 1440 velas requiere dos páginas (1000+440). Se conservará separada la adquisición normal de 500 velas para los demás indicadores; VWAP tendrá dataset/metadatos propios y persistencia aditiva dedicada, sin forzar el límite de `bar_count <= 500`.
- El servicio aggTrades existente permanece exclusivamente en su contexto PERCENT_PRICE; no se modificó ni se conectó al motor Android.
- Documentación de diseño actualizada en `docs/DISENO_ANALISIS_TECNICO_Y_ESTRATEGIAS.md`, apartado 12, commit `c2561c27be44a890f71a7e3fa8ed2c061860ae46`.
- No se modificó código, migraciones, UI ni comportamiento; VWAP no está implementado ni habilitado. PAPER sigue siendo informativo, sin señales ni ejecución.
- Siguiente paso: implementar adquisición paginada de sesión UTC y validador específico, con pruebas de continuidad y fallos antes de añadir fórmula/persistencia/UI. No reutilizar aggTrades ni cambiar los límites generales de OHLCV.


## 80. VWAP de sesión UTC: adquisición y cálculo puro validados — 2026-12-11

- Rama: `feature/platform-neutral-domain-contracts`.
- Adquisición: `market_history.fetch_public_ohlcv_session(symbol)` consulta el reloj del servidor Binance Spot y obtiene la sesión 1m desde 00:00 UTC mediante paginación. Comprueba número esperado, continuidad, orden y cierre de las velas; rechaza páginas incompletas y fallos de página sin devolver un resultado parcial.
- Límite correcto para la sesión actual: máximo 1439 velas cerradas. No se incluye la vela del minuto en curso mientras siga abierta.
- Cálculo puro: `engine/trading_engine/session_vwap.py`, función `calculate_session_vwap`. Usa precio típico `(high + low + close) / 3` y volumen base, con Decimal. Retorna VWAP y metadatos de sesión (símbolo, inicio UTC, última vela, cantidad y volumen base acumulado).
- Pruebas de cálculo cubren ponderación por volumen base, precio típico, precisión Decimal, volumen cero, sesión incompleta, huecos y origen distinto de medianoche.
- Commit de cálculo validado: `a07575dc7ac44d576d927160309ce70ab01b1cf0`.
- CI del commit exacto:
  - Python checks [run 48903645488 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48903645488).
  - Android prototype checks [run 48903645516 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48903645516).
- Alcance: adquisición pública/read-only y cálculo puro. Todavía no hay persistencia VWAP en SQLite, migración v12, integración en snapshot ni presentación Android. Tampoco se generan señales, recomendaciones, evaluación de estrategia, órdenes, reservas, fills, posiciones ni autorización de ejecución.
- Se mantiene PAPER informativo, sin claves privadas ni operaciones reales. No se instaló APK, no se tocó `.test2` ni sus datos, y PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: inspeccionar el esquema v11 y el contrato del snapshot para diseñar una migración local v12 aditiva que persista VWAP y metadatos verificables, con pruebas de migración v11→v12 y lectura coherente read-only. No conectar UI hasta que esa capa esté validada.


## 81. Auditoría de persistencia VWAP y diseño de migración v12 — 2026-12-11

- Se inspeccionaron `android_database.py`, `local_snapshot.py`, `technical_analysis_store.py`, `android_app.py` y `MainActivity.kt` en la rama `feature/platform-neutral-domain-contracts`.
- El esquema local actual es v11. `market_analysis_latest` guarda indicadores por proveedor/símbolo/intervalo y limita `bar_count` a 500. No es correcto insertar ahí VWAP de sesión, cuyo dataset 1m puede alcanzar 1439 velas.
- Decisión: tabla separada para VWAP de sesión, clave por proveedor/símbolo/inicio UTC, con estado, última vela, captura, cantidad real/esperada, volumen base, valor nullable y código de error acotado. Migración v12 será aditiva; no se modifican migraciones 1–11.
- Estados previstos: READY, INCOMPLETE, NO_VOLUME y ERROR persistidos; STALE se deriva durante la lectura, sin escritura. Un resultado inválido no conserva un valor anterior como si fuera actual.
- El snapshot leerá VWAP en la misma conexión read-only/transacción que el resto de dominios, por símbolo. Android hará una consulta puntual y mostrará valor solo cuando esté READY y FRESH; no habrá proceso continuo en segundo plano.
- Documentación de diseño: apartado 14 de `docs/DISENO_ANALISIS_TECNICO_Y_ESTRATEGIAS.md`.
- No se modificó código, base, migraciones ni UI en esta auditoría. No se instaló APK, no se tocó `.test2` ni sus datos; PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: implementar primero migración v12 y almacén SQLite aislado con pruebas de integridad, estados, idempotencia y migración v11→v12. Después integrar lectura read-only en snapshot; solo entonces conectar Android.



## 82. VWAP local: persistencia, snapshot y panel Android integrados — 2026-12-12

- La migración SQLite local v12 y el almacén aislado `SQLiteSessionVWAPStore` ya están implementados. La tabla `market_session_vwap_latest` conserva estado, símbolo, sesión UTC, captura, última vela, cantidades, volumen base, VWAP y código de error. Las migraciones 1–11 permanecen intactas y v11→v12 es aditiva.
- El almacén valida READY y NO_VOLUME contra la última vela esperada de la sesión, exige volumen/VWAP positivos para READY, evita regresión temporal y mantiene escritura idempotente. INCOMPLETE/ERROR no presentan valor VWAP.
- `local_snapshot.py` incorpora VWAP a la misma conexión read-only/transacción que el resto del snapshot, por símbolo. STALE se calcula al leer y oculta el valor; la lectura no escribe el estado. Un snapshot inicial sin base mantiene VWAP NOT_AVAILABLE sin crear la base.
- `android_app.py` y `MainActivity.kt` exponen la sección VWAP de sesión UTC. La pantalla muestra el valor solo cuando está READY y FRESH; también muestra anclaje, última vela, velas reales/esperadas, volumen base y estado/error. Si está obsoleto o incompleto no recicla un valor anterior.
- Pruebas añadidas para VWAP fresco, multi-símbolo, lectura en la misma transacción WAL, corrupción de READY, persistencia y estados. Se corrigieron fixtures que no representaban una sesión completa; no se relajaron validaciones.
- Commit de integración del snapshot y UI: `54e7674dfb413100a6a79052b405e42f18df071d`. CI de integración: Python checks [run 48909852905 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48909852905) y Android prototype checks [run 48909852911 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48909852911).
- Commits de corrección de fixtures: `1bfb3012ddfb7919f3c9698193da3387bd0ab6e4`, `dcff2fb211cc51b91c402a78dc12a508d3aa400c`, `389628aa40d4f5acb50140d6d42f351a9d78b2e8`, `54fabf607afe4865580f6e9b56ee30722d4727f0`, `e46ceb44a182326c8e65b7affae729604ead3bd0` y `161c6e5254e3bae5bf06fe5a7b903942618346ba`. CI Python final [run 48965841600 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48965841600), incluidas migraciones PostgreSQL, pruebas completas, Docker runtime y validación del paquete de backup.
- Alcance pendiente: conectar la adquisición puntual de la sesión Binance → cálculo → persistencia → refresco del panel. La adquisición y el cálculo puros ya existen, pero todavía no se ha conectado este recorrido de extremo a extremo a una acción Android.
- Sin estrategias ni señales automáticas, sin reservas/fills/posiciones y sin autorización de ejecución. PAPER sigue siendo informativo; no se han usado claves privadas ni órdenes reales. No se instaló APK, no se tocó `.test2` ni sus datos, y PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: conectar el recorrido puntual de adquisición→cálculo→almacén→dashboard con metadatos de captura derivados del reloj del servidor Binance. Los fallos deben quedar explícitos y nunca guardar VWAP parcial ni presentar un valor antiguo como actual. No activar ejecución ni trabajo continuo en segundo plano.


## 83. Flujo completo de actualización puntual de VWAP conectado — 2026-12-12

- Se añadió `android_app.fetch_and_store_session_vwap(private_data_dir, symbol)`: descarga la sesión UTC completa mediante `fetch_public_ohlcv_session`, calcula el VWAP con `calculate_session_vwap` y persiste el resultado validado mediante `SQLiteSessionVWAPStore.save_result`.
- Los metadatos de captura y el número esperado se derivan del manifiesto validado de la descarga; no se usan el reloj del teléfono ni valores inventados.
- Ante fallo de red, página incompleta o cálculo inválido, la operación devuelve ERROR y no persiste un resultado parcial. No se escribe un ERROR/INCOMPLETE artificial cuando no existe un manifiesto de sesión fiable; el panel mantiene el registro previo, que el snapshot clasifica como STALE si ya no corresponde a la última vela cerrada actual.
- Android incorpora el botón explícito **Calcular VWAP de sesión UTC**. Ejecuta la consulta puntual en el worker, persiste y vuelve a leer el snapshot coordinado. No se activa un proceso continuo ni una tarea de fondo.
- Pruebas nuevas verifican el recorrido de fachada de Android hasta la persistencia, los metadatos UTC y que un fallo no cree una base ni guarde datos parciales.
- Commit de conexión de adquisición/cálculo/persistencia: `70726f6b5d5309bde70e1b09ff21224d28f11e3d`. Pruebas de flujo: commit `6c0e60389092d97c03a12e7cf4984ecba8c76506`. Botón Android: commit final `21822ea17f430efba74f06c1cc17543eda3ef34c`.
- CI del commit final:
  - Python checks [run 48966287635 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966287635), incluidas pruebas PostgreSQL, Docker runtime y backup completo.
  - Android prototype checks [run 48966287671 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966287671), compilación ARM64/ARMv7.
- VWAP ya tiene recorrido funcional de actualización manual desde Android hasta SQLite y vuelta al panel. La actualización real contra Binance y la prueba física en el teléfono todavía no se han realizado en esta fase; no se pidió ni ejecutó una instalación APK.
- Se mantiene PAPER informativo, sin señales automáticas, estrategias, reservas, fills, posiciones ni autorización de ejecución. No se usan claves privadas ni órdenes reales. No se tocó `.test2` ni sus datos; PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: auditar la respuesta y presentación Android para todos los resultados de la operación (READY, error de red, sesión UTC nueva, sesión antigua/stale) y comprobar que la UI no presente metadatos del día anterior como sesión actual. Después se podrá revisar el diseño de régimen/volumen/multitemporal, sin activar señales ni ejecución.


## 84. Auditoría de estados VWAP en panel y cambio de día UTC — 2026-12-12

- Se comprobó que el snapshot consulta exclusivamente la sesión UTC del día actual. Al cambiar de fecha no devuelve metadatos ni valor de la sesión anterior; la respuesta pasa a NOT_AVAILABLE/MISSING hasta que se calcule la nueva sesión.
- Se añadió regresión para NO_VOLUME: el panel recibe el estado explícito, volumen base cero y valor NULL; no convierte el resultado en cero ni muestra el último VWAP válido.
- La UI presenta freshness_status (FRESH, STALE, MISSING, INCOMPLETE, NO_VOLUME o ERROR) y muestra el valor únicamente para READY+FRESH. Los metadatos de sesión corresponden al día UTC consultado.
- Pruebas nuevas: test_snapshot_exposes_no_volume_state_without_zero_or_old_value y test_snapshot_never_reuses_previous_utc_session_vwap_after_day_rollover.
- Commit de auditoría/tests: a114e1d6e4b4f1b6da4cccee0dc5e56661980e7a.
- CI del commit exacto:
  - Python checks [run 48966658958 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966658958), con migraciones, PostgreSQL, suite completa, Docker runtime y backup.
  - Android prototype checks [run 48966658912 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48966658912), compilación ARM64/ARMv7.
- No se instaló APK ni se hizo prueba de red real desde el teléfono. No se modificó .test2; PAPER continúa informativo, sin señales ni ejecución real. PR #3 permanece abierto/draft, sin fusionar.
- Siguiente paso: revisión final del flujo de error y de la acción Android, y después pasar al diseño descriptivo de régimen de mercado y volumen antes de definir estrategias. No habilitar señales ni ejecución.


## 85. Auditoría final VWAP y diseño de volumen/régimen — 2026-12-12

### Auditoría de la acción Android y manejo de errores

- Se revisaron `android_app.fetch_and_store_session_vwap`, `MainActivity.calculateSessionVWAP`, `renderSessionVWAP`, `handleDashboardSnapshotFailure` y `local_snapshot._read_session_vwap`.
- Resultado: la acción se ejecuta en el worker, descarga y valida la sesión completa, calcula y guarda solo READY completo y después vuelve a leer el snapshot coordinado. El error no incluye detalles privados de red.
- Si falla adquisición/cálculo/persistencia, no se escribe un resultado parcial. Android presenta el mensaje de error y vuelve a mostrar el snapshot anterior solo si sigue siendo válido para la sesión y la última vela cerrada; de lo contrario, el snapshot lo clasifica STALE y oculta el valor.
- Si el snapshot falla, la pantalla invalida los datos visibles, marca los dominios NO DISPONIBLE y bloquea acciones dependientes del dashboard. El botón de actualización general sigue siendo la vía para recuperar la lectura.
- El snapshot solo consulta la sesión UTC actual; tras medianoche no reutiliza la fila del día anterior. NO_VOLUME conserva estado explícito y valor NULL.
- No se detectó un defecto reproducible que justifique cambiar el código. No se hicieron cambios de ejecución en esta auditoría.

### Diseño acordado para el siguiente incremento (solo documentación)

- Fuente de volumen: `OHLCVBar.volume`, volumen del activo base Binance Spot, Decimal finito no negativo. No se inferirá quote-volume ni número de operaciones porque el contrato actual no los expone.
- Volumen relativo: volumen de la última vela cerrada dividido por la media de las 20 velas cerradas anteriores; la vela actual queda fuera de la línea base. Requiere 21 velas. Si la media previa es cero, ratio NULL + `NO_BASELINE_VOLUME`; volumen actual cero con baseline positivo produce ratio cero.
- Rango previo: máximo high y mínimo low de las 20 velas anteriores, excluyendo la vela evaluada. Solo el cierre de la última vela cerrada puede quedar estrictamente por encima/debajo del rango para producir un estado de ruptura candidata.
- Contexto de mercado: componentes separados para estructura EMA50/EMA200, presión DI+/DI−, ADX numérico, ATR porcentual, ancho Bollinger porcentual, rango previo y volumen relativo. No se fijan umbrales arbitrarios.
- Hasta calibrar y validar reglas con backtesting cronológico/walk-forward, el régimen global será `INDETERMINATE`; no habrá etiquetas definitivas TRENDING/RANGING ni «ruptura confirmada».
- Los campos corresponden a la ventana OHLCV general, no al VWAP diario. La propuesta de persistencia es migración local v13 aditiva tras auditar consumidores de `market_analysis_latest`; migraciones 1–12 no se reescriben.
- Diseño completo en `docs/DISENO_ANALISIS_TECNICO_Y_ESTRATEGIAS.md`, sección 15. El inventario inicial del documento también fue corregido para reflejar ADX, Bollinger y VWAP ya implementados.

### Límites y siguiente paso

- No se modificó código de ejecución, SQLite, UI, APK ni configuración de operación.
- PAPER sigue exclusivamente informativo: sin recomendaciones accionables, señales automáticas, reservas, fills, posiciones ni órdenes reales.
- No se instaló APK, no se tocó `.test2` ni sus datos, y PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: auditar en detalle los consumidores actuales de `market_analysis_latest`, `SQLiteTechnicalAnalysisStore` y snapshot Android para preparar la migración v13 sin romper compatibilidad; solo después implementar volumen relativo y rango previo en un incremento pequeño con pruebas de límites.


## 86. Volumen relativo y rango previo implementados; CI completa superada — 2026-12-12

- Se incorporó `engine/trading_engine/market_context.py` para calcular contexto descriptivo de la última vela cerrada: volumen base, media de las 20 velas anteriores, volumen relativo, máximo/mínimo del rango previo de 20 velas y posición del cierre respecto a ese rango.
- La vela evaluada queda excluida tanto de la media de volumen como del rango de referencia. Se requieren 21 velas para disponer de 20 velas previas más la actual. Se conservan estados explícitos `INSUFFICIENT_HISTORY` y `NO_BASELINE_VOLUME`; volumen cero sigue siendo un dato válido y no se sustituye por epsilon.
- La integración se realiza en `technical_indicators.py`, `technical_analysis_store.py`, snapshot coordinado y panel Android. SQLite local v13 agrega columnas a `market_analysis_latest`; las migraciones 1–12 no se reescribieron. Los datos históricos v12 se conservan y los campos nuevos quedan NULL/estado no disponible hasta disponer de cálculo.
- La precisión Decimal se conserva sin normalización que pueda redondear según el contexto decimal. El rango usa high/low de las 20 velas previas y compara estrictamente el close de la vela evaluada; un cierre igual al límite no se considera ruptura.
- Se actualizaron pruebas de indicadores, store, snapshot, migraciones y smoke Android para esquema v13. Los fallos iniciales detectados correspondían a fixtures y expectativas de tests que todavía asumían schema v12; se corrigieron esas expectativas sin relajar validaciones.
- Commit de código validado: `7ca6fc6e63d70dcbc905c4ca168ec74dabee1a4c`.
- CI exacta del commit:
  - Python checks [run 48977155990 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48977155990).
  - Android prototype checks [run 48977155937 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48977155937), compilación ARM64/ARMv7.
- El resultado es exclusivamente descriptivo. No hay umbrales de volumen aprobados, clasificación definitiva TRENDING/RANGING, señales de compra/venta, estrategias activas ni autorización de ejecución. VWAP de sesión permanece como componente separado.
- No se instaló APK, no se tocó `.test2` ni sus datos, no se habilitó operación real y PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: auditar la coherencia matemática y visual de los componentes del contexto (EMA50/EMA200, DI+/DI−, ADX14, ATR%, amplitud Bollinger, rango y volumen), especialmente calentamiento, datos ausentes y denominadores cero. Después diseñar una clasificación de régimen calibrable; no fijar umbrales arbitrarios ni generar señales.


## 87. Corrección de precisión al serializar indicadores — 2026-12-12

- Auditoría detectó que `technical_indicators._decimal_text` usaba `Decimal.normalize()`, que aplica el contexto decimal activo y puede redondear una métrica al serializarla aunque el Decimal original conserve más dígitos.
- Corrección mínima: serializar con `format(value, "f")`, igual que el contexto descriptivo de volumen. No se modificaron las fórmulas RSI, EMA, MACD, ATR, ADX ni Bollinger, ni el esquema SQLite.
- Prueba de regresión añadida: un Decimal de alta precisión mantiene todos sus dígitos bajo contexto global de precisión 6.
- Código: commit `178162d3945716123ccccaeb0635d04a3b564bc5`; prueba: commit `88ecfede4a60eef597ef3b83c2a95a5bd5354ce8`.
- Las ejecuciones disparadas automáticamente por el primer commit todavía no validan por sí solas el test añadido en el segundo commit. La validación final debe corresponder al HEAD actual que incluye ambos cambios; no declarar el fix completo hasta verificar Python y Android sobre ese HEAD.
- Se mantiene PAPER informativo: no se añaden señales ni ejecución.


## 88. Contexto descriptivo de estructura de mercado — migración SQLite v14

- Se añadieron métricas derivadas sin señales: ATR porcentual (ATR14 / último cierre × 100), amplitud Bollinger porcentual ((banda superior − inferior) / media × 100), estructura direccional por cierre/EMA50/EMA200 y presión direccional comparando DI+ y DI−.
- Estructura: UP solo si cierre > EMA50 > EMA200; DOWN solo si cierre < EMA50 < EMA200; MIXED en los demás casos con medias disponibles; UNAVAILABLE durante calentamiento.
- Presión: UP si DI+ > DI−, DOWN si DI− > DI+, NEUTRAL si son iguales y UNAVAILABLE cuando faltan datos. No se asigna umbral al ADX.
- Persistencia mediante migración SQLite local v14 aditiva; columnas anteriores y datos históricos se conservan. Snapshot sigue leyendo los campos en la misma transacción read-only y Android los presenta con el régimen global explícitamente INDETERMINATE.
- Se mantiene PAPER informativo: no se crean señales, recomendaciones, selector de estrategia ni autorización de ejecución.
- La precisión Decimal queda encapsulada en el cálculo; CI de la corrección anterior: Python run 48985079880 SUCCESS y Android run 48985079857 SUCCESS.
- Los cambios de v14 están en validación. No declarar completos hasta que las pruebas Python y la compilación Android del HEAD actual terminen SUCCESS.


## 89. Validación v14 completada y auditoría multitemporal — 2026-12-12

### Cierre de la validación v14

- La corrección de expectativas de migración v14 y del smoke test Android quedó validada por ambos workflows sobre el commit `6646485311d1fb8afcf8f03ba4bafb5aafae16bb`.
- Python checks [run 48986243975 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48986243975).
- Android prototype checks [run 48986244134 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48986244134), compilación ARM64/ARMv7.
- El fallo previo de 16 pruebas se debió a expectativas y cortes de migración que seguían suponiendo v13 después de incorporar v14. Se corrigieron los límites históricos para mantener explícitas las pruebas v8–v13 y se actualizaron las expectativas del esquema actual a v14. No se relajaron restricciones ni se alteraron migraciones anteriores.
- El smoke test Android ahora comprueba `PRAGMA user_version=14` y 14 entradas de migración. No se instaló APK ni se hizo prueba física en el teléfono.

### Auditoría multitemporal

- `fetch_public_ohlcv` ya admite 1m, 5m y 15m, con hasta 500 velas por petición, reloj de servidor, validación de velas cerradas y continuidad independiente.
- El cálculo de indicadores recibe un único dataset y no combina intervalos.
- La tabla `market_analysis_latest` ya separa registros mediante clave `provider + symbol + interval`; el store persiste cada intervalo de forma independiente.
- Límite actual: snapshot/dashboard Android solo lee y presenta 1m. No existe aún captura coordinada, guardado atómico de los tres intervalos ni presentación 1m/5m/15m.
- Riesgo de coherencia identificado: tres llamadas independientes a la función actual obtendrían instantes de servidor distintos. El diseño exige una sola hora de servidor común, ventanas cerradas alineadas, lote validado completo y persistencia atómica.
- Se requiere conservar frescura individual por intervalo y leer el conjunto dentro de una única transacción read-only. No se copiarán indicadores entre intervalos ni se construirá un score combinado.
- Diseño detallado en `docs/DISENO_ANALISIS_TECNICO_Y_ESTRATEGIAS.md`, sección 17. Este commit es documental: no cambia código, base de datos ni Android.

### Próximo paso técnico

Auditar y diseñar el contrato de adquisición por lote con hora de servidor común, identificador/metadato de captura y persistencia atómica sobre la clave existente. Después implementar primero pruebas puras del lote; solo luego conectar store, snapshot y UI en cambios pequeños. No activar señales, estrategias, riesgo adicional ni ejecución.

Permanecen intactas las restricciones: PAPER informativo, sin claves privadas ni órdenes reales; no instalar otro APK; no tocar `.test2` ni sus datos; PR #3 abierto/draft, sin fusionar y con su rama base intacta.


## 90. Captura multitemporal coordinada y persistencia SQLite v15 — 2026-12-12

### Implementación validada

- Se implementó `coordinated_market_history.py` para construir ventanas independientes 1m/5m/15m, alineadas a los cierres de cada intervalo a partir de una única hora de servidor Binance.
- `fetch_public_ohlcv_multi_interval` consulta el reloj del servidor una sola vez y descarga cada intervalo por separado. Cada conjunto debe contener todas las velas cerradas esperadas, sin huecos, duplicados ni desorden. Si falla un intervalo, no devuelve un lote parcial.
- La migración SQLite local v15 añade `capture_id` y `captured_at` a `market_analysis_latest`; las migraciones v1–v14 permanecen intactas.
- `SQLiteTechnicalAnalysisStore.save_batch` valida los tres intervalos, el símbolo y la captura común antes de guardar. Usa una transacción `BEGIN IMMEDIATE`; si un intervalo es antiguo/duplicado o falla cualquier escritura, revierte el lote completo.
- `snapshot_batch` lee los intervalos dentro de una transacción y devuelve READY o INCOMPLETE. La frescura se calcula por intervalo. Registros históricos sin identidad de lote no se presentan como una captura coordinada.
- Una escritura individual mediante `save` invalida la identidad de lote de ese intervalo, evitando que el snapshot confunda una mezcla de capturas con un lote coherente.
- Las pruebas cubren captura común, lote incompleto, símbolo distinto, datos antiguos, fallo inducido/rollback, invalidación por escritura individual y snapshot vacío.

### Validación CI

- Commit validado: `7c4a47b99564797564d5eb900e1513fc736a6258`.
- Python checks [run 48991438955 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48991438955).
- Android prototype checks [run 48991438876 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48991438876), compilación ARM64/ARMv7.

### Límites y siguiente paso

- La adquisición y el almacenamiento coordinados están implementados y validados, pero todavía no están conectados al flujo de `android_app.py` ni presentados como tres paneles en MainActivity.
- El dashboard continúa mostrando el análisis técnico de un solo intervalo. La evaluación PAPER por orden no consume todavía el conjunto multitemporal.
- No se añaden señales, puntuaciones, recomendaciones de compra/venta ni estrategias activas. No se autoriza ejecución.
- No se instaló APK, no se tocó `.test2` ni sus datos, y PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: integrar en la fachada Android la descarga, el cálculo independiente de cada intervalo y `save_batch`; después adaptar el snapshot para exponer READY/INCOMPLETE y los tres resultados por separado. La UI vendrá después de validar ese flujo.


## 91. Integración multitemporal en fachada y Android — CI superada — 2026-12-12

### Flujo conectado

- `android_app.fetch_and_analyze_market_history_multi_interval` descarga el lote 1m/5m/15m coordinado, comprueba la captura común, calcula los indicadores de cada dataset y guarda una sola vez mediante `save_batch` con `capture_id` único.
- Si falla adquisición, validación o cálculo de cualquiera de los intervalos, no se invoca el guardado del lote. Si falla la persistencia, la transacción de `save_batch` revierte todos los intervalos.
- El dashboard expone `multitimeframe_analysis` con estado, metadatos de captura, los tres resultados, antigüedad y estados individuales. La lectura se realiza dentro de la misma transacción SQLite read-only que cartera, mercado, órdenes y el análisis 1m.
- `snapshot_batch` admite una conexión de lectura ya abierta y no crea ni migra la base. Si el archivo aún no existe, devuelve INCOMPLETE vacío sin crear SQLite.
- Tres filas antiguas guardadas individualmente, aunque estén frescas, no se consideran un lote coordinado: `uncorrelated_intervals` las marca y el conjunto queda INCOMPLETE.
- MainActivity incorpora un apartado visual multitemporal y el botón **Analizar 1m / 5m / 15m coordinados**. Muestra cada intervalo por separado, con estado/frescura, último cierre, RSI, EMA50/EMA200, ADX, estructura y presión. No calcula una puntuación conjunta ni señales.
- Se conserva el análisis 1m anterior y el botón de análisis individual. No se eliminan funciones existentes.

### Corrección encontrada durante validación

- La primera prueba de snapshot sin base SQLite reveló que el lector multitemporal intentaba abrir un archivo inexistente. Se corrigió para devolver un estado inicial INCOMPLETE sin crear la base; la prueba quedó preservada y pasa.
- También se añadió una regresión para impedir que tres filas legacy sin identidad común se etiqueten READY.

### CI final del HEAD validado

- Commit: `ca2c0dabdc378ad17020bb6f05c57bbbdf46cb71`.
- Python checks [run 48994719050 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48994719050), incluidas pruebas PostgreSQL, Docker runtime y backup completo.
- Android prototype checks [run 48994719005 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48994719005), compilación ARM64/ARMv7.

### Límites y siguiente paso

- La integración de código y compilación está validada; no se ha hecho todavía una consulta real desde el teléfono ni una prueba física de la nueva acción. No se instaló APK.
- El panel sigue siendo informativo: no se combinan intervalos en un score, no hay recomendaciones de compra/venta, estrategias activas, reservas, fills, posiciones ni ejecución.
- No se tocó `.test2` ni sus datos. PR #3 permanece abierto/draft, sin fusionar y con su rama base intacta.
- Siguiente paso: auditar la respuesta de extremo a extremo y la presentación de errores/stale/incomplete en Android; después revisar cómo diseñar una clasificación de régimen validable con backtesting cronológico y walk-forward, sin activar señales ni ejecución.


## 92. Auditoría de lote multitemporal y validación CI — 2026-12-12

- El commit de pruebas `120603ea041f0512e26c514e9697b069dc56ca07` ajustó dos regresiones: la escritura individual de igual timestamp no sustituye la fila existente, y una mezcla legacy/coordinada solo se marca INCOMPLETE cuando la fila individual realmente es posterior y rompe la identidad del lote.
- Python checks run [48996482995 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48996482995).
- Android prototype checks run [48996482950 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48996482950), tras reintentar únicamente el job fallido. El primer intento no resolvió Chaquopy 17.2.0 desde los repositorios configurados; el reintento completó la compilación sin cambios de código ni de versión. No se ocultó ni se eliminó la dependencia Python.
- No se ha hecho instalación ni prueba física del APK. No se modifica la rama base ni se fusiona PR #3.

### Próximo paso

Auditar de extremo a extremo el estado del feed y el lote multitemporal ante desconexión, quote stale, respuesta parcial, fallo de captura y reconexión. Verificar que la UI no presente valores anteriores como actuales, que un lote fallido no se muestre READY y que la recuperación requiera una captura nueva completa. Inspeccionar primero los contratos y consumidores existentes; añadir pruebas de regresión antes de cambiar implementación. Seguir sin señales combinadas, estrategias activas ni ejecución.


## 93. Frescura visible en Android y CI — 2026-12-12

### Hallazgo y corrección

- La auditoría confirmó que el backend ya registra fallos de consulta como `ERROR`, conserva la última cotización solo como dato histórico, recalcula su edad al leer y bloquea readiness si feed/cotización no están FRESH. Una captura multitemporal fallida no guarda un lote parcial; el dashboard conserva el último lote con su frescura y estado.
- Se encontró una brecha de presentación: Android todavía imprimía precios anteriores tras un error de feed y mostraba indicadores técnicos aunque su `freshness_status` fuera STALE.
- En `MainActivity.kt`, la cotización solo se presenta como vigente cuando cotización y feed están ambos FRESH. En otro caso se rotula NO VIGENTE, se ocultan los precios y se muestra edad, timestamp y error disponible.
- Los indicadores 1m y los bloques 1m/5m/15m ocultan valores y último cierre cuando su análisis no está FRESH; la UI solicita una captura nueva y fresca. El estado global READY/INCOMPLETE y los estados individuales permanecen visibles.
- No se alteraron adquisición, cálculos, persistencia, migraciones, reglas PAPER ni contratos de ejecución.

### CI

- Commit: `1d4b57a3b9c99710d3ee92a2f1fa4a96ccadad9c`.
- Android prototype checks [run 48998867014 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48998867014), compilación ARM64/ARMv7.
- Python checks [run 48998867061 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48998867061).
- La CI valida compilación y pruebas automatizadas; no sustituye una prueba física ni una desconexión real desde el teléfono. No se instaló APK.

### Próximo paso

Auditar y probar los casos de transición: error persistido → nueva cotización válida, evento duplicado/fuera de orden tras error, cotización que cruza el umbral de 15 s durante la lectura, captura multitemporal fallida y recuperación con lote nuevo. Añadir pruebas deterministas de store/snapshot para asegurar que solo una nueva evidencia aceptada restaura FRESH/READY. Después verificar la semántica visual final sin conectar estrategias ni ejecución.


## 94. Prueba de recuperación feed → dashboard — CI superada — 2026-12-12

- Se amplió `engine/tests/test_android_app.py` para comprobar el recorrido completo: cotización válida, error de red, dashboard en estado `ERROR` con el último precio conservado solo como dato histórico, y recuperación tras una cotización nueva con timestamp posterior.
- La primera ejecución detectó una expectativa incorrecta del test (`BLOCKED`); el contrato existente devuelve `ERROR` cuando la salud persistida del feed está en ERROR. Se corrigió la expectativa del test, sin cambiar lógica productiva.
- Commit validado: `20b9af339156a8df2e3e26e0e9144ad2f1c47d81`.
- Python checks [run 48999607753 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48999607753).
- Android prototype checks [run 48999607740 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48999607740).
- Los tests de store ya cubren que duplicados y eventos fuera de orden no recuperan un feed en ERROR, y que solo una cotización nueva válida restablece FRESH y readiness. Los tests multitemporales ya cubren stale, lote parcial, rollback e identidad mezclada.

### Pendiente real

La lógica de transición del store y el recorrido de fachada/dashboard tienen pruebas automatizadas. Falta prueba física de desconexión/reconexión en el dispositivo y comprobar el render visual de los estados; no se debe confundir CI de compilación con validación real de red/Android. No instalar APK sin autorización expresa. Mantener PAPER y no habilitar señales ni ejecución.


## 95. Auditoría previa a clasificación de régimen — 2026-12-12

- `market_context.py` confirma expresamente que sus salidas son observaciones descriptivas y que no clasifica regímenes. EMA, DI/ADX, ATR%, Bollinger bandwidth, volumen relativo y rango previo siguen siendo componentes independientes.
- No existe todavía un clasificador global de régimen en `trading_engine`; `market_regime` permanece `INDETERMINATE`. No añadir umbrales de ADX/ATR%/Bollinger/volumen por intuición.
- La infraestructura de investigación offline ya incluye backtest causal: señal al cierre de barra y ejecución como pronto en apertura siguiente, rechazo de huecos y modelo explícito de comisión, spread y slippage.
- Existe partición cronológica train/validation/test con purge/embargo y plan walk-forward rolling; el runner ajusta una instancia nueva exclusivamente con train y evalúa validation. El holdout final debe reservarse fuera del plan.
- Las métricas incluyen retorno, drawdown, Sharpe/Sortino con mínimos de muestra, profit factor, win rate y dispersión entre ventanas. El evaluador reconstruye resultados para comprobar integridad.
- `reference_strategies.py` contiene una estrategia media de entrenamiento de referencia, útil como baseline de investigación; no es una estrategia aprobada ni está conectada a Android/PAPER.

### Próximo diseño

Definir un clasificador descriptivo de régimen como experimento offline versionado, con parámetros aprendidos solo en train, validación walk-forward y holdout final intacto. Comparar contra baseline pasivo y no operar; incluir costes y estabilidad por ventana. No exponer etiqueta como recomendación ni conectar el clasificador al evaluador PAPER hasta completar auditoría y evidencia suficiente. No activar ejecución.


## 96. Límite de protección del holdout en walk-forward — 2026-12-12

- Auditoría de `validation.py` y `walk_forward_runner.py`: el split cronológico devuelve train, validation y test separados; el plan walk-forward usa ventanas train/validation y documenta que el holdout debe reservarse fuera del plan.
- El runner crea una estrategia nueva por ventana y llama `fit(window.train)`; luego simula exclusivamente `window.validation`. La interfaz de estrategia no recibe directamente el dataset de validación durante el ajuste.
- Límite identificado: `build_walk_forward_plan(dataset, ...)` acepta cualquier `ValidatedDataset`. No puede demostrar que el caller le pasó exclusivamente el tramo de desarrollo y no el dataset original que también contiene el holdout. La separación es contractual, no estructural.
- No se declara como bug de resultados existentes ni se modifica el runner en esta auditoría. Sin embargo, antes de calibrar un clasificador o seleccionar configuraciones, debe introducirse una frontera de tipos/API que derive el plan desde un objeto de desarrollo explícitamente separado del holdout, y pruebas que demuestren que el test final no puede entrar en el plan ni en el ajuste.
- Mantener sin cambios la infraestructura de backtest actual hasta diseñar compatibilidad y migración de tests. No realizar selección de umbrales, calibración ni afirmaciones de rendimiento hasta cerrar este límite.

### Próximo paso técnico obligatorio

Diseñar un contrato explícito `DevelopmentSet` / `HoldoutSet` o equivalente, creado únicamente por el split cronológico validado. El constructor de walk-forward debe aceptar solo el conjunto de desarrollo; la evaluación final del holdout debe ser una operación separada, de una sola ejecución y sin realimentar la selección. Añadir pruebas de aislamiento, identidad/hash y rechazo de mezcla. Solo después iniciar el prototipo offline de clasificación de régimen.


## 97. Primera implementación del aislamiento DevelopmentSet/HoldoutSet — CI superada — 2026-12-12

### Contrato implementado

- `split_dataset_chronologically` emite ahora dos contratos diferenciados: `DevelopmentSet` y `HoldoutSet`, además de los segmentos descriptivos train/validation.
- Ambos wrappers son inmutables y su constructor exige un token interno del módulo; no se construyen directamente desde un `ValidatedDataset` arbitrario.
- `DevelopmentSet` contiene únicamente el prefijo de desarrollo anterior al inicio del holdout. Conserva hashes SHA-256 del dataset fuente, desarrollo, holdout y split, además de la frontera UTC del holdout.
- `build_walk_forward_plan` acepta exclusivamente `DevelopmentSet`. Rechaza un `ValidatedDataset` completo y rechaza `HoldoutSet`.
- `WalkForwardPlan` incorpora la identidad del split, hash del holdout reservado y timestamp UTC de inicio del holdout. La validación rechaza cualquier plan cuyas barras alcancen o crucen esa frontera.
- Los constructores de walk-forward autenticado verifican el manifiesto firmado sobre el dataset fuente completo, generan el split y construyen ventanas únicamente desde DevelopmentSet. La validación posterior comprueba que el plan coincide con el desarrollo autenticado y con la frontera del holdout.
- Los fixtures de investigación usan 70% de train nominal, 20% de validation nominal y reservan el tramo final restante como holdout; purge/embargo siguen siendo explícitos.

### Pruebas y CI

- Pruebas añadidas para construcción opaca de los tipos, separación temporal y hash compartido, rechazo de dataset arbitrario/holdout en el constructor walk-forward y frontera de holdout en planes autenticados.
- Commit: `707eb7e55dd5d2ae804d952e79fdd6d57415ebca`.
- Python checks [run 49003853362 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49003853362).
- Android prototype checks [run 49003853358 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49003853358), ARM64 y ARMv7.

### Límites pendientes

- Esta etapa impide el uso accidental del dataset completo o del wrapper HoldoutSet al construir planes walk-forward. Python no es una frontera de seguridad contra código deliberadamente malicioso que acceda a atributos internos.
- Todavía no existe un evaluador final separado de holdout con configuración congelada y consumo único persistente. No ejecutar evaluación final ni seleccionar estrategias con el holdout hasta implementar ese flujo y su protección anti-replay.
- No se ha implementado clasificador de regímenes, no se han calibrado umbrales y no se han conectado resultados a Android/PAPER. No hay nuevas operaciones.


## 98. Evaluador final de holdout de un solo uso — implementado y CI superada — 2026-12-12

### Contrato y procedencia

- `AuthenticatedWalkForwardPlan` contiene ahora también `HoldoutSet`, además de `DevelopmentSet`.
- La validación autenticada reconstruye el split desde el dataset fuente firmado y comprueba que desarrollo y holdout coinciden exactamente en contenido, hashes, parámetros de fracción, purge/embargo, frontera UTC e identidad del split. No basta con confiar en los wrappers recibidos.
- Se añadió `engine/trading_engine/holdout_evaluation.py` con `FrozenStrategyConfig`, protocolo de estrategia congelada, `SQLiteHoldoutEvaluationStore`, `HoldoutEvaluationReport` y `evaluate_authenticated_holdout`.
- La configuración fija estrategia, versión, parámetros JSON canónicos, hash del desarrollo, hash del split y hash de la evidencia walk-forward. El evaluador exige que esa evidencia sea la evaluación de desarrollo del mismo plan, con `sample_status == OK` y sin ventanas solapadas.
- La implementación de estrategia debe declarar exactamente el ID, versión, parámetros y hash de configuración fijados, y no puede exponer un método `fit` invocable durante el holdout.
- Antes de ejecutar la primera barra, se vuelve a verificar la firma y la clave confiable, y se consume un recibo SQLite separado del anti-replay de ingestión/walk-forward.

### Consumo único y resultado

- El recibo único se vincula a SHA-256 del holdout, hash del manifiesto firmado, key ID, manifest ID, ingestion ID, hashes de desarrollo/split, configuración, evidencia de selección y política de evaluación.
- SQLite usa `BEGIN IMMEDIATE`, restricciones UNIQUE, `busy_timeout`, `synchronous=FULL` y permisos POSIX 0600 cuando aplica.
- El recibo se confirma antes de procesar datos. Si el proceso falla después de reclamar el holdout, este permanece consumido: no se reintenta con la misma muestra.
- El evaluador usa señales al cierre y ejecución causal en la apertura siguiente. Devuelve únicamente un informe resumen inmutable; no expone barras, fills ni curva de equity.
- El informe registra retorno, drawdown, equity final, posición abierta final, comisiones, cantidad de fills, costes, identidad de fuente/configuración y hash del informe.

### Pruebas y CI

- Pruebas cubren uso único entre instancias/reinicios, fallo después de reclamar, rechazo de estrategia reajustable, identidad/configuración no coincidente, evidencia walk-forward ajena, recibo incompleto y validación de hash.
- Commit validado: `f1630b467a99541ebf382a719a15369571de66fe`.
- Python checks [run 49045669309 — SUCCESS; 1135 pruebas superadas](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49045669309).
- Android prototype checks [run 49045669328 — SUCCESS; ARM64 y ARMv7](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49045669328).

### Límites y siguiente trabajo

- Este evaluador es infraestructura de investigación del motor; no está conectado a Android, al dashboard ni a PAPER y no habilita ejecución.
- No se ha aprobado ni conectado ninguna estrategia. Las pruebas usan una estrategia ficticia sin señales.
- El contrato comprueba la identidad declarada de la implementación, pero Python no es un sandbox contra código deliberadamente malicioso que lea datos externos o mienta sobre sus atributos. La selección/configuración debe auditarse antes de uso real de investigación.
- El recibo resiste reinicios y llamadas repetidas mientras el archivo SQLite permanezca íntegro; no es a prueba de borrado, restauración de copias antiguas ni manipulación por un usuario con acceso al dispositivo. No tratarlo como un registro inviolable.
- Si se modifica la estrategia después de conocer el informe final, ese holdout ya no sirve para una nueva evaluación independiente. Se requiere una muestra final nueva y no observada.

## 99. Auditoría de concurrencia e integridad del registro de holdout — CI superada — 2026-12-13

### Controles implementados

- El registro SQLite ejecuta `PRAGMA integrity_check` al abrir cada conexión y falla de forma cerrada si el resultado no es exactamente `ok`.
- La inspección de recibos comprueba que `report_sha256` y `completed_at` estén ambos presentes o ambos ausentes; cuando hay finalización, valida el formato SHA-256 del informe y exige una fecha ISO-8601 con zona horaria.
- Se añadió una prueba que altera deliberadamente los metadatos de finalización y verifica que `receipt()` rechaza el recibo inconsistente.
- La auditoría de concurrencia incorpora dos procesos independientes que intentan reclamar el mismo holdout: exactamente uno obtiene la reclamación y el otro recibe `HoldoutAlreadyConsumed`.
- También se verifican fallos antes de reclamar, después de reclamar y después de evaluar pero antes de completar el recibo. Los fallos posteriores a la reclamación no permiten reutilizar la misma muestra.
- Se mantiene el diseño de consumo previo a la evaluación, `BEGIN IMMEDIATE`, restricciones UNIQUE, `busy_timeout`, `synchronous=FULL` y permisos POSIX 0600 cuando aplica.

### Validación

- Commits de la ampliación y corrección: `3cc2cf4` y `cd201b9`.
- Python checks [run 49122922833 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49122922833). Incluyó pruebas, migraciones, PostgreSQL, Docker Compose runtime y validación del paquete completo de copias de seguridad.
- Android prototype checks [run 49122922885 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49122922885), compilación ARM64 y ARMv7.

### Límites que permanecen

- `integrity_check` detecta corrupción estructural de SQLite, pero no convierte el archivo en un registro inviolable ni detecta toda manipulación lógica de datos.
- La protección anti-repetición depende de conservar el archivo SQLite íntegro. Borrar el registro, restaurar una copia antigua o manipular el dispositivo puede permitir repetir una muestra; no se afirma resistencia frente a esos escenarios.
- La evaluación final continúa siendo infraestructura offline de investigación. No está conectada a Android/PAPER, no aprueba estrategias y no habilita ejecución.
- No se instaló APK, no se modificó `.test2` y no se fusionó el PR #3.

### Siguiente revisión

Auditar la frontera entre el evaluador de holdout y los artefactos de investigación que lo alimentan: procedencia y ciclo de vida de la evidencia de selección, reproducibilidad del informe, y separación de datos de desarrollo frente a la muestra final. Mantener el clasificador de régimen sin calibrar ni conectar hasta cerrar esa revisión.

## 100. Integridad de evidencia walk-forward y trazabilidad del holdout — CI superada — 2026-12-13

### Controles implementados

- `validate_walk_forward_evaluation(evaluation, plan)` valida la estructura de la evidencia de desarrollo frente al plan autenticado: identidad del plan y dataset, cantidad e identidad de ventanas, métricas, parámetros de cálculo, estado de muestra, política de métricas y consistencia de operaciones.
- El validador reconstruye la identidad canónica de cada ventana y recalcula SHA-256. Si se altera una métrica después de generar la evidencia, la evaluación del holdout se rechaza antes de reclamar/consumir el recibo.
- `holdout_evaluation.py` invoca esta validación antes de evaluar el holdout y convierte los errores de integridad en `HoldoutEvaluationError`.
- El informe `HoldoutEvaluationReport` incorpora `backtest_result_sha256`, derivado de `result.manifest.result_sha256`, y lo incluye en la identidad hasheada del informe.
- Se añadió una prueba que modifica `median_return` después del hash original y comprueba el rechazo, además de verificar que no se crea recibo de holdout. La prueba principal comprueba también que el digest del backtest se expone en el informe.

### Validación CI

- Commit de código: `758785f27549609f18f3726db196303061583b63`.
- Python checks [run 49123526210 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49123526210). Pasaron instalación, migraciones SQLite/PostgreSQL, configuración y build Docker, smoke tests runtime, suite PostgreSQL y validación del paquete completo de copias de seguridad.
- Android prototype checks [run 49123526198 — SUCCESS](https://github.com/marketingfria/Trading-Inteligente/actions/runs/49123526198), compilación ARM64/ARMv7 y publicación del artefacto de depuración.
- Ambos workflows corresponden al mismo SHA `758785f27549609f18f3726db196303061583b63`.

### Límites

- SHA-256 recalculado detecta alteraciones posteriores e inconsistencias en la evidencia recibida; no es una firma criptográfica de la evidencia ni un sandbox contra código que fabrique deliberadamente un objeto completo y un hash coherente.
- El hash del resultado del backtest queda vinculado a la identidad del informe; no convierte el informe en una prueba externa firmada ni certifica que la estrategia sea rentable.
- La evaluación sigue siendo infraestructura offline de investigación. No está conectada a Android/PAPER, no clasifica regímenes, no aprueba estrategias y no habilita señales, órdenes ni ejecución.
- No se instaló APK, no se modificó `.test2`, no se cambió la rama base y no se fusionó PR #3.

### Siguiente revisión

Auditar la procedencia y el ciclo de vida de los artefactos de selección: cómo se crea, persiste, recupera y reproduce la evidencia walk-forward; comprobar que configuración, versión de estrategia, parámetros y resultado de desarrollo quedan vinculados sin permitir que el holdout influya en la selección. Mantener el clasificador de régimen sin calibrar ni conectar hasta cerrar esta auditoría.

## 101. Auditoría de procedencia de selección y reproducibilidad — sin cambios de código — 2026-12-13

### Comprobaciones realizadas

- Se revisaron `authenticated_walk_forward.py`, `walk_forward.py`, `walk_forward_runner.py`, `holdout_evaluation.py`, `results.py` y sus pruebas principales.
- La evidencia walk-forward se vuelve a validar contra el plan autenticado y recalcula su SHA-256. La configuración congelada vincula el hash del dataset de desarrollo, el hash del split y el hash de esa evaluación.
- El evaluador final vuelve a verificar manifiesto, clave confiable, dataset, split, plan y frontera temporal antes de reclamar el holdout. La estrategia debe coincidir con la identidad/parámetros congelados y no exponer `fit`.
- El hash del resultado del backtest se calcula sobre dataset, costes, fills y curva de equity; el informe final incorpora ese digest y genera su propio SHA-256.

### Brecha de trazabilidad identificada — no corregida en esta auditoría

- `WalkForwardBacktestRun` y sus resultados por ventana viven en memoria; no se encontró un almacén persistente de artefactos de selección walk-forward en `engine/trading_engine`.
- `configuration_count` y `maximum_configurations` llegan como parámetros declarados por el caller. El runner ejecuta una fábrica de estrategia por plan; esos campos no demuestran por sí mismos qué conjunto de configuraciones candidatas se evaluó ni que el número declarado corresponda al trabajo realmente ejecutado.
- `FrozenStrategyConfig` conserva la identidad de la configuración final y apunta al hash de la evaluación walk-forward, pero no existe todavía un artefacto verificable que registre candidatos, configuración de cada candidato, resultados por ventana, regla de selección, desempate y vínculo explícito entre la regla aplicada y la configuración elegida.
- El registro SQLite del holdout conserva el hash del informe y la fecha de finalización, no el informe completo ni un procedimiento de reconstrucción/verificación posterior. El informe incluye el digest del backtest, pero eso no sustituye la persistencia del artefacto de desarrollo ni permite reproducir por sí solo el proceso de selección.
- Por tanto, la integridad del hash actual evita alteraciones inconsistentes, pero no acredita todavía una cadena reproducible y completa desde los candidatos y resultados walk-forward hasta la configuración congelada que se evalúa en holdout.

### Decisión técnica

No se modificó código: cerrar esta brecha requiere diseñar un contrato de evidencia de selección y su ciclo de persistencia, no añadir campos aislados ni reinterpretar los contadores actuales como prueba. El diseño deberá incluir identidad/hash de cada candidato, versión y parámetros canónicos, resultados por ventana y sus digests, política de métricas/costes, regla de selección versionada, criterio determinista de desempate y hash de la configuración seleccionada. El evaluador de holdout deberá verificar que la configuración congelada coincide con la seleccionada por ese artefacto antes de reclamar la muestra final. También debe definirse cómo recuperar y verificar los informes/artefactos después de reinicios.

### Límites y siguiente paso

- No se ejecutó selección de estrategias, calibración de umbrales ni evaluación nueva de holdout.
- No se conectó el clasificador a Android/PAPER; `market_regime` permanece `INDETERMINATE`.
- No se modificó Android, no se instaló APK, no se tocó `.test2` y PR #3 permanece sin fusionar ni cambiar de base.
- Siguiente paso: diseñar el contrato inmutable de `SelectionEvidence` y el almacén/recovery de artefactos; revisar su compatibilidad con los informes actuales antes de implementar. Mantener el holdout final fuera de cualquier proceso de selección.
