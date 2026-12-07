# Respaldo y recuperación — Trading Inteligente

## Generar un paquete de respaldo

Ejecutar desde la raíz del repositorio, con Docker Compose levantado y los servicios `db` y `api` saludables:

```bash
BACKUP_AGE_RECIPIENT="age1..." BACKUP_DIR=/ruta/segura/trading-backups bash scripts/backup.sh
```

El script publica un único archivo cifrado `trading-inteligente-backup-FECHA-ID.tar.age`. Para ello requiere `age` instalado y `BACKUP_AGE_RECIPIENT` configurado con una clave pública age. La identidad privada nunca se entrega al script de respaldo.

El archivo cifrado contiene un paquete que, antes del cifrado, incluye:

- `postgres.dump`: PostgreSQL en formato custom (`pg_dump`).
- `trusted-source-keys.sqlite3`: copia online del registro de claves públicas confiables.
- `authenticated-replay.sqlite3`: copia online del registro anti-replay.
- `backup-info.txt`: metadatos no secretos del paquete.
- `SHA256SUMS`: huellas SHA-256 para detectar corrupción o alteraciones accidentales.

La copia SQLite utiliza la API online `sqlite3.Connection.backup()`, que incluye transacciones confirmadas aunque SQLite esté usando WAL. El script comprueba `PRAGMA integrity_check` antes de publicar el paquete. El directorio y los archivos se crean con permisos restrictivos en sistemas POSIX; la publicación local se realiza mediante renombrado después de completar los archivos.

## Descifrar y verificar un paquete

La identidad privada debe estar disponible solo en el equipo de recuperación, con permisos restrictivos. No la copies al servidor ni al repositorio.

```bash
umask 077
mkdir -p /ruta/temporal/recuperacion
age --decrypt --identity /ruta/segura/age-identity.txt \\
  --output /ruta/temporal/recuperacion/backup.tar \\
  /ruta/segura/trading-backups/trading-inteligente-backup-FECHA-ID.tar.age
tar --extract --file=/ruta/temporal/recuperacion/backup.tar \\
  --directory=/ruta/temporal/recuperacion
cd /ruta/temporal/recuperacion
sha256sum --check SHA256SUMS
```

Para inspeccionar que PostgreSQL puede leer el archivo custom-format:

```bash
docker compose exec -T db pg_restore --list < postgres.dump
```

Al terminar, elimina los archivos temporales de texto claro de forma segura según las capacidades del sistema. En SSD, snapshots y sistemas con journaling, `rm` no garantiza borrado físico; por eso el directorio temporal de recuperación debe estar en almacenamiento cifrado.

Esta inspección no sustituye una restauración completa. El workflow principal `Python checks` genera un paquete real mediante `scripts/backup.sh`, valida sus hashes, la integridad SQLite y la legibilidad del dump PostgreSQL, y restaura el `postgres.dump` de ese mismo paquete en una base PostgreSQL aislada. Compara cartera y ledger entre la base de origen y la restaurada. En el mismo job restaura ambas bases SQLite en archivos nuevos: comprueba que la clave pública restaurada verifica la firma y que el registro anti-replay restaurado sigue rechazando el recibo duplicado. Todas las restauraciones de CI se realizan en entornos temporales; no modifican datos de producción.

## Protección fuera del servidor

El paquete contiene datos operativos. No lo publiques en Git, no lo guardes dentro de los volúmenes que protege y no lo subas sin cifrar a almacenamiento externo. Antes de transferirlo, cifra el directorio completo con una herramienta de cifrado de archivos y conserva la clave de descifrado fuera del servidor y separada de las copias. El repositorio no incorpora claves de cifrado ni credenciales de almacenamiento.

La retención, programación, transferencia off-site y alertas de fallo todavía deben configurarse en el host real y en el proveedor de almacenamiento elegido. No se afirma que existan backups automáticos ni externos.

## Límites de recuperación actuales

- CI demuestra una restauración PostgreSQL en una base temporal y compara datos de cartera/ledger.
- CI demuestra que las dos bases SQLite pueden copiarse online, mantienen integridad y sobreviven a la recreación de contenedores.
- El workflow principal ahora prueba la restauración de ambas copias SQLite en archivos nuevos y verifica sus funciones de seguridad. Esta validación solo se considera aprobada cuando la ejecución CI correspondiente termina correctamente; CI también genera una identidad age efímera, descifra el paquete de prueba y valida el contenido.
- No hay procedimiento automatizado para restaurar conjuntamente PostgreSQL y ambos SQLite en un host independiente.
- No hay servidor de producción, almacenamiento off-site, programación ni política de retención configurados. El script cifra el paquete localmente con age cuando se configura el destinatario público; esto no equivale a una copia externa ni a una restauración probada en un host independiente.

Hasta validar una restauración integral en un entorno aislado, conserva los volúmenes originales y no uses este paquete como único mecanismo de recuperación.

**Seguridad:** el sistema permanece en PAPER. Este procedimiento no inicia el motor, no conecta claves privadas de Binance y no habilita órdenes reales.
