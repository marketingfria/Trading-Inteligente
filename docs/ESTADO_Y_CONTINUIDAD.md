# Trading Inteligente — Estado y continuidad

> Documento operativo para retomar el proyecto desde cualquier chat. Es la referencia de continuidad; no sustituye los archivos fuente, los tests ni los resultados de CI.
>
> **Regla de mantenimiento:** actualizar este documento al terminar cada bloque de trabajo que cambie el estado real del proyecto. Registrar solo cambios comprobados. Si no hubo cambios necesarios, anotarlo sin modificar código.

**Última actualización:** 2026-12-09  
**Rama de trabajo documentada:** `feature/platform-neutral-domain-contracts`  
**Último commit de código validado:** `2cbc2ccef43048b14e879dd09fcbe5ddee552f19`  
**Rama actual tras actualización documental:** `9d97252ecb760df17c016269da6810c6f0e42998` (la bitácora puede recibir nuevos commits documentales).  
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
- **Limitación importante:** la compilación CI no demuestra por sí sola que el APK instale o que el runtime Python pase en un dispositivo real. La prueba de instalación y ejecución de esta nueva build todavía debe hacerse en el teléfono.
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

**Pendiente de este artefacto:** descargarlo, extraer el APK y verificar el archivo, su tamaño, SHA-256 y configuración antes de entregarlo al usuario. El tamaño indicado arriba corresponde al ZIP del artefacto, no al APK extraído.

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

- Módulo: `engine/trading_engine/domain_contracts.py`.
- Contratos inmutables basados en biblioteca estándar: `CreatePaperOrder`, `RiskCheck`, `CreateVirtualPortfolio`.
- Adaptadores backend en `backend/app/adapters/domain_contracts.py` convierten solicitudes Pydantic ya validadas a contratos portables.
- Tests comparan validaciones y compatibilidad con los esquemas Pydantic actuales.
- El probe Android importa y comprueba contratos portables sin requerir Pydantic v2 / `pydantic-core`.
- Estos contratos **todavía no están conectados a los servicios transaccionales**. No significan que Android ejecute órdenes PAPER.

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

## 5. Pruebas del teléfono ya confirmadas anteriormente

El usuario confirmó como superadas en la app anterior:

- Python 3.11.17.
- Ed25519: PASS.
- Claves SQLite: PASS.
- Anti-repetición: PASS.
- Persistencia tras reinicio: PASS.
- Registros existentes permanecieron intactos.

No repetir estas pruebas sin una razón técnica concreta. La comprobación pendiente de la nueva APK es específicamente la integración añadida: contratos de dominio y SQLAlchemy/SQLite ORM.

## 6. Problemas y decisiones relevantes

1. Una build anterior redujo su tamaño porque se había perdido SQLAlchemy de los requisitos Android. Se restauró `SQLAlchemy==2.0.59`; por eso el APK volvió a crecer aproximadamente 4.8 MB frente a aquella build reducida.
2. Las builds antiguas `.test2` usaron claves de firma debug efímeras distintas. Aunque se añadió caché de keystore para builds futuras, no se puede asumir compatibilidad de firma con la instalación `.test2` existente.
3. Para evitar pedir que se desinstale la app anterior y arriesgar sus datos, se cambió a un identificador paralelo `.test3`.
4. No entregar una APK hasta descargar y verificar el artefacto exacto de la compilación correspondiente.

## 7. Próximo paso exacto

1. El APK del run Android [48217747905](https://github.com/marketingfria/Trading-Inteligente/actions/runs/48217747905) ya está descargado y verificado: artefacto `16242794523`.
2. Entregar/instalar esta build `.test3` en paralelo con `.test2`, sin desinstalar la anterior ni borrar sus datos. El APK extraído tiene SHA-256 `7a5647e1c035ddc0d71b3ff250cc1fd6f357ce250be779f7f33e16222a996ca8`.
3. Si la verificación es correcta, entregar el APK al usuario con instrucciones breves. No pedir desinstalar `.test2`.
4. El usuario instala `.test3` en paralelo y ejecuta una sola vez la comprobación específica del nuevo probe. Revisar el resultado literal antes de continuar.
5. Si algo falla, diagnosticar ese fallo y corregir únicamente lo necesario. Si todo pasa, continuar con la integración real del runtime compartido en Android, no añadir funciones cosméticas.

## 8. Auditoría de continuidad

Se revisaron los árboles de las ramas históricas: no se detectaron rutas de archivos exclusivas de otras ramas ausentes en la rama actual. Sí se identificaron y corrigieron regresiones del probe Android (ejecución en hilo principal, resultado SQLAlchemy no mostrado y anti-replay no probado contra un recibo de proceso anterior), además de documentación obsoleta. El detalle está en `docs/AUDITORIA_CONTINUIDAD_2026-12-09.md`. Las correcciones requieren CI y validación física en Android.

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

**Estado resumido:** CI Android y Python del commit de código `2cbc2c...` están en verde. APK `.test3` compilado e inspeccionado, pero todavía no validado en el teléfono. La app `.test2` y sus datos deben conservarse. Android todavía no tiene un ciclo PAPER integrado y operativo.
