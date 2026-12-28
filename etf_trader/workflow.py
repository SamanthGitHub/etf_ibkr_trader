"""Unified end-of-day ETF swing workflow orchestrator."""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence

from .alerts import format_daily_report, send_discord_webhook
from .catalog import list_symbols
from .config import AppConfig
from .ibkr import IBKRBroker
from .market_data import fetch_bars, fetch_many_bars
from .portfolio import evaluate_lifecycle, reconcile_positions
from .regime import evaluate_regime
from .signals import scan_universe
from .sizing import SizedOrder, size_from_setup
from .storage import insert_trade, list_trades


def run_daily_workflow(
    config: AppConfig,
    broker: Optional[IBKRBroker] = None,
    categories: Optional[Sequence[str]] = None,
    dry_run: bool = False,
    min_score: float = 55.0,
    max_new_orders: int = 3,
    confirm_callback: Optional[Callable[[List[SizedOrder], Dict[str, Any]], bool]] = None,
    auto_confirm: bool = False,
) -> Dict[str, Any]:
    """Run Regime -> IBKR Sync -> Lifecycle -> ETF Scan -> Size -> Confirm -> Dispatch."""
    active_broker = broker or IBKRBroker(config)

    # 1. Macro Regime
    spy_df = fetch_bars("SPY", days=320, cache_dir=config.cache_dir)
    vix_df = fetch_bars("^VIX", days=60, cache_dir=config.cache_dir)
    vix_val = float(vix_df["Close"].iloc[-1]) if not vix_df.empty else None
    regime = evaluate_regime(
        spy_df["Close"].to_numpy(dtype=float) if not spy_df.empty else [],
        vix=vix_val,
        caution_factor=config.caution_risk_factor,
    )

    # 2. Account & Sync
    account = active_broker.get_account()
    live_connected = bool(account.get("connected"))
    equity = config.default_equity
    if live_connected and account.get("equity"):
        try:
            eq_num = float(account["equity"])
            if eq_num > 0:
                equity = eq_num
        except (TypeError, ValueError):
            pass

    sync_messages = reconcile_positions(active_broker, db_path=config.db_path) if live_connected else []
    lifecycle_messages = evaluate_lifecycle(
        broker=active_broker if live_connected else None,
        db_path=config.db_path,
        cache_dir=config.cache_dir,
    )

    # 3. Scan & Size
    open_trades = list_trades(db_path=config.db_path, status="open")
    open_syms = {t["symbol"].upper() for t in open_trades}
    slots = max(0, config.max_open_positions - len(open_trades))

    staged_orders: List[SizedOrder] = []
    if slots > 0:
        symbols = list_symbols(categories=categories, tradable_only=True)
        if "SPY" not in symbols:
            symbols = ["SPY"] + symbols
        bars = fetch_many_bars(symbols, days=320, cache_dir=config.cache_dir)
        signals = [s for s in scan_universe(bars, regime_status=regime.status, min_score=min_score) if s.symbol not in open_syms]

        for sig in signals[:min(slots, max_new_orders)]:
            ord_obj = size_from_setup(
                sig,
                account_equity=equity,
                risk_pct=config.risk_per_trade_pct,
                risk_factor=regime.risk_factor,
                max_alloc_1x_pct=config.max_alloc_1x_pct,
                max_alloc_leveraged_pct=config.max_alloc_leveraged_pct,
            )
            staged_orders.append(ord_obj)

    # 4. Confirm-Before-Send Gate
    should_send = False
    if staged_orders and not dry_run:
        if confirm_callback is not None:
            should_send = bool(confirm_callback(staged_orders, account))
        elif auto_confirm:
            should_send = True

    tx_results: List[Dict[str, Any]] = []
    if should_send and not dry_run:
        for ord_obj in staged_orders:
            q = active_broker.get_quote(ord_obj.symbol) if live_connected else None
            res = active_broker.submit_bracket(ord_obj, confirmed=True, quote=q)
            res_copy = dict(res)
            res_copy["symbol"] = ord_obj.symbol
            tx_results.append(res_copy)
            if "error" not in res:
                insert_trade(
                    symbol=ord_obj.symbol,
                    entry_price=ord_obj.entry_price,
                    stop_price=ord_obj.stop_price,
                    target_1=ord_obj.target_1,
                    target_2=ord_obj.target_2,
                    qty=ord_obj.qty,
                    setup_name=ord_obj.setup_name,
                    category=ord_obj.category,
                    leverage=ord_obj.leverage,
                    broker=config.broker_mode,
                    broker_order_id=res.get("id"),
                    tp_order_id=res.get("tp_order_id"),
                    sl_order_id=res.get("sl_order_id"),
                    stage="OPEN_FULL" if active_broker.is_simulation else "PENDING_FILL",
                    db_path=config.db_path,
                )

    report = format_daily_report(
        regime=regime,
        account=account,
        sync_messages=sync_messages,
        lifecycle_messages=lifecycle_messages,
        orders=staged_orders,
        tx_results=tx_results,
    )
    if not dry_run and config.discord_webhook_url:
        send_discord_webhook(config.discord_webhook_url, report)

    return {
        "regime": regime,
        "account": account,
        "sync_messages": sync_messages,
        "lifecycle_messages": lifecycle_messages,
        "orders": staged_orders,
        "tx_results": tx_results,
        "report": report,
    }
