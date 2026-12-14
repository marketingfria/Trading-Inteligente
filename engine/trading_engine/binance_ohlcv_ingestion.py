"""Strict, offline normalization of Binance Spot historical klines.

This module validates raw REST payloads and signs provenance metadata. It does not
perform network requests, persist data, expose an HTTP endpoint, or execute orders.
The private signing key must be supplied by trusted internal infrastructure.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import json

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .ohlcv import OHLCVBar, ValidatedDataset, validate_ohlcv_dataset
from .source_manifest import SourceDatasetManifest, sign_source_dataset_manifest


BINANCE_SPOT_KLINES_ENDPOINT = "/api/v3/klines"
BINANCE_SPOT_SOURCE = "BINANCE_SPOT"
MAX_BINANCE_KLINES_PER_RESPONSE = 1000
MAX_RAW_PAYLOAD_BYTES = 8 * 1024 * 1024
_INTERVAL_DURATION = {
    "1m": timedelta(minutes=1),
    "3m": timedelta(minutes=3),
    "5m": timedelta(minutes=5),
    "15m": timedelta(minutes=15),
    "30m": timedelta(minutes=30),
    "1h": timedelta(hours=1),
    "2h": timedelta(hours=2),
    "4h": timedelta(hours=4),
    "6h": timedelta(hours=6),
    "8h": timedelta(hours=8),
    "12h": timedelta(hours=12),
    "1d": timedelta(days=1),
}


class BinanceOHLCVIngestionError(ValueError):
    """Raw exchange payload cannot be safely normalized as historical OHLCV."""


@dataclass(frozen=True, slots=True)
class AuthenticatedOHLCVIngestion:
    dataset: ValidatedDataset
    source_manifest: SourceDatasetManifest
    raw_payload: bytes


def _reject_json_float(value: str):
    raise BinanceOHLCVIngestionError("El payload no puede contener números JSON float.")


def _reject_json_constant(value: str):
    raise BinanceOHLCVIngestionError("El payload contiene una constante JSON no válida.")


def _timestamp_ms(value: object, field: str) -> datetime:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BinanceOHLCVIngestionError(f"{field} debe ser milisegundos Unix enteros.")
    try:
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=value)
    except (OverflowError, ValueError) as exc:
        raise BinanceOHLCVIngestionError(f"{field} está fuera del rango admitido.") from exc


def _decimal_string(value: object, field: str, *, allow_zero: bool = False) -> Decimal:
    if not isinstance(value, str) or not value:
        raise BinanceOHLCVIngestionError(f"{field} debe ser una cadena decimal.")
    try:
        parsed = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise BinanceOHLCVIngestionError(f"{field} no es un decimal válido.") from exc
    if not parsed.is_finite() or parsed < 0 or (not allow_zero and parsed == 0):
        qualifier = "no negativo y finito" if allow_zero else "positivo y finito"
        raise BinanceOHLCVIngestionError(f"{field} debe ser {qualifier}.")
    return parsed


def _trade_count(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BinanceOHLCVIngestionError("number_of_trades debe ser un entero no negativo.")
    return value


def ingest_binance_spot_klines(
    raw_payload: bytes,
    *,
    symbol: str,
    interval: str,
    requested_start: datetime,
    requested_end: datetime,
    captured_at: datetime,
    manifest_id: str,
    ingestion_id: str,
    key_id: str,
    private_key: Ed25519PrivateKey,
    allow_gaps: bool = False,
    normalizer_version: str = "1",
) -> AuthenticatedOHLCVIngestion:
    """Normalize, validate, hash and sign a Binance Spot REST klines response.

    The function deliberately accepts raw bytes, not a client-supplied parsed
    object, so the signed raw-payload digest refers to the exact received bytes.
    """
    if not isinstance(raw_payload, bytes) or not raw_payload:
        raise BinanceOHLCVIngestionError("Se requiere el payload bruto como bytes no vacío.")
    if len(raw_payload) > MAX_RAW_PAYLOAD_BYTES:
        raise BinanceOHLCVIngestionError("El payload supera el tamaño máximo permitido.")
    if not isinstance(captured_at, datetime) or captured_at.tzinfo is None or captured_at.utcoffset() != timedelta(0):
        raise BinanceOHLCVIngestionError("captured_at debe estar expresado en UTC.")
    if not isinstance(symbol, str) or not symbol or symbol != symbol.upper():
        raise BinanceOHLCVIngestionError("symbol debe estar normalizado en mayúsculas.")
    if not isinstance(interval, str) or not interval:
        raise BinanceOHLCVIngestionError("interval es obligatorio.")
    if not isinstance(allow_gaps, bool):
        raise BinanceOHLCVIngestionError("allow_gaps debe ser booleano.")
    if not isinstance(private_key, Ed25519PrivateKey):
        raise BinanceOHLCVIngestionError("Se requiere una clave privada Ed25519 interna.")

    try:
        decoded = raw_payload.decode("utf-8")
        rows = json.loads(
            decoded,
            parse_float=_reject_json_float,
            parse_constant=_reject_json_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BinanceOHLCVIngestionError("El payload no contiene JSON UTF-8 válido.") from exc
    if not isinstance(rows, list) or not rows:
        raise BinanceOHLCVIngestionError("La respuesta debe ser una lista no vacía de velas.")
    if len(rows) > MAX_BINANCE_KLINES_PER_RESPONSE:
        raise BinanceOHLCVIngestionError("La respuesta supera el límite de 1000 velas.")
    
    bars: list[OHLCVBar] = []
    for index, row in enumerate(rows):
        if not isinstance(row, list) or len(row) != 12:
            raise BinanceOHLCVIngestionError(
                f"La vela {index} no cumple el esquema REST de 12 campos."
            )
        open_time = _timestamp_ms(row[0], f"klines[{index}].open_time")
        open_price = _decimal_string(row[1], f"klines[{index}].open")
        high_price = _decimal_string(row[2], f"klines[{index}].high")
        low_price = _decimal_string(row[3], f"klines[{index}].low")
        close_price = _decimal_string(row[4], f"klines[{index}].close")
        volume = _decimal_string(row[5], f"klines[{index}].volume", allow_zero=True)
        close_time = _timestamp_ms(row[6], f"klines[{index}].close_time")
        duration = _INTERVAL_DURATION.get(interval)
        if duration is None or close_time != open_time + duration - timedelta(milliseconds=1):
            raise BinanceOHLCVIngestionError(
                f"La vela {index} no respeta el cierre exacto del intervalo Binance."
            )
        _decimal_string(row[7], f"klines[{index}].quote_asset_volume", allow_zero=True)
        _trade_count(row[8])
        _decimal_string(row[9], f"klines[{index}].taker_buy_base_volume", allow_zero=True)
        _decimal_string(row[10], f"klines[{index}].taker_buy_quote_volume", allow_zero=True)
        if not isinstance(row[11], str):
            raise BinanceOHLCVIngestionError(f"klines[{index}].ignore debe ser una cadena.")

        # Binance closeTime is inclusive. Equality is rejected because the exchange
        # may still be finalizing the candle at that exact millisecond.
        if close_time >= captured_at.astimezone(timezone.utc):
            raise BinanceOHLCVIngestionError(
                f"La vela {index} todavía no está cerrada al momento de captura."
            )
        bars.append(OHLCVBar(
            symbol=symbol,
            interval=interval,
            open_time=open_time,
            close_time=close_time,
            open=open_price,
            high=high_price,
            low=low_price,
            close=close_price,
            volume=volume,
            source=BINANCE_SPOT_SOURCE,
            ingested_at=captured_at,
            is_closed=True,
        ))

    try:
        dataset = validate_ohlcv_dataset(
            bars,
            requested_start=requested_start,
            requested_end=requested_end,
            captured_at=captured_at,
            allow_gaps=allow_gaps,
        )
        manifest = sign_source_dataset_manifest(
            dataset,
            manifest_id=manifest_id,
            ingestion_id=ingestion_id,
            market="SPOT",
            endpoint=BINANCE_SPOT_KLINES_ENDPOINT,
            issued_at=captured_at,
            key_id=key_id,
            private_key=private_key,
            raw_payload=raw_payload,
            normalizer_version=normalizer_version,
        )
    except Exception as exc:
        raise BinanceOHLCVIngestionError(
            "No se pudo validar o firmar el dataset OHLCV."
        ) from exc

    return AuthenticatedOHLCVIngestion(
        dataset=dataset,
        source_manifest=manifest,
        raw_payload=raw_payload,
    )
