"""Macro market regime gate driven by SPY moving averages and VIX volatility."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence

import numpy as np


@dataclass(frozen=True)
class RegimeSnapshot:
    status: str                  # "TRADE" | "CAUTION" | "DEFENSIVE"
    risk_factor: float           # 1.0 | 0.5 | 0.5 (for hedges/havens only in DEFENSIVE)
    score: int                   # 0..100
    spy_price: float
    spy_sma50: float
    spy_sma200: float
    spy_above_200: bool
    sma200_rising: bool
    vix: Optional[float]
    headline: str
    reasons: List[str] = field(default_factory=list)

    @property
    def allows_equity_bull(self) -> bool:
        return self.status != "DEFENSIVE"


def evaluate_regime(
    spy_closes: Sequence[float],
    vix: Optional[float] = None,
    caution_factor: float = 0.5,
) -> RegimeSnapshot:
    """Compute macro regime verdict purely from SPY closes and optional VIX level."""
    c = np.asarray(spy_closes, dtype=float)
    if len(c) < 50:
        return RegimeSnapshot(
            status="CAUTION",
            risk_factor=caution_factor,
            score=50,
            spy_price=float(c[-1]) if len(c) else 0.0,
            spy_sma50=0.0,
            spy_sma200=0.0,
            spy_above_200=False,
            sma200_rising=False,
            vix=vix,
            headline="Insufficient SPY history — defaulting to CAUTION (half size).",
            reasons=["Fewer than 50 daily SPY bars available."],
        )

    price = float(c[-1])
    sma50 = float(np.mean(c[-50:]))
    sma200 = float(np.mean(c[-200:])) if len(c) >= 200 else float(np.mean(c))
    sma200_rising = (
        float(np.mean(c[-200:])) > float(np.mean(c[-220:-20]))
        if len(c) >= 220
        else price >= sma50
    )
    above_200 = price >= sma200
    above_50 = price >= sma50

    score = 50.0
    reasons: List[str] = []

    if above_200:
        score += 20
        reasons.append(f"SPY (${price:.2f}) >= 200-SMA (${sma200:.2f})")
    else:
        score -= 25
        reasons.append(f"SPY (${price:.2f}) < 200-SMA (${sma200:.2f})")

    if sma200_rising:
        score += 10
        reasons.append("200-SMA slope is rising")
    else:
        score -= 10
        reasons.append("200-SMA slope is flat/falling")

    if above_50:
        score += 10
        reasons.append(f"SPY >= 50-SMA (${sma50:.2f})")
    else:
        score -= 10
        reasons.append(f"SPY < 50-SMA (${sma50:.2f})")

    if vix is not None:
        if vix < 16:
            score += 10
        elif vix < 22:
            score += 4
        elif vix < 28:
            score -= 10
        else:
            score -= 25
        reasons.append(f"VIX at {vix:.1f}")

    int_score = int(max(0, min(100, round(score))))
    if not above_200 or (vix is not None and vix >= 28.0):
        return RegimeSnapshot(
            status="DEFENSIVE",
            risk_factor=caution_factor,
            score=int_score,
            spy_price=round(price, 2),
            spy_sma50=round(sma50, 2),
            spy_sma200=round(sma200, 2),
            spy_above_200=above_200,
            sma200_rising=sma200_rising,
            vix=vix,
            headline="DEFENSIVE: Equity-bull ETFs blocked; Safe-Havens & Inverse Hedges allowed.",
            reasons=reasons,
        )
    if not above_50 or not sma200_rising or (vix is not None and vix >= 22.0):
        return RegimeSnapshot(
            status="CAUTION",
            risk_factor=caution_factor,
            score=int_score,
            spy_price=round(price, 2),
            spy_sma50=round(sma50, 2),
            spy_sma200=round(sma200, 2),
            spy_above_200=above_200,
            sma200_rising=sma200_rising,
            vix=vix,
            headline=f"CAUTION: Reduced sizing ({caution_factor * 100:.0f}% of base risk).",
            reasons=reasons,
        )
    return RegimeSnapshot(
        status="TRADE",
        risk_factor=1.0,
        score=int_score,
        spy_price=round(price, 2),
        spy_sma50=round(sma50, 2),
        spy_sma200=round(sma200, 2),
        spy_above_200=above_200,
        sma200_rising=sma200_rising,
        vix=vix,
        headline="TRADE: Risk-on tape — full 1.0% risk sizing authorized.",
        reasons=reasons,
    )
