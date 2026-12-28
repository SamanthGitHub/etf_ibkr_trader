"""End-to-end offline workflow test verifying zero unintended dispatches without confirmation."""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd

from etf_trader.config import AppConfig
from etf_trader.storage import list_trades
from etf_trader.workflow import run_daily_workflow


def _frame(start: float, end: float, n: int = 240) -> pd.DataFrame:
    dates = pd.date_range("2025-06-01", periods=n, freq="B")
    closes = np.linspace(start, end, n)
    return pd.DataFrame(
        {
            "Open": closes - 0.1,
            "High": closes + 0.6,
            "Low": closes - 0.6,
            "Close": closes,
            "Volume": np.full(n, 2_000_000.0),
        },
        index=dates,
    )


def test_workflow_respects_confirm_before_send():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = AppConfig(
            broker_mode="simulation",
            db_path=Path(tmp) / "wf.db",
            cache_dir=Path(tmp) / "cache",
        )
        spy_df = _frame(500.0, 560.0)
        vix_df = _frame(15.0, 14.0, n=60)
        etf_bars = {"SPY": spy_df, "GLD": _frame(220.0, 260.0)}

        with patch("etf_trader.workflow.fetch_bars", side_effect=lambda s, **_kw: vix_df if s == "^VIX" else spy_df), \
             patch("etf_trader.workflow.fetch_many_bars", return_value=etf_bars):
            res = run_daily_workflow(cfg, confirm_callback=lambda _o, _a: False)

        assert res["regime"].status == "TRADE"
        assert res["tx_results"] == []
        assert list_trades(db_path=cfg.db_path) == []
