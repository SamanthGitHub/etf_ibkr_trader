"""Portfolio & Journal view: IBKR live sync, lifecycle triggers, equity curve & attribution."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from etf_trader.market_data import fetch_bars
from etf_trader.portfolio import reconcile_positions
from etf_trader.signals import ema
from etf_trader.storage import (
    close_trade,
    compute_attribution,
    compute_metrics,
    list_trades,
    scale_out_half,
)
from .state import get_broker, get_broker_status, get_config, load_regime, render_status_strip


def render() -> None:
    cfg = get_config()
    broker = get_broker(cfg)
    regime = load_regime(cfg.caution_risk_factor)
    status = get_broker_status(cfg)
    render_status_strip(cfg, regime, status)

    h1, h2 = st.columns([3, 1.4])
    with h1:
        st.title("Portfolio & Edge Journal")
    with h2:
        st.write("")
        if not cfg.is_simulation and st.button("🔄 Sync Live IBKR", width="stretch"):
            conn = broker.test_connection()
            st.session_state["_broker_status"] = conn
            if conn.get("connected"):
                st.session_state["_live_positions"] = broker.get_positions()
                st.session_state["_live_orders"] = broker.get_open_orders()
                st.session_state["_sync_msgs"] = reconcile_positions(broker, db_path=cfg.db_path)
            else:
                st.error(conn.get("message", "Could not connect to IBKR."))
            st.rerun()

    for msg in st.session_state.get("_sync_msgs", []):
        st.info(f"📡 {msg}")

    trades = list_trades(db_path=cfg.db_path)
    metrics = compute_metrics(trades)
    open_trades = [t for t in trades if t["status"] == "open"]
    closed_trades = [t for t in trades if t["status"] == "closed"]

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Realized P&L", f"${metrics['total_pnl']:+,.2f}")
    k2.metric("Win Rate", f"{metrics['win_rate']:.1f}%", delta=f"{metrics['wins']}W / {metrics['losses']}L")
    k3.metric("Profit Factor", f"{metrics['profit_factor']:.2f}x")
    k4.metric("Expectancy", f"${metrics['expectancy_usd']:+,.2f}")
    k5.metric("Avg R", f"{metrics['avg_r']:+.2f}R")

    live_pos = st.session_state.get("_live_positions")
    if live_pos:
        with st.expander(f"Live IBKR Positions ({len(live_pos)})"):
            st.dataframe(pd.DataFrame(live_pos), width="stretch", hide_index=True)

    st.divider()
    st.subheader(f"Active Open Trades ({len(open_trades)})")
    if not open_trades:
        st.info("No open positions tracked in SQLite. Stage a trade on the Order Desk.")
    else:
        for t in open_trades:
            tid = t["id"]
            sym = t["symbol"]
            entry = float(t["entry_price"])
            stop = float(t["stop_price"])
            t1 = float(t["target_1"])
            qty = int(t["qty"])
            stage = t["stage"]

            df = fetch_bars(sym, days=45)
            cur_px = float(df["Close"].iloc[-1]) if not df.empty else entry
            ema10 = float(ema(df["Close"].to_numpy(dtype=float), 10)[-1]) if (not df.empty and len(df) >= 10) else cur_px
            unreal = 0.0 if stage == "PENDING_FILL" else (cur_px - entry) * qty + float(t.get("partial_pnl") or 0.0)

            with st.container(border=True):
                c1, c2, c3, c4 = st.columns([2.2, 2, 2, 2])
                c1.markdown(f"**#{tid} {sym}** · `{stage}`  \n{t['setup_name']} ({t['broker']})")
                c2.markdown(f"Qty `{qty}` · Entry `${entry:.2f}`  \nStop `${stop:.2f}` · T1 `${t1:.2f}`")
                c3.metric("Mark / uPnL", f"${cur_px:.2f}", delta="Pending Fill" if stage == "PENDING_FILL" else f"${unreal:+,.2f}")
                with c4:
                    if stage == "OPEN_FULL":
                        if st.button("Scale 50% -> BE", key=f"sc50_{tid}", width="stretch"):
                            res = scale_out_half(tid, cur_px, db_path=cfg.db_path)
                            if res and str(t.get("broker", "")).startswith("ibkr") and t.get("sl_order_id"):
                                broker.modify_stop(int(t["sl_order_id"]), sym, res["remaining_qty"], entry)
                            st.rerun()
                    if st.button("Close Position", key=f"cls_{tid}", width="stretch"):
                        close_trade(tid, cur_px, reason=f"Manual close (10-EMA ${ema10:.2f})", db_path=cfg.db_path)
                        st.rerun()

    if closed_trades:
        st.divider()
        st.subheader("Realized Equity Curve & Attribution")
        cum = 0.0
        curve = []
        for idx, t in enumerate(closed_trades, 1):
            cum += float(t.get("pnl") or 0.0)
            curve.append({"Trade #": idx, "Cumulative P&L ($)": round(cum, 2), "Symbol": t["symbol"]})
        st.plotly_chart(px.line(pd.DataFrame(curve), x="Trade #", y="Cumulative P&L ($)", markers=True), width="stretch")
        attrib = compute_attribution(trades)
        if attrib:
            st.dataframe(pd.DataFrame(attrib), width="stretch", hide_index=True)
        st.dataframe(pd.DataFrame(list(reversed(closed_trades)))[["id", "symbol", "setup_name", "entry_price", "exit_price", "pnl", "r_multiple", "exit_reason", "broker"]], width="stretch", hide_index=True)
