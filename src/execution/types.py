"""Execution-layer data models shared across brokers."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional


class OrderSide(str, Enum):
    """Supported order sides."""

    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    """Supported order types."""

    MARKET = "MARKET"
    LIMIT = "LIMIT"


@dataclass(slots=True)
class OrderRequest:
    """Normalized order request for all broker adapters."""

    symbol: str
    side: OrderSide
    quantity: Optional[float] = None
    notional_usd: Optional[float] = None
    order_type: OrderType = OrderType.MARKET
    limit_price: Optional[float] = None
    time_in_force: str = "DAY"
    metadata: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        """Validate request before sending to a broker."""
        if not self.symbol:
            raise ValueError("symbol is required")
        if self.quantity is None and self.notional_usd is None:
            raise ValueError("quantity or notional_usd is required")
        if self.quantity is not None and self.quantity <= 0:
            raise ValueError("quantity must be > 0")
        if self.notional_usd is not None and self.notional_usd <= 0:
            raise ValueError("notional_usd must be > 0")
        if self.order_type == OrderType.LIMIT and not self.limit_price:
            raise ValueError("limit_price is required for limit orders")


@dataclass(slots=True)
class Position:
    """Normalized account position."""

    symbol: str
    quantity: float
    market_price: Optional[float] = None
    market_value: Optional[float] = None
    raw: Optional[dict[str, Any]] = None


@dataclass(slots=True)
class OrderResult:
    """Normalized order result."""

    broker: str
    order_id: str
    status: str
    filled_quantity: Optional[float] = None
    filled_price: Optional[float] = None
    raw: Optional[dict[str, Any]] = None

