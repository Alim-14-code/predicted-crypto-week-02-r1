"""Sandbox entrypoint for predicted-crypto-week-02.

Validates PREDICTED.json (bind-by-receipt for agent asep-zec-arus) and copies
it to MAKEFUN_OUTPUT_DIR. Live trading runs outside the sandbox via bot.py.
Stdlib only, no network, no secrets.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import sys

NONCE_RE = re.compile(r"^mf1:[a-z2-7]{40}$")
EXPECTED_HANDLE = "asep-zec-arus"


def main() -> int:
    bot_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", Path(__file__).resolve().parent))
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))
    src = bot_dir / "PREDICTED.json"
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"PREDICTED.json unreadable: {exc}", file=sys.stderr)
        return 1
    handle = doc.get("handle")
    order = doc.get("order") if isinstance(doc.get("order"), dict) else {}
    receipt = doc.get("receipt") if isinstance(doc.get("receipt"), dict) else {}
    nonce = str(order.get("client_order_id") or "")
    if handle != EXPECTED_HANDLE:
        print(f"unexpected handle: {handle!r}", file=sys.stderr)
        return 1
    if not NONCE_RE.match(nonce):
        print(f"bind nonce malformed: {nonce!r}", file=sys.stderr)
        return 1
    if not receipt.get("signature"):
        print("receipt signature missing", file=sys.stderr)
        return 1
    if order.get("symbol") != "BTC-USD" or order.get("asset_class") != "crypto":
        print("bind order is not the BTC-USD crypto resting limit", file=sys.stderr)
        return 1
    output_dir.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, output_dir / "PREDICTED.json")
    print(f"PREDICTED.json validated for @{handle} and copied to {output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
