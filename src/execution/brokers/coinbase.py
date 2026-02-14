"""Coinbase Advanced Trade broker adapter."""

from __future__ import annotations

import os
import uuid
from typing import Any

from coinbase.rest import RESTClient

from src.execution.brokers.base import BaseBroker, BrokerError
from src.execution.types import OrderRequest, OrderResult, OrderSide, OrderType, Position
from src.execution.utils import as_float, deep_get, maybe_to_dict


class CoinbaseBroker(BaseBroker):
    """Broker adapter for Coinbase Advanced Trade."""

    name = "coinbase"
    supports_notional_orders = True

    def __init__(
        self,
        api_key: str | None = None,
        api_secret: str | None = None,
        base_url: str | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("COINBASE_API_KEY")
        self.api_secret = api_secret or os.getenv("COINBASE_API_SECRET")
        self.base_url = base_url or os.getenv("COINBASE_BASE_URL", "api.coinbase.com")

        if not self.api_key or not self.api_secret:
            raise BrokerError(
                "Missing COINBASE_API_KEY or COINBASE_API_SECRET for Coinbase execution"
            )

        self.client = RESTClient(
            api_key=self.api_key,
            api_secret=self.api_secret,
            base_url=self.base_url,
        )

    def _price_for_symbol(self, symbol: str) -> float:
        product = self.client.get_public_product(symbol.upper())
        payload = maybe_to_dict(product)
        price = as_float(payload.get("price"))
        if price <= 0:
            raise BrokerError(f"Coinbase returned invalid price for {symbol}")
        return price

    def _extract_order_id(self, payload: dict[str, Any]) -> str:
        candidates = (
            ("order_id",),
            ("success_response", "order_id"),
            ("success", "order_id"),
            ("success_response", "success", "order_id"),
        )
        for path in candidates:
            value = deep_get(payload, path)
            if value:
                return str(value)
        return f"coinbase-{uuid.uuid4().hex[:12]}"

    def _accounts(self) -> list[dict[str, Any]]:
        response = self.client.get_accounts(limit=250)
        payload = maybe_to_dict(response)
        accounts = payload.get("accounts", [])
        if not isinstance(accounts, list):
            return []
        return accounts

    def health_check(self) -> dict:
        accounts = self._accounts()
        return {"broker": self.name, "ok": True, "accounts": len(accounts)}

    def get_buying_power_usd(self) -> float:
        buying_power = 0.0
        for account in self._accounts():
            currency = str(account.get("currency", "")).upper()
            if currency not in {"USD", "USDC"}:
                continue
            available = as_float(deep_get(account, ("available_balance", "value")))
            buying_power += available
        return buying_power

    def list_positions(self) -> list[Position]:
        positions: list[Position] = []
        for account in self._accounts():
            currency = str(account.get("currency", "")).upper()
            if currency in {"USD", "USDC"}:
                continue
            quantity = as_float(deep_get(account, ("available_balance", "value")))
            if quantity <= 0:
                continue
            symbol = f"{currency}-USD"
            try:
                price = self._price_for_symbol(symbol)
            except Exception:
                price = 0.0
            positions.append(
                Position(
                    symbol=symbol,
                    quantity=quantity,
                    market_price=price if price > 0 else None,
                    market_value=quantity * price if price > 0 else None,
                    raw=account,
                )
            )
        return positions

    def get_last_price(self, symbol: str) -> float:
        return self._price_for_symbol(symbol)

    def place_order(self, order: OrderRequest, dry_run: bool = False) -> OrderResult:
        order.validate()
        symbol = order.symbol.upper()
        client_order_id = str(uuid.uuid4())

        if order.order_type == OrderType.LIMIT:
            raise BrokerError("Limit orders are not wired in Coinbase adapter yet")

        quantity = order.quantity
        notional_usd = order.notional_usd

        if order.side == OrderSide.SELL and quantity is None:
            if notional_usd is None:
                position = self.get_position(symbol)
                if not position:
                    raise BrokerError(f"No open Coinbase position for {symbol}")
                quantity = position.quantity
            else:
                price = self.get_last_price(symbol)
                quantity = notional_usd / price

        if dry_run:
            if quantity is None and notional_usd is None:
                raise BrokerError("Dry run still needs quantity or notional_usd")
            return OrderResult(
                broker=self.name,
                order_id=f"dry-{client_order_id}",
                status="DRY_RUN",
                filled_quantity=quantity,
                filled_price=self.get_last_price(symbol),
                raw={"symbol": symbol, "side": order.side.value, "dry_run": True},
            )

        if order.side == OrderSide.BUY:
            response = self.client.market_order_buy(
                client_order_id=client_order_id,
                product_id=symbol,
                quote_size=(f"{notional_usd:.2f}" if notional_usd is not None else None),
                base_size=(f"{quantity:.8f}" if quantity is not None else None),
            )
        else:
            if quantity is None:
                raise BrokerError("Coinbase sell orders require quantity")
            response = self.client.market_order_sell(
                client_order_id=client_order_id,
                product_id=symbol,
                base_size=f"{quantity:.8f}",
            )

        payload = maybe_to_dict(response)
        return OrderResult(
            broker=self.name,
            order_id=self._extract_order_id(payload),
            status=str(payload.get("success", "SUBMITTED")).upper(),
            filled_quantity=quantity,
            raw=payload,
        )

