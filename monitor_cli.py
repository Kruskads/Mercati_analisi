#!/usr/bin/env python3
"""Monitor da riga di comando per i mercati Polymarket — analisi ogni secondo.

Esempi:
    # Segui i 15 mercati più scambiati, refresh ogni secondo
    python monitor_cli.py

    # Top 10, log su CSV, mostra solo righe con alert
    python monitor_cli.py --top 10 --csv log.csv --alerts-only

    # Cerca mercati su un tema (es. elezioni) ogni 2 secondi
    python monitor_cli.py --search "election" --interval 2

    # Watchlist esplicita per market id
    python monitor_cli.py --ids 0x123... 0x456...
"""

from __future__ import annotations

import argparse
import csv
import logging
import sys
import time
from datetime import datetime

from polymarket import MarketAnalyzer, MonitorConfig, PolymarketClient, PolymarketMonitor
from polymarket.analyzer import MarketAnalysis, Thresholds


def fmt_pct(value: float | None) -> str:
    if value is None:
        return "  --  "
    return f"{value * 100:+5.1f}"


def fmt_price(value: float | None) -> str:
    if value is None:
        return "  -- "
    return f"{value * 100:5.1f}%"


# Codici ANSI per colorare la console.
RESET, RED, GREEN, YELLOW, CYAN, BOLD = (
    "\033[0m", "\033[31m", "\033[32m", "\033[33m", "\033[36m", "\033[1m",
)


def color_change(value: float | None) -> str:
    s = fmt_pct(value)
    if value is None:
        return s
    if value > 0:
        return f"{GREEN}{s}{RESET}"
    if value < 0:
        return f"{RED}{s}{RESET}"
    return s


def print_table(results: list[MarketAnalysis], tick: int, alerts_only: bool, no_color: bool) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    if no_color:
        global RESET, RED, GREEN, YELLOW, CYAN, BOLD
        RESET = RED = GREEN = YELLOW = CYAN = BOLD = ""

    # Pulisce lo schermo e riposiziona il cursore in alto.
    sys.stdout.write("\033[2J\033[H")
    print(f"{BOLD}🎯 Polymarket — Analisi in tempo reale{RESET}   "
          f"tick #{tick}   {ts}   (Ctrl+C per uscire)")
    print("─" * 100)
    print(f"{'MERCATO':<48} {'PREZZO':>7} {'Δ1':>7} {'Δ60s':>7} "
          f"{'MOM':>7} {'VOL%':>6} {'SPRD':>6}")
    print("─" * 100)

    shown = 0
    all_alerts = []
    for a in results:
        if alerts_only and not a.alerts:
            continue
        shown += 1
        q = (a.question[:45] + "…") if len(a.question) > 46 else a.question
        mom = f"{a.momentum*100:+.2f}" if a.momentum is not None else "  -- "
        vol = f"{a.volatility*100:.1f}" if a.volatility is not None else " -- "
        spr = f"{a.spread*100:.1f}" if a.spread is not None else " -- "
        flag = " 🔔" if a.alerts else ""
        print(f"{q:<48} {fmt_price(a.price):>7} {color_change(a.price_change_1):>16} "
              f"{color_change(a.price_change_60s):>16} {mom:>7} {vol:>6} {spr:>6}{flag}")
        all_alerts.extend(a.alerts)

    print("─" * 100)
    if all_alerts:
        print(f"{BOLD}{YELLOW}🔔 ALERT ({len(all_alerts)}):{RESET}")
        for al in all_alerts[:12]:
            color = {"critical": RED, "warning": YELLOW, "info": CYAN}.get(al.severity, "")
            q = (al.question[:40] + "…") if len(al.question) > 41 else al.question
            print(f"   {color}[{al.severity:<8}]{RESET} {q}: {al.message}")
    else:
        print(f"   {CYAN}Nessun alert in questo tick.{RESET}")
    print(f"\nMercati monitorati: {shown}")


class CsvLogger:
    def __init__(self, path: str) -> None:
        self.file = open(path, "a", newline="", encoding="utf-8")
        self.writer = csv.writer(self.file)
        if self.file.tell() == 0:
            self.writer.writerow([
                "timestamp", "market_id", "question", "price",
                "change_1", "change_60s", "change_session",
                "momentum", "volatility", "spread", "volume", "alerts",
            ])

    def log(self, results: list[MarketAnalysis]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        for a in results:
            self.writer.writerow([
                now, a.market_id, a.question, a.price,
                a.price_change_1, a.price_change_60s, a.price_change_session,
                a.momentum, a.volatility, a.spread, a.volume,
                "|".join(al.kind for al in a.alerts),
            ])
        self.file.flush()

    def close(self) -> None:
        self.file.close()


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Monitor in tempo reale dei mercati Polymarket")
    p.add_argument("--interval", type=float, default=1.0, help="Secondi tra i poll (default 1)")
    p.add_argument("--top", type=int, default=15, help="Numero di mercati top per volume")
    p.add_argument("--search", type=str, default=None, help="Filtra i mercati per testo")
    p.add_argument("--ids", nargs="+", default=None, help="Watchlist esplicita di market id")
    p.add_argument("--clob", action="store_true", help="Usa il midpoint live del CLOB")
    p.add_argument("--csv", type=str, default=None, help="Scrivi i tick su file CSV")
    p.add_argument("--alerts-only", action="store_true", help="Mostra solo mercati con alert")
    p.add_argument("--no-color", action="store_true", help="Disabilita i colori ANSI")
    p.add_argument("--max-ticks", type=int, default=None, help="Ferma dopo N tick (test)")
    # Soglie alert
    p.add_argument("--th-move", type=float, default=0.02, help="Soglia variazione prezzo 1 tick")
    p.add_argument("--th-move60", type=float, default=0.05, help="Soglia variazione 60s")
    p.add_argument("--th-spread", type=float, default=0.05, help="Soglia spread ampio")
    p.add_argument("--th-vol", type=float, default=0.03, help="Soglia volatilità")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")

    thresholds = Thresholds(
        price_move_pct=args.th_move,
        price_move_60s_pct=args.th_move60,
        spread_wide=args.th_spread,
        volatility=args.th_vol,
    )
    config = MonitorConfig(
        interval=args.interval,
        top_n=args.top,
        use_clob_midpoint=args.clob,
        market_ids=args.ids,
        search=args.search,
    )
    monitor = PolymarketMonitor(
        config=config,
        client=PolymarketClient(),
        analyzer=MarketAnalyzer(thresholds=thresholds),
    )

    csv_logger = CsvLogger(args.csv) if args.csv else None

    def on_tick(results: list[MarketAnalysis]) -> None:
        print_table(results, monitor.tick_count, args.alerts_only, args.no_color)
        if csv_logger:
            csv_logger.log(results)

    print("Avvio del monitor Polymarket… recupero dei mercati in corso.")
    try:
        monitor.run(on_tick, max_ticks=args.max_ticks)
    except KeyboardInterrupt:
        print("\nInterrotto dall'utente. Alla prossima! 👋")
    finally:
        monitor.stop()
        if csv_logger:
            csv_logger.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
