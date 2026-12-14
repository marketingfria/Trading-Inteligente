# Especificación de validación decimal para persistencia PAPER local — Android

**Estado:** especificación técnica propuesta; pendiente de validación en Android real.  
**Rama prevista:** `feature/platform-neutral-domain-contracts`.  
**Alcance:** representación, validación y pruebas de importes/cantidades para SQLite local + Python/Chaquopy.  
**No autoriza:** esquema físico, runtime PAPER, política de riesgo, fills ni órdenes reales.

## 1. Decisión provisional y evidencia

Se recomienda almacenar decimales como **TEXT canónico** y realizar toda aritmética en Python con `Decimal`. No usar SQLite `REAL`, Python `float` ni conversiones intermedias a binario.

La prueba exploratoria con SQLite estándar de escritorio conservó exactamente como texto estos valores: `0.00000001`, `1234567890123456.12345678`, `9999999999999999.99999999` y `-0.00000001`. El round-trip con `Decimal` fue exacto. En cambio, al escalar por `10^8`, los dos valores grandes excedieron el máximo de un entero con signo de 64 bits (`2^63-1`). Esto descarta asumir que un entero SQLite de 64 bits escalado a ocho decimales cubre todo el rango equivalente a `Numeric(24,8)`.

**Límite de la evidencia:** esa prueba no utilizó SQLite del dispositivo Android ni el runtime integrado de Chaquopy. Por tanto, TEXT canónico es la recomendación de diseño, no una validación de compatibilidad Android ya superada.

## 2. Contrato de entrada

- Aceptar valores decimales de entrada como cadenas; convertirlos directamente a `Decimal`.
- Rechazar `float`, `bool`, valores nulos donde el campo sea obligatorio, cadenas vacías, espacios externos/internos, separadores de miles, coma decimal y formatos dependientes de locale.
- Rechazar `NaN`, `sNaN`, `Infinity` y `-Infinity`; exigir `Decimal.is_finite()`.
- No aceptar silenciosamente notación exponencial en el formato persistido ni en las interfaces que declaren formato decimal canónico.
- No aplicar `strip()` para “reparar” datos: una entrada con espacios debe fallar y quedar visible para el llamador.
- No convertir desde JSON numérico binario. Los decimales en JSON de auditoría/API se representan como cadenas.

## 3. Forma canónica persistida

La representación persistida usa:
- dígitos ASCII;
- punto `.` como separador decimal;
- signo `-` solo para valores negativos;
- ninguna marca `+`, espacios, separadores de miles ni exponente;
- ninguna forma de cero negativo: `-0`, `-0.0` y equivalentes se canonicalizan a `0`;
- sin ceros fraccionarios finales cuando la escala no sea contractual;
- sin punto decimal final.

Ejemplos de forma canónica: `0`, `12`, `12.34`, `-0.00000001`.

La canonicalización no puede borrar escala que tenga significado contractual. Cada campo debe declarar si su escala es libre o fija/derivada de una regla versionada. Para valores de mercado, la escala admisible y el incremento se validan contra el snapshot exacto de filtros del mercado (por ejemplo, tick size y step size); no se presupone que todos los activos tengan ocho decimales.

La cadena almacenada debe ser el resultado de una única función de canonicalización compartida y probada. No debe haber implementaciones distintas en Kotlin y Python.

## 4. Precisión, escala y límites

- Para equivalencia con los campos backend `Numeric(24,8)`, la referencia de validación es un máximo de 24 dígitos significativos en la representación decimal contractual: hasta 16 dígitos enteros y 8 fraccionarios. No extender ni redondear ese límite silenciosamente.
- El límite anterior es una referencia de compatibilidad con esos campos backend, no una regla universal para cada activo ni para todos los campos futuros.
- Separar validación de precisión total, escala fraccionaria permitida y múltiplo de tick/step. Son tres restricciones distintas.
- Rechazar exceso de precisión o escala. La cuantización solo puede ocurrir en una operación explícita, con regla de mercado versionada y modo de redondeo explícito; nunca como efecto secundario de guardar.
- No asumir que `Decimal.normalize()` por sí solo define la escala contractual: puede eliminar ceros que una representación de cantidad/precio deba conservar para auditar el filtro aplicado.

## 5. Aritmética y consultas

- Usar `Decimal` de extremo a extremo en el dominio Python; no pasar por `float`, `double` ni `REAL`.
- Definir explícitamente el contexto decimal de cada operación financiera: precisión, traps y modo de redondeo. No depender implícitamente del contexto global por defecto.
- Comprobar resultados intermedios y finales por finitud, rango y escala antes de persistir.
- No ordenar ni filtrar importes numéricos como TEXT en SQL: el orden lexicográfico no equivale al orden decimal. Las comparaciones deben realizarse con `Decimal` en memoria sobre conjuntos acotados, o mediante una futura representación auxiliar de orden que se diseñe y pruebe sin pérdida.
- Los índices TEXT pueden servir para igualdad de cadenas canónicas, no para comparaciones numéricas de rango.

## 6. Persistencia SQLite

- Declarar las columnas decimales como `TEXT`; usar collation binaria para la identidad de la forma canónica.
- Añadir checks estructurales simples cuando sean portables (por ejemplo, tipo TEXT y longitud máxima), pero no confiar en SQLite para validar por sí solo toda la gramática decimal.
- La validación completa ocurre antes de escribir en la capa Python propietaria del dominio.
- Al leer, volver a validar la forma canónica antes de construir `Decimal`. Un valor corrupto o no canónico bloquea la operación económica y genera diagnóstico; no se autocorrige.
- Mantener foreign keys activadas por conexión y la política append-only descrita en el diseño de persistencia.
- La escritura de un asiento y sus efectos asociados sigue siendo una transacción única; esta especificación no altera esas reglas.

## 7. Pruebas obligatorias

### Canonicalización y parser
- enteros, fracciones, negativos y ceros;
- cero negativo y ceros fraccionarios finales;
- espacios, cadena vacía, signo `+`, coma decimal y separadores locales;
- notación exponencial, `NaN`, infinitos y caracteres Unicode parecidos a dígitos/punto;
- entradas `float` y `bool` rechazadas.

### Precisión y mercado
- límites inferior/superior y desbordamiento de la referencia `Numeric(24,8)`;
- más de ocho decimales cuando el campo de compatibilidad lo exige;
- activos/reglas con distintas escalas;
- valores exactamente en tick/step, por debajo, por encima y múltiplos no válidos;
- cuantización solo con modo de redondeo explícito;
- operaciones con resultados intermedios fuera de rango.

### Persistencia y recuperación
- round-trip exacto texto → SQLite → texto → `Decimal`;
- rechazo de valores TEXT manipulados/no canónicos;
- JSON de auditoría con decimales como cadenas;
- comparación y orden numérico mediante `Decimal`, demostrando que no se usa orden lexicográfico;
- rollback ante fallo inducido;
- pruebas de propiedades/generativas con valores aleatorios dentro y fuera de límites.

### Entorno Android real
La prueba de compatibilidad integrada en `android/app/src/main/python/android_smoke.py` ahora incluye el almacén local `SQLitePaperStore`: crea/reabre una cartera, registra un movimiento de `0.00000001` USDT con clave idempotente, verifica el saldo `Decimal` exacto, comprueba que las columnas monetarias se almacenan como `TEXT` y rechaza entradas con exponente, espacios, signo `+` o coma decimal. La prueba host también ejecuta este bloque para comprobar su lógica.

Esto solo prepara una comprobación reproducible; **no equivale a haber ejecutado el APK en un teléfono**. Antes de aprobar la decisión, ejecutar el probe en el dispositivo objetivo con Python 3.11 integrado mediante Chaquopy y su SQLite real. Verificar inserción, lectura, transacción, rollback, cierre/reapertura de proceso, migración y recuperación en el teléfono. Registrar versiones exactas de Android, SQLite, Chaquopy y Python, además de resultados reproducibles.

## 8. Criterio de aceptación

La recomendación TEXT + `Decimal` solo queda validada para implementación cuando:
1. todas las pruebas de parser, precisión, escala y persistencia pasan;
2. el round-trip es exacto en el dispositivo Android objetivo;
3. no hay conversiones a punto flotante ni comparaciones numéricas lexicográficas;
4. la política de escala/tick/step se vincula a snapshots versionados;
5. los fallos de lectura o validación bloquean operaciones económicas sin reparación silenciosa.

Hasta entonces no crear el esquema físico ni conectar esta persistencia a un ciclo PAPER. Se mantiene el límite de simulación, `risk_policy=NOT_APPROVED`, sin fills aplicados y sin ejecución real.
