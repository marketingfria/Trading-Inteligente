from dataclasses import replace
from decimal import Decimal

import pytest

from trading_engine.backtest import CostModel
from trading_engine.selection_evidence import (
    SelectionCandidate,
    SelectionCriterion,
    SelectionEvidenceError,
    SelectionRule,
    build_selection_evidence,
    deserialize_selection_evidence,
    serialize_selection_evidence,
    validate_selection_evidence,
)
from trading_engine.walk_forward_runner import run_walk_forward_backtest

from test_walk_forward_runner import AlternatingStrategy, make_plan


COSTS = CostModel(
    fee_bps_per_side=Decimal("10"),
    spread_bps=Decimal("4"),
    slippage_bps=Decimal("3"),
)


def _candidate(plan, candidate_id, strategy_id, factory, *, configuration_count=1):
    run = run_walk_forward_backtest(
        plan,
        factory,
        starting_cash=Decimal("1000"),
        costs=COSTS,
        periods_per_year=525600,
        configuration_count=configuration_count,
        minimum_windows=3,
        minimum_observations=2,
        minimum_closed_trades=1,
        minimum_ratio_observations=2,
    )
    return SelectionCandidate(
        candidate_id=candidate_id,
        strategy_id=strategy_id,
        implementation_version="1.0.0",
        parameters_json="{}",
        evaluation=run.evaluation,
    )


class NoSignalFitted:
    def generate_signal(self, bar, *, has_open_position):
        return None


class NoSignalStrategy:
    def fit(self, training_data):
        return NoSignalFitted()


def _rule():
    return SelectionRule(
        rule_id="research-ranking",
        version="1",
        criteria=(
            SelectionCriterion("median_return", "MAX"),
            SelectionCriterion("worst_max_drawdown", "MIN"),
        ),
    )


def test_selection_evidence_is_deterministic_and_binds_candidates_to_results():
    plan = make_plan()
    candidates = (
        _candidate(plan, "zeta", "no-signal", NoSignalStrategy),
        _candidate(plan, "alpha", "alternating", lambda: AlternatingStrategy([])),
    )
    evidence = build_selection_evidence(
        plan,
        development_split_sha256=plan.development_split_sha256,
        rule=_rule(),
        candidates=candidates,
    )

    selected = validate_selection_evidence(
        evidence, plan, development_split_sha256=plan.development_split_sha256
    )
    assert selected.candidate_id == evidence.selected_candidate_id
    assert tuple(item.candidate_id for item in evidence.candidates) == ("alpha", "zeta")
    reversed_evidence = build_selection_evidence(
        plan,
        development_split_sha256=plan.development_split_sha256,
        rule=_rule(),
        candidates=tuple(reversed(candidates)),
    )
    assert reversed_evidence.evidence_sha256 == evidence.evidence_sha256
    assert reversed_evidence.selected_candidate_id == evidence.selected_candidate_id


def test_selection_evidence_rejects_modified_selected_candidate_or_digest():
    plan = make_plan()
    candidate = _candidate(plan, "alpha", "no-signal", NoSignalStrategy)
    evidence = build_selection_evidence(
        plan,
        development_split_sha256=plan.development_split_sha256,
        rule=_rule(),
        candidates=(candidate,),
    )
    altered = replace(evidence, selected_candidate_id="other")
    with pytest.raises(SelectionEvidenceError, match="alterada|reproducible"):
        validate_selection_evidence(
            altered, plan, development_split_sha256=plan.development_split_sha256
        )


def test_selection_evidence_rejects_unverifiable_candidate_count():
    plan = make_plan()
    candidate = _candidate(
        plan, "alpha", "no-signal", NoSignalStrategy, configuration_count=2
    )
    with pytest.raises(SelectionEvidenceError, match="evaluación individual"):
        build_selection_evidence(
            plan,
            development_split_sha256=plan.development_split_sha256,
            rule=_rule(),
            candidates=(candidate,),
        )


def test_selection_evidence_rejects_duplicate_candidate_ids():
    plan = make_plan()
    candidate = _candidate(plan, "alpha", "no-signal", NoSignalStrategy)
    with pytest.raises(SelectionEvidenceError, match="candidate_id duplicado"):
        build_selection_evidence(
            plan,
            development_split_sha256=plan.development_split_sha256,
            rule=_rule(),
            candidates=(candidate, candidate),
        )


def test_selection_evidence_rejects_split_not_bound_to_plan():
    plan = make_plan()
    candidate = _candidate(plan, "alpha", "no-signal", NoSignalStrategy)
    with pytest.raises(SelectionEvidenceError, match="split autenticado"):
        build_selection_evidence(
            plan,
            development_split_sha256="f" * 64,
            rule=_rule(),
            candidates=(candidate,),
        )



def test_selection_evidence_round_trips_complete_canonical_document():
    import json

    plan = make_plan()
    candidates = (
        _candidate(plan, "zeta", "no-signal", NoSignalStrategy),
        _candidate(plan, "alpha", "alternating", lambda: AlternatingStrategy([])),
    )
    evidence = build_selection_evidence(
        plan,
        development_split_sha256=plan.development_split_sha256,
        rule=_rule(),
        candidates=candidates,
    )

    document = serialize_selection_evidence(
        evidence, plan, development_split_sha256=plan.development_split_sha256
    )
    restored = deserialize_selection_evidence(
        document, plan, development_split_sha256=plan.development_split_sha256
    )

    assert restored == evidence
    assert serialize_selection_evidence(
        restored, plan, development_split_sha256=plan.development_split_sha256
    ) == document
    parsed = json.loads(document)
    assert len(parsed["candidates"]) == 2
    assert all(
        len(candidate["evaluation"]["windows"]) == len(plan.windows)
        for candidate in parsed["candidates"]
    )
    assert all(
        "metrics" in window
        and "sharpe_ratio" in window["metrics"]
        and "profit_factor" in window["metrics"]
        for candidate in parsed["candidates"]
        for window in candidate["evaluation"]["windows"]
    )


def test_selection_evidence_deserializer_rejects_modified_nested_metric():
    import json

    plan = make_plan()
    candidate = _candidate(plan, "alpha", "no-signal", NoSignalStrategy)
    evidence = build_selection_evidence(
        plan,
        development_split_sha256=plan.development_split_sha256,
        rule=_rule(),
        candidates=(candidate,),
    )
    document = serialize_selection_evidence(
        evidence, plan, development_split_sha256=plan.development_split_sha256
    )
    payload = json.loads(document)
    metric = payload["candidates"][0]["evaluation"]["windows"][0]["metrics"]
    metric["observation_count"] += 1
    tampered = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )

    with pytest.raises(SelectionEvidenceError, match="hash|integridad|coincide"):
        deserialize_selection_evidence(
            tampered, plan, development_split_sha256=plan.development_split_sha256
        )


def test_selection_evidence_deserializer_rejects_duplicate_keys_and_unknown_schema():
    plan = make_plan()
    with pytest.raises(SelectionEvidenceError, match="duplicada"):
        deserialize_selection_evidence(
            '{"schema":"selection-evidence-document-v1","schema":"other"}',
            plan,
            development_split_sha256=plan.development_split_sha256,
        )
    with pytest.raises(SelectionEvidenceError, match="no compatible"):
        deserialize_selection_evidence(
            '{"schema":"selection-evidence-document-v2"}',
            plan,
            development_split_sha256=plan.development_split_sha256,
        )
