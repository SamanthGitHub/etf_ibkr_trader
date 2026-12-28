"""Batched daily OHLCV downloader with local Parquet caching."""

from __future__ import annotations

import logging
import time
import warnings
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore", category=FutureWarning)
logger = logging.getLogger(__name__)

_OHLCV_COLS = ("Open", "High", "Low", "Close", "Volume")


def _normalize_frame(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df = df.droplevel(1, axis=1)
    keep = [c for c in _OHLCV_COLS if c in df.columns]
    if "Close" not in keep:
        return pd.DataFrame()
    cleaned = df[keep].dropna(subset=["Close"]).copy()
    cleaned.index = pd.to_datetime(cleaned.index).tz_localize(None)
    return cleaned


def _read_cache(cache_dir: Path, symbol: str, days: int, max_age_hours: float) -> Optional[pd.DataFrame]:
    path = cache_dir / f"{symbol}_{days}d.parquet"
    if not path.exists():
        return None
    if (time.time() - path.stat().st_mtime) / 3600.0 >= max_age_hours:
        return None
    try:
        df = pd.read_parquet(path)
        return df if not df.empty and len(df) >= 20 else None
    except Exception:
        return None


def _write_cache(cache_dir: Path, symbol: str, days: int, df: pd.DataFrame) -> None:
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
        df.to_parquet(cache_dir / f"{symbol}_{days}d.parquet")
    except Exception:
        logger.debug("Parquet write skipped for %s", symbol, exc_info=True)


def fetch_bars(
    symbol: str,
    days: int = 320,
    cache_dir: Path = Path(".data/bars_cache"),
    max_age_hours: float = 6.0,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """Fetch daily adjusted OHLCV bars for a single ticker."""
    sym = symbol.strip().upper()
    if not force_refresh:
        cached = _read_cache(cache_dir, sym, days, max_age_hours)
        if cached is not None:
            return cached
    try:
        raw = yf.download(
            sym,
            period=f"{max(days, 60)}d",
            interval="1d",
            auto_adjust=True,
            progress=False,
            threads=False,
        )
        df = _normalize_frame(raw)
        if not df.empty:
            _write_cache(cache_dir, sym, days, df)
        return df
    except Exception as exc:
        logger.warning("Failed fetching bars for %s: %s", sym, exc)
        return pd.DataFrame()


def fetch_many_bars(
    symbols: Sequence[str],
    days: int = 320,
    cache_dir: Path = Path(".data/bars_cache"),
    max_age_hours: float = 6.0,
    chunk_size: int = 45,
    force_refresh: bool = False,
) -> Dict[str, pd.DataFrame]:
    """Batch-download OHLCV bars across symbols with local Parquet caching."""
    unique_syms = list(dict.fromkeys([s.strip().upper() for s in symbols if s.strip()]))
    results: Dict[str, pd.DataFrame] = {}
    missing: List[str] = []

    for sym in unique_syms:
        if not force_refresh:
            cached = _read_cache(cache_dir, sym, days, max_age_hours)
            if cached is not None:
                results[sym] = cached
                continue
        missing.append(sym)

    for start in range(0, len(missing), chunk_size):
        chunk = missing[start:start + chunk_size]
        try:
            raw = yf.download(
                chunk,
                period=f"{max(days, 60)}d",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                progress=False,
                threads=True,
            )
        except Exception as exc:
            logger.warning("Batch download failed (offset %d): %s", start, exc)
            continue

        if raw is None or raw.empty:
            continue
        if len(chunk) == 1 and not isinstance(raw.columns, pd.MultiIndex):
            df = _normalize_frame(raw)
            if not df.empty:
                _write_cache(cache_dir, chunk[0], days, df)
                results[chunk[0]] = df
            continue
        if isinstance(raw.columns, pd.MultiIndex):
            top = set(raw.columns.get_level_values(0))
            for sym in chunk:
                if sym not in top:
                    continue
                df = _normalize_frame(raw[sym])
                if not df.empty:
                    _write_cache(cache_dir, sym, days, df)
                    results[sym] = df

    return results
