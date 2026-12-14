"""Pure, fail-closed readiness contract for informational PAPER evaluation.

This first slice reports whether the required persisted domains are ready.
It does not price, size, authorize, reserve, match, mutate orders, or create fills.
"""
from __future__ import annotations

from dataclasses import dataclass, field


_ORDER_STATUSES = frozenset({
    "AWAITING_PRICE", "OPEN", "PARTIALLY_FILLED", "FILLED",
    "CANCELLED", "EXPIRED", "REJECTED",
})

_BLOCKER_ORDER = (
    ("feed_ready", "WAITING_FOR_FEED"),
    ("quote_fresh", "WAITING_FOR_PRICE"),
    ("risk_policy_approved", "BLOCKED_RISK_POLICY"),
    ("cost_policy_approved", "BLOCKED_COST_POLICY"),
    ("market_rules_approved", "BLOCKED_MARKET_RULES"),
    ("accounting_ready", "BLOCKED_ACCOUNTING"),
)


@dataclass(frozen=True, slots=True)
class PaperEvaluationFacts:
    """Read-only facts derived from one validated snapshot.

    The caller must not construct these facts from request-supplied prices,
    balances, costs, or policy values. Every readiness flag is explicit so
    missing evidence cannot be silently interpreted as approval.
    """

    order_status: str
    feed_ready: bool
    quote_fresh: bool
    risk_policy_approved: bool
    cost_policy_approved: bool
    market_rules_approved: bool
    accounting_ready: bool

    def __post_init__(self) -> None:
        if self.order_status not in _ORDER_STATUSES:
            raise ValueError("Estado de orden PAPER desconocido.")
        for name, value in (
            ("feed_ready", self.feed_ready),
            ("quote_fresh", self.quote_fresh),
            ("risk_policy_approved", self.risk_policy_approved),
            ("cost_policy_approved", self.cost_policy_approved),
            ("market_rules_approved", self.market_rules_approved),
            ("accounting_ready", self.accounting_ready),
        ):
            if not isinstance(value, bool):
                raise TypeError(f"{name} debe ser booleano explícito.")


@dataclass(frozen=True, slots=True)
class PaperEvaluationResult:
    """Non-authorizing result; no field represents permission to execute."""

    status: str
    blockers: tuple[str, ...]
    informational_only: bool = field(default=True, init=False)
    execution_authorized: bool = field(default=False, init=False)
    reservation_created: bool = field(default=False, init=False)
    fill_created: bool = field(default=False, init=False)
    order_mutated: bool = field(default=False, init=False)


def evaluate_paper_readiness(facts: PaperEvaluationFacts) -> PaperEvaluationResult:
    """Return a deterministic readiness report without side effects.

    A cancelled order is reported as cancelled. Any order state other than
    AWAITING_PRICE is blocked. If all prerequisites appear ready, the result
    remains BLOCKED_EXECUTION_NOT_IMPLEMENTED until a separately reviewed
    execution design and accounting implementation exist.
    """
    if not isinstance(facts, PaperEvaluationFacts):
        raise TypeError("facts debe ser PaperEvaluationFacts.")

    if facts.order_status == "CANCELLED":
        return PaperEvaluationResult("CANCELLED", ("ORDER_CANCELLED",))

    if facts.order_status != "AWAITING_PRICE":
        return PaperEvaluationResult("BLOCKED_ORDER", ("ORDER_NOT_AWAITING_PRICE",))

    blockers = tuple(
        reason for field, reason in _BLOCKER_ORDER
        if not getattr(facts, field)
    )
    if blockers:
        return PaperEvaluationResult(blockers[0], blockers)

    return PaperEvaluationResult(
        "BLOCKED_EXECUTION_NOT_IMPLEMENTED",
        ("PAPER_EXECUTION_NOT_IMPLEMENTED",),
    )
