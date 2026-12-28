"""Pure-NumPy technical indicators, ETF swing setup detectors, and conviction ranking."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from .catalog import ETFSpec, get_etf, regime_allows, relative_strength_pct


@dataclass
class TradeSetup:
    symbol: str
    setup_name: str               # Squeeze Breakout | 20-EMA Pullback | RSI(2) Dip Reversion
    score: float                  # 0..100 composite conviction score
    current_price: float
    entry_price: float
    stop_price: float
    target_1: float               # +2.0R (scale 50% & stop -> breakeven)
    target_2: float               # +3.5R (trail runner on 10-EMA)
    rr_target_1: float
    rr_target_2: float
    category: str
    leverage: float
    leverage_label: str
    regime_role: str
    requires_tight_cap: bool
    rs_vs_spy: Optional[float]
    volume_ratio: float
    atr: float
    rsi14: float
    score_breakdown: Dict[str, float] = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)


def ema(values: np.ndarray, span: int) -> np.ndarray:
    alpha = 2.0 / (span + 1.0)
    out = np.empty_like(values, dtype=float)
    out[0] = float(values[0])
    for i in range(1, len(values)):
        out[i] = alpha * float(values[i]) + (1.0 - alpha) * out[i - 1]
    return out


def rsi_wilder(closes: np.ndarray, period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0
    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_g = float(np.mean(gains[:period]))
    avg_l = float(np.mean(losses[:period]))
    for g, l in zip(gains[period:], losses[period:]):
        avg_g = (avg_g * (period - 1) + float(g)) / period
        avg_l = (avg_l * (period - 1) + float(l)) / period
    if avg_l <= 0:
        return 100.0 if avg_g > 0 else 50.0
    rs = avg_g / avg_l
    return 100.0 - (100.0 / (1.0 + rs))


def atr_value(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> float:
    if len(closes) < 2:
        return 0.0
    tr = np.maximum(
        highs[1:] - lows[1:],
        np.maximum(np.abs(highs[1:] - closes[:-1]), np.abs(lows[1:] - closes[:-1])),
    )
    window = tr[-period:] if len(tr) >= period else tr
    return float(np.mean(window))


def bb_width_series(closes: np.ndarray, window: int = 20) -> np.ndarray:
    if len(closes) < window:
        return np.array([])
    widths = []
    for i in range(window, len(closes) + 1):
        sl = closes[i - window:i]
        mid = float(np.mean(sl))
        std = float(np.std(sl))
        widths.append((4.0 * std / mid) if mid > 0 else 0.0)
    return np.asarray(widths, dtype=float)


def _volume_ratio(vols: np.ndarray, recent: int = 3, base: int = 20) -> float:
    if len(vols) < base:
        return 1.0
    base_avg = float(np.mean(vols[-base:]))
    rec_avg = float(np.mean(vols[-recent:]))
    return (rec_avg / base_avg) if base_avg > 0 else 1.0


def _score_candidate(
    setup_base: float,
    closes: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    vols: np.ndarray,
    rs_vs_spy: Optional[float],
) -> tuple[float, Dict[str, float]]:
    # 1. Setup structure (35%)
    s_setup = float(np.clip(setup_base, 20.0, 98.0))

    # 2. Volume / accumulation close (25%)
    vr = _volume_ratio(vols, recent=1, base=20)
    rng = float(highs[-1] - lows[-1])
    close_pos = float((closes[-1] - lows[-1]) / rng) if rng > 0 else 0.5
    s_vol = float(np.clip(np.clip((vr - 0.8) / 1.4, 0.0, 1.0) * 55.0 + close_pos * 45.0, 20.0, 98.0))

    # 3. Relative strength vs SPY (20%)
    s_rs = float(np.clip(60.0 + (rs_vs_spy or 0.0) * 5.0, 20.0, 98.0))

    # 4. Trend alignment (20%)
    e20 = float(ema(closes, 20)[-1])
    s50 = float(np.mean(closes[-50:])) if len(closes) >= 50 else e20
    s_trend = 90.0 if closes[-1] > e20 > s50 else (72.0 if closes[-1] > e20 else 45.0)

    total = round(0.35 * s_setup + 0.25 * s_vol + 0.20 * s_rs + 0.20 * s_trend, 1)
    breakdown = {
        "setup": round(s_setup, 1),
        "volume": round(s_vol, 1),
        "rel_strength": round(s_rs, 1),
        "trend": round(s_trend, 1),
    }
    return total, breakdown


def _build_setup_object(
    spec: ETFSpec,
    setup_name: str,
    setup_base: float,
    entry: float,
    stop: float,
    closes: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    vols: np.ndarray,
    rs_vs_spy: Optional[float],
    reasons: List[str],
    rr1: float = 2.0,
    rr2: float = 3.5,
) -> Optional[TradeSetup]:
    risk = round(entry - stop, 2)
    if entry <= 0 or risk <= 0 or (risk / entry) > 0.10:
        return None
    t1 = round(entry + rr1 * risk, 2)
    t2 = round(entry + rr2 * risk, 2)
    score, breakdown = _score_candidate(setup_base, closes, highs, lows, vols, rs_vs_spy)
    tags = [spec.category, spec.leverage_label]
    if spec.requires_tight_cap:
        tags.append("15% CAP")
    if spec.regime_role == "inverse_hedge":
        tags.append("INVERSE HEDGE")
    elif spec.regime_role == "defensive_haven":
        tags.append("SAFE HAVEN")

    return TradeSetup(
        symbol=spec.symbol,
        setup_name=setup_name,
        score=score,
        current_price=round(float(closes[-1]), 2),
        entry_price=round(entry, 2),
        stop_price=round(stop, 2),
        target_1=t1,
        target_2=t2,
        rr_target_1=rr1,
        rr_target_2=rr2,
        category=spec.category,
        leverage=spec.leverage,
        leverage_label=spec.leverage_label,
        regime_role=spec.regime_role,
        requires_tight_cap=spec.requires_tight_cap,
        rs_vs_spy=rs_vs_spy,
        volume_ratio=round(_volume_ratio(vols, recent=1, base=20), 2),
        atr=round(atr_value(highs, lows, closes), 2),
        rsi14=round(rsi_wilder(closes, 14), 1),
        score_breakdown=breakdown,
        reasons=reasons,
        tags=tags,
    )


def detect_squeeze_breakout(
    df: pd.DataFrame,
    spec: ETFSpec,
    rs_vs_spy: Optional[float] = None,
) -> Optional[TradeSetup]:
    """Volatility contraction squeeze + pivot breakout calibrated for ETFs."""
    if len(df) < 60:
        return None
    closes = df["Close"].to_numpy(dtype=float)
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    vols = df["Volume"].to_numpy(dtype=float) if "Volume" in df.columns else np.ones_like(closes)

    price = float(closes[-1])
    e20 = float(ema(closes, 20)[-1])
    s50 = float(np.mean(closes[-50:]))
    if not (price >= e20 and e20 >= s50 * 0.985):
        return None

    widths = bb_width_series(closes, 20)
    if len(widths) < 25:
        return None
    pctile = float((widths < widths[-1]).mean() * 100.0)
    if pctile > 48.0:
        return None

    pivot = float(np.max(highs[-11:-1]))
    base_low = float(np.min(lows[-11:-1]))
    vr = _volume_ratio(vols, recent=1, base=20)
    if not (price >= pivot * 0.992 and vr >= 0.85):
        return None

    atr = atr_value(highs, lows, closes)
    entry = round(max(price, pivot) + 0.02, 2)
    stop = round(max(base_low - 0.1 * atr, entry - 2.0 * atr), 2)
    reasons = [
        f"BB width squeeze ({pctile:.0f}th pctile) above rising 20-EMA & 50-SMA",
        f"Pressing/breaking 10-day pivot ${pivot:.2f} (vol {vr:.2f}x 20D avg)",
    ]
    if rs_vs_spy is not None:
        reasons.append(f"20D Relative Strength vs SPY: {rs_vs_spy:+.1f}%")

    base_score = 72.0 + (1.0 - pctile / 48.0) * 18.0
    return _build_setup_object(spec, "Squeeze Breakout", base_score, entry, stop, closes, highs, lows, vols, rs_vs_spy, reasons)


def detect_ema20_pullback(
    df: pd.DataFrame,
    spec: ETFSpec,
    rs_vs_spy: Optional[float] = None,
) -> Optional[TradeSetup]:
    """Orderly pullback to rising 20-EMA with bullish upper-half close."""
    if len(df) < 60:
        return None
    closes = df["Close"].to_numpy(dtype=float)
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    vols = df["Volume"].to_numpy(dtype=float) if "Volume" in df.columns else np.ones_like(closes)

    ema20_arr = ema(closes, 20)
    ema20 = float(ema20_arr[-1])
    ema20_prev = float(ema20_arr[-6])
    s50 = float(np.mean(closes[-50:]))
    if not (ema20 >= s50 * 0.99 and ema20 > ema20_prev):
        return None

    low_3d = float(np.min(lows[-3:]))
    if low_3d > ema20 * 1.018 or low_3d < ema20 * 0.965:
        return None

    rng = float(highs[-1] - lows[-1])
    close_pos = float((closes[-1] - lows[-1]) / rng) if rng > 0 else 0.5
    if closes[-1] < ema20 * 0.995 or close_pos < 0.45:
        return None

    rsi = rsi_wilder(closes, 14)
    if not (35.0 <= rsi <= 62.0):
        return None

    entry = round(float(highs[-1]) + 0.02, 2)
    stop = round(low_3d - 0.05, 2)
    reasons = [
        f"Controlled test of rising 20-EMA (${ema20:.2f}) holding trend",
        f"Upper-range close ({close_pos * 100:.0f}% of bar), RSI(14)={rsi:.0f}",
    ]
    if rs_vs_spy is not None:
        reasons.append(f"20D Relative Strength vs SPY: {rs_vs_spy:+.1f}%")

    base_score = 74.0 + (8.0 if close_pos >= 0.65 else 0.0)
    return _build_setup_object(spec, "20-EMA Pullback", base_score, entry, stop, closes, highs, lows, vols, rs_vs_spy, reasons)


def detect_rsi2_dip(
    df: pd.DataFrame,
    spec: ETFSpec,
    rs_vs_spy: Optional[float] = None,
) -> Optional[TradeSetup]:
    """Short-term mean-reversion dip inside an intact long-term uptrend (Price > 200-SMA)."""
    if len(df) < 100:
        return None
    closes = df["Close"].to_numpy(dtype=float)
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    vols = df["Volume"].to_numpy(dtype=float) if "Volume" in df.columns else np.ones_like(closes)

    price = float(closes[-1])
    s200 = float(np.mean(closes[-200:])) if len(closes) >= 200 else float(np.mean(closes))
    e5 = float(ema(closes, 5)[-1])
    rsi2 = rsi_wilder(closes, 2)
    if not (price > s200 and price < e5 and rsi2 < 12.0):
        return None

    atr = atr_value(highs, lows, closes)
    entry = round(price + 0.02, 2)
    stop = round(price - max(1.5 * atr, price * 0.02), 2)
    reasons = [
        f"Oversold RSI(2)={rsi2:.1f} pullback below 5-EMA (${e5:.2f})",
        f"Long-term uptrend intact above 200-SMA (${s200:.2f})",
    ]
    base_score = 68.0 + (12.0 - rsi2) * 1.2
    return _build_setup_object(spec, "RSI(2) Dip Reversion", base_score, entry, stop, closes, highs, lows, vols, rs_vs_spy, reasons, rr1=1.5, rr2=2.5)


SETUP_DETECTORS = {
    "Squeeze Breakout": detect_squeeze_breakout,
    "20-EMA Pullback": detect_ema20_pullback,
    "RSI(2) Dip Reversion": detect_rsi2_dip,
}


def detect_all_for_symbol(
    symbol: str,
    df: pd.DataFrame,
    spy_closes: Optional[Sequence[float]] = None,
) -> List[TradeSetup]:
    spec = get_etf(symbol)
    if spec is None:
        spec = ETFSpec(symbol=symbol.upper(), name=symbol.upper(), category="Custom")
    rs = relative_strength_pct(df["Close"].to_numpy(dtype=float), spy_closes, 20) if (spy_closes is not None and symbol.upper() != "SPY") else None
    hits: List[TradeSetup] = []
    for fn in SETUP_DETECTORS.values():
        hit = fn(df, spec, rs_vs_spy=rs)
        if hit is not None:
            hits.append(hit)
    hits.sort(key=lambda h: h.score, reverse=True)
    return hits


def scan_universe(
    bars_by_symbol: Dict[str, pd.DataFrame],
    regime_status: str = "TRADE",
    min_score: float = 55.0,
) -> List[TradeSetup]:
    """Scan loaded ETF bar frames, apply regime-role gating, and rank highest conviction first."""
    spy_df = bars_by_symbol.get("SPY")
    spy_closes = spy_df["Close"].to_numpy(dtype=float) if (spy_df is not None and not spy_df.empty) else None

    best_hits: List[TradeSetup] = []
    for sym, df in bars_by_symbol.items():
        if df.empty or len(df) < 60:
            continue
        spec = get_etf(sym)
        if spec is None or not spec.tradable:
            continue
        if not regime_allows(spec.regime_role, regime_status):
            continue
        hits = detect_all_for_symbol(sym, df, spy_closes=spy_closes)
        if hits and hits[0].score >= min_score:
            best_hits.append(hits[0])

    best_hits.sort(key=lambda h: h.score, reverse=True)
    return best_hits
