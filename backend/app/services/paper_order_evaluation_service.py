"""Read-only pre-trade evaluation for paper order intents.

This service appends an audit decision only. It never mutates orders, positions,
portfolio balances, exposure reservations, or exchange state.
"""
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import (
    PaperOrderEvaluationModel,
    PaperOrderModel,
    PortfolioModel,
)
from app.db.session import SessionLocal
from app.services.market_data_service import MarketDataService, MarketQuoteError


class EvaluationPortfolioMissingError(Exception):
    pass


class EvaluationOrderNotFoundError(Exception):
    pass


class PaperOrderEvaluationService:
    """Append-only evaluator; policy absence always blocks simulation eligibility."""

    def __init__(
        self,
        market_data: MarketDataService,
        session_factory: sessionmaker[Session] = SessionLocal,
    ) -> None:
        self._market_data = market_data
        self._session_factory = session_factory

    def evaluate(
        self,
        order_id: UUID,
        *,
        feed_enabled: bool,
        feed_active: bool,
        connected: bool,
        now: datetime | None = None,
    ) -> dict:
        current = self._utc(now or datetime.now(timezone.utc))
        quote = None
        if not feed_enabled or not feed_active or not connected:
            decision = "WAITING_FOR_FEED"
            reason = "El feed de mercado no está habilitado, activo y conectado."
        else:
            try:
                # The quote service rechecks its 5-second freshness window.
                quote = self._market_data.get_latest_quote_for_evaluation(
                    # This method is deliberately not assumed to exist; use the
                    # public freshness-checked lookup below.
                    "",
                    now=current,
                )
            except AttributeError:
                quote = None
            except MarketQuoteError:
                quote = None

            # Fetch the actual symbol only after the persisted order is locked
            # below. No client-supplied symbol or price participates.
            decision = "WAITING_FOR_PRICE"
            reason = "No hay una cotización vigente disponible."

        with self._session_factory.begin() as session:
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

            quote = None
            if order.status == "CANCELLED":
                decision = "CANCELLED"
                reason = "La intención fue cancelada antes de la evaluación."
            elif not feed_enabled or not feed_active or not connected:
                decision = "WAITING_FOR_FEED"
                reason = "El feed de mercado no está habilitado, activo y conectado."
            else:
                try:
                    quote = self._market_data.get_latest_quote(order.symbol, now=current)
                except MarketQuoteError:
                    decision = "WAITING_FOR_PRICE"
                    reason = "No hay una cotización vigente y válida para el símbolo."
                else:
                    reference_price = (
                        quote.ask_price if order.side == "LONG" else quote.bid_price
                    )
                    if order.order_type == "LIMIT":
                        limit_met = (
                            reference_price <= order.limit_price
                            if order.side == "LONG"
                            else reference_price >= order.limit_price
                        )
                        if not limit_met:
                            decision = "LIMIT_NOT_MET"
                            reason = "El precio de referencia aún no satisface el límite."
                        else:
                            decision = "BLOCKED_RISK_POLICY"
                            reason = (
                                "La cotización satisface el límite, pero no existe una "
                                "política de riesgo interna aprobada."
                            )
                    else:
                        decision = "BLOCKED_RISK_POLICY"
                        reason = (
                            "Precio de referencia disponible, pero no existe una "
                            "política de riesgo interna aprobada."
                        )

            quote_key = (
                f"{quote.provider}:{quote.source_event_at.isoformat()}"
                if quote is not None
                else f"NO_QUOTE:{decision}"
            )
            raw_key = f"{order.id}|{quote_key}|{decision}"
            idempotency_key = "eval-" + sha256(raw_key.encode("utf-8")).hexdigest()
            prior = session.scalar(
                select(PaperOrderEvaluationModel).where(
                    PaperOrderEvaluationModel.idempotency_key == idempotency_key
                )
            )
            if prior is not None:
                return {**prior.payload, "evaluation_id": prior.id}

            reference_price = None
            if quote is not None:
                reference_price = (
                    quote.ask_price if order.side == "LONG" else quote.bid_price
                )

            evaluation_id = str(uuid4())
            payload = {
                "evaluation_id": evaluation_id,
                "order_id": order.id,
                "symbol": order.symbol,
                "side": order.side,
                "order_type": order.order_type,
                "decision": decision,
                "reason": reason,
                "quote_provider": quote.provider if quote else None,
                "quote_source_event_at": quote.source_event_at.isoformat() if quote else None,
                "bid_price": str(quote.bid_price) if quote else None,
                "ask_price": str(quote.ask_price) if quote else None,
                "reference_price": str(reference_price) if reference_price is not None else None,
                "limit_price": str(order.limit_price) if order.limit_price is not None else None,
                "risk_policy": "NOT_APPROVED",
                "execution_authorized": False,
                "fills_created": False,
                "positions_changed": False,
                "ledger_changed": False,
                "evaluated_at": current.isoformat(),
            }
            session.add(PaperOrderEvaluationModel(
                id=evaluation_id,
                order_id=order.id,
                decision=decision,
                idempotency_key=idempotency_key,
                payload=payload,
                created_at=current,
            ))
            session.flush()
            return payload

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
