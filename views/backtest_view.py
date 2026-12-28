"""Causal ETF backtest lab view."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from etf_trader.backtest import backtest_setup
from etf_trader.catalog import CATEGORY_ORDER, list_symbols
from etf_trader.market_data import fetch_many_bars
from etf_trader.signals import SETUP_DETECTORS
from .state import get_broker_status, get_config, load_regime, render_status_strip


def render() -> None:
    cfg = get_config()
    render_status_strip(cfg, load_regime(cfg.caution_risk_factor), get_broker_status(cfg))

    st.title("ETF Backtest Lab")
    st.caption("Causal walk-forward simulation: signal on bar close, fill on next-day open net of slippage & commission.")

    c1, c2 = st.columns([2, 1])
    with c1:
        setup_name = st.selectbox("Setup Strategy", list(SETUP_DETECTORS.keys()))
    with c2:
        scope = st.radio("Scope", ["ETF Categories", "Single ETF"], horizontal=True)

    if scope == "Single ETF":
        sym = st.text_input("ETF Symbol", st.session_state.get("active_symbol", "QQQ")).strip().upper()
        symbols = [sym] if sym else []
    else:
        cats = st.multiselect("Categories", CATEGORY_ORDER, default=["Broad Market", "Sector", "Commodities", "Bonds"])
        symbols = list_symbols(categories=cats or None, tradable_only=True)

    days = st.slider("History Window (calendar days)", 250, 1200, 750, 50)
    if st.button("▶ Run Backtest", type="primary"):
        with st.spinner(f"Backtesting {setup_name} across {len(symbols)} ETFs…"):
            bars = fetch_many_bars(symbols, days=days)
            summary = backtest_setup(setup_name, bars, slippage_bps=cfg.slippage_bps, commission_bps=cfg.commission_bps)
            st.session_state["_bt_summary"] = summary

    summary = st.session_state.get("_bt_summary")
    if not summary:
        st.info("Choose a setup and scope, then press **Run Backtest**.")
        return

    if summary.total_trades == 0:
        st.warning(f"No trades triggered across {summary.symbols_tested} symbol(s).")
        return

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Trades", summary.total_trades)
    m2.metric("Win Rate", f"{summary.win_rate_pct:.1f}%")
    m3.metric("Profit Factor", f"{summary.profit_factor:.2f}x")
    m4.metric("Expectancy", f"{summary.expectancy_r:+.2f}R")
    m5.metric("Max Drawdown", f"{summary.max_drawdown_pct:.2f}%")

    fig = go.Figure(go.Scatter(y=summary.equity_curve, mode="lines", line=dict(color="#00c851", width=2)))
    fig.update_layout(title=f"{summary.setup_name} Equity Multiple (1.0 = start)", xaxis_title="Trade #", yaxis_title="Equity (x)", height=320)
    st.plotly_chart(fig, width="stretch")

    t_rows = [
        {
            "Symbol": t.symbol, "Entry Date": t.entry_date, "Exit Date": t.exit_date,
            "Entry": t.entry_price, "Exit": t.exit_price, "P&L %": t.pnl_pct,
            "R": t.r_multiple, "Reason": t.exit_reason,
        }
        for t in summary.trades[-100:]
    ]
    st.dataframe(pd.DataFrame(t_rows), width="stretch", hide_index=True)
