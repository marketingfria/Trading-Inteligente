"""On-device compatibility probe. It does not connect to an exchange or trade."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import base64
import json
from pathlib import Path
import sqlite3
import sys
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, text

from trading_engine.android_persistence import PERSISTENCE_PASS, check_android_persistence
from trading_engine.replay_protection import ReplayProtectionError, SQLiteReplayProtectionStore
from trading_engine.runtime import TradingEngine
from trading_engine.source_manifest import SourceDatasetManifest, canonical_manifest_bytes
from trading_engine.trusted_keys import SQLiteTrustedKeyStore

_PROCESS_ID = uuid.uuid4().hex


def _make_manifest(now: datetime, key_id: str, manifest_id: str, ingestion_id: str):
    return SourceDatasetManifest(
        manifest_version=1,
        manifest_id=manifest_id,
        ingestion_id=ingestion_id,
        source="ANDROID_COMPATIBILITY_PROBE",
        market="SPOT",
        endpoint="LOCAL_PROBE",
        symbol="BTCUSDT",
        interval="1m",
        requested_start=now - timedelta(minutes=2),
        requested_end=now - timedelta(minutes=1),
        captured_at=now,
        issued_at=now + timedelta(seconds=1),
        bar_count=1,
        first_open_time=now - timedelta(minutes=2),
        last_open_time=now - timedelta(minutes=2),
        gaps=(),
        normalized_sha256="a" * 64,
        raw_payload_sha256=None,
        normalizer_version="android-smoke-1",
        key_id=key_id,
        signature_b64="cGVuZGluZw==",
    )


def run_probe(private_data_dir: str) -> str:
    root = Path(private_data_dir) / "trading-inteligente" / "compatibility"
    root.mkdir(parents=True, exist_ok=True)
    result = {
        "ok": False, "python": sys.version.split()[0], "ed25519": "NOT_TESTED",
        "sqlalchemy_sqlite": "NOT_TESTED",
        "trusted_keys": "NOT_TESTED", "replay_protection": "NOT_TESTED",
        "persistence": "NOT_TESTED", "message": "",
    }
    try:
        snapshot = TradingEngine().snapshot()
        if snapshot.live_trading_enabled or snapshot.connected:
            raise RuntimeError("El motor no está en estado seguro inicial.")

        private_key = Ed25519PrivateKey.generate()
        public_key = private_key.public_key()
        now = datetime.now(timezone.utc).replace(microsecond=0)
        manifest = _make_manifest(now, "android-probe-" + uuid.uuid4().hex,
                                  "android-manifest-" + uuid.uuid4().hex,
                                  "android-ingestion-" + uuid.uuid4().hex)
        signature = private_key.sign(canonical_manifest_bytes(manifest))
        public_key.verify(signature, canonical_manifest_bytes(manifest))
        result["ed25519"] = "PASS"

        # Validate the SQLAlchemy + SQLite stack used by backend services.
        orm_db = root / "orm-runtime.sqlite3"
        orm_url = f"sqlite:///{orm_db}"
        orm_engine = create_engine(orm_url)
        try:
            with orm_engine.begin() as connection:
                connection.execute(text(
                    "CREATE TABLE IF NOT EXISTS android_runtime_probe "
                    "(probe_id INTEGER PRIMARY KEY, marker TEXT NOT NULL)"
                ))
                connection.execute(
                    text("INSERT INTO android_runtime_probe (marker) VALUES (:marker)"),
                    {"marker": "persisted"},
                )
        finally:
            orm_engine.dispose()
        reopened_engine = create_engine(orm_url)
        try:
            with reopened_engine.connect() as connection:
                orm_count = connection.execute(text(
                    "SELECT COUNT(*) FROM android_runtime_probe WHERE marker='persisted'"
                )).scalar_one()
            if orm_count < 1:
                raise RuntimeError("SQLAlchemy no pudo recuperar el registro SQLite.")
        finally:
            reopened_engine.dispose()
        result["sqlalchemy_sqlite"] = "PASS"

        key_db, replay_db = root / "trusted-keys.sqlite3", root / "replay.sqlite3"
        key_store = SQLiteTrustedKeyStore(key_db)
        replay_store = SQLiteReplayProtectionStore(replay_db)

        with sqlite3.connect(key_db) as connection:
            key_count = connection.execute(
                "SELECT COUNT(*) FROM trusted_ed25519_keys WHERE status='active'"
            ).fetchone()[0]
        if key_count == 0:
            key_store.add_key(manifest.key_id, public_key, created_at=now)
        active_keys = key_store.load_active_public_keys()
        if not active_keys:
            raise RuntimeError("No hay claves públicas activas persistidas.")
        result["trusted_keys"] = "PASS"

        with sqlite3.connect(replay_db) as connection:
            receipt = connection.execute(
                """SELECT manifest_id, ingestion_id, key_id
                   FROM authenticated_source_receipts ORDER BY manifest_id LIMIT 1"""
            ).fetchone()
        if receipt is None:
            replay_store.claim(manifest, dataset_sha256="b" * 64)
            receipt = (manifest.manifest_id, manifest.ingestion_id, manifest.key_id)
        prior_manifest = _make_manifest(now, receipt[2], receipt[0], receipt[1])
        try:
            replay_store.claim(prior_manifest, dataset_sha256="b" * 64)
        except ReplayProtectionError:
            result["replay_protection"] = "PASS"
        else:
            raise RuntimeError("El registro anti-repetición permitió reutilizar un identificador.")

        persistence = check_android_persistence(private_data_dir, process_id=_PROCESS_ID)
        result["persistence"] = persistence
        result["ok"] = True
        if persistence == PERSISTENCE_PASS:
            result["message"] = (
                "Los mismos registros SQLite de claves y anti-repetición permanecen intactos tras el reinicio. "
                "No se conectó a Binance ni se generaron órdenes."
            )
        else:
            result["message"] = (
                "Prueba local superada. Fuerza la detención de la app y vuelve a abrirla para verificar "
                "los mismos registros persistidos. No se conectó a Binance ni se generaron órdenes."
            )
    except Exception as exc:
        result["message"] = f"{type(exc).__name__}: {exc}"
    return json.dumps(result, sort_keys=True)
