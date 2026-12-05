from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.db.models import LedgerEntryModel, PortfolioModel
from app.db.session import SessionLocal, persistence_backend
from app.schemas.portfolio import (
    CreatePortfolioRequest,
    LedgerEntry,
    LedgerMovementRequest,
    PortfolioResponse,
)


class PortfolioAlreadyExistsError(Exception):
    pass


class PortfolioNotFoundError(Exception):
    pass


class InsufficientBalanceError(Exception):
    pass


class IdempotencyConflictError(Exception):
    pass


class PortfolioService:
    """Transactional virtual portfolio ledger backed by SQLAlchemy."""

    def __init__(self, session_factory: sessionmaker[Session] = SessionLocal) -> None:
        self._session_factory = session_factory

    def create(self, request: CreatePortfolioRequest) -> PortfolioResponse:
        portfolio_id = uuid4()
        try:
            with self._session_factory.begin() as session:
                portfolio = PortfolioModel(
                    id=str(portfolio_id),
                    singleton_key=1,
                    currency=request.currency,
                    initial_balance=request.initial_balance,
                )
                session.add(portfolio)
                session.flush()
                session.add(
                    LedgerEntryModel(
                        id=str(uuid4()),
                        portfolio_id=str(portfolio_id),
                        entry_type="INITIAL_DEPOSIT",
                        amount=request.initial_balance,
                        currency=request.currency,
                        description="Capital inicial de la cartera virtual",
                        idempotency_key=f"portfolio-initial:{portfolio_id}",
                    )
                )
                session.flush()
        except IntegrityError as exc:
            raise PortfolioAlreadyExistsError from exc
        return self.get()

    def deposit(self, request: LedgerMovementRequest) -> PortfolioResponse:
        return self._record_movement("DEPOSIT", request)

    def withdraw(self, request: LedgerMovementRequest) -> PortfolioResponse:
        return self._record_movement("WITHDRAWAL", request)

    def _record_movement(
        self, entry_type: str, request: LedgerMovementRequest
    ) -> PortfolioResponse:
        try:
            with self._session_factory.begin() as session:
                portfolio = session.scalar(
                    select(PortfolioModel)
                    .where(PortfolioModel.singleton_key == 1)
                    .with_for_update()
                )
                if portfolio is None:
                    raise PortfolioNotFoundError

                existing = session.scalar(
                    select(LedgerEntryModel).where(
                        LedgerEntryModel.idempotency_key == request.idempotency_key
                    )
                )
                signed_amount = (
                    request.amount if entry_type == "DEPOSIT" else -request.amount
                )
                if existing is not None:
                    if (
                        existing.portfolio_id != portfolio.id
                        or existing.entry_type != entry_type
                        or existing.amount != signed_amount
                        or existing.description != request.description
                    ):
                        raise IdempotencyConflictError
                    return self._response_from_session(session, portfolio)

                current_balance = session.scalar(
                    select(__import__("sqlalchemy").func.coalesce(
                        __import__("sqlalchemy").func.sum(LedgerEntryModel.amount), 0
                    )).where(LedgerEntryModel.portfolio_id == portfolio.id)
                )
                current_balance = Decimal(str(current_balance or 0))
                if entry_type == "WITHDRAWAL" and request.amount > current_balance:
                    raise InsufficientBalanceError

                session.add(
                    LedgerEntryModel(
                        id=str(uuid4()),
                        portfolio_id=portfolio.id,
                        entry_type=entry_type,
                        amount=signed_amount,
                        currency=portfolio.currency,
                        description=request.description,
                        idempotency_key=request.idempotency_key,
                    )
                )
                session.flush()
        except IntegrityError as exc:
            # A concurrent request may have claimed the same idempotency key.
            raise IdempotencyConflictError from exc
        return self.get()

    def _response_from_session(
        self, session: Session, portfolio: PortfolioModel
    ) -> PortfolioResponse:
        entries = session.scalars(
            select(LedgerEntryModel)
            .where(LedgerEntryModel.portfolio_id == portfolio.id)
            .order_by(LedgerEntryModel.created_at, LedgerEntryModel.id)
        ).all()
        return self._build_response(portfolio, entries)

    def get(self) -> PortfolioResponse:
        with self._session_factory() as session:
            portfolio = session.scalar(
                select(PortfolioModel)
                .options(selectinload(PortfolioModel.ledger))
                .where(PortfolioModel.singleton_key == 1)
            )
            if portfolio is None:
                raise PortfolioNotFoundError
            entries = sorted(
                portfolio.ledger, key=lambda item: (item.created_at, item.id)
            )
            return self._build_response(portfolio, entries)

    def _build_response(
        self, portfolio: PortfolioModel, entries: list[LedgerEntryModel]
    ) -> PortfolioResponse:
        ledger = tuple(
            LedgerEntry(
                id=UUID(entry.id),
                entry_type=entry.entry_type,
                amount=entry.amount,
                currency=entry.currency,
                description=entry.description,
                created_at=entry.created_at,
            )
            for entry in entries
        )
        balance = sum((entry.amount for entry in ledger), Decimal("0"))
        return PortfolioResponse(
            id=UUID(portfolio.id),
            currency=portfolio.currency,
            initial_balance=portfolio.initial_balance,
            available_balance=balance,
            ledger=ledger,
            persistence=persistence_backend(),
        )

    def reset_for_tests(self) -> None:
        """Clear local test data; never exposed as an API operation."""
        from app.db.base import Base
        from app.db.session import engine

        Base.metadata.create_all(bind=engine)
        with self._session_factory.begin() as session:
            session.query(LedgerEntryModel).delete()
            session.query(PortfolioModel).delete()


portfolio_service = PortfolioService()
