"""Client per le API pubbliche di Polymarket.

Usa due endpoint pubblici (nessuna autenticazione richiesta per la lettura):

* Gamma API  (https://gamma-api.polymarket.com)  -> metadati dei mercati,
  prezzi/probabilità di outcome, volume, liquidità, best bid/ask.
* CLOB  API  (https://clob.polymarket.com)        -> order book, midpoint e
  prezzo eseguibile per ogni token (outcome).

Tutte le chiamate sono robuste: timeout, retry con backoff e gestione degli
errori in modo che il loop di monitoraggio "ogni secondo" non si interrompa
mai per un singolo errore di rete.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

import requests

log = logging.getLogger("polymarket.client")

GAMMA_BASE = "https://gamma-api.polymarket.com"
CLOB_BASE = "https://clob.polymarket.com"


def _to_float(value: Any, default: float | None = None) -> float | None:
    """Converte in modo sicuro stringhe/None in float."""
    if value is None:
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_json_field(value: Any) -> Any:
    """Alcuni campi Gamma arrivano come stringa JSON (es. outcomes)."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return value
    return value


@dataclass
class Outcome:
    """Un singolo esito di un mercato (es. "Yes" / "No")."""

    name: str
    token_id: str
    price: float | None = None  # probabilità implicita 0..1


@dataclass
class Market:
    """Rappresentazione normalizzata di un mercato Polymarket."""

    id: str
    question: str
    slug: str
    outcomes: list[Outcome] = field(default_factory=list)
    volume: float | None = None
    volume_24h: float | None = None
    liquidity: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    last_trade_price: float | None = None
    end_date: str | None = None
    active: bool = True
    closed: bool = False

    @property
    def spread(self) -> float | None:
        if self.best_bid is None or self.best_ask is None:
            return None
        return self.best_ask - self.best_bid

    @property
    def primary_price(self) -> float | None:
        """Prezzo/probabilità del primo outcome (tipicamente "Yes")."""
        if self.outcomes and self.outcomes[0].price is not None:
            return self.outcomes[0].price
        return self.last_trade_price


class PolymarketClient:
    """Wrapper minimale e resiliente sulle API REST di Polymarket."""

    def __init__(
        self,
        gamma_base: str = GAMMA_BASE,
        clob_base: str = CLOB_BASE,
        timeout: float = 10.0,
        max_retries: int = 3,
        backoff: float = 0.5,
    ) -> None:
        self.gamma_base = gamma_base.rstrip("/")
        self.clob_base = clob_base.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "mercati-analisi/1.0"})

    # ------------------------------------------------------------------ #
    # HTTP helper con retry/backoff
    # ------------------------------------------------------------------ #
    def _request(self, method: str, url: str, **kwargs: Any) -> Any:
        kwargs.setdefault("timeout", self.timeout)
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = self.session.request(method, url, **kwargs)
                resp.raise_for_status()
                return resp.json()
            except (requests.RequestException, ValueError) as exc:
                last_exc = exc
                wait = self.backoff * (2 ** attempt)
                log.debug("Richiesta fallita (%s) tentativo %d: %s",
                          url, attempt + 1, exc)
                time.sleep(wait)
        log.warning("Richiesta definitivamente fallita %s: %s", url, last_exc)
        raise RuntimeError(f"Richiesta a {url} fallita: {last_exc}")

    def _get(self, base: str, path: str, **params: Any) -> Any:
        url = f"{base}{path}"
        return self._request("GET", url, params=params or None)

    # ------------------------------------------------------------------ #
    # Gamma API
    # ------------------------------------------------------------------ #
    def _normalize_market(self, raw: dict[str, Any]) -> Market:
        names = _parse_json_field(raw.get("outcomes")) or []
        prices = _parse_json_field(raw.get("outcomePrices")) or []
        token_ids = _parse_json_field(raw.get("clobTokenIds")) or []

        outcomes: list[Outcome] = []
        for i, name in enumerate(names):
            token = token_ids[i] if i < len(token_ids) else ""
            price = _to_float(prices[i]) if i < len(prices) else None
            outcomes.append(Outcome(name=str(name), token_id=str(token), price=price))

        return Market(
            id=str(raw.get("id", "")),
            question=raw.get("question", "") or raw.get("title", ""),
            slug=raw.get("slug", ""),
            outcomes=outcomes,
            volume=_to_float(raw.get("volume")),
            volume_24h=_to_float(raw.get("volume24hr") or raw.get("volume24Hr")),
            liquidity=_to_float(raw.get("liquidity")),
            best_bid=_to_float(raw.get("bestBid")),
            best_ask=_to_float(raw.get("bestAsk")),
            last_trade_price=_to_float(raw.get("lastTradePrice")),
            end_date=raw.get("endDate"),
            active=bool(raw.get("active", True)),
            closed=bool(raw.get("closed", False)),
        )

    def get_markets(
        self,
        limit: int = 20,
        active: bool = True,
        closed: bool = False,
        order: str = "volume24hr",
        ascending: bool = False,
    ) -> list[Market]:
        """Restituisce una lista di mercati ordinati (default: volume 24h)."""
        params: dict[str, Any] = {
            "limit": limit,
            "active": str(active).lower(),
            "closed": str(closed).lower(),
            "order": order,
            "ascending": str(ascending).lower(),
        }
        data = self._get(self.gamma_base, "/markets", **params)
        if isinstance(data, dict):  # alcune versioni avvolgono in {"data": [...]}
            data = data.get("data", [])
        return [self._normalize_market(m) for m in data]

    def get_market(self, market_id: str) -> Market:
        data = self._get(self.gamma_base, f"/markets/{market_id}")
        if isinstance(data, list):
            data = data[0]
        return self._normalize_market(data)

    def search_markets(self, query: str, limit: int = 20) -> list[Market]:
        """Cerca mercati per testo (filtro client-side sulla domanda)."""
        markets = self.get_markets(limit=max(limit * 5, 100))
        q = query.lower()
        matched = [m for m in markets if q in m.question.lower() or q in m.slug.lower()]
        return matched[:limit]

    # ------------------------------------------------------------------ #
    # CLOB API  (order book / midpoint / prezzo eseguibile)
    # ------------------------------------------------------------------ #
    def get_midpoint(self, token_id: str) -> float | None:
        try:
            data = self._get(self.clob_base, "/midpoint", token_id=token_id)
            return _to_float(data.get("mid"))
        except RuntimeError:
            return None

    def get_price(self, token_id: str, side: str = "buy") -> float | None:
        """Miglior prezzo eseguibile per un lato (buy/sell)."""
        try:
            data = self._get(self.clob_base, "/price", token_id=token_id, side=side)
            return _to_float(data.get("price"))
        except RuntimeError:
            return None

    def get_book(self, token_id: str) -> dict[str, Any] | None:
        """Order book completo (bids/asks) per un token."""
        try:
            return self._get(self.clob_base, "/book", token_id=token_id)
        except RuntimeError:
            return None

    def get_spread(self, token_id: str) -> float | None:
        try:
            data = self._get(self.clob_base, "/spread", token_id=token_id)
            return _to_float(data.get("spread"))
        except RuntimeError:
            return None

    def enrich_with_clob(self, market: Market) -> Market:
        """Aggiorna i prezzi degli outcome col midpoint live del CLOB."""
        for outcome in market.outcomes:
            if not outcome.token_id:
                continue
            mid = self.get_midpoint(outcome.token_id)
            if mid is not None:
                outcome.price = mid
        return market
