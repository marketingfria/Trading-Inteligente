"""Deterministic, content-addressed evidence for development strategy selection.

This module records candidate configurations and their independently validated
walk-forward evaluations. It is research provenance, not a strategy approval.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import re

from .validation import WalkForwardPlan
from .walk_forward import (
    WalkForwardEvaluation,
    WalkForwardEvaluationError,
    validate_walk_forward_evaluation,
)


_SHA256 = re.compile(r"[0-9a-f]{64}")
_ALLOWED_METRICS = {
    "median_return",
    "minimum_return",
    "return_dispersion",
    "positive_window_rate",
    "median_max_drawdown",
    "worst_max_drawdown",
    "total_closed_trades",
}


class SelectionEvidenceError(ValueError):
    """Selection evidence is incomplete, inconsistent, or non-reproducible."""


@dataclass(frozen=True, slots=True)
class SelectionCriterion:
    metric: str
    direction: str

    def __post_init__(self) -> None:
        if self.metric not in _ALLOWED_METRICS:
            raise SelectionEvidenceError("Métrica de selección no permitida.")
        if self.direction not in ("MAX", "MIN"):
            raise SelectionEvidenceError("La dirección debe ser MAX o MIN.")


@dataclass(frozen=True, slots=True)
class SelectionRule:
    rule_id: str
    version: str
    criteria: tuple[SelectionCriterion, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.rule_id, str) or not self.rule_id.strip() or len(self.rule_id) > 128:
            raise SelectionEvidenceError("rule_id debe ser texto no vacío de hasta 128 caracteres.")
        if not isinstance(self.version, str) or not self.version.strip() or len(self.version) > 64:
            raise SelectionEvidenceError("version debe ser texto no vacío de hasta 64 caracteres.")
        if not isinstance(self.criteria, tuple) or not self.criteria:
            raise SelectionEvidenceError("La regla requiere criterios ordenados.")
        if any(not isinstance(item, SelectionCriterion) for item in self.criteria):
            raise SelectionEvidenceError("La regla contiene criterios inválidos.")
        names = tuple(item.metric for item in self.criteria)
        if len(set(names)) != len(names):
            raise SelectionEvidenceError("La regla no puede repetir métricas.")


@dataclass(frozen=True, slots=True)
class SelectionCandidate:
    candidate_id: str
    strategy_id: str
    implementation_version: str
    parameters_json: str
    evaluation: WalkForwardEvaluation

    def __post_init__(self) -> None:
        for name, limit in (
            ("candidate_id", 128),
            ("strategy_id", 128),
            ("implementation_version", 128),
        ):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise SelectionEvidenceError(f"{name} debe ser texto no vacío y limitado.")
        if not isinstance(self.parameters_json, str) or len(self.parameters_json) > 16384:
            raise SelectionEvidenceError("parameters_json debe ser JSON canónico de tamaño limitado.")
        try:
            parsed = json.loads(self.parameters_json)
            canonical = json.dumps(
                parsed, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                allow_nan=False,
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise SelectionEvidenceError("parameters_json no es JSON válido y finito.") from exc
        if not isinstance(parsed, dict) or canonical != self.parameters_json:
            raise SelectionEvidenceError("parameters_json debe ser un objeto JSON canónico.")
        if not isinstance(self.evaluation, WalkForwardEvaluation):
            raise SelectionEvidenceError("Cada candidato requiere WalkForwardEvaluation.")

    def configuration_sha256(self, development_dataset_sha256: str, split_sha256: str) -> str:
        identity = {
            "strategy_id": self.strategy_id,
            "implementation_version": self.implementation_version,
            "parameters_json": self.parameters_json,
            "development_dataset_sha256": development_dataset_sha256,
            "development_split_sha256": split_sha256,
        }
        return _digest(identity)


@dataclass(frozen=True, slots=True)
class SelectionEvidence:
    plan_sha256: str
    development_dataset_sha256: str
    development_split_sha256: str
    rule: SelectionRule
    candidates: tuple[SelectionCandidate, ...]
    selected_candidate_id: str
    evidence_sha256: str


def _digest(identity: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()


def _metric_value(evaluation: WalkForwardEvaluation, metric: str) -> Decimal | int:
    value = getattr(evaluation, metric, None)
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise SelectionEvidenceError(f"La evaluación no contiene una métrica válida: {metric}.")
    if isinstance(value, Decimal) and not value.is_finite():
        raise SelectionEvidenceError(f"La métrica {metric} no es finita.")
    return value


def _winner(candidates: tuple[SelectionCandidate, ...], rule: SelectionRule) -> str:
    def rank(candidate: SelectionCandidate):
        values = []
        for criterion in rule.criteria:
            value = _metric_value(candidate.evaluation, criterion.metric)
            values.append(-value if criterion.direction == "MAX" else value)
        # Stable, explicit tie-break: lexicographically smallest candidate_id.
        return (*values, candidate.candidate_id)
    return min(candidates, key=rank).candidate_id


def _identity(
    plan_sha256: str,
    development_dataset_sha256: str,
    development_split_sha256: str,
    rule: SelectionRule,
    candidates: tuple[SelectionCandidate, ...],
    selected_candidate_id: str,
) -> dict[str, object]:
    return {
        "schema": "selection-evidence-v1",
        "plan_sha256": plan_sha256,
        "development_dataset_sha256": development_dataset_sha256,
        "development_split_sha256": development_split_sha256,
        "rule": {
            "rule_id": rule.rule_id,
            "version": rule.version,
            "criteria": [
                {"metric": item.metric, "direction": item.direction}
                for item in rule.criteria
            ],
            "tie_break": "candidate_id_ascending",
        },
        "candidates": [
            {
                "candidate_id": item.candidate_id,
                "strategy_id": item.strategy_id,
                "implementation_version": item.implementation_version,
                "parameters_json": item.parameters_json,
                "configuration_sha256": item.configuration_sha256(
                    development_dataset_sha256, development_split_sha256
                ),
                "evaluation_sha256": item.evaluation.evaluation_sha256,
            }
            for item in candidates
        ],
        "selected_candidate_id": selected_candidate_id,
    }


def build_selection_evidence(
    plan: WalkForwardPlan,
    *,
    development_split_sha256: str,
    rule: SelectionRule,
    candidates: tuple[SelectionCandidate, ...],
) -> SelectionEvidence:
    """Build evidence only from complete, non-overlapping development evaluations."""
    if not isinstance(plan, WalkForwardPlan):
        raise SelectionEvidenceError("Se requiere WalkForwardPlan.")
    if not isinstance(development_split_sha256, str) or not _SHA256.fullmatch(development_split_sha256):
        raise SelectionEvidenceError("development_split_sha256 no es SHA-256 válido.")
    if development_split_sha256 != plan.development_split_sha256:
        raise SelectionEvidenceError("El split de selección no coincide con el split autenticado del plan.")
    if not isinstance(rule, SelectionRule):
        raise SelectionEvidenceError("Se requiere una SelectionRule versionada.")
    if not isinstance(candidates, tuple) or not candidates:
        raise SelectionEvidenceError("Se requiere una tupla no vacía de candidatos.")
    if any(not isinstance(item, SelectionCandidate) for item in candidates):
        raise SelectionEvidenceError("La colección contiene candidatos inválidos.")
    ordered = tuple(sorted(candidates, key=lambda item: item.candidate_id))
    if len({item.candidate_id for item in ordered}) != len(ordered):
        raise SelectionEvidenceError("candidate_id duplicado.")
    config_hashes = {
        item.configuration_sha256(plan.source_dataset_sha256, development_split_sha256)
        for item in ordered
    }
    if len(config_hashes) != len(ordered):
        raise SelectionEvidenceError("Hay configuraciones candidatas duplicadas.")
    for candidate in ordered:
        try:
            validate_walk_forward_evaluation(candidate.evaluation, plan)
        except WalkForwardEvaluationError as exc:
            raise SelectionEvidenceError(f"Evidencia inválida para {candidate.candidate_id}: {exc}") from exc
        evaluation = candidate.evaluation
        if (
            evaluation.configuration_count != 1
            or evaluation.sample_status != "OK"
            or evaluation.validation_windows_overlap
        ):
            raise SelectionEvidenceError(
                "Cada candidato debe tener una evaluación individual, completa y sin ventanas solapadas."
            )
    selected = _winner(ordered, rule)
    identity = _identity(
        plan.plan_sha256,
        plan.source_dataset_sha256,
        development_split_sha256,
        rule,
        ordered,
        selected,
    )
    return SelectionEvidence(
        plan_sha256=plan.plan_sha256,
        development_dataset_sha256=plan.source_dataset_sha256,
        development_split_sha256=development_split_sha256,
        rule=rule,
        candidates=ordered,
        selected_candidate_id=selected,
        evidence_sha256=_digest(identity),
    )


def validate_selection_evidence(
    evidence: SelectionEvidence,
    plan: WalkForwardPlan,
    *,
    development_split_sha256: str,
) -> SelectionCandidate:
    """Revalidate every candidate and return the deterministically selected one."""
    if not isinstance(evidence, SelectionEvidence):
        raise SelectionEvidenceError("Se requiere SelectionEvidence.")
    if (
        evidence.plan_sha256 != plan.plan_sha256
        or evidence.development_dataset_sha256 != plan.source_dataset_sha256
        or evidence.development_split_sha256 != development_split_sha256
        or not isinstance(evidence.evidence_sha256, str)
        or not _SHA256.fullmatch(evidence.evidence_sha256)
    ):
        raise SelectionEvidenceError("La evidencia de selección no corresponde al plan/split.")
    rebuilt = build_selection_evidence(
        plan,
        development_split_sha256=development_split_sha256,
        rule=evidence.rule,
        candidates=evidence.candidates,
    )
    if (
        rebuilt.selected_candidate_id != evidence.selected_candidate_id
        or rebuilt.evidence_sha256 != evidence.evidence_sha256
        or rebuilt.candidates != evidence.candidates
    ):
        raise SelectionEvidenceError("La evidencia de selección fue alterada o no es reproducible.")
    for candidate in evidence.candidates:
        if not _SHA256.fullmatch(candidate.evaluation.evaluation_sha256):
            raise SelectionEvidenceError("Un candidato contiene un hash de evaluación inválido.")
    return next(item for item in evidence.candidates if item.candidate_id == evidence.selected_candidate_id)
