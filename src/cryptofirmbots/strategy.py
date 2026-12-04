"""Trend strategy: enter on an SMA cross up only when RSI is not extended."""

from dataclasses import dataclass

from cryptofirmbots.indicators import rsi, sma
from cryptofirmbots.risk import DEFAULT_LIMITS, Limits


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    fast_sma: float | None
    slow_sma: float | None
    rsi: float | None


def decide(closes: list[float], limits: Limits = DEFAULT_LIMITS) -> Decision:
    needed = limits.sma_slow + 1
    if len(closes) < needed:
        return Decision("hold", "insufficient_history", None, None, None)
    fast = sma(closes, limits.sma_fast)
    slow = sma(closes, limits.sma_slow)
    previous = closes[:-1]
    previous_fast = sma(previous, limits.sma_fast)
    previous_slow = sma(previous, limits.sma_slow)
    rsi_value = rsi(closes, limits.rsi_period)
    crossed_up = previous_fast <= previous_slow and fast > slow
    crossed_down = previous_fast >= previous_slow and fast < slow
    if crossed_up and rsi_value < limits.rsi_max_entry:
        return Decision("enter_long", "sma_cross_up", fast, slow, rsi_value)
    if crossed_up:
        return Decision("hold", "sma_cross_up_rsi_blocked", fast, slow, rsi_value)
    if crossed_down:
        return Decision("exit_long", "sma_cross_down", fast, slow, rsi_value)
    return Decision("hold", "no_cross", fast, slow, rsi_value)
