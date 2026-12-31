"""Stock technical analysis module (Indian NSE/BSE + global symbols via Yahoo Finance)."""

from __future__ import annotations

import math
from typing import Any

import yfinance as yf

FRIENDLY_NAMES = {
    "^NSEI": "Nifty 50",
    "^BSESN": "Sensex",
    "^NSEBANK": "Bank Nifty",
    "RELIANCE.NS": "Reliance",
    "TCS.NS": "TCS",
    "HDFCBANK.NS": "HDFC Bank",
    "INFY.NS": "Infosys",
    "ICICIBANK.NS": "ICICI Bank",
    "SBIN.NS": "SBI",
}


def display_name_for(symbol: str, fallback_label: str | None = None) -> str:
    sym = symbol.upper()
    if sym in FRIENDLY_NAMES:
        return FRIENDLY_NAMES[sym]
    if fallback_label and fallback_label.upper() != sym:
        return fallback_label
    return sym.replace(".NS", "").replace(".BO", "")


def compute_rsi(closes: list[float], period: int = 14) -> float | None:
    """Wilder-style simple average RSI over the last `period` changes."""
    if len(closes) < period + 1:
        return None
    gains = 0.0
    losses = 0.0
    for i in range(len(closes) - period, len(closes)):
        delta = closes[i] - closes[i - 1]
        if delta >= 0:
            gains += delta
        else:
            losses += abs(delta)
    avg_gain = gains / period
    avg_loss = losses / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 1)


def analyze_price_series(
    symbol: str,
    closes: list[float],
    volumes: list[float] | None = None,
    label: str | None = None,
    currency: str | None = None,
) -> dict[str, Any]:
    """Compute trend, momentum, SMA, RSI, and spoken Hinglish summary from close prices."""
    clean_closes = [float(c) for c in closes if c is not None and not math.isnan(float(c))]
    if len(clean_closes) < 2:
        raise ValueError(f"Insufficient price history for {symbol}")

    last = clean_closes[-1]
    prev = clean_closes[-2]
    day_change = last - prev
    day_change_pct = (day_change / prev) * 100.0 if prev else 0.0

    five_day_pct = None
    if len(clean_closes) >= 6 and clean_closes[-6]:
        five_day_pct = ((last - clean_closes[-6]) / clean_closes[-6]) * 100.0

    sma20 = sum(clean_closes[-20:]) / 20.0 if len(clean_closes) >= 20 else None
    sma50 = sum(clean_closes[-50:]) / 50.0 if len(clean_closes) >= 50 else None
    rsi14 = compute_rsi(clean_closes, period=14)

    high_52w = max(clean_closes[-252:])
    low_52w = min(clean_closes[-252:])
    dist_from_high_pct = ((last - high_52w) / high_52w) * 100.0 if high_52w else 0.0

    volume_ratio = None
    if volumes and len(volumes) >= 20:
        recent_vols = [float(v) for v in volumes[-20:] if v is not None and not math.isnan(float(v))]
        avg_vol = sum(recent_vols[:-1]) / max(1, len(recent_vols) - 1) if len(recent_vols) > 1 else 0.0
        if avg_vol > 0 and recent_vols:
            volume_ratio = round(recent_vols[-1] / avg_vol, 2)

    signal = "Neutral"
    if sma20 is not None and sma50 is not None:
        if last > sma20 > sma50:
            signal = "Bullish"
        elif last < sma20 < sma50:
            signal = "Bearish"
    elif five_day_pct is not None:
        if five_day_pct >= 2.0:
            signal = "Bullish"
        elif five_day_pct <= -2.0:
            signal = "Bearish"

    rsi_note = ""
    if rsi14 is not None:
        if rsi14 >= 70:
            rsi_note = "overbought zone mein hai"
        elif rsi14 <= 30:
            rsi_note = "oversold zone mein hai"

    name = display_name_for(symbol, label)
    direction = "upar" if day_change_pct >= 0 else "neeche"
    spoken = f"{name} {last:.2f} par hai, {abs(day_change_pct):.2f} percent {direction}."
    if signal != "Neutral":
        spoken += f" Trend {signal.lower()} hai."
    if rsi_note:
        spoken += f" RSI {rsi14} hai, yaani {rsi_note}."

    inferred_currency = currency
    if not inferred_currency:
        inferred_currency = "INR" if symbol.upper().endswith((".NS", ".BO")) or symbol.upper().startswith("^NSE") or symbol.upper().startswith("^BSE") else "USD"

    return {
        "symbol": symbol.upper(),
        "name": name,
        "currency": inferred_currency,
        "price": round(last, 2),
        "previous_close": round(prev, 2),
        "day_change": round(day_change, 2),
        "day_change_pct": round(day_change_pct, 2),
        "five_day_pct": round(five_day_pct, 2) if five_day_pct is not None else None,
        "sma20": round(sma20, 2) if sma20 is not None else None,
        "sma50": round(sma50, 2) if sma50 is not None else None,
        "rsi14": rsi14,
        "high_52w": round(high_52w, 2),
        "low_52w": round(low_52w, 2),
        "dist_from_high_pct": round(dist_from_high_pct, 2),
        "volume_ratio": volume_ratio,
        "signal": signal,
        "spoken_line": spoken,
        "ok": True,
    }


def fetch_and_analyze_symbol(symbol: str, label: str | None = None) -> dict[str, Any]:
    """Fetch live historical bars via yfinance and compute technical indicators."""
    sym = symbol.strip().upper()
    try:
        ticker = yf.Ticker(sym)
        hist = ticker.history(period="1y", interval="1d", auto_adjust=False)
        if hist is None or hist.empty or "Close" not in hist:
            return {
                "symbol": sym,
                "name": display_name_for(sym, label),
                "ok": False,
                "error": "No market data returned for this symbol.",
            }
        closes = [float(x) for x in hist["Close"].dropna().tolist()]
        volumes = (
            [float(x) for x in hist["Volume"].fillna(0).tolist()]
            if "Volume" in hist
            else None
        )
        return analyze_price_series(sym, closes, volumes=volumes, label=label)
    except Exception as exc:
        return {
            "symbol": sym,
            "name": display_name_for(sym, label),
            "ok": False,
            "error": str(exc),
        }


def analyze_watchlist(watchlist_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for item in watchlist_items:
        results.append(fetch_and_analyze_symbol(item["symbol"], label=item.get("label")))
    return results
