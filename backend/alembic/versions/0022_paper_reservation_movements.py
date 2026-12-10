"""Add append-only paper cash reservation movements.

Revision ID: 0022_paper_reservation_movements
Revises: 0021_paper_execution_records
"""
from uuid import NAMESPACE_URL, uuid5

from alembic import op
import sqlalchemy as sa


revision = "0022_paper_reservation_movements"
down_revision = "0021_paper_execution_records"
branch_labels = None
depends_on = None


def _stable_id(kind: str, reservation_id: str) -> str:
    return str(uuid5(NAMESPACE_URL, f"trading-inteligente:0022:{kind}:{reservation_id}"))


def upgrade() -> None:
    # Composite unique indexes let the new movement table prove that each
    # reservation, fill and execution event belongs to the same order.
    op.create_index(
        "uq_paper_cash_reservations_id_order",
        "paper_cash_reservations",
        ["id", "order_id"],
        unique=True,
    )
    op.create_index(
        "uq_paper_fills_id_order",
        "paper_fills",
        ["id", "order_id"],
        unique=True,
    )

    op.create_table(
        "paper_cash_reservation_movements",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("reservation_id", sa.String(length=36), nullable=False),
        sa.Column("order_id", sa.String(length=36), nullable=False),
        sa.Column("movement_sequence", sa.Integer(), nullable=False),
        sa.Column("movement_type", sa.String(length=16), nullable=False),
        sa.Column("amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("fill_id", sa.String(length=36), nullable=True),
        sa.Column("execution_event_id", sa.String(length=36), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("reason", sa.String(length=240), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "movement_type IN ('RESERVED', 'CONSUMED', 'RELEASED', 'LEGACY_CLOSED')",
            name="ck_paper_cash_reservation_movements_type",
        ),
        sa.CheckConstraint(
            "movement_sequence > 0",
            name="ck_paper_cash_reservation_movements_sequence_positive",
        ),
        sa.CheckConstraint(
            "amount > 0",
            name="ck_paper_cash_reservation_movements_amount_positive",
        ),
        sa.CheckConstraint(
            "length(currency) > 0",
            name="ck_paper_cash_reservation_movements_currency_present",
        ),
        sa.CheckConstraint(
            "length(reason) > 0",
            name="ck_paper_cash_reservation_movements_reason_present",
        ),
        sa.CheckConstraint(
            "(movement_type IN ('RESERVED', 'LEGACY_CLOSED') AND fill_id IS NULL AND execution_event_id IS NULL) OR "
            "(movement_type = 'CONSUMED' AND fill_id IS NOT NULL AND execution_event_id IS NOT NULL) OR "
            "(movement_type = 'RELEASED' AND fill_id IS NULL AND execution_event_id IS NOT NULL)",
            name="ck_paper_cash_reservation_movements_references",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id", "order_id"],
            ["paper_cash_reservations.id", "paper_cash_reservations.order_id"],
            name="fk_paper_cash_reservation_movements_reservation_order",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["fill_id", "order_id"],
            ["paper_fills.id", "paper_fills.order_id"],
            name="fk_paper_cash_reservation_movements_fill_order",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["execution_event_id", "order_id"],
            ["paper_execution_events.id", "paper_execution_events.order_id"],
            name="fk_paper_cash_reservation_movements_event_order",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "reservation_id",
            "movement_sequence",
            name="uq_paper_cash_reservation_movements_sequence",
        ),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_paper_cash_reservation_movements_idempotency_key",
        ),
    )
    op.create_index(
        "uq_paper_cash_reservation_movements_reserved",
        "paper_cash_reservation_movements",
        ["reservation_id"],
        unique=True,
        sqlite_where=sa.text("movement_type = 'RESERVED'"),
        postgresql_where=sa.text("movement_type = 'RESERVED'"),
    )
    op.create_index(
        "uq_paper_cash_reservation_movements_fill_consumed",
        "paper_cash_reservation_movements",
        ["fill_id"],
        unique=True,
        sqlite_where=sa.text("movement_type = 'CONSUMED' AND fill_id IS NOT NULL"),
        postgresql_where=sa.text("movement_type = 'CONSUMED' AND fill_id IS NOT NULL"),
    )
    op.create_index(
        "uq_paper_cash_reservation_movements_event_release",
        "paper_cash_reservation_movements",
        ["reservation_id", "execution_event_id"],
        unique=True,
        sqlite_where=sa.text("movement_type = 'RELEASED' AND execution_event_id IS NOT NULL"),
        postgresql_where=sa.text("movement_type = 'RELEASED' AND execution_event_id IS NOT NULL"),
    )
    op.create_index(
        "ix_paper_cash_reservation_movements_order_sequence",
        "paper_cash_reservation_movements",
        ["order_id", "movement_sequence"],
    )

    # Backfill the immutable original reservation amount. A closed legacy
    # header is represented by LEGACY_CLOSED, never by an invented fill,
    # ledger posting, inventory movement, or inferred cash release.
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(
            "SELECT id, order_id, amount, currency, status, created_at "
            "FROM paper_cash_reservations ORDER BY created_at, id"
        )
    ).mappings().all()
    for row in rows:
        status = row["status"]
        if status not in {"ACTIVE", "RELEASED", "CONSUMED"}:
            raise RuntimeError(
                f"Estado histórico de reserva desconocido en migración 0022: {status!r}"
            )
        reservation_id = row["id"]
        bind.execute(
            sa.text(
                "INSERT INTO paper_cash_reservation_movements "
                "(id, reservation_id, order_id, movement_sequence, movement_type, "
                "amount, currency, fill_id, execution_event_id, idempotency_key, reason, created_at) "
                "VALUES (:id, :reservation_id, :order_id, 1, 'RESERVED', "
                ":amount, :currency, NULL, NULL, :idempotency_key, :reason, :created_at)"
            ),
            {
                "id": _stable_id("reserved", reservation_id),
                "reservation_id": reservation_id,
                "order_id": row["order_id"],
                "amount": row["amount"],
                "currency": row["currency"],
                "idempotency_key": f"migration-0022-reserved-{reservation_id}",
                "reason": "Backfill 0022: importe original de la reserva.",
                "created_at": row["created_at"],
            },
        )
        if status in {"RELEASED", "CONSUMED"}:
            bind.execute(
                sa.text(
                    "INSERT INTO paper_cash_reservation_movements "
                    "(id, reservation_id, order_id, movement_sequence, movement_type, "
                    "amount, currency, fill_id, execution_event_id, idempotency_key, reason, created_at) "
                    "VALUES (:id, :reservation_id, :order_id, 2, 'LEGACY_CLOSED', "
                    ":amount, :currency, NULL, NULL, :idempotency_key, :reason, :created_at)"
                ),
                {
                    "id": _stable_id("legacy-closed", reservation_id),
                    "reservation_id": reservation_id,
                    "order_id": row["order_id"],
                    "amount": row["amount"],
                    "currency": row["currency"],
                    "idempotency_key": f"migration-0022-closed-{reservation_id}",
                    "reason": (
                        f"Backfill 0022: cabecera histórica {status}; "
                        "no se infiere liquidación ni liberación económica."
                    ),
                    "created_at": row["created_at"],
                },
            )

    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservation_movements_immutable_update
            BEFORE UPDATE ON paper_cash_reservation_movements
            BEGIN SELECT RAISE(ABORT, 'paper cash reservation movements are immutable'); END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservation_movements_immutable_delete
            BEFORE DELETE ON paper_cash_reservation_movements
            BEGIN SELECT RAISE(ABORT, 'paper cash reservation movements are immutable'); END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_paper_cash_reservation_movement_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                RAISE EXCEPTION 'paper cash reservation movements are immutable';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_cash_reservation_movements_immutable
            BEFORE UPDATE OR DELETE ON paper_cash_reservation_movements
            FOR EACH ROW EXECUTE FUNCTION reject_paper_cash_reservation_movement_mutation();
        """)


def downgrade() -> None:
    bind = op.get_bind()

    # Once the application has appended any runtime movement, this table is
    # the economic audit source for active/closed reservations. Dropping it
    # would silently destroy reservation history. Only deterministic rows
    # created by this migration's own backfill may be removed by downgrade.
    runtime_movements = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM paper_cash_reservation_movements "
            "WHERE idempotency_key NOT LIKE 'migration-0022-%'"
        )
    ).scalar_one()
    if runtime_movements:
        raise RuntimeError(
            "No se puede revertir 0022: existen movimientos runtime de reservas. "
            "Exporta y reconcilia el historial antes de una migración de reversión."
        )

    if bind.dialect.name == "sqlite":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_paper_cash_reservation_movements_immutable_update"
        )
        op.execute(
            "DROP TRIGGER IF EXISTS trg_paper_cash_reservation_movements_immutable_delete"
        )
    elif bind.dialect.name == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_paper_cash_reservation_movements_immutable "
            "ON paper_cash_reservation_movements"
        )
        op.execute(
            "DROP FUNCTION IF EXISTS reject_paper_cash_reservation_movement_mutation()"
        )
    op.drop_index(
        "ix_paper_cash_reservation_movements_order_sequence",
        table_name="paper_cash_reservation_movements",
    )
    op.drop_index(
        "uq_paper_cash_reservation_movements_event_release",
        table_name="paper_cash_reservation_movements",
    )
    op.drop_index(
        "uq_paper_cash_reservation_movements_fill_consumed",
        table_name="paper_cash_reservation_movements",
    )
    op.drop_index(
        "uq_paper_cash_reservation_movements_reserved",
        table_name="paper_cash_reservation_movements",
    )
    op.drop_table("paper_cash_reservation_movements")
    op.drop_index("uq_paper_fills_id_order", table_name="paper_fills")
    op.drop_index(
        "uq_paper_cash_reservations_id_order",
        table_name="paper_cash_reservations",
    )
