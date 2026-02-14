"""Unit tests for the broker execution layer."""

from __future__ import annotations

import os
import tempfile
import unittest

from src.execution.brokers.base import BrokerError
from src.execution.brokers.paper import PaperBroker
from src.execution.factory import create_broker
from src.execution.types import OrderRequest, OrderSide


class PaperBrokerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.state_path = os.path.join(self.tmpdir.name, "paper_state.json")
        self.broker = PaperBroker(
            state_path=self.state_path,
            initial_cash_usd=1000.0,
            price_overrides={"BTC-USD": 50000.0},
        )

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_buy_and_sell_cycle_updates_state(self) -> None:
        buy_result = self.broker.place_order(
            OrderRequest(
                symbol="BTC-USD",
                side=OrderSide.BUY,
                notional_usd=100.0,
            )
        )
        self.assertEqual("FILLED", buy_result.status)
        self.assertAlmostEqual(900.0, self.broker.get_buying_power_usd(), places=6)

        position = self.broker.get_position("BTC-USD")
        self.assertIsNotNone(position)
        self.assertGreater(position.quantity, 0)

        sell_result = self.broker.place_order(
            OrderRequest(
                symbol="BTC-USD",
                side=OrderSide.SELL,
                quantity=position.quantity,
            )
        )
        self.assertEqual("FILLED", sell_result.status)
        self.assertAlmostEqual(1000.0, self.broker.get_buying_power_usd(), places=6)
        self.assertIsNone(self.broker.get_position("BTC-USD"))

    def test_dry_run_does_not_change_balances(self) -> None:
        before = self.broker.get_buying_power_usd()
        result = self.broker.place_order(
            OrderRequest(
                symbol="BTC-USD",
                side=OrderSide.BUY,
                notional_usd=25.0,
            ),
            dry_run=True,
        )
        self.assertEqual("DRY_RUN", result.status)
        self.assertEqual(before, self.broker.get_buying_power_usd())


class BrokerFactoryTests(unittest.TestCase):
    def test_factory_creates_paper_broker(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            state_path = os.path.join(tmpdir, "factory_state.json")
            old_env = dict(os.environ)
            try:
                os.environ["EXECUTION_BROKER"] = "paper"
                os.environ["PAPER_BROKER_STATE_PATH"] = state_path
                os.environ["PAPER_BROKER_INITIAL_CASH_USD"] = "2500"
                os.environ["PAPER_PRICE_OVERRIDES"] = '{"BTC-USD": 60000}'
                broker = create_broker()
            finally:
                os.environ.clear()
                os.environ.update(old_env)

        self.assertIsInstance(broker, PaperBroker)
        self.assertAlmostEqual(2500.0, broker.get_buying_power_usd(), places=6)

    def test_factory_rejects_unknown_broker(self) -> None:
        with self.assertRaises(BrokerError):
            create_broker("unknown-broker")


if __name__ == "__main__":
    unittest.main()

