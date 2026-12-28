"""Tests for SQLite trade repository and IBKR position reconciliation."""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest.mock import MagicMock

from etf_trader.portfolio import reconcile_positions
from etf_trader.storage import (
    close_trade,
    compute_attribution,
    compute_metrics,
    insert_trade,
    list_trades,
    scale_out_half,
)


def test_sqlite_lifecycle_and_attribution():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "test.db"
        tid = insert_trade(
            symbol="GLD", entry_price=240.0, stop_price=235.0,
            target_1=250.0, target_2=257.5, qty=20,
            setup_name="20-EMA Pullback", category="Commodities",
            broker="simulation", db_path=db,
        )
        assert tid == 1
        scaled = scale_out_half(tid, 250.0, db_path=db)
        assert scaled is not None and scaled["partial_pnl"] == 100.0 and scaled["new_stop"] == 240.0

        closed = close_trade(tid, 255.0, reason="10-EMA Trail", db_path=db)
        assert closed is not None and closed["pnl"] == 250.0 and closed["r_multiple"] == 2.5

        all_trades = list_trades(db_path=db)
        m = compute_metrics(all_trades)
        assert m["total_closed"] == 1 and m["win_rate"] == 100.0 and m["total_pnl"] == 250.0
        attr = compute_attribution(all_trades)
        assert attr[0]["Setup"] == "20-EMA Pullback"


def test_reconcile_positions_fills_cancellations_and_untracked():
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "rec.db"
        insert_trade("QQQ", 500.0, 490.0, 520.0, 535.0, 10, broker="ibkr_paper", stage="PENDING_FILL", db_path=db)
        insert_trade("TLT", 90.0, 87.0, 96.0, 100.5, 20, broker="ibkr_paper", stage="PENDING_FILL", db_path=db)

        fake_broker = MagicMock()
        fake_broker.is_simulation = False
        fake_broker.test_connection.return_value = {"connected": True}
        fake_broker.get_positions.return_value = [
            {"symbol": "QQQ", "qty": 10, "avg_cost": 499.75},
            {"symbol": "XLE", "qty": 15, "avg_cost": 92.00},
        ]
        fake_broker.get_open_orders.return_value = [{"symbol": "QQQ"}]

        msgs = reconcile_positions(fake_broker, db_path=db)
        by_sym = {t["symbol"]: t for t in list_trades(db_path=db)}
        assert by_sym["QQQ"]["stage"] == "OPEN_FULL"
        assert by_sym["QQQ"]["entry_price"] == 499.75
        assert by_sym["TLT"]["status"] == "closed"
        assert any("UNTRACKED IBKR POSITION: XLE" in m for m in msgs)
