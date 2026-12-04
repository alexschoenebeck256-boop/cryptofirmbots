"""Command line for the paper desk."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cryptofirmbots.engine import run_backtest
from cryptofirmbots.market import MarketDataError, fetch_public_btc, sample_candles
from cryptofirmbots.memory import append_log, load_state, save_state
from cryptofirmbots.server import Desk, serve

LIVE_DISABLED = (
    "Live trading is disabled. Backtest and paper-trade first. "
    "This desk does not place exchange orders."
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="cryptofirmbots")
    parser.add_argument("--root", default=".", help="directory for var/memory.json and var/ops.log")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("backtest")
    sub.add_parser("paper")
    sub.add_parser("quote")
    sub.add_parser("live")
    serve_parser = sub.add_parser("serve")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=int, default=8765)

    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    if args.command == "live":
        print(LIVE_DISABLED, file=sys.stderr)
        return 2
    if args.command == "backtest":
        summary = run_backtest(sample_candles())
        state = load_state(root)
        state["last_backtest"] = summary
        save_state(root, state)
        append_log(
            root,
            "backtest equity={equity:.2f} closed={closed_trades}".format(**summary),
        )
        print(json.dumps(summary, indent=2))
        return 0
    if args.command == "paper":
        cycle = Desk(root).run_paper()
        print(json.dumps(cycle, indent=2))
        return 0
    if args.command == "quote":
        try:
            quote = fetch_public_btc()
        except MarketDataError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        state = load_state(root)
        state["last_quote"] = quote
        state["last_error"] = None
        save_state(root, state)
        append_log(root, "quote source={source} price={price:.2f}".format(**quote))
        print(json.dumps(quote, indent=2))
        return 0
    if args.command == "serve":
        serve(root, args.host, args.port)
        return 0
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
