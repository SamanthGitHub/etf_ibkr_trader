"""Interactive Brokers (IBKR) live connectivity and execution adapter.

Transports supported:
1. ``tws``   — TWS Desktop / IB Gateway socket API via ``ib_async`` inside a dedicated
               background asyncio daemon thread (safe for Streamlit and CLI).
2. ``cpapi`` — Client Portal Web Gateway REST API (``https://localhost:5000/v1/api``).
3. ``simulation`` — Local offline paper ledger (`.data/sim_orders.json`) with zero network calls.
"""

from __future__ import annotations

import asyncio
import logging
import math
import threading
import time
import urllib.parse
from concurrent.futures import Future
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .config import AppConfig
from .sizing import SizedOrder

logger = logging.getLogger(__name__)

_SIM_LEDGER_PATH = Path(".data/sim_orders.json")


def _positive_float(val: Any) -> Optional[float]:
    try:
        num = float(val)
        return None if (math.isnan(num) or math.isinf(num) or num <= 0) else num
    except (TypeError, ValueError):
        return None


def _is_loopback(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
        return host in {"localhost", "127.0.0.1", "::1"}
    except Exception:
        return False


class _LoopThread:
    """Dedicated daemon asyncio loop thread isolating ib_async from Tornado/Streamlit."""

    def __init__(self) -> None:
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._guard = threading.Lock()
        self._ready = threading.Event()

    def _start(self) -> asyncio.AbstractEventLoop:
        with self._guard:
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            self._ready.clear()

            def _main() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                self._loop = loop
                self._ready.set()
                loop.run_forever()

            self._thread = threading.Thread(target=_main, name="IBKRLoopThread", daemon=True)
            self._thread.start()
        self._ready.wait(timeout=5.0)
        assert self._loop is not None
        return self._loop

    def run(self, coro: Any, timeout: float = 15.0) -> Any:
        fut: Future = asyncio.run_coroutine_threadsafe(coro, self._start())
        return fut.result(timeout=timeout)


class _TWSClient:
    """Socket backend wrapping ``ib_async.IB``."""

    def __init__(self, host: str, port: int, client_id: int, account_id: str, mkt_data_type: int) -> None:
        self.host = host
        self.port = int(port)
        self.client_id = int(client_id)
        self.account_id = account_id.strip()
        self.mkt_data_type = int(mkt_data_type)
        self._loop = _LoopThread()
        self._lock = threading.RLock()
        self._ib: Any = None

    def _instance(self) -> Any:
        if self._ib is None:
            import ib_async
            self._ib = ib_async.IB()
        return self._ib

    async def _ensure(self) -> Any:
        ib = self._instance()
        if ib.isConnected():
            return ib
        await ib.connectAsync(self.host, self.port, clientId=self.client_id, timeout=6.0)
        ib.reqMarketDataType(self.mkt_data_type)
        if not self.account_id:
            accts = ib.managedAccounts() or []
            if accts:
                self.account_id = str(accts[0]).strip()
        return ib

    def _is_paper(self, acct_id: str) -> bool:
        return str(acct_id).startswith("D") or self.port in (7497, 4002)

    def disconnect(self) -> None:
        with self._lock:
            if self._ib is not None and self._ib.isConnected():
                async def _close() -> None:
                    self._ib.disconnect()
                try:
                    self._loop.run(_close(), timeout=5.0)
                except Exception:
                    pass

    def get_account(self) -> Dict[str, Any]:
        with self._lock:
            async def _fetch() -> Dict[str, Any]:
                ib = await self._ensure()
                accts = ib.managedAccounts() or []
                acct = self.account_id or (str(accts[0]) if accts else "")
                summary = await ib.accountSummaryAsync(acct or "All")
                tags = {item.tag: item.value for item in summary if not acct or item.account == acct}
                paper = self._is_paper(acct)
                return {
                    "connected": True,
                    "id": acct or "IBKR-ACCOUNT",
                    "status": "ACTIVE",
                    "currency": "USD",
                    "equity": str(tags.get("NetLiquidation", "0.00")),
                    "cash": str(tags.get("TotalCashValue", tags.get("AvailableFunds", "0.00"))),
                    "buying_power": str(tags.get("BuyingPower", "0.00")),
                    "unrealized_pnl": str(tags.get("UnrealizedPnL", "0.00")),
                    "realized_pnl": str(tags.get("RealizedPnL", "0.00")),
                    "mode": "IBKR Paper (TWS/Gateway)" if paper else "IBKR LIVE (TWS/Gateway)",
                    "is_paper": paper,
                }
            return self._loop.run(_fetch(), timeout=12.0)

    def get_quote(self, symbol: str) -> Dict[str, Any]:
        with self._lock:
            import ib_async

            async def _fetch() -> Dict[str, Any]:
                ib = await self._ensure()
                contract = ib_async.Stock(symbol.upper(), "SMART", "USD")
                qualified = await ib.qualifyContractsAsync(contract)
                target = qualified[0] if qualified else contract

                ib.reqMarketDataType(self.mkt_data_type)
                tickers = await ib.reqTickersAsync(target)
                tk = tickers[0] if tickers else None
                bid = _positive_float(getattr(tk, "bid", None)) if tk else None
                ask = _positive_float(getattr(tk, "ask", None)) if tk else None
                last = _positive_float(getattr(tk, "last", None)) or _positive_float(getattr(tk, "close", None)) if tk else None
                dtype = "REALTIME" if self.mkt_data_type == 1 else "DELAYED"

                if bid is None and ask is None and last is None and self.mkt_data_type == 1:
                    ib.reqMarketDataType(3)
                    tickers = await ib.reqTickersAsync(target)
                    tk = tickers[0] if tickers else None
                    bid = _positive_float(getattr(tk, "bid", None)) if tk else None
                    ask = _positive_float(getattr(tk, "ask", None)) if tk else None
                    last = _positive_float(getattr(tk, "last", None)) or _positive_float(getattr(tk, "close", None)) if tk else None
                    dtype = "DELAYED"

                mid = round((bid + ask) / 2.0, 2) if (bid and ask) else (last or bid or ask)
                spread_pct = round(((ask - bid) / mid) * 100.0, 3) if (bid and ask and mid) else None
                return {
                    "symbol": symbol.upper(),
                    "bid": bid,
                    "ask": ask,
                    "last": last or mid,
                    "mid": mid,
                    "spread_pct": spread_pct,
                    "data_type": dtype,
                    "source": "IBKR TWS/Gateway",
                }
            return self._loop.run(_fetch(), timeout=12.0)

    def get_positions(self) -> List[Dict[str, Any]]:
        with self._lock:
            async def _fetch() -> List[Dict[str, Any]]:
                ib = await self._ensure()
                items = await ib.reqPositionsAsync()
                out: List[Dict[str, Any]] = []
                for p in items:
                    qty = int(float(getattr(p, "position", 0) or 0))
                    if qty == 0:
                        continue
                    acct = str(getattr(p, "account", ""))
                    if self.account_id and acct and acct != self.account_id:
                        continue
                    c = getattr(p, "contract", None)
                    out.append({
                        "symbol": str(getattr(c, "symbol", "")).upper(),
                        "qty": qty,
                        "avg_cost": round(float(getattr(p, "avgCost", 0.0) or 0.0), 4),
                        "account": acct,
                    })
                return out
            return self._loop.run(_fetch(), timeout=10.0)

    def get_open_orders(self) -> List[Dict[str, Any]]:
        with self._lock:
            async def _fetch() -> List[Dict[str, Any]]:
                ib = await self._ensure()
                trades = await ib.reqAllOpenOrdersAsync()
                out: List[Dict[str, Any]] = []
                for tr in trades:
                    c = getattr(tr, "contract", None)
                    o = getattr(tr, "order", None)
                    st = getattr(tr, "orderStatus", None)
                    if not o:
                        continue
                    out.append({
                        "order_id": int(getattr(o, "orderId", 0) or 0),
                        "parent_id": int(getattr(o, "parentId", 0) or 0),
                        "symbol": str(getattr(c, "symbol", "")).upper(),
                        "action": str(getattr(o, "action", "")),
                        "order_type": str(getattr(o, "orderType", "")),
                        "qty": int(float(getattr(o, "totalQuantity", 0) or 0)),
                        "limit_price": _positive_float(getattr(o, "lmtPrice", None)),
                        "stop_price": _positive_float(getattr(o, "auxPrice", None)),
                        "tif": str(getattr(o, "tif", "")),
                        "status": str(getattr(st, "status", "Submitted")),
                    })
                return out
            return self._loop.run(_fetch(), timeout=10.0)

    def submit_bracket(self, order: SizedOrder) -> Dict[str, Any]:
        with self._lock:
            import ib_async

            async def _send() -> Dict[str, Any]:
                ib = await self._ensure()
                contract = ib_async.Stock(order.symbol.upper(), "SMART", "USD")
                qualified = await ib.qualifyContractsAsync(contract)
                target = qualified[0] if qualified else contract

                tif = order.tif.upper() if order.tif.upper() in ("DAY", "GTC") else "GTC"
                bracket = ib.bracketOrder(
                    action=order.side.upper(),
                    quantity=int(order.qty),
                    limitPrice=round(float(order.entry_price), 2),
                    takeProfitPrice=round(float(order.target_1), 2),
                    stopLossPrice=round(float(order.stop_price), 2),
                    tif=tif,
                )
                placed = [ib.placeOrder(target, leg) for leg in (bracket.parent, bracket.takeProfit, bracket.stopLoss)]
                await asyncio.sleep(0.25)
                paper = self._is_paper(self.account_id)
                return {
                    "id": str(bracket.parent.orderId),
                    "parent_order_id": int(bracket.parent.orderId),
                    "tp_order_id": int(bracket.takeProfit.orderId),
                    "sl_order_id": int(bracket.stopLoss.orderId),
                    "symbol": order.symbol.upper(),
                    "qty": int(order.qty),
                    "status": str(getattr(placed[0].orderStatus, "status", "Submitted")),
                    "mode": "IBKR Paper (TWS/Gateway)" if paper else "IBKR LIVE (TWS/Gateway)",
                }
            return self._loop.run(_send(), timeout=15.0)

    def modify_stop(self, sl_order_id: int, symbol: str, qty: int, new_stop: float, tif: str = "GTC") -> Dict[str, Any]:
        with self._lock:
            import ib_async

            async def _mod() -> Dict[str, Any]:
                ib = await self._ensure()
                contract = ib_async.Stock(symbol.upper(), "SMART", "USD")
                qualified = await ib.qualifyContractsAsync(contract)
                target = qualified[0] if qualified else contract
                stop_ord = ib_async.StopOrder("SELL", int(qty), round(float(new_stop), 2), orderId=int(sl_order_id), tif=tif)
                tr = ib.placeOrder(target, stop_ord)
                await asyncio.sleep(0.2)
                return {
                    "order_id": int(sl_order_id),
                    "symbol": symbol.upper(),
                    "new_stop": round(float(new_stop), 2),
                    "status": str(getattr(tr.orderStatus, "status", "Submitted")),
                }
            return self._loop.run(_mod(), timeout=12.0)

    def close_position(self, symbol: str, qty: int, order_type: str = "MKT", limit_price: Optional[float] = None) -> Dict[str, Any]:
        with self._lock:
            import ib_async

            async def _close() -> Dict[str, Any]:
                ib = await self._ensure()
                contract = ib_async.Stock(symbol.upper(), "SMART", "USD")
                qualified = await ib.qualifyContractsAsync(contract)
                target = qualified[0] if qualified else contract
                ord_obj = (
                    ib_async.LimitOrder("SELL", int(qty), round(float(limit_price), 2))
                    if (order_type.upper() == "LMT" and limit_price)
                    else ib_async.MarketOrder("SELL", int(qty))
                )
                tr = ib.placeOrder(target, ord_obj)
                await asyncio.sleep(0.2)
                return {
                    "order_id": int(getattr(tr.order, "orderId", 0) or 0),
                    "symbol": symbol.upper(),
                    "qty": int(qty),
                    "status": str(getattr(tr.orderStatus, "status", "Submitted")),
                }
            return self._loop.run(_close(), timeout=12.0)


class _CPAPIClient:
    """REST client for the local IBKR Client Portal Web Gateway."""

    def __init__(self, base_url: str, account_id: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.account_id = account_id.strip()
        self._verify = not _is_loopback(self.base_url)

    def _call(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Any:
        if not self._verify:
            import urllib3
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
        resp = requests.request(
            method,
            f"{self.base_url}{path}",
            json=payload,
            timeout=8,
            verify=self._verify,
        )
        resp.raise_for_status()
        return resp.json() if resp.content else {}

    def _ensure_auth(self) -> str:
        st = self._call("GET", "/iserver/auth/status")
        if not st.get("authenticated"):
            raise RuntimeError("Client Portal Gateway is not authenticated. Complete browser login first.")
        accts = (self._call("GET", "/iserver/accounts") or {}).get("accounts") or []
        if not self.account_id and accts:
            self.account_id = str(accts[0])
        return self.account_id

    def _conid(self, symbol: str) -> int:
        data = self._call("GET", f"/trsrv/stocks?symbols={symbol.upper()}")
        entries = data.get(symbol.upper()) or []
        if not entries:
            raise ValueError(f"IBKR conid not found for {symbol}")
        contracts = entries[0].get("contracts") or []
        for c in contracts:
            if c.get("isUS"):
                return int(c["conid"])
        return int(contracts[0]["conid"])

    def get_account(self) -> Dict[str, Any]:
        acct = self._ensure_auth()
        summary = self._call("GET", f"/portfolio/{acct}/summary")
        net_liq = summary.get("netliquidation", {}).get("amount", 0.0)
        cash = summary.get("totalcashvalue", {}).get("amount", 0.0)
        bp = summary.get("buyingpower", {}).get("amount", cash)
        paper = str(acct).startswith("D")
        return {
            "connected": True,
            "id": acct,
            "status": "ACTIVE",
            "currency": "USD",
            "equity": str(round(float(net_liq), 2)),
            "cash": str(round(float(cash), 2)),
            "buying_power": str(round(float(bp), 2)),
            "mode": "IBKR Paper (Client Portal)" if paper else "IBKR LIVE (Client Portal)",
            "is_paper": paper,
        }

    def get_quote(self, symbol: str) -> Dict[str, Any]:
        conid = self._conid(symbol)
        snaps = self._call("GET", f"/iserver/marketdata/snapshot?conids={conid}&fields=31,84,86")
        row = snaps[0] if isinstance(snaps, list) and snaps else {}
        bid = _positive_float(str(row.get("84", "")).lstrip("C"))
        ask = _positive_float(str(row.get("86", "")).lstrip("C"))
        last = _positive_float(str(row.get("31", "")).lstrip("C"))
        mid = round((bid + ask) / 2.0, 2) if (bid and ask) else (last or bid or ask)
        spread_pct = round(((ask - bid) / mid) * 100.0, 3) if (bid and ask and mid) else None
        return {
            "symbol": symbol.upper(),
            "bid": bid,
            "ask": ask,
            "last": last or mid,
            "mid": mid,
            "spread_pct": spread_pct,
            "data_type": "CPAPI",
            "source": "IBKR Client Portal",
        }

    def get_positions(self) -> List[Dict[str, Any]]:
        acct = self._ensure_auth()
        rows = self._call("GET", f"/portfolio/{acct}/positions/0") or []
        return [
            {
                "symbol": str(r.get("contractDesc", r.get("ticker", ""))).upper(),
                "qty": int(float(r.get("position", 0) or 0)),
                "avg_cost": round(float(r.get("avgCost", 0.0) or 0.0), 4),
                "account": acct,
            }
            for r in rows
            if int(float(r.get("position", 0) or 0)) != 0
        ]

    def get_open_orders(self) -> List[Dict[str, Any]]:
        orders = (self._call("GET", "/iserver/account/orders") or {}).get("orders") or []
        return [
            {
                "order_id": int(o.get("orderId", 0) or 0),
                "symbol": str(o.get("ticker", "")).upper(),
                "action": str(o.get("side", "")),
                "order_type": str(o.get("orderType", "")),
                "qty": int(float(o.get("totalSize", 0) or 0)),
                "limit_price": _positive_float(o.get("price")),
                "status": str(o.get("status", "")),
            }
            for o in orders
            if str(o.get("status", "")).lower() not in {"filled", "cancelled", "inactive"}
        ]

    def submit_bracket(self, order: SizedOrder) -> Dict[str, Any]:
        acct = self._ensure_auth()
        conid = self._conid(order.symbol)
        coid = f"etf-{int(time.time() * 1000) % 1_000_000}"
        rev = "SELL" if order.side.upper() == "BUY" else "BUY"
        payload = {
            "orders": [
                {"acctId": acct, "conid": conid, "cOID": coid, "orderType": "LMT", "price": round(order.entry_price, 2), "side": order.side.upper(), "tif": order.tif, "quantity": int(order.qty)},
                {"acctId": acct, "conid": conid, "parentId": coid, "orderType": "LMT", "price": round(order.target_1, 2), "side": rev, "tif": order.tif, "quantity": int(order.qty)},
                {"acctId": acct, "conid": conid, "parentId": coid, "orderType": "STP", "auxPrice": round(order.stop_price, 2), "side": rev, "tif": order.tif, "quantity": int(order.qty)},
            ]
        }
        res = self._call("POST", f"/iserver/account/{acct}/orders", payload=payload)
        if isinstance(res, list) and res and res[0].get("id") and res[0].get("message"):
            res = self._call("POST", f"/iserver/reply/{res[0]['id']}", payload={"confirmed": True})
        rec = res[0] if isinstance(res, list) and res else (res if isinstance(res, dict) else {})
        paper = str(acct).startswith("D")
        return {
            "id": str(rec.get("order_id", coid)),
            "symbol": order.symbol.upper(),
            "qty": int(order.qty),
            "status": str(rec.get("order_status", "Submitted")),
            "mode": "IBKR Paper (Client Portal)" if paper else "IBKR LIVE (Client Portal)",
        }

    def disconnect(self) -> None:
        return None


class IBKRBroker:
    """High-level IBKR broker facade with strict confirm-before-send & live-arming safety."""

    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self._client: Any = None

    @property
    def is_simulation(self) -> bool:
        return self.config.is_simulation

    @property
    def is_live_broker(self) -> bool:
        return self.config.is_live_broker

    def _backend(self) -> Any:
        if self.is_simulation:
            return None
        if self._client is None:
            if self.config.ibkr_transport == "cpapi":
                self._client = _CPAPIClient(self.config.ibkr_cpapi_url, self.config.ibkr_account_id)
            else:
                self._client = _TWSClient(
                    host=self.config.ibkr_host,
                    port=self.config.ibkr_port,
                    client_id=self.config.ibkr_client_id,
                    account_id=self.config.ibkr_account_id,
                    mkt_data_type=self.config.ibkr_market_data_type,
                )
        return self._client

    def test_connection(self) -> Dict[str, Any]:
        if self.is_simulation:
            return {
                "connected": False,
                "id": "SIMULATED-PAPER",
                "equity": str(round(self.config.default_equity, 2)),
                "buying_power": str(round(self.config.default_equity * 2.0, 2)),
                "mode": "Simulation (Offline)",
                "message": "Simulation mode active (offline paper ledger).",
            }
        try:
            acct = self._backend().get_account()
            acct["open_positions_count"] = len(self.get_positions())
            acct["message"] = f"Connected to {acct.get('mode')} ({acct.get('id')})"
            return acct
        except Exception as exc:
            logger.warning("IBKR connection failed: %s", exc)
            return {
                "connected": False,
                "mode": f"IBKR Offline ({self.config.ibkr_transport.upper()}:{self.config.ibkr_port})",
                "error": str(exc),
                "message": f"Could not reach IBKR at {self.config.ibkr_host}:{self.config.ibkr_port} — {exc}",
            }

    def get_account(self) -> Dict[str, Any]:
        if self.is_simulation:
            return {
                "connected": False,
                "id": "SIMULATED-PAPER",
                "status": "ACTIVE",
                "equity": str(round(self.config.default_equity, 2)),
                "cash": str(round(self.config.default_equity, 2)),
                "buying_power": str(round(self.config.default_equity * 2.0, 2)),
                "mode": "Simulation (Offline)",
            }
        try:
            return self._backend().get_account()
        except Exception as exc:
            return {"connected": False, "error": str(exc), "mode": "IBKR Connection Error"}

    def get_quote(self, symbol: str) -> Dict[str, Any]:
        sym = symbol.strip().upper()
        if not self.is_simulation:
            try:
                q = self._backend().get_quote(sym)
                if q and (q.get("last") or q.get("bid") or q.get("ask")):
                    return q
            except Exception as exc:
                logger.debug("IBKR quote fallback for %s: %s", sym, exc)
        try:
            import yfinance as yf
            hist = yf.Ticker(sym).history(period="5d", interval="1d")
            if not hist.empty:
                px = round(float(hist["Close"].iloc[-1]), 2)
                return {"symbol": sym, "bid": None, "ask": None, "last": px, "mid": px, "spread_pct": None, "data_type": "DAILY_FALLBACK", "source": "Yahoo Finance"}
        except Exception:
            pass
        return {"symbol": sym, "bid": None, "ask": None, "last": None, "spread_pct": None, "data_type": "UNAVAILABLE", "source": "None"}

    def get_positions(self) -> List[Dict[str, Any]]:
        if self.is_simulation:
            return []
        try:
            return self._backend().get_positions()
        except Exception as exc:
            logger.warning("IBKR positions fetch failed: %s", exc)
            return []

    def get_open_orders(self) -> List[Dict[str, Any]]:
        if self.is_simulation:
            return []
        try:
            return self._backend().get_open_orders()
        except Exception as exc:
            logger.warning("IBKR open orders fetch failed: %s", exc)
            return []

    def validate_order(self, order: SizedOrder, quote: Optional[Dict[str, Any]] = None) -> Optional[str]:
        if order.qty <= 0:
            return "Share quantity must be at least 1."
        if order.entry_price <= 0 or order.stop_price <= 0 or order.target_1 <= 0:
            return "Entry, stop, and target prices must all be positive."
        if order.side.upper() == "BUY" and not (order.stop_price < order.entry_price < order.target_1):
            return f"Long bracket requires Stop (${order.stop_price:.2f}) < Entry (${order.entry_price:.2f}) < Target 1 (${order.target_1:.2f})."
        if quote and quote.get("spread_pct") is not None:
            sp = float(quote["spread_pct"])
            if sp > self.config.max_spread_pct:
                return f"Bid/Ask spread ({sp:.2f}%) exceeds configured limit ({self.config.max_spread_pct:.2f}%)."
        return None

    def _record_sim_order(self, order: SizedOrder) -> Dict[str, Any]:
        import json
        sim_id = f"sim-{int(time.time() * 1000) % 1_000_000:06d}"
        rec = {
            "id": sim_id,
            "symbol": order.symbol,
            "qty": order.qty,
            "side": order.side,
            "entry_price": order.entry_price,
            "stop_price": order.stop_price,
            "target_1": order.target_1,
            "target_2": order.target_2,
            "setup_name": order.setup_name,
            "status": "accepted",
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "mode": "Simulation (Offline)",
        }
        try:
            _SIM_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
            existing = json.loads(_SIM_LEDGER_PATH.read_text(encoding="utf-8")) if _SIM_LEDGER_PATH.exists() else []
            existing.append(rec)
            _SIM_LEDGER_PATH.write_text(json.dumps(existing, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.warning("Could not save simulation order: %s", exc)
        return rec

    def submit_bracket(self, order: SizedOrder, confirmed: bool = False, quote: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not confirmed:
            return {"error": "Explicit confirmation required before transmitting order."}
        err = self.validate_order(order, quote=quote)
        if err:
            return {"error": err}
        if self.is_simulation:
            return self._record_sim_order(order)
        if self.is_live_broker and not self.config.live_trading_armed:
            return {"error": "Live real-money trading is disarmed. Enable IBKR_LIVE_ARMED in Settings first."}
        try:
            return self._backend().submit_bracket(order)
        except Exception as exc:
            logger.error("IBKR bracket dispatch failed: %s", exc)
            return {"error": f"IBKR order error: {exc}"}

    def modify_stop(self, sl_order_id: int, symbol: str, qty: int, new_stop: float) -> Dict[str, Any]:
        if self.is_simulation:
            return {"order_id": sl_order_id, "symbol": symbol.upper(), "new_stop": round(new_stop, 2), "status": "modified_sim"}
        try:
            return self._backend().modify_stop(sl_order_id, symbol, qty, new_stop)
        except Exception as exc:
            return {"error": f"Stop modification failed: {exc}"}

    def close_position(self, symbol: str, qty: int, confirmed: bool = False, order_type: str = "MKT", limit_price: Optional[float] = None) -> Dict[str, Any]:
        if not confirmed:
            return {"error": "Explicit confirmation required before closing position."}
        if self.is_simulation:
            return {"order_id": f"sim-close-{int(time.time())}", "symbol": symbol.upper(), "qty": qty, "status": "closed_sim"}
        if self.is_live_broker and not self.config.live_trading_armed:
            return {"error": "Live real-money trading is disarmed."}
        try:
            return self._backend().close_position(symbol, qty, order_type=order_type, limit_price=limit_price)
        except Exception as exc:
            return {"error": f"Close order failed: {exc}"}

    def disconnect(self) -> None:
        if self._client is not None and hasattr(self._client, "disconnect"):
            self._client.disconnect()
