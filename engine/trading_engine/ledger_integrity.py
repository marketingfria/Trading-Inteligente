"""Pure validation of the append-only PAPER cash ledger."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, localcontext
import re
from typing import Any, Mapping, Sequence

_MAX_DIGITS = 24
_MAX_SCALE = 8
_DECIMAL_TEXT_PATTERN = re.compile(r"^-?[0-9]+(?:\.[0-9]+)?$")
_LEGACY_TIMESTAMP_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


def canonical_decimal(value: Decimal | str) -> str:
    """Validate and serialize an exact decimal without exponent notation."""
    if isinstance(value, bool) or isinstance(value, float):
        raise TypeError("Los importes deben recibirse como Decimal o texto, nunca float/bool.")
    if isinstance(value, str):
        if _DECIMAL_TEXT_PATTERN.fullmatch(value) is None:
            raise ValueError("El importe debe usar decimal canónico con dígitos ASCII y punto.")
        try:
            number = Decimal(value)
        except InvalidOperation as exc:
            raise ValueError("Importe decimal no válido.") from exc
    elif isinstance(value, Decimal):
        number = value
    else:
        raise TypeError("Los importes deben recibirse como Decimal o texto.")
    if not number.is_finite():
        raise ValueError("El importe debe ser finito.")
    if max(0, -number.as_tuple().exponent) > _MAX_SCALE:
        raise ValueError("El importe admite como máximo 8 decimales.")
    integer_digits = max(0, number.adjusted() + 1) if number else 0
    if len(number.as_tuple().digits) > _MAX_DIGITS or integer_digits > 16:
        raise ValueError("El importe supera la precisión Numeric(24,8): 16 enteros y 8 decimales.")
    rendered = format(number, "f")
    if "." in rendered:
        rendered = rendered.rstrip("0").rstrip(".")
    if rendered in ("", "-0", "+0"):
        return "0"
    return rendered


@dataclass(frozen=True, slots=True)
class LedgerIntegrityResult:
    economic_status: str
    temporal_status: str
    economic_issue: str | None
    temporal_issue: str | None
    balance: Decimal | None
    entry_count: int
    initial_deposit_count: int


def _timestamp_utc(value: Any) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError("timestamp missing")
    if _LEGACY_TIMESTAMP_PATTERN.fullmatch(value):
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamp timezone missing")
    return parsed.astimezone(timezone.utc)


def validate_ledger_rows(
    rows: Sequence[Mapping[str, Any]],
    *,
    portfolio_currency: str = "USDT",
) -> LedgerIntegrityResult:
    """Validate rows already ordered by immutable SQLite rowid ascending."""
    economic_issue: str | None = None
    temporal_issue: str | None = None
    balance = Decimal("0")
    initial_count = 0
    previous_timestamp: datetime | None = None

    if portfolio_currency != "USDT":
        economic_issue = "UNSUPPORTED_PORTFOLIO_CURRENCY"
    if not rows and economic_issue is None:
        economic_issue = "LEDGER_EMPTY"
    if rows and rows[0].get("entry_type") != "INITIAL_DEPOSIT" and economic_issue is None:
        economic_issue = "INITIAL_DEPOSIT_NOT_FIRST"

    for row in rows:
        entry_type = row.get("entry_type")
        if entry_type == "INITIAL_DEPOSIT":
            initial_count += 1
        raw_amount = row.get("amount")
        try:
            normalized = canonical_decimal(raw_amount) if isinstance(raw_amount, str) else None
            if normalized is None or normalized != raw_amount:
                raise ValueError("noncanonical")
            amount = Decimal(normalized)
            if amount == 0:
                raise ValueError("zero")
        except (TypeError, ValueError, InvalidOperation):
            if economic_issue is None:
                economic_issue = "AMOUNT_INVALID_OR_NONCANONICAL"
            amount = Decimal("0")

        if row.get("currency") != "USDT" or row.get("currency") != portfolio_currency:
            if economic_issue is None:
                economic_issue = "CURRENCY_MISMATCH"

        sign_valid = (
            (entry_type == "INITIAL_DEPOSIT" and amount > 0)
            or (entry_type == "DEPOSIT" and amount > 0)
            or (entry_type == "WITHDRAWAL" and amount < 0)
        )
        if entry_type not in ("INITIAL_DEPOSIT", "DEPOSIT", "WITHDRAWAL"):
            if economic_issue is None:
                economic_issue = "ENTRY_TYPE_INVALID"
        elif not sign_valid and economic_issue is None:
            economic_issue = "ENTRY_SIGN_INVALID"

        if amount != 0:
            with localcontext() as context:
                context.prec = max(50, 32 + len(str(len(rows))))
                balance += amount
        if balance < 0 and economic_issue is None:
            economic_issue = "NEGATIVE_INTERMEDIATE_BALANCE"

        try:
            current_timestamp = _timestamp_utc(row.get("created_at"))
            if previous_timestamp is not None and current_timestamp < previous_timestamp:
                if temporal_issue is None:
                    temporal_issue = "TIMESTAMP_REGRESSION"
            previous_timestamp = current_timestamp
        except (TypeError, ValueError, OverflowError):
            if temporal_issue is None:
                temporal_issue = "TIMESTAMP_INVALID"
            previous_timestamp = None

    if initial_count != 1 and economic_issue is None:
        economic_issue = "INITIAL_DEPOSIT_COUNT_INVALID"

    economic_status = "VALID" if economic_issue is None else "UNRELIABLE"
    temporal_status = "VALID" if temporal_issue is None else "UNRELIABLE"
    return LedgerIntegrityResult(
        economic_status=economic_status,
        temporal_status=temporal_status,
        economic_issue=economic_issue,
        temporal_issue=temporal_issue,
        balance=balance if economic_status == "VALID" else None,
        entry_count=len(rows),
        initial_deposit_count=initial_count,
    )
