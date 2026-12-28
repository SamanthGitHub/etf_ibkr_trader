"""Tests for ETF swing setup detection and volatility/leverage-aware position sizing."""

from __future__ import annotations

import numpy as np
import pandas as pd

from etf_trader.signals import detect_all_for_symbol, scan_universe
from etf_trader.sizing import size_position


def _synthetic_pullback_df() -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=120, freq="B")
    closes = np.linspace(100.0, 140.0, 120)
    # Create clean 3-bar pullback onto rising 20-EMA followed by upper-range close
    closes[-4] = closes[-5] - 1.0
    closes[-3] = closes[-4] - 1.2
    closes[-2] = closes[-3] - 0.8
    closes[-1] = closes[-2] + 0.9
    highs = closes + 0.8
    lows = closes - 0.8
    opens = closes - 0.2
    vols = np.full(120, 1_500_000.0)
    vols[-1] = 2_000_000.0
    return pd.DataFrame({"Open": opens, "High": highs, "Low": lows, "Close": closes, "Volume": vols}, index=dates)


def test_setup_detection_and_scan_filtering():
    df = _synthetic_pullback_df()
    spy_df = df.copy()
    spy_df["Close"] = np.linspace(500.0, 520.0, 120)
    hits = detect_all_for_symbol("SMH", df, spy_closes=spy_df["Close"].to_numpy())
    assert isinstance(hits, list)
    for h in hits:
        assert h.stop_price < h.entry_price < h.target_1 < h.target_2

    res_trade = scan_universe({"SPY": spy_df, "SMH": df, "SQQQ": df}, regime_status="TRADE", min_score=0.0)
    assert all(r.symbol != "SQQQ" for r in res_trade)


def test_leverage_and_volatility_caps():
    ord_1x = size_position("SPY", entry_price=50.0, stop_price=49.0, target_1=52.0, account_equity=100_000.0, risk_pct=1.0)
    assert ord_1x.qty == 500
    assert ord_1x.max_cap_pct == 25.0
    assert ord_1x.was_capped is True

    ord_3x = size_position("TQQQ", entry_price=50.0, stop_price=49.0, target_1=52.0, account_equity=100_000.0, risk_pct=1.0)
    assert ord_3x.qty == 300
    assert ord_3x.max_cap_pct == 15.0
    assert ord_3x.allocation_pct <= 15.0

    ord_vol = size_position("SVXY", entry_price=50.0, stop_price=49.0, target_1=52.0, account_equity=100_000.0, risk_pct=1.0)
    assert ord_vol.qty == 300
    assert ord_vol.max_cap_pct == 15.0
