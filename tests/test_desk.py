"""Risk, paper, backtest, and desk HTTP checks."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from cryptofirmbots.__main__ import main
from cryptofirmbots.engine import run_backtest, run_paper_cycle
from cryptofirmbots.market import MarketDataError, fetch_public_btc, flat_candles, sample_candles
from cryptofirmbots.memory import exclusive_state, load_state, new_state, read_log_tail
from cryptofirmbots.risk import DEFAULT_LIMITS, Limits, position_quantity, stop_price
from cryptofirmbots.server import Desk, DeskServer, _handler
from cryptofirmbots.strategy import decide


class RiskTests(unittest.TestCase):
    def test_exposure_cap_binds_before_risk_budget(self) -> None:
        equity = 10_000.0
        price = 50.0
        quantity = position_quantity(equity, price)
        notional = quantity * price
        self.assertAlmostEqual(notional, equity * DEFAULT_LIMITS.max_exposure)
        risk_at_stop = quantity * (price - stop_price(price))
        self.assertLess(risk_at_stop, equity * DEFAULT_LIMITS.risk_per_trade)

    def test_wide_stop_lets_risk_budget_bind(self) -> None:
        limits = Limits(stop_loss_pct=0.50)
        equity = 10_000.0
        price = 100.0
        quantity = position_quantity(equity, price, limits)
        self.assertAlmostEqual(quantity * price * limits.stop_loss_pct, equity * limits.risk_per_trade)

    def test_stop_is_two_percent_below_entry(self) -> None:
        self.assertAlmostEqual(stop_price(250.0), 245.0)


class StrategyTests(unittest.TestCase):
    def test_sample_path_ends_on_a_long_entry(self) -> None:
        candles = sample_candles()
        decision = decide([candle.close for candle in candles])
        self.assertEqual(decision.action, "enter_long")
        self.assertEqual(decision.reason, "sma_cross_up")
        self.assertIsNotNone(decision.rsi)
        self.assertLess(decision.rsi, DEFAULT_LIMITS.rsi_max_entry)

    def test_flat_path_holds(self) -> None:
        candles = flat_candles()
        decision = decide([candle.close for candle in candles])
        self.assertEqual(decision.action, "hold")


class PaperTests(unittest.TestCase):
    def test_paper_cycle_opens_a_capped_long(self) -> None:
        candles = sample_candles()
        state = new_state()
        run_paper_cycle(state, candles)
        position = state["position"]
        self.assertIsNotNone(position)
        notional = position["qty"] * position["entry"]
        self.assertAlmostEqual(notional, DEFAULT_LIMITS.initial_equity * DEFAULT_LIMITS.max_exposure)
        self.assertAlmostEqual(position["stop"], stop_price(position["entry"]))
        self.assertEqual(state["cycles"][-1]["action"], "enter_long")

        run_paper_cycle(state, candles)
        self.assertEqual(state["position"]["qty"], position["qty"])
        self.assertEqual(state["cycles"][-1]["events"], ["already_in_position"])

    def test_drawdown_blocks_a_new_entry(self) -> None:
        state = new_state()
        state["cash"] = 8_900.0
        state["peak_equity"] = 10_000.0
        run_paper_cycle(state, sample_candles())
        self.assertIsNone(state["position"])
        self.assertTrue(state["halted"])
        self.assertEqual(state["cycles"][-1]["action"], "blocked")
        self.assertIn("Drawdown threshold reached; new entries are blocked.", state["lessons"])

    def test_stop_loss_closes_the_position(self) -> None:
        candles = flat_candles()
        price = candles[-1].close
        state = new_state()
        state["cash"] = 9_000.0
        state["position"] = {
            "symbol": "SAMPLE-BTC",
            "qty": 10.0,
            "entry": price * 1.05,
            "stop": price * 1.01,
            "opened_on": candles[0].date,
        }
        run_paper_cycle(state, candles)
        self.assertIsNone(state["position"])
        self.assertEqual(state["trades"][-1]["reason"], "stop_loss")
        self.assertLess(state["trades"][-1]["pnl"], 0)


class BacktestTests(unittest.TestCase):
    def test_backtest_reports_the_open_sample_trade(self) -> None:
        summary = run_backtest(sample_candles())
        self.assertGreater(summary["cycles"], 0)
        self.assertIsNotNone(summary["open_position"])
        self.assertGreaterEqual(summary["equity"], 0)
        self.assertGreaterEqual(summary["max_drawdown"], 0)
        self.assertLessEqual(summary["max_drawdown"], 1)
        position = summary["open_position"]
        notional = position["qty"] * position["entry"]
        self.assertLessEqual(notional, DEFAULT_LIMITS.initial_equity * DEFAULT_LIMITS.max_exposure + 1e-6)


class QuoteTests(unittest.TestCase):
    def test_coinbase_fallback_when_binance_fails(self) -> None:
        def urlopen(request, timeout):
            url = request.full_url
            if "binance" in url:
                raise urllib.error.HTTPError(url, 451, "unavailable", hdrs=None, fp=None)
            self.assertIn("coinbase", url)

            class Response:
                def read(self):
                    return json.dumps({"data": {"amount": "50000.5", "base": "BTC", "currency": "USD"}}).encode()

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

            return Response()

        quote = fetch_public_btc(urlopen=urlopen, timeout=1)
        self.assertEqual(quote["source"], "coinbase")
        self.assertAlmostEqual(quote["price"], 50000.5)

    def test_both_sources_fail(self) -> None:
        def urlopen(request, timeout):
            raise urllib.error.URLError("down")

        with self.assertRaises(MarketDataError):
            fetch_public_btc(urlopen=urlopen, timeout=1)


class StateLockTests(unittest.TestCase):
    def test_quote_keeps_a_paper_cycle_that_lands_during_the_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            desk = Desk(root)

            def fetch_during_paper() -> dict:
                desk.run_paper()
                return {
                    "source": "coinbase",
                    "symbol": "BTC-USD",
                    "price": 50000.0,
                    "as_of": "2026-12-04T00:00:00Z",
                }

            quote = desk.refresh_quote(fetch=fetch_during_paper)
            state = load_state(root)
            self.assertEqual(quote["price"], 50000.0)
            self.assertEqual(len(state["cycles"]), 1)
            self.assertIsNotNone(state["position"])
            self.assertEqual(state["last_quote"]["source"], "coinbase")

    def test_lock_blocks_another_process_until_released(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            marker = root / "released"
            script = (
                "from pathlib import Path\n"
                "import os\n"
                "from cryptofirmbots.memory import exclusive_state\n"
                "root = Path(os.environ['DESK_ROOT'])\n"
                "with exclusive_state(root):\n"
                "    Path(os.environ['DESK_MARKER']).write_text('in')\n"
            )
            env = os.environ.copy()
            env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1] / "src")
            env["DESK_ROOT"] = str(root)
            env["DESK_MARKER"] = str(marker)
            with exclusive_state(root):
                process = subprocess.Popen(
                    [sys.executable, "-c", script],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                time.sleep(0.4)
                self.assertFalse(marker.exists())
                self.assertIsNone(process.poll())
            process.wait(timeout=5)
            self.assertEqual(process.returncode, 0)
            self.assertEqual(marker.read_text(), "in")


class CommandTests(unittest.TestCase):
    def test_live_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stderr(StringIO()):
                code = main(["--root", directory, "live"])
        self.assertEqual(code, 2)

    def test_paper_command_persists_memory_and_log(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            with redirect_stdout(StringIO()):
                code = main(["--root", directory, "paper"])
            self.assertEqual(code, 0)
            state = load_state(Path(directory))
            self.assertIsNotNone(state["position"])
            self.assertEqual(len(state["cycles"]), 1)
            log = read_log_tail(Path(directory))
            self.assertTrue(any("paper action=enter_long" in line for line in log))


class HttpTests(unittest.TestCase):
    def test_paper_and_backtest_buttons_mutate_the_book(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            desk = Desk(Path(directory))
            server = DeskServer(("127.0.0.1", 0), _handler(desk))
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            port = server.server_address[1]
            try:
                health = urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5)
                self.assertEqual(health.read(), b"ok\n")
                before = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
                self.assertIn("Cycles: 0", before)
                self.assertIn("No open position.", before)
                self._post(port, "/paper")
                after = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
                self.assertIn("Cycles: 1", after)
                self.assertIn("Long SAMPLE-BTC", after)
                self.assertIn("paper action=enter_long", after)
                self._post(port, "/paper")
                second = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
                self.assertIn("Cycles: 2", second)
                self.assertEqual(second.count("Long SAMPLE-BTC"), 1)
                self._post(port, "/backtest")
                reported = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode()
                self.assertIn("Backtest equity", reported)
            finally:
                server.shutdown()
                server.server_close()

    def _post(self, port: int, path: str) -> None:
        request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=b"", method="POST")
        with urllib.request.urlopen(request, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("CryptoFirm paper desk", response.read().decode())


if __name__ == "__main__":
    unittest.main()
