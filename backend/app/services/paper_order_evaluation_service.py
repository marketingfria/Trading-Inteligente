"""Read-only pre-trade evaluation for paper order intents.

PERCENT_PRICE reference selection is performed outside DB transactions and locks.
The order and approved rule are re-read under lock before their result is trusted.
This service appends audit decisions only; it never reserves cash or executes.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    PaperOrderEvaluationModel,
    PaperOrderLifecycleModel,
    PaperOrderModel,
    PaperTradingRuleModel,
    PortfolioModel,
)
from app.services.market_data_service import MarketDataService, MarketQuoteError
from app.services.paper_trading_rule_approval_service import (
    PaperTradingRuleApprovalService,
)
from app.services.percent_price_evaluator import PercentPriceEvaluator
from app.services.percent_price_reference_selector import (
    PercentPriceReferenceSelector,
)


class EvaluationPortfolioMissingError(Exception):
    pass


class EvaluationOrderNotFoundError(Exception):
    pass


class EvaluationOrderLifecycleMissingError(Exception):
    pass


class PaperOrderEvaluationService:
    """Append-only evaluator; policy absence and uncertain filters always block."""

    def __init__(
        self,
        market_data: MarketDataService,
        session_factory: sessionmaker[Session],
        feed_message_max_age: timedelta = timedelta(seconds=10),
        feed_message_future_tolerance: timedelta = timedelta(seconds=2),
        percent_price_selector: PercentPriceReferenceSelector | None = None,
        percent_price_evaluator: PercentPriceEvaluator | None = None,
    ) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para evaluar órdenes PAPER.")
        if feed_message_max_age <= timedelta(0) or feed_message_future_tolerance < timedelta(0):
            raise ValueError("Las ventanas temporales del feed deben ser válidas.")
        self._market_data = market_data
        self._session_factory = session_factory
        self._feed_message_max_age = feed_message_max_age
        self._feed_message_future_tolerance = feed_message_future_tolerance
        self._percent_price_selector = percent_price_selector or PercentPriceReferenceSelector()
        self._percent_price_evaluator = percent_price_evaluator or PercentPriceEvaluator()

    def evaluate(
        self,
        order_id: UUID,
        *,
        feed_enabled: bool,
        feed_active: bool,
        connected: bool,
        last_message_at_by_symbol: dict[str, datetime],
        now: datetime | None = None,
    ) -> dict:
        current = self._utc(now or datetime.now(timezone.utc))
        if not isinstance(last_message_at_by_symbol, dict):
            raise ValueError("Se requiere la frescura del feed por símbolo.")

        # Phase 1: take detached snapshots. Never perform network I/O while holding
        # a transaction or row lock.
        with self._session_factory() as session:
            initial_order = session.get(PaperOrderModel, str(order_id))
            if initial_order is None:
                raise EvaluationOrderNotFoundError
            initial_lifecycle = session.scalar(
                select(PaperOrderLifecycleModel).where(
                    PaperOrderLifecycleModel.order_id == initial_order.id
                )
            )
            if initial_lifecycle is None:
                raise EvaluationOrderLifecycleMissingError(
                    "La orden no tiene una proyección de lifecycle verificable."
                )
            order_snapshot = (
                initial_order.id, initial_order.portfolio_id, initial_order.symbol,
                initial_order.side, initial_order.trade_action, initial_order.order_type,
                initial_order.quantity, initial_order.stop_price,
                initial_order.limit_price,
            )
            lifecycle_snapshot = (
                initial_lifecycle.id, initial_lifecycle.status, initial_lifecycle.version,
            )
            rule_row = session.scalar(
                select(PaperTradingRuleModel).where(
                    PaperTradingRuleModel.symbol == initial_order.symbol,
                    PaperTradingRuleModel.quote_currency == "USDT",
                    PaperTradingRuleModel.status == "APPROVED",
                )
            )
            rule_snapshot = (
                PaperTradingRuleApprovalService._snapshot(rule_row)
                if rule_row is not None else None
            )
            symbol_message_at = last_message_at_by_symbol.get(initial_order.symbol)

        last_message = (
            self._utc(symbol_message_at) if symbol_message_at is not None else None
        )
        percent_reference = None
        percent_result = None
        percent_error = None
        has_percent_filter = bool(
            rule_snapshot is not None
            and rule_snapshot.percent_price_multiplier_up is not None
            and rule_snapshot.percent_price_multiplier_down is not None
            and rule_snapshot.percent_price_avg_price_mins is not None
        )
        feed_precheck_ok = (
            feed_enabled and feed_active and connected and last_message is not None
            and current - last_message <= self._feed_message_max_age
            and current - last_message >= -self._feed_message_future_tolerance
        )
        if (
            has_percent_filter and initial_order.order_type == "LIMIT"
            and initial_order.limit_price is not None and feed_precheck_ok
        ):
            try:
                percent_reference = self._percent_price_selector.get_reference(
                    initial_order.symbol,
                    avg_price_mins=rule_snapshot.percent_price_avg_price_mins,
                )
                percent_result = self._percent_price_evaluator.evaluate(
                    rule=rule_snapshot,
                    reference=percent_reference,
                    order_price=initial_order.limit_price,
                    now=current,
                )
                if not percent_result.accepted:
                    percent_error = percent_result.reason
            except Exception:
                # Provider/selector failures are deliberately collapsed to a
                # stable fail-closed audit reason; no order state is changed.
                percent_error = "PERCENT_PRICE_REFERENCE_UNAVAILABLE"

        with self._session_factory.begin() as session:
            # Keep global lock order identical to PaperOrderService.cancel().
            portfolio = session.scalar(
                select(PortfolioModel)
                .where(PortfolioModel.singleton_key == 1)
                .with_for_update()
            )
            if portfolio is None:
                raise EvaluationPortfolioMissingError

            order = session.scalar(
                select(PaperOrderModel)
                .where(
                    PaperOrderModel.id == str(order_id),
                    PaperOrderModel.portfolio_id == portfolio.id,
                )
                .with_for_update()
            )
            if order is None:
                raise EvaluationOrderNotFoundError

            # Refresh wall-clock time after external I/O and lock acquisition.
            # An explicitly supplied "now" remains deterministic for tests.
            evaluation_time = self._utc(now or datetime.now(timezone.utc))

            current_order_snapshot = (
                order.id, order.portfolio_id, order.symbol, order.side,
                order.trade_action, order.order_type, order.quantity,
                order.stop_price, order.limit_price,
            )
            lifecycle = session.scalar(
                select(PaperOrderLifecycleModel)
                .where(PaperOrderLifecycleModel.order_id == order.id)
                .with_for_update()
            )
            if lifecycle is None:
                raise EvaluationOrderLifecycleMissingError(
                    "La orden perdió su proyección de lifecycle durante la evaluación."
                )
            current_lifecycle_snapshot = (
                lifecycle.id, lifecycle.status, lifecycle.version,
            )
            order_changed = (
                current_order_snapshot != order_snapshot
                or current_lifecycle_snapshot != lifecycle_snapshot
            )

            # Re-lock and compare the exact approved rule version after the
            # external reference lookup (TOCTOU protection).
            current_rule = None
            rule_changed = False
            if rule_snapshot is not None:
                current_rule = session.scalar(
                    select(PaperTradingRuleModel)
                    .where(PaperTradingRuleModel.id == str(rule_snapshot.id))
                    .with_for_update()
                )
                rule_changed = (
                    current_rule is None
                    or current_rule.status != "APPROVED"
                    or current_rule.validation_status != "VALIDATED"
                    or current_rule.version != rule_snapshot.version
                    or current_rule.symbol != rule_snapshot.symbol
                    or current_rule.percent_price_multiplier_up != rule_snapshot.percent_price_multiplier_up
                    or current_rule.percent_price_multiplier_down != rule_snapshot.percent_price_multiplier_down
                    or current_rule.percent_price_avg_price_mins != rule_snapshot.percent_price_avg_price_mins
                )
            else:
                # A rule may become APPROVED after the detached pre-read. Recheck
                # by market under lock so a newly introduced dynamic filter is
                # visible in the audit and cannot be mistaken for "no filter".
                current_rule = session.scalar(
                    select(PaperTradingRuleModel)
                    .where(
                        PaperTradingRuleModel.symbol == order.symbol,
                        PaperTradingRuleModel.quote_currency == "USDT",
                        PaperTradingRuleModel.status == "APPROVED",
                    )
                    .with_for_update()
                )
                if current_rule is not None:
                    rule_changed = True
                    has_percent_filter = (
                        current_rule.percent_price_multiplier_up is not None
                        and current_rule.percent_price_multiplier_down is not None
                        and current_rule.percent_price_avg_price_mins is not None
                    )
                    if has_percent_filter:
                        percent_error = "RULE_CHANGED_DURING_EVALUATION"

            quote = None
            if lifecycle.status == "CANCELLED":
                decision = "CANCELLED"
                reason = "La intención fue cancelada antes de la evaluación."
            elif lifecycle.status != "AWAITING_PRICE":
                decision = "BLOCKED_RISK_POLICY"
                reason = (
                    "La orden no está en AWAITING_PRICE según su lifecycle; "
                    "no corresponde una nueva evaluación previa."
                )
            elif order_changed:
                decision = "BLOCKED_RISK_POLICY"
                reason = "La orden cambió durante la evaluación; se requiere una nueva evaluación."
            elif order.trade_action is None:
                decision = "BLOCKED_RISK_POLICY"
                reason = "TRADE_ACTION_UNRESOLVED: la orden histórica no tiene BUY/SELL explícito."
            elif order.trade_action != "BUY":
                decision = "BLOCKED_RISK_POLICY"
                reason = "TRADE_ACTION_NOT_ENABLED: SELL no está habilitada en esta fase Spot."
            elif order.side != "LONG":
                decision = "BLOCKED_RISK_POLICY"
                reason = "STRATEGY_SIDE_NOT_ENABLED: SHORT no está habilitado para ejecución Spot."
            elif (
                not feed_enabled or not feed_active or not connected or last_message is None
                or evaluation_time - last_message > self._feed_message_max_age
                or evaluation_time - last_message < -self._feed_message_future_tolerance
            ):
                decision = "WAITING_FOR_FEED"
                reason = (
                    "El feed no está habilitado, activo, conectado y con un mensaje "
                    "reciente (máximo 10 s; tolerancia futura 2 s)."
                )
            else:
                try:
                    quote = self._market_data.get_latest_quote(
                        order.symbol, now=evaluation_time, session=session
                    )
                except MarketQuoteError:
                    decision = "WAITING_FOR_PRICE"
                    reason = "No hay una cotización vigente y válida para el símbolo."
                else:
                    # Re-check dynamic reference freshness at the decision time;
                    # provider latency must not make an old PERCENT_PRICE sample valid.
                    if percent_reference is not None and rule_snapshot is not None:
                        percent_result = self._percent_price_evaluator.evaluate(
                            rule=rule_snapshot,
                            reference=percent_reference,
                            order_price=order.limit_price,
                            now=evaluation_time,
                        )
                        if not percent_result.accepted:
                            percent_error = percent_result.reason
                    reference_price = quote.ask_price
                    if order.order_type == "LIMIT":
                        limit_met = reference_price <= order.limit_price
                        if not limit_met:
                            decision = "LIMIT_NOT_MET"
                            reason = "El precio de referencia aún no satisface el límite."
                        elif has_percent_filter and (
                            rule_changed or percent_error is not None or percent_result is None
                        ):
                            decision = "BLOCKED_RISK_POLICY"
                            reason = (
                                "PERCENT_PRICE no pudo verificarse de forma vigente "
                                "contra la versión aprobada de la regla: "
                                + (percent_error or "RULE_CHANGED_DURING_EVALUATION")
                            )
                        else:
                            decision = "BLOCKED_RISK_POLICY"
                            reason = (
                                "La cotización y los filtros dinámicos son válidos, pero "
                                "no existe una política de riesgo interna aprobada."
                            )
                    else:
                        decision = "BLOCKED_RISK_POLICY"
                        reason = (
                            "Precio de referencia disponible, pero no existe una "
                            "política de riesgo interna aprobada."
                        )

            quote_key = (
                "|".join((
                    quote.provider, quote.source_event_at.isoformat(),
                    quote.received_at.isoformat(), str(quote.bid_price),
                    str(quote.ask_price), str(quote.last_price),
                ))
                if quote is not None else f"NO_QUOTE:{decision}"
            )
            percent_key = (
                f"{rule_snapshot.version}:{percent_reference.source}:"
                f"{percent_reference.source_timestamp.isoformat()}:{percent_reference.price}"
                if percent_reference is not None and rule_snapshot is not None
                else f"PERCENT_PRICE:{percent_error or 'NOT_APPLICABLE'}"
            )
            audit_rule = rule_snapshot or current_rule
            rule_key = (
                "NO_RULE" if audit_rule is None else "|".join((
                    str(audit_rule.id), str(audit_rule.version),
                    str(audit_rule.validation_status), str(audit_rule.status),
                    str(audit_rule.tick_size), str(audit_rule.min_price),
                    str(audit_rule.max_price), str(audit_rule.step_size),
                    str(audit_rule.min_quantity), str(audit_rule.max_quantity),
                    str(audit_rule.min_notional),
                    str(audit_rule.percent_price_multiplier_up),
                    str(audit_rule.percent_price_multiplier_down),
                    str(audit_rule.percent_price_avg_price_mins),
                ))
            )
            order_key = "|".join((
                order.id, order.symbol, order.side, str(order.trade_action),
                order.order_type, str(order.quantity), str(order.stop_price),
                str(order.limit_price),
            ))
            feed_key = "|".join((
                str(bool(feed_enabled)),
                str(bool(feed_active)),
                str(bool(connected)),
                last_message.isoformat() if last_message is not None else "NO_FEED_MESSAGE",
            ))
            raw_key = (
                f"{order_key}|{quote_key}|{rule_key}|{percent_key}|"
                f"{feed_key}|{decision}"
            )
            idempotency_key = "eval-" + sha256(raw_key.encode("utf-8")).hexdigest()
            prior = session.scalar(
                select(PaperOrderEvaluationModel).where(
                    PaperOrderEvaluationModel.idempotency_key == idempotency_key
                )
            )
            if prior is not None:
                return {**prior.payload, "evaluation_id": prior.id}

            market_reference_price = None
            if quote is not None:
                market_reference_price = quote.ask_price if order.trade_action == "BUY" else None

            evaluation_id = str(uuid4())
            rule_payload = None
            if audit_rule is not None:
                rule_payload = {
                    "id": str(audit_rule.id),
                    "symbol": audit_rule.symbol,
                    "base_asset": audit_rule.base_asset,
                    "quote_currency": audit_rule.quote_currency,
                    "version": audit_rule.version,
                    "provider": audit_rule.provider,
                    "source_reference": audit_rule.source_reference,
                    "captured_at": audit_rule.captured_at.isoformat(),
                    "tick_size": str(audit_rule.tick_size),
                    "min_price": str(audit_rule.min_price) if audit_rule.min_price is not None else None,
                    "max_price": str(audit_rule.max_price) if audit_rule.max_price is not None else None,
                    "step_size": str(audit_rule.step_size),
                    "min_quantity": str(audit_rule.min_quantity),
                    "max_quantity": str(audit_rule.max_quantity),
                    "min_notional": str(audit_rule.min_notional),
                    "percent_price_multiplier_up": (
                        str(audit_rule.percent_price_multiplier_up)
                        if audit_rule.percent_price_multiplier_up is not None else None
                    ),
                    "percent_price_multiplier_down": (
                        str(audit_rule.percent_price_multiplier_down)
                        if audit_rule.percent_price_multiplier_down is not None else None
                    ),
                    "percent_price_avg_price_mins": audit_rule.percent_price_avg_price_mins,
                    "validation_status": audit_rule.validation_status,
                    "status": audit_rule.status,
                    "approved_at": audit_rule.approved_at.isoformat() if audit_rule.approved_at else None,
                    "approved_by": audit_rule.approved_by,
                    "approval_reason": audit_rule.approval_reason,
                }
            payload = {
                "evaluation_id": evaluation_id,
                "order_id": order.id,
                "symbol": order.symbol,
                "side": order.side,
                "trade_action": order.trade_action,
                "order_type": order.order_type,
                "quantity": str(order.quantity),
                "stop_price": str(order.stop_price),
                "decision": decision,
                "market_rule": rule_payload,
                "reason": reason,
                "quote_provider": quote.provider if quote else None,
                "quote_source_event_at": quote.source_event_at.isoformat() if quote else None,
                "quote_received_at": quote.received_at.isoformat() if quote else None,
                "bid_price": str(quote.bid_price) if quote else None,
                "ask_price": str(quote.ask_price) if quote else None,
                "last_price": str(quote.last_price) if quote else None,
                "reference_price": str(market_reference_price) if market_reference_price is not None else None,
                "limit_price": str(order.limit_price) if order.limit_price is not None else None,
                "percent_price": {
                    "applicable": has_percent_filter and order.order_type == "LIMIT",
                    "rule_version": rule_snapshot.version if rule_snapshot else (current_rule.version if current_rule else None),
                    "source": percent_reference.source if percent_reference else None,
                    "interval_minutes": percent_reference.interval_minutes if percent_reference else None,
                    "reference_price": str(percent_reference.price) if percent_reference else None,
                    "source_timestamp": percent_reference.source_timestamp.isoformat() if percent_reference else None,
                    "received_at": percent_reference.received_at.isoformat() if percent_reference else None,
                    "lower_bound": str(percent_result.lower_bound) if percent_result and percent_result.lower_bound is not None else None,
                    "upper_bound": str(percent_result.upper_bound) if percent_result and percent_result.upper_bound is not None else None,
                    "accepted": percent_result.accepted if percent_result else (False if percent_error else None),
                    "reason": percent_error or (percent_result.reason if percent_result else "NOT_APPLICABLE"),
                    "metadata": percent_reference.metadata if percent_reference else None,
                    "rule_changed_during_evaluation": rule_changed,
                },
                "feed_last_message_at": last_message.isoformat() if last_message else None,
                "feed_state": {
                    "enabled": feed_enabled,
                    "active": feed_active,
                    "connected": connected,
                },
                "market_symbol_health": "FRESH" if quote is not None else "UNAVAILABLE",
                "risk_policy": "NOT_APPROVED",
                "execution_authorized": False,
                "fills_created": False,
                "positions_changed": False,
                "ledger_changed": False,
                "evaluated_at": evaluation_time.isoformat(),
            }
            session.add(PaperOrderEvaluationModel(
                id=evaluation_id,
                order_id=order.id,
                decision=decision,
                idempotency_key=idempotency_key,
                payload=payload,
                created_at=evaluation_time,
            ))
            session.flush()
            return payload

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
