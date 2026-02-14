"""
🌙 Moon Dev's AI Trading System
Main entry point for running trading agents
"""

import os
import sys
import importlib
from termcolor import cprint
from dotenv import load_dotenv
import time
from datetime import datetime, timedelta
from config import EXCLUDED_TOKENS, MONITORED_TOKENS, SLEEP_BETWEEN_RUNS_MINUTES

# Add project root to Python path
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)

# Load environment variables
load_dotenv()

# Agent Configuration
ACTIVE_AGENTS = {
    'risk': False,      # Risk management agent
    'trading': False,   # LLM trading agent
    'strategy': False,  # Strategy-based trading agent
    'copybot': False,   # CopyBot agent
    'sentiment': False, # Run sentiment_agent.py directly instead
    # whale_agent is run from whale_agent.py
    # Add more agents here as we build them:
    # 'portfolio': False,  # Future portfolio optimization agent
}

AGENT_CLASS_MAP = {
    "risk": ("src.agents.risk_agent", "RiskAgent"),
    "trading": ("src.agents.trading_agent", "TradingAgent"),
    "strategy": ("src.agents.strategy_agent", "StrategyAgent"),
    "copybot": ("src.agents.copybot_agent", "CopyBotAgent"),
    "sentiment": ("src.agents.sentiment_agent", "SentimentAgent"),
}


def _build_agent(agent_name: str):
    """Import and initialize agent lazily to avoid hard startup dependencies."""
    module_name, class_name = AGENT_CLASS_MAP[agent_name]
    module = importlib.import_module(module_name)
    agent_class = getattr(module, class_name)
    return agent_class()

def run_agents():
    """Run all active agents in sequence"""
    try:
        active_instances = {}
        for name, is_active in ACTIVE_AGENTS.items():
            if not is_active:
                active_instances[name] = None
                continue
            try:
                active_instances[name] = _build_agent(name)
            except Exception as exc:
                cprint(f"❌ Failed to initialize {name} agent: {exc}", "red")
                active_instances[name] = None

        while True:
            try:
                # Run Risk Management
                risk_agent = active_instances.get("risk")
                if risk_agent:
                    cprint("\n🛡️ Running Risk Management...", "cyan")
                    risk_agent.run()

                # Run Trading Analysis
                trading_agent = active_instances.get("trading")
                if trading_agent:
                    cprint("\n🤖 Running Trading Analysis...", "cyan")
                    trading_agent.run()

                # Run Strategy Analysis
                strategy_agent = active_instances.get("strategy")
                if strategy_agent:
                    cprint("\n📊 Running Strategy Analysis...", "cyan")
                    for token in MONITORED_TOKENS:
                        if token not in EXCLUDED_TOKENS:  # Skip USDC and other excluded tokens
                            cprint(f"\n🔍 Analyzing {token}...", "cyan")
                            strategy_agent.get_signals(token)

                # Run CopyBot Analysis
                copybot_agent = active_instances.get("copybot")
                if copybot_agent:
                    cprint("\n🤖 Running CopyBot Portfolio Analysis...", "cyan")
                    copybot_agent.run_analysis_cycle()

                # Run Sentiment Analysis
                sentiment_agent = active_instances.get("sentiment")
                if sentiment_agent:
                    cprint("\n🎭 Running Sentiment Analysis...", "cyan")
                    sentiment_agent.run()

                # Sleep until next cycle
                next_run = datetime.now() + timedelta(minutes=SLEEP_BETWEEN_RUNS_MINUTES)
                cprint(f"\n😴 Sleeping until {next_run.strftime('%H:%M:%S')}", "cyan")
                time.sleep(60 * SLEEP_BETWEEN_RUNS_MINUTES)

            except Exception as e:
                cprint(f"\n❌ Error running agents: {str(e)}", "red")
                cprint("🔄 Continuing to next cycle...", "yellow")
                time.sleep(60)  # Sleep for 1 minute on error before retrying

    except KeyboardInterrupt:
        cprint("\n👋 Gracefully shutting down...", "yellow")
    except Exception as e:
        cprint(f"\n❌ Fatal error in main loop: {str(e)}", "red")
        raise

if __name__ == "__main__":
    cprint("\n🌙 Moon Dev AI Agent Trading System Starting...", "white", "on_blue")
    cprint("\n📊 Active Agents:", "white", "on_blue")
    for agent, active in ACTIVE_AGENTS.items():
        status = "✅ ON" if active else "❌ OFF"
        cprint(f"  • {agent.title()}: {status}", "white", "on_blue")
    print("\n")

    run_agents()