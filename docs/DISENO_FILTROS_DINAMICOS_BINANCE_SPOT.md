# Diseño — filtros dinámicos de Binance Spot

**Estado:** diseño técnico; no implementado ni habilitado para aprobación.  
**Alcance:** validación previa de órdenes paper LIMIT LONG USDT. No crea fills ni conecta ejecución.

## Objetivo de seguridad

Ampliar la captura y validación de reglas sin aceptar silenciosamente restricciones que el sistema no pueda reproducir. Toda regla debe conservar su procedencia, versión y estado de validación. Si falta un dato dinámico, está vencido, no coincide con el intervalo requerido o no puede calcularse de forma determinista, la evaluación se bloquea.

La documentación oficial de Binance distingue filtros de símbolo, de exchange y de activo. Los filtros porcentuales dependen de un precio de referencia; los límites de posición y número de órdenes dependen además del estado de la cuenta. No deben tratarse como constantes estáticas del símbolo.

## 1. Filtros dependientes del precio de referencia

### PERCENT_PRICE

Persistir como parte de la versión inmutable de la regla:
- `multiplierUp`
- `multiplierDown`
- `avgPriceMins`

Para una orden LIMIT, validar el precio límite contra:
- máximo = precio de referencia válido × `multiplierUp`
- mínimo = precio de referencia válido × `multiplierDown`

### PERCENT_PRICE_BY_SIDE

Persistir:
- `bidMultiplierUp`, `bidMultiplierDown`
- `askMultiplierUp`, `askMultiplierDown`
- `avgPriceMins`

En el alcance actual, LONG Spot equivale a una orden BUY; usar exclusivamente los multiplicadores bid. No reutilizar multiplicadores ask ni aceptar SHORT.

### Fuente del precio de referencia

Binance documenta que estos filtros usan un precio de referencia del símbolo cuando existe; de lo contrario, usan el VWAP de operaciones previas durante `avgPriceMins`. Si el intervalo es cero, el fallback documentado es el último precio.

Diseño de implementación:
1. Crear un proveedor de referencia de precio independiente del `last_price` del ticker.
2. Preferir una fuente pública documentada de Binance para el promedio, verificando que el intervalo comunicado coincide exactamente con `avgPriceMins`.
3. Si el intervalo no coincide, no adaptar un promedio de 5 minutos a otro intervalo. Calcular el VWAP desde operaciones públicas con una ventana temporal exacta y reglas explícitas para el caso sin operaciones recientes, o mantener el filtro bloqueado hasta que esa fuente esté implementada y probada.
4. No usar `lastPrice`, `weightedAvgPrice` de 24 horas, bid, ask ni una vela como sustituto del VWAP requerido.
5. Validar símbolo, precio Decimal finito y positivo, intervalo, timestamp de cierre/última operación, antigüedad máxima y tolerancia de futuro. Rechazar respuestas vacías, desordenadas, contradictorias o fuera de ventana.
6. Guardar en cada evaluación el valor de referencia, fuente, intervalo, timestamp de origen, hora de recepción y edad. No modificar la regla capturada.
7. Definir un TTL conservador y configurable por política; el valor no se debe inventar ni confundir con la frescura del feed de cotizaciones. Si supera el TTL, bloquear.

El endpoint público `GET /api/v3/avgPrice` devuelve `mins`, `price` y `closeTime`; el stream `<symbol>@avgPrice` publica intervalo, precio y hora de última operación. La implementación deberá comprobar que el intervalo entregado coincide con el requerido por la regla antes de usarlo.

## 2. Límites dependientes de cuenta

### MAX_POSITION

Binance define la posición del activo base como la suma de saldo libre, saldo bloqueado y cantidad de órdenes BUY abiertas. Una BUY se rechaza si excede el máximo.

Para simularlo fielmente se necesita un libro de activos por cartera y una consulta transaccional que sume:
- saldo base libre;
- saldo base reservado/bloqueado;
- cantidad restante de todas las órdenes BUY paper abiertas del símbolo.

Comparar la suma más la cantidad nueva contra `maxPosition`. No derivar el saldo base de USDT ni de las posiciones nocionales actuales. Hasta que exista libro de activos y reservas de cantidad, este filtro permanece no soportado y bloquea la aprobación.

### MAX_NUM_ORDERS

El límite cuenta órdenes abiertas del símbolo, tanto normales como algorítmicas. La simulación debe definir con precisión qué estados cuentan como abiertos y contar las órdenes paper pendientes de esa cartera/símbolo dentro de la misma transacción que crea o reserva una nueva intención.

No basta con contar filas sin bloqueo: la comprobación y la reserva de cupo deben ser atómicas para impedir que dos órdenes concurrentes superen el límite. Como el proyecto no consulta una cuenta Binance autenticada, este cálculo solo representa la cuenta virtual interna; no certifica el estado de una cuenta real.

## 3. NOTIONAL y límites adicionales

Extender el modelo para conservar `maxNotional` cuando sea positivo y validar el intervalo de nominal permitido. Conservar también los indicadores de aplicación a órdenes MARKET y los parámetros de promedio cuando existan. En el alcance actual LIMIT, aplicar los límites correspondientes a LIMIT; no reinterpretar indicadores de MARKET como exención para LIMIT.

La captura debe rechazar valores mal formados, negativos, no finitos, duplicados o con precisión no representable. No descartar `maxNotional` porque el validador actual solo tenga mínimo.

Filtros de exchange/activo y cualquier filtro nuevo no implementado deben seguir bloqueando la aprobación. La lista de filtros ignorables solo puede contener filtros cuya irrelevancia para LIMIT LONG paper esté documentada y probada.

## 4. Cambios de persistencia previstos

Una futura migración deberá añadir campos tipados y restricciones para:
- multiplicadores y ventana de promedio de PERCENT_PRICE;
- multiplicadores por lado y ventana de PERCENT_PRICE_BY_SIDE;
- máximo de nominal y banderas/ventana de NOTIONAL;
- máximo de posición;
- máximo de órdenes por símbolo.

Los campos deben formar parte del snapshot inmutable de regla, del hash/procedencia y de la comparación de versión. No actualizar reglas aprobadas in situ: una nueva captura crea una nueva versión DRAFT.

Para datos dinámicos de referencia, crear un registro de snapshot separado o adjuntar un snapshot inmutable a la evaluación. No guardar un precio dinámico dentro de la regla de exchangeInfo.

## 5. Orden de implementación

1. Ampliar parser y modelo para capturar los campos estáticos, sin marcar automáticamente como aprobadas reglas con filtros aún no validados.
2. Implementar proveedor de referencia VWAP con intervalo exacto, frescura, trazabilidad y pruebas con fixtures; rechazar mismatch de intervalo.
3. Implementar validación Decimal de ambos filtros porcentuales para LIMIT BUY.
4. Implementar libro de activos base y reservas de cantidad antes de habilitar MAX_POSITION.
5. Implementar conteo/reserva transaccional de órdenes abiertas antes de habilitar MAX_NUM_ORDERS.
6. Completar NOTIONAL máximo y restricciones de aplicación.
7. Probar migraciones SQLite y PostgreSQL 16, reglas antiguas, filtros ausentes/duplicados/desconocidos, valores extremos, timestamps futuros/obsoletos, idempotencia y carreras concurrentes.
8. Mantener ejecución, matching, fills, P&L y conexión autenticada fuera de esta entrega.

## 6. Criterios de aceptación

- Un filtro desconocido o parcialmente parseado nunca produce `VALIDATED`.
- Un precio de referencia no disponible, obsoleto o con intervalo incorrecto bloquea la evaluación.
- El cálculo usa Decimal y no redondea ni altera el precio o cantidad de la orden.
- Los filtros por cuenta se evalúan con estado de la cartera virtual consistente y bloqueos transaccionales.
- Las evaluaciones registran todos los datos usados para reproducir la decisión.
- Las migraciones y pruebas pasan en SQLite y PostgreSQL 16.
- Ninguna prueba ni endpoint puede crear fills, modificar ledger o habilitar ejecución.

## Fuentes oficiales consultadas

- Binance Spot Filters: https://github.com/binance/binance-spot-api-docs/blob/master/filters.md
- Binance REST API — Current Average Price: https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md#current-average-price
- Binance WebSocket Streams — Average Price: https://github.com/binance/binance-spot-api-docs/blob/master/web-socket-streams.md#average-price
- Binance Market Data Only: https://github.com/binance/binance-spot-api-docs/blob/master/faqs/market_data_only.md

## 7. Primer componente implementado — proveedor de promedio exacto (aislado)

Se añadió `backend/app/services/binance_average_price_service.py` y sus pruebas unitarias en `backend/tests/test_binance_average_price_service.py`.

- Consulta el endpoint público `GET /api/v3/avgPrice` sin autenticación.
- Exige que `mins` sea un entero positivo y coincida exactamente con el `avgPriceMins` requerido.
- Valida `price` como Decimal finito y positivo.
- Valida `closeTime`, con antigüedad máxima inicial de 10 segundos y tolerancia futura de 2 segundos.
- Rechaza ventanas distintas; no sustituye por `lastPrice`, ticker de 24 horas ni datos de otra ventana.
- Devuelve un snapshot inmutable con símbolo, precio, intervalo, timestamp de origen, recepción y edad.

**Límite actual:** este proveedor todavía no está conectado al parser de reglas ni al validador de órdenes. La captura sigue rechazando `PERCENT_PRICE` y `PERCENT_PRICE_BY_SIDE`; no hay cambio de autorización ni de ejecución. Los 10/2 segundos son umbrales iniciales conservadores de esta integración y deberán revisarse con pruebas de disponibilidad y latencia antes de habilitar el filtro.


## 8. Implementación parcial: captura de PERCENT_PRICE (CI #321)

La captura está implementada, pero **la evaluación dinámica continúa deshabilitada**.

- Se persisten `multiplierUp`, `multiplierDown` y `avgPriceMins` en la regla inmutable.
- La captura valida presencia, positividad/finitez de multiplicadores y que `avgPriceMins` sea entero no negativo.
- Las reglas con este filtro quedan siempre `PENDING`; no se permite aprobarlas ni validarlas para órdenes.
- La migración `0015_percent_price_rule_parameters` aplica restricciones equivalentes en SQLite y PostgreSQL y protege la inmutabilidad.
- CI [run #321](https://github.com/marketingfria/Trading-Inteligente/actions/runs/47598294731) terminó **success** para el commit `c4ec645d4021f40e15e5c7ffb980a033cde0be0a`.

### Precisión semántica pendiente antes de implementar el evaluador

La regla de filtros documenta el uso de un precio de referencia del símbolo cuando está disponible; en su ausencia, se usa VWAP de operaciones previas para `avgPriceMins`; con `avgPriceMins=0`, el fallback documentado es el último precio. No debe asumirse que el endpoint `/api/v3/referencePrice` añadido para la regla PRICE_RANGE sea automáticamente la fuente del filtro `PERCENT_PRICE`.

Por tanto:
1. El proveedor existente `/api/v3/avgPrice` solo cubre ventanas positivas coincidentes; no cubre el caso cero.
2. Antes de conectar una fuente de referencia alternativa, verificar su semántica exacta para este filtro en documentación oficial y respuestas reales de mercado.
3. Si no se puede demostrar la fuente correcta, el intervalo, la frescura y el timestamp, la evaluación debe fallar cerrada.
4. La implementación futura debe registrar un snapshot reproducible de precio, fuente, intervalo, timestamp de origen/recepción y versión/hash de regla.

**No habilitar todavía:** aprobación de reglas con `PERCENT_PRICE`, reservas basadas en ellas ni evaluación de órdenes. `PERCENT_PRICE_BY_SIDE` permanece fuera de alcance.


## 9. Aclaración documental sobre el precio de referencia Binance (revisión oficial)

La revisión de la documentación oficial vigente resuelve una parte importante de la ambigüedad:

- En `filters.md`, la expresión **reference price** del filtro `PERCENT_PRICE` enlaza directamente al FAQ oficial de Price Range Execution Rule.
- El REST público `GET /api/v3/referencePrice?symbol=...` devuelve `symbol`, `referencePrice` (puede ser `null`) y `timestamp`; la documentación también contempla el error `-2043` cuando nunca se ha establecido un precio de referencia.
- Por tanto, no se debe descartar ese endpoint como ajeno al filtro: la documentación de filtros lo identifica como la referencia aplicable cuando existe. Lo que sí es distinto es la **Price Range Execution Rule** en sí, que es una restricción de matching y no sustituye a las restricciones de colocación de órdenes.
- El endpoint `GET /api/v3/referencePrice/calculation` describe cómo se obtiene esa referencia: `ARITHMETIC_MEAN` con `bucketCount`/`bucketWidthMs`, o `EXTERNAL` con `externalCalculationId`. El FAQ documenta varios métodos externos; no debe asumirse que la referencia sea siempre VWAP ni que su ventana coincida con `avgPriceMins`.
- La precedencia para reproducir el filtro debe seguir la regla publicada: **si existe referencia no nula, usarla**; si no existe, usar VWAP de operaciones de la ventana `avgPriceMins`; si `avgPriceMins=0`, usar último precio. No confundir este último caso con el promedio de 24 horas.

### Consecuencias para la implementación

1. Añadir proveedor público de referencia que consulte `/api/v3/referencePrice` y, cuando corresponda, `/api/v3/referencePrice/calculation`; validar símbolo, Decimal positivo/finito y timestamp en milisegundos.
2. Tratar `referencePrice=null` y el error documentado `-2043` como ausencia de referencia, no como un precio cero. Otros errores, payloads malformados o discrepancias deben bloquear.
3. Si hay referencia no nula, usarla para `PERCENT_PRICE`, conservando timestamp, tipo de cálculo y datos de origen. La frescura debe derivarse de la antigüedad real del timestamp y de una política explícita; no inferirla del TTL del ticker.
4. Solo si no hay referencia, recurrir al promedio exacto de `avgPriceMins`; para cero, usar un proveedor de último precio de operación con timestamp verificable. El servicio `/api/v3/avgPrice` existente no cubre por sí solo las rutas de referencia no nula ni el caso cero.
5. Si no se puede obtener la ruta que corresponde o probar la semántica/actualidad del dato, mantener `PENDING` y bloquear aprobación.

Fuentes oficiales:
- Binance Spot Filters, sección PERCENT_PRICE: https://github.com/binance/binance-spot-api-docs/blob/master/filters.md
- Binance REST API, Query Reference Price y Query Reference Price Calculation: https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md#query-reference-price
- Binance Price Range Execution Rule FAQ: https://github.com/binance/binance-spot-api-docs/blob/master/faqs/price_range_execution_rules.md


## 10. Proveedor aislado de última operación para avgPriceMins=0

Se añadió:
- `backend/app/services/binance_last_trade_service.py`
- `backend/tests/test_binance_last_trade_service.py`

El adaptador consulta el endpoint público `GET /api/v3/trades?symbol=...&limit=1`, exige exactamente una operación y conserva precio Decimal, ID de operación, timestamp de origen, hora de recepción y edad. Rechaza símbolos mal formados, precios no finitos/no positivos, timestamps inválidos, respuestas mal formadas y datos obsoletos/futuros. No utiliza el ticker `lastPrice`.

**Alcance deliberado:** este proveedor no está integrado todavía con el selector de referencia ni con el validador. Tampoco resuelve el VWAP exacto de ventanas positivas cuando `/api/v3/avgPrice` no coincide con `avgPriceMins`. No cambia el estado `PENDING`, la aprobación ni la ejecución. Los límites iniciales de frescura de 5 s y tolerancia futura de 2 s son barreras conservadoras de esta etapa y deberán validarse antes de habilitar el filtro.


## 11. Proveedor VWAP exacto por ventana (aislado)

Se añadió:
- `backend/app/services/binance_trade_vwap_service.py`
- `backend/tests/test_binance_trade_vwap_service.py`

El proveedor consulta `GET /api/v3/aggTrades` del dominio público `data-api.binance.vision` con `startTime` y `endTime` en milisegundos para delimitar la ventana móvil exacta. Calcula el VWAP con aritmética Decimal (`sum(price × base_qty) / sum(base_qty)`) y conserva ventana, primera/última operación, número de operaciones, volumen base y volumen cotizado.

- Página máxima: 1.000 operaciones agregadas; continúa con `fromId` cuando la página está llena.
- Límite de paginación: configurable y finito; si no puede demostrar que completó la ventana, falla cerrado.
- Rechaza datos mal formados, precios/cantidades no positivos, IDs repetidos/no crecientes, operaciones anteriores a la ventana y ausencia de operaciones.
- El intervalo admitido en este primer adaptador es 1–1.440 minutos; las ventanas superiores se rechazan explícitamente.

**Límite:** no está conectado al selector ni al validador. El resultado no autoriza aprobación ni órdenes. La cobertura de la ventana y el comportamiento real de paginación deben quedar confirmados por CI y pruebas de integración con fixtures representativos antes de conectarlo. No se usa un promedio aproximado, ticker 24 h ni velas como sustituto.

Fuente oficial del endpoint y paginación:
- Binance Spot REST API — Compressed/Aggregate Trades: https://github.com/binance/binance-spot-api-docs/blob/master/rest-api.md#compressedaggregate-trades-list
- Binance Market Data Only: https://github.com/binance/binance-spot-api-docs/blob/master/faqs/market_data_only.md


## Implementación aislada — selector y evaluador PERCENT_PRICE

El selector `PercentPriceReferenceSelector` aplica la precedencia documentada por Binance: referencia primaria no nula; si falta y `avgPriceMins=0`, última operación; si la ventana es positiva, promedio solo con intervalo exacto o VWAP de operaciones agregadas dentro de esa ventana. Si una fuente no puede verificarse, no se sustituye por una aproximación.

El evaluador `PercentPriceEvaluator` calcula con Decimal:

- `lower_bound = reference_price × multiplierDown`
- `upper_bound = reference_price × multiplierUp`
- La comparación es inclusiva: `lower_bound <= order_price <= upper_bound`.

Antes de aceptar exige regla APPROVED/VALIDATED, símbolo coincidente, precio positivo y finito, fuente permitida, intervalo coincidente para fuentes basadas en ventana y timestamp fresco. Cualquier incumplimiento devuelve un bloqueo con razón explícita.

**Estado:** selector y pruebas superaron CI #331 y #332. El evaluador y sus pruebas están en CI #333/#334 (en curso al actualizar este documento); no declararlos validados hasta que el run del último commit termine en success.

**Aislamiento:** selector y evaluador no aprueban reglas, no crean reservas, no alteran órdenes, fills, posiciones ni ledger y no se conectan al motor. PERCENT_PRICE continúa sin autorización de ejecución. PERCENT_PRICE_BY_SIDE sigue fuera de alcance y bloqueado.
