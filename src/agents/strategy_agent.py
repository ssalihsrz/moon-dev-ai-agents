"""
🌙 Moon Dev's Strategy Agent
Handles all strategy-based trading decisions
"""

import importlib
import inspect
import json
import os
import pkgutil
import time

import anthropic

from src.config import (
    AI_MAX_TOKENS,
    AI_MODEL,
    AI_TEMPERATURE,
    ENABLE_STRATEGIES,
    EXCLUDED_TOKENS,
    MAX_POSITION_PERCENTAGE,
    STRATEGY_MIN_CONFIDENCE,
    usd_size,
)
from src.execution.trade_executor import TradeExecutor
from src.strategies.base_strategy import BaseStrategy

# 🎯 Strategy Evaluation Prompt
STRATEGY_EVAL_PROMPT = """
You are Moon Dev's Strategy Validation Assistant 🌙

Analyze the following strategy signals and validate their recommendations:

Strategy Signals:
{strategy_signals}

Market Context:
{market_data}

Your task:
1. Evaluate each strategy signal's reasoning
2. Check if signals align with current market conditions
3. Look for confirmation/contradiction between different strategies
4. Consider risk factors

Respond in this format:
1. First line: EXECUTE or REJECT for each signal (e.g., "EXECUTE signal_1, REJECT signal_2")
2. Then explain your reasoning:
   - Signal analysis
   - Market alignment
   - Risk assessment
   - Confidence in each decision (0-100%)

Remember:
- Moon Dev prioritizes risk management! 🛡️
- Multiple confirming signals increase confidence
- Contradicting signals require deeper analysis
- Better to reject a signal than risk a bad trade
"""

class StrategyAgent:
    def __init__(self):
        """Initialize the Strategy Agent"""
        self.enabled_strategies = []
        self.executor = TradeExecutor()
        self._loaded_strategy_classes = set()

        anthropic_key = os.getenv("ANTHROPIC_KEY")
        self.client = anthropic.Anthropic(api_key=anthropic_key) if anthropic_key else None

        if ENABLE_STRATEGIES:
            self._load_enabled_strategies()
        else:
            print("🤖 Strategy Agent is disabled in config.py")

        print(f"🤖 Moon Dev's Strategy Agent initialized with {len(self.enabled_strategies)} strategies!")

    def _iter_strategy_modules(self):
        candidates = ["src.strategies.example_strategy"]
        package_name = "src.strategies.custom"
        try:
            package = importlib.import_module(package_name)
            for module in pkgutil.iter_modules(package.__path__):
                if module.ispkg or module.name.startswith("_"):
                    continue
                candidates.append(f"{package_name}.{module.name}")
        except Exception as exc:
            print(f"⚠️ Could not inspect {package_name}: {exc}")
        return candidates

    def _load_enabled_strategies(self):
        for module_name in self._iter_strategy_modules():
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:
                print(f"⚠️ Skipping strategy module {module_name}: {exc}")
                continue

            discovered = 0
            for _, strategy_cls in inspect.getmembers(module, inspect.isclass):
                if not issubclass(strategy_cls, BaseStrategy) or strategy_cls is BaseStrategy:
                    continue
                if strategy_cls.__module__ != module.__name__:
                    continue
                if strategy_cls.__name__ in self._loaded_strategy_classes:
                    continue
                try:
                    self.enabled_strategies.append(strategy_cls())
                    self._loaded_strategy_classes.add(strategy_cls.__name__)
                    discovered += 1
                except Exception as exc:
                    print(f"⚠️ Failed to initialize {strategy_cls.__name__}: {exc}")
            if discovered:
                print(f"✅ Loaded {discovered} strategy class(es) from {module_name}")

        if self.enabled_strategies:
            print(f"✅ Loaded {len(self.enabled_strategies)} strategies in total:")
            for strategy in self.enabled_strategies:
                print(f"  • {strategy.name}")
        else:
            print("⚠️ No strategies loaded. Add a strategy in src/strategies/custom.")

    def evaluate_signals(self, signals, market_data):
        """Have LLM evaluate strategy signals"""
        try:
            if not signals:
                return None

            # Fallback path when no Anthropic key is configured
            if not self.client:
                decisions = []
                for signal in signals:
                    strength = float(signal.get("signal", 0))
                    decision = "EXECUTE" if strength >= STRATEGY_MIN_CONFIDENCE else "REJECT"
                    decisions.append(decision)
                reasoning = "Fallback mode: executed signals above STRATEGY_MIN_CONFIDENCE."
                return {"decisions": decisions, "reasoning": reasoning}

            # Format signals for prompt
            signals_str = json.dumps(signals, indent=2)

            message = self.client.messages.create(
                model=AI_MODEL,
                max_tokens=AI_MAX_TOKENS,
                temperature=AI_TEMPERATURE,
                messages=[{
                    "role": "user",
                    "content": STRATEGY_EVAL_PROMPT.format(
                        strategy_signals=signals_str,
                        market_data=market_data
                    )
                }]
            )
            
            response = message.content
            if isinstance(response, list):
                response = response[0].text if hasattr(response[0], 'text') else str(response[0])

            # Parse response
            lines = response.split('\n')
            decisions = [item.strip() for item in lines[0].strip().split(',') if item.strip()]
            reasoning = '\n'.join(lines[1:])

            if len(decisions) < len(signals):
                decisions.extend(["REJECT"] * (len(signals) - len(decisions)))

            print("🤖 Strategy Evaluation:")
            print(f"Decisions: {decisions}")
            print(f"Reasoning: {reasoning}")

            return {
                'decisions': decisions,
                'reasoning': reasoning
            }

        except Exception as e:
            print(f"❌ Error evaluating signals: {e}")
            return None

    def get_signals(self, token):
        """Get and evaluate signals from all enabled strategies"""
        try:
            # 1. Collect signals from all strategies
            signals = []
            print(f"\n🔍 Analyzing {token} with {len(self.enabled_strategies)} strategies...")

            for strategy in self.enabled_strategies:
                signal = strategy.generate_signals()
                if signal and signal['token'] == token:
                    signals.append({
                        'token': signal['token'],
                        'strategy_name': strategy.name,
                        'signal': signal['signal'],
                        'direction': signal['direction'],
                        'metadata': signal.get('metadata', {})
                    })
            
            if not signals:
                print(f"ℹ️ No strategy signals for {token}")
                return []

            print(f"\n📊 Raw Strategy Signals for {token}:")
            for signal in signals:
                print(f"  • {signal['strategy_name']}: {signal['direction']} ({signal['signal']}) for {signal['token']}")

            # 2. Get market data for context
            market_data = {}
            if self.executor.execution_broker == "solana":
                try:
                    from src.data.ohlcv_collector import collect_token_data
                    market_data = collect_token_data(token)
                except Exception as e:
                    print(f"⚠️ Could not get market data: {e}")

            # 3. Have LLM evaluate the signals
            print("\n🤖 Getting LLM evaluation of signals...")
            evaluation = self.evaluate_signals(signals, market_data)

            if not evaluation:
                print("❌ Failed to get LLM evaluation")
                return []

            # 4. Filter signals based on LLM decisions
            approved_signals = []
            for signal, decision in zip(signals, evaluation['decisions']):
                if "EXECUTE" in decision.upper():
                    print(f"✅ LLM approved {signal['strategy_name']}'s {signal['direction']} signal")
                    approved_signals.append(signal)
                else:
                    print(f"❌ LLM rejected {signal['strategy_name']}'s {signal['direction']} signal")

            # 5. Print final approved signals
            if approved_signals:
                print(f"\n🎯 Final Approved Signals for {token}:")
                for signal in approved_signals:
                    print(f"  • {signal['strategy_name']}: {signal['direction']} ({signal['signal']})")

                # 6. Execute approved signals
                print("\n💫 Executing approved strategy signals...")
                self.execute_strategy_signals(approved_signals)
            else:
                print(f"\n⚠️ No signals approved by LLM for {token}")

            return approved_signals

        except Exception as e:
            print(f"❌ Error getting strategy signals: {e}")
            return []

    def combine_with_portfolio(self, signals, current_portfolio):
        """Combine strategy signals with current portfolio state"""
        try:
            final_allocations = current_portfolio.copy()

            for signal in signals:
                token = signal['token']
                strength = signal['signal']
                direction = signal['direction']

                if direction == 'BUY' and strength >= STRATEGY_MIN_CONFIDENCE:
                    print(f"🔵 Buy signal for {token} (strength: {strength})")
                    max_position = usd_size * (MAX_POSITION_PERCENTAGE / 100)
                    allocation = max_position * strength
                    final_allocations[token] = allocation
                elif direction == 'SELL' and strength >= STRATEGY_MIN_CONFIDENCE:
                    print(f"🔴 Sell signal for {token} (strength: {strength})")
                    final_allocations[token] = 0

            return final_allocations

        except Exception as e:
            print(f"❌ Error combining signals: {e}")
            return None

    def execute_strategy_signals(self, approved_signals):
        """Execute trades based on approved strategy signals"""
        try:
            if not approved_signals:
                print("⚠️ No approved signals to execute")
                return

            print("\n🚀 Moon Dev executing strategy signals...")
            print(f"📝 Received {len(approved_signals)} signals to execute")

            for signal in approved_signals:
                try:
                    print(f"\n🔍 Processing signal: {signal}")  # Debug output

                    token = signal.get('token')
                    if not token:
                        print("❌ Missing token in signal")
                        print(f"Signal data: {signal}")
                        continue

                    strength = signal.get('signal', 0)
                    direction = signal.get('direction', 'NOTHING')

                    # Skip USDC and other excluded tokens
                    if token in EXCLUDED_TOKENS:
                        print(f"💵 Skipping {token} (excluded token)")
                        continue

                    print(f"\n🎯 Processing signal for {token}...")

                    # Calculate position size based on signal strength
                    max_position = usd_size * (MAX_POSITION_PERCENTAGE / 100)
                    target_size = max_position * strength

                    # Get current position value
                    current_position = self.executor.get_position_value_usd(token)

                    print(f"📊 Signal strength: {strength}")
                    print(f"🎯 Target position: ${target_size:.2f} USD")
                    print(f"📈 Current position: ${current_position:.2f} USD")

                    if direction == 'BUY':
                        if current_position < target_size:
                            print(f"✨ Executing BUY for {token}")
                            self.executor.buy_to_target(
                                symbol=token,
                                target_value_usd=target_size,
                                current_value_usd=current_position,
                            )
                            print(f"✅ Entry complete for {token}")
                        else:
                            print("⏸️ Position already at or above target size")

                    elif direction == 'SELL':
                        if current_position > 0:
                            print(f"📉 Executing SELL for {token}")
                            self.executor.sell_all(token)
                            print(f"✅ Exit complete for {token}")
                        else:
                            print("⏸️ No position to sell")

                    time.sleep(2)  # Small delay between trades

                except Exception as e:
                    print(f"❌ Error processing signal: {str(e)}")
                    print(f"Signal data: {signal}")
                    continue

        except Exception as e:
            print(f"❌ Error executing strategy signals: {str(e)}")
            print("🔧 Moon Dev suggests checking the logs and trying again!") 