"""Preserve paper position audit history when deleting a position.

Revision ID: 0020_position_audit_restrict
Revises: 0019_paper_order_event_restrict
"""
from alembic import op
import sqlalchemy as sa


revision = "0020_position_audit_restrict"
down_revision = "0019_paper_order_event_restrict"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    foreign_keys = inspector.get_foreign_keys("position_audits")
    existing = next(
        (
            foreign_key
            for foreign_key in foreign_keys
            if foreign_key.get("constrained_columns") == ["position_id"]
            and foreign_key.get("referred_table") == "paper_positions"
        ),
        None,
    )
    if existing is None:
        raise RuntimeError(
            "No se encontró la FK position_audits.position_id -> paper_positions.id"
        )

    convention = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }
    constraint_name = existing.get("name") or (
        "fk_position_audits_position_id_paper_positions"
    )

    with op.batch_alter_table(
        "position_audits",
        naming_convention=convention,
    ) as batch_op:
        batch_op.drop_constraint(constraint_name, type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_position_audits_position_id_paper_positions",
            "paper_positions",
            ["position_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    foreign_keys = inspector.get_foreign_keys("position_audits")
    existing = next(
        (
            foreign_key
            for foreign_key in foreign_keys
            if foreign_key.get("constrained_columns") == ["position_id"]
            and foreign_key.get("referred_table") == "paper_positions"
        ),
        None,
    )
    if existing is None:
        raise RuntimeError(
            "No se encontró la FK position_audits.position_id -> paper_positions.id"
        )

    convention = {
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"
    }
    constraint_name = existing.get("name") or (
        "fk_position_audits_position_id_paper_positions"
    )

    with op.batch_alter_table(
        "position_audits",
        naming_convention=convention,
    ) as batch_op:
        batch_op.drop_constraint(constraint_name, type_="foreignkey")
        batch_op.create_foreign_key(
            "fk_position_audits_position_id_paper_positions",
            "paper_positions",
            ["position_id"],
            ["id"],
            ondelete="CASCADE",
        )
