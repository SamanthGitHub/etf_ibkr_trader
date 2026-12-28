"""ACID SQLite trade repository and empirical attribution metrics."""

from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_DB_PATH = Path(".data/etf_trader.db")

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    symbol TEXT NOT NULL,
    category TEXT DEFAULT '',
    leverage REAL DEFAULT 1.0,
    setup_name TEXT NOT NULL,
    broker TEXT NOT NULL DEFAULT 'simulation',
    broker_order_id TEXT,
    tp_order_id TEXT,
    sl_order_id TEXT,
    side TEXT NOT NULL DEFAULT 'BUY',
    entry_price REAL NOT NULL,
    stop_price REAL NOT NULL,
    initial_stop_price REAL NOT NULL,
    target_1 REAL NOT NULL,
    target_2 REAL NOT NULL,
    qty INTEGER NOT NULL,
    initial_qty INTEGER NOT NULL,
    initial_dollar_risk REAL NOT NULL,
    stage TEXT NOT NULL DEFAULT 'OPEN_FULL',   -- PENDING_FILL | OPEN_FULL | SCALED_50_PCT | CLOSED
    status TEXT NOT NULL DEFAULT 'open',       -- open | closed
    entry_date TEXT NOT NULL,
    partial_exit_price REAL,
    partial_exit_qty INTEGER DEFAULT 0,
    partial_pnl REAL DEFAULT 0.0,
    exit_price REAL,
    exit_date TEXT,
    pnl REAL DEFAULT 0.0,
    pnl_pct REAL DEFAULT 0.0,
    r_multiple REAL DEFAULT 0.0,
    exit_reason TEXT DEFAULT '',
    notes TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_trades_status ON trades(status);
CREATE INDEX IF NOT EXISTS idx_trades_symbol ON trades(symbol);
"""


def _connect(db_path: Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA_SQL)
    return conn


def list_trades(db_path: Path = DEFAULT_DB_PATH, status: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = _connect(db_path)
    try:
        if status:
            rows = conn.execute("SELECT * FROM trades WHERE status = ? ORDER BY id ASC", (status,)).fetchall()
        else:
            rows = conn.execute("SELECT * FROM trades ORDER BY id ASC").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def insert_trade(
    symbol: str,
    entry_price: float,
    stop_price: float,
    target_1: float,
    target_2: float,
    qty: int,
    setup_name: str = "ETF Swing",
    category: str = "",
    leverage: float = 1.0,
    broker: str = "simulation",
    broker_order_id: Optional[str] = None,
    tp_order_id: Optional[str] = None,
    sl_order_id: Optional[str] = None,
    stage: str = "OPEN_FULL",
    notes: str = "",
    db_path: Path = DEFAULT_DB_PATH,
) -> int:
    risk_per_sh = max(abs(entry_price - stop_price), entry_price * 0.002)
    dollar_risk = round(risk_per_sh * qty, 2)
    conn = _connect(db_path)
    try:
        with conn:
            cur = conn.execute(
                """
                INSERT INTO trades (
                    symbol, category, leverage, setup_name, broker,
                    broker_order_id, tp_order_id, sl_order_id, side,
                    entry_price, stop_price, initial_stop_price, target_1, target_2,
                    qty, initial_qty, initial_dollar_risk, stage, status, entry_date, notes
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'BUY', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?, ?)
                """,
                (
                    symbol.upper(), category, float(leverage), setup_name, broker,
                    str(broker_order_id) if broker_order_id is not None else None,
                    str(tp_order_id) if tp_order_id is not None else None,
                    str(sl_order_id) if sl_order_id is not None else None,
                    round(entry_price, 2), round(stop_price, 2), round(stop_price, 2),
                    round(target_1, 2), round(target_2, 2),
                    int(qty), int(qty), dollar_risk, stage,
                    datetime.now().isoformat(timespec="seconds"), notes,
                ),
            )
            return int(cur.lastrowid or 0)
    finally:
        conn.close()


def mark_filled(trade_id: int, fill_price: float, qty: int, db_path: Path = DEFAULT_DB_PATH) -> None:
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute(
                """
                UPDATE trades
                SET stage = 'OPEN_FULL',
                    entry_price = ?,
                    qty = ?,
                    notes = TRIM(notes || ' | Filled @ $' || PRINTF('%.2f', ?))
                WHERE id = ?
                """,
                (round(fill_price, 2), int(qty), round(fill_price, 2), int(trade_id)),
            )
    finally:
        conn.close()


def scale_out_half(trade_id: int, exit_price: float, db_path: Path = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    """Sell 50% at Target 1 and advance stop-loss to Breakeven."""
    conn = _connect(db_path)
    try:
        with conn:
            row = conn.execute("SELECT * FROM trades WHERE id = ? AND status = 'open'", (int(trade_id),)).fetchone()
            if not row:
                return None
            t = dict(row)
            half_qty = max(1, int(t["qty"]) // 2)
            rem_qty = max(0, int(t["qty"]) - half_qty)
            part_pnl = round((exit_price - float(t["entry_price"])) * half_qty, 2)
            conn.execute(
                """
                UPDATE trades
                SET stage = 'SCALED_50_PCT',
                    qty = ?,
                    stop_price = entry_price,
                    partial_exit_price = ?,
                    partial_exit_qty = ?,
                    partial_pnl = ?,
                    notes = TRIM(notes || ' | T1 scaled ' || ? || ' @ $' || PRINTF('%.2f', ?))
                WHERE id = ?
                """,
                (rem_qty, round(exit_price, 2), half_qty, part_pnl, half_qty, round(exit_price, 2), int(trade_id)),
            )
            return {"trade_id": trade_id, "half_qty": half_qty, "remaining_qty": rem_qty, "partial_pnl": part_pnl, "new_stop": t["entry_price"]}
    finally:
        conn.close()


def close_trade(trade_id: int, exit_price: float, reason: str = "Manual Exit", db_path: Path = DEFAULT_DB_PATH) -> Optional[Dict[str, Any]]:
    conn = _connect(db_path)
    try:
        with conn:
            row = conn.execute("SELECT * FROM trades WHERE id = ? AND status = 'open'", (int(trade_id),)).fetchone()
            if not row:
                return None
            t = dict(row)
            entry_p = float(t["entry_price"])
            rem_qty = int(t["qty"])
            init_qty = max(1, int(t["initial_qty"]))
            part_pnl = float(t.get("partial_pnl") or 0.0)
            init_risk = float(t.get("initial_dollar_risk") or 1.0)
            total_pnl = round(part_pnl + (exit_price - entry_p) * rem_qty, 2)
            r_mult = round(total_pnl / init_risk, 2) if init_risk > 0 else 0.0
            pnl_pct = round((total_pnl / (entry_p * init_qty)) * 100.0, 2) if entry_p > 0 else 0.0
            conn.execute(
                """
                UPDATE trades
                SET stage = 'CLOSED',
                    status = 'closed',
                    exit_price = ?,
                    exit_date = ?,
                    pnl = ?,
                    pnl_pct = ?,
                    r_multiple = ?,
                    exit_reason = ?
                WHERE id = ?
                """,
                (round(exit_price, 2), datetime.now().isoformat(timespec="seconds"), total_pnl, pnl_pct, r_mult, reason, int(trade_id)),
            )
            return {"trade_id": trade_id, "pnl": total_pnl, "r_multiple": r_mult, "reason": reason}
    finally:
        conn.close()


def clear_all_trades(db_path: Path = DEFAULT_DB_PATH) -> None:
    conn = _connect(db_path)
    try:
        with conn:
            conn.execute("DELETE FROM trades")
    finally:
        conn.close()


def compute_metrics(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    closed = [t for t in trades if t.get("status") == "closed"]
    if not closed:
        return {
            "total_closed": 0, "wins": 0, "losses": 0, "win_rate": 0.0,
            "total_pnl": 0.0, "profit_factor": 0.0, "avg_win": 0.0,
            "avg_loss": 0.0, "expectancy_usd": 0.0, "avg_r": 0.0,
        }
    wins = [t for t in closed if float(t.get("pnl") or 0.0) > 0]
    losses = [t for t in closed if float(t.get("pnl") or 0.0) <= 0]
    gross_win = sum(float(t["pnl"]) for t in wins)
    gross_loss = abs(sum(float(t["pnl"]) for t in losses))
    pf = (gross_win / gross_loss) if gross_loss > 0 else (99.9 if gross_win > 0 else 0.0)
    total_pnl = sum(float(t.get("pnl") or 0.0) for t in closed)
    return {
        "total_closed": len(closed),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round((len(wins) / len(closed)) * 100.0, 1),
        "total_pnl": round(total_pnl, 2),
        "profit_factor": round(pf, 2),
        "avg_win": round(gross_win / len(wins), 2) if wins else 0.0,
        "avg_loss": round(gross_loss / len(losses), 2) if losses else 0.0,
        "expectancy_usd": round(total_pnl / len(closed), 2),
        "avg_r": round(sum(float(t.get("r_multiple") or 0.0) for t in closed) / len(closed), 2),
    }


def compute_attribution(trades: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    closed = [t for t in trades if t.get("status") == "closed"]
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for t in closed:
        groups.setdefault(t.get("setup_name") or "ETF Swing", []).append(t)
    rows: List[Dict[str, Any]] = []
    for setup, items in groups.items():
        m = compute_metrics(items)
        rows.append({
            "Setup": setup,
            "Trades": m["total_closed"],
            "Win Rate %": m["win_rate"],
            "Total P&L ($)": m["total_pnl"],
            "Profit Factor": m["profit_factor"],
            "Avg R": m["avg_r"],
        })
    rows.sort(key=lambda r: r["Total P&L ($)"], reverse=True)
    return rows
