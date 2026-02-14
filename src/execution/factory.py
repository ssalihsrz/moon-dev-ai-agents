"""Broker factory for execution routing."""

from __future__ import annotations

import os

from src.execution.brokers import (
    BaseBroker,
    BrokerError,
    CoinbaseBroker,
    PaperBroker,
    QuestradeBroker,
    WealthsimpleBroker,
)


def create_broker(broker_name: str | None = None) -> BaseBroker:
    """Create a broker adapter from config."""
    configured = broker_name or os.getenv("EXECUTION_BROKER", "solana")
    normalized = configured.strip().lower()

    if normalized == "paper":
        return PaperBroker.from_env()
    if normalized == "coinbase":
        return CoinbaseBroker()
    if normalized == "questrade":
        return QuestradeBroker()
    if normalized in {"wealthsimple", "wsimple"}:
        return WealthsimpleBroker()

    raise BrokerError(
        f"Unsupported broker '{configured}'. "
        "Use one of: solana, paper, coinbase, questrade, wealthsimple."
    )

