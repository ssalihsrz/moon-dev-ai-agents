"""Questrade REST broker adapter."""

from __future__ import annotations

import os
import time
import uuid
from typing import Any

import requests

from src.execution.brokers.base import BaseBroker, BrokerError
from src.execution.types import OrderRequest, OrderResult, OrderSide, OrderType, Position
from src.execution.utils import as_float


class QuestradeBroker(BaseBroker):
    """Broker adapter for Questrade's REST API."""

    name = "questrade"
    supports_notional_orders = False

    def __init__(
        self,
        refresh_token: str | None = None,
        account_id: str | None = None,
        auth_url: str | None = None,
    ) -> None:
        self.refresh_token = refresh_token or os.getenv("QUESTRADE_REFRESH_TOKEN")
        self.account_id = account_id or os.getenv("QUESTRADE_ACCOUNT_ID")
        self.auth_url = auth_url or "https://login.questrade.com/oauth2/token"

        if not self.refresh_token:
            raise BrokerError("Missing QUESTRADE_REFRESH_TOKEN for Questrade execution")

        self._access_token: str | None = None
        self._api_server: str | None = None
        self._expires_at = 0.0
        self._symbol_cache: dict[str, int] = {}

    def _ensure_token(self) -> None:
        if self._access_token and time.time() < (self._expires_at - 60):
            return

        response = requests.get(
            self.auth_url,
            params={
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
            },
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()

        self._access_token = payload["access_token"]
        self._api_server = payload["api_server"].rstrip("/")
        self._expires_at = time.time() + as_float(payload.get("expires_in"), 0.0)
        self.refresh_token = payload.get("refresh_token", self.refresh_token)

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._ensure_token()
        if not self._api_server or not self._access_token:
            raise BrokerError("Questrade auth did not provide api_server/access_token")

        url = f"{self._api_server}/v1{path}"
        response = requests.request(
            method=method,
            url=url,
            headers={"Authorization": f"Bearer {self._access_token}"},
            params=params,
            json=json_payload,
            timeout=20,
        )

        if response.status_code >= 400:
            raise BrokerError(f"Questrade API error {response.status_code}: {response.text}")
        return response.json()

    def _account_id(self) -> str:
        if self.account_id:
            return str(self.account_id)
        payload = self._request("GET", "/accounts")
        accounts = payload.get("accounts", [])
        if not accounts:
            raise BrokerError("No Questrade accounts available")
        first = accounts[0]
        self.account_id = str(first.get("number") or first.get("id"))
        return self.account_id

    def _symbol_id(self, symbol: str) -> int:
        normalized = symbol.upper()
        if normalized in self._symbol_cache:
            return self._symbol_cache[normalized]

        payload = self._request("GET", "/symbols/search", params={"prefix": normalized})
        candidates = payload.get("symbols", [])
        exact = next(
            (item for item in candidates if str(item.get("symbol", "")).upper() == normalized),
            None,
        )
        if exact is None and candidates:
            exact = candidates[0]
        if not exact:
            raise BrokerError(f"Questrade symbol not found: {symbol}")

        symbol_id = int(exact["symbolId"])
        self._symbol_cache[normalized] = symbol_id
        return symbol_id

    def get_last_price(self, symbol: str) -> float:
        symbol_id = self._symbol_id(symbol)
        payload = self._request("GET", f"/markets/quotes/{symbol_id}")
        quotes = payload.get("quotes", [])
        if not quotes:
            raise BrokerError(f"No quote data for {symbol}")
        quote = quotes[0]
        for key in ("lastTradePriceTrHrs", "lastTradePrice", "askPrice", "bidPrice"):
            price = as_float(quote.get(key))
            if price > 0:
                return price
        raise BrokerError(f"Questrade returned no tradable price for {symbol}")

    def health_check(self) -> dict:
        account_id = self._account_id()
        return {"broker": self.name, "ok": True, "account_id": account_id}

    def get_buying_power_usd(self) -> float:
        account_id = self._account_id()
        payload = self._request("GET", f"/accounts/{account_id}/balances")

        combined = payload.get("combinedBalances", [])
        if not combined:
            return 0.0

        usd_balance = next(
            (entry for entry in combined if str(entry.get("currency", "")).upper() == "USD"),
            None,
        )
        if usd_balance:
            return as_float(usd_balance.get("buyingPower"))
        return as_float(combined[0].get("buyingPower"))

    def list_positions(self) -> list[Position]:
        account_id = self._account_id()
        payload = self._request("GET", f"/accounts/{account_id}/positions")
        raw_positions = payload.get("positions", [])

        positions: list[Position] = []
        for entry in raw_positions:
            quantity = as_float(entry.get("openQuantity"))
            if quantity == 0:
                continue
            symbol = str(entry.get("symbol", "")).upper()
            if not symbol:
                symbol_id = entry.get("symbolId")
                if symbol_id:
                    symbol_payload = self._request("GET", f"/symbols/{symbol_id}")
                    symbols = symbol_payload.get("symbols", [])
                    if symbols:
                        symbol = str(symbols[0].get("symbol", "")).upper()
            if not symbol:
                continue

            market_value = as_float(entry.get("currentMarketValue"))
            positions.append(
                Position(
                    symbol=symbol,
                    quantity=quantity,
                    market_value=market_value if market_value > 0 else None,
                    raw=entry,
                )
            )
        return positions

    def place_order(self, order: OrderRequest, dry_run: bool = False) -> OrderResult:
        order.validate()
        symbol = order.symbol.upper()

        if order.order_type not in {OrderType.MARKET, OrderType.LIMIT}:
            raise BrokerError(f"Unsupported Questrade order type: {order.order_type}")
        if order.notional_usd is not None and order.quantity is None:
            raise BrokerError(
                "Questrade API requires explicit share quantity; set quantity on the order."
            )

        quantity = order.quantity
        if quantity is None:
            raise BrokerError("Questrade orders require quantity")
        quantity_int = int(quantity)
        if quantity_int <= 0:
            raise BrokerError("Questrade quantity must be >= 1 share")

        symbol_id = self._symbol_id(symbol)
        account_id = self._account_id()

        payload: dict[str, Any] = {
            "symbolId": symbol_id,
            "quantity": quantity_int,
            "icebergQty": 0,
            "side": "Buy" if order.side == OrderSide.BUY else "Sell",
            "type": "Market" if order.order_type == OrderType.MARKET else "Limit",
            "timeInForce": order.time_in_force.title(),
        }
        if order.order_type == OrderType.LIMIT:
            payload["limitPrice"] = order.limit_price

        if dry_run:
            return OrderResult(
                broker=self.name,
                order_id=f"dry-{uuid.uuid4().hex[:12]}",
                status="DRY_RUN",
                filled_quantity=float(quantity_int),
                raw={"payload": payload, "account_id": account_id},
            )

        response = self._request(
            "POST",
            f"/accounts/{account_id}/orders",
            json_payload=payload,
        )

        return OrderResult(
            broker=self.name,
            order_id=str(response.get("orderId", uuid.uuid4().hex[:12])),
            status=str(response.get("state", "SUBMITTED")).upper(),
            filled_quantity=float(quantity_int),
            raw=response,
        )

