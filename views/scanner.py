"""All-category ETF scanner view with ranked focus cards and 1-click handoffs."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from etf_trader.catalog import CATEGORY_ORDER, list_symbols
from etf_trader.market_data import fetch_many_bars
from etf_trader.signals import scan_universe
from .state import get_broker_status, get_config, load_regime, render_status_strip, set_selected_trade


@st.cache_data(ttl=600, show_spinner=False)
def _run_cached_scan(categories: tuple[str, ...], regime_status: str, min_score: float, refresh_nonce: int):
    _ = refresh_nonce
    syms = list_symbols(categories=list(categories), tradable_only=True)
    if "SPY" not in syms:
        syms = ["SPY"] + syms
    bars = fetch_many_bars(syms, days=320, force_refresh=(refresh_nonce > 0))
    return scan_universe(bars, regime_status=regime_status, min_score=min_score)


def render() -> None:
    cfg = get_config()
    regime = load_regime(cfg.caution_risk_factor)
    status = get_broker_status(cfg)
    render_status_strip(cfg, regime, status)

    st.title("All-Category ETF Scanner")
    st.caption("Scans curated ETFs across all 10 categories with regime-role gating and 20-day Relative Strength vs SPY.")

    c1, c2, c3 = st.columns([3, 1, 1])
    with c1:
        cats = st.multiselect("ETF Categories", CATEGORY_ORDER, default=CATEGORY_ORDER)
    with c2:
        min_score = st.slider("Min Score", 40.0, 95.0, 55.0, 5.0)
    with c3:
        st.write("")
        if st.button("↻ Force Refresh", width="stretch"):
            st.session_state["_scan_nonce"] = st.session_state.get("_scan_nonce", 0) + 1

    selected_cats = tuple(cats) if cats else tuple(CATEGORY_ORDER)
    with st.spinner(f"Scanning {len(list_symbols(selected_cats))} ETFs…"):
        hits = _run_cached_scan(selected_cats, regime.status, min_score, st.session_state.get("_scan_nonce", 0))

    if not hits:
        st.info("No ETFs cleared the current regime, category, and score filters.")
        return

    st.subheader(f"Top Ranked Setups ({len(hits)} matching)")
    for h in hits[:8]:
        with st.container(border=True):
            col1, col2, col3, col4 = st.columns([2.2, 2.5, 2.8, 1.8])
            with col1:
                st.markdown(f"### {h.symbol} · `{h.score:.1f}`")
                st.caption(f"{h.category} · {h.leverage_label} · `{h.setup_name}`")
                if h.requires_tight_cap:
                    st.caption("⚠️ Tight 15% notional cap")
            with col2:
                st.markdown(f"**Entry LMT:** `${h.entry_price:.2f}`  \n**Stop:** `${h.stop_price:.2f}`")
                st.markdown(f"**T1 (2R):** `${h.target_1:.2f}`  \n**T2 (3.5R):** `${h.target_2:.2f}`")
            with col3:
                rs_str = f"{h.rs_vs_spy:+.1f}%" if h.rs_vs_spy is not None else "n/a"
                st.caption(f"**20D RS vs SPY:** `{rs_str}` · **RSI(14):** `{h.rsi14:.1f}` · **Vol:** `{h.volume_ratio:.2f}x`")
                for r in h.reasons[:2]:
                    st.caption(f"• {r}")
            with col4:
                if st.button("Research", key=f"sc_res_{h.symbol}", width="stretch"):
                    set_selected_trade(h.symbol, h.entry_price, h.stop_price, h.target_1, h.target_2, h.setup_name)
                    st.session_state["_nav_hint"] = "ETF Research"
                    st.rerun()
                if st.button("Size & Stage", key=f"sc_exec_{h.symbol}", type="primary", width="stretch"):
                    set_selected_trade(h.symbol, h.entry_price, h.stop_price, h.target_1, h.target_2, h.setup_name)
                    st.session_state["_nav_hint"] = "Order Desk"
                    st.rerun()

    st.divider()
    st.subheader("Full Scan Table")
    table_rows = [
        {
            "Symbol": h.symbol,
            "Category": h.category,
            "Leverage": h.leverage_label,
            "Setup": h.setup_name,
            "Score": h.score,
            "RS 20D %": h.rs_vs_spy,
            "Price": h.current_price,
            "Entry": h.entry_price,
            "Stop": h.stop_price,
            "Target 1": h.target_1,
            "RSI": h.rsi14,
            "Vol x": h.volume_ratio,
        }
        for h in hits
    ]
    st.dataframe(pd.DataFrame(table_rows), width="stretch", hide_index=True)
