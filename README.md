# Asep Zec Arus — ZEC-Led Moderate-Gross Momentum

![rank](https://make.fun/badge/predicted-crypto-week-02/Alim-14-code/predicted-crypto-week-02-r1/rank.svg)
![reward](https://make.fun/badge/predicted-crypto-week-02/Alim-14-code/predicted-crypto-week-02-r1/reward.svg)

## Competition & Scoring

This is the **predicted-crypto-week-02** competition on make.fun. A live crypto bot races on predicted.gg for seven days, scored by **annualized MPPM (gamma=10)** over UTC daily splits.

**Paid placement requirements:**
- MPPM > 0
- ≥ 10 fills during the week
- ≥ 80% of fills tagged with `client_order_id` matching `mf1.<commit8>.<n>`

The sandbox entrypoint (`main.py`) only copies `PREDICTED.json` to the output directory; the live bot runs outside the sandbox.

## Winner-Study Rationale

Top leaderboard books were **ZEC-led momentum** with gross exposure of only a few percent of equity. High-gross variance books scored negative under gamma=10. This entry copies that shape: a small, steady book with ZEC as the main leg.

## Strategy

**Universe (nothing else — out-of-class fills stay zero):**
- ZEC → ZEC-PERP.HYPERLIQUID, cap 3.0% of equity
- BTC → BTC-PERP.HYPERLIQUID, cap 1.2%
- ETH → ETH-PERP.HYPERLIQUID, cap 1.0%
- SOL → SOL-PERP.HYPERLIQUID, cap 0.8%

**Signal:** 1-hour candles from Hyperliquid (100 hours lookback, require ≥ 74 bars).  
**Blended momentum:**
```
0.40 × (c[-1]/c[-7] - 1)   # ~6h
+ 0.40 × (c[-1]/c[-25] - 1)  # ~24h
+ 0.20 × (c[-1]/c[-73] - 1)  # ~72h
```

**Target notional per leg:**
- Deadband 0.003 (inside it → target = 0)
- Otherwise: `sign(momentum) × cap_usd × tanh((|momentum| - 0.003) / 0.02)`
- Floored at $250 minimum order, never above leg cap

**Account data:** Queried from predicted.gg API (`/v1/account` for equity, `/v1/positions` for perps with signed qty). Current leg notional = `qty × latest close`.

## Equity Brakes (four tiers)

| Equity | Action |
|--------|--------|
| < 99,700 | No new risk — legs may only hold or shrink toward zero, never grow, never flip, never open from flat |
| < 99,400 | Close all — all targets forced to 0 |
| > 100,600 | Profit lock — scale all caps so gross ≤ 2% of equity |
| > 101,000 | Flatten — all targets forced to 0 |

Code asserts planned gross ≤ applicable gross cap (allowing $1 rounding slack).

## Orders

POST `/v1/orders` with JSON:
```json
{
  "client_order_id": "mf1.<commit8>.<n>",
  "symbol": "BTC-PERP.HYPERLIQUID",
  "asset_class": "crypto",
  "side": "buy|sell",
  "type": "market",
  "qty": "string of abs(delta_usd)/price rounded to 6 decimals, trailing zeros stripped",
  "time_in_force": "gtc"
}
```

**Skip conditions:** `|delta| < $200` drift OR `|delta| < $250` minimum order — except a full close (target 0, current nonzero) allowed down to $20. One leg failing never blocks others; failures reported to stderr.

## Modes

- **Default (dry-run):** Prints equity, per-leg price/momentum/current/target/delta and planned gross. Places NO orders. Without `CT_API_KEY` assumes $100,000 equity and no positions; with `CT_API_KEY` reads live account.
- **`--live`:** Places the planned orders. Requires `CT_API_KEY` and `RACE_COMMIT8` (exactly 8 lowercase hex chars).
- **`--close`:** Forces all targets to 0 and places closing orders. Requires `CT_API_KEY` and `RACE_COMMIT8`.

Order IDs are `mf1.<commit8>.<n>` with `n` persisted in `SEQ_FILE` (env `SEQ_FILE`, default `~/workspace/predicted/crypto-week02-seq.txt`): counter is read, incremented, and written back **before each order** so IDs are never reused.

API base via `PREDICTED_API_URL` or `CT_API_URL`, default `https://api.predicted.gg`.

## Files

- `main.py` — Sandbox entrypoint. Validates `PREDICTED.json` (handle, client_order_id format, signature, symbol, asset_class) and copies it to `MAKEFUN_OUTPUT_DIR`.
- `bot.py` — Live trading bot. Python stdlib only, all HTTP via `curl` subprocess. No third-party packages.
- `PREDICTED.json` — Competition receipt (provided, not modified).
- `README.md` — This file.

## Running

```bash
# Dry-run without API key (assumes $100k equity, flat)
python3 bot.py

# Dry-run with live account data
CT_API_KEY=... python3 bot.py

# Live trading (places orders)
CT_API_KEY=... RACE_COMMIT8=abcdef12 python3 bot.py --live

# Emergency close
CT_API_KEY=... RACE_COMMIT8=abcdef12 python3 bot.py --close
```

**Never commit `CT_API_KEY`.** Store it in your environment or a `.env` file.

## Persisted Sequence File

The sequence counter lives at `~/workspace/predicted/crypto-week02-seq.txt` (or `SEQ_FILE` env). It is incremented and saved **before** each order submission so client_order_ids are never reused, even if the process crashes mid-run.

## Schedule

Designed for a six-hour cadence (cron `0 */6 * * *`) plus a final `--close` run at race end.

## License

MIT — see `LICENSE`.