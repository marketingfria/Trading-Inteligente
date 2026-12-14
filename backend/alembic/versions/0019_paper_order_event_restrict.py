"""Preserve paper order event history when deleting an order.

Revision ID: 0019_paper_order_event_restrict
Revises: 0018_historical_ohlcv
"""
from alembic import op
import sqlalchemy as sa


revision = "0019_paper_order_event_restrict"
down_revision = "0018_historical_ohlcv"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    foreign_keys = inspector.get_foreign_keys("paper_order_events")
    existing = next(
        (
            foreign_key
            for foreign_key in foreign_keys
            if foreign_key.get("constrained_columns") == ["order_id"]
            and foreign_key.get("referred_table") == "paper_orders"
        ),
        None,
    )
    if existing is None:
        raise RuntimeError(
            "No se encontró la FK paper_order_events.order_id -> paper_orders.id"
        )

    convention = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }
    constraint_name = existing.get("name") or (
        "fk_paper_order_events_order_id_paper_orders"
    )

    with op.batch_alter_table(
        "paper_order_events",
        naming_convention=convention,
    ) as batch_op:
        batch_op.drop_constraint(constraint_name, type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_paper_order_events_order_id_paper_orders",
            "paper_orders",
            ["order_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    foreign_keys = inspector.get_foreign_keys("paper_order_events")
    existing = next(
        (
            foreign_key
            for foreign_key in foreign_keys
            if foreign_key.get("constrained_columns") == ["order_id"]
            and foreign_key.get("referred_table") == "paper_orders"
        ),
        None,
    )
    if existing is None:
        raise RuntimeError(
            "No se encontró la FK paper_order_events.order_id -> paper_orders.id"
        )

    convention = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }
    constraint_name = existing.get("name") or (
        "fk_paper_order_events_order_id_paper_orders"
    )

    with op.batch_alter_table(
        "paper_order_events",
        naming_convention=convention,
    ) as batch_op:
        batch_op.drop_constraint(constraint_name, type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_paper_order_events_order_id_paper_orders",
            "paper_orders",
            ["order_id"],
            ["id"],
            ondelete="CASCADE",
        )
