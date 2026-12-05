from datetime import datetime, timezone
from decimal import Decimal
from threading import RLock
from uuid import UUID, uuid4

from app.schemas.portfolio import CreatePortfolioRequest, LedgerEntry, PortfolioResponse


class PortfolioAlreadyExistsError(Exception):
    pass


class PortfolioNotFoundError(Exception):
    pass


class PortfolioService:
    """Demo-only in-memory ledger. Replace with transactional PostgreSQL storage."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._portfolio_id: UUID | None = None
        self._currency: str | None = None
        self._initial_balance: Decimal | None = None
        self._entries: list[LedgerEntry] = []

    def create(self, request: CreatePortfolioRequest) -> PortfolioResponse:
        with self._lock:
            if self._portfolio_id is not None:
                raise PortfolioAlreadyExistsError
            self._portfolio_id = uuid4()
            self._currency = request.currency
            self._initial_balance = request.initial_balance
            self._entries.append(
                LedgerEntry(
                    id=uuid4(),
                    entry_type="INITIAL_DEPOSIT",
                    amount=request.initial_balance,
                    currency=request.currency,
                    description="Capital inicial de la cartera virtual",
                    created_at=datetime.now(timezone.utc),
                )
            )
            return self._snapshot()

    def get(self) -> PortfolioResponse:
        with self._lock:
            if self._portfolio_id is None:
                raise PortfolioNotFoundError
            return self._snapshot()

    def reset_for_tests(self) -> None:
        with self._lock:
            self._portfolio_id = None
            self._currency = None
            self._initial_balance = None
            self._entries.clear()

    def _snapshot(self) -> PortfolioResponse:
        assert self._portfolio_id is not None
        assert self._currency is not None
        assert self._initial_balance is not None
        balance = sum((entry.amount for entry in self._entries), Decimal("0"))
        return PortfolioResponse(
            id=self._portfolio_id,
            currency=self._currency,  # type: ignore[arg-type]
            initial_balance=self._initial_balance,
            available_balance=balance,
            ledger=tuple(self._entries),
            persistence="IN_MEMORY_DEMO",
        )


portfolio_service = PortfolioService()
