# Android Release: firma permanente y migración segura

## Objetivo

La variante Release usa el identificador estable:

`com.marketingfria.tradinginteligente.release`

La variante Debug conserva `com.marketingfria.tradinginteligente.test3`. Son aplicaciones separadas: Release se puede instalar al lado de la aplicación diagnóstica existente, sin desinstalarla ni borrar sus datos.

La Release requiere una identidad de firma permanente. **Nunca se debe generar una clave nueva para una actualización**, ni guardar el archivo de clave privada, sus contraseñas o su Base64 en Git.

## Crear la clave una sola vez

En Termux, instala Java y utilidades:

```bash
pkg update
pkg install openjdk-17 coreutils
```

Crea una carpeta privada y genera la clave. Keytool pedirá contraseñas; elige contraseñas fuertes y guárdalas en un gestor seguro:

```bash
mkdir -p ~/ti-release-signing
cd ~/ti-release-signing
keytool -genkeypair -v \
  -keystore trading-inteligente-release.jks \
  -alias trading-inteligente-release \
  -keyalg RSA -keysize 4096 -validity 10000
```

No vuelvas a ejecutar el comando de generación para una actualización. Conserva dos copias de respaldo cifradas del mismo archivo `.jks`, en ubicaciones seguras e independientes. Verifica que puedes leer ambas copias. Perder esta clave impide actualizar las instalaciones Release existentes con la misma identidad.

Obtén la huella SHA-256 del certificado público:

```bash
keytool -list -v \
  -keystore trading-inteligente-release.jks \
  -alias trading-inteligente-release
```

Copia el valor de `SHA256:` sin los dos puntos, en minúsculas o mayúsculas. Son 64 caracteres hexadecimales. La huella no es una clave privada: sirve para detectar si una compilación usa otra identidad.

Codifica el archivo para guardarlo como secreto de GitHub:

```bash
base64 -w 0 trading-inteligente-release.jks
```

Copia la salida directamente a GitHub Secrets. No la pegues en chats, issues ni commits.

## Configurar los cinco secretos en GitHub

En el repositorio, abre **Settings → Secrets and variables → Actions → New repository secret**. Crea exactamente estos cinco secretos:

- `ANDROID_RELEASE_KEYSTORE_BASE64`: salida completa del comando base64.
- `ANDROID_RELEASE_STORE_PASSWORD`: contraseña del almacén.
- `ANDROID_RELEASE_KEY_ALIAS`: `trading-inteligente-release`.
- `ANDROID_RELEASE_KEY_PASSWORD`: contraseña de la clave.
- `ANDROID_RELEASE_CERT_SHA256`: huella SHA-256 de 64 caracteres, sin separadores.

El workflow valida los cinco valores, comprueba que el almacén y alias corresponden a la huella fijada y vuelve a comparar la firma del APK final. Si falta algo o la huella no coincide, falla y no publica el APK. **No cambies la huella para silenciar un error:** primero determina por qué cambió la clave.

## Reglas para futuras versiones

1. Reutiliza exactamente el mismo archivo `.jks`, alias y contraseñas para todas las actualizaciones Release.
2. No generes otra clave porque se cambie de teléfono, computadora, rama Git o versión de Gradle.
3. No reemplaces el almacén de GitHub Secrets sin comprobar que la huella SHA-256 sigue siendo la misma.
4. Antes de publicar, el workflow debe validar la huella del almacén y del APK.
5. Si la clave se pierde o se sospecha que fue expuesta, detén la publicación. No crees silenciosamente otra identidad: una rotación requiere un plan explícito de migración y distribución.
6. La clave de firma Android nunca se usa para cifrar ni descifrar respaldos SQLite.

## Compilar y migrar sin borrar la aplicación anterior

1. Integra y revisa este cambio en la rama de desarrollo y configura los cinco secretos.
2. Crea un tag `android-v0.1.2` desde GitHub Releases apuntando al commit que contiene el workflow. Ese tag activa **Android signed Release**. La ejecución manual desde Actions solo estará disponible cuando el workflow también exista en la rama predeterminada.
3. Descarga el artefacto `trading-inteligente-android-release` y verifica que Android lo instala como aplicación separada.
4. En la aplicación anterior, crea una copia de seguridad local y guárdala fuera de los datos privados de la aplicación.
5. Abre Release y restaura esa copia. Si está cifrada, usa la contraseña de respaldo correspondiente.
6. Comprueba cartera virtual, historial, reglas y datos locales. El motor debe permanecer PAPER · STOPPED.

No desinstales la aplicación anterior hasta confirmar que Release abrió correctamente y que la copia fue restaurada y validada.

## Separación de la contraseña de respaldo

Los archivos `.tibak` cifrados usan una contraseña propia, independiente de la firma Android. Guárdala en un gestor de contraseñas y conserva una copia segura de ella junto con la referencia de qué respaldo protege. La aplicación no puede recuperar una contraseña olvidada y la clave `.jks` no sirve para abrir el respaldo.

Las copias antiguas sin cifrar siguen siendo compatibles con el restaurador, pero no ofrecen confidencialidad. No sobrescribas la única copia válida durante una prueba de restauración.

## Alcance de seguridad

- No se recupera ni se sustituye silenciosamente la antigua clave Debug.
- La firma Release queda bajo control del propietario del repositorio y su huella queda fijada en CI.
- La restauración reemplaza la base de datos de destino; debe hacerse primero en la aplicación Release recién instalada y después de verificar que el archivo de respaldo es válido.
- No se habilitan operaciones reales, claves privadas de exchange ni autoejecución.
