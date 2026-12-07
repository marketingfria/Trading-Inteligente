# Diseño de respaldos externos cifrados — Trading Inteligente

## Estado

Diseño técnico y uploader provider-neutral implementados. Existe un adaptador Cloudflare R2 aislado con pruebas simuladas. **No hay proveedor conectado ni transferencia activa.** El sistema continúa en PAPER.

## Objetivo

Mantener una copia recuperable fuera del host que ejecuta Trading Inteligente. El único artefacto que puede salir del host es el paquete `.tar.age` generado por `scripts/backup.sh`.

## Decisiones de seguridad

1. **Cifrar antes de transferir.** Transferir exclusivamente `*.tar.age`; nunca staging, TAR en claro, dumps PostgreSQL, bases SQLite ni identidad privada age.
2. **Separar claves.** El host conserva solo la clave pública `BACKUP_AGE_RECIPIENT`; la identidad privada age queda fuera del servidor y del almacenamiento remoto.
3. **Mínimo privilegio.** Credenciales exclusivas para bucket/prefijo dedicado. Nunca guardar credenciales en Git, imágenes Docker, logs o configuración versionada.
4. **Integridad.** SHA-256 local y verificación descargando el objeto. No asumir que ETag equivale a SHA-256.
5. **Create-only.** No sobrescribir objetos existentes. En R2, `If-None-Match: *` en PutObject ofrece escritura condicional atómica.
6. **Fallos seguros.** Reintentos limitados solo ante fallos transitorios; conflictos permanentes no se sobrescriben.
7. **Retención conservadora.** No borrar objetos automáticamente en esta fase.
8. **Restauración independiente.** La aceptación real requiere descargar, verificar, descifrar en entorno aislado y restaurar PostgreSQL y ambos almacenes SQLite.

## Contrato provider-neutral

`backend/app/services/backup_storage.py` acepta solo archivos regulares no vacíos `.tar.age`, valida clave de objeto, calcula SHA-256, realiza subida create-only, reintenta errores transitorios y descarga el objeto para verificar tamaño y hash. Detecta cambios del archivo local y nunca descifra, modifica ni borra datos.

Los timeouts del adaptador representan límites de conexión y de inactividad de socket configurados en el cliente, no un plazo máximo estricto de reloj para toda la transferencia.

## Adaptador Cloudflare R2

`backend/app/services/backup_storage_r2.py`:
- Usa cliente boto3 S3 inyectado; la factoría configura endpoint HTTPS oficial R2, región `auto`, timeouts de socket y sin reintentos internos del SDK.
- Recibe credenciales como argumentos en tiempo de ejecución; no las lee de archivos ni las almacena.
- Usa `If-None-Match: *` para PUT create-only.
- Rechaza archivos mayores de 5 GiB; multipart no está habilitado porque requiere garantías create-only específicas en CompleteMultipartUpload.
- Clasifica 412 como objeto existente, fallos temporales como reintentables y permisos/configuración como permanentes.
- Descarga en un archivo nuevo, sin sobrescribir destinos existentes.
- No implementa listados, borrados, retención, descifrado ni programación.

Pruebas en `backend/tests/test_backup_storage_r2.py` usan un cliente simulado. CI no se conecta a Cloudflare ni usa credenciales reales.

## Fases

### Fase A — proveedor y cuenta
Seleccionar cuenta, bucket, región y facturación; configurar token de mínimo privilegio fuera del repositorio.

### Fase B — adaptador simulado
Validar atomicidad create-only, colisiones, timeout, clasificación de errores, descargas, SHA-256 y ausencia de secretos. **Esta fase no demuestra conectividad real.**

### Fase C — operación controlada
Subida manual de un archivo cifrado de prueba, descarga y restauración integral en entorno aislado.

### Fase D — automatización
Solo después de restauración satisfactoria: programación, alertas y política de retención revisada. No activar borrado automático sin controles adicionales.

## Criterios para declarar backup externo operativo

- Existe archivo cifrado fuera del host.
- SHA-256 remoto coincide.
- Identidad privada age no está en producción ni en proveedor.
- Restauración integral desde copia remota completada en entorno aislado.
- Frecuencia, retención, RPO/RTO y alertas documentadas.

Hasta entonces, el estado es: **backup local cifrado y restauración validada en CI; adaptador R2 simulado; backup externo no operativo.**
