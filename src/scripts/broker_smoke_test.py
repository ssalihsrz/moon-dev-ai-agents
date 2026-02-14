"""Smoke-test broker connectivity and a controlled order flow."""

from __future__ import annotations

import argparse
import os
import sys

# Ensure project root is on sys.path when script is run directly.
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.append(PROJECT_ROOT)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Broker smoke test")
    parser.add_argument(
        "--broker",
        default=None,
        help="Execution broker (paper, coinbase, questrade, wealthsimple, solana).",
    )
    parser.add_argument(
        "--symbol",
        default="BTC-USD",
        help="Symbol to test (or Solana token address for solana mode).",
    )
    parser.add_argument(
        "--buy-usd",
        type=float,
        default=0.0,
        help="Optional USD notional to buy.",
    )
    parser.add_argument(
        "--sell-all",
        action="store_true",
        help="Sell the full position for --symbol.",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Place live orders. Default is dry run.",
    )
    return parser


def main() -> None:
    from src.execution.trade_executor import TradeExecutor

    args = _build_parser().parse_args()
    dry_run = not args.live

    executor = TradeExecutor(execution_broker=args.broker)
    print("Broker health:", executor.health_check())
    print(f"Buying power (USD): {executor.get_buying_power_usd():.2f}")

    try:
        positions = executor.list_positions()
    except Exception as exc:
        positions = []
        print(f"Could not list positions: {exc}")

    if positions:
        print("Open positions:")
        for position in positions[:20]:
            print(
                f"  - {position.symbol}: qty={position.quantity}, "
                f"value={position.market_value}"
            )
    else:
        print("Open positions: none")

    current_value = executor.get_position_value_usd(args.symbol)
    print(f"Current {args.symbol} position value: ${current_value:.2f}")

    if args.buy_usd > 0:
        print(f"Submitting BUY ${args.buy_usd:.2f} for {args.symbol} (dry_run={dry_run})")
        result = executor.buy_notional(args.symbol, args.buy_usd, dry_run=dry_run)
        print("Buy result:", result)

    if args.sell_all:
        print(f"Submitting SELL ALL for {args.symbol} (dry_run={dry_run})")
        result = executor.sell_all(args.symbol, dry_run=dry_run)
        print("Sell result:", result)

    updated_value = executor.get_position_value_usd(args.symbol)
    print(f"Updated {args.symbol} position value: ${updated_value:.2f}")


if __name__ == "__main__":
    main()

