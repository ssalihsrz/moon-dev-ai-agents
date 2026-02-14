"""Execution router that supports Solana and centralized broker adapters."""

from __future__ import annotations

import os

from src.config import max_usd_order_size, slippage
from src.execution.brokers.base import BrokerError
from src.execution.factory import create_broker
from src.execution.types import OrderRequest, OrderResult, OrderSide
from src.execution.utils import load_json_env


class TradeExecutor:
    """Unified execution interface used by agents."""

    def __init__(self, execution_broker: str | None = None) -> None:
        self.execution_broker = (
            execution_broker or os.getenv("EXECUTION_BROKER", "solana")
        ).strip().lower()
        self._solana_funcs = None
        self._broker = None

        self.symbol_map = load_json_env(os.getenv("BROKER_SYMBOL_MAP_JSON"))

        if self.execution_broker != "solana":
            self._broker = create_broker(self.execution_broker)

    def _resolve_symbol(self, symbol: str) -> str:
        return str(self.symbol_map.get(symbol, symbol))

    def _load_solana_funcs(self):
        if self._solana_funcs is None:
            from src import nice_funcs as n

            self._solana_funcs = n
        return self._solana_funcs

    def health_check(self) -> dict:
        if self.execution_broker == "solana":
            self._load_solana_funcs()
            return {"broker": "solana", "ok": True}
        return self._broker.health_check()

    def get_buying_power_usd(self) -> float:
        if self.execution_broker == "solana":
            return 0.0
        return float(self._broker.get_buying_power_usd())

    def list_positions(self):
        if self.execution_broker == "solana":
            return []
        return self._broker.list_positions()

    def get_position_value_usd(self, symbol: str) -> float:
        resolved_symbol = self._resolve_symbol(symbol)
        if self.execution_broker == "solana":
            n = self._load_solana_funcs()
            return float(n.get_token_balance_usd(resolved_symbol))

        position = self._broker.get_position(resolved_symbol)
        if not position:
            return 0.0
        if position.market_value is not None:
            return float(position.market_value)
        if position.market_price is not None:
            return float(position.quantity * position.market_price)
        return float(position.quantity * self._broker.get_last_price(resolved_symbol))

    def buy_notional(self, symbol: str, notional_usd: float, dry_run: bool = False) -> OrderResult:
        if notional_usd <= 0:
            raise BrokerError("notional_usd must be > 0")
        resolved_symbol = self._resolve_symbol(symbol)

        if self.execution_broker == "solana":
            if dry_run:
                return OrderResult(
                    broker="solana",
                    order_id="dry-solana-buy",
                    status="DRY_RUN",
                    raw={"symbol": resolved_symbol, "notional_usd": notional_usd},
                )
            n = self._load_solana_funcs()
            current_value = float(n.get_token_balance_usd(resolved_symbol))
            target_value = current_value + notional_usd
            n.ai_entry(resolved_symbol, target_value)
            return OrderResult(
                broker="solana",
                order_id="solana-buy",
                status="SUBMITTED",
                raw={"symbol": resolved_symbol, "target_value_usd": target_value},
            )

        return self._broker.place_order(
            OrderRequest(
                symbol=resolved_symbol,
                side=OrderSide.BUY,
                notional_usd=notional_usd,
            ),
            dry_run=dry_run,
        )

    def buy_to_target(
        self,
        symbol: str,
        target_value_usd: float,
        current_value_usd: float | None = None,
        dry_run: bool = False,
    ) -> OrderResult | None:
        if target_value_usd <= 0:
            raise BrokerError("target_value_usd must be > 0")

        current_value = (
            current_value_usd
            if current_value_usd is not None
            else self.get_position_value_usd(symbol)
        )
        amount_to_buy = target_value_usd - current_value
        if amount_to_buy <= 0:
            return None
        return self.buy_notional(symbol=symbol, notional_usd=amount_to_buy, dry_run=dry_run)

    def sell_all(self, symbol: str, dry_run: bool = False) -> OrderResult | None:
        resolved_symbol = self._resolve_symbol(symbol)

        if self.execution_broker == "solana":
            if dry_run:
                return OrderResult(
                    broker="solana",
                    order_id="dry-solana-sell",
                    status="DRY_RUN",
                    raw={"symbol": resolved_symbol},
                )
            n = self._load_solana_funcs()
            n.chunk_kill(resolved_symbol, max_usd_order_size, slippage)
            return OrderResult(
                broker="solana",
                order_id="solana-sell",
                status="SUBMITTED",
                raw={"symbol": resolved_symbol},
            )

        position = self._broker.get_position(resolved_symbol)
        if not position or position.quantity <= 0:
            return None

        return self._broker.place_order(
            OrderRequest(
                symbol=resolved_symbol,
                side=OrderSide.SELL,
                quantity=position.quantity,
            ),
            dry_run=dry_run,
        )

