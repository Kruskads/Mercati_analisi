"""Test offline del motore di analisi (nessuna rete richiesta)."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from polymarket.analyzer import MarketAnalyzer, Thresholds  # noqa: E402
from polymarket.client import Market, Outcome  # noqa: E402


def make_market(price: float, volume: float = 1000.0, mid: str = "m1") -> Market:
    return Market(
        id=mid,
        question="Test market?",
        slug="test-market",
        outcomes=[Outcome("Yes", "t1", price), Outcome("No", "t2", 1 - price)],
        volume=volume,
        best_bid=price - 0.01,
        best_ask=price + 0.01,
        last_trade_price=price,
    )


def test_first_sample_has_no_change():
    a = MarketAnalyzer()
    res = a.update(make_market(0.50), now=1000.0)
    assert res.price == 0.50
    assert res.price_change_1 is None
    assert res.samples == 1


def test_price_change_detected():
    a = MarketAnalyzer()
    a.update(make_market(0.50), now=1000.0)
    res = a.update(make_market(0.55), now=1001.0)
    assert abs(res.price_change_1 - 0.05) < 1e-9
    assert abs(res.price_change_session - 0.05) < 1e-9


def test_price_spike_alert():
    a = MarketAnalyzer(thresholds=Thresholds(price_move_pct=0.02))
    a.update(make_market(0.50), now=1000.0)
    res = a.update(make_market(0.60), now=1001.0)
    kinds = {al.kind for al in res.alerts}
    assert "price_spike" in kinds


def test_spread_alert():
    a = MarketAnalyzer(thresholds=Thresholds(spread_wide=0.05))
    m = make_market(0.50)
    m.best_bid, m.best_ask = 0.40, 0.60  # spread 0.20
    res = a.update(m, now=1000.0)
    assert any(al.kind == "spread_wide" for al in res.alerts)


def test_volatility_computed():
    a = MarketAnalyzer()
    for i, p in enumerate([0.50, 0.55, 0.45, 0.60, 0.40]):
        res = a.update(make_market(p), now=1000.0 + i)
    assert res.volatility is not None and res.volatility > 0


def test_window_pruning():
    a = MarketAnalyzer(window_seconds=10)
    a.update(make_market(0.50), now=1000.0)
    res = a.update(make_market(0.51), now=1020.0)  # 20s dopo -> primo scartato
    assert res.samples == 1


def run_all():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    passed = 0
    for t in tests:
        t()
        print(f"  ✅ {t.__name__}")
        passed += 1
    print(f"\n{passed}/{len(tests)} test superati.")


if __name__ == "__main__":
    run_all()
