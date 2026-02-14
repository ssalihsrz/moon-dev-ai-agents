"""Base broker interface for multi-broker execution."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from src.execution.types import OrderRequest, OrderResult, Position


class BrokerError(RuntimeError):
    """Raised when broker execution or connectivity fails."""


class BaseBroker(ABC):
    """Abstract broker interface used by the execution layer."""

    name: str = "base"
    supports_notional_orders: bool = False

    @abstractmethod
    def health_check(self) -> dict:
        """Return broker connectivity and auth status."""

    @abstractmethod
    def get_buying_power_usd(self) -> float:
        """Return available buying power in USD (or nearest equivalent)."""

    @abstractmethod
    def list_positions(self) -> list[Position]:
        """Return all open positions."""

    @abstractmethod
    def get_last_price(self, symbol: str) -> float:
        """Return last traded price for symbol."""

    @abstractmethod
    def place_order(self, order: OrderRequest, dry_run: bool = False) -> OrderResult:
        """Place an order."""

    def get_position(self, symbol: str) -> Optional[Position]:
        """Fetch a single position by symbol."""
        target = symbol.upper()
        for position in self.list_positions():
            if position.symbol.upper() == target:
                return position
        return None

