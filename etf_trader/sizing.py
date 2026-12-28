"""Volatility & leverage-aware 1% portfolio risk position sizer."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

from .catalog import ETFSpec, get_etf
from .signals import TradeSetup


@dataclass(frozen=True)
class SizedOrder:
    symbol: str
    setup_name: str
    category: str
    leverage: float
    leverage_label: str
    side: str
    qty: int
    half_qty: int
    runner_qty: int
    entry_price: float
    stop_price: float
    target_1: float
    target_2: float
    risk_per_share: float
    dollar_risk: float
    position_value: float
    allocation_pct: float
    max_cap_pct: float
    was_capped: bool
    profit_t1: float
    profit_t2: float
    blended_rr: float
    tif: str = "GTC"


def size_position(
    symbol: str,
    entry_price: float,
    stop_price: float,
    target_1: float,
    target_2: Optional[float] = None,
    account_equity: float = 100_000.0,
    risk_pct: float = 1.0,
    risk_factor: float = 1.0,
    max_alloc_1x_pct: float = 25.0,
    max_alloc_leveraged_pct: float = 15.0,
    setup_name: str = "ETF Swing",
    spec: Optional[ETFSpec] = None,
) -> SizedOrder:
    """Size a long ETF position enforcing dollar risk and notional allocation caps."""
    if account_equity <= 0:
        raise ValueError("account_equity must be positive")
    if entry_price <= 0 or stop_price <= 0 or stop_price >= entry_price:
        raise ValueError("Long sizing requires 0 < stop_price < entry_price")

    meta = spec or get_etf(symbol)
    category = meta.category if meta else "Custom"
    leverage = meta.leverage if meta else 1.0
    lev_label = meta.leverage_label if meta else "1x"
    tight_cap = meta.requires_tight_cap if meta else False
    cap_pct = max_alloc_leveraged_pct if tight_cap else max_alloc_1x_pct

    per_share_risk = round(entry_price - stop_price, 4)
    target_dollar_risk = account_equity * ((risk_pct * risk_factor) / 100.0)
    raw_qty = max(1, int(math.floor(target_dollar_risk / per_share_risk)))
    cap_qty = int(math.floor((account_equity * (cap_pct / 100.0)) / entry_price))
    qty = min(raw_qty, max(1, cap_qty)) if cap_qty > 0 else raw_qty
    was_capped = qty < raw_qty

    half_qty = max(1, qty // 2)
    runner_qty = max(0, qty - half_qty)
    t2 = round(target_2 if target_2 is not None else entry_price + 3.5 * per_share_risk, 2)

    dollar_risk = round(qty * per_share_risk, 2)
    pos_val = round(qty * entry_price, 2)
    alloc_pct = round((pos_val / account_equity) * 100.0, 2)
    p_t1 = round((target_1 - entry_price) * half_qty, 2)
    p_t2 = round((t2 - entry_price) * runner_qty, 2)
    blended_rr = round((p_t1 + p_t2) / dollar_risk, 2) if dollar_risk > 0 else 0.0

    return SizedOrder(
        symbol=symbol.upper(),
        setup_name=setup_name,
        category=category,
        leverage=leverage,
        leverage_label=lev_label,
        side="BUY",
        qty=qty,
        half_qty=half_qty,
        runner_qty=runner_qty,
        entry_price=round(entry_price, 2),
        stop_price=round(stop_price, 2),
        target_1=round(target_1, 2),
        target_2=t2,
        risk_per_share=round(per_share_risk, 2),
        dollar_risk=dollar_risk,
        position_value=pos_val,
        allocation_pct=alloc_pct,
        max_cap_pct=cap_pct,
        was_capped=was_capped,
        profit_t1=p_t1,
        profit_t2=p_t2,
        blended_rr=blended_rr,
    )


def size_from_setup(
    setup: TradeSetup,
    account_equity: float,
    risk_pct: float = 1.0,
    risk_factor: float = 1.0,
    max_alloc_1x_pct: float = 25.0,
    max_alloc_leveraged_pct: float = 15.0,
) -> SizedOrder:
    return size_position(
        symbol=setup.symbol,
        entry_price=setup.entry_price,
        stop_price=setup.stop_price,
        target_1=setup.target_1,
        target_2=setup.target_2,
        account_equity=account_equity,
        risk_pct=risk_pct,
        risk_factor=risk_factor,
        max_alloc_1x_pct=max_alloc_1x_pct,
        max_alloc_leveraged_pct=max_alloc_leveraged_pct,
        setup_name=setup.setup_name,
    )
