#!/usr/bin/env python3
"""
Sandbox entrypoint for predicted-crypto-week-02 make.fun competition.
Validates PREDICTED.json and copies it to the output directory.
"""

import os
import sys
import json
import re
import shutil
from pathlib import Path


def main() -> int:
    # Source directory: MAKEFUN_BOT_DIR or directory containing this script
    source_dir = Path(os.environ.get("MAKEFUN_BOT_DIR", Path(__file__).parent)).resolve()
    # Output directory: MAKEFUN_OUTPUT_DIR or /output
    output_dir = Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")).resolve()

    predicted_path = source_dir / "PREDICTED.json"

    # Read and parse PREDICTED.json
    try:
        with open(predicted_path, "r") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        print(f"Failed to read PREDICTED.json: {e}", file=sys.stderr)
        return 1

    # Validate handle
    if data.get("handle") != "asep-zec-arus":
        print(f"Invalid handle: expected 'asep-zec-arus', got '{data.get('handle')}'", file=sys.stderr)
        return 1

    order = data.get("order", {})
    receipt = data.get("receipt", {})

    # Validate order.client_order_id matches ^mf1:[a-z2-7]{40}$
    client_order_id = order.get("client_order_id", "")
    if not re.match(r"^mf1:[a-z2-7]{40}$", client_order_id):
        print(f"Invalid client_order_id format: '{client_order_id}'", file=sys.stderr)
        return 1

    # Validate receipt.signature present and non-empty
    signature = receipt.get("signature", "")
    if not signature:
        print("Missing or empty receipt.signature", file=sys.stderr)
        return 1

    # Validate order.symbol == "BTC-USD"
    if order.get("symbol") != "BTC-USD":
        print(f"Invalid symbol: expected 'BTC-USD', got '{order.get('symbol')}'", file=sys.stderr)
        return 1

    # Validate order.asset_class == "crypto"
    if order.get("asset_class") != "crypto":
        print(f"Invalid asset_class: expected 'crypto', got '{order.get('asset_class')}'", file=sys.stderr)
        return 1

    # Create output directory if missing
    output_dir.mkdir(parents=True, exist_ok=True)

    # Copy PREDICTED.json to output directory
    output_path = output_dir / "PREDICTED.json"
    try:
        shutil.copy2(predicted_path, output_path)
    except OSError as e:
        print(f"Failed to copy PREDICTED.json to output: {e}", file=sys.stderr)
        return 1

    print(f"Copied PREDICTED.json to {output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())