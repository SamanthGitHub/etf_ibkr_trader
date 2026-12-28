"""Overview view: Macro Regime gate and 30-day ETF sector rotation."""

from __future__ import annotations

import pandas as pd
import plotly.express as px
import streamlit as st

from etf_trader.catalog import SECTOR_ROTATION_ETFS
from etf_trader.market_data import fetch_many_bars
from .state import get_broker_status, get_config, load_regime, render_status_strip


@st.cache_data(ttl=1800, show_spinner=False)
def _load_sector_returns() -> pd.DataFrame:
    syms = list(SECTOR_ROTATION_ETFS.values())
    frames = fetch_many_bars(syms, days=60)
    rows = []
    for name, sym in SECTOR_ROTATION_ETFS.items():
        df = frames.get(sym)
        if df is None or len(df) < 21:
            continue
        c0 = float(df["Close"].iloc[-21])
        c1 = float(df["Close"].iloc[-1])
        ret_20d = ((c1 - c0) / c0 * 100.0) if c0 > 0 else 0.0
        rows.append({"Sector": f"{name} ({sym})", "Symbol": sym, "Return 20D %": round(ret_20d, 2), "Price": round(c1, 2)})
    out = pd.DataFrame(rows)
    return out.sort_values("Return 20D %", ascending=False) if not out.empty else out


def render() -> None:
    cfg = get_config()
    regime = load_regime(cfg.caution_risk_factor)
    status = get_broker_status(cfg)
    render_status_strip(cfg, regime, status)

    st.title("Macro Overview & Sector Rotation")
    st.caption(regime.headline)

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("SPY Price", f"${regime.spy_price:.2f}", delta=">= 200-SMA" if regime.spy_above_200 else "< 200-SMA")
    m2.metric("SPY 50-SMA", f"${regime.spy_sma50:.2f}")
    m3.metric("SPY 200-SMA", f"${regime.spy_sma200:.2f}", delta="Rising" if regime.sma200_rising else "Flat/Falling")
    m4.metric("VIX", f"{regime.vix:.1f}" if regime.vix is not None else "N/A")

    st.markdown("**Regime Drivers:** " + " · ".join(regime.reasons))
    st.divider()

    st.subheader("20-Day Institutional ETF Sector Rotation")
    sec_df = _load_sector_returns()
    if sec_df.empty:
        st.info("Sector ETF data temporarily unavailable.")
        return

    fig = px.bar(
        sec_df,
        x="Return 20D %",
        y="Sector",
        orientation="h",
        color="Return 20D %",
        color_continuous_scale=["#ff4444", "#555555", "#00c851"],
        text="Return 20D %",
    )
    fig.update_traces(texttemplate="%{text:+.2f}%", textposition="outside")
    fig.update_layout(height=420, yaxis=dict(autorange="reversed"), coloraxis_showscale=False, margin=dict(l=0, r=24, t=10, b=10))
    st.plotly_chart(fig, width="stretch")

    st.dataframe(sec_df, width="stretch", hide_index=True)
