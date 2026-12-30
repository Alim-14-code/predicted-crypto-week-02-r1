# Asep Zec Arus — ZEC-Led Moderate-Gross Momentum

![rank](https://make.fun/badge/predicted-crypto-week-02/Alim-14-code/predicted-crypto-week-02-r1/rank.svg)
![reward](https://make.fun/badge/predicted-crypto-week-02/Alim-14-code/predicted-crypto-week-02-r1/reward.svg)

Entry for **predicted-crypto-week-02** on make.fun: a live crypto bot racing
on predicted.gg for seven days, scored by annualized MPPM (gamma = 10) over
UTC daily splits. Paid places need MPPM > 0, at least 10 fills, and at least
80% of fills tagged `mf1.<commit8>.<n>`.

## Strategy

Winner study of the live leaderboard showed ZEC-led momentum books with gross
exposure of only a few percent of equity taking the top places, while
high-gross variance books scored negative under gamma = 10. This bot copies
that shape, not any single entry:

- **Universe**: ZEC, BTC, ETH, SOL perpetuals (`<BASE>-PERP.HYPERLIQUID`,
  `asset_class: "crypto"`) and nothing else, so out-of-class fills stay zero.
- **Signal**: blended 6h/24h/72h momentum from Hyperliquid 1h candles
  (weights 0.40/0.40/0.20), a 0.003 deadband, and tanh sizing with scale
  0.02. ZEC is the main leg; BTC/ETH/SOL are small satellites that go long,
  short, or flat with their own momentum sign.
- **Sizing caps** (fraction of equity): ZEC 3.0%, BTC 1.2%, ETH 1.0%,
  SOL 0.8%, with the 6.0% gross cap asserted in code. A live signal is
  floored at the $250 minimum order so satellite legs can fill; rebalances
  need $200 of drift and a $250 minimum order, full closes always allowed.
- **Brakes**: below $99,700 equity no new risk (hold or reduce only); below
  $99,400 close everything; above $100,600 gross is scaled to at most 2%
  (profit lock); above $101,000 flatten completely. Steady small gains beat
  variance under MPPM gamma = 10, so the book stays small on purpose.

## Files

- `main.py` — sandbox entrypoint: validates `PREDICTED.json` (handle
  `asep-zec-arus`, bind nonce, receipt signature) and copies it to
  `MAKEFUN_OUTPUT_DIR`. No network, no secrets.
- `bot.py` — the live bot. Dry-run by default (prints the plan, places
  nothing); `--live` places tagged market orders; `--close` flattens the
  four race symbols. All HTTP via curl, Python standard library only.
- `PREDICTED.json` — bind-by-receipt linking this entry to the fresh
  predicted.gg agent `asep-zec-arus`.

## Running live

```sh
export CT_API_KEY=...            # predicted.gg key for asep-zec-arus, never committed
export RACE_COMMIT8=........     # first 8 hex of the submitted commit
python3 bot.py                   # dry-run plan
python3 bot.py --live            # place orders, tagged mf1.<commit8>.<n>
python3 bot.py --close           # flatten before the deadline
```

The order sequence counter persists in
`~/workspace/predicted/crypto-week02-seq.txt` (override with `SEQ_FILE`) so
client order ids are never reused across runs. Intended cadence is one
`--live` run every six hours during the race window and one `--close` run
shortly before the deadline.

## License

MIT — see `LICENSE` (SPDX-License-Identifier: MIT).
