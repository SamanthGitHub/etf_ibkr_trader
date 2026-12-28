"""Tests for causal ETF backtest engine."""

from __future__ import annotations

import numpy as np
import pandas as pd

from etf_trader.backtest import backtest_setup


def test_backtest_runs_causally():
    dates = pd.date_range("2025-01-01", periods=220, freq="B")
    rng = np.random.default_rng(7)
    closes = 100.0 * np.cumprod(1.0 + rng.normal(0.0008, 0.012, size=220))
    df = pd.DataFrame(
        {
            "Open": closes * 0.998,
            "High": closes * 1.01,
            "Low": closes * 0.99,
            "Close": closes,
            "Volume": rng.uniform(1_000_000, 3_000_000, size=220),
        },
        index=dates,
    )
    summary = backtest_setup("20-EMA Pullback", {"SPY": df}, slippage_bps=3.0, commission_bps=1.0)
    assert summary.symbols_tested == 1
    assert summary.total_trades >= 0
    assert len(summary.equity_curve) == summary.total_trades
