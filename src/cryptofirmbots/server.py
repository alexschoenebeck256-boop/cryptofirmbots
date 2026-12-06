"""Local paper desk. Binding it does not connect an exchange account."""

from __future__ import annotations

import html
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from cryptofirmbots.engine import mark_equity, run_backtest, run_paper_cycle
from cryptofirmbots.market import MarketDataError, fetch_public_btc, sample_candles
from cryptofirmbots.memory import append_log, exclusive_state, load_state, read_log_tail, save_state
from cryptofirmbots.risk import DEFAULT_LIMITS


class Desk:
    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()

    def run_paper(self) -> dict:
        with exclusive_state(self.root):
            candles = sample_candles()
            state = load_state(self.root)
            run_paper_cycle(state, candles)
            state["last_error"] = None
            save_state(self.root, state)
            cycle = state["cycles"][-1]
            append_log(
                self.root,
                "paper action={action} reason={reason} price={price:.4f} equity={equity:.2f}".format(
                    **cycle
                ),
            )
            return cycle

    def run_backtest(self) -> dict:
        summary = run_backtest(sample_candles())
        with exclusive_state(self.root):
            state = load_state(self.root)
            state["last_backtest"] = summary
            state["last_error"] = None
            save_state(self.root, state)
            append_log(
                self.root,
                "backtest equity={equity:.2f} max_drawdown={max_drawdown:.4f} closed={closed_trades}".format(
                    **summary
                ),
            )
        return summary

    def refresh_quote(self, fetch=fetch_public_btc) -> dict:
        try:
            quote = fetch()
        except MarketDataError as exc:
            with exclusive_state(self.root):
                state = load_state(self.root)
                state["last_error"] = str(exc)
                save_state(self.root, state)
                append_log(self.root, f"quote error={exc}")
            raise
        with exclusive_state(self.root):
            state = load_state(self.root)
            state["last_quote"] = quote
            state["last_error"] = None
            save_state(self.root, state)
            append_log(
                self.root,
                "quote source={source} symbol={symbol} price={price:.2f}".format(**quote),
            )
        return quote


class DeskServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def serve(root: Path, host: str = "127.0.0.1", port: int = 8765) -> None:
    desk = Desk(root)
    server = DeskServer((host, port), _handler(desk))
    print(f"paper desk http://{host}:{port}", flush=True)
    server.serve_forever()


def _handler(desk: Desk):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            path = urlparse(self.path).path
            if path == "/health":
                self._send(200, "text/plain; charset=utf-8", b"ok\n")
                return
            if path == "/favicon.ico":
                self._send(204, "text/plain", b"")
                return
            if path != "/":
                self._send(404, "text/plain; charset=utf-8", b"not found\n")
                return
            with desk.lock:
                page = render_page(desk.root).encode("utf-8")
            self._send(200, "text/html; charset=utf-8", page)

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length:
                self.rfile.read(length)
            path = urlparse(self.path).path
            try:
                with desk.lock:
                    if path == "/paper":
                        desk.run_paper()
                    elif path == "/backtest":
                        desk.run_backtest()
                    elif path == "/quote":
                        desk.refresh_quote()
                    else:
                        self._send(404, "text/plain; charset=utf-8", b"not found\n")
                        return
            except MarketDataError:
                pass
            except Exception as exc:
                message = f"desk error: {exc}\n".encode("utf-8")
                self._send(500, "text/plain; charset=utf-8", message)
                return
            self._redirect("/")

        def log_message(self, fmt: str, *args) -> None:
            return

        def _redirect(self, location: str) -> None:
            self.send_response(303)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def _send(self, status: int, content_type: str, body: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    return Handler


def render_page(root: Path) -> str:
    state = load_state(root)
    candles = sample_candles()
    price = candles[-1].close
    equity = mark_equity(state, price)
    position = state["position"]
    cycle = state["cycles"][-1] if state["cycles"] else None
    limits = DEFAULT_LIMITS
    if position:
        notional = float(position["qty"]) * price
        exposure = notional / equity if equity else 0.0
        risk_at_stop = float(position["qty"]) * (float(position["entry"]) - float(position["stop"]))
        position_html = (
            f"<p id=\"position\">Long {html.escape(str(position['symbol']))} "
            f"qty {position['qty']:.6f} at {position['entry']:.4f}. "
            f"Stop {position['stop']:.4f}. Exposure {exposure:.1%}. "
            f"Risk at stop {risk_at_stop:.2f}.</p>"
        )
    else:
        position_html = '<p id="position">No open position.</p>'
    if cycle:
        decision_html = (
            f"<p id=\"decision\">Last decision {html.escape(str(cycle['action']))} "
            f"({html.escape(str(cycle['reason']))}) on {html.escape(str(cycle['date']))} "
            f"at {cycle['price']:.4f}.</p>"
        )
    else:
        decision_html = '<p id="decision">No paper cycle yet.</p>'
    backtest = state["last_backtest"]
    if backtest:
        backtest_html = (
            f"<p id=\"backtest\">Backtest equity {backtest['equity']:.2f} "
            f"return {backtest['return_pct']:.2%} "
            f"max drawdown {backtest['max_drawdown']:.2%} "
            f"closed trades {backtest['closed_trades']}.</p>"
        )
    else:
        backtest_html = '<p id="backtest">No backtest yet.</p>'
    quote = state["last_quote"]
    if quote:
        quote_html = (
            f"<p id=\"quote\">Public {html.escape(quote['symbol'])} "
            f"{quote['price']:.2f} from {html.escape(quote['source'])} "
            f"at {html.escape(quote['as_of'])}. Display only.</p>"
        )
    else:
        quote_html = '<p id="quote">No public quote yet.</p>'
    error = state["last_error"]
    error_html = f'<p id="error">{html.escape(error)}</p>' if error else ""
    lessons = "".join(f"<li>{html.escape(str(item))}</li>" for item in state["lessons"]) or "<li>None yet.</li>"
    trades = state["trades"][-8:]
    if trades:
        rows = []
        for trade in trades:
            rows.append(
                "<tr><td>{symbol}</td><td>{reason}</td><td>{pnl:.2f}</td></tr>".format(
                    symbol=html.escape(str(trade["symbol"])),
                    reason=html.escape(str(trade["reason"])),
                    pnl=float(trade["pnl"]),
                )
            )
        trades_html = "<table><tr><th>Symbol</th><th>Exit</th><th>PnL</th></tr>" + "".join(rows) + "</table>"
    else:
        trades_html = "<p>No closed trades.</p>"
    log_lines = "".join(f"<li>{html.escape(line)}</li>" for line in read_log_tail(root)) or "<li>Log is empty.</li>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>CryptoFirm paper desk</title>
  <style>
    body {{ margin: 0; background: #101418; color: #e8eef4; font: 16px/1.45 ui-sans-serif, system-ui, sans-serif; }}
    main {{ max-width: 860px; margin: 0 auto; padding: 28px 20px 64px; }}
    h1 {{ font-size: 1.6rem; margin-bottom: 0.2rem; }}
    .badge {{ display: inline-block; background: #1d4e3a; color: #d7ffe9; border-radius: 999px; padding: 2px 10px; font-size: 0.85rem; }}
    section {{ background: #181e25; border: 1px solid #2a3440; border-radius: 12px; padding: 16px 18px; margin-top: 16px; }}
    button {{ background: #d7e6f5; color: #101418; border: 0; border-radius: 8px; padding: 8px 14px; font: inherit; cursor: pointer; margin-right: 8px; }}
    table {{ border-collapse: collapse; width: 100%; }}
    th, td {{ text-align: left; padding: 4px 8px 4px 0; }}
    #error {{ color: #ffb4a8; }}
    ul {{ padding-left: 18px; }}
  </style>
</head>
<body>
  <main>
    <h1>CryptoFirm paper desk</h1>
    <p><span class="badge">Paper only</span> Live orders are disabled. Sample path last close {price:.4f}.</p>
    {error_html}
    <section>
      <h2>Book</h2>
      <p id="cycles">Cycles: {len(state["cycles"])}</p>
      <p id="equity">Equity {equity:.2f}. Peak {float(state["peak_equity"]):.2f}. Halted: {str(bool(state["halted"])).lower()}.</p>
      {position_html}
      {decision_html}
      <form method="post" action="/paper"><button type="submit">Run paper cycle</button></form>
    </section>
    <section>
      <h2>Risk limits</h2>
      <p>Risk budget {limits.risk_per_trade:.0%} of equity. Exposure cap {limits.max_exposure:.0%}. Stop {limits.stop_loss_pct:.0%} below entry. Entries halt after a {limits.max_drawdown:.0%} drawdown.</p>
    </section>
    <section>
      <h2>Backtest</h2>
      {backtest_html}
      <form method="post" action="/backtest"><button type="submit">Run backtest</button></form>
    </section>
    <section>
      <h2>Public price</h2>
      {quote_html}
      <form method="post" action="/quote"><button type="submit">Check public BTC price</button></form>
    </section>
    <section>
      <h2>Lessons</h2>
      <ul>{lessons}</ul>
    </section>
    <section>
      <h2>Closed trades</h2>
      {trades_html}
    </section>
    <section>
      <h2>Operational log</h2>
      <ul id="log">{log_lines}</ul>
    </section>
  </main>
</body>
</html>
"""


def page_state_json(root: Path) -> str:
    return json.dumps(load_state(root))
