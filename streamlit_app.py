"""Dashboard Streamlit — Analisi in tempo reale dei mercati Polymarket.

Aggiorna i dati ogni secondo (configurabile) usando il motore di analisi del
pacchetto `polymarket`. Mostra prezzi/probabilità, variazioni, momentum,
volatilità, spread e un feed di alert live.

Avvio:
    streamlit run streamlit_app.py
"""

from __future__ import annotations

import time
from datetime import datetime

import pandas as pd
import streamlit as st

from polymarket import MarketAnalyzer, PolymarketClient, Thresholds
from polymarket.analyzer import MarketAnalysis

st.set_page_config(
    page_title="Polymarket — Analisi in tempo reale",
    page_icon="🎯",
    layout="wide",
)


# --------------------------------------------------------------------------- #
# Stato persistente fra i re-run di Streamlit
# --------------------------------------------------------------------------- #
@st.cache_resource
def get_client() -> PolymarketClient:
    return PolymarketClient()


def get_analyzer() -> MarketAnalyzer:
    if "analyzer" not in st.session_state:
        st.session_state.analyzer = MarketAnalyzer(thresholds=Thresholds())
    return st.session_state.analyzer


if "alert_feed" not in st.session_state:
    st.session_state.alert_feed = []
if "tick" not in st.session_state:
    st.session_state.tick = 0
if "price_series" not in st.session_state:
    st.session_state.price_series = {}  # market_id -> list[(ts, price)]


# --------------------------------------------------------------------------- #
# Sidebar / configurazione
# --------------------------------------------------------------------------- #
st.sidebar.title("⚙️ Configurazione")
refresh_s = st.sidebar.slider("Intervallo di refresh (secondi)", 1, 30, 1)
top_n = st.sidebar.slider("Numero di mercati", 3, 50, 12)
search = st.sidebar.text_input("Filtra per testo (opzionale)", "")
use_clob = st.sidebar.checkbox("Midpoint live dal CLOB (più lento)", value=False)
running = st.sidebar.toggle("▶️ Monitoraggio attivo", value=True)

st.sidebar.markdown("### Soglie alert")
th_move = st.sidebar.number_input("Variazione 1 tick", 0.0, 1.0, 0.02, 0.01)
th_move60 = st.sidebar.number_input("Variazione 60s", 0.0, 1.0, 0.05, 0.01)
th_spread = st.sidebar.number_input("Spread ampio", 0.0, 1.0, 0.05, 0.01)
th_vol = st.sidebar.number_input("Volatilità", 0.0, 1.0, 0.03, 0.01)

analyzer = get_analyzer()
analyzer.thresholds = Thresholds(
    price_move_pct=th_move,
    price_move_60s_pct=th_move60,
    spread_wide=th_spread,
    volatility=th_vol,
)


# --------------------------------------------------------------------------- #
# Recupero + analisi di un tick
# --------------------------------------------------------------------------- #
def run_tick() -> list[MarketAnalysis]:
    client = get_client()
    try:
        if search.strip():
            markets = client.search_markets(search.strip(), limit=top_n)
        else:
            markets = client.get_markets(limit=top_n)
    except RuntimeError as exc:
        st.error(f"Errore nel recupero dei mercati: {exc}")
        return []

    now = time.time()
    results: list[MarketAnalysis] = []
    for m in markets:
        if use_clob:
            client.enrich_with_clob(m)
        a = analyzer.update(m, now=now)
        results.append(a)
        # Serie storica leggera per i grafici.
        series = st.session_state.price_series.setdefault(m.id, [])
        if a.price is not None:
            series.append((now, a.price))
            del series[:-300]  # tieni gli ultimi 300 punti
        for al in a.alerts:
            st.session_state.alert_feed.insert(0, al)
    del st.session_state.alert_feed[200:]  # limita il feed
    st.session_state.tick += 1
    return results


# Quando il monitoraggio è attivo eseguiamo un nuovo tick; in pausa mostriamo
# l'ultimo risultato calcolato (conservato nello stato di sessione).
if running:
    results = run_tick()
    st.session_state.last_results = results
else:
    results = st.session_state.get("last_results", [])


# --------------------------------------------------------------------------- #
# Intestazione + KPI
# --------------------------------------------------------------------------- #
st.title("🎯 Polymarket — Analisi in tempo reale")
status = "🟢 ATTIVO" if running else "⏸️ IN PAUSA"
st.caption(
    f"{status} · tick #{st.session_state.tick} · "
    f"aggiornato {datetime.now().strftime('%H:%M:%S')} · "
    f"refresh ogni {refresh_s}s"
)

if results:
    movers = [r for r in results if r.price_change_60s is not None]
    top_mover = max(movers, key=lambda r: abs(r.price_change_60s), default=None)
    n_alerts = sum(len(r.alerts) for r in results)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Mercati monitorati", len(results))
    c2.metric("Alert in questo tick", n_alerts)
    if top_mover:
        c3.metric(
            "Top mover (60s)",
            f"{top_mover.price_change_60s*100:+.1f} pt",
            help=top_mover.question,
        )
    avg_vol = [r.volatility for r in results if r.volatility is not None]
    c4.metric("Volatilità media", f"{(sum(avg_vol)/len(avg_vol)*100):.2f}%" if avg_vol else "—")


# --------------------------------------------------------------------------- #
# Tabella principale
# --------------------------------------------------------------------------- #
def build_dataframe(results: list[MarketAnalysis]) -> pd.DataFrame:
    rows = []
    for r in results:
        rows.append({
            "Mercato": r.question,
            "Prezzo": r.price,
            "Δ 1 tick": r.price_change_1,
            "Δ 60s": r.price_change_60s,
            "Δ sessione": r.price_change_session,
            "Momentum/s": r.momentum,
            "Volatilità": r.volatility,
            "Spread": r.spread,
            "Volume": r.volume,
            "🔔": len(r.alerts),
        })
    return pd.DataFrame(rows)


if results:
    df = build_dataframe(results)
    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True,
        column_config={
            "Prezzo": st.column_config.ProgressColumn(
                "Probabilità", min_value=0.0, max_value=1.0, format="%.0f%%"),
            "Δ 1 tick": st.column_config.NumberColumn(format="%.3f"),
            "Δ 60s": st.column_config.NumberColumn(format="%.3f"),
            "Δ sessione": st.column_config.NumberColumn(format="%.3f"),
            "Momentum/s": st.column_config.NumberColumn(format="%.4f"),
            "Volatilità": st.column_config.NumberColumn(format="%.3f"),
            "Spread": st.column_config.NumberColumn(format="%.3f"),
            "Volume": st.column_config.NumberColumn(format="$%.0f"),
        },
    )

    # Dettaglio con grafico storico del prezzo.
    st.subheader("📈 Andamento prezzo")
    options = {r.question: r.market_id for r in results}
    chosen = st.selectbox("Seleziona un mercato", list(options.keys()))
    mid = options[chosen]
    series = st.session_state.price_series.get(mid, [])
    if len(series) >= 2:
        chart_df = pd.DataFrame(series, columns=["ts", "Probabilità"])
        chart_df["Tempo"] = pd.to_datetime(chart_df["ts"], unit="s")
        st.line_chart(chart_df.set_index("Tempo")["Probabilità"])
    else:
        st.info("Raccolta dati in corso… il grafico apparirà dopo qualche tick.")
elif running:
    st.info("Recupero dei mercati in corso…")
else:
    st.warning("Monitoraggio in pausa. Riattivalo dalla sidebar.")


# --------------------------------------------------------------------------- #
# Feed alert
# --------------------------------------------------------------------------- #
st.subheader("🔔 Feed alert")
feed = st.session_state.alert_feed
if not feed:
    st.caption("Nessun alert finora.")
else:
    for al in feed[:30]:
        ts = datetime.fromtimestamp(al.ts).strftime("%H:%M:%S")
        icon = {"critical": "🔴", "warning": "🟡", "info": "🔵"}.get(al.severity, "⚪")
        q = (al.question[:60] + "…") if len(al.question) > 61 else al.question
        st.write(f"{icon} `{ts}` **{q}** — {al.message}")


# --------------------------------------------------------------------------- #
# Auto-refresh: ricarica la pagina dopo `refresh_s` secondi
# --------------------------------------------------------------------------- #
if running:
    time.sleep(refresh_s)
    st.rerun()
