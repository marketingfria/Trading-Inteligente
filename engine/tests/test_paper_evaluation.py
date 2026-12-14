import dataclasses

import pytest

from trading_engine.paper_evaluation import (
    PaperEvaluationFacts,
    PaperEvaluationResult,
    evaluate_paper_readiness,
)


def _facts(**overrides):
    values = {
        "order_status": "AWAITING_PRICE",
        "feed_ready": True,
        "quote_fresh": True,
        "risk_policy_approved": True,
        "cost_policy_approved": True,
        "market_rules_approved": True,
        "accounting_ready": True,
    }
    values.update(overrides)
    return PaperEvaluationFacts(**values)


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("feed_ready", "WAITING_FOR_FEED"),
        ("quote_fresh", "WAITING_FOR_PRICE"),
        ("risk_policy_approved", "BLOCKED_RISK_POLICY"),
        ("cost_policy_approved", "BLOCKED_COST_POLICY"),
        ("market_rules_approved", "BLOCKED_MARKET_RULES"),
        ("accounting_ready", "BLOCKED_ACCOUNTING"),
    ],
)
def test_each_missing_prerequisite_fails_closed(field, expected):
    facts = _facts(**{field: False})

    result = evaluate_paper_readiness(facts)

    assert result.status == expected
    assert expected in result.blockers
    assert result.informational_only is True
    assert result.execution_authorized is False
    assert result.reservation_created is False
    assert result.fill_created is False
    assert result.order_mutated is False


def test_all_missing_prerequisites_are_reported_in_stable_order():
    result = evaluate_paper_readiness(_facts(
        feed_ready=False,
        quote_fresh=False,
        risk_policy_approved=False,
        cost_policy_approved=False,
        market_rules_approved=False,
        accounting_ready=False,
    ))

    assert result.status == "WAITING_FOR_FEED"
    assert result.blockers == (
        "WAITING_FOR_FEED",
        "WAITING_FOR_PRICE",
        "BLOCKED_RISK_POLICY",
        "BLOCKED_COST_POLICY",
        "BLOCKED_MARKET_RULES",
        "BLOCKED_ACCOUNTING",
    )


def test_cancelled_order_is_reported_without_evaluating_other_facts():
    result = evaluate_paper_readiness(_facts(
        order_status="CANCELLED",
        feed_ready=False,
        quote_fresh=False,
        risk_policy_approved=False,
        cost_policy_approved=False,
        market_rules_approved=False,
        accounting_ready=False,
    ))

    assert result.status == "CANCELLED"
    assert result.blockers == ("ORDER_CANCELLED",)


@pytest.mark.parametrize("status", ["OPEN", "PARTIALLY_FILLED", "FILLED", "EXPIRED", "REJECTED"])
def test_non_pending_order_states_are_blocked(status):
    result = evaluate_paper_readiness(_facts(order_status=status))

    assert result.status == "BLOCKED_ORDER"
    assert result.blockers == ("ORDER_NOT_AWAITING_PRICE",)


def test_all_prerequisites_ready_still_does_not_authorize_execution():
    result = evaluate_paper_readiness(_facts())

    assert result == PaperEvaluationResult(
        status="BLOCKED_EXECUTION_NOT_IMPLEMENTED",
        blockers=("PAPER_EXECUTION_NOT_IMPLEMENTED",),
    )
    assert result.execution_authorized is False
    assert result.fill_created is False


def test_facts_are_immutable_and_require_explicit_booleans():
    facts = _facts()

    with pytest.raises(dataclasses.FrozenInstanceError):
        facts.feed_ready = False

    with pytest.raises(TypeError, match="booleano explícito"):
        _facts(feed_ready=1)


def test_unknown_order_state_and_wrong_input_type_are_rejected():
    with pytest.raises(ValueError, match="Estado de orden"):
        _facts(order_status="READY_TO_EXECUTE")

    with pytest.raises(TypeError, match="PaperEvaluationFacts"):
        evaluate_paper_readiness({"order_status": "AWAITING_PRICE"})


def test_result_cannot_be_constructed_with_execution_authority():
    with pytest.raises(TypeError):
        PaperEvaluationResult(
            status="READY",
            blockers=(),
            execution_authorized=True,
        )
