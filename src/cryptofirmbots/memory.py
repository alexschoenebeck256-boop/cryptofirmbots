"""Persistent paper-book state and the operational log."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from cryptofirmbots.risk import DEFAULT_LIMITS, Limits


def new_state(limits: Limits = DEFAULT_LIMITS) -> dict:
    equity = float(limits.initial_equity)
    return {
        "cash": equity,
        "peak_equity": equity,
        "position": None,
        "trades": [],
        "cycles": [],
        "lessons": [],
        "halted": False,
        "last_quote": None,
        "last_backtest": None,
        "last_error": None,
    }


def memory_path(root: Path) -> Path:
    return root / "var" / "memory.json"


def log_path(root: Path) -> Path:
    return root / "var" / "ops.log"


def load_state(root: Path, limits: Limits = DEFAULT_LIMITS) -> dict:
    path = memory_path(root)
    if not path.exists():
        return new_state(limits)
    state = json.loads(path.read_text())
    fresh = new_state(limits)
    for key, value in fresh.items():
        state.setdefault(key, value)
    return state


def save_state(root: Path, state: dict) -> None:
    path = memory_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n")
    temporary.replace(path)


def append_log(root: Path, message: str) -> None:
    path = log_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with path.open("a", encoding="utf-8") as handle:
        handle.write(f"{stamp} INFO {message}\n")


def read_log_tail(root: Path, limit: int = 12) -> list[str]:
    path = log_path(root)
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return lines[-limit:]
