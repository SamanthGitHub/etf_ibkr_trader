"""Causal daily-bar ETF backtest engine net of slippage and commission bps."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List

import numpy as np
import pandas as pd

from .catalog import ETFSpec, get_etf
from .signals import SETUP_DETECTORS


@dataclass(frozen=True)
class SimulatedTrade:
    symbol: str
    setup_name: str
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    stop_price: float
    target_price: float
    pnl_pct: float
    r_multiple: float
    exit_reason: str


@dataclass
class BacktestSummary:
    setup_name: str
    symbols_tested: int
    trades: List[SimulatedTrade] = field(default_factory=list)
    total_trades: int = 0
    win_rate_pct: float = 0.0
    profit_factor: float = 0.0
    expectancy_r: float = 0.0
    avg_win_pct: float = 0.0
    avg_loss_pct: float = 0.0
    max_drawdown_pct: float = 0.0
    sharpe: float = 0.0
    equity_curve: List[float] = field(default_factory=list)


def backtest_setup(
    setup_name: str,
    bars_by_symbol: Dict[str, pd.DataFrame],
    slippage_bps: float = 3.0,
    commission_bps: float = 1.0,
    max_hold_bars: int = 25,
) -> BacktestSummary:
    """Walk-forward causal simulation: signal on bar i close, fill on bar i+1 open."""
    detector = SETUP_DETECTORS.get(setup_name)
    if detector is None:
        raise ValueError(f"Unknown setup: {setup_name}")

    friction_side = (slippage_bps + commission_bps) / 10_000.0
    trades: List[SimulatedTrade] = []
    symbols_tested = 0

    for sym, df in bars_by_symbol.items():
        if df.empty or len(df) < 120:
            continue
        symbols_tested += 1
        spec = get_etf(sym) or ETFSpec(symbol=sym, name=sym, category="Custom")
        n = len(df)
        i = 60
        while i < n - 2:
            window = df.iloc[:i + 1]
            hit = detector(window, spec)
            if hit is None:
                i += 1
                continue

            entry_raw = float(df["Open"].iloc[i + 1])
            stop = hit.stop_price
            target = hit.target_1
            if entry_raw <= stop:
                i += 1
                continue

            entry_fill = entry_raw * (1.0 + friction_side)
            risk_per_sh = max(entry_fill - stop, entry_fill * 0.002)
            exit_bar = min(i + 1 + max_hold_bars, n - 1)
            exit_raw = float(df["Close"].iloc[exit_bar])
            reason = "Time Stop"

            for j in range(i + 1, exit_bar + 1):
                bar_low = float(df["Low"].iloc[j])
                bar_high = float(df["High"].iloc[j])
                if bar_low <= stop:
                    exit_bar = j
                    exit_raw = stop
                    reason = "Stop Loss"
                    break
                if bar_high >= target:
                    exit_bar = j
                    exit_raw = target
                    reason = "Target 1"
                    break

            exit_fill = exit_raw * (1.0 - friction_side)
            pnl_pct = (exit_fill - entry_fill) / entry_fill
            r_mult = (exit_fill - entry_fill) / risk_per_sh
            trades.append(SimulatedTrade(
                symbol=sym,
                setup_name=setup_name,
                entry_date=str(df.index[i + 1])[:10],
                exit_date=str(df.index[exit_bar])[:10],
                entry_price=round(entry_fill, 2),
                exit_price=round(exit_fill, 2),
                stop_price=round(stop, 2),
                target_price=round(target, 2),
                pnl_pct=round(pnl_pct * 100.0, 2),
                r_multiple=round(r_mult, 2),
                exit_reason=reason,
            ))
            i = exit_bar + 1

    if not trades:
        return BacktestSummary(setup_name=setup_name, symbols_tested=symbols_tested)

    pnls = np.array([t.pnl_pct / 100.0 for t in trades], dtype=float)
    rs = np.array([t.r_multiple for t in trades], dtype=float)
    wins = pnls[pnls > 0]
    losses = pnls[pnls <= 0]
    gross_win = float(wins.sum())
    gross_loss = float(abs(losses.sum()))
    pf = (gross_win / gross_loss) if gross_loss > 0 else (99.9 if gross_win > 0 else 0.0)

    eq = np.cumprod(1.0 + pnls)
    peaks = np.maximum.accumulate(np.concatenate(([1.0], eq)))
    dd = (peaks - np.concatenate(([1.0], eq))) / peaks
    sharpe = float((pnls.mean() / pnls.std(ddof=1)) * np.sqrt(252)) if len(pnls) > 1 and pnls.std(ddof=1) > 0 else 0.0

    return BacktestSummary(
        setup_name=setup_name,
        symbols_tested=symbols_tested,
        trades=trades,
        total_trades=len(trades),
        win_rate_pct=round(float((pnls > 0).mean() * 100.0), 1),
        profit_factor=round(pf, 2),
        expectancy_r=round(float(rs.mean()), 2),
        avg_win_pct=round(float(wins.mean() * 100.0), 2) if len(wins) else 0.0,
        avg_loss_pct=round(float(losses.mean() * 100.0), 2) if len(losses) else 0.0,
        max_drawdown_pct=round(float(dd.max() * 100.0), 2),
        sharpe=round(sharpe, 2),
        equity_curve=[round(float(v), 4) for v in eq],
    )
