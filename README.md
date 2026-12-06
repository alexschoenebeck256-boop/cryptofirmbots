# cryptofirmbots

Local paper-trading desk for strategy research. It replays a bundled daily price path, sizes positions from a fixed risk budget, and writes each decision to `var/memory.json` and `var/ops.log`.

Live trading is disabled. `python3 -m cryptofirmbots live` exits with an error and does not place orders. The public BTC quote is display-only and needs no API key.

## Run

```bash
export PYTHONPATH=src
python3 -m unittest discover -s tests -v
python3 -m cryptofirmbots backtest
python3 -m cryptofirmbots paper
python3 -m cryptofirmbots serve --host 0.0.0.0 --port 8765
```

The desk listens on port 8765. **Run paper cycle** applies today's sample-path signal to the book. **Run backtest** replays the whole path. **Check public BTC price** stores a public spot price from Binance, or from Coinbase if Binance is unavailable.

Dependency check used by the Cloud Agent install:

```bash
bash scripts/dev-install.sh
bash scripts/dev-start.sh
```

The package uses the Python standard library only. `PYTHONPATH=src` is how the process finds it.

## Risk limits

- Risk budget: 1% of equity per trade
- Exposure cap: 20% of equity (this cap binds before the risk budget when the stop is 2%)
- Stop-loss: 2% below the entry, filled at the daily close
- New entries stop after a 10% drawdown from peak equity
