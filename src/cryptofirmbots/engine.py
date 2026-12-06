"""Backtest replay and a single paper decision on the latest bar."""

from __future__ import annotations

from cryptofirmbots.market import Candle
from cryptofirmbots.risk import (
    DEFAULT_LIMITS,
    Limits,
    drawdown,
    position_quantity,
    stop_price,
)
from cryptofirmbots.strategy import decide


def mark_equity(state: dict, price: float) -> float:
    position = state["position"]
    if not position:
        return float(state["cash"])
    return float(state["cash"]) + float(position["qty"]) * price


def run_paper_cycle(
    state: dict,
    candles: list[Candle],
    limits: Limits = DEFAULT_LIMITS,
    symbol: str = "SAMPLE-BTC",
) -> dict:
    """Apply today's close to the paper book. Mutates and returns state."""
    if not candles:
        raise ValueError("candles must not be empty")
    latest = candles[-1]
    price = float(latest.close)
    events: list[str] = []

    position = state["position"]
    if position and price <= float(position["stop"]):
        _close_position(state, price, latest.date, "stop_loss")
        state["lessons"].append(
            f"Stop-loss closed {position['symbol']} on {latest.date} at {price:.4f}."
        )
        events.append("stop_loss")

    equity = mark_equity(state, price)
    state["peak_equity"] = max(float(state["peak_equity"]), equity)
    current_drawdown = drawdown(equity, float(state["peak_equity"]))
    state["halted"] = current_drawdown >= limits.max_drawdown
    if state["halted"]:
        lesson = "Drawdown threshold reached; new entries are blocked."
        if lesson not in state["lessons"]:
            state["lessons"].append(lesson)

    decision = decide([candle.close for candle in candles], limits)
    action = decision.action
    if state["position"] is None and decision.action == "enter_long":
        if state["halted"]:
            action = "blocked"
            events.append("entry_blocked_drawdown")
        else:
            quantity = position_quantity(equity, price, limits)
            cost = quantity * price
            if quantity <= 0 or cost > float(state["cash"]) + 1e-9:
                action = "blocked"
                events.append("entry_blocked_size")
            else:
                state["cash"] = float(state["cash"]) - cost
                state["position"] = {
                    "symbol": symbol,
                    "qty": quantity,
                    "entry": price,
                    "stop": stop_price(price, limits),
                    "opened_on": latest.date,
                }
                events.append("entered")
    elif state["position"] is not None and decision.action == "exit_long":
        _close_position(state, price, latest.date, decision.reason)
        events.append("exited")
    elif state["position"] is not None and decision.action == "enter_long":
        action = "hold"
        events.append("already_in_position")

    equity = mark_equity(state, price)
    state["peak_equity"] = max(float(state["peak_equity"]), equity)
    cycle = {
        "date": latest.date,
        "symbol": symbol,
        "price": price,
        "decision": decision.action,
        "action": action,
        "reason": decision.reason,
        "equity": equity,
        "drawdown": drawdown(equity, float(state["peak_equity"])),
        "events": events,
        "fast_sma": decision.fast_sma,
        "slow_sma": decision.slow_sma,
        "rsi": decision.rsi,
    }
    state["cycles"].append(cycle)
    return state


def run_backtest(
    candles: list[Candle],
    limits: Limits = DEFAULT_LIMITS,
    symbol: str = "SAMPLE-BTC",
) -> dict:
    """Replay each bar in order on a fresh paper book."""
    from cryptofirmbots.memory import new_state

    if len(candles) < limits.sma_slow + 1:
        raise ValueError("not enough candles to backtest")
    state = new_state(limits)
    for index in range(limits.sma_slow + 1, len(candles) + 1):
        run_paper_cycle(state, candles[:index], limits, symbol)
    price = float(candles[-1].close)
    equity = mark_equity(state, price)
    closed = state["trades"]
    wins = [trade for trade in closed if trade["pnl"] > 0]
    drawdowns = [cycle["drawdown"] for cycle in state["cycles"]]
    return {
        "symbol": symbol,
        "bars": len(candles),
        "equity": equity,
        "return_pct": (equity / limits.initial_equity) - 1.0,
        "max_drawdown": max(drawdowns) if drawdowns else 0.0,
        "closed_trades": len(closed),
        "open_position": state["position"],
        "win_rate": (len(wins) / len(closed)) if closed else None,
        "halted": bool(state["halted"]),
        "cycles": len(state["cycles"]),
    }


def _close_position(state: dict, price: float, closed_on: str, reason: str) -> None:
    position = state["position"]
    if position is None:
        return
    quantity = float(position["qty"])
    entry = float(position["entry"])
    state["cash"] = float(state["cash"]) + quantity * price
    state["trades"].append(
        {
            "symbol": position["symbol"],
            "qty": quantity,
            "entry": entry,
            "exit": price,
            "opened_on": position["opened_on"],
            "closed_on": closed_on,
            "reason": reason,
            "pnl": (price - entry) * quantity,
        }
    )
    state["position"] = None
