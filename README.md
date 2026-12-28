# ETF IBKR Trader

Standalone, all-category ETF swing trading workstation and headless CLI engine connected to **Interactive Brokers (IBKR)**.

## Features
- **All 10 ETF Categories:** Broad Market, Sector, Dividend & Factor, Thematic, International, Commodities, Bonds, Volatility, Crypto, and Leveraged / Inverse (`SPYM`, `SPY`, `QQQ`, `SMH`, `GLD`, `TLT`, `IBIT`, `TQQQ`, `SQQQ`, etc.).
- **Macro Regime & Asset-Class Gating:** Evaluates `SPY` vs 50/200-SMA and `^VIX` (`TRADE`, `CAUTION`, `DEFENSIVE`). Blocks equity-bull ETFs in stressed regimes while keeping safe-haven (`GLD`, `TLT`, `XLU`, `XLP`) and inverse-hedge (`SQQQ`, `SPXU`, `SOXS`, `VIXY`) setups eligible.
- **ETF Swing Setups & Relative Strength:** Volatility Squeeze Breakout, 20-EMA Pullback, and RSI(2) Uptrend Reversion ranked by setup quality, volume participation, 20-day Relative Strength alpha vs `SPY`, and trend structure.
- **Interactive Brokers Live Connect:**
  - Primary: **TWS / IB Gateway Socket API** via `ib_async` (background event-loop worker thread safe for Streamlit and CLI).
  - Secondary: **Client Portal Web Gateway REST** (`https://localhost:5000/v1/api`).
  - Built-in **Simulation** fallback when IBKR is not running.
  - Real-time/delayed quote snapshots (automatic fallback to Type `3` Delayed data), live `NetLiquidation` equity sync, position/order reconciliation, and stop-to-breakeven modification.
- **Strict Risk & Safety Guardrails:** 1% risk sizing, `25%` max notional cap on `1x` ETFs, `15%` max notional cap on leveraged/inverse ETFs, spread checks, live-arming unlock, and mandatory **Confirm-Before-Send** before transmitting any 3-leg bracket order.
- **Unified Persistence:** Single ACID SQLite database (`.data/etf_trader.db`) shared between the Streamlit dashboard and headless CLI.

## Quickstart

### 1. Setup Virtual Environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

### 2. Configure Interactive Brokers (TWS or IB Gateway)
1. Start **Trader Workstation (TWS)** or **IB Gateway** and log in (Paper recommended first).
2. Open **File → Global Configuration → API → Settings**:
   - Check **Enable ActiveX and Socket Clients**
   - Uncheck **Read-Only API** (required to submit bracket orders)
   - Verify port: `7497` (TWS Paper), `4002` (Gateway Paper), `7496` (TWS Live), `4001` (Gateway Live)
   - Confirm `127.0.0.1` is listed under **Trusted IPs**

### 3. Run the Streamlit Workstation
```powershell
.\.venv\Scripts\streamlit.exe run dashboard.py
```

### 4. Run the Headless CLI
```powershell
python cli.py --scan              # Scan all 10 ETF categories
python cli.py --sync              # Connect to IBKR & reconcile positions/orders
python cli.py --dry-run           # Run full closing pipeline without sending orders
python cli.py                     # Scan, sync, and prompt [y/N] before IBKR transmit
python cli.py --lifecycle         # Evaluate open trades, T1 scale-outs & 10-EMA trail
python cli.py --report            # Print realized P&L, win rate, profit factor & R
```

### 5. Run Tests
```powershell
.\.venv\Scripts\python.exe -m pytest
```
