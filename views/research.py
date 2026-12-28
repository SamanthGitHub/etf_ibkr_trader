"""Single-ETF research view: chart, live IBKR quote, setup breakdown & risk flags."""

from __future__ import annotations

import streamlit as st

from etf_trader.catalog import get_etf, regime_allows, relative_strength_pct
from etf_trader.market_data import fetch_bars
from etf_trader.signals import detect_all_for_symbol
from .state import (
    build_etf_chart,
    get_broker,
    get_broker_status,
    get_config,
    load_regime,
    render_status_strip,
    set_selected_trade,
)


def render() -> None:
    cfg = get_config()
    regime = load_regime(cfg.caution_risk_factor)
    status = get_broker_status(cfg)
    render_status_strip(cfg, regime, status)

    st.title("ETF Research")
    cur_sym = st.session_state.get("active_symbol", "SMH")
    if st.session_state.get("_research_sync") != cur_sym:
        st.session_state["_research_sym_box"] = cur_sym
        st.session_state["_research_sync"] = cur_sym

    def _on_sym_edit() -> None:
        typed = st.session_state.get("_research_sym_box", "").strip().upper()
        if typed and typed != st.session_state.get("active_symbol"):
            set_selected_trade(typed)
            st.session_state["_research_sync"] = typed

    sym = st.text_input(
        "ETF Symbol",
        value=st.session_state.get("_research_sym_box", cur_sym),
        key="_research_sym_box",
        on_change=_on_sym_edit,
    ).strip().upper()

    if not sym:
        return

    df = fetch_bars(sym, days=320)
    if df.empty or len(df) < 30:
        st.warning(f"No sufficient historical price data found for `{sym}`.")
        return

    spy_df = fetch_bars("SPY", days=320)
    spy_closes = spy_df["Close"].to_numpy(dtype=float) if not spy_df.empty else None
    spec = get_etf(sym)
    rs20 = relative_strength_pct(df["Close"].to_numpy(dtype=float), spy_closes, 20) if (spy_closes is not None and sym != "SPY") else None
    hits = detect_all_for_symbol(sym, df, spy_closes=spy_closes)
    best = hits[0] if hits else None

    broker = get_broker(cfg)
    quote = broker.get_quote(sym) if status.get("connected") else {}
    last_px = float(quote.get("last") or df["Close"].iloc[-1])

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Last Price", f"${last_px:.2f}", delta=f"{quote.get('data_type', 'DAILY')}")
    c2.metric("Category", spec.category if spec else "Custom", delta=spec.leverage_label if spec else "1x")
    c3.metric("20D RS vs SPY", f"{rs20:+.1f}%" if rs20 is not None else "n/a")
    role_ok = regime_allows(spec.regime_role, regime.status) if spec else True
    c4.metric("Regime Check", "Allowed" if role_ok else "Blocked", delta=spec.regime_role if spec else "equity_bull")

    if quote.get("bid") or quote.get("ask"):
        sp = quote.get("spread_pct")
        st.caption(
            f"📡 IBKR Quote ({quote.get('source')} · {quote.get('data_type')}): "
            f"Bid `${quote.get('bid') or '—'}` / Ask `${quote.get('ask') or '—'}`"
            + (f" · Spread `{sp:.3f}%`" if sp is not None else "")
        )

    saved = st.session_state.get("active_levels")
    if saved and saved.get("symbol") == sym:
        e, s, t1, t2 = saved["entry"], saved["stop"], saved["target_1"], saved["target_2"]
    elif best:
        e, s, t1, t2 = best.entry_price, best.stop_price, best.target_1, best.target_2
    else:
        e, s, t1, t2 = round(last_px, 2), round(last_px * 0.96, 2), round(last_px * 1.08, 2), round(last_px * 1.14, 2)

    st.plotly_chart(build_etf_chart(df, sym, e, s, t1, t2), width="stretch")

    if best:
        st.subheader(f"Active Setup: {best.setup_name} (Score {best.score:.1f}/100)")
        b1, b2, b3, b4 = st.columns(4)
        b1.metric("Setup Structure", f"{best.score_breakdown['setup']:.0f}")
        b2.metric("Volume / Close", f"{best.score_breakdown['volume']:.0f}")
        b3.metric("RS vs SPY", f"{best.score_breakdown['rel_strength']:.0f}")
        b4.metric("Trend Align", f"{best.score_breakdown['trend']:.0f}")
        for r in best.reasons:
            st.write(f"• {r}")
    else:
        st.info(f"No high-conviction setup triggered on `{sym}` today. You can still inspect or stage custom brackets on the Order Desk.")

    if st.button(f"Open {sym} on Order Desk →", type="primary", width="stretch"):
        set_selected_trade(sym, e, s, t1, t2, best.setup_name if best else "Discretionary ETF")
        st.session_state["_nav_hint"] = "Order Desk"
        st.rerun()
