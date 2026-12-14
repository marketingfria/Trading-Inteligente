"""On-device compatibility probe. It does not connect to an exchange or trade."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import base64
import json
from pathlib import Path
import sqlite3
import sys
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, text

from trading_engine.android_database import connect_local_database
from trading_engine.android_persistence import (
    PERSISTENCE_PASS,
    check_android_persistence,
)
from trading_engine.domain_contracts import (
    CreatePaperOrder,
    CreateVirtualPortfolio,
    RiskCheck,
)
from trading_engine.replay_protection import (
    ReplayProtectionError,
    SQLiteReplayProtectionStore,
)
from trading_engine.runtime import TradingEngine
from trading_engine.selection_evidence_store import (
    SQLiteSelectionEvidenceStore,
    SelectionEvidenceIntegrityError,
)
from trading_engine.local_store import SQLitePaperStore, canonical_decimal
from trading_engine.source_manifest import (
    SourceDatasetManifest,
    canonical_manifest_bytes,
)
from trading_engine.trusted_keys import SQLiteTrustedKeyStore


# Changes whenever Android starts a new app process / Python interpreter.
_PROCESS_ID = uuid.uuid4().hex


def run_probe(private_data_dir: str) -> str:
    root = Path(private_data_dir) / "trading-inteligente" / "compatibility"
    root.mkdir(parents=True, exist_ok=True)

    result = {
        "ok": False,
        "python": sys.version.split()[0],
        "ed25519": "NOT_TESTED",
        "sqlalchemy_sqlite": "NOT_TESTED",
        "paper_database": "NOT_TESTED",
        "paper_database_process_persistence": "NOT_TESTED",
        "decimal_persistence": "NOT_TESTED",
        "selection_evidence_store": "NOT_TESTED",
        "trusted_keys": "NOT_TESTED",
        "replay_protection": "NOT_TESTED",
        "domain_contracts": "NOT_TESTED",
        "persistence": "NOT_TESTED",
        "message": "",
    }

    try:
        snapshot = TradingEngine().snapshot()
        if snapshot.live_trading_enabled or snapshot.connected:
            raise RuntimeError("El motor no está en estado seguro inicial.")

        # Verify portable domain contracts inside Chaquopy without
        # Pydantic/FastAPI and reject an invalid risk direction.
        order = CreatePaperOrder(
            symbol="BTCUSDT",
            side="LONG",
            trade_action="BUY",
            order_type="LIMIT",
            quantity=Decimal("0.001"),
            stop_price=Decimal("60000"),
            limit_price=Decimal("65000"),
            idempotency_key="android-contract-0001",
        )
        risk = RiskCheck(
            side="LONG",
            entry_price=Decimal("65000"),
            stop_price=Decimal("64000"),
        )
        portfolio = CreateVirtualPortfolio()
        if (
            order.symbol != "BTCUSDT"
            or risk.entry_price != Decimal("65000")
            or portfolio.currency != "USDT"
        ):
            raise RuntimeError("Los contratos de dominio no preservaron sus valores.")
        try:
            RiskCheck(
                side="LONG",
                entry_price=Decimal("65000"),
                stop_price=Decimal("66000"),
            )
        except ValueError:
            pass
        else:
            raise RuntimeError("El contrato de riesgo aceptó un stop LONG inválido.")
        result["domain_contracts"] = "PASS"

        # Keep the SQLAlchemy + SQLite compatibility check from the prior APK.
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

        # Exercise the new versioned PAPER database foundation in the
        # Android app-private directory, including WAL and close/reopen.
        # Use the exact app database path; the diagnostic must exercise the wallet the dashboard reads.
        paper_db_path = Path(private_data_dir) / "trading-inteligente" / "paper-wallet.sqlite3"
        paper_connection = connect_local_database(paper_db_path)
        previous_paper_process_id = None
        try:
            if str(paper_connection.execute("PRAGMA journal_mode").fetchone()[0]).lower() != "wal":
                raise RuntimeError("La base PAPER no activó WAL en Android.")
            if paper_connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
                raise RuntimeError("La base PAPER no activó claves foráneas.")
            if paper_connection.execute("PRAGMA user_version").fetchone()[0] != 17:
                raise RuntimeError("La versión de la base PAPER no es 17.")
            previous_marker = paper_connection.execute(
                "SELECT value FROM paper_store_metadata WHERE key = ?",
                ("android_smoke_marker",),
            ).fetchone()
            if previous_marker is not None:
                previous_paper_process_id = previous_marker["value"]
            if previous_marker is None:
                paper_connection.execute(
                    "INSERT INTO paper_store_metadata (key, value) VALUES (?, ?)",
                    ("android_smoke_marker", _PROCESS_ID),
                )
            else:
                paper_connection.execute(
                    "UPDATE paper_store_metadata SET value = ? WHERE key = ?",
                    (_PROCESS_ID, "android_smoke_marker"),
                )
        finally:
            paper_connection.close()

        reopened_paper = connect_local_database(paper_db_path)
        try:
            marker_row = reopened_paper.execute(
                "SELECT value FROM paper_store_metadata WHERE key = ?",
                ("android_smoke_marker",),
            ).fetchone()
            if marker_row is None or marker_row["value"] != _PROCESS_ID:
                raise RuntimeError("La base PAPER no conservó datos tras cerrar y reabrir.")
            if reopened_paper.execute(
                "SELECT COUNT(*) FROM paper_schema_migrations"
            ).fetchone()[0] != 17:
                raise RuntimeError("El historial de migraciones PAPER no coincide al reabrir la base.")
        finally:
            reopened_paper.close()
        result["paper_database"] = "PASS"
        result["paper_database_process_persistence"] = (
            "PASS" if previous_paper_process_id and previous_paper_process_id != _PROCESS_ID
            else "PENDING_RESTART"
        )

        # Exercise the actual PAPER cash-ledger store and Decimal/TEXT
        # round-trip under the Android Python + SQLite runtime.
        # Use the same migrated database as metadata and process-restart checks.
        wallet_db_path = paper_db_path
        wallet_store = SQLitePaperStore(wallet_db_path)
        wallet_store.create_portfolio("1000")
        wallet_store.post_cash_movement(
            "DEPOSIT",
            "0.00000001",
            idempotency_key="android-decimal-0001",
            description="Prueba de precisión Android",
        )
        reopened_wallet = SQLitePaperStore(wallet_db_path)
        wallet_snapshot = reopened_wallet.snapshot()
        if wallet_snapshot.ledger_balance != Decimal("1000.00000001"):
            raise RuntimeError("SQLite/Decimal no conservó la precisión de ocho decimales.")
        if wallet_snapshot.ledger_entries != 2:
            raise RuntimeError("El ledger PAPER duplicó movimientos al reabrirse.")
        if canonical_decimal("1234567890123456.12345678") != "1234567890123456.12345678":
            raise RuntimeError("La canonicalización perdió precisión en el límite Numeric(24,8).")
        for invalid_decimal in ("1E+3", " 1", "1 ", "+1", "1,25"):
            try:
                canonical_decimal(invalid_decimal)
            except ValueError:
                continue
            raise RuntimeError("El parser aceptó una entrada decimal no canónica.")
        with sqlite3.connect(wallet_db_path) as wallet_connection:
            stored_amounts = wallet_connection.execute(
                "SELECT amount, typeof(amount) FROM paper_ledger_entries ORDER BY rowid"
            ).fetchall()
        if not stored_amounts or any(storage_type != "text" for _, storage_type in stored_amounts):
            raise RuntimeError("El ledger PAPER no almacenó los importes como TEXT.")
        if "0.00000001" not in [amount for amount, _ in stored_amounts]:
            raise RuntimeError("SQLite no conservó el importe mínimo de prueba.")

        result["decimal_persistence"] = "PASS"

        # Verify the independent selection-evidence database can be initialized
        # and reopened by Chaquopy/Android SQLite without touching the PAPER DB.
        selection_db_path = root / "selection-evidence.sqlite3"
        if selection_db_path.resolve() == paper_db_path.resolve():
            raise RuntimeError("El almacén de evidencias no está separado de la base PAPER.")
        SQLiteSelectionEvidenceStore(selection_db_path)
        SQLiteSelectionEvidenceStore(selection_db_path)
        with sqlite3.connect(selection_db_path) as selection_connection:
            selection_app_id = selection_connection.execute("PRAGMA application_id").fetchone()[0]
            selection_version = selection_connection.execute("PRAGMA user_version").fetchone()[0]
            selection_tables = {
                row[0] for row in selection_connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            selection_triggers = {
                row[0] for row in selection_connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='trigger'"
                )
            }
            migration_count = selection_connection.execute(
                "SELECT COUNT(*) FROM selection_evidence_schema_migrations"
            ).fetchone()[0]
        if selection_app_id != 0x54495345 or selection_version != 1:
            raise RuntimeError("El almacén de evidencias no conservó su identidad/versionado.")
        if not {"selection_evidence", "selection_evidence_schema_migrations"} <= selection_tables:
            raise RuntimeError("Faltan tablas del almacén de evidencias.")
        if not {
            "selection_evidence_no_update",
            "selection_evidence_no_delete",
            "selection_evidence_migrations_no_update",
            "selection_evidence_migrations_no_delete",
        } <= selection_triggers:
            raise RuntimeError("Faltan protecciones de inmutabilidad del almacén.")
        if migration_count != 1:
            raise RuntimeError("El historial del almacén de evidencias no coincide.")
        try:
            SQLiteSelectionEvidenceStore(paper_db_path)
        except SelectionEvidenceIntegrityError:
            pass
        else:
            raise RuntimeError("El almacén de evidencias aceptó incorrectamente la base PAPER.")
        result["selection_evidence_store"] = "PASS"

        private_key = Ed25519PrivateKey.generate()
        public_key = private_key.public_key()
        key_id = "android-smoke-" + uuid.uuid4().hex

        now = datetime.now(timezone.utc).replace(microsecond=0)
        unsigned = SourceDatasetManifest(
            manifest_version=1,
            manifest_id="android-manifest-" + uuid.uuid4().hex,
            ingestion_id="android-ingestion-" + uuid.uuid4().hex,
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
            signature_b64="pending",
        )
        signature = private_key.sign(canonical_manifest_bytes(unsigned))
        manifest = SourceDatasetManifest(
            **{
                field: getattr(unsigned, field)
                for field in unsigned.__dataclass_fields__
                if field != "signature_b64"
            },
            signature_b64=base64.b64encode(signature).decode("ascii"),
        )
        public_key.verify(signature, canonical_manifest_bytes(manifest))
        result["ed25519"] = "PASS"

        key_db = root / "trusted-keys.sqlite3"
        key_store = SQLiteTrustedKeyStore(key_db)
        key_store.add_key(key_id, public_key, created_at=now)
        reopened_keys = SQLiteTrustedKeyStore(key_db).load_active_public_keys()
        reopened_keys[key_id].verify(signature, canonical_manifest_bytes(manifest))
        result["trusted_keys"] = "PASS"

        replay_db = root / "replay.sqlite3"
        replay = SQLiteReplayProtectionStore(replay_db)
        with sqlite3.connect(replay_db) as connection:
            prior_receipt = connection.execute(
                """SELECT manifest_id, ingestion_id, key_id
                   FROM authenticated_source_receipts
                   ORDER BY accepted_at, manifest_id LIMIT 1"""
            ).fetchone()

        active_keys = SQLiteTrustedKeyStore(key_db).load_active_public_keys()
        if not active_keys:
            raise RuntimeError("No hay claves públicas activas persistidas.")
        if prior_receipt is not None and prior_receipt[2] not in active_keys:
            raise RuntimeError(
                "El recibo anti-repetición persistido no conserva su clave pública confiable."
            )

        if prior_receipt is None:
            replay.claim(manifest, dataset_sha256="b" * 64)
            prior_manifest = manifest
        else:
            # Reconstruct a manifest carrying an identifier already stored by
            # an earlier app process. The replay registry must reject it.
            prior_values = {
                field: getattr(manifest, field)
                for field in manifest.__dataclass_fields__
            }
            prior_values.update(
                manifest_id=prior_receipt[0],
                ingestion_id=prior_receipt[1],
                key_id=prior_receipt[2],
            )
            prior_manifest = SourceDatasetManifest(**prior_values)

        try:
            SQLiteReplayProtectionStore(replay_db).claim(
                prior_manifest, dataset_sha256="b" * 64
            )
        except ReplayProtectionError:
            result["replay_protection"] = "PASS"
        else:
            raise RuntimeError(
                "El registro anti-repetición permitió reutilizar un identificador persistido."
            )

        # Store this process's fresh receipt only after checking the prior one.
        if prior_receipt is not None:
            replay.claim(manifest, dataset_sha256="b" * 64)

        persistence = check_android_persistence(private_data_dir, process_id=_PROCESS_ID)
        result["persistence"] = persistence
        result["ok"] = True
        if persistence == PERSISTENCE_PASS:
            result["message"] = (
                "Prueba local, contratos, SQLite/Decimal y persistencia entre procesos "
                "superadas. No se conectó a Binance ni se generaron órdenes."
            )
        else:
            result["message"] = (
                "Prueba local, contratos y SQLite/Decimal superados. Fuerza la detención "
                "de la app y vuelve a abrirla para verificar persistencia. No se conectó a "
                "Binance ni se generaron órdenes."
            )
    except Exception as exc:
        result["message"] = f"{type(exc).__name__}: {exc}"

    return json.dumps(result, sort_keys=True)
