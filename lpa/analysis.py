"""Liquidity + Price Action analysis on closed OHLC bars.

Independent of Phase 6 / V3 / S0. Pure functions, no look-ahead: every
decision at bar i uses only bars up to and including i, plus higher-timeframe
bars that closed before the M15 bar closed.

Rules (fixed, documented in README):
- H4 directional bias from H4 market structure (BOS/CHoCH trend).
- H1 market structure must agree with the H4 bias.
- Liquidity sweep with rejection in the last 16 closed M15 bars, on the side of
  the H4 bias: wick through a confirmed swing low/high (or equal-level pool) and
  close back inside, and later closes stay back inside.
- Strong M15 closed-candle confirmation at the latest closed bar.
- BOS/CHoCH and unmitigated FVG / order blocks are supporting evidence only.
- If any required evidence is missing, or supporting evidence is missing, the
  result is WAIT. No trade is forced.
"""

from __future__ import annotations

from bisect import bisect_right
from typing import Any, Dict, List, Optional, Tuple

from .config import (
    ATR_PERIOD, BE_AFTER_TP1, BODY_RATIO_MIN, CLOSE_POSITION_MIN, CONFIDENCE_HIGH_MIN,
    DISPLACEMENT_BODY_ATR, EQUAL_LEVEL_ATR, FVG_FLOOR_PCT, FVG_MAX_AGE_BARS, FVG_MIN_ATR,
    H1_RECENT_EVENT_BARS, INSTRUMENTS, MAX_RISK_ATR, MIN_GROSS_RR, MIN_NET_RR_TP1,
    OB_MAX_AGE_BARS, OB_SEARCH_WINDOW, RECENT_STRUCTURE_BARS, REJECTION_MIN_WICK_ATR,
    REQUIRED_EVIDENCE_SCORE, SUPPORT_ZONE_MAX_ATR, SUPPORTING_EVIDENCE_MIN,
    SWEEP_LOOKBACK_BARS, SWING_LOOKBACK, TP_CAP_R, TP_MIN_R, TP_ORDER_GAP_R, ALLOCATION,
)


def digits(tick: float) -> int:
    d = 0
    while tick < 1 and d < 10:
        tick *= 10
        d += 1
    return d


def atr(bars: List[Dict[str, Any]], i: int, period: int = ATR_PERIOD) -> float:
    """Average true range ending at bar i (inclusive), no look-ahead."""
    if i < 1 or i >= len(bars):
        return 0.0
    trs = []
    start = max(1, i - period + 1)
    for j in range(start, i + 1):
        hi, lo, pc = bars[j]["high"], bars[j]["low"], bars[j - 1]["close"]
        trs.append(max(hi - lo, abs(hi - pc), abs(lo - pc)))
    return sum(trs) / len(trs) if trs else 0.0


def detect_swings(bars: List[Dict[str, Any]], lookback: int = SWING_LOOKBACK,
                  last_index: Optional[int] = None) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Confirmed swing highs and lows. A swing is confirmed `lookback` bars later."""
    highs: List[Dict[str, Any]] = []
    lows: List[Dict[str, Any]] = []
    n = len(bars) if last_index is None else min(len(bars), last_index + 1)
    for i in range(lookback, n - lookback):
        h, l = bars[i]["high"], bars[i]["low"]
        if h > max(bars[j]["high"] for j in range(i - lookback, i)) and \
           h > max(bars[j]["high"] for j in range(i + 1, i + lookback + 1)):
            highs.append({"index": i, "price": h, "confirm_index": i + lookback})
        if l < min(bars[j]["low"] for j in range(i - lookback, i)) and \
           l < min(bars[j]["low"] for j in range(i + 1, i + lookback + 1)):
            lows.append({"index": i, "price": l, "confirm_index": i + lookback})
    return highs, lows


def detect_structure(bars: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Return BOS/CHoCH events, the trend after each bar, and confirmed swings."""
    highs, lows = detect_swings(bars)
    swings = [dict(sw, type="high") for sw in highs] + [dict(sw, type="low") for sw in lows]
    swings.sort(key=lambda s: s["confirm_index"])

    events: List[Dict[str, Any]] = []
    trend_series: List[Optional[str]] = [None] * len(bars)
    trend: Optional[str] = None
    active_high = None
    active_low = None
    high_broken = False
    low_broken = False
    p = 0
    for j in range(len(bars)):
        while p < len(swings) and swings[p]["confirm_index"] <= j:
            sw = swings[p]
            if sw["type"] == "high":
                active_high, high_broken = sw, False
            else:
                active_low, low_broken = sw, False
            p += 1
        c = bars[j]["close"]
        if active_high is not None and not high_broken and c > active_high["price"]:
            kind = "CHoCH" if trend == "down" else "BOS"
            events.append({
                "type": kind, "direction": "up", "price": active_high["price"],
                "bar_time": bars[j]["open_time"], "index": j,
                "swing_index": active_high["index"],
            })
            trend, high_broken = "up", True
        if active_low is not None and not low_broken and c < active_low["price"]:
            kind = "CHoCH" if trend == "up" else "BOS"
            events.append({
                "type": kind, "direction": "down", "price": active_low["price"],
                "bar_time": bars[j]["open_time"], "index": j,
                "swing_index": active_low["index"],
            })
            trend, low_broken = "down", True
        trend_series[j] = trend
    return {"events": events, "trend_series": trend_series, "swing_highs": highs, "swing_lows": lows}


def detect_fvgs(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Three-candle fair value gaps. confirm_index is the bar where the gap is known."""
    out = []
    for i in range(1, len(bars) - 1):
        a, c = bars[i - 1], bars[i + 1]
        mid_close = bars[i]["close"]
        atr_i = atr(bars, i + 1)
        floor = FVG_FLOOR_PCT * abs(mid_close)
        threshold = max(FVG_MIN_ATR * atr_i, floor)
        if c["low"] > a["high"]:
            gap = c["low"] - a["high"]
            if gap >= threshold:
                out.append({"direction": "bullish", "zone_low": a["high"], "zone_high": c["low"],
                            "confirm_index": i + 1, "gap_size": gap, "atr_threshold": threshold})
        if c["high"] < a["low"]:
            gap = a["low"] - c["high"]
            if gap >= threshold:
                out.append({"direction": "bearish", "zone_low": c["high"], "zone_high": a["low"],
                            "confirm_index": i + 1, "gap_size": gap, "atr_threshold": threshold})
    return out


def unmitigated_fvg(bars: List[Dict[str, Any]], fvg: Dict[str, Any], through_index: int) -> bool:
    """True if no bar after the FVG confirm bar closed beyond the far edge."""
    start = fvg["confirm_index"] + 1
    for j in range(start, through_index + 1):
        if fvg["direction"] == "bullish" and bars[j]["close"] < fvg["zone_low"]:
            return False
        if fvg["direction"] == "bearish" and bars[j]["close"] > fvg["zone_high"]:
            return False
    return True


def detect_order_blocks(bars: List[Dict[str, Any]], events: List[Dict[str, Any]],
                        search_window: int = OB_SEARCH_WINDOW) -> List[Dict[str, Any]]:
    """Last opposite candle before each structure break."""
    obs = []
    for ev in events:
        idx = ev["index"]
        start = max(0, idx - search_window)
        for j in range(idx - 1, start - 1, -1):
            o, c = bars[j]["open"], bars[j]["close"]
            if ev["direction"] == "up" and c < o:
                obs.append({"direction": "bullish", "zone_low": bars[j]["low"], "zone_high": bars[j]["high"],
                            "confirm_index": idx, "candle_index": j, "type": "order_block"})
                break
            if ev["direction"] == "down" and c > o:
                obs.append({"direction": "bearish", "zone_low": bars[j]["low"], "zone_high": bars[j]["high"],
                            "confirm_index": idx, "candle_index": j, "type": "order_block"})
                break
    return obs


def unbroken_order_block(bars: List[Dict[str, Any]], ob: Dict[str, Any], through_index: int) -> bool:
    """True if no bar after the order block candle closed beyond the far edge."""
    start = ob["candle_index"] + 1
    for j in range(start, through_index + 1):
        if ob["direction"] == "bullish" and bars[j]["close"] < ob["zone_low"]:
            return False
        if ob["direction"] == "bearish" and bars[j]["close"] > ob["zone_high"]:
            return False
    return True


def state_name(trend: Optional[str]) -> str:
    if trend == "up":
        return "BULLISH"
    if trend == "down":
        return "BEARISH"
    return "NEUTRAL"


def prepare(symbol: str, data: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Pre-compute structure for one instrument. No side effects."""
    m15, h1, h4 = data["m15"], data["h1"], data["h4"]
    m15_s = detect_structure(m15)
    h1_s = detect_structure(h1)
    h4_s = detect_structure(h4)
    return {
        "symbol": symbol, "data": data,
        "m15": m15, "h1": h1, "h4": h4,
        "m15_s": m15_s, "h1_s": h1_s, "h4_s": h4_s,
        "fvgs": detect_fvgs(m15),
        "obs": detect_order_blocks(m15, m15_s["events"]),
        "h1_times": [b["open_time"] for b in h1],
        "h4_times": [b["open_time"] for b in h4],
        "atr_cache": {}, "sweep_cache": {},
    }


def _atr(ctx: Dict[str, Any], i: int) -> float:
    cache = ctx["atr_cache"]
    if i not in cache:
        cache[i] = atr(ctx["m15"], i, ATR_PERIOD)
    return cache[i]


def _bar_sweeps(ctx: Dict[str, Any], j: int, direction: str) -> List[Dict[str, Any]]:
    """All liquidity sweeps that happen on bar j (cached). One bar only."""
    key = (j, direction)
    cache = ctx["sweep_cache"]
    if key in cache:
        return cache[key]
    m15 = ctx["m15"]
    a = _atr(ctx, j)
    out: List[Dict[str, Any]] = []
    if a <= 0 or j < 0 or j >= len(m15):
        cache[key] = out
        return out
    bar = m15[j]
    struct = ctx["m15_s"]
    o, h, l, c = bar["open"], bar["high"], bar["low"], bar["close"]
    if direction == "bullish":
        wick = min(o, c) - l
        if c <= l or wick < REJECTION_MIN_WICK_ATR * a:
            cache[key] = out
            return out
        for sw in struct["swing_lows"]:
            if sw["confirm_index"] >= j:
                break
            level = sw["price"]
            if not (l < level < c):
                continue
            eq = 0
            for sw2 in struct["swing_lows"]:
                if sw2["confirm_index"] >= j:
                    break
                if abs(sw2["price"] - level) <= EQUAL_LEVEL_ATR * a:
                    eq += 1
            out.append({
                "direction": "bullish", "level": level,
                "pool": "equal_lows" if eq >= 2 else "swing_low", "equal_count": eq,
                "bar_index": j, "time": bar["open_time"], "extreme": l,
                "wick_atr": wick / a, "close": c,
            })
    else:
        wick = h - max(o, c)
        if c >= h or wick < REJECTION_MIN_WICK_ATR * a:
            cache[key] = out
            return out
        for sw in struct["swing_highs"]:
            if sw["confirm_index"] >= j:
                break
            level = sw["price"]
            if not (c < level < h):
                continue
            eq = 0
            for sw2 in struct["swing_highs"]:
                if sw2["confirm_index"] >= j:
                    break
                if abs(sw2["price"] - level) <= EQUAL_LEVEL_ATR * a:
                    eq += 1
            out.append({
                "direction": "bearish", "level": level,
                "pool": "equal_highs" if eq >= 2 else "swing_high",
                "equal_count": eq, "bar_index": j, "time": bar["open_time"],
                "extreme": h, "wick_atr": wick / a, "close": c,
            })
    cache[key] = out
    return out


def recent_sweep(ctx: Dict[str, Any], i: int, direction: str) -> Optional[Dict[str, Any]]:
    """Most recent valid sweep in the last SWEEP_LOOKBACK_BARS ending at bar i.

    The sweep must hold: every close after the sweep bar through bar i must stay
    back inside the swept level.
    """
    m15 = ctx["m15"]
    best: Optional[Dict[str, Any]] = None
    best_rank = None
    start = max(0, i - SWEEP_LOOKBACK_BARS + 1)
    for j in range(start, i + 1):
        for sw in _bar_sweeps(ctx, j, direction):
            level = sw["level"]
            if direction == "bullish":
                if any(m15[k]["close"] <= level for k in range(j + 1, i + 1)):
                    continue
            else:
                if any(m15[k]["close"] >= level for k in range(j + 1, i + 1)):
                    continue
            rank = (j, 1 if sw["pool"] in ("equal_lows", "equal_highs") else 0, sw["wick_atr"])
            if best_rank is None or rank > best_rank:
                best, best_rank = sw, rank
    return best


def confirmation(m15: List[Dict[str, Any]], i: int, direction: str,
                 sweep: Dict[str, Any], a: float) -> Optional[Dict[str, Any]]:
    """Strong closed-candle price-action confirmation at bar i."""
    bar = m15[i]
    o, h, l, c = bar["open"], bar["high"], bar["low"], bar["close"]
    rng = h - l
    if rng <= 0 or a <= 0:
        return None
    body = abs(c - o)
    body_ratio = body / rng
    close_pos = (c - l) / rng
    j = sweep["bar_index"]
    if direction == "bullish":
        if not c > o:
            return None
        if body < DISPLACEMENT_BODY_ATR * a and body_ratio < BODY_RATIO_MIN:
            return None
        if close_pos < CLOSE_POSITION_MIN:
            return None
        if j == i:
            if not c > (h + l) / 2.0:
                return None
            beyond_desc = "the sweep candle closed in the upper half of its range"
        else:
            if not c > m15[j]["high"]:
                return None
            beyond_desc = f"the close is above the sweep candle high ({fmt_price(m15[j]['high'])})"
    else:
        if not c < o:
            return None
        if body < DISPLACEMENT_BODY_ATR * a and body_ratio < BODY_RATIO_MIN:
            return None
        if close_pos > (1.0 - CLOSE_POSITION_MIN):
            return None
        if j == i:
            if not c < (h + l) / 2.0:
                return None
            beyond_desc = "the sweep candle closed in the lower half of its range"
        else:
            if not c < m15[j]["low"]:
                return None
            beyond_desc = f"the close is below the sweep candle low ({fmt_price(m15[j]['low'])})"
    return {
        "bar_index": i, "close": c, "open": o, "high": h, "low": l,
        "body_atr": body / a, "body_ratio": body_ratio, "close_pos": close_pos,
        "beyond_desc": beyond_desc,
    }


def supporting_evidence(ctx: Dict[str, Any], i: int, direction: str, entry: float,
                        a: float, h1_idx: int) -> Dict[str, Any]:
    """Optional supporting evidence. None of these is a compulsory entry trigger."""
    m15 = ctx["m15"]
    want = "bullish" if direction == "bullish" else "bearish"
    fvg = None
    for f in ctx["fvgs"]:
        if f["direction"] != want or f["confirm_index"] > i:
            continue
        if i - f["confirm_index"] > FVG_MAX_AGE_BARS:
            continue
        if not unmitigated_fvg(m15, f, i):
            continue
        if direction == "bullish":
            if not (f["zone_high"] <= entry and f["zone_low"] >= entry - SUPPORT_ZONE_MAX_ATR * a):
                continue
        else:
            if not (f["zone_low"] >= entry and f["zone_high"] <= entry + SUPPORT_ZONE_MAX_ATR * a):
                continue
        if fvg is None or f["confirm_index"] > fvg["confirm_index"]:
            fvg = f

    ob = None
    for z in ctx["obs"]:
        if z["direction"] != want or z["confirm_index"] > i:
            continue
        if i - z["confirm_index"] > OB_MAX_AGE_BARS:
            continue
        if not unbroken_order_block(m15, z, i):
            continue
        if direction == "bullish":
            if not (z["zone_high"] <= entry and z["zone_low"] >= entry - SUPPORT_ZONE_MAX_ATR * a):
                continue
        else:
            if not (z["zone_low"] >= entry and z["zone_high"] <= entry + SUPPORT_ZONE_MAX_ATR * a):
                continue
        if ob is None or z["confirm_index"] > ob["confirm_index"]:
            ob = z

    m15_event = None
    for ev in ctx["m15_s"]["events"]:
        if ev["index"] > i:
            break
        if ev["direction"] == want and i - ev["index"] < RECENT_STRUCTURE_BARS:
            m15_event = ev

    h1_event = None
    for ev in ctx["h1_s"]["events"]:
        if ev["index"] > h1_idx:
            break
        if ev["direction"] == want and h1_idx - ev["index"] < H1_RECENT_EVENT_BARS:
            h1_event = ev

    return {"fvg": fvg, "ob": ob, "m15_event": m15_event, "h1_event": h1_event}


def evidence_score(sweep: Dict[str, Any], supp: Dict[str, Any]) -> float:
    """Evidence score out of 8.0. Not a probability of winning."""
    score = REQUIRED_EVIDENCE_SCORE
    if supp.get("m15_event") is not None:
        score += 1.0
    if supp.get("fvg") is not None:
        score += 0.5
    if supp.get("ob") is not None:
        score += 0.5
    if sweep.get("pool") in ("equal_lows", "equal_highs"):
        score += 0.5
    if supp.get("h1_event") is not None:
        score += 0.5
    return round(score, 2)


def confidence_label(score: float) -> str:
    if score >= CONFIDENCE_HIGH_MIN:
        return "HIGH"
    if score >= SUPPORTING_EVIDENCE_MIN:
        return "MEDIUM"
    return "LOW"


def _targets(ctx: Dict[str, Any], i: int, direction: str, entry: float, risk: float,
             a: float, tick: float) -> Tuple[List[float], List[Dict[str, Any]]]:
    """TP1..TP3: at least 1.5R/2.5R/4R; if a genuine opposing liquidity level is
    between that R level and the cap, use the liquidity level instead."""
    d = digits(tick)
    sign = 1.0 if direction == "bullish" else -1.0
    struct = ctx["m15_s"]
    key = "swing_highs" if direction == "bullish" else "swing_lows"
    levels = sorted({
        round(sw["price"], d) for sw in struct[key]
        if sw["confirm_index"] <= i and (sw["price"] - entry) * sign > 0
    }, key=lambda p: (p - entry) * sign)
    tps: List[float] = []
    notes: List[Dict[str, Any]] = []
    prev = entry
    for k, rmin in enumerate(TP_MIN_R):
        mult = rmin
        if k > 0:
            mult = max(mult, abs(prev - entry) / risk + TP_ORDER_GAP_R)
        base = entry + sign * mult * risk
        cap = TP_CAP_R[k]
        chosen, source = base, "r_multiple"
        for p in levels:
            if (p - base) * sign < 0.05 * risk:
                continue
            rr = (p - entry) * sign / risk
            if rr <= cap:
                chosen, source = p, "liquidity_level"
            break
        if tps and (chosen - tps[-1]) * sign <= 0:
            chosen = tps[-1] + sign * 0.05 * risk
        tp = round(chosen, d)
        tps.append(tp)
        notes.append({"tp": tp, "source": source})
        prev = tp
    return tps, notes


def build_plan(symbol: str, direction: str, entry: float, sl_raw: float, ctx: Dict[str, Any],
               i: int, a: float, sweep: Dict[str, Any], supp: Dict[str, Any]) -> Dict[str, Any]:
    spec = INSTRUMENTS[symbol]
    d = digits(spec.tick_size)
    sign = 1.0 if direction == "bullish" else -1.0
    entry_r = round(entry, d)
    sl_r = round(sl_raw, d)
    risk = (entry_r - sl_r) * sign
    if risk <= 0:
        return {"ok": False, "reason": "invalid_stop"}
    if risk > MAX_RISK_ATR * a:
        return {"ok": False, "reason": "stop_too_wide", "risk_atr": round(risk / a, 2)}
    tps, tp_notes = _targets(ctx, i, direction, entry_r, risk, a, spec.tick_size)
    cost_price = spec.spread_price + 2.0 * spec.slippage_ticks * spec.tick_size
    rrs = [round(abs(tp - entry_r) / risk, 4) for tp in tps]
    if rrs[0] < MIN_GROSS_RR - 1e-9:
        return {"ok": False, "reason": "weak_gross_rr", "rr1": rrs[0]}
    net_rr_tp1 = (rrs[0] * risk - cost_price) / (risk + cost_price)
    if net_rr_tp1 < MIN_NET_RR_TP1:
        return {"ok": False, "reason": "weak_net_rr", "net_rr_tp1": round(net_rr_tp1, 3)}
    zone = {"low": entry_r, "high": entry_r, "kind": "entry_price"}
    if supp.get("fvg") is not None:
        zone = {"low": round(supp["fvg"]["zone_low"], d), "high": round(supp["fvg"]["zone_high"], d), "kind": "FVG"}
    elif supp.get("ob") is not None:
        zone = {"low": round(supp["ob"]["zone_low"], d), "high": round(supp["ob"]["zone_high"], d), "kind": "OB"}
    return {
        "ok": True, "entry": entry_r, "stop_loss": sl_r,
        "tp1": tps[0], "tp2": tps[1], "tp3": tps[2],
        "rr1": rrs[0], "rr2": rrs[1], "rr3": rrs[2],
        "risk": round(risk, d), "risk_atr": round(risk / a, 2),
        "cost_price": round(cost_price, 6), "cost_R": round(cost_price / risk, 4),
        "net_rr_tp1": round(net_rr_tp1, 3),
        "allocation": list(ALLOCATION), "be_after_tp1": BE_AFTER_TP1,
        "entry_zone_low": zone["low"], "entry_zone_high": zone["high"], "entry_zone_kind": zone["kind"],
        "tp_notes": tp_notes, "sweep_level": sweep["level"], "sweep_extreme": sweep["extreme"],
    }


def fmt_price(v: float) -> str:
    if abs(v) >= 1000:
        return f"{v:.2f}"
    if abs(v) >= 10:
        return f"{v:.3f}"
    return f"{v:.4f}"


PLAN_REASONS = {
    "invalid_stop": "The stop loss would be on the wrong side of the entry.",
    "stop_too_wide": "The stop distance from entry to the sweep extreme is wider than 3 ATR.",
    "weak_gross_rr": "TP1 would be below 1.5R.",
    "weak_net_rr": "TP1 reward after estimated spread and slippage is below 1.2R.",
}


def _evidence_list(sweep: Dict[str, Any], conf: Dict[str, Any], supp: Dict[str, Any],
                   h4_state: str, h1_state: str, equal_pool: bool) -> List[Dict[str, Any]]:
    ev: List[Dict[str, Any]] = [
        {"name": "H4 directional bias", "ok": True, "weight": 1.0, "required": True, "detail": h4_state},
        {"name": "H1 market structure", "ok": True, "weight": 1.0, "required": True, "detail": h1_state},
        {"name": "Liquidity sweep and rejection", "ok": True, "weight": 1.0, "required": True,
         "detail": f"{sweep['pool'].replace('_', ' ')} at {fmt_price(sweep['level'])}, wick {sweep['wick_atr']:.2f} ATR, close back inside"},
        {"name": "Strong M15 price-action confirmation", "ok": True, "weight": 1.0, "required": True,
         "detail": f"body {conf['body_atr']:.2f} ATR, {conf['body_ratio'] * 100:.0f}% of range, close at {(conf['close_pos'] * 100 if sweep['direction'] == 'bullish' else (1 - conf['close_pos']) * 100):.0f}% from the {'low' if sweep['direction'] == 'bullish' else 'high'} side; {conf['beyond_desc']}"},
    ]
    m15e = supp.get("m15_event")
    ev.append({"name": "M15 BOS/CHoCH (supporting)", "ok": m15e is not None, "weight": 1.0, "required": False,
               "detail": (f"{m15e['type']} {'up' if m15e['direction'] == 'up' else 'down'} at {fmt_price(m15e['price'])}, {m15e['index']} bar index" if m15e else "No recent M15 BOS/CHoCH in this direction")})
    fvg = supp.get("fvg")
    ev.append({"name": "FVG support (supporting)", "ok": fvg is not None, "weight": 0.5, "required": False,
               "detail": (f"unmitigated {fvg['direction']} FVG {fmt_price(fvg['zone_low'])} - {fmt_price(fvg['zone_high'])}" if fvg else "No suitable unmitigated FVG near entry")})
    ob = supp.get("ob")
    ev.append({"name": "Order block support (supporting)", "ok": ob is not None, "weight": 0.5, "required": False,
               "detail": (f"unbroken {ob['direction']} order block {fmt_price(ob['zone_low'])} - {fmt_price(ob['zone_high'])}" if ob else "No suitable unbroken order block near entry")})
    ev.append({"name": "Equal-level liquidity pool swept (supporting)", "ok": equal_pool, "weight": 0.5, "required": False,
               "detail": ("The swept level is an equal-level pool" if equal_pool else "The swept level is a single swing")})
    h1e = supp.get("h1_event")
    ev.append({"name": "H1 BOS/CHoCH (supporting)", "ok": h1e is not None, "weight": 0.5, "required": False,
               "detail": (f"H1 {h1e['type']} {'up' if h1e['direction'] == 'up' else 'down'} at {fmt_price(h1e['price'])}" if h1e else "No recent aligned H1 BOS/CHoCH")})
    return ev


def _notes(symbol: str, m15: List[Dict[str, Any]], i: int, direction: str, sweep: Dict[str, Any],
           conf: Dict[str, Any], supp: Dict[str, Any], h4_state: str, h1_state: str,
           m15_state: str, plan: Dict[str, Any], spec) -> Dict[str, str]:
    bullish = direction == "bullish"
    side = "Sell-side" if bullish else "Buy-side"
    pool_text = "equal lows" if sweep["pool"] == "equal_lows" else "equal highs" if sweep["pool"] == "equal_highs" else "swing low" if bullish else "swing high"
    liquidity = (
        f"{side} liquidity at {fmt_price(sweep['level'])} ({pool_text}) was swept on "
        f"{_iso(sweep['time'])}. The wick was {sweep['wick_atr']:.2f} ATR and the close came back "
        f"{'above' if bullish else 'below'} the level. Later closes stayed back inside the level."
    )
    pa = (
        f"M15 closed-candle confirmation: {'bullish' if bullish else 'bearish'} candle closed at "
        f"{fmt_price(m15[i]['close'])} with a body of {conf['body_atr']:.2f} ATR "
        f"({conf['body_ratio'] * 100:.0f}% of its range). The close is in the "
        f"{'top' if bullish else 'bottom'} {((conf['close_pos'] if bullish else 1 - conf['close_pos']) * 100):.0f}% of the range "
        f"and {conf['beyond_desc']}."
    )
    parts = [f"H4 bias {h4_state}.", f"H1 structure {h1_state}.", f"M15 structure at the close {m15_state}."]
    if supp.get("m15_event"):
        e = supp["m15_event"]
        parts.append(f"Recent M15 {e['type']} {'up' if e['direction'] == 'up' else 'down'} at {fmt_price(e['price'])}.")
    if supp.get("h1_event"):
        e = supp["h1_event"]
        parts.append(f"Recent H1 {e['type']} {'up' if e['direction'] == 'up' else 'down'} at {fmt_price(e['price'])}.")
    structure = " ".join(parts)
    sparts = []
    if supp.get("fvg"):
        f = supp["fvg"]
        sparts.append(f"Unmitigated {f['direction']} FVG at {fmt_price(f['zone_low'])} - {fmt_price(f['zone_high'])} below/above entry.")
    if supp.get("ob"):
        z = supp["ob"]
        sparts.append(f"Unbroken {z['direction']} order block at {fmt_price(z['zone_low'])} - {fmt_price(z['zone_high'])}.")
    if sweep["pool"] in ("equal_lows", "equal_highs"):
        sparts.append("The swept level is an equal-level liquidity pool.")
    if not sparts:
        sparts.append("No suitable FVG or order block near entry. The entry zone shown is the confirmation close.")
    if direction == "bearish":
        sparts = [s.replace("below/above", "above") for s in sparts]
    else:
        sparts = [s.replace("below/above", "below") for s in sparts]
    supporting = " ".join(sparts)
    return {"liquidity": liquidity, "price_action": pa, "structure": structure, "supporting": supporting}


def _iso(ts: int) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def evaluate_at(ctx: Dict[str, Any], i: int) -> Dict[str, Any]:
    """Evaluate closed M15 bar i. Returns BUY, SELL or WAIT with reasons. No look-ahead."""
    symbol = ctx["symbol"]
    m15 = ctx["m15"]
    spec = INSTRUMENTS[symbol]
    res: Dict[str, Any] = {
        "symbol": symbol, "bar_index": i, "bar_time": m15[i]["open_time"] if 0 <= i < len(m15) else None,
        "decision": "WAIT", "reasons": [], "detail": "", "checks": {}, "evidence": [], "signal": None,
    }
    if i < 1 or i >= len(m15):
        res["reasons"] = ["no_data"]
        res["detail"] = "WAIT: no closed M15 bar to evaluate."
        return res

    t_close = m15[i]["open_time"] + 900
    h1_idx = bisect_right(ctx["h1_times"], t_close - 3600) - 1
    h4_idx = bisect_right(ctx["h4_times"], t_close - 14400) - 1
    checks: Dict[str, Any] = {"h4": "UNAVAILABLE", "h1": "UNAVAILABLE", "m15": "UNAVAILABLE"}
    res["checks"] = checks
    if h1_idx < 60 or h4_idx < 40:
        res["reasons"] = ["insufficient_history"]
        res["detail"] = "WAIT: not enough closed H1/H4 history to read structure."
        return res

    a = _atr(ctx, i)
    h4_state = state_name(ctx["h4_s"]["trend_series"][h4_idx])
    h1_state = state_name(ctx["h1_s"]["trend_series"][h1_idx])
    m15_state = state_name(ctx["m15_s"]["trend_series"][i])
    checks.update({"h4": h4_state, "h1": h1_state, "m15": m15_state})
    if a <= 0:
        res["reasons"] = ["atr_unavailable"]
        res["detail"] = "WAIT: ATR is not available for this bar."
        return res
    if h4_state == "NEUTRAL":
        res["reasons"] = ["h4_bias_neutral"]
        res["detail"] = "WAIT: H4 directional bias is neutral. No setup is forced."
        return res

    direction = "bullish" if h4_state == "BULLISH" else "bearish"
    label = "BULLISH" if direction == "bullish" else "BEARISH"
    res["bias_direction"] = direction
    reasons: List[str] = []
    details: List[str] = []

    if h1_state != label:
        reasons.append("h1_structure_not_aligned")
        details.append(f"H1 structure is {h1_state}, not {label}.")

    sweep = recent_sweep(ctx, i, direction)
    if sweep is None:
        reasons.append("no_liquidity_sweep")
        details.append(
            f"No {'sell-side' if direction == 'bullish' else 'buy-side'} liquidity sweep with rejection "
            f"in the last {SWEEP_LOOKBACK_BARS} closed M15 bars."
        )
    checks["sweep"] = None if sweep is None else {
        "level": sweep["level"], "pool": sweep["pool"], "time": sweep["time"],
        "wick_atr": round(sweep["wick_atr"], 2), "bar_index": sweep["bar_index"],
    }

    conf = None
    if sweep is not None:
        conf = confirmation(m15, i, direction, sweep, a)
        if conf is None:
            reasons.append("no_m15_confirmation")
            details.append(
                "No strong closed M15 confirmation candle in the bias direction "
                "(body, close position or close beyond the sweep candle)."
            )
    checks["confirmation"] = None if conf is None else {
        "body_atr": round(conf["body_atr"], 2), "body_ratio": round(conf["body_ratio"], 2),
        "close_pos": round(conf["close_pos"], 2),
    }

    plan = None
    supp = None
    score = None
    conf_label = None
    if sweep is not None and conf is not None:
        entry = round(m15[i]["close"], digits(spec.tick_size))
        sign = 1.0 if direction == "bullish" else -1.0
        sl_raw = sweep["extreme"] - sign * spec.atr_stop_buffer * a
        supp = supporting_evidence(ctx, i, direction, entry, a, h1_idx)
        plan = build_plan(symbol, direction, entry, sl_raw, ctx, i, a, sweep, supp)
        if not plan["ok"]:
            reasons.append(plan["reason"])
            details.append(PLAN_REASONS.get(plan["reason"], plan["reason"]))
            plan = None
        else:
            score = evidence_score(sweep, supp)
            conf_label = confidence_label(score)
            checks["confidence"] = {"score": score, "label": conf_label}
            if score < SUPPORTING_EVIDENCE_MIN:
                reasons.append("supporting_evidence_missing")
                details.append(
                    "Required evidence is present, but no supporting evidence "
                    "(M15/H1 BOS or CHoCH, FVG, order block or equal-level pool) is available."
                )

    res["checks"] = checks
    if reasons or plan is None or sweep is None or conf is None or supp is None or score is None or conf_label is None:
        res["reasons"] = reasons or ["no_setup"]
        res["detail"] = "WAIT: " + (" ".join(details) if details else "Setup evidence is incomplete.")
        return res

    equal_pool = sweep["pool"] in ("equal_lows", "equal_highs")
    evidence = _evidence_list(sweep, conf, supp, h4_state, h1_state, equal_pool)
    notes = _notes(symbol, m15, i, direction, sweep, conf, supp, h4_state, h1_state, m15_state, plan, spec)
    decision = "BUY" if direction == "bullish" else "SELL"
    checks["entry_zone"] = {"low": plan["entry_zone_low"], "high": plan["entry_zone_high"], "kind": plan["entry_zone_kind"]}
    res.update({
        "decision": decision,
        "reasons": [],
        "detail": f"{decision} setup confirmed: {notes['liquidity']} {notes['price_action']}",
        "evidence": evidence,
        "signal": {
            "symbol": symbol, "direction": decision, "signal_time": m15[i]["open_time"], "bar_index": i,
            "h4_state": h4_state, "h1_state": h1_state, "m15_state": m15_state,
            "confidence_label": conf_label, "confidence_score": score,
            "liquidity_note": notes["liquidity"], "pa_note": notes["price_action"],
            "structure_note": notes["structure"], "supporting_note": notes["supporting"],
            "evidence": evidence, "plan": plan,
        },
    })
    return res
