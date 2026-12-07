from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from app.db.models import PaperCostPolicyModel
from app.db.session import create_database_runtime


@pytest.fixture
def isolated_database(tmp_path):
    runtime = create_database_runtime(
        f"sqlite:///{tmp_path / 'paper-cost-policies.sqlite3'}"
    )
    Base.metadata.create_all(bind=runtime.engine)
    try:
        yield runtime
    finally:
        runtime.dispose()


def _policy(**overrides):
    values = {
        "id": str(uuid4()),
        "symbol": f"TEST{uuid4().hex[:8].upper()}USDT",
        "quote_currency": "USDT",
        "version": 1,
        "fee_rate": Decimal("0.0010000000"),
        "slippage_buffer_rate": Decimal("0.0020000000"),
        "status": "DRAFT",
        "created_at": datetime.now(timezone.utc),
        "approved_at": None,
    }
    values.update(overrides)
    return PaperCostPolicyModel(**values)


def test_cost_policy_is_versioned_and_draft_by_default(isolated_database):
    policy = _policy(status="DRAFT")
    with isolated_database.session_factory.begin() as session:
        session.add(policy)
        session.flush()
        saved = session.scalar(
            select(PaperCostPolicyModel).where(PaperCostPolicyModel.id == policy.id)
        )
        assert saved is not None
        assert saved.status == "DRAFT"
        assert saved.approved_at is None
        assert saved.fee_rate == Decimal("0.0010000000")


@pytest.mark.parametrize(
    "overrides",
    [
        {"version": 0},
        {"fee_rate": Decimal("-0.0001")},
        {"fee_rate": Decimal("1")},
        {"slippage_buffer_rate": Decimal("-0.0001")},
        {"slippage_buffer_rate": Decimal("1")},
        {"status": "ACTIVE"},
        {"status": "APPROVED", "approved_at": None},
        {"status": "DRAFT", "approved_at": datetime.now(timezone.utc)},
    ],
)
def test_cost_policy_rejects_invalid_values(overrides, isolated_database):
    with pytest.raises(IntegrityError):
        with isolated_database.session_factory.begin() as session:
            session.add(_policy(**overrides))
            session.flush()


def test_cost_policy_rejects_duplicate_symbol_version(isolated_database):
    symbol = f"DUPE{uuid4().hex[:8].upper()}USDT"
    with isolated_database.session_factory.begin() as session:
        session.add(_policy(symbol=symbol, version=1))
    with pytest.raises(IntegrityError):
        with isolated_database.session_factory.begin() as session:
            session.add(_policy(symbol=symbol, version=1))
            session.flush()
