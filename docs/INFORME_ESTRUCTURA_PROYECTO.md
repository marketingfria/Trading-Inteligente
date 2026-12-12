# Informe de estructura — Trading Inteligente

**Fecha de revisión:** 4 de diciembre de 2026  
**Repositorio:** `marketingfria/Trading-Inteligente`  
**Rama principal:** `main`  
**Visibilidad:** público  
**Documento de revisión histórica:** varias secciones reflejan una etapa inicial del repositorio y no deben tomarse como estado actual. Desde entonces se añadieron backend, motor Python, pruebas, runtime compartido y un prototipo Android Kotlin + Chaquopy. Para el estado vigente, consultar `docs/ESTADO_Y_CONTINUIDAD.md` y `docs/AUDITORIA_CONTINUIDAD_2026-12-09.md`.

---

## 1. Resumen ejecutivo

Trading Inteligente se plantea como una aplicación Android conectada a un backend y a un motor de análisis/trading desarrollado en Python y ejecutado en un servidor independiente. La primera versión debe trabajar con datos reales de mercado en modo de solo lectura y realizar operaciones exclusivamente simuladas (paper trading), con saldo virtual.

El proyecto está separado de Dinero Inteligente. La prioridad de diseño es preservar capital, validar datos, explicar las decisiones, aplicar límites de riesgo obligatorios y mantener trazabilidad. El sistema puede y debe decidir no operar.

Este informe distingue entre:

- **Existente:** archivos y carpetas que se comprobaron en GitHub en esta revisión.
- **Propuesto:** estructura técnica recomendada para construir el producto. No implica que el código ya exista.

## 2. Estado real del repositorio

En la rama `main` se verificaron estos elementos:

```text
Trading-Inteligente/
├── README.md
└── docs/
    ├── CARACTERISTICAS_Y_EJEMPLOS.md
    └── INFORME_MAESTRO_TRADING_INTELIGENTE.md
```

### Archivos existentes

| Ruta | Responsabilidad |
|---|---|
| `README.md` | Presentación, decisiones principales, estado, principios y orden de desarrollo. |
| `docs/INFORME_MAESTRO_TRADING_INTELIGENTE.md` | Especificación de producto, arquitectura, datos, inteligencia, estrategias, riesgo, simulación, validación, seguridad, API y fases. |
| `docs/CARACTERISTICAS_Y_EJEMPLOS.md` | Catálogo funcional de pantallas, características, estados y ejemplos de uso. |

**Observación de la revisión original (histórica):** en aquel momento el repositorio todavía era una base documental. Esa observación ya no describe el árbol actual. No utilizar esta sección para inferir el estado presente; comprobar la bitácora de continuidad.scribirse como una aplicación ya implementada.

## 3. Arquitectura lógica del producto

La solución se divide en cuatro bloques principales:

1. **Aplicación Android:** interfaz para visualizar mercados, análisis, bot, cartera virtual, protección, laboratorio, historial y configuración.
2. **Backend/API:** autenticación, autorización, API REST, eventos en tiempo real, validación y auditoría.
3. **Motor Python:** ingesta y validación de datos, indicadores, estrategias, señales, riesgo, simulación, cartera y backtesting.
4. **Persistencia e infraestructura:** PostgreSQL, configuración segura, registros, monitorización y despliegue del servidor.

Flujo principal:

```text
Proveedor de mercado
        |
        v
Adaptador de datos -> Validación y normalización
        |
        v
Indicadores -> Régimen de mercado -> Estrategias
        |                              |
        +------------------------------v
                              Motor de señales
                                     |
                                     v
                              Gestor de riesgo
                                     |
                                     v
                             Simulador de órdenes
                                     |
                                     v
                          Cartera y saldo virtual
                                     |
                       +-------------+-------------+
                       |                           |
                       v                           v
                 PostgreSQL                 API / WebSocket
                                                   |
                                                   v
                                            App Android
```

La aplicación móvil no ejecuta el ciclo de trading. El motor debe continuar en el servidor aunque Android esté cerrado.

## 4. Estructura técnica propuesta

La siguiente estructura es el objetivo de organización para las siguientes etapas. Se recomienda crearla progresivamente, evitando archivos vacíos que aparenten funcionalidades terminadas.

```text
Trading-Inteligente/
│
├── README.md
├── docs/
│   ├── INFORME_MAESTRO_TRADING_INTELIGENTE.md
│   ├── CARACTERISTICAS_Y_EJEMPLOS.md
│   ├── INFORME_ESTRUCTURA_PROYECTO.md
│   ├── ARQUITECTURA_TECNICA.md
│   ├── API.md
│   ├── MODELO_DE_DATOS.md
│   ├── SEGURIDAD_Y_RIESGOS.md
│   └── PLAN_DE_DESARROLLO.md
│
├── android/
│   ├── app/
│   │   └── src/
│   │       ├── main/
│   │       │   ├── java/.../
│   │       │   │   ├── ui/
│   │       │   │   ├── navigation/
│   │       │   │   ├── domain/
│   │       │   │   ├── data/
│   │       │   │   └── core/
│   │       │   └── res/
│   │       ├── test/
│   │       └── androidTest/
│   ├── build.gradle.kts
│   └── settings.gradle.kts
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   ├── core/
│   │   ├── schemas/
│   │   ├── services/
│   │   ├── repositories/
│   │   └── websocket/
│   ├── tests/
│   ├── pyproject.toml
│   └── README.md
│
├── engine/
│   ├── trading_engine/
│   │   ├── market_data/
│   │   ├── data_quality/
│   │   ├── indicators/
│   │   ├── market_regime/
│   │   ├── strategies/
│   │   ├── signal_engine/
│   │   ├── risk_manager/
│   │   ├── execution/
│   │   ├── portfolio/
│   │   ├── backtesting/
│   │   ├── evaluation/
│   │   └── learning/
│   ├── tests/
│   └── pyproject.toml
│
├── shared/
│   ├── contracts/
│   └── schemas/
│
├── infrastructure/
│   ├── docker/
│   ├── deployment/
│   └── monitoring/
│
├── scripts/
├── .github/
│   └── workflows/
├── .gitignore
└── .env.example
```

Esta estructura es orientativa. Los paquetes Android deberán adaptarse al nombre real del paquete y a la configuración Gradle que se elija. Los módulos Python deberán tener dependencias y pruebas propias.

## 5. Responsabilidad de cada módulo

### Android

- `ui/`: pantallas y componentes visuales.
- `navigation/`: navegación entre Inicio, Inteligencia, Mercados, Mi bot, Operaciones, Protección, Laboratorio, Historial y Configuración.
- `domain/`: modelos y casos de uso de la aplicación.
- `data/`: clientes API, repositorios y caché.
- `core/`: temas, utilidades, manejo de errores y componentes comunes.

La interfaz será oscura, minimalista y con acentos vibrantes. Debe mostrar estados confirmados por el servidor, diferenciar valores realizados/no realizados y distinguir datos reales, simulados y estimados.

### Backend

- `api/`: rutas REST y controladores.
- `core/`: configuración, seguridad, autenticación y dependencias.
- `schemas/`: contratos de entrada y salida.
- `services/`: lógica de aplicación y coordinación.
- `repositories/`: acceso a persistencia.
- `websocket/`: eventos y actualizaciones en tiempo real.

### Motor Python

- `market_data/`: conectores de mercado y normalización.
- `data_quality/`: frescura, huecos, duplicados y coherencia.
- `indicators/`: SMA, EMA, RSI, MACD, ATR y otros indicadores validados.
- `market_regime/`: tendencia, rango y volatilidad.
- `strategies/`: estrategias desacopladas, configurables y versionadas.
- `signal_engine/`: evaluación y explicación de señales.
- `risk_manager/`: límites duros y cálculo del tamaño de posición.
- `execution/`: simulador de órdenes y costes.
- `portfolio/`: efectivo, posiciones, exposición y movimientos virtuales.
- `backtesting/`: pruebas históricas reproducibles.
- `evaluation/`: métricas, robustez y comparación.
- `learning/`: experimentación aislada; nunca cambia producción automáticamente.

### Persistencia

PostgreSQL será la fuente de verdad para configuración, señales, órdenes simuladas, ejecuciones, posiciones, movimientos de saldo, resultados y auditoría. Los movimientos deben ser transaccionales e idempotentes.

## 6. Mapa funcional de la aplicación

| Pantalla | Función principal |
|---|---|
| Inicio / Dashboard | Saldo virtual, patrimonio, resultados netos, drawdown, estado del motor y resumen de posiciones. |
| Inteligencia | Régimen del mercado, factores, puntuación interna y explicación de señales. |
| Mercados | Pares, precios, variación, volumen, gráficos y frescura de datos. |
| Mi bot | Iniciar, pausar, reanudar y detener la simulación; mostrar bloqueos y salud del servicio. |
| Operaciones | Posiciones abiertas/cerradas, entradas, salidas, costes y resultados. |
| Protección | Riesgo por operación, pérdida diaria, drawdown, exposición y parada de emergencia. |
| Laboratorio | Backtesting, comparación de estrategias, métricas y exportación. |
| Aprendizaje | Versiones candidatas, validación fuera de muestra y aprobación manual. |
| Historial | Registro auditable de señales, operaciones, errores y cambios. |
| Configuración | Activos, temporalidades, estrategias, saldo virtual, costes, límites y notificaciones. |

## 7. Decisiones de producto y tecnología ya documentadas

- Proyecto independiente de Dinero Inteligente.
- Plataforma inicial: Android.
- Interfaz oscura, minimalista y con acentos vibrantes.
- Motor de análisis y trading en Python, ejecutado en servidor independiente.
- Backend propuesto con FastAPI.
- Aplicación Android propuesta con Kotlin y Jetpack Compose.
- Base de datos propuesta: PostgreSQL.
- Mercado inicial propuesto: criptomonedas.
- Integración inicial propuesta: Binance para datos públicos, comenzando en solo lectura.
- Primer modo operativo obligatorio: saldo virtual y paper trading.
- Operaciones reales fuera del alcance inicial y deshabilitadas por defecto.
- No se permiten retiros ni custodia de fondos.
- Gestión de riesgo centralizada e independiente de las estrategias.
- El bot puede decidir no operar.
- No se declaran estrategias rentables sin evidencia reproducible fuera de muestra.

Las tecnologías y el proveedor son decisiones propuestas en la especificación y deben confirmarse contra la documentación oficial vigente durante la implementación.

## 8. Ejemplo de ciclo de funcionamiento

1. El proveedor publica una vela de mercado.
2. El adaptador recibe y normaliza los datos.
3. El validador comprueba timestamp, duplicados, huecos y coherencia.
4. Los indicadores y el clasificador analizan el mercado.
5. Una estrategia propone una señal explicable o decide no operar.
6. El motor de riesgo comprueba exposición, tamaño, stop, costes y límites.
7. El simulador acepta o rechaza la orden virtual.
8. La cartera registra el movimiento de forma transaccional e idempotente.
9. El backend actualiza la aplicación por API o WebSocket.
10. El historial conserva datos, versiones y motivos para auditar la decisión.

Si los datos están atrasados, son inconsistentes o falta una condición de seguridad, se bloquean nuevas entradas.

## 9. Seguridad y controles obligatorios

- No guardar claves ni secretos en el repositorio.
- Primera etapa sin claves de trading: solo datos públicos.
- No solicitar permisos de retiro.
- Secretos mediante variables de entorno o gestor de secretos.
- HTTPS y WebSocket seguro.
- Autenticación, autorización y validación estricta.
- Límites de frecuencia y protección contra peticiones repetidas.
- Auditoría de cambios y decisiones críticas.
- Parada de emergencia que bloquee nuevas entradas.
- Datos obsoletos o inconsistentes bloquean nuevas operaciones.
- Los resultados deben incluir comisiones y deslizamiento.
- Las pruebas deben evitar look-ahead bias, sobreajuste y leakage.
- Ninguna función se declara terminada sin implementación, integración y pruebas.

## 10. Plan de construcción recomendado

1. **Fundación:** estructura del repositorio, convenciones, configuración y documentación.
2. **Backend mínimo:** FastAPI, endpoint de salud, configuración segura y pruebas.
3. **Android base:** proyecto Kotlin/Compose, navegación y dashboard con datos demostrativos identificados.
4. **Datos de mercado:** proveedor de solo lectura, normalización y validación de calidad.
5. **Análisis:** indicadores, régimen de mercado y señales explicables.
6. **Riesgo y simulación:** límites obligatorios, saldo virtual, posiciones y costes.
7. **Laboratorio:** backtesting reproducible y métricas netas.
8. **Validación prolongada:** paper trading, auditoría, monitorización y recuperación.
9. **Evaluación posterior:** posible cuenta demo solo tras superar criterios de seguridad y validación. La operación real no se activa automáticamente.

## 11. Criterios de aceptación por módulo

Un módulo se considera implementado únicamente cuando:

- Tiene código ejecutable y está integrado con los módulos que lo consumen.
- Cuenta con pruebas automatizadas apropiadas.
- Maneja errores, desconexiones y estados incompletos.
- Respeta los límites de riesgo.
- Registra decisiones y eventos relevantes.
- Diferencia datos reales, simulados y estimados.
- Evita duplicar órdenes y movimientos al reintentar.
- Su comportamiento coincide con la documentación.

## 12. Próximo paso técnico

La primera entrega de código debe ser pequeña y verificable:

- Crear la estructura Android, backend y engine.
- Implementar un health check del backend.
- Añadir pruebas básicas.
- Crear navegación Android y dashboard de demostración.
- Definir contratos iniciales entre Android y backend.
- Mantener deshabilitada toda ejecución con dinero real.

No se debe construir primero un bot que opere. Primero se construyen la base, los datos fiables, la auditoría y los controles de riesgo.

---

**Documento de referencia:** este informe complementa el informe maestro y el catálogo de características. Si cambia la arquitectura, el alcance o una regla de seguridad, deben actualizarse los documentos correspondientes.

---

## Anexo de consolidación — inventario y secuencia oficiales

Este documento es el registro de la estructura real observada en GitHub y debe actualizarse cuando cambie el repositorio.

### Inventario documental verificado

La documentación de referencia en la rama `main` comprende:

```text
Trading-Inteligente/
├── README.md
└── docs/
    ├── CARACTERISTICAS_Y_EJEMPLOS.md
    ├── DECISIONES_TECNICAS.md
    ├── INFORME_ESTRUCTURA_PROYECTO.md
    └── INFORME_MAESTRO_TRADING_INTELIGENTE.md
```

Este inventario representa los archivos documentales verificados durante la consolidación. No representa una estructura de código ya implementada.

### Secuencia única de construcción

1. Fundamentos del repositorio, backend mínimo y Android base.
2. Datos públicos de mercado en solo lectura y validación.
3. Indicadores, régimen y señales explicables.
4. Riesgo, cartera virtual y simulador.
5. Backtesting reproducible.
6. Paper trading prolongado y observabilidad.
7. Evaluación de cuenta demo.
8. Posible fase real, siempre futura, separada y sujeta a aprobación explícita.

### Semántica compartida

Pausar bloquea nuevas entradas y mantiene la supervisión de posiciones abiertas. Detener no significa liquidar automáticamente. La parada de emergencia bloquea nuevas entradas, cancela órdenes simuladas pendientes y requiere una acción explícita para reanudar.

El estado real del repositorio debe volver a verificarse antes de afirmar que existe código funcional. Las carpetas propuestas en este informe son objetivos de construcción, no evidencia de implementación.


---

## 10. Actualización de implementación — 4 de diciembre de 2026

La descripción del estado documental de las secciones anteriores corresponde a la revisión inicial. Después de esa revisión se creó una primera base ejecutable:

- `.gitignore`: exclusiones para Python, Gradle y Android.
- `backend/pyproject.toml`: configuración del paquete backend y dependencias.
- `backend/app/main.py`: API FastAPI con `GET /health` y `GET /api/v1/system/status`.
- `backend/app/schemas/system.py`: contrato tipado del estado del sistema.
- `backend/app/services/system_service.py`: estado inicial seguro.
- `backend/tests/test_system_api.py`: pruebas de los dos endpoints.
- `backend/README.md`: instrucciones de ejecución local.
- `engine/pyproject.toml`: configuración del paquete independiente del motor.
- `engine/trading_engine/runtime.py`: snapshot inicial del motor, detenido y en modo PAPER.
- `engine/tests/test_runtime.py`: prueba del estado inicial del motor.
- `.github/workflows/python-tests.yml`: ejecución automática de pruebas en push y pull request.
- `docs/ESTADO_IMPLEMENTACION.md`: inventario y guía de la entrega inicial.

### Estado corregido

El repositorio ya no es exclusivamente documental: contiene una API mínima y un esqueleto de motor Python. Sin embargo, todavía no contiene una aplicación Android, conexión a Binance, persistencia PostgreSQL, análisis de mercado, gestor de riesgo operativo ni simulador de órdenes.

Las pruebas iniciales se ejecutaron en un entorno aislado con resultado de **3 pruebas correctas**. La ejecución de GitHub Actions deberá confirmarse en la pestaña Actions del repositorio.

La siguiente prioridad es definir el libro contable virtual y los contratos de cuenta, movimientos y riesgo antes de permitir cualquier orden simulada.


---

## Actualización de implementación — 4 de diciembre de 2026

El inventario anterior describía la estructura inicial y quedó parcialmente desactualizado al comenzar la implementación. En la rama `main` ahora existen, además de la documentación:

- `backend/app/main.py`: API FastAPI.
- `backend/app/db/`: base declarativa, modelos SQLAlchemy y sesiones.
- `backend/app/services/`: servicios de cartera y riesgo.
- `backend/app/schemas/`: contratos de API.
- `backend/alembic/`: configuración y migración inicial del libro contable.
- `backend/tests/`: pruebas del backend.
- `engine/trading_engine/`: esqueleto inicial del motor Python.
- `.github/workflows/python-tests.yml`: comprobaciones automatizadas y validación de migraciones.

La cartera virtual ya no depende de una lista en memoria: usa SQLAlchemy y guarda la cartera junto con el depósito inicial en una transacción. PostgreSQL es el destino configurable mediante `DATABASE_URL`; SQLite local es el valor predeterminado para desarrollo y pruebas. La conexión y las migraciones contra un servidor PostgreSQL real todavía deben validarse.

No existen todavía aplicación Android funcional, integración de datos de mercado, estrategias activas, órdenes simuladas ni trading real. El cálculo de riesgo sigue siendo informativo y no autoriza ejecución.

Para conocer el estado comprobado más reciente, prevalece `docs/ESTADO_IMPLEMENTACION.md`.


---

## Actualización del inventario real — 5 de diciembre de 2026

La descripción histórica de las secciones iniciales corresponde a la revisión documental original. La rama `main` contiene actualmente código ejecutable y las siguientes áreas verificadas:

```text
backend/
├── app/
│   ├── db/
│   │   ├── base.py
│   │   ├── models.py
│   │   └── session.py
│   ├── schemas/
│   ├── services/
│   └── main.py
├── alembic/
│   └── versions/
│       ├── 0001_create_portfolio_ledger.py
│       ├── 0002_risk_assessments.py
│       └── 0003_paper_positions.py
├── tests/
├── pyproject.toml
└── README.md

engine/
├── trading_engine/
└── tests/

.github/
└── workflows/
    └── python-tests.yml
```

### Persistencia y riesgo implementados

- Cartera virtual y libro contable con SQLAlchemy/Alembic.
- Depósitos, retiros, idempotencia y conciliación.
- Auditoría de evaluaciones de riesgo en `risk_assessments`.
- Tabla `paper_positions` para posiciones con estado `OPEN` o `CLOSED`, restricciones de integridad e índices.
- El endpoint de riesgo ya no toma equity ni exposición desde el cliente: obtiene saldo del libro y suma nocionales de posiciones abiertas.
- La evaluación sigue siendo informativa y devuelve `approved_for_simulation=false`.

### Límites actuales

La tabla `paper_positions` todavía no tiene un servicio operativo que cree o cierre posiciones; los tests insertan registros directamente para validar el cálculo de exposición. El saldo contable se usa como proxy de equity y no incorpora valoración mark-to-market ni P&L no realizado. No existen aún órdenes simuladas, integración de mercado ni aplicación Android.

GitHub Actions ejecuta migraciones SQLite y PostgreSQL 16, además de pruebas automatizadas sobre PostgreSQL. El estado de la última ejecución debe confirmarse en Actions; una ejecución fallida intermedia no debe confundirse con la última versión corregida.


---

## Actualización del inventario real — guard transaccional interno de posiciones

La rama `main` incorpora además:

```text
backend/
├── app/
│   ├── db/
│   │   └── models.py                 # posiciones y auditoría de aperturas/cierres
│   ├── schemas/
│   │   └── positions.py              # contratos internos
│   └── services/
│       └── paper_position_service.py # guard transaccional interno
├── alembic/
│   └── versions/
│       └── 0004_position_execution_guard.py
└── tests/
    └── test_risk_api.py              # riesgo, apertura/cierre e idempotencia
```

El servicio interno abre/cierra registros `paper_positions`, serializa escritores mediante bloqueo de la fila singleton de cartera, deriva saldo/exposición desde DB, revalida el tamaño con el gestor de riesgo y persiste auditoría en la misma transacción. No existe endpoint HTTP de apertura/cierre, no hay órdenes paper y el motor no lo invoca todavía.

El cierre solo cambia el estado de la posición y retira su nocional del agregado `OPEN`; no calcula precio de salida, P&L ni movimiento de efectivo. Los futuros escritores deben usar el mismo guard; escribir directamente en la tabla eludiría la protección.

**Estado de verificación:** no declarar esta entrega superada hasta que GitHub Actions confirme migración SQLite, migración PostgreSQL y suite de pruebas PostgreSQL para el SHA final. El estado definitivo se registra en `docs/ESTADO_IMPLEMENTACION.md`.


La migración `0004_position_execution_guard` y la suite de pruebas del servicio interno quedaron verificadas en GitHub Actions run #118 contra SQLite y PostgreSQL 16. Para el detalle del SHA, alcance y límites de la validación, consultar `docs/ESTADO_IMPLEMENTACION.md`.


---

## Actualización del inventario — intenciones de órdenes paper (entrega 11)

Nuevos archivos:
```text
backend/
├── app/
│   ├── schemas/orders.py
│   └── services/paper_order_service.py
├── alembic/versions/
│   └── 0005_paper_order_intents.py
└── tests/
    └── test_risk_api.py  # pruebas del ciclo de vida de intenciones
```

Nuevos modelos: `PaperOrderModel` y `PaperOrderEventModel`. El servicio registra intenciones MARKET/LIMIT con estado `AWAITING_PRICE`, y permite cancelación local `CANCELLED`. Registra idempotencia y eventos.

No es una ejecución: no evalúa riesgo, no reserva exposición, no crea posiciones, no hace matching, no simula fills y no tiene endpoints públicos. La autorización de riesgo sigue sin evaluarse hasta disponer de una cotización verificable y una ruta de ejecución que invoque el guard transaccional.
