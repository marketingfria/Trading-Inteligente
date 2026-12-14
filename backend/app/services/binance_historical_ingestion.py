"""Internal signed ingestion boundary for public Binance Spot OHLCV data.

This service has no HTTP route and persists nothing. The signing key is injected
by deployment configuration and must never be committed to the repository.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from trading_engine.source_manifest import (
    SourceDatasetManifest,
    sign_source_dataset_manifest,
)

from .binance_historical_klines import (
    BinanceHistoricalKlineClient,
    HistoricalKlineDownload,
)


@dataclass(frozen=True, slots=True)
class SignedHistoricalIngestion:
    download: HistoricalKlineDownload
    manifest: SourceDatasetManifest


class BinanceHistoricalIngestionService:
    """Download, validate, and sign one historical dataset with an injected key."""

    def __init__(
        self,
        client: BinanceHistoricalKlineClient,
        *,
        key_id: str,
        signing_key: Ed25519PrivateKey,
        normalizer_version: str = "1",
    ) -> None:
        if not isinstance(client, BinanceHistoricalKlineClient):
            raise TypeError("client debe ser BinanceHistoricalKlineClient.")
        if not isinstance(signing_key, Ed25519PrivateKey):
            raise TypeError("signing_key debe ser una clave privada Ed25519.")
        if not isinstance(key_id, str) or not key_id.strip():
            raise ValueError("key_id es obligatorio.")
        if not isinstance(normalizer_version, str) or not normalizer_version.strip():
            raise ValueError("normalizer_version es obligatorio.")
        self._client = client
        self._key_id = key_id
        self._signing_key = signing_key
        self._normalizer_version = normalizer_version

    def ingest(
        self,
        *,
        symbol: str,
        interval: str,
        requested_start: datetime,
        requested_end: datetime,
        manifest_id: str,
        ingestion_id: str,
        captured_at: datetime | None = None,
        issued_at: datetime | None = None,
        allow_gaps: bool = False,
        limit: int = 1000,
    ) -> SignedHistoricalIngestion:
        downloaded = self._client.download(
            symbol=symbol,
            interval=interval,
            requested_start=requested_start,
            requested_end=requested_end,
            captured_at=captured_at,
            allow_gaps=allow_gaps,
            limit=limit,
        )
        issued = issued_at or datetime.now(timezone.utc)
        manifest = sign_source_dataset_manifest(
            downloaded.dataset,
            manifest_id=manifest_id,
            ingestion_id=ingestion_id,
            market="SPOT",
            endpoint="/api/v3/klines",
            issued_at=issued,
            key_id=self._key_id,
            private_key=self._signing_key,
            raw_payload_sha256=downloaded.raw_payload_sha256,
            normalizer_version=self._normalizer_version,
        )
        return SignedHistoricalIngestion(download=downloaded, manifest=manifest)
