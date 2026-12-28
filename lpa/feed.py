"""Free market data feed for the LPA engine (read-only).

Historical and closed OHLC comes from the public Yahoo Finance chart endpoint.
Yahoo symbols are liquid proxies: BTC-USD, GC=F (gold futures) and CL=F
(WTI crude futures). They are not broker CFD quotes. Every bar keeps its UTC
open time. Only closed bars are returned to the engine.
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Any, Dict, List

from .config import INSTRUMENTS

UA = "Mozilla/5.0 (SignalAIPro-LPA)"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval={iv}&range={rng}"


class FeedError(Exception):
    pass


def fetch_yahoo(yahoo_symbol: str, interval: str, range_: str, timeout: int = 30) -> List[Dict[str, Any]]:
    url = YAHOO.format(sym=urllib.parse.quote(yahoo_symbol), iv=interval, rng=range_)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    chart = payload.get("chart") or {}
    if chart.get("error"):
        raise FeedError(str(chart["error"])[:200])
    results = chart.get("result") or []
    if not results:
        raise FeedError("empty result")
    result = results[0]
    ts = result.get("timestamp") or []
    q = (result.get("indicators", {}).get("quote") or [{}])[0]
    out: List[Dict[str, Any]] = []
    for i, t in enumerate(ts):
        try:
            o, h, l, c = q["open"][i], q["high"][i], q["low"][i], q["close"][i]
        except (KeyError, IndexError, TypeError):
            continue
        if None in (o, h, l, c):
            continue
        o, h, l, c = float(o), float(h), float(l), float(c)
        if l <= 0 or h < max(o, c) or l > min(o, c):
            continue
        out.append({"open_time": int(t), "open": o, "high": h, "low": l, "close": c})
    dedup: Dict[int, Dict[str, Any]] = {}
    for b in out:
        dedup[b["open_time"]] = b
    return [dedup[k] for k in sorted(dedup)]


def resample(bars: List[Dict[str, Any]], seconds: int) -> List[Dict[str, Any]]:
    """Resample OHLC bars to fixed UTC buckets. Bucket time is the open time."""
    buckets: Dict[int, Dict[str, Any]] = {}
    for b in bars:
        start = (b["open_time"] // seconds) * seconds
        cur = buckets.get(start)
        if cur is None:
            buckets[start] = {
                "open_time": start, "open": b["open"], "high": b["high"],
                "low": b["low"], "close": b["close"],
            }
        else:
            cur["high"] = max(cur["high"], b["high"])
            cur["low"] = min(cur["low"], b["low"])
            cur["close"] = b["close"]
    return [buckets[k] for k in sorted(buckets)]


def closed_bars(bars: List[Dict[str, Any]], interval_seconds: int, now_ts: float | None = None) -> List[Dict[str, Any]]:
    """Drop bars whose close time is after now (forming or future bars)."""
    now_ts = time.time() if now_ts is None else now_ts
    return [b for b in bars if b["open_time"] + interval_seconds <= now_ts]


def iso(ts: int | float | None) -> str:
    if ts is None:
        return "-"
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def load_symbol(symbol: str, now_ts: float | None = None) -> Dict[str, Any]:
    """Fetch closed M15 (60 days), H1 (2 years) and H4 (resampled from H1).

    Raises FeedError on network or data problems. The caller decides how to
    report the failure. No stale data is returned as fresh.
    """
    inst = INSTRUMENTS[symbol]
    now_ts = time.time() if now_ts is None else now_ts
    m15 = closed_bars(fetch_yahoo(inst.yahoo, "15m", "60d"), 900, now_ts)
    h1 = closed_bars(fetch_yahoo(inst.yahoo, "1h", "730d"), 3600, now_ts)
    h4 = closed_bars(resample(h1, 14400), 14400, now_ts)
    return {"m15": m15, "h1": h1, "h4": h4}
