"""Bundled sample path and public spot quotes. Quotes never place orders."""

from __future__ import annotations

import json
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from cryptofirmbots.strategy import decide


class MarketDataError(RuntimeError):
    pass


@dataclass(frozen=True)
class Candle:
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


def candles_from_closes(closes: list[float], start: datetime | None = None) -> list[Candle]:
    if not closes:
        raise ValueError("closes must not be empty")
    origin = start or datetime(2025, 1, 1, tzinfo=timezone.utc)
    candles: list[Candle] = []
    previous = closes[0]
    for index, close in enumerate(closes):
        day = (origin + timedelta(days=index)).date().isoformat()
        candles.append(
            Candle(
                date=day,
                open=round(previous, 6),
                high=round(max(previous, close) * 1.002, 6),
                low=round(min(previous, close) * 0.998, 6),
                close=round(close, 6),
                volume=1_000.0,
            )
        )
        previous = close
    return candles


def flat_candles(count: int = 40, price: float = 100.0) -> list[Candle]:
    return candles_from_closes([price] * count)


def sample_candles() -> list[Candle]:
    """Daily path whose final bar is the first qualifying long entry.

    The decline keeps the fast average under the slow average. The rise is
    slow enough that RSI is still below the entry cap on the cross.
    """
    closes = [100.0]
    for _ in range(70):
        closes.append(closes[-1] * 0.997)
    for _ in range(40):
        closes.append(closes[-1] * 1.003)
        decision = decide(closes)
        if decision.action == "enter_long":
            return candles_from_closes(closes)
    raise RuntimeError("sample path did not produce an entry on the final bar")


def _request_json(url: str, urlopen, timeout: float) -> object:
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": "cryptofirmbots-paper-desk/0.1",
            "Accept": "application/json",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _fetch_binance(urlopen, timeout: float) -> dict:
    payload = _request_json(
        "https://api.binance.com/api/v3/ticker/price?symbol=BTCUSDT",
        urlopen,
        timeout,
    )
    if not isinstance(payload, dict) or "price" not in payload:
        raise MarketDataError("unexpected Binance payload")
    return {
        "source": "binance",
        "symbol": "BTCUSDT",
        "price": float(payload["price"]),
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def _fetch_coinbase(urlopen, timeout: float) -> dict:
    payload = _request_json(
        "https://api.coinbase.com/v2/prices/BTC-USD/spot",
        urlopen,
        timeout,
    )
    if not isinstance(payload, dict):
        raise MarketDataError("unexpected Coinbase payload")
    data = payload.get("data") or {}
    if "amount" not in data:
        raise MarketDataError("unexpected Coinbase payload")
    return {
        "source": "coinbase",
        "symbol": "BTC-USD",
        "price": float(data["amount"]),
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def fetch_public_btc(urlopen=urllib.request.urlopen, timeout: float = 8.0) -> dict:
    """Latest public BTC price. Display-only; no credentials and no orders."""
    errors: list[str] = []
    for name, fetcher in (("binance", _fetch_binance), ("coinbase", _fetch_coinbase)):
        try:
            return fetcher(urlopen, timeout)
        except Exception as exc:
            errors.append(f"{name}: {exc}")
    raise MarketDataError("; ".join(errors))
