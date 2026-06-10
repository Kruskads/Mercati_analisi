"""Motore di analisi in tempo reale per i mercati Polymarket.

Mantiene una finestra scorrevole (rolling window) di campioni per ogni
mercato e calcola, ad ogni tick (ogni secondo), metriche utili al trading /
monitoraggio:

* prezzo/probabilità corrente e variazione (1 tick, 1 min, dall'inizio)
* momentum   -> velocità di variazione del prezzo
* volatilità -> deviazione standard dei prezzi nella finestra
* spread bid/ask
* variazione di volume (proxy dei flussi di scambio)
* segnali/alert quando una metrica supera una soglia configurabile
"""

from __future__ import annotations

import statistics
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Deque

from .client import Market


@dataclass
class Sample:
    """Uno snapshot di un mercato in un certo istante."""

    ts: float
    price: float | None
    volume: float | None
    spread: float | None
    best_bid: float | None
    best_ask: float | None


@dataclass
class Alert:
    """Un segnale generato dall'analisi."""

    ts: float
    market_id: str
    question: str
    kind: str          # es. "price_spike", "spread_wide", "volume_surge"
    message: str
    severity: str      # "info" | "warning" | "critical"
    value: float


@dataclass
class MarketAnalysis:
    """Risultato dell'analisi per un singolo mercato a un dato tick."""

    market_id: str
    question: str
    price: float | None
    price_change_1: float | None        # variazione rispetto al tick precedente
    price_change_60s: float | None      # variazione negli ultimi ~60s
    price_change_session: float | None  # variazione dall'inizio del monitoraggio
    momentum: float | None              # variazione prezzo / secondo
    volatility: float | None            # std dei prezzi nella finestra
    spread: float | None
    volume: float | None
    volume_change: float | None         # variazione di volume nella finestra
    samples: int
    alerts: list[Alert] = field(default_factory=list)


@dataclass
class Thresholds:
    """Soglie configurabili per la generazione degli alert."""

    price_move_pct: float = 0.02     # 2 punti di probabilità in un tick
    price_move_60s_pct: float = 0.05  # 5 punti in 60s
    spread_wide: float = 0.05        # spread > 5%
    volume_surge: float = 0.0        # variazione assoluta di volume per alert
    volatility: float = 0.03         # volatilità elevata


class MarketAnalyzer:
    """Tiene lo storico e calcola le metriche per molti mercati."""

    def __init__(
        self,
        window_seconds: int = 300,
        max_samples: int = 2000,
        thresholds: Thresholds | None = None,
    ) -> None:
        self.window_seconds = window_seconds
        self.max_samples = max_samples
        self.thresholds = thresholds or Thresholds()
        self._history: dict[str, Deque[Sample]] = defaultdict(
            lambda: deque(maxlen=max_samples)
        )
        self._first_price: dict[str, float] = {}
        self._questions: dict[str, str] = {}

    # ------------------------------------------------------------------ #
    def _prune(self, market_id: str, now: float) -> None:
        hist = self._history[market_id]
        cutoff = now - self.window_seconds
        while hist and hist[0].ts < cutoff:
            hist.popleft()

    def _sample_near(self, market_id: str, target_age: float, now: float) -> Sample | None:
        """Restituisce il campione più vicino a `target_age` secondi fa."""
        hist = self._history[market_id]
        if not hist:
            return None
        target_ts = now - target_age
        best = None
        best_diff = float("inf")
        for s in hist:
            diff = abs(s.ts - target_ts)
            if diff < best_diff:
                best_diff = diff
                best = s
        return best

    # ------------------------------------------------------------------ #
    def update(self, market: Market, now: float | None = None) -> MarketAnalysis:
        """Aggiunge un nuovo campione e calcola le metriche correnti."""
        now = now if now is not None else time.time()
        mid = market.id
        self._questions[mid] = market.question

        price = market.primary_price
        sample = Sample(
            ts=now,
            price=price,
            volume=market.volume,
            spread=market.spread,
            best_bid=market.best_bid,
            best_ask=market.best_ask,
        )
        self._history[mid].append(sample)
        self._prune(mid, now)

        if price is not None and mid not in self._first_price:
            self._first_price[mid] = price

        hist = self._history[mid]
        prices = [s.price for s in hist if s.price is not None]

        # Variazioni di prezzo
        change_1 = None
        if len(hist) >= 2 and hist[-2].price is not None and price is not None:
            change_1 = price - hist[-2].price

        change_60s = None
        prev_60 = self._sample_near(mid, 60.0, now)
        if prev_60 and prev_60.price is not None and price is not None:
            change_60s = price - prev_60.price

        change_session = None
        if price is not None and mid in self._first_price:
            change_session = price - self._first_price[mid]

        # Momentum (variazione prezzo per secondo nella finestra recente)
        momentum = None
        if len(hist) >= 2:
            ref = self._sample_near(mid, 10.0, now) or hist[0]
            dt = now - ref.ts
            if dt > 0 and ref.price is not None and price is not None:
                momentum = (price - ref.price) / dt

        # Volatilità
        volatility = statistics.pstdev(prices) if len(prices) >= 2 else None

        # Variazione di volume nella finestra
        volume_change = None
        volumes = [s.volume for s in hist if s.volume is not None]
        if len(volumes) >= 2:
            volume_change = volumes[-1] - volumes[0]

        analysis = MarketAnalysis(
            market_id=mid,
            question=market.question,
            price=price,
            price_change_1=change_1,
            price_change_60s=change_60s,
            price_change_session=change_session,
            momentum=momentum,
            volatility=volatility,
            spread=market.spread,
            volume=market.volume,
            volume_change=volume_change,
            samples=len(hist),
        )
        analysis.alerts = self._build_alerts(analysis, now)
        return analysis

    # ------------------------------------------------------------------ #
    def _build_alerts(self, a: MarketAnalysis, now: float) -> list[Alert]:
        t = self.thresholds
        alerts: list[Alert] = []

        def add(kind: str, msg: str, severity: str, value: float) -> None:
            alerts.append(Alert(now, a.market_id, a.question, kind, msg, severity, value))

        if a.price_change_1 is not None and abs(a.price_change_1) >= t.price_move_pct:
            direction = "📈" if a.price_change_1 > 0 else "📉"
            add("price_spike",
                f"{direction} Variazione brusca {a.price_change_1*100:+.1f} pt in 1 tick",
                "warning", a.price_change_1)

        if a.price_change_60s is not None and abs(a.price_change_60s) >= t.price_move_60s_pct:
            direction = "📈" if a.price_change_60s > 0 else "📉"
            add("trend_60s",
                f"{direction} Movimento {a.price_change_60s*100:+.1f} pt in 60s",
                "critical", a.price_change_60s)

        if a.spread is not None and a.spread >= t.spread_wide:
            add("spread_wide",
                f"⚠️ Spread ampio {a.spread*100:.1f}% (bassa liquidità)",
                "info", a.spread)

        if a.volatility is not None and a.volatility >= t.volatility:
            add("high_volatility",
                f"🌪️ Alta volatilità {a.volatility*100:.1f}%",
                "warning", a.volatility)

        if (t.volume_surge > 0 and a.volume_change is not None
                and a.volume_change >= t.volume_surge):
            add("volume_surge",
                f"💧 Surge di volume +{a.volume_change:,.0f}",
                "info", a.volume_change)

        return alerts

    def history(self, market_id: str) -> list[Sample]:
        return list(self._history.get(market_id, []))
