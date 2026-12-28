#!/usr/bin/env python3
"""Headless CLI runner for ETF IBKR Trader.

Examples:
  python cli.py --scan
  python cli.py --sync
  python cli.py --dry-run
  python cli.py --category Commodities
  python cli.py --lifecycle
  python cli.py --report
"""

from __future__ import annotations

import argparse
import sys
from typing import Any, Dict, List

from etf_trader.catalog import CATEGORY_ORDER
from etf_trader.config import AppConfig
from etf_trader.ibkr import IBKRBroker
from etf_trader.market_data import fetch_bars, fetch_many_bars
from etf_trader.portfolio import evaluate_lifecycle, reconcile_positions
from etf_trader.regime import evaluate_regime
from etf_trader.signals import scan_universe
from etf_trader.sizing import SizedOrder
from etf_trader.storage import compute_attribution, compute_metrics, list_trades
from etf_trader.workflow import run_daily_workflow


def _confirm_prompt(orders: List[SizedOrder], account: Dict[str, Any]) -> bool:
    print(f"\nPRE-TRADE CONFIRMATION — {account.get('mode', 'Broker')} ({account.get('id', 'N/A')})")
    for i, o in enumerate(orders, 1):
        print(
            f"  {i}. BUY {o.qty} {o.symbol} ({o.category}, {o.leverage_label}) "
            f"LMT ${o.entry_price:.2f} | STP ${o.stop_price:.2f} | T1 ${o.target_1:.2f} | Risk ${o.dollar_risk:,.2f}"
        )
    try:
        answer = input("Transmit these bracket orders? [y/N]: ").strip().lower()
    except EOFError:
        return False
    return answer in {"y", "yes"}


def main() -> None:
    if sys.platform == "win32":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="ETF IBKR Trader — All-Category ETF Swing Engine")
    parser.add_argument("--scan", action="store_true", help="Scan ETF categories and print top setups")
    parser.add_argument("--sync", action="store_true", help="Connect to IBKR and reconcile open trades")
    parser.add_argument("--lifecycle", action="store_true", help="Evaluate open trades for T1 / stop / 10-EMA exits")
    parser.add_argument("--report", action="store_true", help="Show SQLite journal metrics and attribution")
    parser.add_argument("--dry-run", action="store_true", help="Simulate daily workflow without sending orders")
    parser.add_argument("--category", type=str, default="", help="Optional ETF category substring filter")
    parser.add_argument("--min-score", type=float, default=55.0, help="Minimum setup conviction score (0-100)")
    parser.add_argument("--yes", action="store_true", help="Auto-confirm paper/simulation orders")
    parser.add_argument("--confirm-live", action="store_true", help="Explicitly unlock auto-confirm for live accounts")
    args = parser.parse_args()

    cfg = AppConfig.load().for_cli()
    broker = IBKRBroker(cfg)
    categories = None
    if args.category.strip():
        needle = args.category.strip().lower()
        categories = [c for c in CATEGORY_ORDER if needle in c.lower()] or None

    try:
        if args.sync:
            res = broker.test_connection()
            print(f"Status: {res.get('message')}")
            if res.get("connected"):
                print(f"NetLiq: ${float(res.get('equity', 0)):,.2f} | Buying Power: ${float(res.get('buying_power', 0)):,.2f}")
                msgs = reconcile_positions(broker, db_path=cfg.db_path)
                for m in msgs:
                    print(f"  - {m}")
                if not msgs:
                    print("  - Journal already in sync with IBKR.")
            return

        if args.report:
            trades = list_trades(db_path=cfg.db_path)
            metrics = compute_metrics(trades)
            open_pos = [t for t in trades if t["status"] == "open"]
            print(f"\nTrades: {len(trades)} total ({len(open_pos)} open, {metrics['total_closed']} closed)")
            print(
                f"Realized P&L: ${metrics['total_pnl']:+,.2f} | Win Rate: {metrics['win_rate']:.1f}% | "
                f"PF: {metrics['profit_factor']:.2f}x | Avg R: {metrics['avg_r']:+.2f}R"
            )
            attrib = compute_attribution(trades)
            for row in attrib:
                print(f"  * {row['Setup']}: {row['Trades']} trades, {row['Win Rate %']:.1f}% WR, ${row['Total P&L ($)']:+,.2f}")
            for t in open_pos:
                print(f"  [OPEN] #{t['id']} {t['symbol']} {t['qty']} sh @ ${t['entry_price']:.2f} ({t['stage']}, {t['broker']})")
            return

        if args.scan:
            spy_df = fetch_bars("SPY", days=320, cache_dir=cfg.cache_dir)
            vix_df = fetch_bars("^VIX", days=60, cache_dir=cfg.cache_dir)
            regime = evaluate_regime(
                spy_df["Close"].to_numpy(dtype=float) if not spy_df.empty else [],
                vix=float(vix_df["Close"].iloc[-1]) if not vix_df.empty else None,
            )
            from etf_trader.catalog import list_symbols
            syms = list_symbols(categories=categories, tradable_only=True)
            if "SPY" not in syms:
                syms = ["SPY"] + syms
            bars = fetch_many_bars(syms, days=320, cache_dir=cfg.cache_dir)
            hits = scan_universe(bars, regime_status=regime.status, min_score=args.min_score)
            print(f"\nRegime: {regime.status} ({regime.score}/100) — {len(hits)} ETF setup(s) found")
            for idx, h in enumerate(hits[:12], 1):
                rs_txt = f" | RS {h.rs_vs_spy:+.1f}%" if h.rs_vs_spy is not None else ""
                print(
                    f"  {idx:2d}. {h.symbol:<5} [{h.category}] {h.setup_name} | "
                    f"Score {h.score:.1f}{rs_txt} | LMT ${h.entry_price:.2f} | STP ${h.stop_price:.2f} | T1 ${h.target_1:.2f}"
                )
            return

        if args.lifecycle:
            events = evaluate_lifecycle(broker=broker if not broker.is_simulation else None, db_path=cfg.db_path, cache_dir=cfg.cache_dir)
            for ev in events or ["No active open positions."]:
                print(ev)
            return

        auto_ok = bool(args.yes and (not broker.is_live_broker or args.confirm_live))
        cb = None if auto_ok else _confirm_prompt
        outcome = run_daily_workflow(
            cfg,
            broker=broker,
            categories=categories,
            dry_run=args.dry_run,
            min_score=args.min_score,
            confirm_callback=cb,
            auto_confirm=auto_ok,
        )
        print(outcome["report"])
    finally:
        broker.disconnect()


if __name__ == "__main__":
    main()
