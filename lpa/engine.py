"""LPA demo recorder engine.

- Scans BTCUSD, XAUUSD and USOIL on each new closed M15 bar.
- Publishes BUY / SELL signals when the evidence is complete, otherwise WAIT.
- Records every signal and tracks its demo outcome from closed candles.
- Sends a free ntfy.sh phone notification when a new signal is published.
- Demo only: no orders, no EA, no AutoPilot. USOIL stays signal-only.

This engine is independent from V3/S0, Screenshot Analysis and Phase 6.
"""

from __future__ import annotations

import json
import os
import threading
import time
import traceback
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import analysis as an
from . import feed
from . import notify
from . import outcomes as oc
from . import store
from .config import INSTRUMENTS, SYMBOLS

ALLOW_DELAYED = os.environ.get("LPA_ALLOW_DELAYED", "0") == "1"
_lock = threading.Lock()


def iso_utc(ts: Optional[int]) -> str:
    if ts is None:
        return "-"
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def data_status(last_bar_open: Optional[int], fetched_ok: bool, now_ts: Optional[float] = None) -> str:
    """Truthful feed status from the age of the last closed M15 bar."""
    if last_bar_open is None:
        return "UNAVAILABLE"
    now_ts = time.time() if now_ts is None else now_ts
    age = now_ts - (last_bar_open + 900)
    if fetched_ok and age <= 1200:
        return "LIVE"
    if fetched_ok and age <= 3600:
        return "DELAYED"
    if age <= 86400:
        return "STALE"
    return "OFFLINE"


def _load_symbol(symbol: str) -> Dict[str, Any]:
    try:
        data = feed.load_symbol(symbol)
        return {"m15": data["m15"], "h1": data["h1"], "h4": data["h4"], "fetched_ok": True, "note": ""}
    except Exception as exc:
        return {"m15": [], "h1": [], "h4": [], "fetched_ok": False, "note": f"{type(exc).__name__}: {str(exc)[:200]}"}


def _plan_from_row(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "direction": row["direction"], "entry": row["entry"], "stop_loss": row["stop_loss"],
        "tp1": row["tp1"], "tp2": row["tp2"], "tp3": row["tp3"],
        "rr1": row["rr1"], "rr2": row["rr2"], "rr3": row["rr3"],
        "risk": row["risk"], "cost_R": row["cost_R"], "allocation": [0.40, 0.40, 0.20],
    }


def _signal_row(res_sig: Dict[str, Any], status: str, source: str, update_time: str) -> Dict[str, Any]:
    plan = res_sig["plan"]
    return {
        "symbol": res_sig["symbol"], "direction": res_sig["direction"],
        "signal_time": res_sig["signal_time"], "bar_index": res_sig["bar_index"],
        "entry": plan["entry"], "entry_zone_low": plan["entry_zone_low"],
        "entry_zone_high": plan["entry_zone_high"], "entry_zone_kind": plan["entry_zone_kind"],
        "stop_loss": plan["stop_loss"], "tp1": plan["tp1"], "tp2": plan["tp2"], "tp3": plan["tp3"],
        "rr1": plan["rr1"], "rr2": plan["rr2"], "rr3": plan["rr3"],
        "risk": plan["risk"], "cost_R": plan["cost_R"], "net_rr_tp1": plan["net_rr_tp1"],
        "confidence_label": res_sig["confidence_label"], "confidence_score": res_sig["confidence_score"],
        "h4_state": res_sig["h4_state"], "h1_state": res_sig["h1_state"], "m15_state": res_sig["m15_state"],
        "liquidity_note": res_sig["liquidity_note"], "pa_note": res_sig["pa_note"],
        "structure_note": res_sig["structure_note"], "supporting_note": res_sig["supporting_note"],
        "evidence_json": json.dumps(res_sig["evidence"], default=str),
        "data_status": status, "data_source": source, "last_update": update_time,
    }


def scan_once(verbose: bool = False) -> Dict[str, Any]:
    """One full scan of the three instruments. Safe to call repeatedly."""
    with _lock:
        store.init_db()
        summary: Dict[str, Any] = {"time": time.time(), "instruments": {}, "new_signals": [], "decisions": {}}
        for sym in SYMBOLS:
            try:
                spec = INSTRUMENTS[sym]
                source = f"Yahoo Finance {spec.yahoo}"
                loaded = _load_symbol(sym)
                m15, h1, h4 = loaded["m15"], loaded["h1"], loaded["h4"]
                last_bar = m15[-1]["open_time"] if m15 else None
                last_price = m15[-1]["close"] if m15 else None
                status = data_status(last_bar, loaded["fetched_ok"])
                store.save_scan(sym, status, last_bar, last_price, source, loaded["note"])
                summary["instruments"][sym] = {"status": status, "bars": len(m15), "note": loaded["note"]}
                if not m15:
                    summary["decisions"][sym] = "WAIT (no data)"
                    store.insert_decision(sym, int(time.time() // 900) * 900, "WAIT", "data_unavailable",
                                          f"WAIT: no market data is available for {sym} ({status}).", "{}")
                    continue

                # 1. Update outcomes for open signals of this symbol.
                for row in store.open_signals(sym):
                    sim = oc.simulate(m15, row["bar_index"], _plan_from_row(row), mode="live")
                    store.update_signal(row["id"], sim)

                # 2. Evaluate the latest closed bar once per bar, only when data is fresh enough.
                last_eval = store.get_meta(f"eval:{sym}")
                if last_eval is not None and int(last_eval) >= last_bar:
                    summary["decisions"][sym] = store.get_meta(f"decision:{sym}", "WAIT")
                    continue
                eval_ok = status == "LIVE" or (ALLOW_DELAYED and status == "DELAYED")
                if not eval_ok:
                    detail = f"WAIT: market data status is {status}. No signal is evaluated on stale data."
                    store.insert_decision(sym, last_bar, "WAIT", f"data_{status.lower()}", detail, "{}")
                    summary["decisions"][sym] = "WAIT (data)"
                    continue
                if store.open_signals(sym):
                    detail = "WAIT: an earlier signal for this instrument is still open. One open signal per instrument."
                    store.insert_decision(sym, last_bar, "WAIT", "open_signal_active", detail,
                                          json.dumps({"h4": None, "h1": None, "m15": None}))
                    store.set_meta(f"eval:{sym}", str(last_bar))
                    store.set_meta(f"decision:{sym}", "WAIT (open signal)")
                    summary["decisions"][sym] = "WAIT (open signal)"
                    continue

                ctx = an.prepare(sym, {"m15": m15, "h1": h1, "h4": h4})
                res = an.evaluate_at(ctx, len(m15) - 1)
                checks_json = json.dumps(res.get("checks", {}), default=str)
                store.insert_decision(sym, res["bar_time"], res["decision"],
                                      ",".join(res["reasons"]), res["detail"], checks_json)
                store.set_meta(f"eval:{sym}", str(last_bar))
                store.set_meta(f"decision:{sym}", res["decision"])
                summary["decisions"][sym] = res["decision"]
                if res["decision"] in ("BUY", "SELL") and res.get("signal"):
                    update_time = now_iso()
                    row = _signal_row(res["signal"], status, source, update_time)
                    inserted = store.insert_signal(row)
                    if inserted:
                        new_row = next((r for r in store.all_signals(5) if
                                        r["symbol"] == sym and r["signal_time"] == row["signal_time"]), None)
                        notif_sig = dict(row)
                        notif_sig["signal_bar_iso"] = iso_utc(row["signal_time"])
                        ok, detail = notify.notify_signal(notif_sig)
                        store.insert_notification(new_row["id"] if new_row else None, ok, detail)
                        summary["new_signals"].append({
                            "symbol": sym, "direction": row["direction"],
                            "signal_time": row["signal_time"], "entry": row["entry"],
                            "stop_loss": row["stop_loss"], "tp1": row["tp1"],
                            "tp2": row["tp2"], "tp3": row["tp3"],
                            "confidence": row["confidence_label"],
                            "notified": ok, "notify_detail": detail,
                        })
            except Exception as exc:  # one instrument must not stop the others
                summary["instruments"][sym] = {"status": "ERROR", "note": str(exc)[:200]}
                if verbose:
                    traceback.print_exc()
        return summary


def stats() -> Dict[str, Any]:
    store.init_db()
    rows = store.all_signals()
    closed_rows = [r for r in rows if r["status"] == "CLOSED"]
    open_now = [r for r in rows if r["status"] in ("PENDING", "FILLED", "OPEN")]

    def as_trade(r: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "status": "CLOSED", "outcome": r["outcome"], "net_R": float(r["net_R"] or 0.0),
            "gross_R": float(r["gross_R"] or 0.0), "tp1_hit": bool(r["tp1_hit"]),
            "tp2_hit": bool(r["tp2_hit"]), "tp3_hit": bool(r["tp3_hit"]), "sl_hit": bool(r["sl_hit"]),
            "exit_reason": r["exit_reason"], "exit_bar": r["exit_time"] or r["signal_time"],
            "cost_R": r["cost_R"] or 0.0, "signal_time": r["signal_time"],
        }

    def metrics(subset: List[Dict[str, Any]]) -> Dict[str, Any]:
        return oc.compute_metrics([as_trade(r) for r in subset])

    overall = metrics(closed_rows)
    overall["published_signals"] = len(rows)
    overall["open_positions"] = len(open_now)
    overall["pending_entries"] = sum(1 for r in open_now if r["status"] == "PENDING")

    per_symbol: Dict[str, Any] = {}
    for sym in SYMBOLS:
        sub = [r for r in closed_rows if r["symbol"] == sym]
        mm = metrics(sub)
        mm["published_signals"] = sum(1 for r in rows if r["symbol"] == sym)
        mm["open_positions"] = sum(1 for r in open_now if r["symbol"] == sym)
        per_symbol[sym] = mm

    conn = store.connect()
    wait_count = conn.execute("SELECT COUNT(*) AS c FROM decisions WHERE decision='WAIT'").fetchone()["c"]
    decisions_count = conn.execute("SELECT COUNT(*) AS c FROM decisions").fetchone()["c"]
    last_scan = conn.execute("SELECT MAX(ts) AS t FROM scans").fetchone()["t"]
    conn.close()
    return {
        "overall": overall, "per_symbol": per_symbol,
        "wait_count": wait_count, "decisions_count": decisions_count,
        "last_scan": last_scan, "signals_total": len(rows),
        "notifications": store.notification_summary(8),
        "notify_topic": notify.topic_name(),
    }


def evaluate_latest_only(symbol: str) -> Optional[Dict[str, Any]]:
    """Small helper for tests: fetch and evaluate the latest closed bar without saving."""
    loaded = _load_symbol(symbol)
    if not loaded["m15"]:
        return None
    ctx = an.prepare(symbol, {"m15": loaded["m15"], "h1": loaded["h1"], "h4": loaded["h4"]})
    return an.evaluate_at(ctx, len(loaded["m15"]) - 1)
