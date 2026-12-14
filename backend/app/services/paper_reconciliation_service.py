"""Read-only reconciliation of PAPER cash, base assets and reservations.

This service deliberately has no write path and never uses SELECT FOR UPDATE.
"""
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    LedgerEntryModel,
    PaperAssetMovementModel,
    PaperCashReservationModel,
    PaperCashReservationMovementModel,
    PaperCashReservationStateModel,
    PaperExecutionEventModel,
    PaperFillModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PortfolioModel,
)
from trading_engine.paper_lifecycle import validate_paper_fill_progress

from app.schemas.paper_reconciliation import (
    PaperReconciliationIssue,
    PaperReconciliationReport,
)


class PaperReconciliationService:
    """Audit the economic PAPER records using one consistent read snapshot."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("session_factory es obligatorio.")
        self._session_factory = session_factory

    def reconcile(self, portfolio_id: str | None = None) -> PaperReconciliationReport:
        bind = self._session_factory.kw.get("bind")
        if bind is None:
            raise RuntimeError("La fábrica de sesiones debe tener un bind explícito.")
        issues: list[PaperReconciliationIssue] = []
        captured_at = datetime.now(timezone.utc)

        # PostgreSQL repeatable-read pins all table reads to one MVCC snapshot.
        # SQLite's explicit read transaction pins the database snapshot as well.
        with bind.connect() as connection:
            if bind.dialect.name == "postgresql":
                connection = connection.execution_options(isolation_level="REPEATABLE READ")
            elif bind.dialect.name == "sqlite":
                connection.exec_driver_sql("BEGIN")
            else:
                raise RuntimeError("Motor de base de datos no soportado para snapshot seguro.")

            with Session(bind=connection, autoflush=False, expire_on_commit=False) as session:
                portfolio_query = select(PortfolioModel)
                if portfolio_id is not None:
                    portfolio_query = portfolio_query.where(PortfolioModel.id == portfolio_id)
                else:
                    portfolio_query = portfolio_query.where(PortfolioModel.singleton_key == 1)
                portfolio = session.scalar(portfolio_query)
                if portfolio is None:
                    raise LookupError("No existe la cartera solicitada.")

                entries = session.scalars(
                    select(LedgerEntryModel)
                    .where(LedgerEntryModel.portfolio_id == portfolio.id)
                    .order_by(LedgerEntryModel.created_at, LedgerEntryModel.id)
                ).all()
                fills = session.scalars(
                    select(PaperFillModel)
                    .join(PaperOrderModel, PaperOrderModel.id == PaperFillModel.order_id)
                    .where(PaperOrderModel.portfolio_id == portfolio.id)
                    .order_by(PaperFillModel.order_id, PaperFillModel.fill_sequence)
                ).all()
                orders = session.scalars(
                    select(PaperOrderModel)
                    .where(PaperOrderModel.portfolio_id == portfolio.id)
                    .order_by(PaperOrderModel.created_at, PaperOrderModel.id)
                ).all()
                lifecycles = session.scalars(
                    select(PaperOrderLifecycleModel)
                    .join(PaperOrderModel, PaperOrderModel.id == PaperOrderLifecycleModel.order_id)
                    .where(PaperOrderModel.portfolio_id == portfolio.id)
                ).all()
                movements = session.scalars(
                    select(PaperAssetMovementModel)
                    .where(PaperAssetMovementModel.portfolio_id == portfolio.id)
                    .order_by(PaperAssetMovementModel.created_at, PaperAssetMovementModel.id)
                ).all()
                reservations = session.scalars(
                    select(PaperCashReservationModel)
                    .where(PaperCashReservationModel.portfolio_id == portfolio.id)
                    .order_by(PaperCashReservationModel.created_at, PaperCashReservationModel.id)
                ).all()
                reservation_movements = session.scalars(
                    select(PaperCashReservationMovementModel)
                    .join(PaperCashReservationModel,
                          PaperCashReservationModel.id == PaperCashReservationMovementModel.reservation_id)
                    .where(PaperCashReservationModel.portfolio_id == portfolio.id)
                    .order_by(PaperCashReservationMovementModel.reservation_id,
                              PaperCashReservationMovementModel.movement_sequence)
                ).all()
                initial_entries = [entry for entry in entries if entry.entry_type == "INITIAL_DEPOSIT"]
                if len(initial_entries) != 1:
                    self._issue(issues, "INITIAL_DEPOSIT_COUNT", portfolio.id,
                                "Debe existir exactamente un asiento de capital inicial.")
                elif initial_entries[0].amount != portfolio.initial_balance:
                    self._issue(issues, "INITIAL_BALANCE_MISMATCH", initial_entries[0].id,
                                "El asiento inicial no coincide con el capital configurado.")
                ledger_running_balance = Decimal("0")
                for entry in entries:
                    ledger_running_balance += entry.amount
                    if ledger_running_balance < 0:
                        self._issue(issues, "NEGATIVE_LEDGER_SEQUENCE", entry.id,
                                    "El saldo acumulado del libro cae por debajo de cero.")
                if ledger_running_balance < 0:
                    self._issue(issues, "NEGATIVE_LEDGER_BALANCE", portfolio.id,
                                "El saldo agregado del libro de efectivo es negativo.")

                ledger_by_fill: dict[str, list[LedgerEntryModel]] = {}
                for entry in entries:
                    if entry.fill_id is not None:
                        ledger_by_fill.setdefault(entry.fill_id, []).append(entry)
                    elif entry.entry_type not in {"INITIAL_DEPOSIT", "DEPOSIT", "WITHDRAWAL"}:
                        self._issue(issues, "UNKNOWN_LEGACY_LEDGER_ENTRY", entry.id,
                                    "Asiento sin fill con tipo no reconocido.")
                    elif entry.currency != portfolio.currency:
                        self._issue(issues, "LEGACY_LEDGER_CURRENCY", entry.id,
                                    "El asiento tradicional usa una moneda distinta a la cartera.")
                    elif (entry.entry_type in {"INITIAL_DEPOSIT", "DEPOSIT"} and entry.amount <= 0) or (
                        entry.entry_type == "WITHDRAWAL" and entry.amount >= 0
                    ):
                        self._issue(issues, "LEGACY_LEDGER_SIGN", entry.id,
                                    "El signo del asiento tradicional no corresponde a su tipo.")

                fills_by_id = {fill.id: fill for fill in fills}
                fills_by_order: dict[str, list[PaperFillModel]] = {}
                for fill in fills:
                    fills_by_order.setdefault(fill.order_id, []).append(fill)
                lifecycle_by_order = {
                    lifecycle.order_id: lifecycle for lifecycle in lifecycles
                }

                # Reconcile the complete order projection against immutable fills.
                # The portable helper is shared with the Android/domain package;
                # this call makes its arithmetic an enforced backend invariant.
                for order in orders:
                    lifecycle = lifecycle_by_order.get(order.id)
                    if lifecycle is None:
                        self._issue(
                            issues, "ORDER_LIFECYCLE_MISSING", order.id,
                            "La orden no tiene una proyección lifecycle verificable.",
                        )
                        continue

                    order_fills = fills_by_order.get(order.id, [])
                    sequences = [fill.fill_sequence for fill in order_fills]
                    if sequences != list(range(1, len(sequences) + 1)):
                        self._issue(
                            issues, "FILL_SEQUENCE_GAP", order.id,
                            "La secuencia de fills debe ser continua y comenzar en 1.",
                        )
                    try:
                        validate_paper_fill_progress(
                            order.quantity,
                            (fill.quantity for fill in order_fills),
                            lifecycle.status,
                        )
                    except ValueError as exc:
                        self._issue(
                            issues, "ORDER_FILL_PROGRESS_MISMATCH", order.id,
                            f"El lifecycle no concuerda con la cantidad acumulada de fills: {exc}",
                        )
                    if order_fills and lifecycle.status in {"PARTIALLY_FILLED", "FILLED"}:
                        final_event = session.get(
                            PaperExecutionEventModel, order_fills[-1].execution_event_id
                        )
                        if final_event is None or final_event.to_status != lifecycle.status:
                            self._issue(
                                issues, "ORDER_FINAL_EVENT_LIFECYCLE_MISMATCH", order.id,
                                "El evento del último fill no coincide con el estado final del lifecycle.",
                            )
                asset_by_fill: dict[str, list[PaperAssetMovementModel]] = {}
                for movement in movements:
                    asset_by_fill.setdefault(movement.fill_id, []).append(movement)
                    fill = fills_by_id.get(movement.fill_id)
                    if fill is None:
                        self._issue(issues, "ORPHAN_ASSET_MOVEMENT", movement.id,
                                    "Movimiento de activo sin fill de esta cartera.")
                    elif (movement.order_id != fill.order_id or movement.asset != fill.base_asset
                          or movement.amount != fill.quantity or movement.movement_type != "FILL_BUY"):
                        self._issue(issues, "ASSET_MOVEMENT_MISMATCH", movement.id,
                                    "El movimiento no coincide exactamente con la identidad y cantidad del fill.")

                consumed_by_fill: dict[str, list[PaperCashReservationMovementModel]] = {}
                for movement in reservation_movements:
                    if movement.movement_type == "CONSUMED" and movement.fill_id:
                        consumed_by_fill.setdefault(movement.fill_id, []).append(movement)

                for fill in fills:
                    execution_event = session.get(PaperExecutionEventModel, fill.execution_event_id)
                    if (execution_event is None or execution_event.order_id != fill.order_id
                            or execution_event.event_type not in {"PARTIALLY_FILLED", "FILLED"}
                            or execution_event.to_status != execution_event.event_type):
                        self._issue(issues, "FILL_EXECUTION_EVENT_MISMATCH", fill.id,
                                    "El evento de ejecución no corresponde a la orden y estado del fill.")
                    identity = (fill.symbol, fill.side, fill.trade_action, fill.base_asset,
                                fill.quote_asset, fill.trading_rule_id, fill.trading_rule_version)
                    if all(value is None for value in identity):
                        self._issue(issues, "LEGACY_FILL_UNRESOLVED", fill.id,
                                    "Fill histórico sin identidad congelada; se excluye del inventario calculable.")
                        continue
                    if any(value is None for value in identity):
                        self._issue(issues, "PARTIAL_FILL_IDENTITY", fill.id,
                                    "La identidad del fill está incompleta.")
                        continue
                    if (fill.side, fill.trade_action, fill.quote_asset, fill.fee_currency) != (
                        "LONG", "BUY", "USDT", "USDT"
                    ):
                        self._issue(issues, "UNSUPPORTED_FILL_SCOPE", fill.id,
                                    "El fill queda fuera del alcance BUY/LONG Spot con liquidación y comisión USDT.")
                        continue
                    order = session.get(PaperOrderModel, fill.order_id)
                    if (order is None or order.portfolio_id != portfolio.id
                            or order.symbol != fill.symbol or order.side != fill.side
                            or order.trade_action != fill.trade_action):
                        self._issue(issues, "FILL_ORDER_IDENTITY_MISMATCH", fill.id,
                                    "La orden no coincide con la identidad congelada en el fill.")
                    postings = ledger_by_fill.get(fill.id, [])
                    if len(postings) != 1:
                        self._issue(issues, "FILL_LEDGER_CARDINALITY", fill.id,
                                    "Cada fill identificado debe tener exactamente un asiento de liquidación.")
                    elif (postings[0].order_id != fill.order_id
                          or postings[0].currency != "USDT"
                          or postings[0].amount != -(fill.quote_quantity + fill.fee_amount)
                          or postings[0].entry_type != "PAPER_BUY_SETTLEMENT"):
                        self._issue(issues, "FILL_LEDGER_MISMATCH", fill.id,
                                    "El asiento no coincide con nominal, comisión, orden y moneda del fill.")
                    asset_rows = asset_by_fill.get(fill.id, [])
                    if len(asset_rows) != 1:
                        self._issue(issues, "FILL_ASSET_CARDINALITY", fill.id,
                                    "Cada fill identificado debe tener exactamente un movimiento de activo base.")
                    if len(consumed_by_fill.get(fill.id, [])) != 1:
                        self._issue(issues, "FILL_RESERVATION_CARDINALITY", fill.id,
                                    "Cada fill debe estar vinculado a un único consumo de reserva.")

                for fill_id in ledger_by_fill:
                    if fill_id not in fills_by_id:
                        self._issue(issues, "ORPHAN_PAPER_LEDGER_ENTRY", fill_id,
                                    "Asiento PAPER vinculado a un fill inexistente en esta cartera.")

                active_reserved_reconstructed = Decimal("0")
                grouped: dict[str, list[PaperCashReservationMovementModel]] = {}
                for movement in reservation_movements:
                    grouped.setdefault(movement.reservation_id, []).append(movement)
                for reservation in reservations:
                    rows = grouped.get(reservation.id, [])
                    if not rows:
                        self._issue(issues, "RESERVATION_WITHOUT_MOVEMENTS", reservation.id,
                                    "La reserva carece de su historial append-only.")
                        continue
                    if [row.movement_sequence for row in rows] != list(range(1, len(rows) + 1)):
                        self._issue(issues, "RESERVATION_SEQUENCE_GAP", reservation.id,
                                    "La secuencia de movimientos de reserva no es continua.")
                    reserved_rows = [row for row in rows if row.movement_type == "RESERVED"]
                    if len(reserved_rows) != 1:
                        self._issue(issues, "RESERVATION_ORIGIN_CARDINALITY", reservation.id,
                                    "La reserva debe tener exactamente un movimiento RESERVED inicial.")
                    first = rows[0]
                    if (first.movement_type != "RESERVED" or first.amount != reservation.amount
                            or first.currency != reservation.currency or first.order_id != reservation.order_id):
                        self._issue(issues, "RESERVATION_ORIGIN_MISMATCH", reservation.id,
                                    "El movimiento RESERVED inicial no coincide con la reserva.")
                    remaining = Decimal("0")
                    consumed_total = Decimal("0")
                    released_total = Decimal("0")
                    release_seen = False
                    legacy_closed_seen = False
                    legacy_closed_valid = False
                    release_terminal_status: str | None = None
                    terminal_statuses = {"FILLED", "CANCELLED", "EXPIRED", "REJECTED"}
                    for row in rows:
                        remaining_before_movement = remaining
                        if release_seen:
                            self._issue(issues, "RESERVATION_MOVEMENT_AFTER_RELEASE", row.id,
                                        "No puede haber movimientos después de la liberación terminal.")
                        if legacy_closed_seen:
                            self._issue(issues, "RESERVATION_MOVEMENT_AFTER_LEGACY_CLOSE", row.id,
                                        "El marcador histórico LEGACY_CLOSED debe ser el último movimiento.")
                        if row.order_id != reservation.order_id or row.currency != reservation.currency:
                            self._issue(issues, "RESERVATION_MOVEMENT_IDENTITY", row.id,
                                        "El movimiento cambia la orden o moneda de la reserva.")
                        if row.movement_type == "RESERVED":
                            remaining += row.amount
                        elif row.movement_type == "LEGACY_CLOSED":
                            # Migration 0022 uses this marker only to close historical
                            # headers. It does not prove a cash release or a fill settlement.
                            valid_legacy_close = (
                                row.movement_sequence == 2
                                and len(rows) == 2
                                and row.amount == reservation.amount
                                and reservation.status in {"RELEASED", "CONSUMED"}
                                and row.idempotency_key == f"migration-0022-closed-{reservation.id}"
                                and row.reason == (
                                    f"Backfill 0022: cabecera histórica {reservation.status}; "
                                    "no se infiere liquidación ni liberación económica."
                                )
                                and consumed_total == 0
                                and released_total == 0
                            )
                            if not valid_legacy_close or row.amount != remaining_before_movement:
                                self._issue(issues, "RESERVATION_LEGACY_CLOSED_INVALID", row.id,
                                            "LEGACY_CLOSED debe cerrar exactamente la reserva histórica original, sin movimientos económicos.")
                            if row.amount > remaining:
                                self._issue(issues, "RESERVATION_OVER_RELEASE", row.id,
                                            "El cierre legacy supera el saldo reservado.")
                            else:
                                remaining -= row.amount
                            legacy_closed_seen = True
                            legacy_closed_valid = valid_legacy_close and row.amount == remaining_before_movement
                        elif row.movement_type in {"CONSUMED", "RELEASED"}:
                            if row.amount > remaining:
                                self._issue(issues, "RESERVATION_OVER_CONSUMED", row.id,
                                            "El consumo/liberación supera el saldo reservado.")
                            else:
                                remaining -= row.amount
                            if row.movement_type == "CONSUMED":
                                consumed_total += row.amount
                                fill = fills_by_id.get(row.fill_id)
                                event = session.get(PaperExecutionEventModel, row.execution_event_id)
                                if (fill is None or fill.order_id != row.order_id
                                        or event is None or event.order_id != row.order_id):
                                    self._issue(issues, "RESERVATION_CONSUMPTION_REFERENCE", row.id,
                                                "El consumo no referencia fill y evento de la misma orden.")
                                else:
                                    if fill.execution_event_id != row.execution_event_id:
                                        self._issue(issues, "RESERVATION_CONSUMPTION_EVENT_MISMATCH", row.id,
                                                    "El evento del consumo no coincide con el evento congelado en el fill.")
                                    expected = fill.quote_quantity + fill.fee_amount
                                    if row.amount != expected:
                                        self._issue(issues, "RESERVATION_CONSUMPTION_AMOUNT", row.id,
                                                    "El importe consumido no coincide con nominal más comisión del fill.")
                            elif row.movement_type == "RELEASED":
                                released_total += row.amount
                                release_seen = True
                                if row.amount != remaining_before_movement or remaining_before_movement <= 0:
                                    self._issue(issues, "RESERVATION_RELEASE_AMOUNT_MISMATCH", row.id,
                                                "La liberación debe ser exactamente igual al remanente disponible.")
                                event = session.get(PaperExecutionEventModel, row.execution_event_id)
                                if event is None or event.order_id != row.order_id:
                                    self._issue(issues, "RESERVATION_RELEASE_REFERENCE", row.id,
                                                "La liberación no referencia un evento de la misma orden.")
                                else:
                                    if event.to_status not in terminal_statuses:
                                        self._issue(issues, "RESERVATION_RELEASE_NOT_TERMINAL", row.id,
                                                    "El evento de liberación no lleva la orden a un estado terminal.")
                                    else:
                                        release_terminal_status = event.to_status
                    state = session.scalar(select(PaperCashReservationStateModel).where(
                        PaperCashReservationStateModel.reservation_id == reservation.id))
                    lifecycle = session.scalar(select(PaperOrderLifecycleModel).where(
                        PaperOrderLifecycleModel.order_id == reservation.order_id))
                    if lifecycle is None or lifecycle.status not in {
                        "AWAITING_PRICE", "OPEN", "PARTIALLY_FILLED", "FILLED",
                        "CANCELLED", "EXPIRED", "REJECTED",
                    }:
                        self._issue(issues, "RESERVATION_LIFECYCLE_MISSING", reservation.id,
                                    "La reserva no tiene una proyección de ciclo de vida reconocida.")
                    elif remaining > 0 and lifecycle.status not in {
                        "AWAITING_PRICE", "OPEN", "PARTIALLY_FILLED",
                    }:
                        self._issue(issues, "ACTIVE_RESERVATION_TERMINAL_ORDER", reservation.id,
                                    "Una orden terminal conserva efectivo reservado.")
                    if (release_terminal_status is not None and lifecycle is not None
                            and lifecycle.status != release_terminal_status):
                        self._issue(issues, "RESERVATION_RELEASE_LIFECYCLE_MISMATCH", reservation.id,
                                    "El estado terminal del evento de liberación no coincide con el ciclo de vida actual.")
                    if remaining > 0:
                        active_reserved_reconstructed += remaining
                    expected_status = "ACTIVE" if remaining > 0 else "RESOLVED"
                    if state is None or state.remaining_amount != remaining or state.status != expected_status:
                        self._issue(issues, "RESERVATION_PROJECTION_MISMATCH", reservation.id,
                                    "La proyección no coincide con el historial append-only.")
                    if legacy_closed_seen:
                        # Preserve the historical header state without pretending
                        # LEGACY_CLOSED was a modern RELEASED or CONSUMED movement.
                        expected_reservation_status = (
                            reservation.status
                            if legacy_closed_valid and reservation.status in {"RELEASED", "CONSUMED"}
                            else None
                        )
                    elif remaining > 0:
                        expected_reservation_status = "ACTIVE"
                    elif released_total > 0 and consumed_total + released_total == reservation.amount:
                        expected_reservation_status = "RELEASED"
                    elif consumed_total == reservation.amount and released_total == 0:
                        expected_reservation_status = "CONSUMED"
                    else:
                        expected_reservation_status = None
                    if reservation.status != expected_reservation_status:
                        self._issue(issues, "RESERVATION_STATUS_MISMATCH", reservation.id,
                                    "El estado ACTIVE/RELEASED/CONSUMED no coincide con el historial económico reconstruido.")

                if active_reserved_reconstructed > ledger_running_balance:
                    self._issue(issues, "RESERVATIONS_EXCEED_LEDGER_CASH", portfolio.id,
                                "El efectivo reservado reconstruido supera el saldo del libro.")
                for fill_id in consumed_by_fill:
                    if fill_id not in fills_by_id:
                        self._issue(issues, "ORPHAN_RESERVATION_CONSUMPTION", fill_id,
                                    "Consumo de reserva asociado a un fill inexistente en la cartera.")

                return PaperReconciliationReport(
                    status="INCONSISTENT" if issues else "CONSISTENT",
                    contract_version="1",
                    portfolio_id=portfolio.id,
                    captured_at=captured_at,
                    ledger_entries_checked=len(entries),
                    fills_checked=len(fills),
                    asset_movements_checked=len(movements),
                    reservations_checked=len(reservations),
                    reservation_movements_checked=len(reservation_movements),
                    issues=tuple(issues),
                )

    @staticmethod
    def _issue(issues: list[PaperReconciliationIssue], code: str,
               reference: str, description: str) -> None:
        issues.append(PaperReconciliationIssue(
            code=code, reference=reference, description=description
        ))
