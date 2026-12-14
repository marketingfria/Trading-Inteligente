"""Internal approval workflow for immutable paper trading cost policies.

No HTTP endpoint is exposed. Approval is an explicit trusted internal operation.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import PaperCostPolicyModel


class CostPolicyNotFoundError(Exception):
    pass


class CostPolicyStateError(Exception):
    pass


class CostPolicyApprovalConflictError(Exception):
    pass


class CostPolicyInputError(Exception):
    pass


@dataclass(frozen=True)
class CostPolicySnapshot:
    id: UUID
    symbol: str
    quote_currency: str
    version: int
    fee_rate: Decimal
    slippage_buffer_rate: Decimal
    status: str
    created_at: datetime
    approved_at: datetime | None
    approved_by: str | None
    approval_reason: str | None


class PaperCostPolicyApprovalService:
    """Create drafts and atomically approve one immutable policy per market."""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        if session_factory is None:
            raise ValueError("Se requiere una fábrica de sesiones para las políticas PAPER.")
        self._session_factory = session_factory

    def create_draft(
        self,
        *,
        symbol: str,
        quote_currency: str,
        fee_rate: Decimal,
        slippage_buffer_rate: Decimal,
    ) -> CostPolicySnapshot:
        normalized_symbol = symbol.strip().upper()
        normalized_quote = quote_currency.strip().upper()
        if (
            not normalized_symbol
            or len(normalized_symbol) > 32
            or not normalized_symbol.endswith(normalized_quote)
            or normalized_quote != "USDT"
        ):
            raise CostPolicyInputError("Solo se admiten símbolos Spot cotizados en USDT.")
        if not isinstance(fee_rate, Decimal) or not isinstance(slippage_buffer_rate, Decimal):
            raise CostPolicyInputError("Las tasas deben ser Decimal.")
        if (
            not fee_rate.is_finite()
            or not slippage_buffer_rate.is_finite()
            or fee_rate < 0
            or fee_rate >= 1
            or slippage_buffer_rate < 0
            or slippage_buffer_rate >= 1
        ):
            raise CostPolicyInputError("Las tasas deben estar entre 0 inclusive y 1 exclusive.")
        if (
            fee_rate.as_tuple().exponent < -10
            or slippage_buffer_rate.as_tuple().exponent < -10
        ):
            raise CostPolicyInputError(
                "Las tasas superan la precisión Numeric(12,10) soportada (10 decimales)."
            )

        try:
            with self._session_factory.begin() as session:
                latest_version = session.scalar(
                    select(func.max(PaperCostPolicyModel.version)).where(
                        PaperCostPolicyModel.symbol == normalized_symbol,
                        PaperCostPolicyModel.quote_currency == normalized_quote,
                    )
                )
                policy = PaperCostPolicyModel(
                    id=str(uuid4()),
                    symbol=normalized_symbol,
                    quote_currency=normalized_quote,
                    version=(latest_version or 0) + 1,
                    fee_rate=fee_rate,
                    slippage_buffer_rate=slippage_buffer_rate,
                    status="DRAFT",
                    created_at=datetime.now(timezone.utc),
                    approved_at=None,
                    approved_by=None,
                    approval_reason=None,
                )
                session.add(policy)
                session.flush()
                return self._snapshot(policy)
        except IntegrityError as exc:
            # Concurrent draft creation can race for the same next version.
            raise CostPolicyApprovalConflictError(
                "Conflicto al crear la siguiente versión; vuelve a consultar y reintenta."
            ) from exc

    def approve(
        self,
        policy_id: UUID,
        *,
        approved_by: str,
        approval_reason: str,
        now: datetime | None = None,
    ) -> CostPolicySnapshot:
        actor = approved_by.strip()
        reason = approval_reason.strip()
        if not actor or len(actor) > 128 or not reason or len(reason) > 500:
            raise CostPolicyInputError("Responsable y motivo de aprobación son obligatorios.")

        approved_at = self._utc(now or datetime.now(timezone.utc))
        try:
            with self._session_factory.begin() as session:
                target = session.scalar(
                    select(PaperCostPolicyModel)
                    .where(PaperCostPolicyModel.id == str(policy_id))
                    .with_for_update()
                )
                if target is None:
                    raise CostPolicyNotFoundError
                if target.status == "APPROVED":
                    if target.approved_by == actor and target.approval_reason == reason:
                        return self._snapshot(target)
                    raise CostPolicyStateError("La política ya está aprobada e inmutable.")
                if target.status != "DRAFT":
                    raise CostPolicyStateError("Solo se puede aprobar una política DRAFT.")

                current_approved = session.scalars(
                    select(PaperCostPolicyModel)
                    .where(
                        PaperCostPolicyModel.symbol == target.symbol,
                        PaperCostPolicyModel.quote_currency == target.quote_currency,
                        PaperCostPolicyModel.status == "APPROVED",
                    )
                    .with_for_update()
                ).all()

                # Retire the prior version before approving the new one. The database
                # partial unique index remains the final concurrency guard.
                for previous in current_approved:
                    previous.status = "RETIRED"
                # Flush retirement first so the partial unique index is released
                # before the new row transitions into APPROVED.
                session.flush()

                target.status = "APPROVED"
                target.approved_at = approved_at
                target.approved_by = actor
                target.approval_reason = reason
                session.flush()
                return self._snapshot(target)
        except IntegrityError as exc:
            raise CostPolicyApprovalConflictError(
                "Otra aprobación concurrente ganó para este mercado; no se aplicó esta aprobación."
            ) from exc

    def get_approved(
        self, *, symbol: str, quote_currency: str = "USDT"
    ) -> CostPolicySnapshot | None:
        with self._session_factory() as session:
            policies = session.scalars(
                select(PaperCostPolicyModel).where(
                    PaperCostPolicyModel.symbol == symbol.strip().upper(),
                    PaperCostPolicyModel.quote_currency == quote_currency.strip().upper(),
                    PaperCostPolicyModel.status == "APPROVED",
                )
            ).all()
            if len(policies) > 1:
                raise CostPolicyApprovalConflictError(
                    "La base de datos contiene más de una política aprobada para el mercado."
                )
            return self._snapshot(policies[0]) if policies else None

    @staticmethod
    def _snapshot(policy: PaperCostPolicyModel) -> CostPolicySnapshot:
        return CostPolicySnapshot(
            id=UUID(policy.id),
            symbol=policy.symbol,
            quote_currency=policy.quote_currency,
            version=policy.version,
            fee_rate=policy.fee_rate,
            slippage_buffer_rate=policy.slippage_buffer_rate,
            status=policy.status,
            created_at=policy.created_at,
            approved_at=policy.approved_at,
            approved_by=policy.approved_by,
            approval_reason=policy.approval_reason,
        )

    @staticmethod
    def _utc(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise CostPolicyInputError("El timestamp de aprobación debe incluir una zona horaria explícita.")
        return value.astimezone(timezone.utc)

