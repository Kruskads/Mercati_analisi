"""Pacchetto per l'analisi in tempo reale dei mercati Polymarket."""

from .analyzer import Alert, MarketAnalysis, MarketAnalyzer, Thresholds
from .client import Market, Outcome, PolymarketClient
from .monitor import MonitorConfig, PolymarketMonitor

__all__ = [
    "Alert",
    "Market",
    "MarketAnalysis",
    "MarketAnalyzer",
    "MonitorConfig",
    "Outcome",
    "PolymarketClient",
    "PolymarketMonitor",
    "Thresholds",
]

__version__ = "1.0.0"
