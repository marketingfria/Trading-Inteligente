from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.base import Base
from app.db.models import PaperCostPolicyModel
from app.db.session import SessionLocal, engine


@pytest.fixture(autouse=True)
def create_policy_table():
    Base.metadata.create_all(bind=engine)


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


def test_cost_policy_is_versioned_and_draft_by_default():
    policy = _policy(status="DRAFT")
    with SessionLocal.begin() as session:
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
def test_cost_policy_rejects_invalid_values(overrides):
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as session:
            session.add(_policy(**overrides))
            session.flush()


def test_cost_policy_rejects_duplicate_symbol_version():
    symbol = f"DUPE{uuid4().hex[:8].upper()}USDT"
    with SessionLocal.begin() as session:
        session.add(_policy(symbol=symbol, version=1))
    with pytest.raises(IntegrityError):
        with SessionLocal.begin() as session:
            session.add(_policy(symbol=symbol, version=1))
            session.flush()
