"""Add append-only paper execution events and simulated fills.

Revision ID: 0021_paper_execution_records
Revises: 0020_position_audit_restrict
"""
from alembic import op
import sqlalchemy as sa


revision = "0021_paper_execution_records"
down_revision = "0020_position_audit_restrict"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_execution_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("order_id", sa.String(length=36), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "event_type IN ('VALIDATION_PASSED', 'VALIDATION_REJECTED', 'ORDER_OPENED', "
            "'PARTIALLY_FILLED', 'FILLED', 'CANCELLED', 'EXPIRED', 'EXECUTION_BLOCKED')",
            name="ck_paper_execution_events_type",
        ),
        sa.ForeignKeyConstraint(
            ["order_id"], ["paper_orders.id"],
            name="fk_paper_execution_events_order_id_paper_orders",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "idempotency_key", name="uq_paper_execution_events_idempotency_key"
        ),
        sa.UniqueConstraint("id", "order_id", name="uq_paper_execution_events_id_order"),
    )
    op.create_index(
        "ix_paper_execution_events_order_id",
        "paper_execution_events", ["order_id"], unique=False,
    )
    op.create_index(
        "ix_paper_execution_events_order_created",
        "paper_execution_events", ["order_id", "created_at"], unique=False,
    )

    op.create_table(
        "paper_fills",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("order_id", sa.String(length=36), nullable=False),
        sa.Column("execution_event_id", sa.String(length=36), nullable=False),
        sa.Column("source_quote_id", sa.String(length=36), nullable=True),
        sa.Column("fill_sequence", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Numeric(24, 8), nullable=False),
        sa.Column("price", sa.Numeric(24, 8), nullable=False),
        sa.Column("quote_quantity", sa.Numeric(24, 8), nullable=False),
        sa.Column("fee_amount", sa.Numeric(24, 8), nullable=False),
        sa.Column("fee_currency", sa.String(length=8), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("fill_sequence > 0", name="ck_paper_fills_sequence_positive"),
        sa.CheckConstraint("quantity > 0", name="ck_paper_fills_quantity_positive"),
        sa.CheckConstraint("price > 0", name="ck_paper_fills_price_positive"),
        sa.CheckConstraint("quote_quantity > 0", name="ck_paper_fills_quote_quantity_positive"),
        sa.CheckConstraint("fee_amount >= 0", name="ck_paper_fills_fee_nonnegative"),
        sa.ForeignKeyConstraint(
            ["order_id"], ["paper_orders.id"],
            name="fk_paper_fills_order_id_paper_orders",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["execution_event_id", "order_id"],
            ["paper_execution_events.id", "paper_execution_events.order_id"],
            name="fk_paper_fills_event_order", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["source_quote_id"], ["market_quotes.id"],
            name="fk_paper_fills_source_quote_id_market_quotes",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("idempotency_key", name="uq_paper_fills_idempotency_key"),
        sa.UniqueConstraint(
            "order_id", "fill_sequence", name="uq_paper_fills_order_sequence"
        ),
    )
    op.create_index("ix_paper_fills_order_id", "paper_fills", ["order_id"], unique=False)
    op.create_index(
        "ix_paper_fills_order_executed", "paper_fills", ["order_id", "executed_at"], unique=False
    )


    # Execution history is append-only on both supported database engines.
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for table in ("paper_execution_events", "paper_fills"):
            op.execute(f"""
                CREATE TRIGGER trg_{table}_immutable_update
                BEFORE UPDATE ON {table}
                BEGIN SELECT RAISE(ABORT, 'paper execution records are immutable'); END;
            """)
            op.execute(f"""
                CREATE TRIGGER trg_{table}_immutable_delete
                BEFORE DELETE ON {table}
                BEGIN SELECT RAISE(ABORT, 'paper execution records are immutable'); END;
            """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_paper_execution_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                RAISE EXCEPTION 'paper execution records are immutable';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        for table in ("paper_execution_events", "paper_fills"):
            op.execute(f"""
                CREATE TRIGGER trg_{table}_immutable
                BEFORE UPDATE OR DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION reject_paper_execution_mutation();
            """)


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for table in ("paper_execution_events", "paper_fills"):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable_update")
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable_delete")
    elif bind.dialect.name == "postgresql":
        for table in ("paper_execution_events", "paper_fills"):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable ON {table}")
        op.execute("DROP FUNCTION IF EXISTS reject_paper_execution_mutation()")
    op.drop_index("ix_paper_fills_order_executed", table_name="paper_fills")
    op.drop_index("ix_paper_fills_order_id", table_name="paper_fills")
    op.drop_table("paper_fills")
    op.drop_index("ix_paper_execution_events_order_created", table_name="paper_execution_events")
    op.drop_index("ix_paper_execution_events_order_id", table_name="paper_execution_events")
    op.drop_table("paper_execution_events")
