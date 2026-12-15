"""On-device compatibility probe. It does not connect to an exchange or trade."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import uuid

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import create_engine, text

from trading_engine.android_database import connect_local_database
from trading_engine.backtest import CostModel, MarketSignal, SignalAction
from trading_engine.ohlcv import OHLCVBar, validate_ohlcv_dataset
from trading_engine.selection_evidence import (
    SelectionCandidate,
    SelectionCriterion,
    SelectionRule,
    build_selection_evidence,
)
from trading_engine.validation import (
    build_walk_forward_plan,
    split_dataset_chronologically,
)
from trading_engine.walk_forward_runner import run_walk_forward_backtest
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


# Deterministic, synthetic research fixture. It never uses exchange or wallet data.
def _build_android_selection_evidence():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    captured = start + timedelta(days=1)
    bars = tuple(
        OHLCVBar(
            symbol="BTCUSDT",
            interval="1m",
            open_time=start + timedelta(minutes=index),
            close_time=start + timedelta(minutes=index, seconds=59, milliseconds=999),
            open=Decimal("100"),
            high=Decimal("105"),
            low=Decimal("95"),
            close=Decimal("102"),
            volume=Decimal("1.25"),
            source="android-selection-smoke-v1",
            ingested_at=captured,
        )
        for index in range(30)
    )
    dataset = validate_ohlcv_dataset(
        bars,
        requested_start=start,
        requested_end=start + timedelta(minutes=31),
        captured_at=captured,
    )
    split = split_dataset_chronologically(
        dataset,
        train_fraction=Decimal("0.7"),
        validation_fraction=Decimal("0.2"),
    )
    plan = build_walk_forward_plan(
        split.development,
        train_bars=10,
        validation_bars=4,
        step_bars=4,
    )

    class _FittedAlternatingStrategy:
        def generate_signal(self, bar, *, has_open_position):
            if has_open_position:
                return MarketSignal(SignalAction.EXIT_LONG, bar.close_time)
            return MarketSignal(
                SignalAction.ENTER_LONG, bar.close_time, Decimal("1")
            )

    class _AlternatingStrategy:
        def fit(self, training_data):
            return _FittedAlternatingStrategy()

    evaluation = run_walk_forward_backtest(
        plan,
        _AlternatingStrategy,
        starting_cash=Decimal("1000"),
        costs=CostModel(
            fee_bps_per_side=Decimal("10"),
            spread_bps=Decimal("4"),
            slippage_bps=Decimal("3"),
        ),
        periods_per_year=525600,
        minimum_windows=3,
        minimum_observations=2,
        minimum_closed_trades=1,
        minimum_ratio_observations=2,
    ).evaluation
    evidence = build_selection_evidence(
        plan,
        development_split_sha256=plan.development_split_sha256,
        rule=SelectionRule(
            rule_id="android-compatibility-ranking",
            version="1",
            criteria=(
                SelectionCriterion(metric="median_return", direction="MAX"),
                SelectionCriterion(metric="worst_max_drawdown", direction="MIN"),
            ),
        ),
        candidates=(
            SelectionCandidate(
                candidate_id="android-alternating-fixture",
                strategy_id="android-smoke-only",
                implementation_version="1.0.0",
                parameters_json="{}",
                evaluation=evaluation,
            ),
        ),
    )
    return evidence, plan, plan.development_split_sha256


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

        # Exercise the complete evidence lifecycle in the Android Python runtime.
        selection_db_path = root / "selection-evidence.sqlite3"
        if selection_db_path.resolve() == paper_db_path.resolve():
            raise RuntimeError("El almacén de evidencias no está separado de la base PAPER.")
        paper_digest_before = hashlib.sha256(paper_db_path.read_bytes()).hexdigest()
        evidence, evidence_plan, development_split_sha256 = _build_android_selection_evidence()
        evidence_store = SQLiteSelectionEvidenceStore(selection_db_path)
        saved_hash = evidence_store.save(
            evidence,
            evidence_plan,
            development_split_sha256=development_split_sha256,
        )
        if saved_hash != evidence.evidence_sha256:
            raise RuntimeError("El almacén devolvió un identificador de evidencia distinto.")
        # save() closes its connection; opening a new store proves persistence.
        reopened_evidence_store = SQLiteSelectionEvidenceStore(selection_db_path)
        restored_evidence = reopened_evidence_store.load(
            saved_hash,
            evidence_plan,
            development_split_sha256=development_split_sha256,
        )
        if restored_evidence != evidence:
            raise RuntimeError("La evidencia recuperada no coincide con la evidencia original.")
        if not reopened_evidence_store.exists(saved_hash):
            raise RuntimeError("El almacén no encuentra la evidencia recién guardada.")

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
            evidence_count = selection_connection.execute(
                "SELECT COUNT(*) FROM selection_evidence"
            ).fetchone()[0]
            stored_hash = selection_connection.execute(
                "SELECT evidence_sha256 FROM selection_evidence"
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
        if migration_count != 1 or evidence_count != 1 or stored_hash != saved_hash:
            raise RuntimeError("El registro persistido o su historial no coincide.")

        # Tamper only a disposable copy. Recreate the immutable trigger after
        # the controlled write so load() reaches the document SHA-256 check.
        tampered_db_path = root / "selection-evidence-tampered.sqlite3"
        tampered_db_path.unlink(missing_ok=True)
        # Use SQLite's backup API instead of shutil.copy2: it creates a
        # transactionally consistent database snapshot (including any WAL
        # state) without copying filesystem metadata/permissions.
        source_connection = sqlite3.connect(selection_db_path)
        backup_connection = sqlite3.connect(tampered_db_path)
        try:
            source_connection.backup(backup_connection)
        finally:
            backup_connection.close()
            source_connection.close()
        with sqlite3.connect(tampered_db_path) as tampered_connection:
            tampered_connection.execute("DROP TRIGGER selection_evidence_no_update")
            tampered_connection.execute(
                "UPDATE selection_evidence SET document_json = document_json || ' ' "
                "WHERE evidence_sha256 = ?",
                (saved_hash,),
            )
            tampered_connection.execute(
                """
                CREATE TRIGGER selection_evidence_no_update
                BEFORE UPDATE ON selection_evidence
                BEGIN
                    SELECT RAISE(ABORT, 'selection evidence is immutable');
                END
                """
            )
        tampered_store = SQLiteSelectionEvidenceStore(tampered_db_path)
        try:
            tampered_store.load(
                saved_hash,
                evidence_plan,
                development_split_sha256=development_split_sha256,
            )
        except SelectionEvidenceIntegrityError as exc:
            if "SHA-256" not in str(exc):
                raise RuntimeError(
                    "La alteración no fue rechazada específicamente por SHA-256."
                ) from exc
        else:
            raise RuntimeError("El almacén aceptó un documento de evidencia alterado.")

        # A failed attempt to open the PAPER database must not modify its bytes.
        try:
            SQLiteSelectionEvidenceStore(paper_db_path)
        except SelectionEvidenceIntegrityError:
            pass
        else:
            raise RuntimeError("El almacén de evidencias aceptó incorrectamente la base PAPER.")
        paper_digest_after = hashlib.sha256(paper_db_path.read_bytes()).hexdigest()
        if paper_digest_after != paper_digest_before:
            raise RuntimeError("La comprobación del almacén alteró la base PAPER.")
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
