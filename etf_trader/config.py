"""Application configuration loaded from .env and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict

VALID_BROKER_MODES = ("simulation", "ibkr_paper", "ibkr_live")
VALID_TRANSPORTS = ("tws", "cpapi")
DEFAULT_ENV_PATH = Path(".env")


def read_env_file(path: Path = DEFAULT_ENV_PATH) -> Dict[str, str]:
    """Parse key=value pairs from a dotenv file without mutating os.environ."""
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        values[key.strip()] = val.strip()
    return values


def write_env_values(updates: Dict[str, str], path: Path = DEFAULT_ENV_PATH) -> None:
    """Atomically upsert key=value lines in .env and mirror into os.environ."""
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines() if path.exists() else []
    seen = set()
    output = []
    for line in lines:
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key = stripped.split("=", 1)[0].strip()
            if key in updates:
                output.append(f"{key}={updates[key]}")
                seen.add(key)
                continue
        output.append(line)
    for key, val in updates.items():
        if key not in seen:
            output.append(f"{key}={val}")
    tmp_path = path.with_suffix(".env.tmp")
    tmp_path.write_text("\n".join(output) + "\n", encoding="utf-8")
    tmp_path.replace(path)
    for key, val in updates.items():
        os.environ[key] = val


@dataclass
class AppConfig:
    """Single configuration object shared by dashboard.py and cli.py."""

    broker_mode: str = "ibkr_paper"            # simulation | ibkr_paper | ibkr_live
    ibkr_transport: str = "tws"                # tws | cpapi
    ibkr_host: str = "127.0.0.1"
    ibkr_port: int = 7497                      # 7497 TWS Paper, 7496 Live, 4002/4001 Gateway
    ibkr_client_id: int = 21
    ibkr_cli_client_id: int = 22
    ibkr_account_id: str = ""
    ibkr_market_data_type: int = 3             # 1=Real-Time, 3=Delayed Free, 4=Delayed Frozen
    ibkr_cpapi_url: str = "https://localhost:5000/v1/api"
    live_trading_armed: bool = False

    default_equity: float = 100_000.0
    risk_per_trade_pct: float = 1.0
    caution_risk_factor: float = 0.5
    max_open_positions: int = 5
    max_alloc_1x_pct: float = 25.0
    max_alloc_leveraged_pct: float = 15.0
    max_spread_pct: float = 1.5

    slippage_bps: float = 3.0
    commission_bps: float = 1.0

    discord_webhook_url: str = ""
    db_path: Path = Path(".data/etf_trader.db")
    cache_dir: Path = Path(".data/bars_cache")

    @property
    def is_simulation(self) -> bool:
        return self.broker_mode == "simulation"

    @property
    def is_live_broker(self) -> bool:
        return self.broker_mode == "ibkr_live" or self.ibkr_port in (7496, 4001)

    @classmethod
    def load(cls, env_path: Path = DEFAULT_ENV_PATH) -> "AppConfig":
        """Load settings from .env and environment variables (env vars take precedence)."""
        file_vals = read_env_file(env_path)
        for key, val in file_vals.items():
            if val and key not in os.environ:
                os.environ[key] = val

        def _get_int(key: str, default: int) -> int:
            try:
                return int(os.environ.get(key, default))
            except (TypeError, ValueError):
                return default

        def _get_float(key: str, default: float) -> float:
            try:
                return float(os.environ.get(key, default))
            except (TypeError, ValueError):
                return default

        mode = os.environ.get("BROKER_MODE", "ibkr_paper").strip().lower()
        if mode not in VALID_BROKER_MODES:
            mode = "ibkr_paper"

        transport = os.environ.get("IBKR_TRANSPORT", "tws").strip().lower()
        if transport not in VALID_TRANSPORTS:
            transport = "tws"

        armed = os.environ.get("IBKR_LIVE_ARMED", "false").strip().lower() in {"1", "true", "yes", "on"}
        default_port = 7496 if mode == "ibkr_live" else 7497
        base_cid = _get_int("IBKR_CLIENT_ID", 21)

        return cls(
            broker_mode=mode,
            ibkr_transport=transport,
            ibkr_host=(os.environ.get("IBKR_HOST", "127.0.0.1").strip() or "127.0.0.1"),
            ibkr_port=_get_int("IBKR_PORT", default_port),
            ibkr_client_id=base_cid,
            ibkr_cli_client_id=_get_int("IBKR_CLI_CLIENT_ID", base_cid + 1),
            ibkr_account_id=os.environ.get("IBKR_ACCOUNT_ID", "").strip(),
            ibkr_market_data_type=_get_int("IBKR_MARKET_DATA_TYPE", 3),
            ibkr_cpapi_url=os.environ.get("IBKR_CPAPI_URL", "https://localhost:5000/v1/api").strip(),
            live_trading_armed=armed,
            default_equity=_get_float("DEFAULT_EQUITY", 100_000.0),
            risk_per_trade_pct=_get_float("RISK_PER_TRADE_PCT", 1.0),
            caution_risk_factor=_get_float("CAUTION_RISK_FACTOR", 0.5),
            max_open_positions=_get_int("MAX_OPEN_POSITIONS", 5),
            max_alloc_1x_pct=_get_float("MAX_ALLOC_1X_PCT", 25.0),
            max_alloc_leveraged_pct=_get_float("MAX_ALLOC_LEVERAGED_PCT", 15.0),
            max_spread_pct=_get_float("MAX_SPREAD_PCT", 1.5),
            slippage_bps=_get_float("SLIPPAGE_BPS", 3.0),
            commission_bps=_get_float("COMMISSION_BPS", 1.0),
            discord_webhook_url=os.environ.get("DISCORD_WEBHOOK_URL", "").strip(),
        )

    def to_env_dict(self) -> Dict[str, str]:
        return {
            "BROKER_MODE": self.broker_mode,
            "IBKR_TRANSPORT": self.ibkr_transport,
            "IBKR_HOST": self.ibkr_host,
            "IBKR_PORT": str(self.ibkr_port),
            "IBKR_CLIENT_ID": str(self.ibkr_client_id),
            "IBKR_CLI_CLIENT_ID": str(self.ibkr_cli_client_id),
            "IBKR_ACCOUNT_ID": self.ibkr_account_id,
            "IBKR_MARKET_DATA_TYPE": str(self.ibkr_market_data_type),
            "IBKR_CPAPI_URL": self.ibkr_cpapi_url,
            "IBKR_LIVE_ARMED": "true" if self.live_trading_armed else "false",
            "RISK_PER_TRADE_PCT": str(self.risk_per_trade_pct),
            "MAX_OPEN_POSITIONS": str(self.max_open_positions),
            "MAX_ALLOC_1X_PCT": str(self.max_alloc_1x_pct),
            "MAX_ALLOC_LEVERAGED_PCT": str(self.max_alloc_leveraged_pct),
            "MAX_SPREAD_PCT": str(self.max_spread_pct),
        }

    def for_cli(self) -> "AppConfig":
        """Clone config using the dedicated CLI client ID so dashboard & CLI can coexist."""
        from dataclasses import replace
        return replace(self, ibkr_client_id=self.ibkr_cli_client_id)

    def validate(self) -> None:
        if self.broker_mode not in VALID_BROKER_MODES:
            raise ValueError(f"Invalid broker_mode: {self.broker_mode}")
        if self.ibkr_transport not in VALID_TRANSPORTS:
            raise ValueError(f"Invalid ibkr_transport: {self.ibkr_transport}")
        if not (1 <= int(self.ibkr_port) <= 65535):
            raise ValueError(f"Invalid ibkr_port: {self.ibkr_port}")
