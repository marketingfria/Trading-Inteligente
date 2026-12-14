from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select, func, create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.models import PaperTradingRuleModel, PercentPriceRuleValidationModel
from app.services.paper_trading_rule_approval_service import PaperTradingRuleApprovalService
from app.services.percent_price_reference_selector import PercentPriceReferenceSnapshot
from app.services.percent_price_rule_validation_service import (
    PercentPriceRuleValidationError,
    PercentPriceRuleValidationService,
)


class FakeReferenceSelector:
    def __init__(self, snapshot=None, error=None):
        self.snapshot = snapshot
        self.error = error
        self.calls = 0

    def get_reference(self, symbol, *, avg_price_mins):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.snapshot


@pytest.fixture
def validation_context():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    symbol = "VALIDATEUSDT"
    rule_service = PaperTradingRuleApprovalService(factory)
    rule = rule_service.create_draft(
        symbol=symbol,
        quote_currency="USDT",
        base_asset="VALIDATE",
        provider="BINANCE_SPOT",
        source_reference="https://api.binance.com/api/v3/exchangeInfo",
        captured_at=now - timedelta(minutes=1),
        tick_size=Decimal("0.01"),
        min_price=Decimal("0.01"),
        max_price=Decimal("1000000"),
        step_size=Decimal("0.001"),
        min_quantity=Decimal("0.001"),
        max_quantity=Decimal("10"),
        min_notional=Decimal("5"),
        percent_price_multiplier_up=Decimal("1.05"),
        percent_price_multiplier_down=Decimal("0.95"),
        percent_price_avg_price_mins=5,
        validation_status="VALIDATED",
    )
    reference = PercentPriceReferenceSnapshot(
        symbol=symbol,
        price=Decimal("100"),
        source="BINANCE_REFERENCE_PRICE",
        interval_minutes=None,
        source_timestamp=now,
        received_at=now,
        metadata={"calculation_type": "ARITHMETIC_MEAN"},
    )
    selector = FakeReferenceSelector(reference)
    service = PercentPriceRuleValidationService(
        selector=selector,
        session_factory=factory,
    )
    yield engine, factory, now, rule, selector, service
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_percent_price_validation_requires_explicit_session_factory():
    with pytest.raises(ValueError, match="fábrica de sesiones"):
        PercentPriceRuleValidationService(session_factory=None)

def test_validates_pending_rule_and_persists_immutable_reference_evidence(validation_context):
    engine, factory, now, rule, selector, service = validation_context

    result = service.validate(rule.id, now=now)

    assert result["validation_status"] == "VALIDATED"
    assert result["source"] == "BINANCE_REFERENCE_PRICE"
    assert Decimal(result["reference_price"]) == Decimal("100")
    assert selector.calls == 1
    with factory() as session:
        saved_rule = session.get(PaperTradingRuleModel, str(rule.id))
        evidence = session.scalar(select(PercentPriceRuleValidationModel))
        assert saved_rule.validation_status == "VALIDATED"
        assert saved_rule.status == "DRAFT"
        assert evidence.rule_version == rule.version
        assert evidence.symbol == rule.symbol
        assert evidence.metadata_snapshot == {"calculation_type": "ARITHMETIC_MEAN"}
        assert session.scalar(select(func.count()).select_from(PercentPriceRuleValidationModel)) == 1


def test_validation_is_idempotent_for_the_same_rule_version(validation_context):
    _, factory, now, rule, selector, service = validation_context

    first = service.validate(rule.id, now=now)
    second = service.validate(rule.id, now=now + timedelta(seconds=1))

    assert first["validation_id"] == second["validation_id"]
    assert selector.calls == 1
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(PercentPriceRuleValidationModel)) == 1


def test_reference_failure_keeps_rule_pending_and_creates_no_evidence(validation_context):
    _, factory, now, rule, selector, service = validation_context
    selector.error = RuntimeError("provider unavailable")

    with pytest.raises(PercentPriceRuleValidationError, match="REFERENCE_SELECTION_FAILED"):
        service.validate(rule.id, now=now)

    with factory() as session:
        saved_rule = session.get(PaperTradingRuleModel, str(rule.id))
        assert saved_rule.validation_status == "PENDING"
        assert session.scalar(select(func.count()).select_from(PercentPriceRuleValidationModel)) == 0


def test_wrong_reference_interval_keeps_rule_pending(validation_context):
    _, factory, now, rule, selector, service = validation_context
    selector.snapshot = PercentPriceReferenceSnapshot(
        symbol=rule.symbol,
        price=Decimal("100"),
        source="BINANCE_AVERAGE_PRICE",
        interval_minutes=4,
        source_timestamp=now,
        received_at=now,
        metadata={},
    )

    with pytest.raises(PercentPriceRuleValidationError, match="REFERENCE_INTERVAL_MISMATCH"):
        service.validate(rule.id, now=now)

    with factory() as session:
        assert session.get(PaperTradingRuleModel, str(rule.id)).validation_status == "PENDING"
        assert session.scalar(select(func.count()).select_from(PercentPriceRuleValidationModel)) == 0


def test_stale_reference_keeps_rule_pending(validation_context):
    _, factory, now, rule, selector, service = validation_context
    selector.snapshot = PercentPriceReferenceSnapshot(
        symbol=rule.symbol,
        price=Decimal("100"),
        source="BINANCE_REFERENCE_PRICE",
        interval_minutes=None,
        source_timestamp=now - timedelta(seconds=11),
        received_at=now,
        metadata={},
    )

    with pytest.raises(PercentPriceRuleValidationError, match="REFERENCE_STALE"):
        service.validate(rule.id, now=now)

    with factory() as session:
        assert session.get(PaperTradingRuleModel, str(rule.id)).validation_status == "PENDING"


@pytest.mark.parametrize(
    ("down", "up"),
    [(Decimal("1.01"), Decimal("1.10")), (Decimal("0.90"), Decimal("0.99"))],
)
def test_invalid_percent_price_band_is_not_validated(validation_context, down, up):
    _, factory, now, rule, selector, _ = validation_context
    with factory.begin() as session:
        row = session.get(PaperTradingRuleModel, str(rule.id))
        row.percent_price_multiplier_down = down
        row.percent_price_multiplier_up = up
    service = PercentPriceRuleValidationService(
        selector=selector,
        session_factory=factory,
    )

    with pytest.raises(PercentPriceRuleValidationError, match="RULE_PARAMETERS_INVALID"):
        service.validate(rule.id, now=now)

    with factory() as session:
        assert session.get(PaperTradingRuleModel, str(rule.id)).validation_status == "PENDING"
