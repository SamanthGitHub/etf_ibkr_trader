"""IBKR reconciliation and automated 3-stage ETF position lifecycle checks."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

from .ibkr import IBKRBroker
from .market_data import fetch_bars
from .signals import ema
from .storage import DEFAULT_DB_PATH, close_trade, list_trades, mark_filled, scale_out_half


def reconcile_positions(
    broker: IBKRBroker,
    db_path: Path = DEFAULT_DB_PATH,
) -> List[str]:
    """Reconcile SQLite open records against live IBKR holdings and open orders."""
    if broker.is_simulation:
        return []
    acct = broker.test_connection()
    if not acct.get("connected"):
        return [acct.get("message", "IBKR offline — reconciliation skipped.")]

    live_pos = broker.get_positions()
    live_ords = broker.get_open_orders()
    pos_map = {p["symbol"].upper(): p for p in live_pos if int(p.get("qty", 0)) != 0}
    ord_syms = {o["symbol"].upper() for o in live_ords}

    messages: List[str] = []
    tracked_syms = set()
    for t in list_trades(db_path=db_path, status="open"):
        sym = t["symbol"].upper()
        tracked_syms.add(sym)
        if not str(t.get("broker", "")).startswith("ibkr"):
            continue
        pos = pos_map.get(sym)
        has_ord = sym in ord_syms

        if t["stage"] == "PENDING_FILL" and pos is not None:
            fill_px = float(pos.get("avg_cost") or t["entry_price"])
            qty = abs(int(pos["qty"]))
            mark_filled(t["id"], fill_px, qty, db_path=db_path)
            messages.append(f"FILLED #{t['id']} {sym}: {qty} shares @ ${fill_px:.2f}.")
        elif t["stage"] == "PENDING_FILL" and pos is None and not has_ord:
            close_trade(t["id"], float(t["entry_price"]), reason="Cancelled/Expired at IBKR", db_path=db_path)
            messages.append(f"CANCELLED #{t['id']} {sym}: removed from open book.")
        elif t["stage"] in ("OPEN_FULL", "SCALED_50_PCT") and pos is None and not has_ord:
            messages.append(f"CHECK #{t['id']} {sym}: no shares or open orders found at IBKR — verify close price.")

    for sym, pos in pos_map.items():
        if sym not in tracked_syms:
            messages.append(f"UNTRACKED IBKR POSITION: {sym} ({pos['qty']} sh @ ${float(pos['avg_cost']):.2f}).")

    return messages


def evaluate_lifecycle(
    broker: Optional[IBKRBroker] = None,
    db_path: Path = DEFAULT_DB_PATH,
    cache_dir: Path = Path(".data/bars_cache"),
) -> List[str]:
    """Evaluate active positions for Target 1 (+2R) scale-out, stop hit, or 10-EMA runner exit."""
    events: List[str] = []
    open_trades = list_trades(db_path=db_path, status="open")
    if not open_trades:
        return events

    live_connected = broker is not None and not broker.is_simulation
    for t in open_trades:
        sym = t["symbol"]
        tid = t["id"]
        stage = t["stage"]
        entry = float(t["entry_price"])
        stop = float(t["stop_price"])
        t1 = float(t["target_1"])
        qty = int(t["qty"])

        if stage == "PENDING_FILL":
            events.append(f"[PENDING_FILL] #{tid} {sym}: waiting for limit fill @ ${entry:.2f}.")
            continue

        df = fetch_bars(sym, days=45, cache_dir=cache_dir)
        live_px = None
        if live_connected:
            q = broker.get_quote(sym)
            live_px = q.get("last") or q.get("mid")

        if df.empty and live_px is None:
            events.append(f"[HOLD] #{tid} {sym}: bar data unavailable.")
            continue

        if not df.empty:
            closes = df["Close"].to_numpy(dtype=float)
            highs = df["High"].to_numpy(dtype=float) if "High" in df.columns else closes
            lows = df["Low"].to_numpy(dtype=float) if "Low" in df.columns else closes
            cur_px = float(live_px) if live_px else float(closes[-1])
            bar_hi = max(float(highs[-1]), cur_px)
            bar_lo = min(float(lows[-1]), cur_px)
            ema10 = float(ema(closes, 10)[-1])
        else:
            cur_px = bar_hi = bar_lo = float(live_px)
            ema10 = cur_px

        if stage == "OPEN_FULL" and bar_hi >= t1:
            res = scale_out_half(tid, t1, db_path=db_path)
            be_note = ""
            if res and live_connected and t.get("sl_order_id"):
                mod = broker.modify_stop(int(t["sl_order_id"]), sym, res["remaining_qty"], entry)
                be_note = f" [IBKR stop -> BE: {mod.get('status', mod.get('error', 'ok'))}]"
            if res:
                events.append(f"[SCALE_OUT_T1] #{tid} {sym}: sold {res['half_qty']} @ ${t1:.2f} (+${res['partial_pnl']:,.2f}); stop -> ${entry:.2f}.{be_note}")
            continue

        if bar_lo <= stop:
            exit_px = min(cur_px, stop)
            res = close_trade(tid, exit_px, reason="Stop Loss Hit", db_path=db_path)
            if res:
                events.append(f"[STOP_HIT] #{tid} {sym}: closed @ ${exit_px:.2f} (${res['pnl']:+,.2f} / {res['r_multiple']:+.2f}R).")
            continue

        if stage == "SCALED_50_PCT" and cur_px < ema10:
            res = close_trade(tid, cur_px, reason="10-EMA Runner Trail", db_path=db_path)
            if res:
                events.append(f"[RUNNER_EXIT] #{tid} {sym}: closed below 10-EMA (${ema10:.2f}) @ ${cur_px:.2f} ({res['r_multiple']:+.2f}R).")
            continue

        unreal = round((cur_px - entry) * qty, 2)
        events.append(f"[HOLD] #{tid} {sym} ({stage}): {qty} sh @ ${cur_px:.2f} (uPnL ${unreal:+,.2f} | Stop ${stop:.2f} | 10-EMA ${ema10:.2f}).")

    return events
