"""Persist validated read-only market quotes.

Revision ID: 0006_market_quotes
Revises: 0005_paper_order_intents
"""
from alembic import op
import sqlalchemy as sa

revision = "0006_market_quotes"
down_revision = "0005_paper_order_intents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "market_quotes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("symbol", sa.String(32), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("bid_price", sa.Numeric(24, 8), nullable=False),
        sa.Column("ask_price", sa.Numeric(24, 8), nullable=False),
        sa.Column("last_price", sa.Numeric(24, 8), nullable=False),
        sa.Column("source_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "symbol", "provider", "source_event_at",
            name="uq_market_quotes_source_event",
        ),
        sa.CheckConstraint("bid_price > 0", name="ck_market_quotes_bid_positive"),
        sa.CheckConstraint("ask_price > 0", name="ck_market_quotes_ask_positive"),
        sa.CheckConstraint("last_price > 0", name="ck_market_quotes_last_positive"),
        sa.CheckConstraint("bid_price <= ask_price", name="ck_market_quotes_spread_valid"),
    )
    op.create_index("ix_market_quotes_symbol", "market_quotes", ["symbol"])


def downgrade() -> None:
    op.drop_index("ix_market_quotes_symbol", table_name="market_quotes")
    op.drop_table("market_quotes")
