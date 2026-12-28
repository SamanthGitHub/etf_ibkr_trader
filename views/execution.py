"""Order Desk view: live IBKR quote, 1% risk sizer, leverage caps, Confirm-Before-Send."""

from __future__ import annotations

import streamlit as st

from etf_trader.catalog import get_etf
from etf_trader.market_data import fetch_bars
from etf_trader.signals import atr_value
from etf_trader.sizing import size_position
from etf_trader.storage import insert_trade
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
    broker = get_broker(cfg)
    regime = load_regime(cfg.caution_risk_factor)
    status = get_broker_status(cfg)
    render_status_strip(cfg, regime, status)

    st.title("Order Desk — 1% Risk Sizer & IBKR Bracket Ticket")

    cur_sym = st.session_state.get("active_symbol", "SPY")
    if st.session_state.get("_exec_sync") != cur_sym:
        st.session_state["_exec_sym_box"] = cur_sym
        st.session_state["_exec_sync"] = cur_sym

    def _on_exec_sym() -> None:
        typed = st.session_state.get("_exec_sym_box", "").strip().upper()
        if typed and typed != st.session_state.get("active_symbol"):
            set_selected_trade(typed)
            st.session_state["_exec_sync"] = typed

    col_s, col_setup = st.columns([1, 2])
    with col_s:
        sym = st.text_input("ETF Symbol", value=st.session_state.get("_exec_sym_box", cur_sym), key="_exec_sym_box", on_change=_on_exec_sym).strip().upper()
    with col_setup:
        setup_opts = ["Squeeze Breakout", "20-EMA Pullback", "RSI(2) Dip Reversion", "Discretionary ETF"]
        saved = st.session_state.get("active_levels") or {}
        init_setup = saved.get("setup_name", "20-EMA Pullback")
        if init_setup not in setup_opts:
            setup_opts.insert(0, init_setup)
        chosen_setup = st.selectbox("Strategy Tag", setup_opts, index=setup_opts.index(init_setup))

    df = fetch_bars(sym, days=160)
    if df.empty or len(df) < 20:
        st.warning(f"Could not fetch price data for `{sym}`.")
        return

    quote = broker.get_quote(sym) if status.get("connected") else {}
    last_px = float(quote.get("last") or df["Close"].iloc[-1])
    atr = atr_value(df["High"].to_numpy(dtype=float), df["Low"].to_numpy(dtype=float), df["Close"].to_numpy(dtype=float))
    spec = get_etf(sym)

    if quote.get("bid") or quote.get("ask"):
        st.caption(
            f"📡 **{quote.get('source')} ({quote.get('data_type')})**: "
            f"Last `${last_px:.2f}` · Bid `${quote.get('bid') or '—'}` / Ask `${quote.get('ask') or '—'}`"
            + (f" · Spread `{quote['spread_pct']:.3f}%`" if quote.get("spread_pct") is not None else "")
        )
    if spec and spec.requires_tight_cap:
        st.warning(f"⚠️ **{spec.leverage_label} / {spec.category} ETP** — max notional capped at **{cfg.max_alloc_leveraged_pct:.0f}%** of equity.")

    if saved.get("symbol") == sym:
        def_e, def_s, def_t1, def_t2 = saved["entry"], saved["stop"], saved["target_1"], saved["target_2"]
    else:
        def_e = round(last_px, 2)
        def_s = round(max(0.01, def_e - 1.5 * atr), 2)
        def_t1 = round(def_e + 2.0 * (def_e - def_s), 2)
        def_t2 = round(def_e + 3.5 * (def_e - def_s), 2)

    chart_col, form_col = st.columns([3, 2])
    with form_col:
        st.subheader("Position Sizer")
        eq_default = float(status["equity"]) if (status.get("connected") and status.get("equity")) else cfg.default_equity
        equity = st.number_input("Account Equity ($)", min_value=1000.0, value=max(1000.0, eq_default), step=1000.0)
        risk_pct = st.select_slider("Risk per Trade (%)", options=[0.25, 0.5, 0.75, 1.0, 1.5, 2.0], value=cfg.risk_per_trade_pct)
        e_px = st.number_input("Entry Limit ($)", min_value=0.01, value=float(def_e), step=0.05)
        s_px = st.number_input("Stop-Loss ($)", min_value=0.01, value=float(def_s), step=0.05)
        t1_px = st.number_input("Target 1 ($)", min_value=0.01, value=float(def_t1), step=0.05)
        t2_px = st.number_input("Target 2 ($)", min_value=0.01, value=float(def_t2), step=0.05)

        if s_px >= e_px:
            st.error("Stop-Loss must be strictly below Entry Limit for long ETF trades.")
            sized = None
        else:
            sized = size_position(
                symbol=sym,
                entry_price=e_px,
                stop_price=s_px,
                target_1=t1_px,
                target_2=t2_px,
                account_equity=equity,
                risk_pct=risk_pct,
                risk_factor=regime.risk_factor,
                max_alloc_1x_pct=cfg.max_alloc_1x_pct,
                max_alloc_leveraged_pct=cfg.max_alloc_leveraged_pct,
                setup_name=chosen_setup,
            )
            m1, m2 = st.columns(2)
            m1.metric("Shares", f"{sized.qty}", delta="CAPPED" if sized.was_capped else f"{sized.allocation_pct:.1f}% equity")
            m2.metric("Dollar Risk", f"${sized.dollar_risk:,.2f}", delta=f"Blended {sized.blended_rr:.2f}x")

            b1, b2 = st.columns(2)
            with b1:
                if st.button("Stage Bracket Order", type="primary", width="stretch"):
                    err = broker.validate_order(sized, quote=quote or None)
                    if err:
                        st.error(f"Pre-flight failed: {err}")
                    else:
                        st.session_state["_staged_order"] = sized
            with b2:
                if st.button("Log Only (No Order)", width="stretch"):
                    insert_trade(
                        symbol=sized.symbol, entry_price=sized.entry_price, stop_price=sized.stop_price,
                        target_1=sized.target_1, target_2=sized.target_2, qty=sized.qty,
                        setup_name=sized.setup_name, category=sized.category, leverage=sized.leverage,
                        broker="manual", stage="OPEN_FULL", db_path=cfg.db_path,
                    )
                    st.success(f"Logged {sized.qty} {sized.symbol} manually to SQLite journal.")

    with chart_col:
        st.plotly_chart(build_etf_chart(df, sym, e_px, s_px, t1_px, t2_px), width="stretch")

    staged = st.session_state.get("_staged_order")
    if staged and staged.symbol == sym:
        st.divider()
        box = st.error if (broker.is_live_broker and not broker.is_simulation) else st.warning
        box(
            f"**CONFIRM BEFORE SEND — {status.get('mode', cfg.broker_mode)}**  \n"
            f"BUY **{staged.qty} {staged.symbol}** ({staged.category} · {staged.leverage_label})  \n"
            f"Entry Limit `${staged.entry_price:.2f}` · Take Profit `${staged.target_1:.2f}` · Stop-Loss `${staged.stop_price:.2f}` · "
            f"Notional `${staged.position_value:,.2f}` ({staged.allocation_pct:.1f}%) · Max Risk `${staged.dollar_risk:,.2f}`"
        )
        cf1, cf2 = st.columns(2)
        with cf1:
            if st.button("✅ Confirm & Transmit Order", type="primary", width="stretch"):
                res = broker.submit_bracket(staged, confirmed=True, quote=quote or None)
                if "error" in res:
                    st.error(res["error"])
                else:
                    st.session_state.pop("_staged_order", None)
                    insert_trade(
                        symbol=staged.symbol, entry_price=staged.entry_price, stop_price=staged.stop_price,
                        target_1=staged.target_1, target_2=staged.target_2, qty=staged.qty,
                        setup_name=staged.setup_name, category=staged.category, leverage=staged.leverage,
                        broker=cfg.broker_mode, broker_order_id=res.get("id"),
                        tp_order_id=res.get("tp_order_id"), sl_order_id=res.get("sl_order_id"),
                        stage="OPEN_FULL" if broker.is_simulation else "PENDING_FILL",
                        db_path=cfg.db_path,
                    )
                    st.success(f"Order transmitted ({res.get('mode')}): ID `{res.get('id')}`.")
        with cf2:
            if st.button("Cancel Staged Order", width="stretch"):
                st.session_state.pop("_staged_order", None)
                st.rerun()
