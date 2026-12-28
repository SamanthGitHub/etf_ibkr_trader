"""Tests for ETF catalog metadata, relative strength, and macro regime gating."""

from __future__ import annotations

import numpy as np

from etf_trader.catalog import (
    CATEGORY_ORDER,
    get_etf,
    list_etfs,
    regime_allows,
    relative_strength_pct,
)
from etf_trader.regime import evaluate_regime


def test_catalog_covers_all_ten_categories_and_excludes_index():
    assert len(CATEGORY_ORDER) == 10
    tradable = list_etfs(tradable_only=True)
    symbols = {e.symbol for e in tradable}
    assert "^VIX" not in symbols
    assert "SPLG" not in symbols
    for sym in ("SPY", "SPYM", "QQQ", "SMH", "GLD", "TLT", "IBIT", "TQQQ", "SQQQ", "VIXY", "SCHD", "FXI"):
        assert sym in symbols

    vix = get_etf("^VIX")
    assert vix is not None and not vix.tradable


def test_regime_gating_and_evaluation():
    up = np.linspace(450.0, 560.0, 260)
    down = np.linspace(560.0, 420.0, 260)

    r_bull = evaluate_regime(up, vix=14.0)
    r_bear = evaluate_regime(down, vix=32.0)

    assert r_bull.status == "TRADE"
    assert r_bull.risk_factor == 1.0
    assert r_bear.status == "DEFENSIVE"
    assert r_bear.allows_equity_bull is False

    smh = get_etf("SMH")
    gld = get_etf("GLD")
    sqqq = get_etf("SQQQ")
    assert smh and gld and sqqq

    assert regime_allows(smh.regime_role, "TRADE") is True
    assert regime_allows(sqqq.regime_role, "TRADE") is False
    assert regime_allows(smh.regime_role, "DEFENSIVE") is False
    assert regime_allows(gld.regime_role, "DEFENSIVE") is True
    assert regime_allows(sqqq.regime_role, "DEFENSIVE") is True


def test_relative_strength_pct():
    spy = np.linspace(500.0, 510.0, 30)
    smh = np.linspace(100.0, 112.0, 30)
    alpha = relative_strength_pct(smh, spy, lookback=20)
    assert alpha is not None and alpha > 0.0
