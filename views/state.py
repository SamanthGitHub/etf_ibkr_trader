"""Shared Streamlit state, cached IBKR broker handle, and chart helpers."""

from __future__ import annotations

from typing import Any, Dict, Optional

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from etf_trader.catalog import get_etf
from etf_trader.config import AppConfig
from etf_trader.ibkr import IBKRBroker
from etf_trader.market_data import fetch_bars
from etf_trader.regime import RegimeSnapshot, evaluate_regime
from etf_trader.signals import ema


def get_config() -> AppConfig:
    cfg = AppConfig.load()
    overrides = st.session_state.get("_cfg_overrides")
    if isinstance(overrides, dict):
        for k, v in overrides.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
    return cfg


@st.cache_resource
def _cached_broker(
    broker_mode: str,
    transport: str,
    host: str,
    port: int,
    client_id: int,
    account_id: str,
    mkt_data_type: int,
    cpapi_url: str,
    live_armed: bool,
    max_spread_pct: float,
) -> IBKRBroker:
    cfg = AppConfig(
        broker_mode=broker_mode,
        ibkr_transport=transport,
        ibkr_host=host,
        ibkr_port=int(port),
        ibkr_client_id=int(client_id),
        ibkr_account_id=account_id,
        ibkr_market_data_type=int(mkt_data_type),
        ibkr_cpapi_url=cpapi_url,
        live_trading_armed=bool(live_armed),
        max_spread_pct=float(max_spread_pct),
    )
    return IBKRBroker(cfg)


def get_broker(cfg: Optional[AppConfig] = None) -> IBKRBroker:
    c = cfg or get_config()
    return _cached_broker(
        c.broker_mode,
        c.ibkr_transport,
        c.ibkr_host,
        int(c.ibkr_port),
        int(c.ibkr_client_id),
        c.ibkr_account_id,
        int(c.ibkr_market_data_type),
        c.ibkr_cpapi_url,
        bool(c.live_trading_armed),
        float(c.max_spread_pct),
    )


def get_broker_status(cfg: Optional[AppConfig] = None) -> Dict[str, Any]:
    c = cfg or get_config()
    if "_broker_status" not in st.session_state:
        if c.is_simulation:
            st.session_state["_broker_status"] = get_broker(c).get_account()
        else:
            st.session_state["_broker_status"] = {
                "connected": False,
                "mode": f"IBKR ({c.broker_mode.replace('_', ' ').title()})",
                "equity": str(c.default_equity),
            }
    return st.session_state["_broker_status"]


@st.cache_data(ttl=600, show_spinner=False)
def load_regime(caution_factor: float = 0.5) -> RegimeSnapshot:
    spy_df = fetch_bars("SPY", days=320)
    vix_df = fetch_bars("^VIX", days=60)
    vix = float(vix_df["Close"].iloc[-1]) if not vix_df.empty else None
    return evaluate_regime(
        spy_df["Close"].to_numpy(dtype=float) if not spy_df.empty else [],
        vix=vix,
        caution_factor=caution_factor,
    )


def set_selected_trade(
    symbol: str,
    entry: Optional[float] = None,
    stop: Optional[float] = None,
    target_1: Optional[float] = None,
    target_2: Optional[float] = None,
    setup_name: Optional[str] = None,
) -> None:
    sym = (symbol or "").strip().upper()
    if not sym:
        return
    st.session_state["active_symbol"] = sym
    st.session_state.pop("_staged_order", None)
    if entry is not None:
        st.session_state["active_levels"] = {
            "symbol": sym,
            "entry": float(entry),
            "stop": float(stop or round(entry * 0.96, 2)),
            "target_1": float(target_1 or round(entry * 1.08, 2)),
            "target_2": float(target_2 or round(entry * 1.14, 2)),
            "setup_name": setup_name or "ETF Swing",
        }
    else:
        st.session_state.pop("active_levels", None)


def render_status_strip(cfg: AppConfig, regime: RegimeSnapshot, status: Dict[str, Any]) -> None:
    connected = bool(status.get("connected"))
    mode = str(status.get("mode", "Simulation"))
    eq_val = status.get("equity")
    eq_txt = f" · ${float(eq_val):,.0f}" if (connected and eq_val) else ""

    c1, c2, c3 = st.columns([2, 2, 1.5])
    with c1:
        if regime.status == "TRADE":
            st.success(f"🟢 **REGIME: TRADE** ({regime.score}/100) · SPY ${regime.spy_price:.2f}", icon="📈")
        elif regime.status == "CAUTION":
            st.warning(f"🟡 **REGIME: CAUTION** ({regime.score}/100) · Half Size", icon="⚠️")
        else:
            st.error(f"🔴 **REGIME: DEFENSIVE** ({regime.score}/100) · Havens/Hedges Only", icon="🛡️")
    with c2:
        if connected and "LIVE" in mode.upper():
            st.error(f"🔴 **{mode}**{eq_txt}")
        elif connected:
            st.success(f"🟢 **{mode}**{eq_txt}")
        elif cfg.is_simulation:
            st.info("⚪ **Simulation Mode** (offline paper ledger)")
        else:
            st.warning(f"🟡 **IBKR Offline** ({cfg.ibkr_host}:{cfg.ibkr_port})")
    with c3:
        spec = get_etf(st.session_state.get("active_symbol", "SPY"))
        label = f"{spec.symbol} · {spec.leverage_label}" if spec else st.session_state.get("active_symbol", "SPY")
        st.metric("Active ETF", label, label_visibility="collapsed")


def build_etf_chart(
    df: pd.DataFrame,
    symbol: str,
    entry: Optional[float] = None,
    stop: Optional[float] = None,
    target_1: Optional[float] = None,
    target_2: Optional[float] = None,
) -> go.Figure:
    """Candlestick chart with 10-EMA runner trail, 20-EMA, 50-SMA, and bracket overlays."""
    sub = df.tail(100).copy()
    closes = sub["Close"].to_numpy(dtype=float)
    fig = go.Figure()
    fig.add_trace(go.Candlestick(
        x=sub.index, open=sub["Open"], high=sub["High"], low=sub["Low"], close=sub["Close"],
        name=symbol,
    ))
    if len(closes) >= 10:
        fig.add_trace(go.Scatter(x=sub.index, y=ema(closes, 10), mode="lines", name="10-EMA", line=dict(color="#ffbb33", width=1.4)))
    if len(closes) >= 20:
        fig.add_trace(go.Scatter(x=sub.index, y=ema(closes, 20), mode="lines", name="20-EMA", line=dict(color="#33b5e5", width=1.6)))
    if len(closes) >= 50:
        fig.add_trace(go.Scatter(x=sub.index, y=sub["Close"].rolling(50).mean(), mode="lines", name="50-SMA", line=dict(color="#aa66cc", width=1.5, dash="dot")))

    for val, label, color in (
        (entry, "Entry LMT", "#33b5e5"),
        (stop, "Stop-Loss", "#ff4444"),
        (target_1, "Target 1", "#00c851"),
        (target_2, "Target 2", "#00e676"),
    ):
        if val is not None and val > 0:
            fig.add_hline(y=float(val), line_dash="dash", line_color=color, annotation_text=f"{label} ${val:.2f}")

    fig.update_layout(height=420, margin=dict(l=8, r=8, t=24, b=8), xaxis_rangeslider_visible=False)
    return fig
