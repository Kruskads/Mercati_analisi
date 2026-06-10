"""Loop di monitoraggio "ogni secondo".

Coordina client + analyzer: ad ogni intervallo (default 1s) scarica lo stato
dei mercati nella watchlist, aggiorna l'analisi e invoca una callback con i
risultati. È pensato per essere usato sia dalla CLI sia dal dashboard.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable

from .analyzer import MarketAnalysis, MarketAnalyzer, Thresholds
from .client import Market, PolymarketClient

log = logging.getLogger("polymarket.monitor")

# Una callback riceve la lista di analisi prodotte ad ogni tick.
TickCallback = Callable[[list[MarketAnalysis]], None]


@dataclass
class MonitorConfig:
    interval: float = 1.0          # secondi tra un poll e l'altro
    top_n: int = 15                # quanti mercati seguire (per volume)
    use_clob_midpoint: bool = False  # arricchisci col midpoint live del CLOB
    market_ids: list[str] | None = None  # watchlist esplicita (override top_n)
    search: str | None = None      # filtro testuale sui mercati


class PolymarketMonitor:
    """Esegue il polling periodico e l'analisi dei mercati Polymarket."""

    def __init__(
        self,
        config: MonitorConfig | None = None,
        client: PolymarketClient | None = None,
        analyzer: MarketAnalyzer | None = None,
    ) -> None:
        self.config = config or MonitorConfig()
        self.client = client or PolymarketClient()
        self.analyzer = analyzer or MarketAnalyzer()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.tick_count = 0
        self.last_results: list[MarketAnalysis] = []

    # ------------------------------------------------------------------ #
    def _fetch_markets(self) -> list[Market]:
        cfg = self.config
        if cfg.market_ids:
            markets: list[Market] = []
            for mid in cfg.market_ids:
                try:
                    markets.append(self.client.get_market(mid))
                except RuntimeError:
                    continue
        elif cfg.search:
            markets = self.client.search_markets(cfg.search, limit=cfg.top_n)
        else:
            markets = self.client.get_markets(limit=cfg.top_n)

        if cfg.use_clob_midpoint:
            for m in markets:
                self.client.enrich_with_clob(m)
        return markets

    def poll_once(self) -> list[MarketAnalysis]:
        """Esegue un singolo ciclo di poll + analisi."""
        now = time.time()
        results: list[MarketAnalysis] = []
        try:
            markets = self._fetch_markets()
        except RuntimeError as exc:
            log.warning("Poll fallito: %s", exc)
            return self.last_results
        for market in markets:
            results.append(self.analyzer.update(market, now=now))
        self.tick_count += 1
        self.last_results = results
        return results

    # ------------------------------------------------------------------ #
    def run(self, on_tick: TickCallback, max_ticks: int | None = None) -> None:
        """Loop bloccante: chiama `on_tick` ad ogni intervallo."""
        interval = self.config.interval
        self._stop.clear()
        while not self._stop.is_set():
            start = time.monotonic()
            results = self.poll_once()
            try:
                on_tick(results)
            except Exception:  # la callback non deve mai fermare il loop
                log.exception("Errore nella callback on_tick")

            if max_ticks is not None and self.tick_count >= max_ticks:
                break

            # Mantieni la cadenza esatta sottraendo il tempo di elaborazione.
            elapsed = time.monotonic() - start
            sleep_for = max(0.0, interval - elapsed)
            self._stop.wait(sleep_for)

    def start_background(self, on_tick: TickCallback) -> None:
        """Avvia il loop in un thread separato (utile per UI/servizi)."""
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self.run, args=(on_tick,), daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2.0)
