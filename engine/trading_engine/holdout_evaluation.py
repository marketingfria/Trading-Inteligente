"""One-shot final holdout evaluation with a frozen strategy contract.

The holdout is authenticated from the signed source dataset, consumed in a
separate durable registry, and reduced to a summary report. Raw holdout bars
and the full backtest result are never returned by this module.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from contextlib import closing
from typing import Protocol

from .authenticated_walk_forward import (
    AuthenticatedWalkForwardPlan,
    AuthenticatedWalkForwardError,
    TrustedPublicKeyStore,
    validate_authenticated_walk_forward_plan_from_store,
)
from .backtest import BacktestError, CostModel
from .results import BacktestResult
from .source_manifest import canonical_manifest_bytes
from .selection_evidence import SelectionEvidenceError, validate_selection_evidence
from .selection_evidence_store import (
    SQLiteSelectionEvidenceStore,
    SelectionEvidenceStoreError,
)
from .walk_forward import (
    WalkForwardEvaluation,
    WalkForwardEvaluationError,
    validate_walk_forward_evaluation,
)
from .walk_forward_runner import _run_validation_window
from .validation import HoldoutSet


class HoldoutEvaluationError(RuntimeError):
    """The final holdout evaluation cannot safely proceed."""


class HoldoutAlreadyConsumed(HoldoutEvaluationError):
    """This authenticated holdout has already been claimed."""


class HoldoutStoreError(HoldoutEvaluationError):
    """The durable one-shot holdout registry failed."""


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


@dataclass(frozen=True, slots=True)
class FrozenStrategyConfig:
    """Immutable, canonical strategy identity selected using development data."""

    strategy_id: str
    implementation_version: str
    parameters_json: str
    development_dataset_sha256: str
    development_split_sha256: str
    selection_evidence_sha256: str
    development_evaluation_sha256: str

    def __post_init__(self) -> None:
        for name in ("strategy_id", "implementation_version"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or len(value) > 128:
                raise HoldoutEvaluationError(f"{name} debe ser texto no vacío de hasta 128 caracteres.")
        if not isinstance(self.parameters_json, str) or len(self.parameters_json) > 16384:
            raise HoldoutEvaluationError("parameters_json debe ser JSON canónico de tamaño limitado.")
        try:
            parsed = json.loads(self.parameters_json)
            canonical = json.dumps(
                parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise HoldoutEvaluationError("parameters_json no es JSON válido y finito.") from exc
        if not isinstance(parsed, dict) or canonical != self.parameters_json:
            raise HoldoutEvaluationError("parameters_json debe ser un objeto JSON canónico.")
        for name in (
            "development_dataset_sha256",
            "development_split_sha256",
            "selection_evidence_sha256",
            "development_evaluation_sha256",
        ):
            if not _is_sha256(getattr(self, name)):
                raise HoldoutEvaluationError(f"{name} debe ser SHA-256 hexadecimal en minúsculas.")

    @property
    def configuration_sha256(self) -> str:
        identity = {
            "strategy_id": self.strategy_id,
            "implementation_version": self.implementation_version,
            "parameters_json": self.parameters_json,
            "development_dataset_sha256": self.development_dataset_sha256,
            "development_split_sha256": self.development_split_sha256,
            "selection_evidence_sha256": self.selection_evidence_sha256,
            "development_evaluation_sha256": self.development_evaluation_sha256,
        }
        return hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()


class FrozenStrategy(Protocol):
    """Already-fitted strategy; receives bars only through the causal evaluator."""

    strategy_id: str
    implementation_version: str
    parameters_json: str
    configuration_sha256: str

    def generate_signal(self, bar, *, has_open_position: bool): ...


@dataclass(frozen=True, slots=True)
class HoldoutEvaluationReport:
    manifest_id: str
    ingestion_id: str
    holdout_dataset_sha256: str
    source_manifest_sha256: str
    key_id: str
    development_dataset_sha256: str
    development_split_sha256: str
    strategy_id: str
    strategy_version: str
    strategy_configuration_sha256: str
    selection_evidence_sha256: str
    backtest_result_sha256: str
    sample_count: int
    starting_cash: Decimal
    final_equity: Decimal
    total_return: Decimal
    max_drawdown: Decimal
    final_position_quantity: Decimal
    fees_paid: Decimal
    fill_count: int
    fee_bps_per_side: Decimal
    spread_bps: Decimal
    slippage_bps: Decimal
    policy_sha256: str
    evaluated_at: datetime
    report_sha256: str


class SQLiteHoldoutEvaluationStore:
    """Durable one-use registry; a claimed holdout stays consumed after crashes."""

    def __init__(self, database_path: str | Path) -> None:
        raw_path = str(database_path)
        if not raw_path or raw_path == ":memory:":
            raise ValueError("El registro de holdout requiere una ruta SQLite persistente.")
        self.database_path = raw_path
        if raw_path != "file::memory:":
            Path(raw_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
        try:
            with closing(self._connect()) as connection:
                connection.execute(
                    """
                    CREATE TABLE IF NOT EXISTS holdout_evaluation_receipts (
                        holdout_sha256 TEXT NOT NULL UNIQUE,
                        source_manifest_sha256 TEXT NOT NULL,
                        key_id TEXT NOT NULL,
                        manifest_id TEXT NOT NULL UNIQUE,
                        ingestion_id TEXT NOT NULL UNIQUE,
                        development_dataset_sha256 TEXT NOT NULL,
                        development_split_sha256 TEXT NOT NULL,
                        strategy_configuration_sha256 TEXT NOT NULL,
                        selection_evidence_sha256 TEXT NOT NULL,
                        policy_sha256 TEXT NOT NULL,
                        claimed_at TEXT NOT NULL,
                        report_sha256 TEXT,
                        completed_at TEXT
                    )
                    """
                )
            if os.name == "posix":
                try:
                    os.chmod(Path(raw_path).expanduser(), 0o600)
                except OSError as exc:
                    raise HoldoutStoreError("No se pudieron restringir los permisos del registro holdout.") from exc
        except sqlite3.Error as exc:
            raise HoldoutStoreError("No se pudo inicializar el registro holdout.") from exc

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=15, isolation_level=None)
        try:
            connection.execute("PRAGMA busy_timeout = 15000")
            connection.execute("PRAGMA synchronous = FULL")
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            if integrity != ("ok",):
                raise HoldoutStoreError("El registro holdout no superó PRAGMA integrity_check.")
            return connection
        except (sqlite3.Error, HoldoutStoreError):
            connection.close()
            raise

    def claim(
        self,
        *,
        holdout_sha256: str,
        source_manifest_sha256: str,
        key_id: str,
        manifest_id: str,
        ingestion_id: str,
        development_dataset_sha256: str,
        development_split_sha256: str,
        strategy_configuration_sha256: str,
        selection_evidence_sha256: str,
        policy_sha256: str,
    ) -> None:
        digests = {
            "holdout_sha256": holdout_sha256,
            "source_manifest_sha256": source_manifest_sha256,
            "development_dataset_sha256": development_dataset_sha256,
            "development_split_sha256": development_split_sha256,
            "strategy_configuration_sha256": strategy_configuration_sha256,
            "selection_evidence_sha256": selection_evidence_sha256,
            "policy_sha256": policy_sha256,
        }
        if any(not _is_sha256(value) for value in digests.values()):
            raise HoldoutStoreError("Todas las huellas del recibo deben ser SHA-256 hexadecimal.")
        if not isinstance(key_id, str) or not key_id.strip() or len(key_id) > 256:
            raise HoldoutStoreError("key_id no es válido.")
        for name, value in (("manifest_id", manifest_id), ("ingestion_id", ingestion_id)):
            if not isinstance(value, str) or not value.strip() or len(value) > 256:
                raise HoldoutStoreError(f"{name} no es válido.")
        claimed_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                try:
                    connection.execute(
                        """
                        INSERT INTO holdout_evaluation_receipts (
                            holdout_sha256, source_manifest_sha256, key_id,
                            manifest_id, ingestion_id,
                            development_dataset_sha256, development_split_sha256,
                            strategy_configuration_sha256, selection_evidence_sha256,
                            policy_sha256, claimed_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            holdout_sha256, source_manifest_sha256, key_id,
                            manifest_id, ingestion_id,
                            development_dataset_sha256, development_split_sha256,
                            strategy_configuration_sha256, selection_evidence_sha256,
                            policy_sha256, claimed_at,
                        ),
                    )
                    connection.commit()
                except sqlite3.IntegrityError as exc:
                    connection.rollback()
                    raise HoldoutAlreadyConsumed(
                        "Este holdout, manifiesto o ingestión ya fue consumido; no se permite repetir la evaluación."
                    ) from exc
        except HoldoutEvaluationError:
            raise
        except sqlite3.Error as exc:
            raise HoldoutStoreError("No se pudo consumir el holdout de forma persistente.") from exc

    def complete(self, *, holdout_sha256: str, report_sha256: str) -> None:
        if not _is_sha256(holdout_sha256) or not _is_sha256(report_sha256):
            raise HoldoutStoreError("Las huellas de finalización deben ser SHA-256 válidas.")
        completed_at = datetime.now(timezone.utc).isoformat(timespec="microseconds")
        try:
            with closing(self._connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                cursor = connection.execute(
                    """
                    UPDATE holdout_evaluation_receipts
                    SET report_sha256 = ?, completed_at = ?
                    WHERE holdout_sha256 = ? AND report_sha256 IS NULL
                    """,
                    (report_sha256, completed_at, holdout_sha256),
                )
                if cursor.rowcount != 1:
                    connection.rollback()
                    raise HoldoutStoreError("No existe un recibo pendiente único para completar.")
                connection.commit()
        except HoldoutStoreError:
            raise
        except sqlite3.Error as exc:
            raise HoldoutStoreError("No se pudo cerrar el recibo de evaluación holdout.") from exc

    def receipt(self, holdout_sha256: str) -> tuple[str | None, str | None] | None:
        """Read-only receipt inspection for audit/tests; never returns market data."""
        if not _is_sha256(holdout_sha256):
            raise HoldoutStoreError("La huella del holdout no es SHA-256 válida.")
        try:
            with closing(self._connect()) as connection:
                row = connection.execute(
                    """
                    SELECT report_sha256, completed_at
                    FROM holdout_evaluation_receipts
                    WHERE holdout_sha256 = ?
                    """,
                    (holdout_sha256,),
                ).fetchone()
                if row is None:
                    return None
                report_sha256, completed_at = row
                if (report_sha256 is None) != (completed_at is None):
                    raise HoldoutStoreError("El recibo holdout tiene campos de finalización inconsistentes.")
                if report_sha256 is not None and not _is_sha256(report_sha256):
                    raise HoldoutStoreError("El recibo holdout contiene un hash de informe inválido.")
                if completed_at is not None:
                    try:
                        completed = datetime.fromisoformat(completed_at)
                    except (TypeError, ValueError) as exc:
                        raise HoldoutStoreError("La fecha de finalización del recibo no es válida.") from exc
                    if completed.tzinfo is None or completed.utcoffset() is None:
                        raise HoldoutStoreError("La fecha de finalización del recibo debe incluir zona horaria.")
                return report_sha256, completed_at
        except HoldoutEvaluationError:
            raise
        except sqlite3.Error as exc:
            raise HoldoutStoreError("No se pudo consultar el recibo holdout.") from exc


_POLICY_IDENTITY = {
    "policy": "causal-next-open-single-pass-v1",
    "signal": "closed-bar",
    "execution": "next-open",
    "gaps": "reject",
    "report": "summary-only",
}
_POLICY_SHA256 = hashlib.sha256(
    json.dumps(_POLICY_IDENTITY, sort_keys=True, separators=(",", ":")).encode()
).hexdigest()


def evaluate_authenticated_holdout(
    authenticated_plan: AuthenticatedWalkForwardPlan,
    frozen_strategy: FrozenStrategy,
    strategy_config: FrozenStrategyConfig,
    development_evaluation: WalkForwardEvaluation,
    *,
    trusted_key_store: TrustedPublicKeyStore,
    evaluation_store: SQLiteHoldoutEvaluationStore,
    selection_evidence_store: SQLiteSelectionEvidenceStore,
    starting_cash: Decimal,
    costs: CostModel,
    raw_payload: bytes | None = None,
) -> HoldoutEvaluationReport:
    """Consume one authenticated holdout and return a summary-only report.

    The receipt is committed before the first holdout bar is evaluated. If the
    process fails after claiming, the holdout remains consumed by design.
    """
    if not isinstance(authenticated_plan, AuthenticatedWalkForwardPlan):
        raise HoldoutEvaluationError("Se requiere un plan walk-forward autenticado.")
    if not isinstance(authenticated_plan.holdout_set, HoldoutSet):
        raise HoldoutEvaluationError("Se requiere HoldoutSet autenticado.")
    if not isinstance(strategy_config, FrozenStrategyConfig):
        raise HoldoutEvaluationError("Se requiere una configuración de estrategia congelada.")
    if not isinstance(development_evaluation, WalkForwardEvaluation):
        raise HoldoutEvaluationError("Se requiere el informe walk-forward de desarrollo.")
    if not isinstance(costs, CostModel):
        raise HoldoutEvaluationError("Se requiere un CostModel validado.")
    if not isinstance(selection_evidence_store, SQLiteSelectionEvidenceStore):
        raise HoldoutEvaluationError("Se requiere SQLiteSelectionEvidenceStore con evidencia completa persistida.")
    if not isinstance(starting_cash, Decimal) or not starting_cash.is_finite() or starting_cash <= 0:
        raise HoldoutEvaluationError("starting_cash debe ser Decimal positivo y finito.")
    if not callable(getattr(frozen_strategy, "generate_signal", None)):
        raise HoldoutEvaluationError("La estrategia congelada debe implementar generate_signal.")
    if (
        getattr(frozen_strategy, "strategy_id", None) != strategy_config.strategy_id
        or getattr(frozen_strategy, "implementation_version", None) != strategy_config.implementation_version
        or getattr(frozen_strategy, "parameters_json", None) != strategy_config.parameters_json
    ):
        raise HoldoutEvaluationError("La implementación no coincide con la identidad y parámetros congelados.")
    if callable(getattr(frozen_strategy, "fit", None)):
        raise HoldoutEvaluationError("El evaluador final no admite estrategias que puedan reajustarse.")
    if getattr(frozen_strategy, "configuration_sha256", None) != strategy_config.configuration_sha256:
        raise HoldoutEvaluationError("La implementación no coincide con la huella de configuración congelada.")
    development = authenticated_plan.development_set
    try:
        validate_walk_forward_evaluation(development_evaluation, authenticated_plan.plan)
    except WalkForwardEvaluationError as exc:
        raise HoldoutEvaluationError(
            f"La evidencia walk-forward no superó su comprobación de integridad: {exc}"
        ) from exc
    try:
        selection_evidence = selection_evidence_store.load(
            strategy_config.selection_evidence_sha256,
            authenticated_plan.plan,
            development_split_sha256=development.split_sha256,
        )
        selected_candidate = validate_selection_evidence(
            selection_evidence,
            authenticated_plan.plan,
            development_split_sha256=development.split_sha256,
        )
    except (SelectionEvidenceStoreError, SelectionEvidenceError, ValueError) as exc:
        raise HoldoutEvaluationError(
            f"La evidencia completa de selección no pudo recuperarse o validarse: {exc}"
        ) from exc

    if (
        strategy_config.development_dataset_sha256 != development.dataset.manifest.content_sha256
        or strategy_config.development_split_sha256 != development.split_sha256
        or strategy_config.selection_evidence_sha256 != selection_evidence.evidence_sha256
        or strategy_config.development_evaluation_sha256 != selected_candidate.evaluation.evaluation_sha256
        or development_evaluation.evaluation_sha256 != selected_candidate.evaluation.evaluation_sha256
        or development_evaluation != selected_candidate.evaluation
        or strategy_config.strategy_id != selected_candidate.strategy_id
        or strategy_config.implementation_version != selected_candidate.implementation_version
        or strategy_config.parameters_json != selected_candidate.parameters_json
        or development_evaluation.plan_sha256 != authenticated_plan.plan.plan_sha256
        or development_evaluation.source_dataset_sha256 != development.dataset.manifest.content_sha256
        or development_evaluation.sample_status != "OK"
        or development_evaluation.validation_windows_overlap
    ):
        raise HoldoutEvaluationError(
            "La configuración no coincide exactamente con el candidato ganador y su evidencia de selección autenticada."
        )

    try:
        validate_authenticated_walk_forward_plan_from_store(
            authenticated_plan,
            trusted_key_store=trusted_key_store,
            raw_payload=raw_payload,
        )
    except AuthenticatedWalkForwardError as exc:
        raise HoldoutEvaluationError(f"El holdout no superó la verificación de procedencia: {exc}") from exc

    holdout: HoldoutSet = authenticated_plan.holdout_set
    manifest = authenticated_plan.source_manifest
    store = evaluation_store
    if not isinstance(store, SQLiteHoldoutEvaluationStore):
        raise HoldoutEvaluationError("Se requiere SQLiteHoldoutEvaluationStore persistente de consumo único.")
    signed_manifest = (
        canonical_manifest_bytes(manifest) + b"\x00" + manifest.signature_b64.encode("ascii")
    )
    manifest_sha256 = hashlib.sha256(signed_manifest).hexdigest()
    store.claim(
        holdout_sha256=holdout.dataset.manifest.content_sha256,
        source_manifest_sha256=manifest_sha256,
        key_id=manifest.key_id,
        manifest_id=manifest.manifest_id,
        ingestion_id=manifest.ingestion_id,
        development_dataset_sha256=development.dataset.manifest.content_sha256,
        development_split_sha256=development.split_sha256,
        strategy_configuration_sha256=strategy_config.configuration_sha256,
        selection_evidence_sha256=strategy_config.selection_evidence_sha256,
        policy_sha256=_POLICY_SHA256,
    )

    try:
        result: BacktestResult = _run_validation_window(
            holdout.dataset,
            frozen_strategy,
            starting_cash=starting_cash,
            costs=costs,
        )
    except Exception as exc:
        # The durable claim deliberately remains consumed; no retry on the same holdout.
        raise HoldoutEvaluationError(
            f"La evaluación final falló después de consumir el holdout; requiere una nueva muestra: {exc}"
        ) from exc

    if getattr(frozen_strategy, "configuration_sha256", None) != strategy_config.configuration_sha256:
        raise HoldoutEvaluationError(
            "La estrategia modificó su identidad de configuración durante la evaluación; el holdout queda consumido."
        )
    evaluated_at = datetime.now(timezone.utc)
    report_identity = {
        "manifest_id": manifest.manifest_id,
        "ingestion_id": manifest.ingestion_id,
        "holdout_dataset_sha256": holdout.dataset.manifest.content_sha256,
        "source_manifest_sha256": manifest_sha256,
        "key_id": manifest.key_id,
        "development_dataset_sha256": development.dataset.manifest.content_sha256,
        "development_split_sha256": development.split_sha256,
        "strategy_id": strategy_config.strategy_id,
        "strategy_version": strategy_config.implementation_version,
        "strategy_configuration_sha256": strategy_config.configuration_sha256,
        "selection_evidence_sha256": strategy_config.selection_evidence_sha256,
        "backtest_result_sha256": result.manifest.result_sha256,
        "sample_count": len(holdout.dataset.bars),
        "starting_cash": str(starting_cash),
        "final_equity": str(result.final_equity),
        "total_return": str(result.total_return),
        "max_drawdown": str(result.max_drawdown),
        "final_position_quantity": str(result.final_ledger.quantity),
        "fees_paid": str(result.final_ledger.fees_paid),
        "fill_count": len(result.fills),
        "fee_bps_per_side": str(costs.fee_bps_per_side),
        "spread_bps": str(costs.spread_bps),
        "slippage_bps": str(costs.slippage_bps),
        "policy_sha256": _POLICY_SHA256,
        "evaluated_at": evaluated_at.isoformat(),
    }
    digest = hashlib.sha256(
        json.dumps(report_identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    report = HoldoutEvaluationReport(
        manifest_id=manifest.manifest_id,
        ingestion_id=manifest.ingestion_id,
        holdout_dataset_sha256=holdout.dataset.manifest.content_sha256,
        source_manifest_sha256=manifest_sha256,
        key_id=manifest.key_id,
        development_dataset_sha256=development.dataset.manifest.content_sha256,
        development_split_sha256=development.split_sha256,
        strategy_id=strategy_config.strategy_id,
        strategy_version=strategy_config.implementation_version,
        strategy_configuration_sha256=strategy_config.configuration_sha256,
        selection_evidence_sha256=strategy_config.selection_evidence_sha256,
        backtest_result_sha256=result.manifest.result_sha256,
        sample_count=len(holdout.dataset.bars),
        starting_cash=starting_cash,
        final_equity=result.final_equity,
        total_return=result.total_return,
        max_drawdown=result.max_drawdown,
        final_position_quantity=result.final_ledger.quantity,
        fees_paid=result.final_ledger.fees_paid,
        fill_count=len(result.fills),
        fee_bps_per_side=costs.fee_bps_per_side,
        spread_bps=costs.spread_bps,
        slippage_bps=costs.slippage_bps,
        policy_sha256=_POLICY_SHA256,
        evaluated_at=evaluated_at,
        report_sha256=digest,
    )
    store.complete(
        holdout_sha256=holdout.dataset.manifest.content_sha256,
        report_sha256=report.report_sha256,
    )
    return report
