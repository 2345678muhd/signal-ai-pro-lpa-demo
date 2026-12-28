"""Historical replay (logic test) of the LPA engine on 60 days of closed M15 data.

Runs the same evaluate_at logic bar by bar, accepts a signal only when no other
signal for that symbol is open (same rule as the live recorder), and simulates
outcomes with the same simulator. This is a logic test and a historical
reference, NOT the forward demo. Rules were fixed before the first run and
were not tuned on this data.

Run:  python3 -m lpa.replay
Writes lpa/replay_summary.json.
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Dict, List

from . import analysis as an
from . import feed
from . import outcomes as oc
from .config import SYMBOLS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def replay_symbol(symbol: str, now_ts: float) -> Dict[str, Any]:
    data = feed.load_symbol(symbol, now_ts)
    m15 = data["m15"]
    ctx = an.prepare(symbol, data)
    trades: List[Dict[str, Any]] = []
    busy_until = -1
    start = 100
    for i in range(start, len(m15)):
        if i <= busy_until:
            continue
        res = an.evaluate_at(ctx, i)
        if res["decision"] not in ("BUY", "SELL") or not res.get("signal"):
            continue
        sig = res["signal"]
        plan = dict(sig["plan"])
        plan["direction"] = sig["direction"]
        tr = oc.simulate(m15, i, plan, mode="backtest")
        tr["signal_time"] = sig["signal_time"]
        tr["symbol"] = symbol
        trades.append(tr)
        busy_until = tr["exit_bar"] if tr.get("exit_bar") is not None else i + 1
    return {"ctx": ctx, "trades": trades, "symbol": symbol, "data": data}


def main() -> int:
    now_ts = time.time()
    out_path = os.environ.get("LPA_REPLAY_OUT") or os.path.join(ROOT, "lpa", "replay_summary.json")
    all_trades: List[Dict[str, Any]] = []
    per_symbol: Dict[str, Any] = {}
    span = {}
    for sym in SYMBOLS:
        t0 = time.time()
        r = replay_symbol(sym, now_ts)
        trades = r["trades"]
        all_trades.extend(trades)
        m15 = r["data"]["m15"]
        mm = oc.compute_metrics(trades)
        mm["published_signals"] = len(trades)
        mm["wins"] = sum(1 for t in trades if t["status"] == "CLOSED" and t["net_R"] > 0)
        mm["losses"] = sum(1 for t in trades if t["status"] == "CLOSED" and t["net_R"] < 0)
        mm["m15_bars"] = len(m15)
        per_symbol[sym] = mm
        span[sym] = f"{feed.iso(m15[0]['open_time'])} -> {feed.iso(m15[-1]['open_time'])}"
        print(f"{sym}: M15 bars {len(m15)}, signals {len(trades)}, closed {mm['closed_trades']}, "
              f"net_R {mm['net_R']}, took {time.time() - t0:.1f}s", flush=True)
    overall = oc.compute_metrics(all_trades)
    overall["published_signals"] = len(all_trades)
    overall["wins"] = sum(1 for t in all_trades if t["status"] == "CLOSED" and t["net_R"] > 0)
    overall["losses"] = sum(1 for t in all_trades if t["status"] == "CLOSED" and t["net_R"] < 0)
    summary = {
        "generated_at": feed.iso(now_ts),
        "note": ("Historical replay on 60 days of closed M15 proxy data with the same rules and costs as the forward demo. "
                 "Rules were fixed before the first run and were not tuned. Past results do not predict future results."),
        "coverage": span,
        "overall": overall,
        "per_symbol": per_symbol,
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print("wrote", out_path, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
