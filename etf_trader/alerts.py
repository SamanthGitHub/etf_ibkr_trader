"""Clean terminal report formatter and optional Discord webhook notifier."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

import requests

from .regime import RegimeSnapshot
from .sizing import SizedOrder

_ANSI_RESET = "\033[0m"
_ANSI_BOLD = "\033[1m"
_ANSI_GREEN = "\033[92m"
_ANSI_YELLOW = "\033[93m"
_ANSI_RED = "\033[91m"
_ANSI_CYAN = "\033[96m"


def format_daily_report(
    regime: RegimeSnapshot,
    account: Dict[str, Any],
    sync_messages: List[str],
    lifecycle_messages: List[str],
    orders: List[SizedOrder],
    tx_results: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Format a crisp terminal report of the daily ETF workflow."""
    lines: List[str] = []
    lines.append(f"\n{_ANSI_BOLD}{'=' * 70}")
    lines.append("ETF IBKR TRADER — DAILY EXECUTION REPORT")
    lines.append(f"{'=' * 70}{_ANSI_RESET}")

    mode = account.get("mode", "Simulation")
    acct_id = account.get("id", "N/A")
    eq = float(account.get("equity") or 0.0)
    lines.append(f"{_ANSI_CYAN}Broker:{_ANSI_RESET} {mode} | Account: {acct_id} | Equity: ${eq:,.2f}")

    reg_col = _ANSI_GREEN if regime.status == "TRADE" else (_ANSI_YELLOW if regime.status == "CAUTION" else _ANSI_RED)
    lines.append(f"\n{_ANSI_BOLD}1. MACRO REGIME{_ANSI_RESET}")
    lines.append(f"   {reg_col}[{regime.status}]{_ANSI_RESET} Score {regime.score}/100 — {regime.headline}")
    for reason in regime.reasons:
        lines.append(f"   - {reason}")

    lines.append(f"\n{_ANSI_BOLD}2. BROKER SYNC & LIFECYCLE{_ANSI_RESET}")
    if not sync_messages and not lifecycle_messages:
        lines.append("   No active positions or sync events.")
    for msg in sync_messages + lifecycle_messages:
        lines.append(f"   - {msg}")

    lines.append(f"\n{_ANSI_BOLD}3. STAGED ETF ORDERS{_ANSI_RESET}")
    if not orders:
        lines.append("   No ETF setups cleared regime and score thresholds today.")
    else:
        res_by_sym = {r.get("symbol"): r for r in (tx_results or []) if isinstance(r, dict)}
        for idx, ord_obj in enumerate(orders, 1):
            cap_txt = " [CAP]" if ord_obj.was_capped else ""
            lines.append(
                f"   {idx}. BUY {ord_obj.qty} {ord_obj.symbol} "
                f"({ord_obj.setup_name} | {ord_obj.category} | {ord_obj.leverage_label})"
            )
            lines.append(
                f"      LMT ${ord_obj.entry_price:.2f} | STP ${ord_obj.stop_price:.2f} | "
                f"T1 ${ord_obj.target_1:.2f} | T2 ${ord_obj.target_2:.2f}"
            )
            lines.append(
                f"      Cost ${ord_obj.position_value:,.2f} ({ord_obj.allocation_pct:.1f}%{cap_txt}) | "
                f"Risk ${ord_obj.dollar_risk:,.2f} | Blended R:R {ord_obj.blended_rr:.2f}x"
            )
            tx = res_by_sym.get(ord_obj.symbol)
            if tx:
                if "error" in tx:
                    lines.append(f"      Status: {_ANSI_RED}BLOCKED — {tx['error']}{_ANSI_RESET}")
                else:
                    lines.append(f"      Status: {_ANSI_GREEN}TRANSMITTED ID={tx.get('id')} ({tx.get('mode')}){_ANSI_RESET}")
            else:
                lines.append(f"      Status: {_ANSI_YELLOW}[PENDING CONFIRMATION]{_ANSI_RESET}")

    lines.append(f"{_ANSI_BOLD}{'=' * 70}{_ANSI_RESET}\n")
    return "\n".join(lines)


def strip_ansi(text: str) -> str:
    for code in (_ANSI_RESET, _ANSI_BOLD, _ANSI_GREEN, _ANSI_YELLOW, _ANSI_RED, _ANSI_CYAN):
        text = text.replace(code, "")
    return text


def send_discord_webhook(webhook_url: str, message: str) -> bool:
    if not webhook_url:
        return False
    clean = strip_ansi(message)[:1950]
    try:
        resp = requests.post(
            webhook_url,
            data=json.dumps({"content": f"```{clean}```"}),
            headers={"Content-Type": "application/json"},
            timeout=8,
        )
        return resp.ok
    except Exception:
        return False
