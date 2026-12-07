# Diseño de respaldos externos cifrados — Trading Inteligente

## Estado

Diseño técnico documentado; **sin proveedor conectado y sin transferencia activa**. El sistema continúa en PAPER. Este documento no configura almacenamiento, credenciales, programación ni borrado remoto.

## Objetivo

Mantener una copia recuperable fuera del host que ejecuta Trading Inteligente, incluso si se pierde el servidor o sus volúmenes. El único artefacto que puede salir del host es el paquete `.tar.age` generado por `scripts/backup.sh`.

## Decisiones de seguridad

1. **Cifrar antes de transferir.** La transferencia recibe exclusivamente `*.tar.age`. Nunca subir el staging, el TAR en claro, dumps PostgreSQL, bases SQLite ni la identidad privada age.
2. **Separación de claves.** El host de backup conserva solo `BACKUP_AGE_RECIPIENT` (clave pública). La identidad privada age queda fuera del servidor y del almacenamiento remoto, en un medio independiente de recuperación.
3. **Credenciales de mínimo privilegio.** El futuro destino tendrá una identidad exclusiva para esta aplicación, limitada a un prefijo/contenedor dedicado y a las operaciones necesarias. No usar credenciales administrativas generales ni guardarlas en Git, imágenes Docker, logs o archivos de configuración versionados.
4. **Integridad verificable.** Calcular SHA-256 local del archivo cifrado. Tras subir, verificar tamaño y checksum remoto cuando el proveedor lo soporte de forma fiable; en caso contrario descargar el objeto a un archivo temporal y recalcular SHA-256. No asumir que un ETag equivale a SHA-256: en S3 multipart y algunos proveedores no lo es.
5. **Publicación atómica.** Subir primero a una clave temporal única. Verificar tamaño y hash; solo entonces publicar/renombrar a la clave final o marcarla como válida según las capacidades del proveedor. Nunca reemplazar una copia válida con una transferencia incompleta.
6. **Fallos seguros.** Timeouts, reintentos limitados con backoff, identificador único por backup, no sobrescribir objetos existentes y salida no-cero ante cualquier verificación fallida. Los logs pueden incluir ID, tamaño, duración y resultado; nunca tokens, claves, cabeceras de autorización ni identidad age.
7. **Retención conservadora.** La primera versión solo lista y reporta antigüedad/cantidad. No elimina objetos automáticamente. Activar retención requiere política explícita, protección contra borrado accidental y pruebas de recuperación. Preferir versionado/lifecycle del proveedor si está disponible.
8. **Restauración independiente.** La aceptación real exige descargar un paquete remoto, comprobar SHA-256, descifrar con identidad privada en un entorno aislado y restaurar PostgreSQL y ambos almacenes SQLite. La prueba no debe tocar datos de producción.

## Arquitectura propuesta

```text
Host Trading Inteligente
  scripts/backup.sh
       |
       | crea y cifra localmente
       v
  backup-*.tar.age
       |
       | uploader separado; solo archivo cifrado
       v
  almacenamiento externo (prefijo dedicado)
       |
       | descarga + SHA-256 + descifrado
       v
  entorno temporal de recuperación
       |
       +--> PostgreSQL restaurado
       +--> trusted-source-keys.sqlite3 restaurado
       +--> authenticated-replay.sqlite3 restaurado
```

El generador de backups y el uploader deben permanecer desacoplados: un fallo de red no debe corromper ni borrar el respaldo local. El uploader no necesita acceso a Docker, a la base de datos ni a claves privadas de Binance.

## Contrato del futuro uploader

- Entrada: ruta explícita a un único archivo regular `*.tar.age`.
- Precondiciones: archivo no vacío, extensión esperada, permisos restrictivos, SHA-256 local calculado.
- Configuración: endpoint/proveedor, bucket o contenedor, prefijo y credenciales inyectadas desde el entorno seguro del host.
- Operaciones: validar configuración; comprobar que el destino no existe; cargar con timeout/reintentos; verificar objeto remoto; registrar resultado sin secretos.
- Salida: código cero solo cuando el objeto remoto está confirmado y su integridad está verificada.
- No debe: descifrar, modificar el bundle, aceptar rutas arbitrarias de archivos sin validación, borrar backups locales, borrar objetos remotos ni operar sobre bases de datos.

## Estado de implementación del contrato (fase B inicial)

Se añadió `backend/app/services/backup_storage.py` con un contrato neutral respecto al proveedor y sin SDK concreto. Su función `upload_encrypted_backup()`:

- Acepta únicamente archivos regulares no vacíos con extensión `.tar.age`; rechaza enlaces simbólicos y claves de objeto con rutas no permitidas.
- Calcula SHA-256 local, solicita al adaptador una subida create-only (sin sobrescritura) y exige timeout en las operaciones del adaptador.
- Reintenta únicamente fallos que el adaptador clasifique explícitamente como transitorios, con un máximo acotado de intentos.
- Descarga el objeto tras subirlo y compara tamaño y SHA-256; no interpreta ETag como SHA-256.
- Detecta si el archivo local cambió durante la transferencia.
- Nunca descifra, modifica ni elimina el archivo local o un objeto remoto.

Se añadieron pruebas unitarias con almacenamiento simulado para éxito, reintentos, límite de intentos, objeto existente, checksum incorrecto, nombres/extensiones no admitidos, archivo vacío y enlaces simbólicos. La ejecución CI del commit que incorpora estas pruebas debe terminar correctamente antes de considerar validada esta fase.

**Límite deliberado:** todavía no existe adaptador de proveedor, cliente de red, CLI ejecutable, credenciales ni transferencia real. El contrato no se conecta al script de backup ni cambia el funcionamiento de producción. La selección del proveedor y la revisión de sus garantías create-only siguen pendientes.

## Fases de implementación y aceptación

### Fase A — proveedor y límites de cuenta
- Elegir un proveedor compatible con almacenamiento de objetos y confirmar cuota, límites, costes, región, política de disponibilidad y condiciones del plan gratuito.
- Crear un contenedor/prefijo exclusivo y credenciales de mínimo privilegio.
- No compartir credenciales por el chat. Configurarlas directamente en el host/secret manager.

### Fase B — uploader sin borrado
- Implementar adaptador aislado del script de backup.
- Pruebas unitarias con proveedor simulado: éxito, timeout, reintento, objeto existente, checksum incorrecto, respuesta incompleta y credenciales ausentes.
- CI valida el contrato con mocks; CI no recibe credenciales reales ni sube datos de usuario.
- Subir solo `.tar.age`; verificar tamaño y SHA-256 mediante lectura posterior si no hay checksum SHA-256 fiable del proveedor.

### Fase C — operación controlada
- Ejecución manual inicial en host real.
- Confirmar que el objeto remoto puede descargarse y descifrarse en un entorno independiente.
- Documentar RPO/RTO objetivo, frecuencia, retención y responsable de custodiar la identidad privada.

### Fase D — automatización y retención
- Solo después de superar la restauración independiente: programar el proceso, alertas ante fallo y política de retención.
- No activar borrado automático hasta comprobar versionado, protección contra eliminación y recuperación de versiones anteriores.

## Criterios para declarar respaldo externo operativo

- Existe un archivo cifrado fuera del host.
- SHA-256 remoto coincide con el archivo local.
- La identidad privada no está en el host de producción ni en el proveedor.
- Se completó una restauración integral desde la copia remota en un entorno aislado.
- Se han documentado frecuencia, retención, RPO/RTO y alertas.

Hasta entonces, el estado correcto es: **backup local cifrado y restauración de componentes validada en CI; backup externo y recuperación desde proveedor todavía no configurados**.

## Próxima acción

Antes de implementar un adaptador concreto se debe seleccionar el proveedor de almacenamiento. Recomendación técnica: un servicio de almacenamiento de objetos compatible con S3, con credenciales limitadas a un prefijo y sin permisos de borrado para la identidad de subida. La elección final debe considerar el coste real y las cuotas vigentes; no se presupone que ningún plan gratuito sea suficiente.
