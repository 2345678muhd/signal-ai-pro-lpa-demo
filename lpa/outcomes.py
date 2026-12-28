"""Demo outcome simulator and metrics for the LPA engine.

Rules are fixed before looking at results:
- entry at the open of the next M15 bar after the confirmation bar closes
- stop loss checked before targets in every bar (conservative)
- TP1/TP2/TP3 take 40% / 40% / 20% of the position
- after TP1 the stop moves to break-even
- remainder closed at the close after MAX_HOLD_BARS M15 bars (24 hours)
- round-turn cost = published spread + 2 x slippage ticks, subtracted in R
- no order execution; this is a recorder/simulator only
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from .config import BE_AFTER_TP1, DEMO_RISK_PER_TRADE, MAX_HOLD_BARS


def simulate(bars: List[Dict[str, Any]], bar_index: int, plan: Dict[str, Any],
             mode: str = "live") -> Dict[str, Any]:
    """Simulate one accepted signal.

    mode='backtest' closes the remainder at the hold timeout.
    mode='live' leaves an unfinished trade PENDING or OPEN for the demo page.
    """
    i = bar_index
    direction = plan["direction"]
    sl = plan["stop_loss"]
    tps = [plan["tp1"], plan["tp2"], plan["tp3"]]
    rrs = [plan.get("rr1", 1.5), plan.get("rr2", 2.5), plan.get("rr3", 4.0)]
    weights = plan.get("allocation") or [0.40, 0.40, 0.20]
    cost_R = plan["cost_R"]
    n = len(bars)
    base: Dict[str, Any] = {
        "bar_index": i, "direction": direction,
        "entry": plan["entry"], "stop_loss": sl,
        "tp1": tps[0], "tp2": tps[1], "tp3": tps[2], "cost_R": cost_R,
        "status": "MISSED", "outcome": "MISSED", "net_R": 0.0, "gross_R": 0.0,
        "tp1_hit": False, "tp2_hit": False, "tp3_hit": False, "sl_hit": False,
        "exit_reason": None, "exit_bar": None, "exit_time": None,
        "fill_time": None, "fill_price": None, "exit_price": None,
        "last_price": None, "last_bar_time": None,
    }
    # 1. Entry at the next bar open.
    fill_idx = i + 1
    if fill_idx > n - 1:
        if mode == "live":
            base.update({"status": "PENDING", "outcome": "PENDING"})
        else:
            base["exit_bar"] = i + 1
        return base
    fill_price = bars[fill_idx]["open"]
    base["status"] = "FILLED"
    base["fill_time"] = bars[fill_idx]["open_time"]
    base["fill_price"] = fill_price
    fill_risk = abs(fill_price - sl)
    if fill_risk <= 0:
        base.update({"status": "CLOSED", "outcome": "INVALID", "exit_reason": "INVALID",
                     "exit_bar": fill_idx, "exit_price": fill_price})
        return base

    stop = sl
    tp_hit = [False, False, False]
    exit_reason: Optional[str] = None
    exit_idx: Optional[int] = None
    exit_price: Optional[float] = None
    timeout_idx = fill_idx + MAX_HOLD_BARS
    end_idx = min(n - 1, timeout_idx)
    timeout_reached = (n - 1) >= timeout_idx

    for j in range(fill_idx, end_idx + 1):
        b = bars[j]
        if direction == "BUY":
            # Stop first (conservative).
            if b["open"] <= stop:
                exit_price, exit_idx, exit_reason = b["open"], j, ("SL" if stop == sl else "BE")
                break
            if b["low"] <= stop:
                exit_price, exit_idx, exit_reason = stop, j, ("SL" if stop == sl else "BE")
                break
            for k in range(3):
                if not tp_hit[k] and b["high"] >= tps[k]:
                    tp_hit[k] = True
                    if k == 0 and BE_AFTER_TP1:
                        stop = fill_price
                        if b["low"] <= fill_price:
                            exit_price, exit_idx, exit_reason = fill_price, j, "BE"
                            break
            if exit_reason:
                break
        else:
            if b["open"] >= stop:
                exit_price, exit_idx, exit_reason = b["open"], j, ("SL" if stop == sl else "BE")
                break
            if b["high"] >= stop:
                exit_price, exit_idx, exit_reason = stop, j, ("SL" if stop == sl else "BE")
                break
            for k in range(3):
                if not tp_hit[k] and b["low"] <= tps[k]:
                    tp_hit[k] = True
                    if k == 0 and BE_AFTER_TP1:
                        stop = fill_price
                        if b["high"] >= fill_price:
                            exit_price, exit_idx, exit_reason = fill_price, j, "BE"
                            break
            if exit_reason:
                break

    if exit_reason is None and mode == "live" and not timeout_reached:
        b = bars[end_idx]
        sign0 = 1.0 if direction == "BUY" else -1.0
        parts0 = sum(weights[k] * rrs[k] for k in range(3) if tp_hit[k])
        used0 = sum(weights[k] for k in range(3) if tp_hit[k])
        mark = (b["close"] - fill_price) * sign0 / fill_risk
        gross0 = parts0 + max(0.0, 1.0 - used0) * mark
        base.update({
            "status": "OPEN", "outcome": "OPEN", "exit_reason": None,
            "exit_bar": None, "exit_time": None, "exit_price": None,
            "tp1_hit": tp_hit[0], "tp2_hit": tp_hit[1], "tp3_hit": tp_hit[2],
            "sl_hit": False, "gross_R": round(gross0, 4),
            "net_R": round(gross0 - cost_R, 4), "fill_risk": fill_risk,
            "last_price": b["close"], "last_bar_time": b["open_time"],
        })
        return base

    if exit_reason is None:
        b = bars[end_idx]
        exit_price, exit_idx, exit_reason = b["close"], end_idx, "TIMEOUT"

    sign = 1.0 if direction == "BUY" else -1.0
    if not any(tp_hit):
        if exit_reason == "SL":
            gross = -1.0
        else:
            gross = (exit_price - fill_price) * sign / fill_risk
    else:
        parts = 0.0
        used_weight = 0.0
        for k in range(3):
            if tp_hit[k]:
                parts += weights[k] * rrs[k]
                used_weight += weights[k]
        remaining = max(0.0, 1.0 - used_weight)
        if exit_reason == "TIMEOUT":
            parts += remaining * ((exit_price - fill_price) * sign / fill_risk)
        gross = parts
    net_R = gross - cost_R

    base.update({
        "status": "CLOSED", "exit_reason": exit_reason,
        "exit_bar": exit_idx, "exit_time": bars[exit_idx]["open_time"],
        "exit_price": exit_price, "tp1_hit": tp_hit[0], "tp2_hit": tp_hit[1],
        "tp3_hit": tp_hit[2], "sl_hit": exit_reason == "SL", "fill_risk": fill_risk,
        "gross_R": round(gross, 4), "net_R": round(net_R, 4),
    })
    if tp_hit[2]:
        base["outcome"] = "TP3"
    elif tp_hit[1]:
        base["outcome"] = "TP2+" + ("BE" if exit_reason == "BE" else "SL" if exit_reason == "SL" else "TIMEOUT")
    elif tp_hit[0]:
        base["outcome"] = "TP1+" + ("BE" if exit_reason == "BE" else exit_reason or "")
    elif exit_reason == "SL":
        base["outcome"] = "LOSS"
    elif exit_reason == "TIMEOUT":
        base["outcome"] = "WIN_TIMEOUT" if gross > 0 else "LOSS_TIMEOUT" if gross < 0 else "BE_TIMEOUT"
    else:
        base["outcome"] = exit_reason
    return base


def compute_metrics(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    closed = [t for t in trades if t["status"] == "CLOSED" and t.get("outcome") != "INVALID"]
    n = len(closed)
    wins = [t for t in closed if t["net_R"] > 0]
    net_total = sum(t["net_R"] for t in closed)
    gross_win = sum(t["net_R"] for t in closed if t["net_R"] > 0)
    gross_loss = abs(sum(t["net_R"] for t in closed if t["net_R"] < 0))
    ordered = sorted(closed, key=lambda t: t["exit_bar"] if t.get("exit_bar") is not None else 0)
    cum = 0.0
    peak = 0.0
    max_dd_R = 0.0
    for t in ordered:
        cum += t["net_R"]
        peak = max(peak, cum)
        max_dd_R = max(max_dd_R, peak - cum)
    return {
        "closed_trades": n,
        "wins": len(wins),
        "losses": sum(1 for t in closed if t["net_R"] < 0),
        "breakeven_exits": sum(1 for t in closed if t.get("exit_reason") == "BE"),
        "win_rate_pct": round(100.0 * len(wins) / n, 1) if n else None,
        "tp1_rate_pct": round(100.0 * sum(1 for t in closed if t["tp1_hit"]) / n, 1) if n else None,
        "tp2_rate_pct": round(100.0 * sum(1 for t in closed if t["tp2_hit"]) / n, 1) if n else None,
        "tp3_rate_pct": round(100.0 * sum(1 for t in closed if t["tp3_hit"]) / n, 1) if n else None,
        "stop_loss_rate_pct": round(100.0 * sum(1 for t in closed if t["sl_hit"] and not t["tp1_hit"]) / n, 1) if n else None,
        "net_R": round(net_total, 2),
        "avg_R": round(net_total / n, 3) if n else None,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "max_drawdown_R": round(max_dd_R, 2),
        "max_drawdown_pct_1pct_risk": round(max_dd_R * DEMO_RISK_PER_TRADE * 100.0, 2),
        "avg_cost_R": round(sum(t["cost_R"] for t in closed) / n, 3) if n else None,
        "tp3_count": sum(1 for t in closed if t["tp3_hit"]),
    }
