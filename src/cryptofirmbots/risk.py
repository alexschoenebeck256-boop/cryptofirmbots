"""Position sizing, stop-loss, and drawdown limits for the paper desk."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Limits:
    risk_per_trade: float = 0.01
    max_exposure: float = 0.20
    stop_loss_pct: float = 0.02
    max_drawdown: float = 0.10
    initial_equity: float = 10_000.0
    sma_fast: int = 5
    sma_slow: int = 20
    rsi_period: int = 14
    rsi_max_entry: float = 70.0


DEFAULT_LIMITS = Limits()


def position_quantity(equity: float, price: float, limits: Limits = DEFAULT_LIMITS) -> float:
    """Share count that respects both the risk budget and the exposure cap."""
    if equity <= 0 or price <= 0:
        return 0.0
    stop_distance = price * limits.stop_loss_pct
    if stop_distance <= 0:
        return 0.0
    quantity_by_risk = (equity * limits.risk_per_trade) / stop_distance
    quantity_by_exposure = (equity * limits.max_exposure) / price
    return max(0.0, min(quantity_by_risk, quantity_by_exposure))


def stop_price(entry: float, limits: Limits = DEFAULT_LIMITS) -> float:
    return entry * (1.0 - limits.stop_loss_pct)


def drawdown(equity: float, peak_equity: float) -> float:
    if peak_equity <= 0:
        return 0.0
    return max(0.0, (peak_equity - equity) / peak_equity)


def entries_blocked(equity: float, peak_equity: float, limits: Limits = DEFAULT_LIMITS) -> bool:
    return drawdown(equity, peak_equity) >= limits.max_drawdown
