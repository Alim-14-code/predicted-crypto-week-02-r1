#!/usr/bin/env python3
"""
Live trading bot for predicted-crypto-week-02 make.fun competition.
ZEC-led moderate-gross momentum strategy.
"""

import os
import sys
import json
import subprocess
import time
import re
from pathlib import Path
from decimal import Decimal, ROUND_DOWN

# Universe caps as fractions of equity
CAPS = {
    "ZEC": 0.030,
    "BTC": 0.012,
    "ETH": 0.010,
    "SOL": 0.008,
}

SYMBOLS = {
    "ZEC": "ZEC-PERP.HYPERLIQUID",
    "BTC": "BTC-PERP.HYPERLIQUID",
    "ETH": "ETH-PERP.HYPERLIQUID",
    "SOL": "SOL-PERP.HYPERLIQUID",
}

# Fallback qty_increment and min_qty per symbol (used if live fetch fails)
FALLBACK_INCREMENTS = {
    "ZEC-PERP.HYPERLIQUID": (Decimal("0.01"), Decimal("0.01")),
    "BTC-PERP.HYPERLIQUID": (Decimal("0.00001"), Decimal("0.00001")),
    "ETH-PERP.HYPERLIQUID": (Decimal("0.0001"), Decimal("0.0001")),
    "SOL-PERP.HYPERLIQUID": (Decimal("0.01"), Decimal("0.01")),
}

# Cache for instrument increments: symbol -> (qty_increment, min_qty)
_instrument_cache = {}


def get_instrument_increment(api_base, api_key, symbol):
    """Fetch qty_increment and min_qty for a symbol from predicted.gg API.
    Returns (qty_increment, min_qty) as Decimals, or falls back to known values."""
    if symbol in _instrument_cache:
        return _instrument_cache[symbol]

    import urllib.parse
    url = f"{api_base}/v1/instruments/{urllib.parse.quote(symbol, safe='')}"
    try:
        out = run_curl(["-H", f"Authorization: Bearer {api_key}",
                        "-H", "User-Agent: asep-zec-arus-bot/1.0", url])
        data = json.loads(out)
        qty_inc = Decimal(str(data["qty_increment"]))
        min_qty = Decimal(str(data["min_qty"]))
        _instrument_cache[symbol] = (qty_inc, min_qty)
        return qty_inc, min_qty
    except Exception as e:
        print(f"[{symbol}] Failed to fetch instrument info: {e}, using fallback", file=sys.stderr)
        fallback = FALLBACK_INCREMENTS.get(symbol)
        if fallback:
            _instrument_cache[symbol] = fallback
            return fallback
        # Ultimate fallback
        default = (Decimal("0.00001"), Decimal("0.00001"))
        _instrument_cache[symbol] = default
        return default


def floor_qty(qty, increment):
    """Floor qty DOWN to a whole multiple of increment using Decimal arithmetic."""
    d_qty = Decimal(str(qty))
    d_inc = Decimal(str(increment))
    # Floor division: (qty // increment) * increment
    floored = (d_qty // d_inc) * d_inc
    return floored


def fmt_qty_decimal(d):
    """Format a Decimal without trailing zeros or decimal point."""
    s = format(d, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s

COINS = {
    "ZEC": "ZEC",
    "BTC": "BTC",
    "ETH": "ETH",
    "SOL": "SOL",
}

GROSS_CAP = 0.06
MIN_ORDER_USD = 250.0
DRIFT_THRESHOLD = 200.0
CLOSE_THRESHOLD = 20.0
MIN_CLOSE_USD = 20.0  # full close allowed down to this level
DEADBAND = 0.003
TANH_SCALE = 0.02
MOM_WEIGHTS = (0.40, 0.40, 0.20)
MOM_WINDOWS = (7, 25, 73)
BARS_NEEDED = 74
HOURS_LOOKBACK = 100

EQUITY_BRAKE_NO_NEW = 99700.0
EQUITY_BRAKE_CLOSE = 99400.0
EQUITY_BRAKE_PROFIT = 100600.0
EQUITY_BRAKE_FLATTEN = 101000.0
PROFIT_GROSS_CAP = 0.02

SEQ_FILE_DEFAULT = Path.home() / "workspace" / "predicted" / "crypto-week02-seq.txt"

HL_INFO_URL = "https://api.hyperliquid.xyz/info"
PRED_BASE_DEFAULT = "https://api.predicted.gg"

def run_curl(args, input_data=None, timeout=30):
    cmd = ["curl", "-sS", "--max-time", str(timeout)] + args
    result = subprocess.run(cmd, input=input_data, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"curl failed ({result.returncode}): {result.stderr}")
    return result.stdout

def hl_candles(coin, now_ms):
    start = now_ms - HOURS_LOOKBACK * 3600 * 1000
    payload = json.dumps({
        "type": "candleSnapshot",
        "req": {"coin": coin, "interval": "1h", "startTime": start, "endTime": now_ms}
    })
    out = run_curl(["-X", "POST", HL_INFO_URL, "-H", "Content-Type: application/json", "-d", payload])
    data = json.loads(out)
    if not isinstance(data, list) or len(data) < BARS_NEEDED:
        raise RuntimeError(f"Insufficient bars for {coin}: got {len(data) if isinstance(data, list) else 'non-list'}")
    closes = [float(bar["c"]) for bar in data]
    return closes

def blended_momentum(closes):
    c = closes[-1]
    m1 = c / closes[-MOM_WINDOWS[0]] - 1.0
    m2 = c / closes[-MOM_WINDOWS[1]] - 1.0
    m3 = c / closes[-MOM_WINDOWS[2]] - 1.0
    return MOM_WEIGHTS[0] * m1 + MOM_WEIGHTS[1] * m2 + MOM_WEIGHTS[2] * m3

def target_notional(momentum, cap_usd):
    if abs(momentum) <= DEADBAND:
        return 0.0
    import math
    mag = abs(momentum) - DEADBAND
    sized = cap_usd * math.tanh(mag / TANH_SCALE)
    signed = 1.0 if momentum > 0 else -1.0
    # Floor up to MIN_ORDER_USD, never above cap
    result = signed * min(cap_usd, max(sized, MIN_ORDER_USD))
    return result

def get_equity(api_base, api_key):
    url = f"{api_base}/v1/account"
    out = run_curl(["-H", f"Authorization: Bearer {api_key}", "-H", "User-Agent: asep-zec-arus-bot/1.0", url])
    data = json.loads(out)
    return float(data["equity"])

def get_positions(api_base, api_key):
    url = f"{api_base}/v1/positions"
    out = run_curl(["-H", f"Authorization: Bearer {api_key}", "-H", "User-Agent: asep-zec-arus-bot/1.0", url])
    data = json.loads(out)
    return {item["symbol"]: float(item["qty"]) for item in data.get("items", [])}

def place_order(api_base, api_key, client_order_id, symbol, side, qty, price):
    url = f"{api_base}/v1/orders"
    payload = json.dumps({
        "client_order_id": client_order_id,
        "symbol": symbol,
        "asset_class": "crypto",
        "side": side,
        "type": "market",
        "qty": qty,
        "time_in_force": "gtc"
    })
    out = run_curl(["-X", "POST", "-H", f"Authorization: Bearer {api_key}",
                    "-H", "User-Agent: asep-zec-arus-bot/1.0",
                    "-H", "Content-Type: application/json", "-d", payload, url])
    return json.loads(out)

def fmt_qty(qty):
    d = Decimal(str(qty)).quantize(Decimal("0.000001"), rounding=ROUND_DOWN)
    s = format(d, "f")
    return s.rstrip("0").rstrip(".") if "." in s else s


def prepare_order_qty(api_base, api_key, symbol, raw_qty):
    """Prepare order quantity: floor to increment, validate against min_qty.
    Returns (qty_str, error_msg). If error_msg is not None, order should be skipped."""
    increment, min_qty = get_instrument_increment(api_base, api_key, symbol)
    floored = floor_qty(raw_qty, increment)
    if floored < min_qty or floored == 0:
        return None, f"floored qty {fmt_qty_decimal(floored)} < min_qty {fmt_qty_decimal(min_qty)} or zero, skipping"
    return fmt_qty_decimal(floored), None

def read_seq(seq_file):
    try:
        with open(seq_file, "r") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return 0

def write_seq(seq_file, n):
    seq_file.parent.mkdir(parents=True, exist_ok=True)
    with open(seq_file, "w") as f:
        f.write(str(n))

def main():
    if len(sys.argv) > 1 and sys.argv[1] in ("-h", "--help"):
        print("Usage: bot.py [--live|--close]")
        print("  default: dry-run (no orders placed)")
        print("  --live: place planned orders (requires CT_API_KEY and RACE_COMMIT8)")
        print("  --close: force all targets to 0 and place closing orders (requires CT_API_KEY and RACE_COMMIT8)")
        return 0

    mode = "dry"
    if len(sys.argv) > 1:
        if sys.argv[1] == "--live":
            mode = "live"
        elif sys.argv[1] == "--close":
            mode = "close"
        else:
            print(f"Unknown mode: {sys.argv[1]}", file=sys.stderr)
            return 1

    api_key = os.environ.get("CT_API_KEY")
    commit8 = os.environ.get("RACE_COMMIT8")
    api_base = os.environ.get("PREDICTED_API_URL") or os.environ.get("CT_API_URL") or PRED_BASE_DEFAULT
    seq_file = Path(os.environ.get("SEQ_FILE", SEQ_FILE_DEFAULT))

    if mode in ("live", "close"):
        if not api_key:
            print("CT_API_KEY required for --live/--close", file=sys.stderr)
            return 1
        if not commit8 or not re.match(r"^[a-f0-9]{8}$", commit8):
            print("RACE_COMMIT8 must be exactly 8 lowercase hex chars", file=sys.stderr)
            return 1

    # Assert caps sum <= gross cap
    total_cap = sum(CAPS.values())
    assert total_cap <= GROSS_CAP + 1e-9, f"Caps sum {total_cap:.3f} > gross cap {GROSS_CAP:.3f}"

    now_ms = int(time.time() * 1000)

    if api_key:
        equity = get_equity(api_base, api_key)
        positions = get_positions(api_base, api_key)
    else:
        equity = 100000.0
        positions = {}

    # Determine applicable gross cap based on equity brakes
    if equity < EQUITY_BRAKE_CLOSE:
        gross_cap_frac = 0.0
    elif equity > EQUITY_BRAKE_FLATTEN:
        gross_cap_frac = 0.0
    elif equity > EQUITY_BRAKE_PROFIT:
        gross_cap_frac = PROFIT_GROSS_CAP
    else:
        gross_cap_frac = GROSS_CAP

    # Scale caps if equity > profit brake
    leg_caps = {}
    for leg, frac in CAPS.items():
        if equity > EQUITY_BRAKE_PROFIT:
            # Scale all caps so gross <= 2% of equity
            scale = PROFIT_GROSS_CAP / GROSS_CAP
            leg_caps[leg] = equity * frac * scale
        else:
            leg_caps[leg] = equity * frac

    # Get latest prices and compute targets
    results = {}
    planned_orders = []

    for leg in CAPS:
        symbol = SYMBOLS[leg]
        coin = COINS[leg]
        cap_usd = leg_caps[leg]

        try:
            closes = hl_candles(coin, now_ms)
            price = closes[-1]
            mom = blended_momentum(closes)
        except Exception as e:
            print(f"[{leg}] Failed to fetch candles: {e}", file=sys.stderr)
            results[leg] = {"error": str(e)}
            continue

        target = target_notional(mom, cap_usd)

        # Apply brakes: close-all/flatten FIRST, then no-new-risk
        if equity < EQUITY_BRAKE_CLOSE or equity > EQUITY_BRAKE_FLATTEN:
            target = 0.0
        elif equity < EQUITY_BRAKE_NO_NEW:
            # No new risk: can only hold or shrink toward zero, never grow, never flip, never open from flat
            current_qty = positions.get(symbol, 0.0)
            current_notional = current_qty * price
            if current_notional == 0.0:
                target = 0.0
            elif target == 0.0:
                pass  # Allow shrinking to zero
            elif (target > 0) != (current_notional > 0):
                target = 0.0  # Never flip
            elif abs(target) > abs(current_notional):
                target = current_notional  # Never grow

        if mode == "close":
            target = 0.0

        current_qty = positions.get(symbol, 0.0)
        current_notional = current_qty * price
        delta = target - current_notional

        results[leg] = {
            "price": price,
            "momentum": mom,
            "current_usd": current_notional,
            "target_usd": target,
            "delta_usd": delta,
            "cap_usd": cap_usd,
        }

        # Full close (target 0, current nonzero, |delta| >= CLOSE_THRESHOLD) always planned
        is_full_close = (target == 0.0 and current_notional != 0.0 and abs(delta) >= CLOSE_THRESHOLD)
        # Normal order: |delta| >= DRIFT_THRESHOLD and |delta| >= MIN_ORDER_USD
        is_normal_order = (abs(delta) >= DRIFT_THRESHOLD and abs(delta) >= MIN_ORDER_USD)

        if is_full_close or is_normal_order:
            side = "buy" if delta > 0 else "sell"
            raw_qty = abs(delta) / price
            qty_str, error = prepare_order_qty(api_base, api_key, symbol, raw_qty)
            if error:
                print(f"[{leg}] {error}", file=sys.stderr)
            else:
                planned_orders.append((leg, symbol, side, qty_str, price, delta))

    # Assert sum of absolute TARGET notionals <= applicable gross cap (allow $1 rounding slack)
    target_gross = sum(abs(results[leg]["target_usd"]) for leg in CAPS if "target_usd" in results.get(leg, {}))
    assert target_gross <= equity * gross_cap_frac + 1.0, f"Target gross ${target_gross:.2f} > cap ${equity * gross_cap_frac:.2f}"

    # Print summary
    print(f"Equity: ${equity:.2f}")
    print(f"Gross cap: {gross_cap_frac*100:.1f}% (${equity * gross_cap_frac:.2f})")
    for leg in CAPS:
        r = results.get(leg, {})
        if "error" in r:
            print(f"  {leg}: ERROR - {r['error']}")
        else:
            print(f"  {leg}: px=${r['price']:.4f} mom={r['momentum']:.6f} cur=${r['current_usd']:.2f} tgt=${r['target_usd']:.2f} dlt=${r['delta_usd']:.2f}")
    print(f"Planned gross: ${target_gross:.2f}")

    if mode == "dry":
        print("DRY RUN - no orders placed")
        return 0

    # Place orders
    seq = read_seq(seq_file)
    for leg, symbol, side, qty_str, price, delta in planned_orders:
        seq += 1
        write_seq(seq_file, seq)
        cid = f"mf1.{commit8}.{seq}"
        try:
            resp = place_order(api_base, api_key, cid, symbol, side, qty_str, price)
            order_obj = resp.get("order")
            if order_obj is None:
                # Refusal - surface the error details
                code = resp.get("code", "unknown")
                message = resp.get("message", "no message")
                details = resp.get("details", {})
                reason = details.get("reason") if isinstance(details, dict) else None
                if reason:
                    print(f"[{leg}] ORDER REFUSED: code={code} message={message} reason={reason}", file=sys.stderr)
                else:
                    print(f"[{leg}] ORDER REFUSED: code={code} message={message}", file=sys.stderr)
                continue
            status = order_obj.get("status", "unknown")
            print(f"[{leg}] {side} {qty_str} {symbol} @ ${price:.4f} -> {cid} [{status}]")
        except Exception as e:
            print(f"[{leg}] Order failed: {e}", file=sys.stderr)

    return 0

if __name__ == "__main__":
    sys.exit(main())
