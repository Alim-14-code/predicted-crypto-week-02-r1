"""Asep Zec Arus - ZEC-led moderate-gross momentum bot for predicted-crypto-week-02.

Strategy (built for MPPM gamma=10, which punishes variance hard):
  * Universe: ZEC/BTC/ETH/SOL perpetuals on predicted.gg
    (``<BASE>-PERP.HYPERLIQUID``, asset_class="crypto") and nothing else.
  * Signal: blended 6h/24h/72h momentum from Hyperliquid 1h candles
    (weights 0.40/0.40/0.20), deadband 0.003, tanh sizing scale 0.02.
    ZEC is the main leg; BTC/ETH/SOL are small satellite legs that can
    go long, short, or flat with the sign of their own momentum.
  * Sizing caps (fraction of equity): ZEC 3.0%, BTC 1.2%, ETH 1.0%,
    SOL 0.8% - asserted gross cap 6.0% of equity in code. A nonzero
    target is floored at the $250 minimum order so satellite legs can
    actually fill; rebalances need a $200 drift and a $250 minimum
    order (full closes are always allowed).
  * Brakes: equity < $99,700 -> no new risk (targets clamped to the
    current position magnitude); equity < $99,400 -> close everything;
    equity > $100,600 -> gross scaled down to <= 2% (profit lock);
    equity > $101,000 -> flatten completely.

Modes:
  * default        dry-run: print the plan, place no orders. Uses the
                   live account when CT_API_KEY is set, otherwise
                   assumes $100,000 equity and no positions.
  * --live         place the planned market orders on predicted.gg.
                   Requires CT_API_KEY and RACE_COMMIT8 (first 8 hex of
                   the submitted commit). Every order is tagged
                   client_order_id "mf1.<commit8>.<n>" with n persisted
                   in SEQ_FILE so ids are never reused across runs.
  * --close        close every open position in the four race symbols
                   (tagged the same way). Requires the same env as --live.

Environment:
  CT_API_KEY       predicted.gg API key for agent asep-zec-arus (never committed)
  RACE_COMMIT8     submitted commit prefix for order tagging
  SEQ_FILE         sequence counter path
                   (default ~/workspace/predicted/crypto-week02-seq.txt)
  PREDICTED_API_URL / CT_API_URL   API base (default https://api.predicted.gg)

All HTTP goes through curl (stdlib subprocess) - no third-party packages.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

API_BASE = (
    os.environ.get("PREDICTED_API_URL", "").strip()
    or os.environ.get("CT_API_URL", "").strip()
    or "https://api.predicted.gg"
).rstrip("/")
HYPERLIQUID_INFO = "https://api.hyperliquid.xyz/info"
USER_AGENT = "asep-zec-arus-crypto-week02"
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")

# coin -> (predicted.gg symbol, cap as fraction of equity)
LEGS: dict[str, tuple[str, float]] = {
    "ZEC": ("ZEC-PERP.HYPERLIQUID", 0.030),
    "BTC": ("BTC-PERP.HYPERLIQUID", 0.012),
    "ETH": ("ETH-PERP.HYPERLIQUID", 0.010),
    "SOL": ("SOL-PERP.HYPERLIQUID", 0.008),
}
GROSS_CAP_FRAC = 0.06
assert sum(cap for _, cap in LEGS.values()) <= GROSS_CAP_FRAC + 1e-12

DEADBAND = 0.003
TANH_SCALE = 0.02
WEIGHTS = ((6, 0.40), (24, 0.40), (72, 0.20))  # (lookback hours, weight)
DRIFT_USD = 200.0
MIN_ORDER_USD = 250.0
NO_NEW_RISK_EQUITY = 99_700.0
CLOSE_ALL_EQUITY = 99_400.0
PROFIT_LOCK_EQUITY = 100_600.0
PROFIT_LOCK_GROSS_FRAC = 0.02
FLATTEN_EQUITY = 101_000.0
DEFAULT_SEQ_FILE = "~/workspace/predicted/crypto-week02-seq.txt"


def http_json(url: str, payload: dict | None = None, api_key: str = "") -> object:
    cmd = ["curl", "-sS", "-m", "30", "-H", "Accept: application/json",
           "-H", f"User-Agent: {USER_AGENT}"]
    if api_key:
        cmd += ["-H", f"Authorization: Bearer {api_key}"]
    if payload is not None:
        cmd += ["-X", "POST", "-H", "Content-Type: application/json",
                "-d", json.dumps(payload)]
    cmd.append(url)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    if proc.returncode != 0:
        raise RuntimeError(f"curl {url} failed: {proc.stderr.strip()[:300]}")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"non-JSON from {url}: {proc.stdout[:300]}") from exc


def fetch_closes(coin: str) -> list[float]:
    now_ms = int(time.time() * 1000)
    payload = {"type": "candleSnapshot", "req": {
        "coin": coin, "interval": "1h",
        "startTime": now_ms - 100 * 3600 * 1000, "endTime": now_ms}}
    doc = http_json(HYPERLIQUID_INFO, payload)
    if not isinstance(doc, list) or len(doc) < 74:
        raise RuntimeError(f"{coin}: only {len(doc) if isinstance(doc, list) else 0} candles")
    closes = [float(bar["c"]) for bar in doc]
    if any(not math.isfinite(c) or c <= 0 for c in closes):
        raise RuntimeError(f"{coin}: bad candle close")
    return closes


def blended_momentum(closes: list[float]) -> float:
    total = 0.0
    for hours, weight in WEIGHTS:
        total += weight * (closes[-1] / closes[-1 - hours] - 1.0)
    return total


def target_notional(momentum: float, cap_usd: float) -> float:
    excess = abs(momentum) - DEADBAND
    if excess <= 0 or cap_usd <= 0:
        return 0.0
    strength = math.tanh(excess / TANH_SCALE)
    signed = math.copysign(cap_usd * strength, momentum)
    # Floor a live signal at the minimum order so satellite legs can fill,
    # without ever exceeding the leg cap.
    if abs(signed) < MIN_ORDER_USD:
        signed = math.copysign(min(MIN_ORDER_USD, cap_usd), momentum)
    return signed


def fetch_account(api_key: str) -> tuple[float, dict[str, float]]:
    account = http_json(f"{API_BASE}/v1/account", api_key=api_key)
    equity = float(account.get("equity") or 0.0)  # type: ignore[union-attr]
    if not math.isfinite(equity) or equity <= 0:
        raise RuntimeError("account equity unavailable")
    doc = http_json(f"{API_BASE}/v1/positions", api_key=api_key)
    positions: dict[str, float] = {}
    for item in doc.get("items", []):  # type: ignore[union-attr]
        positions[str(item["symbol"])] = float(item.get("qty") or 0.0)
    return equity, positions


class OrderTagger:
    """Persisted mf1.<commit8>.<n> sequence; ids are never reused."""

    def __init__(self, commit8: str, seq_file: Path) -> None:
        if not COMMIT8_RE.match(commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 lowercase hex chars")
        self.commit8 = commit8
        self.seq_file = seq_file
        try:
            self.seq = int(seq_file.read_text(encoding="utf-8").strip() or "0")
        except (OSError, ValueError):
            self.seq = 0

    def next_id(self) -> str:
        self.seq += 1
        self.seq_file.parent.mkdir(parents=True, exist_ok=True)
        self.seq_file.write_text(f"{self.seq}\n", encoding="utf-8")
        return f"mf1.{self.commit8}.{self.seq}"


def place_market(api_key: str, tagger: OrderTagger, symbol: str,
                 delta_usd: float, price: float) -> str:
    qty = abs(delta_usd) / price
    qty_text = f"{qty:.6f}".rstrip("0").rstrip(".")
    if float(qty_text) <= 0:
        raise RuntimeError(f"{symbol}: qty rounds to zero")
    order = {
        "client_order_id": tagger.next_id(),
        "symbol": symbol,
        "asset_class": "crypto",
        "side": "buy" if delta_usd > 0 else "sell",
        "type": "market",
        "qty": qty_text,
        "time_in_force": "gtc",
    }
    accepted = http_json(f"{API_BASE}/v1/orders", order, api_key=api_key)
    if not isinstance(accepted, dict) or "order" not in accepted:
        raise RuntimeError(f"{symbol}: unexpected order response {str(accepted)[:300]}")
    status = accepted["order"].get("status", "?")
    return f"{order['side']} {qty_text} {symbol} (~${abs(delta_usd):,.0f}) " \
           f"id={order['client_order_id']} status={status}"


def plan(equity: float, positions: dict[str, float],
         prices: dict[str, float], momenta: dict[str, float],
         force_flat: bool = False) -> list[tuple[str, str, float, float, float]]:
    """Return [(coin, symbol, current_usd, target_usd, delta_usd)]."""
    gross_cap = GROSS_CAP_FRAC
    if equity > PROFIT_LOCK_EQUITY:
        gross_cap = PROFIT_LOCK_GROSS_FRAC
    scale = gross_cap / GROSS_CAP_FRAC
    rows = []
    for coin, (symbol, cap_frac) in LEGS.items():
        price = prices[coin]
        current = positions.get(symbol, 0.0) * price
        if force_flat or equity > FLATTEN_EQUITY or equity < CLOSE_ALL_EQUITY:
            target = 0.0
        else:
            target = target_notional(momenta[coin], equity * cap_frac * scale)
            if equity < NO_NEW_RISK_EQUITY:
                # Hold or reduce only: never grow a leg, never flip it.
                if target == 0.0 or (target > 0) != (current > 0):
                    target = 0.0 if current == 0.0 else target
                    if current != 0.0 and (target > 0) != (current > 0):
                        target = 0.0
                elif abs(target) > abs(current):
                    target = current
        rows.append((coin, symbol, current, target, target - current))
    planned_gross = sum(abs(r[3]) for r in rows)
    assert planned_gross <= equity * gross_cap + 1.0, \
        f"gross cap breached: {planned_gross:.0f} > {equity * gross_cap:.0f}"
    return rows


def main(argv: list[str]) -> int:
    live = "--live" in argv
    close = "--close" in argv
    api_key = os.environ.get("CT_API_KEY", "").strip()

    prices: dict[str, float] = {}
    momenta: dict[str, float] = {}
    for coin in LEGS:
        closes = fetch_closes(coin)
        prices[coin] = closes[-1]
        momenta[coin] = blended_momentum(closes)

    if api_key:
        equity, positions = fetch_account(api_key)
    elif live or close:
        print("CT_API_KEY required for --live/--close", file=sys.stderr)
        return 2
    else:
        equity, positions = 100_000.0, {}

    rows = plan(equity, positions, prices, momenta, force_flat=close)
    mode = "CLOSE" if close else ("LIVE" if live else "DRY-RUN")
    print(f"[{mode}] equity=${equity:,.2f} gross_cap=${equity * GROSS_CAP_FRAC:,.0f}")
    for coin, symbol, current, target, delta in rows:
        print(f"  {coin:3s} px={prices[coin]:>10.4f} mom={momenta[coin] * 100:+.3f}% "
              f"current=${current:,.0f} target=${target:,.0f} delta=${delta:,.0f}")
    print(f"  planned gross=${sum(abs(r[3]) for r in rows):,.0f}")

    if not (live or close):
        return 0

    tagger = OrderTagger(
        os.environ.get("RACE_COMMIT8", "").strip().lower(),
        Path(os.environ.get("SEQ_FILE", DEFAULT_SEQ_FILE)).expanduser(),
    )
    placed = 0
    for coin, symbol, current, target, delta in rows:
        closing = target == 0.0 and current != 0.0
        if abs(delta) < DRIFT_USD and not closing:
            continue
        if abs(delta) < MIN_ORDER_USD and not closing:
            continue
        if closing and abs(delta) < 20.0:
            continue
        try:
            print("  " + place_market(api_key, tagger, symbol, delta, prices[coin]))
            placed += 1
        except Exception as exc:  # one leg refusing must not block the rest
            print(f"  {coin} order failed: {exc}", file=sys.stderr)
    print(f"placed {placed} order(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
