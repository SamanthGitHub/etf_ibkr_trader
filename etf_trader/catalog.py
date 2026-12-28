"""Canonical all-category ETF catalog, leverage metadata, and regime compatibility rules."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

import numpy as np

CATEGORY_ORDER: List[str] = [
    "Broad Market",
    "Sector",
    "Dividend & Factor",
    "Thematic",
    "International",
    "Commodities",
    "Bonds",
    "Volatility",
    "Crypto",
    "Leveraged / Inverse",
]

SECTOR_ROTATION_ETFS: Dict[str, str] = {
    "Technology": "XLK",
    "Semiconductors": "SMH",
    "Communication": "XLC",
    "Healthcare": "XLV",
    "Financials": "XLF",
    "Energy": "XLE",
    "Consumer Discretionary": "XLY",
    "Consumer Staples": "XLP",
    "Industrials": "XLI",
    "Materials": "XLB",
    "Real Estate": "XLRE",
    "Utilities": "XLU",
}

_RAW_CATEGORIES: Dict[str, Dict[str, str]] = {
    "Broad Market": {
        "SPY": "SPDR S&P 500 ETF Trust",
        "VOO": "Vanguard S&P 500 ETF",
        "IVV": "iShares Core S&P 500 ETF",
        "SPYM": "SPDR Portfolio S&P 500 ETF",
        "RSP": "Invesco S&P 500 Equal Weight ETF",
        "VTI": "Vanguard Total Stock Market ETF",
        "ITOT": "iShares Core S&P Total US Stock",
        "QQQ": "Invesco QQQ Trust (Nasdaq-100)",
        "QQQM": "Invesco Nasdaq-100 ETF",
        "DIA": "SPDR Dow Jones Industrial Average",
        "IWB": "iShares Russell 1000 ETF",
        "IWF": "iShares Russell 1000 Growth ETF",
        "IWD": "iShares Russell 1000 Value ETF",
        "MDY": "SPDR S&P MidCap 400 ETF",
        "IJH": "iShares Core S&P Mid-Cap ETF",
        "IWM": "iShares Russell 2000 Small-Cap",
        "IJR": "iShares Core S&P Small-Cap ETF",
        "VT": "Vanguard Total World Stock ETF",
    },
    "Sector": {
        "XLK": "Technology Select Sector SPDR",
        "VGT": "Vanguard Information Technology",
        "FTEC": "Fidelity MSCI Information Tech",
        "IYW": "iShares US Technology ETF",
        "IGV": "iShares Expanded Tech-Software",
        "SMH": "VanEck Semiconductor ETF",
        "SOXX": "iShares Semiconductor ETF",
        "SKYY": "First Trust Cloud Computing ETF",
        "HACK": "Amplify Cybersecurity ETF",
        "CIBR": "First Trust Nasdaq Cybersecurity",
        "FDN": "First Trust Dow Jones Internet",
        "XLC": "Communication Services SPDR",
        "VOX": "Vanguard Communication Services",
        "XLV": "Health Care Select Sector SPDR",
        "VHT": "Vanguard Health Care ETF",
        "IBB": "iShares Biotechnology ETF",
        "XBI": "SPDR S&P Biotech ETF",
        "IHI": "iShares US Medical Devices ETF",
        "XLF": "Financial Select Sector SPDR",
        "VFH": "Vanguard Financials ETF",
        "KRE": "SPDR S&P Regional Banking ETF",
        "KBE": "SPDR S&P Bank ETF",
        "KIE": "SPDR S&P Insurance ETF",
        "XLE": "Energy Select Sector SPDR",
        "VDE": "Vanguard Energy ETF",
        "XOP": "SPDR S&P Oil & Gas Exploration",
        "OIH": "VanEck Oil Services ETF",
        "ICLN": "iShares Global Clean Energy ETF",
        "TAN": "Invesco Solar ETF",
        "URA": "Global X Uranium ETF",
        "XLY": "Consumer Discretionary SPDR",
        "VCR": "Vanguard Consumer Discretionary",
        "XRT": "SPDR S&P Retail ETF",
        "XHB": "SPDR S&P Homebuilders ETF",
        "ITB": "iShares US Home Construction ETF",
        "XLP": "Consumer Staples Select SPDR",
        "VDC": "Vanguard Consumer Staples ETF",
        "XLI": "Industrial Select Sector SPDR",
        "VIS": "Vanguard Industrials ETF",
        "ITA": "iShares US Aerospace & Defense",
        "XAR": "SPDR S&P Aerospace & Defense",
        "JETS": "US Global Jets ETF",
        "IYT": "iShares US Transportation ETF",
        "XLB": "Materials Select Sector SPDR",
        "GDX": "VanEck Gold Miners ETF",
        "GDXJ": "VanEck Junior Gold Miners ETF",
        "XME": "SPDR S&P Metals & Mining ETF",
        "COPX": "Global X Copper Miners ETF",
        "XLRE": "Real Estate Select Sector SPDR",
        "VNQ": "Vanguard Real Estate ETF",
        "XLU": "Utilities Select Sector SPDR",
        "VPU": "Vanguard Utilities ETF",
    },
    "Dividend & Factor": {
        "SCHD": "Schwab US Dividend Equity ETF",
        "VYM": "Vanguard High Dividend Yield ETF",
        "VIG": "Vanguard Dividend Appreciation",
        "DVY": "iShares Select Dividend ETF",
        "HDV": "iShares Core High Dividend ETF",
        "NOBL": "ProShares S&P 500 Dividend Aristocrats",
        "VTV": "Vanguard Value ETF",
        "VUG": "Vanguard Growth ETF",
        "MTUM": "iShares MSCI USA Momentum Factor",
        "QUAL": "iShares MSCI USA Quality Factor",
        "USMV": "iShares MSCI USA Min Vol Factor",
        "SPLV": "Invesco S&P 500 Low Volatility",
    },
    "Thematic": {
        "ARKK": "ARK Innovation ETF",
        "ARKW": "ARK Next Generation Internet",
        "ARKQ": "ARK Autonomous Tech & Robotics",
        "ARKF": "ARK Fintech Innovation ETF",
        "ARKG": "ARK Genomic Revolution ETF",
        "BOTZ": "Global X Robotics & AI ETF",
        "ROBO": "ROBO Global Robotics & Automation",
        "AIQ": "Global X AI & Technology ETF",
        "DRIV": "Global X Autonomous & EV ETF",
        "FINX": "Global X FinTech ETF",
        "CLOU": "Global X Cloud Computing ETF",
        "WCLD": "WisdomTree Cloud Computing ETF",
        "BLOK": "Amplify Transformational Data",
        "ESPO": "VanEck Video Gaming & eSports",
    },
    "International": {
        "VEA": "Vanguard FTSE Developed Markets",
        "EFA": "iShares MSCI EAFE ETF",
        "IEFA": "iShares Core MSCI EAFE ETF",
        "VWO": "Vanguard FTSE Emerging Markets",
        "EEM": "iShares MSCI Emerging Markets",
        "VXUS": "Vanguard Total International",
        "ACWI": "iShares MSCI ACWI ETF",
        "FXI": "iShares China Large-Cap ETF",
        "MCHI": "iShares MSCI China ETF",
        "KWEB": "KraneShares CSI China Internet",
        "EWJ": "iShares MSCI Japan ETF",
        "EWZ": "iShares MSCI Brazil ETF",
        "INDA": "iShares MSCI India ETF",
        "EWG": "iShares MSCI Germany ETF",
        "EWU": "iShares MSCI United Kingdom ETF",
        "EWT": "iShares MSCI Taiwan ETF",
        "EWY": "iShares MSCI South Korea ETF",
    },
    "Commodities": {
        "GLD": "SPDR Gold Shares",
        "IAU": "iShares Gold Trust",
        "SLV": "iShares Silver Trust",
        "PPLT": "abrdn Physical Platinum Shares",
        "USO": "United States Oil Fund",
        "BNO": "United States Brent Oil Fund",
        "UNG": "United States Natural Gas Fund",
        "DBC": "Invesco DB Commodity Index",
        "PDBC": "Invesco Optimum Yield Commodity",
        "DBA": "Invesco DB Agriculture Fund",
        "CPER": "United States Copper Index Fund",
    },
    "Bonds": {
        "AGG": "iShares Core US Aggregate Bond",
        "BND": "Vanguard Total Bond Market ETF",
        "BNDX": "Vanguard Total Intl Bond ETF",
        "TLT": "iShares 20+ Year Treasury Bond",
        "IEF": "iShares 7-10 Year Treasury Bond",
        "SHY": "iShares 1-3 Year Treasury Bond",
        "BIL": "SPDR Bloomberg 1-3 Month T-Bill",
        "LQD": "iShares Investment Grade Corp",
        "VCIT": "Vanguard Intermediate-Term Corp",
        "HYG": "iShares High Yield Corporate",
        "JNK": "SPDR High Yield Bond ETF",
        "TIP": "iShares TIPS Bond ETF",
        "MUB": "iShares National Muni Bond ETF",
        "EMB": "iShares JP Morgan EM Bond ETF",
    },
    "Volatility": {
        "^VIX": "CBOE Volatility Index (telemetry only)",
        "VXX": "iPath Series B S&P 500 VIX ETN",
        "VIXY": "ProShares VIX Short-Term Futures",
        "UVXY": "ProShares Ultra VIX Short-Term (1.5x)",
        "SVXY": "ProShares Short VIX Short-Term (-0.5x)",
    },
    "Crypto": {
        "IBIT": "iShares Bitcoin Trust",
        "FBTC": "Fidelity Wise Origin Bitcoin",
        "GBTC": "Grayscale Bitcoin Trust",
        "BITB": "Bitwise Bitcoin ETF",
        "BITO": "ProShares Bitcoin Strategy ETF",
        "ETHA": "iShares Ethereum Trust",
        "ETHE": "Grayscale Ethereum Trust",
    },
    "Leveraged / Inverse": {
        "TQQQ": "ProShares UltraPro QQQ (3x)",
        "SQQQ": "ProShares UltraPro Short QQQ (-3x)",
        "UPRO": "ProShares UltraPro S&P 500 (3x)",
        "SPXU": "ProShares UltraPro Short S&P (-3x)",
        "SOXL": "Direxion Daily Semi Bull (3x)",
        "SOXS": "Direxion Daily Semi Bear (-3x)",
        "TNA": "Direxion Daily Small Cap Bull (3x)",
        "TMF": "Direxion Daily 20Y Treasury Bull (3x)",
    },
}

_LEVERAGE_BY_SYMBOL: Dict[str, float] = {
    "TQQQ": 3.0,
    "SQQQ": -3.0,
    "UPRO": 3.0,
    "SPXU": -3.0,
    "SOXL": 3.0,
    "SOXS": -3.0,
    "TNA": 3.0,
    "TMF": 3.0,
    "UVXY": 1.5,
    "SVXY": -0.5,
}

_INVERSE_HEDGE_SET = {"SQQQ", "SPXU", "SOXS", "VXX", "VIXY", "UVXY"}
_DEFENSIVE_HAVEN_SECTORS = {"XLU", "VPU", "XLP", "VDC"}


@dataclass(frozen=True)
class ETFSpec:
    symbol: str
    name: str
    category: str
    leverage: float = 1.0
    is_inverse: bool = False
    regime_role: str = "equity_bull"   # equity_bull | defensive_haven | inverse_hedge
    tradable: bool = True

    @property
    def is_leveraged(self) -> bool:
        return abs(self.leverage) > 1.01

    @property
    def leverage_label(self) -> str:
        if self.leverage < 0:
            return f"{abs(self.leverage):g}x Inverse"
        if self.leverage > 1.0:
            return f"{self.leverage:g}x Leveraged"
        return "1x"

    @property
    def requires_tight_cap(self) -> bool:
        """Apply the 15% notional cap to leveraged, inverse, or volatility ETPs."""
        return self.is_leveraged or self.is_inverse or self.category == "Volatility"


def _build_registry() -> Dict[str, ETFSpec]:
    registry: Dict[str, ETFSpec] = {}
    for category in CATEGORY_ORDER:
        for symbol, name in _RAW_CATEGORIES.get(category, {}).items():
            sym = symbol.upper().strip()
            lev = _LEVERAGE_BY_SYMBOL.get(sym, 1.0)
            is_inv = lev < 0 or sym in _INVERSE_HEDGE_SET
            tradable = not sym.startswith("^")

            if sym in _INVERSE_HEDGE_SET:
                role = "inverse_hedge"
            elif category in ("Commodities", "Bonds") or sym in _DEFENSIVE_HAVEN_SECTORS:
                role = "defensive_haven"
            else:
                role = "equity_bull"

            registry[sym] = ETFSpec(
                symbol=sym,
                name=name,
                category=category,
                leverage=lev,
                is_inverse=is_inv,
                regime_role=role,
                tradable=tradable,
            )
    return registry


CATALOG: Dict[str, ETFSpec] = _build_registry()


def get_etf(symbol: str) -> Optional[ETFSpec]:
    return CATALOG.get((symbol or "").strip().upper())


def list_etfs(
    categories: Optional[Sequence[str]] = None,
    tradable_only: bool = True,
) -> List[ETFSpec]:
    allowed = set(categories) if categories else set(CATEGORY_ORDER)
    return [
        spec
        for spec in CATALOG.values()
        if spec.category in allowed and (not tradable_only or spec.tradable)
    ]


def list_symbols(
    categories: Optional[Sequence[str]] = None,
    tradable_only: bool = True,
) -> List[str]:
    return [spec.symbol for spec in list_etfs(categories=categories, tradable_only=tradable_only)]


def relative_strength_pct(
    asset_closes: Sequence[float],
    benchmark_closes: Sequence[float],
    lookback: int = 20,
) -> Optional[float]:
    """Return lookback return alpha (%) of an ETF relative to SPY."""
    a = np.asarray(asset_closes, dtype=float)
    b = np.asarray(benchmark_closes, dtype=float)
    if len(a) < lookback + 1 or len(b) < lookback + 1:
        return None
    a0, a1 = float(a[-lookback - 1]), float(a[-1])
    b0, b1 = float(b[-lookback - 1]), float(b[-1])
    if a0 <= 0 or b0 <= 0:
        return None
    return round(((a1 - a0) / a0 - (b1 - b0) / b0) * 100.0, 2)


def regime_allows(regime_role: str, regime_status: str) -> bool:
    """Gate ETF eligibility by macro regime."""
    status = (regime_status or "").strip().upper()
    if status == "DEFENSIVE":
        return regime_role in ("defensive_haven", "inverse_hedge")
    if status == "CAUTION":
        return True
    # TRADE (risk-on) favors equity_bull and defensive_haven
    return regime_role in ("equity_bull", "defensive_haven")
