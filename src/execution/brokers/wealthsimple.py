"""Wealthsimple broker adapter built on wsimple."""

from __future__ import annotations

import os
import uuid
from typing import Any

import wsimple

from src.execution.brokers.base import BaseBroker, BrokerError
from src.execution.types import OrderRequest, OrderResult, OrderSide, OrderType, Position
from src.execution.utils import as_float, maybe_to_dict


class WealthsimpleBroker(BaseBroker):
    """Broker adapter for Wealthsimple via wsimple."""

    name = "wealthsimple"
    supports_notional_orders = False

    def __init__(self) -> None:
        self.account_id = os.getenv("WEALTHSIMPLE_ACCOUNT_ID")
        self.client = self._build_client()

    def _build_client(self) -> wsimple.Wsimple:
        access_token = os.getenv("WEALTHSIMPLE_ACCESS_TOKEN")
        refresh_token = os.getenv("WEALTHSIMPLE_REFRESH_TOKEN")
        if access_token and refresh_token:
            return wsimple.Wsimple.oauth_login(
                [
                    {"Authorization": access_token},
                    {"refresh_token": refresh_token},
                ],
                verbose=False,
            )

        email = os.getenv("WEALTHSIMPLE_EMAIL")
        password = os.getenv("WEALTHSIMPLE_PASSWORD")
        otp_code = os.getenv("WEALTHSIMPLE_OTP_CODE")

        if not email or not password:
            raise BrokerError(
                "Missing Wealthsimple auth. Provide WEALTHSIMPLE_ACCESS_TOKEN + "
                "WEALTHSIMPLE_REFRESH_TOKEN, or WEALTHSIMPLE_EMAIL + WEALTHSIMPLE_PASSWORD."
            )

        def otp_callback() -> int:
            if not otp_code:
                raise BrokerError(
                    "Wealthsimple OTP required. Set WEALTHSIMPLE_OTP_CODE in .env."
                )
            return int(otp_code)

        return wsimple.Wsimple(
            email=email,
            password=password,
            verbose_mode=False,
            otp_callback=otp_callback,
        )

    def _accounts_map(self) -> dict[str, Any]:
        accounts = self.client.accounts()
        payload = maybe_to_dict(accounts)
        return payload

    def _account_id(self) -> str:
        if self.account_id:
            return self.account_id
        accounts = self._accounts_map()
        for key in ("personal", "tfsa", "rrsp", "crypto"):
            value = accounts.get(key)
            if value:
                self.account_id = str(value)
                return self.account_id
        if accounts:
            first_key = next(iter(accounts))
            self.account_id = str(accounts[first_key])
            return self.account_id
        raise BrokerError("No Wealthsimple account id available")

    def _resolve_security(self, symbol: str) -> dict[str, Any]:
        security = self.client.find_securities(symbol.upper(), fuzzy=False)
        payload = maybe_to_dict(security)
        if not payload:
            raise BrokerError(f"Wealthsimple security not found for ticker {symbol}")
        return payload

    def _security_id(self, symbol: str) -> str:
        payload = self._resolve_security(symbol)
        for key in ("id", "security_id"):
            if payload.get(key):
                return str(payload[key])
        stock = payload.get("stock")
        if isinstance(stock, dict):
            for key in ("id", "security_id"):
                if stock.get(key):
                    return str(stock[key])
        raise BrokerError(f"Unable to resolve Wealthsimple security id for {symbol}")

    def get_last_price(self, symbol: str) -> float:
        payload = self._resolve_security(symbol)
        candidates = (
            ("stock", "quote", "amount"),
            ("stock", "quote", "price"),
            ("stock", "last_trade", "price"),
            ("quote", "amount"),
            ("quote", "price"),
            ("last_trade", "price"),
            ("price",),
        )
        for path in candidates:
            cursor: Any = payload
            for key in path:
                if not isinstance(cursor, dict):
                    cursor = None
                    break
                cursor = cursor.get(key)
            price = as_float(cursor)
            if price > 0:
                return price
        raise BrokerError(
            f"Unable to determine current Wealthsimple price for {symbol}; "
            "pass explicit quantity in orders."
        )

    def health_check(self) -> dict:
        account_id = self._account_id()
        return {"broker": self.name, "ok": True, "account_id": account_id}

    def get_buying_power_usd(self) -> float:
        account_id = self._account_id()
        account_payload = self.client.get_account(account_id=account_id)
        account = maybe_to_dict(account_payload)
        candidates = (
            account.get("buying_power"),
            account.get("available_to_trade"),
            account.get("available_to_withdraw"),
        )
        for value in candidates:
            if isinstance(value, dict):
                amount = as_float(value.get("amount"))
                if amount > 0:
                    return amount
        return 0.0

    def list_positions(self) -> list[Position]:
        account_id = self._account_id()
        payload = self.client.get_positions(account_id=account_id)
        parsed = maybe_to_dict(payload)
        results = parsed.get("results", [])
        positions: list[Position] = []

        for entry in results:
            symbol = (
                str(entry.get("symbol", "")).upper()
                or str(entry.get("stock", {}).get("symbol", "")).upper()
            )
            quantity = as_float(entry.get("quantity"))
            if not symbol or quantity <= 0:
                continue
            market_value = as_float(entry.get("market_value", {}).get("amount"))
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
        if order.order_type != OrderType.MARKET:
            raise BrokerError("Only market orders are implemented for Wealthsimple adapter")

        symbol = order.symbol.upper()
        quantity = order.quantity
        if quantity is None:
            if order.notional_usd is None:
                raise BrokerError("Wealthsimple orders require quantity or notional_usd")
            quantity = order.notional_usd / self.get_last_price(symbol)

        quantity_float = float(quantity)
        if quantity_float <= 0:
            raise BrokerError("Wealthsimple quantity must be > 0")

        account_id = self._account_id()
        security_id = self._security_id(symbol)

        if dry_run:
            return OrderResult(
                broker=self.name,
                order_id=f"dry-{uuid.uuid4().hex[:12]}",
                status="DRY_RUN",
                filled_quantity=quantity_float,
                raw={
                    "symbol": symbol,
                    "security_id": security_id,
                    "account_id": account_id,
                    "dry_run": True,
                },
            )

        if order.side == OrderSide.BUY:
            response = self.client.market_buy_order(
                security_id=security_id,
                quantity=quantity_float,
                account_id=account_id,
            )
        else:
            response = self.client.market_sell_order(
                security_id=security_id,
                quantity=quantity_float,
                account_id=account_id,
            )

        payload = maybe_to_dict(response)
        order_id = str(
            payload.get("id")
            or payload.get("order_id")
            or payload.get("orderId")
            or uuid.uuid4().hex[:12]
        )
        status = str(payload.get("status") or payload.get("state") or "SUBMITTED").upper()

        return OrderResult(
            broker=self.name,
            order_id=order_id,
            status=status,
            filled_quantity=quantity_float,
            raw=payload,
        )

