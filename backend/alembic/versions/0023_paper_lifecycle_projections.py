"""Add sidecar projections for paper order and reservation lifecycle.

Revision ID: 0023_paper_lifecycle_projections
Revises: 0022_paper_reservation_movements
"""
from alembic import op
import sqlalchemy as sa


revision = "0023_paper_lifecycle_projections"
down_revision = "0022_paper_reservation_movements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_order_lifecycle",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("order_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('AWAITING_PRICE', 'OPEN', 'PARTIALLY_FILLED', 'FILLED', "
            "'CANCELLED', 'EXPIRED', 'REJECTED')",
            name="ck_paper_order_lifecycle_status",
        ),
        sa.CheckConstraint("version > 0", name="ck_paper_order_lifecycle_version_positive"),
        sa.ForeignKeyConstraint(
            ["order_id"], ["paper_orders.id"],
            name="fk_paper_order_lifecycle_order_id_paper_orders",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("order_id", name="uq_paper_order_lifecycle_order_id"),
    )
    op.create_index(
        "ix_paper_order_lifecycle_status",
        "paper_order_lifecycle",
        ["status"],
        unique=False,
    )

    op.create_table(
        "paper_cash_reservation_state",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("reservation_id", sa.String(length=36), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("remaining_amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('ACTIVE', 'RESOLVED')",
            name="ck_paper_cash_reservation_state_status",
        ),
        sa.CheckConstraint(
            "remaining_amount >= 0",
            name="ck_paper_cash_reservation_state_remaining_nonnegative",
        ),
        sa.CheckConstraint(
            "version > 0",
            name="ck_paper_cash_reservation_state_version_positive",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id"], ["paper_cash_reservations.id"],
            name="fk_paper_cash_reservation_state_reservation_id_paper_cash_reservations",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "reservation_id",
            name="uq_paper_cash_reservation_state_reservation_id",
        ),
    )
    op.create_index(
        "ix_paper_cash_reservation_state_status",
        "paper_cash_reservation_state",
        ["status"],
        unique=False,
    )

    bind = op.get_bind()
    orders = bind.execute(
        sa.text("SELECT id, status, created_at FROM paper_orders ORDER BY id")
    ).mappings().all()
    for row in orders:
        status = row["status"]
        if status not in {"AWAITING_PRICE", "CANCELLED"}:
            raise RuntimeError(
                f"Estado legacy de orden desconocido en migración 0023: {status!r}"
            )
        bind.execute(
            sa.text(
                "INSERT INTO paper_order_lifecycle "
                "(id, order_id, status, version, updated_at) "
                "VALUES (:id, :order_id, :status, 1, :updated_at)"
            ),
            {
                "id": row["id"],
                "order_id": row["id"],
                "status": status,
                "updated_at": row["created_at"],
            },
        )

    reservations = bind.execute(
        sa.text(
            "SELECT id, amount, status, created_at FROM paper_cash_reservations ORDER BY id"
        )
    ).mappings().all()
    for row in reservations:
        legacy_status = row["status"]
        if legacy_status == "ACTIVE":
            status = "ACTIVE"
            remaining = row["amount"]
        elif legacy_status in {"RELEASED", "CONSUMED"}:
            status = "RESOLVED"
            remaining = 0
        else:
            raise RuntimeError(
                "Estado legacy de reserva desconocido en migración 0023: "
                f"{legacy_status!r}"
            )
        bind.execute(
            sa.text(
                "INSERT INTO paper_cash_reservation_state "
                "(id, reservation_id, status, remaining_amount, version, updated_at) "
                "VALUES (:id, :reservation_id, :status, :remaining, 1, :updated_at)"
            ),
            {
                "id": row["id"],
                "reservation_id": row["id"],
                "status": status,
                "remaining": remaining,
                "updated_at": row["created_at"],
            },
        )


def downgrade() -> None:
    op.drop_index(
        "ix_paper_cash_reservation_state_status",
        table_name="paper_cash_reservation_state",
    )
    op.drop_table("paper_cash_reservation_state")
    op.drop_index(
        "ix_paper_order_lifecycle_status",
        table_name="paper_order_lifecycle",
    )
    op.drop_table("paper_order_lifecycle")
