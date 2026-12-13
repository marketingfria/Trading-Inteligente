"""Deterministic, content-addressed evidence for development strategy selection.

This module records candidate configurations and their independently validated
walk-forward evaluations. It is research provenance, not a strategy approval.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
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


# Canonical, complete persistence representation. This is deliberately separate
# from the compact evidence digest: the document preserves the full evaluations
# so they can be reconstructed and revalidated after process restart.
_DOCUMENT_SCHEMA = "selection-evidence-document-v1"
_METRIC_DECIMAL_FIELDS = {
    "risk_free_rate_per_period",
    "minimum_acceptable_return_per_period",
    "max_drawdown",
}
_METRIC_OPTIONAL_DECIMAL_FIELDS = {
    "sharpe_ratio",
    "sortino_ratio",
    "profit_factor",
    "win_rate",
    "average_win",
    "average_loss",
    "payoff_ratio",
}
_EVALUATION_DECIMAL_FIELDS = {
    "median_return",
    "return_dispersion",
    "minimum_return",
    "maximum_return",
    "positive_window_rate",
    "median_max_drawdown",
    "worst_max_drawdown",
}
_WINDOW_DECIMAL_FIELDS = {"total_return", "max_drawdown"}


def _canonical_json(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    )


def _require_object(value: object, expected_keys: set[str], name: str) -> dict:
    if not isinstance(value, dict) or set(value) != expected_keys:
        raise SelectionEvidenceError(f"{name} tiene una estructura o campos inesperados.")
    return value


def _parse_decimal(value: object, name: str, *, optional: bool = False):
    if optional and value is None:
        return None
    if not isinstance(value, str):
        raise SelectionEvidenceError(f"{name} debe almacenarse como texto Decimal.")
    try:
        parsed = Decimal(value)
    except Exception as exc:
        raise SelectionEvidenceError(f"{name} no contiene un Decimal válido.") from exc
    if not parsed.is_finite() or str(parsed) != value:
        raise SelectionEvidenceError(f"{name} no es un Decimal finito y canónico.")
    return parsed


def _parse_metrics(value: object):
    from .metrics import PerformanceMetrics
    from dataclasses import fields

    names = {item.name for item in fields(PerformanceMetrics)}
    data = _require_object(value, names, "PerformanceMetrics")
    parsed = {}
    for name, item in data.items():
        if name in _METRIC_DECIMAL_FIELDS:
            parsed[name] = _parse_decimal(item, name)
        elif name in _METRIC_OPTIONAL_DECIMAL_FIELDS:
            parsed[name] = _parse_decimal(item, name, optional=True)
        elif name in {
            "observation_count", "periods_per_year", "minimum_observations",
            "minimum_ratio_observations", "minimum_closed_trades",
            "minimum_ratio_trades", "closed_trades", "winning_trades",
            "losing_trades", "breakeven_trades",
        }:
            if isinstance(item, bool) or not isinstance(item, int):
                raise SelectionEvidenceError(f"{name} debe ser entero.")
            parsed[name] = item
        elif name in {"sharpe_status", "sortino_status", "profit_factor_status"}:
            if not isinstance(item, str):
                raise SelectionEvidenceError(f"{name} debe ser texto.")
            parsed[name] = item
        else:
            raise SelectionEvidenceError(f"Campo de métricas sin política de serialización: {name}.")
    return PerformanceMetrics(**parsed)


def _parse_walk_forward_evaluation(value: object) -> WalkForwardEvaluation:
    from .walk_forward import WalkForwardWindowEvaluation

    names = {
        "plan_sha256", "source_dataset_sha256", "window_count", "minimum_windows",
        "sample_status", "validation_windows_overlap", "configuration_count",
        "maximum_configurations", "multiple_configuration_warning", "median_return",
        "return_dispersion", "minimum_return", "maximum_return", "positive_window_rate",
        "median_max_drawdown", "worst_max_drawdown", "total_closed_trades", "windows",
        "evaluation_sha256",
    }
    data = _require_object(value, names, "WalkForwardEvaluation")
    parsed = {}
    for name in ("median_return", "return_dispersion", "minimum_return", "maximum_return",
                 "positive_window_rate", "median_max_drawdown", "worst_max_drawdown"):
        parsed[name] = _parse_decimal(data[name], name)
    for name in ("window_count", "minimum_windows", "configuration_count",
                 "maximum_configurations", "total_closed_trades"):
        item = data[name]
        if isinstance(item, bool) or not isinstance(item, int):
            raise SelectionEvidenceError(f"{name} debe ser entero.")
        parsed[name] = item
    for name in ("validation_windows_overlap", "multiple_configuration_warning"):
        if not isinstance(data[name], bool):
            raise SelectionEvidenceError(f"{name} debe ser booleano.")
        parsed[name] = data[name]
    for name in ("plan_sha256", "source_dataset_sha256", "sample_status", "evaluation_sha256"):
        if not isinstance(data[name], str):
            raise SelectionEvidenceError(f"{name} debe ser texto.")
        parsed[name] = data[name]

    if not isinstance(data["windows"], list) or not data["windows"]:
        raise SelectionEvidenceError("WalkForwardEvaluation.windows debe ser una lista no vacía.")
    window_names = {
        "window_index", "validation_dataset_sha256", "result_sha256",
        "total_return", "max_drawdown", "closed_trades", "metrics",
    }
    windows = []
    for index, raw in enumerate(data["windows"]):
        item = _require_object(raw, window_names, f"Ventana {index}")
        for field_name in ("window_index", "closed_trades"):
            if isinstance(item[field_name], bool) or not isinstance(item[field_name], int):
                raise SelectionEvidenceError(f"Ventana {index}: {field_name} debe ser entero.")
        for field_name in ("validation_dataset_sha256", "result_sha256"):
            if not isinstance(item[field_name], str):
                raise SelectionEvidenceError(f"Ventana {index}: {field_name} debe ser texto.")
        windows.append(WalkForwardWindowEvaluation(
            window_index=item["window_index"],
            validation_dataset_sha256=item["validation_dataset_sha256"],
            result_sha256=item["result_sha256"],
            total_return=_parse_decimal(item["total_return"], "total_return"),
            max_drawdown=_parse_decimal(item["max_drawdown"], "max_drawdown"),
            closed_trades=item["closed_trades"],
            metrics=_parse_metrics(item["metrics"]),
        ))
    parsed["windows"] = tuple(windows)
    return WalkForwardEvaluation(**parsed)


def _evidence_document(evidence: SelectionEvidence) -> dict[str, object]:
    return {
        "schema": _DOCUMENT_SCHEMA,
        "plan_sha256": evidence.plan_sha256,
        "development_dataset_sha256": evidence.development_dataset_sha256,
        "development_split_sha256": evidence.development_split_sha256,
        "rule": {
            "rule_id": evidence.rule.rule_id,
            "version": evidence.rule.version,
            "criteria": [
                {"metric": item.metric, "direction": item.direction}
                for item in evidence.rule.criteria
            ],
        },
        "candidates": [
            {
                "candidate_id": item.candidate_id,
                "strategy_id": item.strategy_id,
                "implementation_version": item.implementation_version,
                "parameters_json": item.parameters_json,
                "configuration_sha256": item.configuration_sha256(
                    evidence.development_dataset_sha256,
                    evidence.development_split_sha256,
                ),
                "evaluation": {
                    "plan_sha256": item.evaluation.plan_sha256,
                    "source_dataset_sha256": item.evaluation.source_dataset_sha256,
                    "window_count": item.evaluation.window_count,
                    "minimum_windows": item.evaluation.minimum_windows,
                    "sample_status": item.evaluation.sample_status,
                    "validation_windows_overlap": item.evaluation.validation_windows_overlap,
                    "configuration_count": item.evaluation.configuration_count,
                    "maximum_configurations": item.evaluation.maximum_configurations,
                    "multiple_configuration_warning": item.evaluation.multiple_configuration_warning,
                    "median_return": str(item.evaluation.median_return),
                    "return_dispersion": str(item.evaluation.return_dispersion),
                    "minimum_return": str(item.evaluation.minimum_return),
                    "maximum_return": str(item.evaluation.maximum_return),
                    "positive_window_rate": str(item.evaluation.positive_window_rate),
                    "median_max_drawdown": str(item.evaluation.median_max_drawdown),
                    "worst_max_drawdown": str(item.evaluation.worst_max_drawdown),
                    "total_closed_trades": item.evaluation.total_closed_trades,
                    "windows": [
                        {
                            "window_index": window.window_index,
                            "validation_dataset_sha256": window.validation_dataset_sha256,
                            "result_sha256": window.result_sha256,
                            "total_return": str(window.total_return),
                            "max_drawdown": str(window.max_drawdown),
                            "closed_trades": window.closed_trades,
                            "metrics": {
                                field.name: (
                                    str(getattr(window.metrics, field.name))
                                    if isinstance(getattr(window.metrics, field.name), Decimal)
                                    else getattr(window.metrics, field.name)
                                )
                                for field in __import__("dataclasses").fields(window.metrics)
                            },
                        }
                        for window in item.evaluation.windows
                    ],
                    "evaluation_sha256": item.evaluation.evaluation_sha256,
                },
            }
            for item in evidence.candidates
        ],
        "selected_candidate_id": evidence.selected_candidate_id,
        "evidence_sha256": evidence.evidence_sha256,
    }


def serialize_selection_evidence(
    evidence: SelectionEvidence,
    plan: WalkForwardPlan,
    *,
    development_split_sha256: str,
) -> str:
    """Return canonical JSON containing every candidate and every metric."""
    validate_selection_evidence(
        evidence, plan, development_split_sha256=development_split_sha256
    )
    return _canonical_json(_evidence_document(evidence))


def _reject_duplicate_json_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise SelectionEvidenceError(f"JSON contiene una clave duplicada: {key}.")
        result[key] = value
    return result


def deserialize_selection_evidence(
    document: str,
    plan: WalkForwardPlan,
    *,
    development_split_sha256: str,
) -> SelectionEvidence:
    """Reconstruct and fully revalidate canonical selection evidence JSON."""
    if not isinstance(document, str) or len(document) > 8_000_000:
        raise SelectionEvidenceError("El documento de evidencia no es texto o excede el límite.")
    try:
        raw = json.loads(
            document,
            object_pairs_hook=_reject_duplicate_json_keys,
            parse_constant=lambda value: (_ for _ in ()).throw(
                SelectionEvidenceError(f"Constante JSON no permitida: {value}.")
            ),
        )
    except SelectionEvidenceError:
        raise
    except (TypeError, ValueError, json.JSONDecodeError) as exc:
        raise SelectionEvidenceError("El documento de evidencia no contiene JSON válido.") from exc

    if not isinstance(raw, dict):
        raise SelectionEvidenceError("El documento de evidencia debe ser un objeto JSON.")
    if raw.get("schema") != _DOCUMENT_SCHEMA:
        raise SelectionEvidenceError("Versión de documento de evidencia no compatible.")
    top = _require_object(raw, {
        "schema", "plan_sha256", "development_dataset_sha256",
        "development_split_sha256", "rule", "candidates",
        "selected_candidate_id", "evidence_sha256",
    }, "Documento de evidencia")
    rule_data = _require_object(top["rule"], {"rule_id", "version", "criteria"}, "SelectionRule")
    if not isinstance(rule_data["criteria"], list) or not rule_data["criteria"]:
        raise SelectionEvidenceError("La regla serializada no contiene criterios.")
    criteria = []
    for index, raw_criterion in enumerate(rule_data["criteria"]):
        item = _require_object(raw_criterion, {"metric", "direction"}, f"Criterio {index}")
        criteria.append(SelectionCriterion(metric=item["metric"], direction=item["direction"]))
    rule = SelectionRule(
        rule_id=rule_data["rule_id"],
        version=rule_data["version"],
        criteria=tuple(criteria),
    )
    if not isinstance(top["candidates"], list) or not top["candidates"]:
        raise SelectionEvidenceError("El documento no contiene candidatos.")
    candidates = []
    for index, raw_candidate in enumerate(top["candidates"]):
        item = _require_object(raw_candidate, {
            "candidate_id", "strategy_id", "implementation_version",
            "parameters_json", "configuration_sha256", "evaluation",
        }, f"Candidato {index}")
        candidate = SelectionCandidate(
            candidate_id=item["candidate_id"],
            strategy_id=item["strategy_id"],
            implementation_version=item["implementation_version"],
            parameters_json=item["parameters_json"],
            evaluation=_parse_walk_forward_evaluation(item["evaluation"]),
        )
        expected_configuration_hash = candidate.configuration_sha256(
            top["development_dataset_sha256"], top["development_split_sha256"]
        )
        if item["configuration_sha256"] != expected_configuration_hash:
            raise SelectionEvidenceError(
                f"El hash de configuración del candidato {candidate.candidate_id} no coincide."
            )
        candidates.append(candidate)

    evidence = SelectionEvidence(
        plan_sha256=top["plan_sha256"],
        development_dataset_sha256=top["development_dataset_sha256"],
        development_split_sha256=top["development_split_sha256"],
        rule=rule,
        candidates=tuple(candidates),
        selected_candidate_id=top["selected_candidate_id"],
        evidence_sha256=top["evidence_sha256"],
    )
    validate_selection_evidence(
        evidence, plan, development_split_sha256=development_split_sha256
    )
    if _canonical_json(_evidence_document(evidence)) != document:
        raise SelectionEvidenceError("El documento no usa la representación canónica exacta.")
    return evidence
