"""Auditable validation gate for captured Binance PERCENT_PRICE rules.

The network lookup runs before opening a database transaction. A successful,
fresh reference is persisted as immutable evidence before the rule transitions
from PENDING to VALIDATED. This service never approves a rule or evaluates an order.
"""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import PaperTradingRuleModel, PercentPriceRuleValidationModel
from app.services.paper_trading_rule_approval_service import (
    PaperTradingRuleApprovalService,
    TradingRuleSnapshot,
)
from app.services.percent_price_evaluator import PercentPriceEvaluator
from app.services.percent_price_reference_selector import (
    PercentPriceReferenceSelector,
)


class PercentPriceRuleValidationError(Exception):
    """The rule or its selected reference cannot be safely validated."""


class PercentPriceRuleValidationService:
    """Validate PERCENT_PRICE parameters and record one immutable source snapshot."""

    def __init__(
        self,
        *,
        selector: PercentPriceReferenceSelector | None = None,
        evaluator: PercentPriceEvaluator | None = None,
        session_factory: sessionmaker[Session],
        max_rule_age: timedelta = timedelta(hours=24),
    ) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para validar reglas PERCENT_PRICE.")
        if max_rule_age <= timedelta(0):
            raise ValueError("La antigüedad máxima de la regla debe ser positiva.")
        self._selector = selector or PercentPriceReferenceSelector()
        self._evaluator = evaluator or PercentPriceEvaluator()
        self._session_factory = session_factory
        self._max_rule_age = max_rule_age

    def validate(
        self, rule_id: UUID, *, now: datetime | None = None
    ) -> dict:
        evaluated_at = self._utc(now or datetime.now(timezone.utc))

        # Read a detached immutable snapshot; never hold DB locks during HTTP calls.
        with self._session_factory() as session:
            row = session.get(PaperTradingRuleModel, str(rule_id))
            if row is None:
                raise PercentPriceRuleValidationError("RULE_NOT_FOUND")
            snapshot = PaperTradingRuleApprovalService._snapshot(row)
            prior = session.scalar(
                select(PercentPriceRuleValidationModel).where(
                    PercentPriceRuleValidationModel.rule_id == str(rule_id),
                    PercentPriceRuleValidationModel.rule_version == row.version,
                )
            )
            if snapshot.validation_status == "VALIDATED" and prior is not None:
                return self._payload(prior)
            if snapshot.status != "DRAFT" or snapshot.validation_status != "PENDING":
                raise PercentPriceRuleValidationError("RULE_NOT_PENDING_DRAFT")
            self._validate_parameters(snapshot)
            captured_at = self._utc(snapshot.captured_at)
            rule_age = evaluated_at - captured_at
            if rule_age < timedelta(seconds=-2) or rule_age > self._max_rule_age:
                raise PercentPriceRuleValidationError("RULE_CAPTURE_STALE_OR_FUTURE")

        # Public, read-only Binance lookup happens outside the transaction.
        try:
            reference = self._selector.get_reference(
                snapshot.symbol,
                avg_price_mins=snapshot.percent_price_avg_price_mins,
            )
        except Exception as exc:
            raise PercentPriceRuleValidationError("REFERENCE_SELECTION_FAILED") from exc

        candidate = replace(snapshot, status="APPROVED", validation_status="VALIDATED")
        result = self._evaluator.evaluate(
            rule=candidate,
            reference=reference,
            order_price=reference.price,
            now=evaluated_at,
        )
        if not result.accepted:
            raise PercentPriceRuleValidationError(result.reason)

        evidence_id = str(uuid4())
        try:
            with self._session_factory.begin() as session:
                target = session.scalar(
                    select(PaperTradingRuleModel)
                    .where(PaperTradingRuleModel.id == str(rule_id))
                    .with_for_update()
                )
                if target is None:
                    raise PercentPriceRuleValidationError("RULE_NOT_FOUND")
                if target.validation_status == "VALIDATED":
                    prior = session.scalar(
                        select(PercentPriceRuleValidationModel).where(
                            PercentPriceRuleValidationModel.rule_id == target.id,
                            PercentPriceRuleValidationModel.rule_version == target.version,
                        )
                    )
                    if prior is not None:
                        return self._payload(prior)
                if (
                    target.status != "DRAFT"
                    or target.validation_status != "PENDING"
                    or target.version != snapshot.version
                    or target.symbol != snapshot.symbol
                    or target.percent_price_multiplier_up != snapshot.percent_price_multiplier_up
                    or target.percent_price_multiplier_down != snapshot.percent_price_multiplier_down
                    or target.percent_price_avg_price_mins != snapshot.percent_price_avg_price_mins
                ):
                    raise PercentPriceRuleValidationError("RULE_CHANGED_DURING_VALIDATION")

                evidence = PercentPriceRuleValidationModel(
                    id=evidence_id,
                    rule_id=target.id,
                    rule_version=target.version,
                    symbol=target.symbol,
                    source=reference.source,
                    interval_minutes=reference.interval_minutes,
                    reference_price=reference.price,
                    source_timestamp=self._utc(reference.source_timestamp),
                    received_at=self._utc(reference.received_at),
                    evaluated_at=evaluated_at,
                    metadata_snapshot=dict(reference.metadata),
                    created_at=evaluated_at,
                )
                session.add(evidence)
                session.flush()
                target.validation_status = "VALIDATED"
                session.flush()
                return self._payload(evidence)
        except IntegrityError as exc:
            # Concurrent validation: return the already committed evidence only
            # if it belongs to the exact same immutable rule version.
            with self._session_factory() as session:
                prior = session.scalar(
                    select(PercentPriceRuleValidationModel).where(
                        PercentPriceRuleValidationModel.rule_id == str(rule_id),
                        PercentPriceRuleValidationModel.rule_version == snapshot.version,
                    )
                )
                if prior is not None:
                    return self._payload(prior)
            raise PercentPriceRuleValidationError("VALIDATION_EVIDENCE_CONFLICT") from exc

    @staticmethod
    def _validate_parameters(rule: TradingRuleSnapshot) -> None:
        up = rule.percent_price_multiplier_up
        down = rule.percent_price_multiplier_down
        interval = rule.percent_price_avg_price_mins
        if (
            not isinstance(up, Decimal)
            or not up.is_finite()
            or not isinstance(down, Decimal)
            or not down.is_finite()
            or down <= 0
            or up <= 0
            or down > Decimal("1")
            or up < Decimal("1")
            or down > up
            or isinstance(interval, bool)
            or not isinstance(interval, int)
            or interval < 0
        ):
            raise PercentPriceRuleValidationError("RULE_PARAMETERS_INVALID")

    @staticmethod
    def _payload(evidence: PercentPriceRuleValidationModel) -> dict:
        return {
            "validation_id": evidence.id,
            "rule_id": evidence.rule_id,
            "rule_version": evidence.rule_version,
            "symbol": evidence.symbol,
            "source": evidence.source,
            "interval_minutes": evidence.interval_minutes,
            "reference_price": str(evidence.reference_price),
            "source_timestamp": evidence.source_timestamp.isoformat(),
            "received_at": evidence.received_at.isoformat(),
            "evaluated_at": evidence.evaluated_at.isoformat(),
            "metadata": evidence.metadata_snapshot,
            "validation_status": "VALIDATED",
        }

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if not isinstance(value, datetime):
            raise PercentPriceRuleValidationError("TIMESTAMP_INVALID")
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

