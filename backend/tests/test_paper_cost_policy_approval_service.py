from datetime import datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from app.db.models import PaperCostPolicyModel
from app.db.session import create_database_runtime
from app.services.paper_cost_policy_approval_service import (
    CostPolicyInputError,
    CostPolicyStateError,
    PaperCostPolicyApprovalService,
)


@pytest.fixture
def approval_state(tmp_path):
    runtime = create_database_runtime(
        f"sqlite:///{tmp_path / 'paper-cost-policy-approval.sqlite3'}"
    )
    backend_dir = Path(__file__).resolve().parents[1]
    alembic_config = Config(str(backend_dir / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(backend_dir / "alembic"))
    with runtime.engine.begin() as connection:
        alembic_config.attributes["connection"] = connection
        command.upgrade(alembic_config, 'head')
    try:
        yield runtime.session_factory
    finally:
        runtime.dispose()


def _market():
    return f"TEST{uuid4().hex[:8].upper()}USDT"


def _draft(service, symbol):
    return service.create_draft(
        symbol=symbol,
        quote_currency="USDT",
        fee_rate=Decimal("0.0010000000"),
        slippage_buffer_rate=Decimal("0.0020000000"),
    )


def test_approval_is_audited_and_new_version_retires_previous_one(approval_state):
    service = PaperCostPolicyApprovalService(approval_state)
    symbol = _market()
    first = _draft(service, symbol)

    approved_first = service.approve(
        first.id,
        approved_by="operator-01",
        approval_reason="Initial fee schedule reviewed.",
    )
    assert approved_first.status == "APPROVED"
    assert approved_first.approved_by == "operator-01"
    assert approved_first.approval_reason == "Initial fee schedule reviewed."
    assert approved_first.approved_at is not None

    retried = service.approve(
        first.id,
        approved_by="operator-01",
        approval_reason="Initial fee schedule reviewed.",
    )
    assert retried.id == approved_first.id

    second = _draft(service, symbol)
    assert second.version == 2
    approved_second = service.approve(
        second.id,
        approved_by="operator-02",
        approval_reason="Updated assumptions reviewed.",
    )
    assert approved_second.status == "APPROVED"
    active = service.get_approved(symbol=symbol)
    assert active is not None
    assert active.id == second.id

    with approval_state() as session:
        old = session.scalar(
            select(PaperCostPolicyModel).where(PaperCostPolicyModel.id == str(first.id))
        )
        new = session.scalar(
            select(PaperCostPolicyModel).where(PaperCostPolicyModel.id == str(second.id))
        )
        assert old.status == "RETIRED"
        assert old.approved_by == "operator-01"
        assert new.status == "APPROVED"
        assert new.approved_by == "operator-02"


def test_approved_policy_rates_cannot_be_modified_directly(approval_state):
    service = PaperCostPolicyApprovalService(approval_state)
    draft = _draft(service, _market())
    service.approve(
        draft.id,
        approved_by="operator-immutable",
        approval_reason="Freeze the approved rates.",
    )

    with pytest.raises(DBAPIError):
        with approval_state.begin() as session:
            session.execute(
                update(PaperCostPolicyModel)
                .where(PaperCostPolicyModel.id == str(draft.id))
                .values(fee_rate=Decimal("0.0090000000"))
            )

    with approval_state() as session:
        policy = session.scalar(
            select(PaperCostPolicyModel).where(PaperCostPolicyModel.id == str(draft.id))
        )
        assert policy.fee_rate == Decimal("0.0010000000")
        assert policy.status == "APPROVED"


def test_cost_policy_rows_cannot_be_deleted(approval_state):
    service = PaperCostPolicyApprovalService(approval_state)
    draft = _draft(service, _market())
    service.approve(
        draft.id,
        approved_by="operator-delete-test",
        approval_reason="Policy must remain auditable.",
    )

    with pytest.raises(DBAPIError):
        with approval_state.begin() as session:
            session.query(PaperCostPolicyModel).filter_by(id=str(draft.id)).delete()


def test_approval_requires_nonblank_actor_and_reason(approval_state):
    service = PaperCostPolicyApprovalService(approval_state)
    draft = _draft(service, _market())

    with pytest.raises(CostPolicyInputError):
        service.approve(draft.id, approved_by=" ", approval_reason="Valid reason")
    with pytest.raises(CostPolicyInputError):
        service.approve(draft.id, approved_by="operator", approval_reason="  ")


def test_retired_policy_cannot_be_reapproved(approval_state):
    service = PaperCostPolicyApprovalService(approval_state)
    symbol = _market()
    first = _draft(service, symbol)
    service.approve(first.id, approved_by="operator-1", approval_reason="First.")
    second = _draft(service, symbol)
    service.approve(second.id, approved_by="operator-2", approval_reason="Second.")

    with pytest.raises(CostPolicyStateError):
        service.approve(first.id, approved_by="operator-3", approval_reason="Re-enable old.")


@pytest.mark.parametrize(
    "values",
    [
        {"symbol": "BTCUSDC", "quote_currency": "USDT"},
        {"symbol": "BTCUSDT", "quote_currency": "USDC"},
        {"fee_rate": Decimal("-0.01")},
        {"fee_rate": Decimal("1")},
        {"fee_rate": Decimal("0.00000000001")},
        {"slippage_buffer_rate": Decimal("-0.01")},
        {"slippage_buffer_rate": Decimal("1")},
        {"slippage_buffer_rate": Decimal("0.00000000001")},
    ],
)
def test_invalid_policy_inputs_are_rejected(values, approval_state):
    service = PaperCostPolicyApprovalService(approval_state)
    args = {
        "symbol": _market(),
        "quote_currency": "USDT",
        "fee_rate": Decimal("0.001"),
        "slippage_buffer_rate": Decimal("0.002"),
    }
    args.update(values)
    with pytest.raises(CostPolicyInputError):
        service.create_draft(**args)


def test_cost_policy_approval_rejects_naive_timestamp(approval_state):
    service = PaperCostPolicyApprovalService(approval_state)
    draft = _draft(service, _market())
    with pytest.raises(CostPolicyInputError, match="zona horaria"):
        service.approve(
            draft.id,
            approved_by="operator",
            approval_reason="Timestamp validation.",
            now=datetime(2026, 12, 11, 12, 0, 0),
        )
