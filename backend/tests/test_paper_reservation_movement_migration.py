from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.db.models import (
    PaperCashReservationModel,
    PaperCashReservationMovementModel,
    PaperCashReservationStateModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PortfolioModel,
)


def test_reservation_movement_migration_backfills_legacy_rows_and_is_reversible(
    tmp_path, monkeypatch
):
    database_url = f"sqlite:///{tmp_path / 'reservation-movements-migration.sqlite3'}"
    monkeypatch.setenv("DATABASE_URL", database_url)
    engine = create_engine(database_url)

    @event.listens_for(engine, "connect")
    def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    backend_dir = Path(__file__).resolve().parents[1]
    alembic_config_path = backend_dir / "alembic.ini"

    def migrate(revision, *, downgrade=False):
        config = Config(str(alembic_config_path))
        config.set_main_option("script_location", str(backend_dir / "alembic"))
        config.set_main_option("sqlalchemy.url", database_url)
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            if downgrade:
                command.downgrade(config, revision)
            else:
                command.upgrade(config, revision)

    try:
        migrate("0021_paper_execution_records")
        factory = sessionmaker(bind=engine, expire_on_commit=False)
        now = datetime(2026, 12, 9, tzinfo=timezone.utc)
        portfolio_id = str(uuid4())
        reservation_ids = {}
        with factory.begin() as session:
            session.add(
                PortfolioModel(
                    id=portfolio_id,
                    singleton_key=1,
                    currency="USDT",
                    initial_balance=Decimal("1000"),
                    created_at=now,
                )
            )
            session.flush()
            for status in ("ACTIVE", "RELEASED", "CONSUMED"):
                order_id = str(uuid4())
                reservation_id = str(uuid4())
                session.execute(
                    PaperOrderModel.__table__.insert().values(
                        id=order_id,
                        portfolio_id=portfolio_id,
                        symbol=f"BTC{status}USDT",
                        side="LONG",
                        order_type="LIMIT",
                        quantity=Decimal("0.01000000"),
                        limit_price=Decimal("60000.00000000"),
                        stop_price=Decimal("58000.00000000"),
                        status="AWAITING_PRICE",
                        idempotency_key=f"migration-order-{status.lower()}-{uuid4()}",
                        created_at=now,
                    )
                )
                session.flush()
                session.execute(
                    PaperCashReservationModel.__table__.insert().values(
                        id=reservation_id,
                        portfolio_id=portfolio_id,
                        order_id=order_id,
                        amount=Decimal("100.00000000"),
                        currency="USDT",
                        status=status,
                        idempotency_key=f"migration-reservation-{status.lower()}-{uuid4()}",
                        created_at=now,
                        resolved_at=None if status == "ACTIVE" else now,
                    )
                )
                reservation_ids[status] = reservation_id

        migrate("head")
        with factory() as session:
            order_states = {
                row.order_id: row.status
                for row in session.scalars(select(PaperOrderLifecycleModel)).all()
            }
            reservation_states = {
                row.reservation_id: (row.status, row.remaining_amount)
                for row in session.scalars(select(PaperCashReservationStateModel)).all()
            }
            assert len(order_states) == 3
            assert set(order_states.values()) == {"AWAITING_PRICE"}
            assert reservation_states[reservation_ids["ACTIVE"]] == (
                "ACTIVE",
                Decimal("100.00000000"),
            )
            for legacy_status in ("RELEASED", "CONSUMED"):
                assert reservation_states[reservation_ids[legacy_status]] == (
                    "RESOLVED",
                    Decimal("0E-8"),
                )

            rows = session.scalars(
                select(PaperCashReservationMovementModel).order_by(
                    PaperCashReservationMovementModel.reservation_id,
                    PaperCashReservationMovementModel.movement_sequence,
                )
            ).all()
            by_reservation = {}
            for row in rows:
                by_reservation.setdefault(row.reservation_id, []).append(row)
            assert len(rows) == 5
            active = by_reservation[reservation_ids["ACTIVE"]]
            released = by_reservation[reservation_ids["RELEASED"]]
            consumed = by_reservation[reservation_ids["CONSUMED"]]
            assert [(row.movement_type, row.amount) for row in active] == [
                ("RESERVED", Decimal("100.00000000"))
            ]
            for legacy_rows in (released, consumed):
                assert [row.movement_type for row in legacy_rows] == [
                    "RESERVED",
                    "LEGACY_CLOSED",
                ]
                assert legacy_rows[0].amount == legacy_rows[1].amount
                assert legacy_rows[1].fill_id is None
                assert legacy_rows[1].execution_event_id is None
                assert "no se infiere" in legacy_rows[1].reason

        movement_id = rows[0].id
        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(
                    text(
                        "UPDATE paper_cash_reservation_movements "
                        "SET reason = 'mutated' WHERE id = :id"
                    ),
                    {"id": movement_id},
                )
        with pytest.raises(DBAPIError):
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM paper_cash_reservation_movements WHERE id = :id"),
                    {"id": movement_id},
                )

        migrate("0021_paper_execution_records", downgrade=True)
        remaining_tables = set(inspect(engine).get_table_names())
        assert "paper_cash_reservation_movements" not in remaining_tables
        assert "paper_order_lifecycle" not in remaining_tables
        assert "paper_cash_reservation_state" not in remaining_tables
        with engine.connect() as connection:
            assert connection.scalar(
                text("SELECT COUNT(*) FROM paper_cash_reservations")
            ) == 3

        # A clean downgrade is allowed because only migration-owned backfill
        # rows existed. Re-upgrade, append a runtime movement, and prove that
        # downgrade now aborts without dropping the economic history.
        migrate("head")
        with engine.begin() as connection:
            original = connection.execute(
                text(
                    "SELECT order_id, amount, currency FROM paper_cash_reservation_movements "
                    "WHERE reservation_id = :reservation_id AND movement_sequence = 1"
                ),
                {"reservation_id": reservation_ids["ACTIVE"]},
            ).mappings().one()
            connection.execute(
                text(
                    "INSERT INTO paper_cash_reservation_movements "
                    "(id, reservation_id, order_id, movement_sequence, movement_type, "
                    "amount, currency, fill_id, execution_event_id, idempotency_key, "
                    "reason, created_at) "
                    "VALUES (:id, :reservation_id, :order_id, 2, 'LEGACY_CLOSED', "
                    ":amount, :currency, NULL, NULL, :idempotency_key, :reason, :created_at)"
                ),
                {
                    "id": str(uuid4()),
                    "reservation_id": reservation_ids["ACTIVE"],
                    "order_id": original["order_id"],
                    "amount": original["amount"],
                    "currency": original["currency"],
                    "idempotency_key": "runtime-test-preserve-history",
                    "reason": "Synthetic runtime marker used only to test downgrade protection.",
                    "created_at": now,
                },
            )
        with pytest.raises(RuntimeError, match="movimientos runtime"):
            migrate("0021_paper_execution_records", downgrade=True)
        assert "paper_cash_reservation_movements" in set(inspect(engine).get_table_names())
        with engine.connect() as connection:
            assert connection.scalar(
                text(
                    "SELECT COUNT(*) FROM paper_cash_reservation_movements "
                    "WHERE idempotency_key = 'runtime-test-preserve-history'"
                )
            ) == 1
    finally:
        engine.dispose()
