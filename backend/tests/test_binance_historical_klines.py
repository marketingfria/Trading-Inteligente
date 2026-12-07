import json
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from urllib.error import HTTPError

import pytest

from app.services.binance_historical_klines import (
    BinanceHistoricalDataError,
    BinanceHistoricalKlineClient,
)


UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def ms(value):
    return (value - EPOCH).days * 86_400_000 + (value - EPOCH).seconds * 1000


def candle(open_at):
    open_ms = ms(open_at)
    return [
        open_ms, "100.0", "102.0", "99.0", "101.0", "12.5",
        open_ms + 59_999, "1262.5", 10, "5.0", "505.0", "0",
    ]


def test_downloads_pages_and_validates_closed_ohlcv_without_overlap():
    pages = [
        [candle(START), candle(START + timedelta(minutes=1))],
        [candle(START + timedelta(minutes=2))],
    ]
    requests = []

    def transport(params, timeout):
        requests.append(params)
        return json.dumps(pages[len(requests) - 1]).encode()

    captured = START + timedelta(minutes=3)
    result = BinanceHistoricalKlineClient(
        transport=transport, sleep=lambda _: None
    ).download(
        symbol="BTCUSDT",
        interval="1m",
        requested_start=START,
        requested_end=captured,
        captured_at=captured,
        limit=2,
    )

    assert result.page_count == 2
    assert len(result.dataset.bars) == 3
    assert requests[0]["startTime"] == ms(START)
    assert requests[1]["startTime"] == ms(START + timedelta(minutes=2))
    framed_payloads = b"".join(
        len(page).to_bytes(8, byteorder="big") + page
        for page in (json.dumps(pages[0]).encode(), json.dumps(pages[1]).encode())
    )
    assert result.raw_payload_sha256 == sha256(framed_payloads).hexdigest()


def test_retries_rate_limit_with_bounded_retry_after():
    calls = 0
    sleeps = []

    def transport(params, timeout):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise HTTPError(
                "https://data-api.binance.vision", 429, "rate limited",
                {"Retry-After": "0"}, None,
            )
        return json.dumps([candle(START)]).encode()

    result = BinanceHistoricalKlineClient(
        transport=transport, sleep=sleeps.append, max_retries=1
    ).download(
        symbol="BTCUSDT",
        interval="1m",
        requested_start=START,
        requested_end=START + timedelta(minutes=1),
        captured_at=START + timedelta(minutes=1),
    )
    assert calls == 2
    assert sleeps == [0.0]
    assert len(result.dataset.bars) == 1


def test_rejects_invalid_kline_shape():
    client = BinanceHistoricalKlineClient(
        transport=lambda params, timeout: b'{"not":"a list"}'
    )
    with pytest.raises(BinanceHistoricalDataError, match="lista"):
        client.download(
            symbol="BTCUSDT",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=1),
            captured_at=START + timedelta(minutes=1),
        )


def test_rejects_incomplete_or_gapped_dataset_by_default():
    client = BinanceHistoricalKlineClient(
        transport=lambda params, timeout: json.dumps(
            [candle(START), candle(START + timedelta(minutes=2))]
        ).encode()
    )
    with pytest.raises(BinanceHistoricalDataError, match="hueco"):
        client.download(
            symbol="BTCUSDT",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=3),
            captured_at=START + timedelta(minutes=3),
        )


def test_rejects_future_range_and_naive_datetimes():
    client = BinanceHistoricalKlineClient(transport=lambda *_: b"[]")
    with pytest.raises(BinanceHistoricalDataError, match="futuro"):
        client.download(
            symbol="BTCUSDT",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=2),
            captured_at=START + timedelta(minutes=1),
        )
    with pytest.raises(BinanceHistoricalDataError, match="UTC"):
        client.download(
            symbol="BTCUSDT",
            interval="1m",
            requested_start=datetime(2026, 1, 1),
            requested_end=START + timedelta(minutes=1),
            captured_at=START + timedelta(minutes=1),
        )


@pytest.mark.parametrize(
    "opens, message",
    [
        ([1, 2], "primera"),
        ([0, 1], "última"),
    ],
)
def test_rejects_missing_boundary_candles(opens, message):
    rows = [candle(START + timedelta(minutes=index)) for index in opens]
    client = BinanceHistoricalKlineClient(
        transport=lambda params, timeout: json.dumps(rows).encode()
    )
    with pytest.raises(BinanceHistoricalDataError, match=message):
        client.download(
            symbol="BTCUSDT",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=3),
            captured_at=START + timedelta(minutes=3),
        )


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda row: row.__setitem__(1, "1e2"), "decimal Binance"),
        (lambda row: row.__setitem__(6, row[6] - 1), "close_time"),
        (lambda row: row.__setitem__(8, True), "number_of_trades"),
        (lambda row: row.__setitem__(7, "NaN"), "quote_asset_volume"),
    ],
)
def test_rejects_malformed_binance_kline_fields(mutate, message):
    row = candle(START)
    mutate(row)
    client = BinanceHistoricalKlineClient(
        transport=lambda params, timeout: json.dumps([row]).encode()
    )
    with pytest.raises(BinanceHistoricalDataError, match=message):
        client.download(
            symbol="BTCUSDT",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=1),
            captured_at=START + timedelta(minutes=1),
        )


def test_enforces_page_budget():
    client = BinanceHistoricalKlineClient(
        transport=lambda params, timeout: json.dumps([candle(START)]).encode(),
        max_pages=1,
    )
    with pytest.raises(BinanceHistoricalDataError, match="máximo de páginas"):
        client.download(
            symbol="BTCUSDT",
            interval="1m",
            requested_start=START,
            requested_end=START + timedelta(minutes=2),
            captured_at=START + timedelta(minutes=2),
            limit=1,
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"timeout": float("nan")},
        {"timeout": float("inf")},
        {"max_retries": True},
        {"max_pages": True},
        {"max_pages": 0},
    ],
)
def test_rejects_unsafe_downloader_configuration(kwargs):
    with pytest.raises(ValueError, match="configuración"):
        BinanceHistoricalKlineClient(**kwargs)
