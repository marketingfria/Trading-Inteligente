"""Persist signed historical OHLCV datasets and exact source evidence.

Revision ID: 0018_historical_ohlcv
Revises: 0017_pct_resv_evidence
"""
from alembic import op
import sqlalchemy as sa


revision = "0018_historical_ohlcv"
down_revision = "0017_pct_resv_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "historical_datasets",
        sa.Column("ingestion_id", sa.String(length=128), primary_key=True),
        sa.Column("manifest_id", sa.String(length=128), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("market", sa.String(length=16), nullable=False),
        sa.Column("endpoint", sa.String(length=120), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False),
        sa.Column("requested_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("bar_count", sa.Integer(), nullable=False),
        sa.Column("page_count", sa.Integer(), nullable=False),
        sa.Column("normalized_sha256", sa.String(length=64), nullable=False),
        sa.Column("raw_payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("normalizer_version", sa.String(length=32), nullable=False),
        sa.Column("key_id", sa.String(length=128), nullable=False),
        sa.Column("gaps_json", sa.JSON(), nullable=False),
        sa.Column("signature_b64", sa.String(length=128), nullable=False),
        sa.Column("manifest_json", sa.JSON(), nullable=False),
        sa.Column("raw_evidence", sa.LargeBinary(), nullable=False),
        sa.Column("raw_evidence_size", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("manifest_id", name="uq_historical_datasets_manifest_id"),
        sa.UniqueConstraint("ingestion_id", name="uq_historical_datasets_ingestion_id"),
        sa.CheckConstraint("bar_count > 0", name="ck_historical_datasets_bar_count_positive"),
        sa.CheckConstraint("page_count > 0", name="ck_historical_datasets_page_count_positive"),
        sa.CheckConstraint("length(normalized_sha256) = 64", name="ck_historical_datasets_normalized_sha256_length"),
        sa.CheckConstraint("length(raw_payload_sha256) = 64", name="ck_historical_datasets_raw_sha256_length"),
        sa.CheckConstraint("length(signature_b64) > 0", name="ck_historical_datasets_signature_present"),
        sa.CheckConstraint("raw_evidence_size > 0 AND length(raw_evidence) = raw_evidence_size", name="ck_historical_datasets_raw_evidence_size"),
        sa.CheckConstraint("requested_end > requested_start", name="ck_historical_datasets_requested_range"),
        sa.CheckConstraint("last_open_time >= first_open_time", name="ck_historical_datasets_bar_range"),
    )
    op.create_index("ix_historical_datasets_symbol", "historical_datasets", ["symbol"])

    op.create_table(
        "historical_ohlcv_bars",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("ingestion_id", sa.String(length=128), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("interval", sa.String(length=8), nullable=False),
        sa.Column("open_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("close_time", sa.DateTime(timezone=True), nullable=False),
        sa.Column("open", sa.Numeric(38, 18), nullable=False),
        sa.Column("open_text", sa.String(length=64), nullable=False),
        sa.Column("high", sa.Numeric(38, 18), nullable=False),
        sa.Column("high_text", sa.String(length=64), nullable=False),
        sa.Column("low", sa.Numeric(38, 18), nullable=False),
        sa.Column("low_text", sa.String(length=64), nullable=False),
        sa.Column("close", sa.Numeric(38, 18), nullable=False),
        sa.Column("close_text", sa.String(length=64), nullable=False),
        sa.Column("volume", sa.Numeric(38, 18), nullable=False),
        sa.Column("volume_text", sa.String(length=64), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("ingested_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["ingestion_id"], ["historical_datasets.ingestion_id"],
            name="fk_historical_ohlcv_bars_ingestion_id",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "ingestion_id", "open_time",
            name="uq_historical_ohlcv_ingestion_open_time",
        ),
        sa.CheckConstraint(
            "open > 0 AND high > 0 AND low > 0 AND close > 0",
            name="ck_historical_ohlcv_prices_positive",
        ),
        sa.CheckConstraint("volume >= 0", name="ck_historical_ohlcv_volume_nonnegative"),
        sa.CheckConstraint("length(open_text) > 0 AND length(high_text) > 0 AND length(low_text) > 0 AND length(close_text) > 0 AND length(volume_text) > 0", name="ck_historical_ohlcv_decimal_text_present"),
        sa.CheckConstraint(
            "high >= low AND high >= open AND high >= close",
            name="ck_historical_ohlcv_high_valid",
        ),
        sa.CheckConstraint(
            "low <= open AND low <= close",
            name="ck_historical_ohlcv_low_valid",
        ),
    )

    op.create_index("ix_historical_ohlcv_bars_ingestion_id", "historical_ohlcv_bars", ["ingestion_id"])

    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for table in ("historical_datasets", "historical_ohlcv_bars"):
            op.execute(f"""
                CREATE TRIGGER trg_{table}_immutable_update
                BEFORE UPDATE ON {table}
                BEGIN SELECT RAISE(ABORT, 'historical source records are immutable'); END;
            """)
            op.execute(f"""
                CREATE TRIGGER trg_{table}_immutable_delete
                BEFORE DELETE ON {table}
                BEGIN SELECT RAISE(ABORT, 'historical source records are immutable'); END;
            """)
    elif bind.dialect.name == "postgresql":
        op.execute("""
            CREATE FUNCTION reject_historical_source_mutation()
            RETURNS trigger AS $fn$
            BEGIN
                RAISE EXCEPTION 'historical source records are immutable';
            END;
            $fn$ LANGUAGE plpgsql;
        """)
        for table in ("historical_datasets", "historical_ohlcv_bars"):
            op.execute(f"""
                CREATE TRIGGER trg_{table}_immutable
                BEFORE UPDATE OR DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION reject_historical_source_mutation();
            """)



def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        for table in ("historical_datasets", "historical_ohlcv_bars"):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable_update")
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable_delete")
    elif bind.dialect.name == "postgresql":
        for table in ("historical_datasets", "historical_ohlcv_bars"):
            op.execute(f"DROP TRIGGER IF EXISTS trg_{table}_immutable ON {table}")
        op.execute("DROP FUNCTION IF EXISTS reject_historical_source_mutation()")
    op.drop_index("ix_historical_ohlcv_bars_ingestion_id", table_name="historical_ohlcv_bars")
    op.drop_table("historical_ohlcv_bars")
    op.drop_index("ix_historical_datasets_symbol", table_name="historical_datasets")
    op.drop_table("historical_datasets")
