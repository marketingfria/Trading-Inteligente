# Android Release: firma permanente y migración segura

## Objetivo

La variante Release usa el identificador estable:

`com.marketingfria.tradinginteligente.release`

La variante Debug conserva `com.marketingfria.tradinginteligente.test3`. Son aplicaciones separadas: Release se puede instalar al lado de la aplicación diagnóstica existente, sin desinstalarla ni borrar sus datos.

La Release requiere una clave de firma permanente. No se debe generar una clave nueva en cada compilación ni guardar el archivo de clave privada en Git.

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

No compartas el archivo `.jks`, sus contraseñas ni su contenido en chats, issues o commits. Conserva dos copias cifradas en ubicaciones seguras; perder esta clave impedirá actualizar futuras versiones Release.

Codifica el archivo para guardarlo como secreto de GitHub:

```bash
base64 -w 0 trading-inteligente-release.jks
```

Copia la salida directamente a GitHub Secrets. No la pegues aquí.

## Crear los cuatro secretos en GitHub

En el repositorio, abre **Settings → Secrets and variables → Actions → New repository secret**. Crea exactamente estos cuatro secretos:

- `ANDROID_RELEASE_KEYSTORE_BASE64`: salida completa del comando base64.
- `ANDROID_RELEASE_STORE_PASSWORD`: contraseña del almacén.
- `ANDROID_RELEASE_KEY_ALIAS`: `trading-inteligente-release`.
- `ANDROID_RELEASE_KEY_PASSWORD`: contraseña de la clave.

Los secretos solo se usan en el workflow de Release. El workflow falla antes de compilar si falta alguno; nunca publica un APK sin firma.

## Compilar y migrar sin borrar la aplicación anterior

1. Después de revisar e integrar este cambio en la rama base de desarrollo y configurar los cuatro secretos, crea un tag `android-v0.1.2` desde GitHub Releases apuntando al commit que contiene el workflow. Ese tag activa **Android signed Release**. La ejecución manual desde Actions solo estará disponible cuando el workflow también exista en la rama predeterminada.
2. Descarga el artefacto `trading-inteligente-android-release` y verifica que Android lo instala como aplicación separada.
3. En la aplicación anterior, usa **Crear copia de seguridad local** y guarda el archivo `.tibak` en Documentos.
4. Abre Release y usa **Restaurar copia de seguridad** para importar ese archivo.
5. Comprueba cartera virtual, historial, reglas y datos locales. El motor permanece PAPER · STOPPED.

No desinstales la aplicación anterior hasta confirmar que Release abrió correctamente y que la copia fue restaurada y validada.

## Alcance de seguridad

- No se recupera ni se sustituye silenciosamente la antigua clave Debug.
- La nueva firma Release es permanente y queda bajo control del propietario del repositorio.
- La base de datos se migra mediante el backup SQLite verificado existente; la restauración reemplaza la base de destino, por lo que debe hacerse primero en la aplicación Release recién instalada.
- No se habilitan operaciones reales, claves privadas de exchange ni autoejecución.
