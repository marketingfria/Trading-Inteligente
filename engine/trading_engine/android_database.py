"""Versioned, app-private SQLite schema for Android PAPER persistence.

The migration chain currently contains the local portfolio and append-only cash
ledger, latest public market data, technical-analysis snapshots, local PAPER order
intents/lifecycle, and versioned market rules/cost policies. Cash reservations,
fills, and positions are not yet implemented in this Android store. No migration enables order execution.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import sqlite3
from typing import Iterable
from urllib.parse import quote


class LocalDatabaseError(RuntimeError):
    """Raised when the local database cannot be opened or safely migrated."""


@dataclass(frozen=True, slots=True)
class SQLiteMigration:
    version: int
    name: str
    statements: tuple[str, ...]

    @property
    def checksum(self) -> str:
        payload = "\\n".join((str(self.version), self.name, *self.statements))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


MIGRATIONS: tuple[SQLiteMigration, ...] = (
    SQLiteMigration(
        version=1,
        name="create_local_store_metadata",
        statements=(
            """
            CREATE TABLE paper_store_metadata (
                key TEXT PRIMARY KEY NOT NULL,
                value TEXT NOT NULL
            )
            """,
            """
            CREATE TRIGGER paper_store_metadata_no_delete
            BEFORE DELETE ON paper_store_metadata
            BEGIN
                SELECT RAISE(ABORT, 'paper store metadata cannot be deleted');
            END
            """,
        ),
    ),
    SQLiteMigration(
        version=2,
        name="create_paper_cash_ledger",
        statements=(
            """CREATE TABLE paper_portfolios (
                portfolio_id TEXT PRIMARY KEY NOT NULL,
                currency TEXT NOT NULL CHECK (currency = 'USDT'),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )""",
            "CREATE UNIQUE INDEX one_paper_portfolio_per_database ON paper_portfolios ((1))",
            """CREATE TABLE paper_ledger_entries (
                entry_id TEXT PRIMARY KEY NOT NULL,
                portfolio_id TEXT NOT NULL REFERENCES paper_portfolios(portfolio_id),
                entry_type TEXT NOT NULL CHECK (
                    entry_type IN ('INITIAL_DEPOSIT', 'DEPOSIT', 'WITHDRAWAL')
                ),
                amount TEXT NOT NULL CHECK (length(amount) BETWEEN 1 AND 32 AND amount <> '0'),
                currency TEXT NOT NULL CHECK (currency = 'USDT'),
                description TEXT NOT NULL CHECK (length(description) BETWEEN 1 AND 240),
                idempotency_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                CHECK (
                    (entry_type IN ('INITIAL_DEPOSIT', 'DEPOSIT') AND substr(amount, 1, 1) <> '-')
                    OR (entry_type = 'WITHDRAWAL' AND substr(amount, 1, 1) = '-')
                )
            )""",
            """CREATE UNIQUE INDEX one_initial_deposit_per_portfolio
            ON paper_ledger_entries(portfolio_id)
            WHERE entry_type = 'INITIAL_DEPOSIT'""",
            """CREATE TRIGGER paper_ledger_no_update
            BEFORE UPDATE ON paper_ledger_entries
            BEGIN SELECT RAISE(ABORT, 'paper ledger is append-only'); END""",
            """CREATE TRIGGER paper_ledger_no_delete
            BEFORE DELETE ON paper_ledger_entries
            BEGIN SELECT RAISE(ABORT, 'paper ledger is append-only'); END""",
        ),
    ),
    SQLiteMigration(
        version=3,
        name="persist_latest_public_market_quotes_and_feed_health",
        statements=(
            """CREATE TABLE market_quote_latest (
                provider TEXT NOT NULL CHECK (provider = 'BINANCE_SPOT'),
                symbol TEXT NOT NULL CHECK (length(symbol) BETWEEN 5 AND 20),
                bid TEXT NOT NULL CHECK (length(bid) BETWEEN 1 AND 32),
                ask TEXT NOT NULL CHECK (length(ask) BETWEEN 1 AND 32),
                last TEXT NOT NULL CHECK (length(last) BETWEEN 1 AND 32),
                source_event_at TEXT NOT NULL,
                received_at TEXT NOT NULL,
                age_ms INTEGER NOT NULL CHECK (age_ms >= 0),
                status TEXT NOT NULL CHECK (status = 'FRESH'),
                PRIMARY KEY (provider, symbol)
            )""",
            """CREATE TABLE market_feed_health (
                provider TEXT NOT NULL CHECK (provider = 'BINANCE_SPOT'),
                symbol TEXT NOT NULL CHECK (length(symbol) BETWEEN 5 AND 20),
                status TEXT NOT NULL CHECK (
                    status IN ('NOT_CONNECTED', 'FRESH', 'ERROR', 'STALE')
                ),
                last_success_at TEXT,
                last_error_at TEXT,
                last_error_code TEXT,
                consecutive_errors INTEGER NOT NULL DEFAULT 0
                    CHECK (consecutive_errors >= 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (provider, symbol)
            )""",
            """CREATE TRIGGER market_quote_latest_no_delete
            BEFORE DELETE ON market_quote_latest
            BEGIN SELECT RAISE(ABORT, 'latest market quote cannot be deleted'); END""",
            """CREATE TRIGGER market_feed_health_no_delete
            BEFORE DELETE ON market_feed_health
            BEGIN SELECT RAISE(ABORT, 'market feed health cannot be deleted'); END""",
        ),
    ),
    SQLiteMigration(
        version=4,
        name="persist_latest_local_technical_analysis",
        statements=(
            """CREATE TABLE market_analysis_latest (
                provider TEXT NOT NULL CHECK (provider = 'BINANCE_SPOT'),
                symbol TEXT NOT NULL CHECK (length(symbol) BETWEEN 5 AND 20),
                interval TEXT NOT NULL CHECK (length(interval) BETWEEN 2 AND 4),
                status TEXT NOT NULL CHECK (status = 'READY'),
                bar_count INTEGER NOT NULL CHECK (bar_count >= 34 AND bar_count <= 500),
                last_closed_at TEXT NOT NULL,
                last_close TEXT NOT NULL,
                rsi_14 TEXT NOT NULL,
                ema_12 TEXT NOT NULL,
                ema_26 TEXT NOT NULL,
                macd_12_26 TEXT NOT NULL,
                macd_signal_9 TEXT NOT NULL,
                macd_histogram TEXT NOT NULL,
                calculated_at TEXT NOT NULL,
                PRIMARY KEY (provider, symbol, interval)
            )""",
            """CREATE TRIGGER market_analysis_latest_no_delete
            BEFORE DELETE ON market_analysis_latest
            BEGIN SELECT RAISE(ABORT, 'latest technical analysis cannot be deleted'); END""",
        ),
    ),
    SQLiteMigration(
        version=5,
        name="persist_local_paper_order_intents_and_lifecycle",
        statements=(
            """CREATE TABLE paper_local_orders (
                order_id TEXT PRIMARY KEY NOT NULL,
                portfolio_id TEXT NOT NULL REFERENCES paper_portfolios(portfolio_id),
                symbol TEXT NOT NULL CHECK (length(symbol) BETWEEN 5 AND 20),
                side TEXT NOT NULL CHECK (side = 'LONG'),
                trade_action TEXT NOT NULL CHECK (trade_action = 'BUY'),
                order_type TEXT NOT NULL CHECK (order_type IN ('MARKET', 'LIMIT')),
                quantity TEXT NOT NULL CHECK (length(quantity) BETWEEN 1 AND 32),
                stop_price TEXT NOT NULL CHECK (length(stop_price) BETWEEN 1 AND 32),
                limit_price TEXT CHECK (limit_price IS NULL OR length(limit_price) BETWEEN 1 AND 32),
                idempotency_key TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL
            )""",
            """CREATE TABLE paper_local_order_lifecycle (
                order_id TEXT PRIMARY KEY NOT NULL REFERENCES paper_local_orders(order_id),
                status TEXT NOT NULL CHECK (status IN ('AWAITING_PRICE', 'CANCELLED')),
                version INTEGER NOT NULL CHECK (version >= 1),
                updated_at TEXT NOT NULL
            )""",
            """CREATE TABLE paper_local_order_events (
                event_id TEXT PRIMARY KEY NOT NULL,
                order_id TEXT NOT NULL REFERENCES paper_local_orders(order_id),
                action TEXT NOT NULL CHECK (action IN ('CREATED', 'CANCELLED')),
                idempotency_key TEXT NOT NULL UNIQUE,
                payload TEXT NOT NULL,
                created_at TEXT NOT NULL
            )""",
            """CREATE INDEX paper_local_orders_portfolio_created
            ON paper_local_orders(portfolio_id, created_at)""",
            """CREATE TRIGGER paper_local_order_events_no_update
            BEFORE UPDATE ON paper_local_order_events
            BEGIN SELECT RAISE(ABORT, 'paper order events are append-only'); END""",
            """CREATE TRIGGER paper_local_order_events_no_delete
            BEFORE DELETE ON paper_local_order_events
            BEGIN SELECT RAISE(ABORT, 'paper order events are append-only'); END""",
        ),
    ),
    SQLiteMigration(
        version=6,
        name="persist_versioned_market_rules_and_cost_policies",
        statements=(
            """CREATE TABLE paper_local_cost_policies (
                policy_id TEXT PRIMARY KEY NOT NULL,
                symbol TEXT NOT NULL CHECK (length(symbol) BETWEEN 5 AND 32),
                quote_currency TEXT NOT NULL CHECK (quote_currency = 'USDT'),
                version INTEGER NOT NULL CHECK (version >= 1),
                fee_rate TEXT NOT NULL CHECK (length(fee_rate) BETWEEN 1 AND 32),
                slippage_buffer_rate TEXT NOT NULL CHECK (
                    length(slippage_buffer_rate) BETWEEN 1 AND 32
                ),
                status TEXT NOT NULL CHECK (status IN ('DRAFT', 'APPROVED', 'RETIRED')),
                created_at TEXT NOT NULL,
                approved_at TEXT,
                approved_by TEXT,
                approval_reason TEXT,
                UNIQUE (symbol, quote_currency, version),
                CHECK (
                    (status = 'DRAFT' AND approved_at IS NULL AND approved_by IS NULL
                        AND approval_reason IS NULL)
                    OR
                    (status IN ('APPROVED', 'RETIRED') AND approved_at IS NOT NULL
                        AND length(approved_by) BETWEEN 1 AND 128
                        AND length(approval_reason) BETWEEN 1 AND 500)
                )
            )""",
            """CREATE UNIQUE INDEX one_approved_local_cost_policy_per_market
            ON paper_local_cost_policies(symbol, quote_currency)
            WHERE status = 'APPROVED'""",
            """CREATE TABLE paper_local_market_rules (
                rule_id TEXT PRIMARY KEY NOT NULL,
                symbol TEXT NOT NULL CHECK (length(symbol) BETWEEN 5 AND 32),
                quote_currency TEXT NOT NULL CHECK (quote_currency = 'USDT'),
                base_asset TEXT NOT NULL CHECK (length(base_asset) BETWEEN 1 AND 20),
                version INTEGER NOT NULL CHECK (version >= 1),
                provider TEXT NOT NULL CHECK (length(provider) BETWEEN 1 AND 32),
                source_reference TEXT NOT NULL CHECK (length(source_reference) BETWEEN 1 AND 500),
                captured_at TEXT NOT NULL,
                tick_size TEXT NOT NULL CHECK (length(tick_size) BETWEEN 1 AND 32),
                min_price TEXT NOT NULL CHECK (length(min_price) BETWEEN 1 AND 32),
                max_price TEXT NOT NULL CHECK (length(max_price) BETWEEN 1 AND 32),
                step_size TEXT NOT NULL CHECK (length(step_size) BETWEEN 1 AND 32),
                min_quantity TEXT NOT NULL CHECK (length(min_quantity) BETWEEN 1 AND 32),
                max_quantity TEXT NOT NULL CHECK (length(max_quantity) BETWEEN 1 AND 32),
                min_notional TEXT NOT NULL CHECK (length(min_notional) BETWEEN 1 AND 32),
                percent_price_multiplier_up TEXT,
                percent_price_multiplier_down TEXT,
                percent_price_avg_price_mins INTEGER,
                validation_status TEXT NOT NULL CHECK (
                    validation_status IN ('PENDING', 'VALIDATED')
                ),
                status TEXT NOT NULL CHECK (status IN ('DRAFT', 'APPROVED', 'RETIRED')),
                created_at TEXT NOT NULL,
                approved_at TEXT,
                approved_by TEXT,
                approval_reason TEXT,
                UNIQUE (symbol, quote_currency, version),
                CHECK (
                    (percent_price_multiplier_up IS NULL
                        AND percent_price_multiplier_down IS NULL
                        AND percent_price_avg_price_mins IS NULL)
                    OR
                    (percent_price_multiplier_up IS NOT NULL
                        AND percent_price_multiplier_down IS NOT NULL
                        AND percent_price_avg_price_mins IS NOT NULL
                        AND percent_price_avg_price_mins >= 0)
                ),
                CHECK (
                    (status = 'DRAFT' AND approved_at IS NULL AND approved_by IS NULL
                        AND approval_reason IS NULL)
                    OR
                    (status IN ('APPROVED', 'RETIRED') AND validation_status = 'VALIDATED'
                        AND approved_at IS NOT NULL
                        AND length(approved_by) BETWEEN 1 AND 128
                        AND length(approval_reason) BETWEEN 1 AND 500)
                )
            )""",
            """CREATE UNIQUE INDEX one_approved_local_market_rule_per_market
            ON paper_local_market_rules(symbol, quote_currency)
            WHERE status = 'APPROVED'""",
            """CREATE TRIGGER paper_local_cost_policies_no_delete
            BEFORE DELETE ON paper_local_cost_policies
            BEGIN SELECT RAISE(ABORT, 'local cost policy versions cannot be deleted'); END""",
            """CREATE TRIGGER paper_local_market_rules_no_delete
            BEFORE DELETE ON paper_local_market_rules
            BEGIN SELECT RAISE(ABORT, 'local market rule versions cannot be deleted'); END""",
            """CREATE TRIGGER paper_local_cost_policies_content_immutable
            BEFORE UPDATE OF policy_id, symbol, quote_currency, version, fee_rate,
                slippage_buffer_rate, created_at
            ON paper_local_cost_policies
            BEGIN SELECT RAISE(ABORT, 'local cost policy content is immutable'); END""",
            """CREATE TRIGGER paper_local_market_rules_content_immutable
            BEFORE UPDATE OF rule_id, symbol, quote_currency, base_asset, version,
                provider, source_reference, captured_at, tick_size, min_price, max_price,
                step_size, min_quantity, max_quantity, min_notional,
                percent_price_multiplier_up, percent_price_multiplier_down,
                percent_price_avg_price_mins, validation_status, created_at
            ON paper_local_market_rules
            BEGIN SELECT RAISE(ABORT, 'local market rule content is immutable'); END""",
        ),
    ),
    SQLiteMigration(
        version=7,
        name="enable_audited_local_policy_approval_transitions",
        statements=(
            """DROP TRIGGER paper_local_market_rules_content_immutable""",
            """CREATE TRIGGER paper_local_market_rules_content_immutable
            BEFORE UPDATE OF rule_id, symbol, quote_currency, base_asset, version,
                provider, source_reference, captured_at, tick_size, min_price, max_price,
                step_size, min_quantity, max_quantity, min_notional,
                percent_price_multiplier_up, percent_price_multiplier_down,
                percent_price_avg_price_mins, created_at
            ON paper_local_market_rules
            BEGIN SELECT RAISE(ABORT, 'local market rule content is immutable'); END""",
            """CREATE TRIGGER paper_local_market_rules_validation_transition
            BEFORE UPDATE OF validation_status ON paper_local_market_rules
            WHEN NOT (OLD.validation_status = 'PENDING' AND NEW.validation_status = 'VALIDATED')
            BEGIN SELECT RAISE(ABORT, 'market rule validation transition is immutable'); END""",
            """CREATE TRIGGER paper_local_cost_policy_approval_transition
            BEFORE UPDATE OF status, approved_at, approved_by, approval_reason
            ON paper_local_cost_policies
            WHEN NOT (
                (OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                    AND NEW.approved_at IS NOT NULL
                    AND length(NEW.approved_by) BETWEEN 1 AND 128
                    AND length(NEW.approval_reason) BETWEEN 1 AND 500)
                OR
                (OLD.status = 'APPROVED' AND NEW.status = 'RETIRED'
                    AND NEW.approved_at = OLD.approved_at
                    AND NEW.approved_by = OLD.approved_by
                    AND NEW.approval_reason = OLD.approval_reason)
            )
            BEGIN SELECT RAISE(ABORT, 'invalid local cost policy approval transition'); END""",
            """CREATE TRIGGER paper_local_market_rule_approval_transition
            BEFORE UPDATE OF status, approved_at, approved_by, approval_reason
            ON paper_local_market_rules
            WHEN NOT (
                (OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                    AND NEW.validation_status = 'VALIDATED'
                    AND NEW.approved_at IS NOT NULL
                    AND length(NEW.approved_by) BETWEEN 1 AND 128
                    AND length(NEW.approval_reason) BETWEEN 1 AND 500)
                OR
                (OLD.status = 'APPROVED' AND NEW.status = 'RETIRED'
                    AND NEW.validation_status = OLD.validation_status
                    AND NEW.approved_at = OLD.approved_at
                    AND NEW.approved_by = OLD.approved_by
                    AND NEW.approval_reason = OLD.approval_reason)
            )
            BEGIN SELECT RAISE(ABORT, 'invalid local market rule approval transition'); END""",
        ),
    ),
    SQLiteMigration(
        version=8,
        name="create_incomplete_versioned_local_risk_policies",
        statements=(
            """CREATE TABLE paper_local_risk_policies (
                policy_id TEXT PRIMARY KEY NOT NULL,
                scope TEXT NOT NULL CHECK (scope = 'GLOBAL_PAPER'),
                version INTEGER NOT NULL CHECK (version >= 1),
                max_risk_per_trade_percent TEXT,
                max_open_exposure_percent TEXT,
                max_daily_loss_percent TEXT,
                max_open_orders INTEGER,
                max_quote_age_seconds INTEGER,
                max_spread_bps TEXT,
                allowed_symbols_json TEXT,
                allowed_order_types_json TEXT,
                validation_status TEXT NOT NULL CHECK (
                    validation_status IN ('PENDING', 'VALIDATED')
                ),
                status TEXT NOT NULL CHECK (
                    status IN ('DRAFT', 'APPROVED', 'RETIRED')
                ),
                created_at TEXT NOT NULL,
                approved_at TEXT,
                approved_by TEXT,
                approval_reason TEXT,
                UNIQUE (scope, version),
                CHECK (
                    (status = 'DRAFT' AND approved_at IS NULL
                        AND approved_by IS NULL AND approval_reason IS NULL)
                    OR
                    (status IN ('APPROVED', 'RETIRED')
                        AND validation_status = 'VALIDATED'
                        AND max_risk_per_trade_percent IS NOT NULL
                        AND max_open_exposure_percent IS NOT NULL
                        AND max_daily_loss_percent IS NOT NULL
                        AND max_open_orders IS NOT NULL
                        AND max_quote_age_seconds IS NOT NULL
                        AND max_spread_bps IS NOT NULL
                        AND allowed_symbols_json IS NOT NULL
                        AND allowed_order_types_json IS NOT NULL
                        AND approved_at IS NOT NULL
                        AND length(approved_by) BETWEEN 1 AND 128
                        AND length(approval_reason) BETWEEN 1 AND 500)
                )
            )""",
            """CREATE UNIQUE INDEX one_approved_local_risk_policy
            ON paper_local_risk_policies(scope)
            WHERE status = 'APPROVED'""",
            """CREATE TRIGGER paper_local_risk_policies_no_delete
            BEFORE DELETE ON paper_local_risk_policies
            BEGIN SELECT RAISE(ABORT, 'local risk policy versions cannot be deleted'); END""",
            """CREATE TRIGGER paper_local_risk_policy_content_immutable
            BEFORE UPDATE OF policy_id, scope, version,
                max_risk_per_trade_percent, max_open_exposure_percent,
                max_daily_loss_percent, max_open_orders, max_quote_age_seconds,
                max_spread_bps, allowed_symbols_json, allowed_order_types_json,
                created_at
            ON paper_local_risk_policies
            WHEN OLD.status <> 'DRAFT' OR OLD.validation_status <> 'PENDING'
            BEGIN SELECT RAISE(ABORT, 'validated local risk policy content is immutable'); END""",
            """CREATE TRIGGER paper_local_risk_policy_validation_transition
            BEFORE UPDATE OF validation_status ON paper_local_risk_policies
            WHEN NOT (
                OLD.validation_status = 'PENDING'
                AND NEW.validation_status = 'VALIDATED'
                AND OLD.status = 'DRAFT' AND NEW.status = 'DRAFT'
            )
            BEGIN SELECT RAISE(ABORT, 'invalid local risk policy validation transition'); END""",
            """CREATE TRIGGER paper_local_risk_policy_approval_transition
            BEFORE UPDATE OF status, approved_at, approved_by, approval_reason
            ON paper_local_risk_policies
            WHEN NOT (
                (OLD.status = 'DRAFT' AND NEW.status = 'APPROVED'
                    AND OLD.validation_status = 'VALIDATED'
                    AND NEW.validation_status = 'VALIDATED'
                    AND NEW.approved_at IS NOT NULL
                    AND length(NEW.approved_by) BETWEEN 1 AND 128
                    AND length(NEW.approval_reason) BETWEEN 1 AND 500)
                OR
                (OLD.status = 'APPROVED' AND NEW.status = 'RETIRED'
                    AND NEW.approved_at = OLD.approved_at
                    AND NEW.approved_by = OLD.approved_by
                    AND NEW.approval_reason = OLD.approval_reason)
            )
            BEGIN SELECT RAISE(ABORT, 'invalid local risk policy approval transition'); END""",
        ),
    ),
    SQLiteMigration(
        version=9,
        name="persist_ema50_ema200_and_atr14_indicators",
        statements=(
            "ALTER TABLE market_analysis_latest ADD COLUMN ema_50 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN ema_200 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN atr_14 TEXT",
        ),
    ),
    SQLiteMigration(
        version=10,
        name="persist_adx14_directional_indicators",
        statements=(
            "ALTER TABLE market_analysis_latest ADD COLUMN di_plus_14 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN di_minus_14 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN dx_14 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN adx_14 TEXT",
        ),
    ),
    SQLiteMigration(
        version=11,
        name="persist_bollinger20_bands",
        statements=(
            "ALTER TABLE market_analysis_latest ADD COLUMN bollinger_middle_20 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN bollinger_upper_20_2 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN bollinger_lower_20_2 TEXT",
        ),
    ),
    SQLiteMigration(
        version=12,
        name="persist_utc_session_vwap",
        statements=(
            """CREATE TABLE market_session_vwap_latest (
                provider TEXT NOT NULL CHECK (provider = 'BINANCE_SPOT'),
                symbol TEXT NOT NULL CHECK (length(symbol) BETWEEN 5 AND 20),
                session_start TEXT NOT NULL,
                status TEXT NOT NULL CHECK (
                    status IN ('READY', 'INCOMPLETE', 'NO_VOLUME', 'ERROR')
                ),
                last_candle_close TEXT,
                captured_at TEXT NOT NULL,
                candle_count INTEGER NOT NULL CHECK (candle_count BETWEEN 0 AND 1439),
                expected_count INTEGER NOT NULL CHECK (expected_count BETWEEN 1 AND 1439),
                base_volume TEXT NOT NULL CHECK (length(base_volume) BETWEEN 1 AND 64),
                value TEXT,
                error_code TEXT CHECK (
                    error_code IS NULL OR length(error_code) BETWEEN 1 AND 64
                ),
                PRIMARY KEY (provider, symbol, session_start),
                CHECK (candle_count <= expected_count),
                CHECK (
                    (status = 'READY' AND candle_count = expected_count
                        AND last_candle_close IS NOT NULL
                        AND value IS NOT NULL AND error_code IS NULL)
                    OR
                    (status = 'INCOMPLETE' AND candle_count < expected_count
                        AND value IS NULL AND error_code IS NULL)
                    OR
                    (status = 'NO_VOLUME' AND candle_count = expected_count
                        AND value IS NULL AND error_code IS NULL)
                    OR
                    (status = 'ERROR' AND value IS NULL
                        AND error_code IS NOT NULL)
                )
            )""",
            """CREATE INDEX market_session_vwap_latest_capture
            ON market_session_vwap_latest(provider, symbol, captured_at)""",
            """CREATE TRIGGER market_session_vwap_no_delete
            BEFORE DELETE ON market_session_vwap_latest
            BEGIN SELECT RAISE(ABORT, 'session VWAP history cannot be deleted'); END""",
        ),
    ),
    SQLiteMigration(
        version=13,
        name="persist_descriptive_volume_and_prior_range_context",
        statements=(
            "ALTER TABLE market_analysis_latest ADD COLUMN volume_base_last TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN volume_base_sma20_previous TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN relative_volume20 TEXT",
            """ALTER TABLE market_analysis_latest ADD COLUMN volume_status TEXT
            CHECK (volume_status IS NULL OR volume_status IN
                ('READY', 'INSUFFICIENT_HISTORY', 'NO_BASELINE_VOLUME'))""",
            "ALTER TABLE market_analysis_latest ADD COLUMN range_high20 TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN range_low20 TEXT",
            """ALTER TABLE market_analysis_latest ADD COLUMN range_position TEXT
            CHECK (range_position IS NULL OR range_position IN
                ('INSIDE_PRIOR_RANGE', 'CLOSE_ABOVE_PRIOR_RANGE',
                 'CLOSE_BELOW_PRIOR_RANGE', 'INSUFFICIENT_HISTORY'))""",
        ),
    ),
    SQLiteMigration(
        version=14,
        name="persist_descriptive_market_structure_metrics",
        statements=(
            "ALTER TABLE market_analysis_latest ADD COLUMN atr_percent TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN bollinger_bandwidth_percent TEXT",
            """ALTER TABLE market_analysis_latest ADD COLUMN directional_structure TEXT
            CHECK (directional_structure IS NULL OR directional_structure IN
                ('UP', 'DOWN', 'MIXED', 'UNAVAILABLE'))""",
            """ALTER TABLE market_analysis_latest ADD COLUMN directional_pressure TEXT
            CHECK (directional_pressure IS NULL OR directional_pressure IN
                ('UP', 'DOWN', 'NEUTRAL', 'UNAVAILABLE'))""",
        ),
    ),
    SQLiteMigration(
        version=15,
        name="persist_coordinated_multitimeframe_capture_identity",
        statements=(
            "ALTER TABLE market_analysis_latest ADD COLUMN capture_id TEXT",
            "ALTER TABLE market_analysis_latest ADD COLUMN captured_at TEXT",
        ),
    ),
    SQLiteMigration(
        version=16,
        name="persist_local_interrupted_task_registry",
        statements=(
            """CREATE TABLE paper_local_tasks (
                task_id TEXT PRIMARY KEY NOT NULL,
                task_type TEXT NOT NULL CHECK (task_type IN (
                    'MARKET_SCAN', 'OHLCV_DOWNLOAD', 'TECHNICAL_ANALYSIS',
                    'PAPER_EVALUATION', 'DIAGNOSTIC'
                )),
                status TEXT NOT NULL CHECK (status IN (
                    'PENDING', 'RUNNING', 'INTERRUPTED', 'COMPLETED',
                    'FAILED', 'CANCELLED'
                )),
                idempotency_key TEXT NOT NULL UNIQUE,
                checkpoint_json TEXT NOT NULL DEFAULT '{}'
                    CHECK (length(checkpoint_json) <= 16384),
                attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
                last_error_code TEXT,
                execution_authorized INTEGER NOT NULL DEFAULT 0
                    CHECK (execution_authorized = 0),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                started_at TEXT,
                finished_at TEXT
            )""",
            """CREATE INDEX paper_local_tasks_status_updated
            ON paper_local_tasks(status, updated_at)""",
            """CREATE TABLE paper_local_task_events (
                event_id TEXT PRIMARY KEY NOT NULL,
                task_id TEXT NOT NULL REFERENCES paper_local_tasks(task_id),
                event_type TEXT NOT NULL CHECK (event_type IN (
                    'CREATED', 'STARTED', 'CHECKPOINT', 'INTERRUPTED',
                    'RESUMED', 'COMPLETED', 'FAILED', 'CANCELLED'
                )),
                from_status TEXT,
                to_status TEXT NOT NULL CHECK (to_status IN (
                    'PENDING', 'RUNNING', 'INTERRUPTED', 'COMPLETED',
                    'FAILED', 'CANCELLED'
                )),
                idempotency_key TEXT NOT NULL UNIQUE,
                details_json TEXT NOT NULL DEFAULT '{}'
                    CHECK (length(details_json) <= 16384),
                created_at TEXT NOT NULL
            )""",
            """CREATE INDEX paper_local_task_events_task_created
            ON paper_local_task_events(task_id, created_at, event_id)""",
            """CREATE TRIGGER paper_local_task_events_no_update
            BEFORE UPDATE ON paper_local_task_events
            BEGIN SELECT RAISE(ABORT, 'local task events are append-only'); END""",
            """CREATE TRIGGER paper_local_task_events_no_delete
            BEFORE DELETE ON paper_local_task_events
            BEGIN SELECT RAISE(ABORT, 'local task events are append-only'); END""",
        ),
    ),
    SQLiteMigration(
        version=17,
        name="link_analysis_snapshots_to_local_tasks",
        statements=("ALTER TABLE market_analysis_latest ADD COLUMN task_id TEXT REFERENCES paper_local_tasks(task_id)",),
    ),
)
 
def _utc_timestamp() -> str:
    return (
        datetime.now(timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def configure_connection(connection: sqlite3.Connection) -> None:
    """Apply connection-local safety settings; callers own connection lifetime."""
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA busy_timeout = 10000")
    connection.execute("PRAGMA synchronous = FULL")


def verify_database_integrity(connection: sqlite3.Connection) -> None:
    """Reject corrupt databases and unresolved foreign-key violations."""
    rows = connection.execute("PRAGMA quick_check").fetchall()
    if len(rows) != 1 or rows[0][0] != "ok":
        details = "; ".join(str(row[0]) for row in rows[:5])
        raise LocalDatabaseError(f"SQLite quick_check falló: {details or 'sin detalle'}")

    violations = connection.execute("PRAGMA foreign_key_check").fetchall()
    if violations:
        raise LocalDatabaseError(
            f"SQLite contiene {len(violations)} violación(es) de claves foráneas."
        )


def _validate_migration_set(migrations: Iterable[SQLiteMigration]) -> tuple[SQLiteMigration, ...]:
    ordered = tuple(sorted(migrations, key=lambda item: item.version))
    expected = list(range(1, len(ordered) + 1))
    actual = [item.version for item in ordered]
    if actual != expected:
        raise LocalDatabaseError("Las migraciones deben ser consecutivas y comenzar en la versión 1.")
    if any(not item.name or not item.statements for item in ordered):
        raise LocalDatabaseError("Cada migración debe tener nombre y al menos una sentencia.")
    return ordered


def migrate_database(
    connection: sqlite3.Connection,
    *,
    migrations: Iterable[SQLiteMigration] = MIGRATIONS,
    applied_at_utc: str | None = None,
) -> int:
    """Apply sequential migrations atomically and verify immutable checksums."""
    ordered = _validate_migration_set(migrations)
    timestamp = applied_at_utc or _utc_timestamp()

    try:
        connection.execute("BEGIN EXCLUSIVE")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS paper_schema_migrations (
                version INTEGER PRIMARY KEY NOT NULL,
                name TEXT NOT NULL,
                checksum TEXT NOT NULL,
                applied_at_utc TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS paper_schema_migrations_no_update
            BEFORE UPDATE ON paper_schema_migrations
            BEGIN
                SELECT RAISE(ABORT, 'schema migration history is immutable');
            END
            """
        )
        connection.execute(
            """
            CREATE TRIGGER IF NOT EXISTS paper_schema_migrations_no_delete
            BEFORE DELETE ON paper_schema_migrations
            BEGIN
                SELECT RAISE(ABORT, 'schema migration history is immutable');
            END
            """
        )
        history = connection.execute(
            "SELECT version, name, checksum FROM paper_schema_migrations ORDER BY version"
        ).fetchall()
        current_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        recorded_versions = [int(row["version"]) for row in history]

        if current_version > len(ordered):
            raise LocalDatabaseError(
                "La base de datos fue creada por una versión más reciente de la aplicación."
            )
        if recorded_versions != list(range(1, len(recorded_versions) + 1)):
            raise LocalDatabaseError("El historial de migraciones tiene saltos o versiones duplicadas.")
        if current_version != len(recorded_versions):
            raise LocalDatabaseError(
                "PRAGMA user_version no coincide con el historial de migraciones."
            )

        for row in history:
            migration = ordered[int(row["version"]) - 1]
            if row["name"] != migration.name or row["checksum"] != migration.checksum:
                raise LocalDatabaseError(
                    f"La migración {migration.version} no coincide con su checksum original."
                )

        for migration in ordered[current_version:]:
            if migration.version != current_version + 1:
                raise LocalDatabaseError("No se permite saltar versiones de esquema.")
            for statement in migration.statements:
                connection.execute(statement)
            connection.execute(
                """
                INSERT INTO paper_schema_migrations
                    (version, name, checksum, applied_at_utc)
                VALUES (?, ?, ?, ?)
                """,
                (migration.version, migration.name, migration.checksum, timestamp),
            )
            current_version = migration.version
            connection.execute(f"PRAGMA user_version = {current_version}")

        connection.commit()
    except Exception as exc:
        if connection.in_transaction:
            connection.rollback()
        if isinstance(exc, LocalDatabaseError):
            raise
        raise LocalDatabaseError(f"No se pudo migrar la base SQLite: {exc}") from exc

    verify_database_integrity(connection)
    return current_version


def connect_local_database(
    database_path: str | Path,
    *,
    timeout_seconds: float = 10.0,
) -> sqlite3.Connection:
    """Open and migrate an app-private SQLite database, returning its connection.

    The caller must pass a path inside Android's private app storage. This
    function does not choose a path, expose the database, or start trading.
    """
    raw_path = str(database_path)
    if not raw_path:
        raise ValueError("database_path no puede estar vacío.")
    if raw_path != ":memory:":
        path = Path(raw_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        raw_path = str(path)

    connection = sqlite3.connect(
        raw_path,
        timeout=timeout_seconds,
        isolation_level=None,
    )
    try:
        configure_connection(connection)
        if raw_path != ":memory:":
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                raise LocalDatabaseError("SQLite no pudo activar el modo WAL.")
        version = migrate_database(connection)
        if version != len(MIGRATIONS):
            raise LocalDatabaseError("La versión local de SQLite no coincide con el código.")
        verify_database_integrity(connection)
        return connection
    except Exception:
        connection.close()
        raise


def connect_local_database_readonly(
    database_path: str | Path,
    *,
    timeout_seconds: float = 10.0,
) -> sqlite3.Connection:
    """Open an existing, current app database without running migrations or writes."""
    raw_path = str(database_path)
    if not raw_path or raw_path == ":memory:":
        raise ValueError("El lector de solo lectura requiere una base SQLite persistente.")
    path = Path(raw_path).expanduser().resolve()
    if not path.is_file():
        raise LocalDatabaseError("La base SQLite todavía no existe.")
    uri = path.as_uri() + "?mode=ro"
    connection = sqlite3.connect(
        uri,
        uri=True,
        timeout=timeout_seconds,
        isolation_level=None,
    )
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute(f"PRAGMA busy_timeout = {max(0, int(timeout_seconds * 1000))}")
        connection.execute("PRAGMA query_only = ON")

        current_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        if current_version != len(MIGRATIONS):
            raise LocalDatabaseError(
                "La base SQLite necesita migración o pertenece a otra versión; "
                "el lector no modifica el esquema."
            )
        history = connection.execute(
            "SELECT version, name, checksum FROM paper_schema_migrations ORDER BY version"
        ).fetchall()
        expected = [(m.version, m.name, m.checksum) for m in MIGRATIONS]
        actual = [(int(row["version"]), row["name"], row["checksum"]) for row in history]
        if actual != expected:
            raise LocalDatabaseError(
                "El historial/checksum SQLite no coincide; el lector rechaza la base sin repararla."
            )
        verify_database_integrity(connection)
        return connection
    except Exception:
        connection.close()
        raise
