"""Paper broker for local dry-runs and workflow validation."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import requests

from src.execution.brokers.base import BaseBroker, BrokerError
from src.execution.types import OrderRequest, OrderResult, OrderSide, Position
from src.execution.utils import as_float, load_json_env


class PaperBroker(BaseBroker):
    """Simple local-state paper trading broker."""

    name = "paper"
    supports_notional_orders = True

    def __init__(
        self,
        state_path: str | None = None,
        initial_cash_usd: float | None = None,
        price_overrides: dict[str, float] | None = None,
    ) -> None:
        configured_state_path = state_path or "src/data/paper_broker_state.json"
        self.state_path = Path(configured_state_path)
        self.state_path.parent.mkdir(parents=True, exist_ok=True)

        self.initial_cash_usd = (
            float(initial_cash_usd)
            if initial_cash_usd is not None
            else 100000.0
        )
        self.price_overrides = {
            key.upper(): float(value)
            for key, value in (price_overrides or {}).items()
        }
        self._state = self._load_state()

    @classmethod
    def from_env(cls) -> "PaperBroker":
        import os

        overrides = load_json_env(os.getenv("PAPER_PRICE_OVERRIDES"))
        state_path = os.getenv("PAPER_BROKER_STATE_PATH") or "src/data/paper_broker_state.json"
        initial_cash = as_float(
            os.getenv("PAPER_BROKER_INITIAL_CASH_USD"),
            default=100000.0,
        )
        return cls(
            state_path=state_path,
            initial_cash_usd=initial_cash,
            price_overrides=overrides,
        )

    def _load_state(self) -> dict:
        if self.state_path.exists():
            try:
                with self.state_path.open("r", encoding="utf-8") as handle:
                    loaded = json.load(handle)
                if "cash_usd" in loaded and "positions" in loaded:
                    return loaded
            except (OSError, json.JSONDecodeError):
                pass
        state = {"cash_usd": self.initial_cash_usd, "positions": {}}
        self._persist(state)
        return state

    def _persist(self, state: dict | None = None) -> None:
        payload = state if state is not None else self._state
        with self.state_path.open("w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, sort_keys=True)

    def _symbol_price(self, symbol: str) -> float:
        normalized = symbol.upper()
        override = self.price_overrides.get(normalized)
        if override is not None:
            return float(override)

        if normalized.endswith("-USD"):
            url = f"https://api.exchange.coinbase.com/products/{normalized}/ticker"
            response = requests.get(url, timeout=15)
            response.raise_for_status()
            payload = response.json()
            price = as_float(payload.get("price"))
            if price > 0:
                return price

        raise BrokerError(
            f"Could not resolve price for {symbol}. "
            "Set PAPER_PRICE_OVERRIDES in .env for non-USD pairs."
        )

    def health_check(self) -> dict:
        return {
            "broker": self.name,
            "ok": True,
            "state_path": str(self.state_path),
            "cash_usd": self._state["cash_usd"],
        }

    def get_buying_power_usd(self) -> float:
        return as_float(self._state.get("cash_usd"))

    def list_positions(self) -> list[Position]:
        positions: list[Position] = []
        for symbol, payload in self._state.get("positions", {}).items():
            quantity = as_float(payload.get("quantity"))
            if quantity <= 0:
                continue
            market_price = self._symbol_price(symbol)
            positions.append(
                Position(
                    symbol=symbol,
                    quantity=quantity,
                    market_price=market_price,
                    market_value=quantity * market_price,
                    raw=payload,
                )
            )
        return positions

    def get_last_price(self, symbol: str) -> float:
        return self._symbol_price(symbol)

    def place_order(self, order: OrderRequest, dry_run: bool = False) -> OrderResult:
        order.validate()
        symbol = order.symbol.upper()
        price = self._symbol_price(symbol)

        quantity = order.quantity
        if quantity is None:
            quantity = order.notional_usd / price if order.notional_usd else None
        if quantity is None or quantity <= 0:
            raise BrokerError("Unable to infer quantity for paper order")

        quantity = float(quantity)
        notional = quantity * price

        order_id = f"paper-{uuid.uuid4().hex[:12]}"
        positions = self._state["positions"]
        existing = positions.get(symbol, {"quantity": 0.0, "avg_price": 0.0})
        existing_qty = as_float(existing.get("quantity"))
        existing_avg = as_float(existing.get("avg_price"))
        cash = as_float(self._state["cash_usd"])

        if order.side == OrderSide.BUY:
            if notional > cash + 1e-9:
                raise BrokerError(
                    f"Insufficient paper cash for BUY {symbol}: need {notional:.2f}, have {cash:.2f}"
                )
            if not dry_run:
                new_qty = existing_qty + quantity
                if new_qty <= 0:
                    avg_price = 0.0
                else:
                    avg_price = ((existing_qty * existing_avg) + (quantity * price)) / new_qty
                positions[symbol] = {"quantity": new_qty, "avg_price": avg_price}
                self._state["cash_usd"] = cash - notional
                self._persist()
        else:
            if quantity > existing_qty + 1e-9:
                raise BrokerError(
                    f"Insufficient paper position for SELL {symbol}: need {quantity:.8f}, "
                    f"have {existing_qty:.8f}"
                )
            if not dry_run:
                remaining_qty = existing_qty - quantity
                if remaining_qty <= 1e-9:
                    positions.pop(symbol, None)
                else:
                    positions[symbol]["quantity"] = remaining_qty
                self._state["cash_usd"] = cash + notional
                self._persist()

        return OrderResult(
            broker=self.name,
            order_id=order_id,
            status="DRY_RUN" if dry_run else "FILLED",
            filled_quantity=quantity,
            filled_price=price,
            raw={
                "symbol": symbol,
                "side": order.side.value,
                "notional": notional,
                "dry_run": dry_run,
            },
        )

