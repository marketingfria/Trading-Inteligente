from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload, sessionmaker

from app.db.models import LedgerEntryModel, PortfolioModel
from app.db.session import SessionLocal, persistence_backend
from app.schemas.portfolio import CreatePortfolioRequest, LedgerEntry, PortfolioResponse


class PortfolioAlreadyExistsError(Exception):
    pass


class PortfolioNotFoundError(Exception):
    pass


class PortfolioService:
    """Transactional portfolio ledger backed by SQLAlchemy."""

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

    def get(self) -> PortfolioResponse:
        with self._session_factory() as session:
            portfolio = session.scalar(
                select(PortfolioModel)
                .options(selectinload(PortfolioModel.ledger))
                .where(PortfolioModel.singleton_key == 1)
            )
            if portfolio is None:
                raise PortfolioNotFoundError
            entries = tuple(
                LedgerEntry(
                    id=UUID(entry.id),
                    entry_type=entry.entry_type,
                    amount=entry.amount,
                    currency=entry.currency,
                    description=entry.description,
                    created_at=entry.created_at,
                )
                for entry in sorted(portfolio.ledger, key=lambda item: item.created_at)
            )
            balance = sum((entry.amount for entry in entries), Decimal("0"))
            return PortfolioResponse(
                id=UUID(portfolio.id),
                currency=portfolio.currency,
                initial_balance=portfolio.initial_balance,
                available_balance=balance,
                ledger=entries,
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
