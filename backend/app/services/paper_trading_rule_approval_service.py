"""Internal approval workflow for immutable, versioned paper Spot market rules.

No HTTP endpoint is exposed. Source provenance is mandatory and approval remains
an internal trusted operation until operator authentication is implemented.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import PaperTradingRuleModel


class TradingRuleNotFoundError(Exception):
    pass


class TradingRuleStateError(Exception):
    pass


class TradingRuleApprovalConflictError(Exception):
    pass


class TradingRuleInputError(Exception):
    pass


@dataclass(frozen=True)
class TradingRuleSnapshot:
    id: UUID
    symbol: str
    quote_currency: str
    base_asset: str | None
    version: int
    provider: str
    source_reference: str
    captured_at: datetime
    tick_size: Decimal
    min_price: Decimal | None
    max_price: Decimal | None
    step_size: Decimal
    min_quantity: Decimal
    max_quantity: Decimal
    min_notional: Decimal
    percent_price_multiplier_up: Decimal | None
    percent_price_multiplier_down: Decimal | None
    percent_price_avg_price_mins: int | None
    validation_status: str
    status: str
    created_at: datetime
    approved_at: datetime | None
    approved_by: str | None
    approval_reason: str | None


class PaperTradingRuleApprovalService:
    """Create rule drafts and atomically approve one immutable version per market."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para las reglas PAPER.")
        self._session_factory = session_factory

    def create_draft(
        self,
        *,
        symbol: str,
        quote_currency: str,
        base_asset: str | None = None,
        provider: str,
        source_reference: str,
        captured_at: datetime,
        tick_size: Decimal,
        min_price: Decimal,
        max_price: Decimal,
        step_size: Decimal,
        min_quantity: Decimal,
        max_quantity: Decimal,
        min_notional: Decimal,
        percent_price_multiplier_up: Decimal | None = None,
        percent_price_multiplier_down: Decimal | None = None,
        percent_price_avg_price_mins: int | None = None,
        validation_status: str = "PENDING",
    ) -> TradingRuleSnapshot:
        normalized_symbol = symbol.strip().upper()
        normalized_quote = quote_currency.strip().upper()
        source_provider = provider.strip()
        source_ref = source_reference.strip()
        normalized_base = base_asset.strip().upper() if isinstance(base_asset, str) else ""
        if (
            not normalized_symbol or len(normalized_symbol) > 32
            or normalized_quote != "USDT"
            or not normalized_base or len(normalized_base) > 20
            or normalized_base == normalized_quote
            or not normalized_base.isascii() or not normalized_base.isalnum()
            or not source_provider or len(source_provider) > 32
            or not source_ref or len(source_ref) > 500
            or not isinstance(captured_at, datetime)
            or validation_status not in {"PENDING", "VALIDATED"}
        ):
            raise TradingRuleInputError(
                "Símbolo Spot USDT, activo base explícito, proveedor, referencia de fuente y captura UTC son obligatorios."
            )

        percent_values = (percent_price_multiplier_up, percent_price_multiplier_down, percent_price_avg_price_mins)
        percent_present = tuple(value is not None for value in percent_values)
        if any(percent_present) and not all(percent_present):
            raise TradingRuleInputError("PERCENT_PRICE requiere multiplicadores e intervalo completos.")
        if all(percent_present):
            if (
                not isinstance(percent_price_multiplier_up, Decimal)
                or not percent_price_multiplier_up.is_finite()
                or percent_price_multiplier_up <= 0
                or not isinstance(percent_price_multiplier_down, Decimal)
                or not percent_price_multiplier_down.is_finite()
                or percent_price_multiplier_down <= 0
                or isinstance(percent_price_avg_price_mins, bool)
                or not isinstance(percent_price_avg_price_mins, int)
                or percent_price_avg_price_mins < 0
            ):
                raise TradingRuleInputError("PERCENT_PRICE contiene parámetros inválidos.")
            validation_status = "PENDING"

        numeric_values = (tick_size, min_price, max_price, step_size, min_quantity, max_quantity, min_notional)
        if (
            not isinstance(min_price, Decimal) or not min_price.is_finite() or min_price < 0
            or not isinstance(max_price, Decimal) or not max_price.is_finite() or max_price < 0
            or (max_price > 0 and min_price > max_price)
        ):
            raise TradingRuleInputError("PRICE_FILTER requiere min_price/max_price capturados y coherentes; cero indica límite desactivado.")
        if any(not isinstance(value, Decimal) or not value.is_finite() for value in numeric_values):
            raise TradingRuleInputError("Todos los filtros deben ser Decimal finitos.")
        if any(
            value.as_tuple().exponent < -8
            or len(value.as_tuple().digits) > 24
            or max(0, len(value.as_tuple().digits) + value.as_tuple().exponent) > 16
            for value in numeric_values
        ):
            raise TradingRuleInputError(
                "Los filtros superan la precisión Numeric(24,8) soportada."
            )
        if (
            tick_size <= 0 or min_price < 0 or max_price < 0 or (max_price > 0 and min_price > max_price) or step_size <= 0 or min_quantity <= 0
            or max_quantity < min_quantity or min_notional <= 0
        ):
            raise TradingRuleInputError("Los filtros deben ser positivos y los límites coherentes.")

        captured = self._utc(captured_at)
        try:
            with self._session_factory.begin() as session:
                latest_version = session.scalar(
                    select(func.max(PaperTradingRuleModel.version)).where(
                        PaperTradingRuleModel.symbol == normalized_symbol,
                        PaperTradingRuleModel.quote_currency == normalized_quote,
                    )
                )
                rule = PaperTradingRuleModel(
                    id=str(uuid4()),
                    symbol=normalized_symbol,
                    quote_currency=normalized_quote,
                    base_asset=normalized_base,
                    version=(latest_version or 0) + 1,
                    provider=source_provider,
                    source_reference=source_ref,
                    captured_at=captured,
                    tick_size=tick_size,
                    step_size=step_size,
                    min_quantity=min_quantity,
                    max_quantity=max_quantity,
                    min_notional=min_notional,
                    min_price=min_price,
                    max_price=max_price,
                    percent_price_multiplier_up=percent_price_multiplier_up,
                    percent_price_multiplier_down=percent_price_multiplier_down,
                    percent_price_avg_price_mins=percent_price_avg_price_mins,
                    validation_status=validation_status,
                    status="DRAFT",
                    created_at=datetime.now(timezone.utc),
                    approved_at=None,
                    approved_by=None,
                    approval_reason=None,
                )
                session.add(rule)
                session.flush()
                return self._snapshot(rule)
        except IntegrityError as exc:
            raise TradingRuleApprovalConflictError(
                "Conflicto al crear la versión de reglas; consulta y reintenta."
            ) from exc

    def approve(
        self,
        rule_id: UUID,
        *,
        approved_by: str,
        approval_reason: str,
        now: datetime | None = None,
    ) -> TradingRuleSnapshot:
        actor = approved_by.strip()
        reason = approval_reason.strip()
        if not actor or len(actor) > 128 or not reason or len(reason) > 500:
            raise TradingRuleInputError("Responsable y motivo de aprobación son obligatorios.")
        approved_at = self._utc(now or datetime.now(timezone.utc))
        try:
            with self._session_factory.begin() as session:
                # Lock the market key, not only the draft row. Two approvals for
                # different drafts of the same market otherwise lock different
                # rows and can both observe an empty APPROVED set.
                market_key = session.execute(
                    select(
                        PaperTradingRuleModel.symbol,
                        PaperTradingRuleModel.quote_currency,
                    ).where(PaperTradingRuleModel.id == str(rule_id))
                ).one_or_none()
                if market_key is None:
                    raise TradingRuleNotFoundError
                if session.bind is not None and session.bind.dialect.name == "postgresql":
                    session.execute(
                        text("SELECT pg_advisory_xact_lock(hashtextextended(:market_key, 0))"),
                        {"market_key": f"{market_key.symbol}:{market_key.quote_currency}"},
                    )
                target = session.scalar(
                    select(PaperTradingRuleModel)
                    .where(PaperTradingRuleModel.id == str(rule_id))
                    .with_for_update()
                )
                if target is None:
                    raise TradingRuleNotFoundError
                if target.status == "APPROVED":
                    if target.approved_by == actor and target.approval_reason == reason:
                        return self._snapshot(target)
                    raise TradingRuleStateError("La regla ya está aprobada e inmutable.")
                if target.status != "DRAFT":
                    raise TradingRuleStateError("Solo se puede aprobar una regla DRAFT.")
                if target.validation_status != "VALIDATED":
                    raise TradingRuleStateError(
                        "La regla tiene validación pendiente; no se puede aprobar."
                    )

                current = session.scalars(
                    select(PaperTradingRuleModel)
                    .where(
                        PaperTradingRuleModel.symbol == target.symbol,
                        PaperTradingRuleModel.quote_currency == target.quote_currency,
                        PaperTradingRuleModel.status == "APPROVED",
                    )
                    .with_for_update()
                ).all()
                for previous in current:
                    previous.status = "RETIRED"
                session.flush()

                target.status = "APPROVED"
                target.approved_at = approved_at
                target.approved_by = actor
                target.approval_reason = reason
                session.flush()
                return self._snapshot(target)
        except IntegrityError as exc:
            raise TradingRuleApprovalConflictError(
                "Otra aprobación concurrente ganó para este mercado."
            ) from exc

    def get_approved(
        self, *, symbol: str, quote_currency: str = "USDT"
    ) -> TradingRuleSnapshot | None:
        with self._session_factory() as session:
            rows = session.scalars(
                select(PaperTradingRuleModel).where(
                    PaperTradingRuleModel.symbol == symbol.strip().upper(),
                    PaperTradingRuleModel.quote_currency == quote_currency.strip().upper(),
                    PaperTradingRuleModel.status == "APPROVED",
                )
            ).all()
            if len(rows) > 1:
                raise TradingRuleApprovalConflictError(
                    "Hay más de una regla aprobada para el mismo mercado."
                )
            return self._snapshot(rows[0]) if rows else None

    @staticmethod
    def _snapshot(rule: PaperTradingRuleModel) -> TradingRuleSnapshot:
        return TradingRuleSnapshot(
            id=UUID(rule.id),
            symbol=rule.symbol,
            quote_currency=rule.quote_currency,
            base_asset=rule.base_asset,
            version=rule.version,
            provider=rule.provider,
            source_reference=rule.source_reference,
            captured_at=rule.captured_at,
            tick_size=rule.tick_size,
            min_price=rule.min_price,
            max_price=rule.max_price,
            step_size=rule.step_size,
            min_quantity=rule.min_quantity,
            max_quantity=rule.max_quantity,
            min_notional=rule.min_notional,
            percent_price_multiplier_up=rule.percent_price_multiplier_up,
            percent_price_multiplier_down=rule.percent_price_multiplier_down,
            percent_price_avg_price_mins=rule.percent_price_avg_price_mins,
            validation_status=rule.validation_status,
            status=rule.status,
            created_at=rule.created_at,
            approved_at=rule.approved_at,
            approved_by=rule.approved_by,
            approval_reason=rule.approval_reason,
        )

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise TradingRuleInputError("El timestamp debe incluir una zona horaria explícita.")
        return value.astimezone(timezone.utc)

