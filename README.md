# 🎯 Mercati Analisi — Analisi in tempo reale di Polymarket

Software che analizza i mercati di [Polymarket](https://polymarket.com) **ogni secondo**.
Scarica i dati dei mercati dalle API pubbliche (Gamma + CLOB), calcola metriche
in tempo reale (variazioni di prezzo, momentum, volatilità, spread, flussi di
volume) e genera alert quando un mercato si muove in modo significativo.

Due modi d'uso:

* **Dashboard web** (Streamlit) — interfaccia grafica live con tabelle, grafici e feed di alert.
* **Monitor da terminale** (CLI) — tabella aggiornata in tempo reale, log su CSV, alert colorati.

---

## 📦 Installazione

```bash
pip install -r requirements.txt
```

Requisiti: Python 3.10+ (`requests`, `streamlit`, `pandas`).

> ⚠️ **Rete**: l'app deve poter raggiungere `gamma-api.polymarket.com` e
> `clob.polymarket.com`. In alcuni ambienti sandbox queste API sono bloccate:
> esegui il software su una macchina con accesso a internet.

---

## 🖥️ Dashboard web (Streamlit)

```bash
streamlit run streamlit_app.py
```

Si apre nel browser (default `http://localhost:8501`). Dalla sidebar puoi:

- impostare l'**intervallo di refresh** (default **1 secondo**);
- scegliere quanti mercati seguire e/o filtrarli per testo;
- regolare le **soglie degli alert**;
- mettere in pausa/riprendere il monitoraggio.

Mostra: KPI riassuntivi, tabella dei mercati con probabilità e variazioni,
grafico storico del prezzo e un feed di alert live.

---

## ⌨️ Monitor da terminale (CLI)

```bash
# Segui i 15 mercati più scambiati, refresh ogni secondo
python monitor_cli.py

# Top 10 mercati, salva ogni tick su CSV, mostra solo righe con alert
python monitor_cli.py --top 10 --csv log.csv --alerts-only

# Cerca mercati su un tema (es. elezioni), poll ogni 2 secondi
python monitor_cli.py --search "election" --interval 2

# Watchlist esplicita per market id
python monitor_cli.py --ids 123456 789012
```

Opzioni principali:

| Opzione | Descrizione | Default |
|---|---|---|
| `--interval` | Secondi tra un poll e l'altro | `1` |
| `--top` | Numero di mercati top per volume | `15` |
| `--search` | Filtra i mercati per testo | — |
| `--ids` | Watchlist esplicita di market id | — |
| `--clob` | Usa il midpoint live del CLOB (più preciso, più lento) | off |
| `--csv` | Scrive ogni tick su file CSV | — |
| `--alerts-only` | Mostra solo i mercati con alert | off |
| `--th-move` / `--th-move60` / `--th-spread` / `--th-vol` | Soglie alert | vedi `--help` |

---

## 📊 Metriche calcolate

Per ogni mercato, ad ogni tick:

- **Prezzo / probabilità** dell'outcome principale (0–100%).
- **Δ 1 tick** — variazione rispetto al poll precedente.
- **Δ 60s** — variazione negli ultimi ~60 secondi.
- **Δ sessione** — variazione dall'avvio del monitoraggio.
- **Momentum** — velocità di variazione del prezzo (punti/secondo).
- **Volatilità** — deviazione standard dei prezzi nella finestra.
- **Spread** — differenza best ask − best bid (proxy della liquidità).
- **Variazione di volume** — flusso di scambi nella finestra.

### 🔔 Alert automatici

| Tipo | Condizione (default) |
|---|---|
| `price_spike` | variazione ≥ 2 punti in un tick |
| `trend_60s` | variazione ≥ 5 punti in 60s |
| `spread_wide` | spread ≥ 5% (bassa liquidità) |
| `high_volatility` | volatilità ≥ 3% |
| `volume_surge` | surge di volume oltre soglia |

Tutte le soglie sono configurabili (CLI o sidebar del dashboard).

---

## 🧱 Architettura

```
polymarket/
├── client.py     # Client API Polymarket (Gamma + CLOB), resiliente a errori/retry
├── analyzer.py   # Motore di analisi: finestra scorrevole, metriche, alert
└── monitor.py    # Loop di polling "ogni secondo" (sincrono o in background)
monitor_cli.py    # Interfaccia da terminale
streamlit_app.py  # Dashboard web
tests/            # Test offline del motore di analisi
```

Il pacchetto `polymarket` è riutilizzabile: il dashboard e la CLI sono solo due
"viste" sullo stesso motore.

```python
from polymarket import PolymarketMonitor, MonitorConfig

monitor = PolymarketMonitor(MonitorConfig(interval=1.0, top_n=10))
monitor.run(lambda results: print(results))
```

---

## 🧪 Test

```bash
python tests/test_analyzer.py
```

I test girano **offline** (nessuna chiamata di rete) e validano calcolo delle
metriche, generazione degli alert e gestione della finestra temporale.

---

## ⚠️ Avvertenze

- Le probabilità di Polymarket **non** sono consigli finanziari.
- Le API pubbliche hanno rate limit: con intervalli molto bassi e molti mercati
  potresti incontrare throttling. La cadenza di 1 secondo è un buon compromesso.
- Questo software è a scopo informativo/educativo.
