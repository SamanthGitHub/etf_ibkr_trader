"""Tests for Interactive Brokers adapter safety gates and mocked TWS socket backend."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

from etf_trader.config import AppConfig
from etf_trader.ibkr import IBKRBroker, _TWSClient
from etf_trader.sizing import size_position


def _order(symbol: str = "SMH", entry: float = 250.0, stop: float = 240.0, t1: float = 270.0):
    return size_position(symbol, entry_price=entry, stop_price=stop, target_1=t1, account_equity=100_000.0)


def test_confirm_before_send_and_live_arm_guard():
    ord_obj = _order()
    sim_broker = IBKRBroker(AppConfig(broker_mode="simulation"))
    blocked = sim_broker.submit_bracket(ord_obj, confirmed=False)
    assert "error" in blocked and "confirmation" in blocked["error"].lower()

    ok = sim_broker.submit_bracket(ord_obj, confirmed=True)
    assert ok["status"] == "accepted" and ok["symbol"] == "SMH"

    live_disarmed = IBKRBroker(AppConfig(broker_mode="ibkr_live", ibkr_port=7496, live_trading_armed=False))
    blocked_live = live_disarmed.submit_bracket(ord_obj, confirmed=True)
    assert "error" in blocked_live and "disarmed" in blocked_live["error"].lower()


def test_spread_and_geometry_validation():
    broker = IBKRBroker(AppConfig(broker_mode="ibkr_paper", max_spread_pct=1.5))
    assert broker.validate_order(_order(), quote={"spread_pct": 2.1}) is not None
    assert broker.validate_order(_order(), quote={"spread_pct": 0.04}) is None


def test_tws_client_delayed_quote_fallback_and_bracket_transmit():
    client = _TWSClient("127.0.0.1", 7497, 21, "DU999999", mkt_data_type=1)
    fake_ib = MagicMock()
    fake_ib.isConnected.return_value = True
    fake_ib.managedAccounts.return_value = ["DU999999"]

    async def _qualify(c):
        return [c]

    fake_ib.qualifyContractsAsync.side_effect = _qualify
    calls = {"n": 0}

    async def _tickers(*_c):
        calls["n"] += 1
        if calls["n"] == 1:
            return [SimpleNamespace(bid=float("nan"), ask=float("nan"), last=float("nan"), close=float("nan"))]
        return [SimpleNamespace(bid=249.95, ask=250.05, last=250.00, close=249.50)]

    fake_ib.reqTickersAsync.side_effect = _tickers
    fake_ib.bracketOrder.return_value = SimpleNamespace(
        parent=SimpleNamespace(orderId=11),
        takeProfit=SimpleNamespace(orderId=12),
        stopLoss=SimpleNamespace(orderId=13),
    )
    fake_ib.placeOrder.return_value = SimpleNamespace(orderStatus=SimpleNamespace(status="PreSubmitted"))
    client._ib = fake_ib

    q = client.get_quote("SMH")
    assert q["data_type"] == "DELAYED"
    assert q["last"] == 250.00
    assert fake_ib.reqMarketDataType.call_args_list[-1][0][0] == 3

    res = client.submit_bracket(_order())
    assert res["parent_order_id"] == 11
    assert res["tp_order_id"] == 12
    assert res["sl_order_id"] == 13
    assert fake_ib.placeOrder.call_count == 3
