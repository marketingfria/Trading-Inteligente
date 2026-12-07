#!/usr/bin/env bash
set -Eeuo pipefail
umask 077

if [[ ! -f compose.yaml ]]; then
  echo "Ejecuta este script desde la raíz del repositorio (compose.yaml no encontrado)." >&2
  exit 2
fi

command -v docker >/dev/null 2>&1 || {
  echo "Se requiere Docker con Docker Compose." >&2
  exit 2
}
command -v age >/dev/null 2>&1 || {
  echo "Se requiere age para cifrar los respaldos." >&2
  exit 2
}
: "${BACKUP_AGE_RECIPIENT:?Define BACKUP_AGE_RECIPIENT con el destinatario público age; nunca uses aquí la clave privada}"

command -v sha256sum >/dev/null 2>&1 || {
  echo "Se requiere sha256sum para verificar el paquete." >&2
  exit 2
}

backup_root="${BACKUP_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/trading-inteligente/backups}"
timestamp="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$backup_root"
chmod 700 "$backup_root"
staging="$(mktemp -d "${backup_root%/}/.backup-staging.XXXXXX")"
chmod 700 "$staging"
# Derive a unique identifier from mktemp so concurrent runs cannot share
# a container staging directory or publish into the same timestamp folder.
staging_id="${staging##*.backup-staging.}"
backup_id="${timestamp}-${staging_id}"
destination="${backup_root%/}/trading-inteligente-backup-${backup_id}.tar.age"
encrypted_staging="$(mktemp "${backup_root%/}/.backup-encrypted.XXXXXX")"
chmod 600 "$encrypted_staging"
container_tmp="/tmp/trading-inteligente-backup-$backup_id"

cleanup() {
  if [[ -n "${container_tmp:-}" ]]; then
    docker compose exec -T api rm -rf "$container_tmp" >/dev/null 2>&1 || true
  fi
  if [[ -n "${staging:-}" && -d "$staging" ]]; then
    rm -rf "$staging"
  fi
  if [[ -n "${encrypted_staging:-}" && -f "$encrypted_staging" ]]; then
    rm -f "$encrypted_staging"
  fi
}
trap cleanup EXIT

# PostgreSQL custom-format dump; credentials remain inside the database container.
docker compose exec -T db sh -ec \
  'pg_dump --username="$POSTGRES_USER" --dbname="$POSTGRES_DB" --format=custom' \
  > "$staging/postgres.dump"
test -s "$staging/postgres.dump"

# Use SQLite's online backup API so committed WAL content is included consistently.
docker compose exec -T api python - "$container_tmp" <<'PY'
import sqlite3
import sys
from pathlib import Path

from trading_engine.trusted_keys import SQLiteTrustedKeyStore
from trading_engine.replay_protection import SQLiteReplayProtectionStore

destination = Path(sys.argv[1])
destination.mkdir(mode=0o700, parents=True, exist_ok=False)
sources = {
    "trusted-source-keys.sqlite3": Path("/var/lib/trading/trusted-source-keys.sqlite3"),
    "authenticated-replay.sqlite3": Path("/var/lib/trading/authenticated-replay.sqlite3"),
}
# Initialize empty registries through their real store constructors on a fresh deployment.
SQLiteTrustedKeyStore(sources["trusted-source-keys.sqlite3"])
SQLiteReplayProtectionStore(sources["authenticated-replay.sqlite3"])
for filename, source_path in sources.items():
    target_path = destination / filename
    with sqlite3.connect(source_path) as source, sqlite3.connect(target_path) as target:
        source.backup(target)
        result = target.execute("PRAGMA integrity_check").fetchone()
        if result != ("ok",):
            raise SystemExit(f"Falló integrity_check para {filename}: {result}")
    target_path.chmod(0o600)
PY

docker compose cp "api:$container_tmp/trusted-source-keys.sqlite3" \
  "$staging/trusted-source-keys.sqlite3"
docker compose cp "api:$container_tmp/authenticated-replay.sqlite3" \
  "$staging/authenticated-replay.sqlite3"

for file in postgres.dump trusted-source-keys.sqlite3 authenticated-replay.sqlite3; do
  test -s "$staging/$file"
done

{
  printf 'created_at_utc=%s\n' "$timestamp"
  printf 'postgres_format=custom\n'
  printf 'sqlite_backup_method=online_backup_api\n'
  printf 'contains_private_exchange_credentials=false\n'
} > "$staging/backup-info.txt"

(
  cd "$staging"
  sha256sum postgres.dump trusted-source-keys.sqlite3 authenticated-replay.sqlite3 backup-info.txt \
    > SHA256SUMS
)

if [[ -e "$destination" ]]; then
  echo "Ya existe el destino de backup: $destination" >&2
  exit 1
fi

# Encrypt the complete bundle before it is published. The private identity is never needed here.
tar --create --file=- --directory="$staging" . \
  | age --encrypt --recipient "$BACKUP_AGE_RECIPIENT" --output "$encrypted_staging"
test -s "$encrypted_staging"
chmod 600 "$encrypted_staging"
rm -rf "$staging"
staging=""
mv "$encrypted_staging" "$destination"
encrypted_staging=""

echo "Backup cifrado creado: $destination"
echo "Conserva la identidad privada age fuera del servidor y prueba periódicamente la restauración."
