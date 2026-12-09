"""Add explicit Spot base-asset identity to versioned market rules.

Revision ID: 0024_paper_rule_asset_identity
Revises: 0023_paper_lifecycle_projections
"""
from alembic import op
import sqlalchemy as sa


revision = "0024_paper_rule_asset_identity"
down_revision = "0023_paper_lifecycle_projections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Historical rows remain NULL: their base asset cannot be safely inferred
    # from a concatenated market symbol. New inserts must provide verified data.
    op.add_column(
        "paper_trading_rules",
        sa.Column("base_asset", sa.String(length=20), nullable=True),
    )

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_base_asset_insert
            BEFORE INSERT ON paper_trading_rules
            WHEN NEW.base_asset IS NULL
              OR length(trim(NEW.base_asset)) < 2
              OR length(trim(NEW.base_asset)) > 20
              OR NEW.base_asset != upper(NEW.base_asset)
              OR NEW.base_asset = NEW.quote_currency
            BEGIN
                SELECT RAISE(ABORT, 'paper trading rule requires explicit base asset identity');
            END;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_base_asset_immutable
            BEFORE UPDATE OF base_asset ON paper_trading_rules
            WHEN NEW.base_asset IS NOT OLD.base_asset
            BEGIN
                SELECT RAISE(ABORT, 'paper trading rule base asset is immutable');
            END;
        """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE OR REPLACE FUNCTION guard_paper_trading_rule_base_asset()
            RETURNS trigger AS $fn$
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    IF NEW.base_asset IS NULL
                       OR length(trim(NEW.base_asset)) < 2
                       OR length(trim(NEW.base_asset)) > 20
                       OR NEW.base_asset <> upper(NEW.base_asset)
                       OR NEW.base_asset = NEW.quote_currency
                    THEN
                        RAISE EXCEPTION 'paper trading rule requires explicit base asset identity';
                    END IF;
                    RETURN NEW;
                END IF;

                IF NEW.base_asset IS DISTINCT FROM OLD.base_asset THEN
                    RAISE EXCEPTION 'paper trading rule base asset is immutable';
                END IF;
                RETURN NEW;
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        op.execute("""
            CREATE TRIGGER trg_paper_trading_rules_base_asset_guard
            BEFORE INSERT OR UPDATE ON paper_trading_rules
            FOR EACH ROW EXECUTE FUNCTION guard_paper_trading_rule_base_asset();
        """)
    else:
        raise RuntimeError(f"Unsupported database dialect: {bind.dialect.name}")


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_base_asset_immutable")
        op.execute("DROP TRIGGER IF EXISTS trg_paper_trading_rules_base_asset_insert")
    elif bind.dialect.name == "postgresql":
        op.execute(
            "DROP TRIGGER IF EXISTS trg_paper_trading_rules_base_asset_guard "
            "ON paper_trading_rules"
        )
        op.execute("DROP FUNCTION IF EXISTS guard_paper_trading_rule_base_asset()")

    op.drop_column("paper_trading_rules", "base_asset")
