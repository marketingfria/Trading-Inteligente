from dataclasses import replace
from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from app.db.models import PaperTradingRuleModel, PaperOrderModel
from app.db.session import DATABASE_URL, create_database_runtime
from app.services.paper_trading_rule_approval_service import (
    PaperTradingRuleApprovalService,
    TradingRuleInputError,
    TradingRuleStateError,
)
from app.services.paper_trading_rule_validator import (
    TradingRulePriceTickError,
    TradingRulePriceBoundsError,
    TradingRuleQuantityBoundsError,
    TradingRuleQuantityStepError,
    TradingRuleMinimumNotionalError,
    TradingRulePercentPriceNotIntegratedError,
    TradingRuleValidationError,
    PaperTradingRuleValidator,
)


@pytest.fixture
def isolated_database(tmp_path):
    runtime = create_database_runtime(
        f"sqlite:///{tmp_path / 'paper-trading-rules.sqlite3'}"
    )
    Base.metadata.create_all(bind=runtime.engine)
    try:
        yield runtime
    finally:
        runtime.dispose()


@pytest.fixture
def postgres_concurrency_database():
    if not DATABASE_URL.startswith("postgresql"):
        pytest.skip("La concurrencia con bloqueos de fila requiere PostgreSQL.")
    admin_engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    schema = f"test_rule_race_{uuid4().hex}"
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    runtime = create_database_runtime(DATABASE_URL)

    def _set_test_search_path(dbapi_connection, *_connection_info):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute(f'SET search_path TO "{schema}"')
        finally:
            cursor.close()

    event.listen(runtime.engine, "connect", _set_test_search_path)
    event.listen(runtime.engine, "checkout", _set_test_search_path)
    try:
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.set_main_option(
            "script_location",
            str(Path(__file__).resolve().parents[1] / "alembic"),
        )
        with runtime.engine.begin() as connection:
            config.attributes["connection"] = connection
            config.attributes["version_table_schema"] = schema
            command.upgrade(config, "head")
        yield runtime
    finally:
        runtime.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        admin_engine.dispose()


def _draft(service=None, *, session_factory=None, **overrides):
    if service is None:
        if session_factory is None:
            raise ValueError("session_factory is required for isolated rule tests")
        service = PaperTradingRuleApprovalService(session_factory)
    values = {
        "symbol": f"TEST{uuid4().hex[:8].upper()}USDT",
        "quote_currency": "USDT",
        "base_asset": "TESTBASE",
        "provider": "TEST_FIXTURE",
        "source_reference": "https://example.invalid/test-fixture",
        "captured_at": datetime.now(timezone.utc),
        "tick_size": Decimal("0.01"),
        "min_price": Decimal("0.01"),
        "max_price": Decimal("1000000"),
        "step_size": Decimal("0.001"),
        "min_quantity": Decimal("0.001"),
        "max_quantity": Decimal("10"),
        "min_notional": Decimal("5"),
        "validation_status": "VALIDATED",
    }
    values.update(overrides)
    return service.create_draft(**values)


def _order(symbol, *, quantity=Decimal("0.100"), price=Decimal("100.00")):
    return PaperOrderModel(
        id=str(uuid4()),
        portfolio_id=str(uuid4()),
        symbol=symbol,
        side="LONG",
        trade_action="BUY",
        order_type="LIMIT",
        quantity=quantity,
        limit_price=price,
        stop_price=Decimal("90"),
        status="AWAITING_PRICE",
        idempotency_key=f"test-{uuid4()}",
        created_at=datetime.now(timezone.utc),
    )


def test_rule_service_requires_explicit_session_factory():
    with pytest.raises(ValueError, match="fábrica de sesiones"):
        PaperTradingRuleApprovalService(None)

def test_rule_draft_is_not_approved_and_versions_are_incremented(isolated_database):
    service = PaperTradingRuleApprovalService(isolated_database.session_factory)
    symbol = f"VERSION{uuid4().hex[:8].upper()}USDT"
    first = _draft(service, symbol=symbol)
    second = _draft(service, symbol=symbol)

    assert first.status == "DRAFT"
    assert first.approved_at is None
    assert first.version == 1
    assert second.version == 2
    assert service.get_approved(symbol=symbol) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"tick_size": Decimal("0")},
        {"step_size": Decimal("-0.01")},
        {"min_quantity": Decimal("0")},
        {"max_quantity": Decimal("0.0001")},
        {"min_notional": Decimal("0")},
        {"tick_size": Decimal("NaN")},
        {"tick_size": Decimal("10000000000000000")},
        {"step_size": Decimal("Infinity")},
        {"provider": ""},
        {"source_reference": ""},
        {"quote_currency": "BTC"},
        {"base_asset": None},
        {"base_asset": ""},
        {"base_asset": "usdt"},
        {"base_asset": "BASE ASSET"},
    ],
)
def test_rule_draft_rejects_invalid_or_unverifiable_inputs(overrides, isolated_database):
    with pytest.raises(TradingRuleInputError):
        _draft(session_factory=isolated_database.session_factory, **overrides)


def test_rule_approval_fails_closed_when_validation_is_pending(isolated_database):
    service = PaperTradingRuleApprovalService(isolated_database.session_factory)
    draft = _draft(service, validation_status="PENDING")
    with pytest.raises(TradingRuleStateError, match="validación pendiente"):
        service.approve(
            draft.id, approved_by="operator", approval_reason="Should be blocked"
        )


def test_rule_approval_retires_previous_version_without_rewriting_filters(isolated_database):
    service = PaperTradingRuleApprovalService(isolated_database.session_factory)
    symbol = f"APPROVE{uuid4().hex[:8].upper()}USDT"
    first = _draft(service, symbol=symbol)
    approved_first = service.approve(
        first.id, approved_by="test-operator", approval_reason="Verified source fixture"
    )
    second = _draft(service, symbol=symbol, tick_size=Decimal("0.05"))
    approved_second = service.approve(
        second.id, approved_by="test-operator", approval_reason="New verified source fixture"
    )

    assert approved_first.status == "APPROVED"
    assert approved_second.status == "APPROVED"
    assert approved_second.version == 2
    with isolated_database.session_factory() as session:
        saved_first = session.get(PaperTradingRuleModel, str(first.id))
        assert saved_first.status == "RETIRED"
        assert saved_first.tick_size == Decimal("0.01000000")
        assert session.scalar(
            select(PaperTradingRuleModel).where(
                PaperTradingRuleModel.symbol == symbol,
                PaperTradingRuleModel.status == "APPROVED",
            )
        ).id == str(second.id)


def test_database_rejects_duplicate_approved_market_rule(isolated_database):
    symbol = f"UNIQUE{uuid4().hex[:8].upper()}USDT"
    service = PaperTradingRuleApprovalService(isolated_database.session_factory)
    first = _draft(service, symbol=symbol)
    second = _draft(service, symbol=symbol)
    service.approve(first.id, approved_by="operator", approval_reason="Test approval")

    with pytest.raises(IntegrityError):
        with isolated_database.session_factory.begin() as session:
            row = session.get(PaperTradingRuleModel, str(second.id))
            row.status = "APPROVED"
            row.approved_at = datetime.now(timezone.utc)
            row.approved_by = "operator"
            row.approval_reason = "Invalid direct approval"
            session.flush()


def test_validator_fails_closed_for_legacy_rule_without_base_asset(isolated_database):
    rule = _draft(session_factory=isolated_database.session_factory)
    legacy_snapshot = replace(
        rule, status="APPROVED", validation_status="VALIDATED", base_asset=None
    )
    order = _order(legacy_snapshot.symbol)

    from app.services.paper_trading_rule_validator import TradingRuleValidationError

    with pytest.raises(TradingRuleValidationError):
        PaperTradingRuleValidator().validate(order, legacy_snapshot)


def test_validator_accepts_exact_decimal_boundaries(isolated_database):
    rule = _draft(
        session_factory=isolated_database.session_factory,
        symbol=f"VALID{uuid4().hex[:8].upper()}USDT",
        min_quantity=Decimal("0.100"),
        max_quantity=Decimal("1.000"),
        min_notional=Decimal("10"),
    )
    approved = PaperTradingRuleApprovalService(isolated_database.session_factory).approve(
        rule.id, approved_by="operator", approval_reason="Fixture only"
    )
    order = _order(approved.symbol, quantity=Decimal("0.100"), price=Decimal("100.00"))

    result = PaperTradingRuleValidator().validate(order, approved)
    assert result.notional == Decimal("10.00000")
    assert result.base_asset == "TESTBASE"
    assert result.quote_asset == "USDT"
    assert result.rule_version == 1
    assert result.limit_price == Decimal("100.00")


@pytest.mark.parametrize(
    ("quantity", "price", "error"),
    [
        (Decimal("0.1005"), Decimal("100.00"), TradingRuleQuantityStepError),
        (Decimal("0.100"), Decimal("100.005"), None),
        (Decimal("0.050"), Decimal("100.00"), TradingRuleQuantityBoundsError),
        (Decimal("2.000"), Decimal("100.00"), TradingRuleQuantityBoundsError),
        (Decimal("0.100"), Decimal("10.00"), TradingRuleMinimumNotionalError),
    ],
)
def test_validator_rejects_market_filter_violations(quantity, price, error, isolated_database):
    rule = _draft(
        session_factory=isolated_database.session_factory,
        symbol=f"FILTER{uuid4().hex[:8].upper()}USDT",
        min_quantity=Decimal("0.100"),
        max_quantity=Decimal("1.000"),
        min_notional=(
            Decimal("20") if error is TradingRuleMinimumNotionalError else Decimal("5")
        ),
    )
    approved = PaperTradingRuleApprovalService(isolated_database.session_factory).approve(
        rule.id, approved_by="operator", approval_reason="Fixture only"
    )
    order = _order(approved.symbol, quantity=quantity, price=price)

    expected = TradingRulePriceTickError if error is None else error
    with pytest.raises(expected):
        PaperTradingRuleValidator().validate(order, approved)



def test_percent_price_rule_forces_pending_even_when_caller_requests_validated(isolated_database):
    service = PaperTradingRuleApprovalService(isolated_database.session_factory)
    draft = _draft(
        service,
        symbol=f"PCTPENDING{uuid4().hex[:8].upper()}USDT",
        percent_price_multiplier_up=Decimal("1.05"),
        percent_price_multiplier_down=Decimal("0.95"),
        percent_price_avg_price_mins=5,
        validation_status="VALIDATED",
    )

    assert draft.percent_price_multiplier_up == Decimal("1.05")
    assert draft.percent_price_multiplier_down == Decimal("0.95")
    assert draft.percent_price_avg_price_mins == 5
    assert draft.validation_status == "PENDING"
    assert draft.status == "DRAFT"


def test_percent_price_rule_cannot_be_approved_before_dynamic_evaluation_is_ready(isolated_database):
    service = PaperTradingRuleApprovalService(isolated_database.session_factory)
    draft = _draft(
        service,
        symbol=f"PCTBLOCK{uuid4().hex[:8].upper()}USDT",
        percent_price_multiplier_up=Decimal("1.10"),
        percent_price_multiplier_down=Decimal("0.90"),
        percent_price_avg_price_mins=0,
        validation_status="VALIDATED",
    )

    with pytest.raises(TradingRuleStateError, match="validación pendiente"):
        service.approve(
            draft.id,
            approved_by="test-operator",
            approval_reason="Must remain blocked until integrated evaluation",
        )

    assert service.get_approved(symbol=draft.symbol) is None



def test_percent_price_rule_remains_blocked_from_reservation_validation(isolated_database):
    draft = _draft(
        session_factory=isolated_database.session_factory,
        symbol=f"PCTRESERVE{uuid4().hex[:8].upper()}USDT",
        percent_price_multiplier_up=Decimal("1.05"),
        percent_price_multiplier_down=Decimal("0.95"),
        percent_price_avg_price_mins=5,
    )
    validated_approved_snapshot = replace(
        draft, status="APPROVED", validation_status="VALIDATED"
    )
    order = _order(draft.symbol)

    with pytest.raises(TradingRulePercentPriceNotIntegratedError):
        PaperTradingRuleValidator().validate(order, validated_approved_snapshot)


def test_concurrent_rule_approvals_leave_exactly_one_approved_rule(postgres_concurrency_database):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.services.paper_trading_rule_approval_service import (
        TradingRuleApprovalConflictError,
    )

    symbol = f"RACE{uuid4().hex[:8].upper()}USDT"
    service = PaperTradingRuleApprovalService(postgres_concurrency_database.session_factory)
    first = _draft(service, symbol=symbol)
    second = _draft(service, symbol=symbol)

    # Diagnostic guard: prove that migrations and worker sessions see the same
    # temporary PostgreSQL schema and that the partial unique index is present.
    with postgres_concurrency_database.session_factory() as diagnostic_session:
        diagnostic = diagnostic_session.execute(text("""
            SELECT current_schema() AS current_schema,
                   current_schemas(true) AS current_schemas,
                   current_setting('search_path') AS search_path,
                   current_database() AS current_database,
                   to_regclass('paper_trading_rules')::text AS rules_table,
                   (SELECT schemaname || '.' || indexname || ': ' || indexdef
                      FROM pg_indexes
                     WHERE tablename = 'paper_trading_rules'
                       AND indexname = 'uq_paper_trading_rules_one_approved_per_market'
                     LIMIT 1) AS approval_index
        """)).mappings().one()
        diagnostic = dict(diagnostic)
        diagnostic["dialect"] = diagnostic_session.get_bind().dialect.name
    assert diagnostic["dialect"] == "postgresql", diagnostic
    assert diagnostic["rules_table"] is not None, diagnostic
    assert diagnostic["approval_index"] is not None, diagnostic
    barrier = Barrier(2)

    def approve(rule_id, reason):
        barrier.wait(timeout=10)
        return PaperTradingRuleApprovalService(postgres_concurrency_database.session_factory).approve(
            rule_id,
            approved_by="concurrency-test",
            approval_reason=reason,
        )

    outcomes = []
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [
            executor.submit(approve, first.id, "Concurrent approval A"),
            executor.submit(approve, second.id, "Concurrent approval B"),
        ]
        for future in futures:
            try:
                outcomes.append(("APPROVED", future.result(timeout=20)))
            except TradingRuleApprovalConflictError as exc:
                outcomes.append(("CONFLICT", exc))

    # The market lock serializes approvals. Both calls may succeed in order:
    # the later approval retires the earlier one. The invariant is one final
    # APPROVED rule, not exactly one successful API call.
    assert [kind for kind, _ in outcomes].count("APPROVED") == 2
    assert [kind for kind, _ in outcomes].count("CONFLICT") == 0
    with postgres_concurrency_database.session_factory() as session:
        market_rules = session.scalars(
            select(PaperTradingRuleModel).where(
                PaperTradingRuleModel.symbol == symbol,
                PaperTradingRuleModel.quote_currency == "USDT",
            )
        ).all()
        approved = [rule for rule in market_rules if rule.status == "APPROVED"]
        retired = [rule for rule in market_rules if rule.status == "RETIRED"]
        assert len(approved) == 1
        assert len(retired) == 1



@pytest.mark.parametrize(
    ("price", "min_price", "max_price"),
    [
        (Decimal("0.99"), Decimal("1.00"), Decimal("1000")),
        (Decimal("1000.01"), Decimal("1.00"), Decimal("1000")),
    ],
)
def test_validator_rejects_price_outside_price_filter_bounds(price, min_price, max_price, isolated_database):
    rule = _draft(
        session_factory=isolated_database.session_factory,
        symbol=f"PRICEBOUND{uuid4().hex[:8].upper()}USDT",
        min_price=min_price,
        max_price=max_price,
    )
    approved = PaperTradingRuleApprovalService(isolated_database.session_factory).approve(
        rule.id, approved_by="operator", approval_reason="Verified fixture"
    )
    order = _order(approved.symbol, price=price)
    with pytest.raises(TradingRulePriceBoundsError):
        PaperTradingRuleValidator().validate(order, approved)


def test_validator_respects_zero_as_disabled_price_filter_bound(isolated_database):
    rule = _draft(
        session_factory=isolated_database.session_factory,
        symbol=f"PRICEDISABLED{uuid4().hex[:8].upper()}USDT",
        min_price=Decimal("0"),
        max_price=Decimal("0"),
    )
    approved = PaperTradingRuleApprovalService(isolated_database.session_factory).approve(
        rule.id, approved_by="operator", approval_reason="Disabled bounds fixture"
    )
    order = _order(approved.symbol, price=Decimal("100.00"))
    assert PaperTradingRuleValidator().validate(order, approved).limit_price == Decimal("100.00")


def test_validator_fails_closed_for_legacy_rule_without_price_filter_bounds(isolated_database):
    rule = _draft(session_factory=isolated_database.session_factory)
    legacy_snapshot = replace(
        rule, status="APPROVED", validation_status="VALIDATED",
        min_price=None, max_price=None,
    )
    with pytest.raises(TradingRulePriceBoundsError):
        PaperTradingRuleValidator().validate(_order(legacy_snapshot.symbol), legacy_snapshot)


def test_validator_rejects_sell_even_when_rule_is_approved(isolated_database):
    rule = _draft(session_factory=isolated_database.session_factory)
    approved = PaperTradingRuleApprovalService(isolated_database.session_factory).approve(
        rule.id, approved_by="operator", approval_reason="Fixture only"
    )
    order = _order(approved.symbol)
    order.trade_action = "SELL"

    with pytest.raises(TradingRuleValidationError):
        PaperTradingRuleValidator().validate(order, approved)


def test_rule_draft_rejects_naive_capture_timestamp(isolated_database):
    with pytest.raises(TradingRuleInputError, match="zona horaria"):
        _draft(
            session_factory=isolated_database.session_factory,
            captured_at=datetime(2026, 12, 11, 12, 0, 0),
        )


def test_rule_approval_rejects_naive_approval_timestamp(isolated_database):
    service = PaperTradingRuleApprovalService(isolated_database.session_factory)
    draft = _draft(service)
    with pytest.raises(TradingRuleInputError, match="zona horaria"):
        service.approve(
            draft.id,
            approved_by="operator",
            approval_reason="Fixture only",
            now=datetime(2026, 12, 11, 12, 0, 0),
        )
