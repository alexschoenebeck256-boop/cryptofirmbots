"""Command line for the paper desk."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from cryptofirmbots.market import MarketDataError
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
    desk = Desk(root)
    if args.command == "backtest":
        print(json.dumps(desk.run_backtest(), indent=2))
        return 0
    if args.command == "paper":
        print(json.dumps(desk.run_paper(), indent=2))
        return 0
    if args.command == "quote":
        try:
            quote = desk.refresh_quote()
        except MarketDataError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(json.dumps(quote, indent=2))
        return 0
    if args.command == "serve":
        serve(root, args.host, args.port)
        return 0
    parser.error(f"unknown command {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
