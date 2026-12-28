"""Settings view: Interactive Brokers (IBKR) connection, safety locks & risk caps."""

from __future__ import annotations

import streamlit as st

from etf_trader.config import VALID_BROKER_MODES, VALID_TRANSPORTS, write_env_values
from .state import get_broker, get_config


def render() -> None:
    cfg = get_config()
    st.title("Settings — Interactive Brokers (IBKR) Live Connect")

    c1, c2 = st.columns(2)
    with c1:
        mode = st.selectbox(
            "Broker Mode",
            options=list(VALID_BROKER_MODES),
            index=VALID_BROKER_MODES.index(cfg.broker_mode),
            format_func=lambda m: {
                "ibkr_paper": "IBKR Paper (TWS 7497 / Gateway 4002)",
                "ibkr_live": "🔴 IBKR LIVE REAL-MONEY (TWS 7496 / Gateway 4001)",
                "simulation": "Offline Built-in Simulation",
            }[m],
        )
    with c2:
        transport = st.selectbox(
            "Transport Protocol",
            options=list(VALID_TRANSPORTS),
            index=VALID_TRANSPORTS.index(cfg.ibkr_transport),
            format_func=lambda t: "TWS / IB Gateway Socket (ib_async)" if t == "tws" else "Client Portal Web API (localhost:5000)",
        )

    i1, i2, i3, i4 = st.columns(4)
    with i1:
        host = st.text_input("Host", value=cfg.ibkr_host)
    with i2:
        def_port = 7496 if (mode == "ibkr_live" and cfg.ibkr_port in (7497, 4002)) else (
            7497 if (mode == "ibkr_paper" and cfg.ibkr_port in (7496, 4001)) else int(cfg.ibkr_port)
        )
        port = int(st.number_input("Port", min_value=1, max_value=65535, value=def_port, step=1))
    with i3:
        client_id = int(st.number_input("Client ID (UI)", min_value=0, max_value=999, value=int(cfg.ibkr_client_id), step=1))
    with i4:
        mkt_opts = [3, 1, 4]
        mkt_idx = mkt_opts.index(cfg.ibkr_market_data_type) if cfg.ibkr_market_data_type in mkt_opts else 0
        mkt_type = st.selectbox(
            "Market Data",
            options=mkt_opts,
            index=mkt_idx,
            format_func=lambda d: {1: "1 · Real-Time (Paid)", 3: "3 · Delayed Free", 4: "4 · Delayed Frozen"}[d],
        )

    a1, a2 = st.columns(2)
    with a1:
        acct_id = st.text_input("Account ID (optional)", value=cfg.ibkr_account_id, placeholder="e.g. DU1234567 or U1234567")
    with a2:
        cpapi_url = st.text_input("Client Portal URL", value=cfg.ibkr_cpapi_url)

    live_armed = False
    if mode == "ibkr_live":
        st.error("⚠️ LIVE REAL-MONEY MODE: Confirmed orders will route to live capital.")
        live_armed = st.checkbox("Arm Live Real-Money Trading", value=cfg.live_trading_armed)

    st.divider()
    st.subheader("Portfolio Risk Caps")
    r1, r2, r3, r4 = st.columns(4)
    with r1:
        risk_pct = st.number_input("Base Risk / Trade (%)", 0.1, 3.0, float(cfg.risk_per_trade_pct), 0.1)
    with r2:
        max_pos = int(st.number_input("Max Open Positions", 1, 20, int(cfg.max_open_positions), 1))
    with r3:
        cap_1x = st.number_input("Max 1x ETF Alloc (%)", 5.0, 50.0, float(cfg.max_alloc_1x_pct), 5.0)
    with r4:
        cap_lev = st.number_input("Max Leveraged/Inv (%)", 2.0, 30.0, float(cfg.max_alloc_leveraged_pct), 1.0)

    overrides = {
        "broker_mode": mode,
        "ibkr_transport": transport,
        "ibkr_host": host.strip() or "127.0.0.1",
        "ibkr_port": port,
        "ibkr_client_id": client_id,
        "ibkr_account_id": acct_id.strip(),
        "ibkr_market_data_type": int(mkt_type),
        "ibkr_cpapi_url": cpapi_url.strip(),
        "live_trading_armed": bool(live_armed),
        "risk_per_trade_pct": float(risk_pct),
        "max_open_positions": max_pos,
        "max_alloc_1x_pct": float(cap_1x),
        "max_alloc_leveraged_pct": float(cap_lev),
    }

    b1, b2 = st.columns(2)
    with b1:
        if st.button("💾 Save Settings to .env", width="stretch"):
            st.session_state["_cfg_overrides"] = overrides
            updated_cfg = get_config()
            write_env_values(updated_cfg.to_env_dict())
            st.success("Saved configuration to `.env`.")
    with b2:
        if st.button("🔌 Connect & Test IBKR", type="primary", width="stretch"):
            st.session_state["_cfg_overrides"] = overrides
            live_cfg = get_config()
            res = get_broker(live_cfg).test_connection()
            st.session_state["_broker_status"] = res
            if res.get("connected"):
                st.success(f"Connected to **{res.get('mode')}** (`{res.get('id')}`) · Equity `${float(res.get('equity', 0)):,.2f}` · Open Positions `{res.get('open_positions_count', 0)}`")
            else:
                st.error(res.get("message", "Connection failed."))

    with st.expander("TWS / IB Gateway API Checklist"):
        st.markdown(
            "1. Launch **TWS Desktop** or **IB Gateway** and log in.\n"
            "2. Navigate to **File → Global Configuration → API → Settings**.\n"
            "3. Check **Enable ActiveX and Socket Clients** and uncheck **Read-Only API**.\n"
            "4. Confirm port (`7497` TWS Paper, `4002` Gateway Paper, `7496` TWS Live, `4001` Gateway Live) and Trusted IP `127.0.0.1`.\n"
            "5. Click **Connect & Test IBKR** above."
        )
