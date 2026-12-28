"""Phone notification for a new confirmed LPA signal (ntfy.sh, free, no account).

The demo sends one HTTP POST to the public ntfy.sh server for the configured
topic. The user subscribes to the same topic in the free ntfy app on iPhone.
If the topic is empty or the request fails, the signal is still saved and the
failure is recorded in the demo database. Failure never stops a scan.
"""

from __future__ import annotations

import os
import urllib.parse
import urllib.request
from typing import Any, Dict, Tuple

from .config import NTFY_SERVER, NTFY_TOPIC, PAGE_URL


def _topic() -> str:
    raw = os.environ.get("LPA_NTFY_TOPIC")
    topic = NTFY_TOPIC if raw is None else raw
    return (topic or "").strip()


def topic_name() -> str:
    return _topic()


def topic_url() -> str:
    t = _topic()
    if not t:
        return ""
    return f"https://ntfy.sh/{urllib.parse.quote(t)}"


def _fmt(v: Any, nd: int = 2) -> str:
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return "-"


def format_signal_message(sig: Dict[str, Any]) -> Tuple[str, str]:
    d = sig["direction"]
    title = f"SIGNAL AI PRO LPA: {sig['symbol']} {d}"
    lines = [
        "DEMO ONLY - no orders, no EA, no AutoPilot.",
        "",
        f"{sig['symbol']}  {d}  ({sig['confidence_label']} confidence, evidence score {_fmt(sig['confidence_score'], 1)}/8)",
        f"Entry price: {_fmt(sig['entry'])} (confirmation close; demo fill at next bar open)",
        f"Stop loss: {_fmt(sig['stop_loss'])}",
        f"TP1: {_fmt(sig['tp1'])} (RR {_fmt(sig['rr1'], 2)})",
        f"TP2: {_fmt(sig['tp2'])} (RR {_fmt(sig['rr2'], 2)})",
        f"TP3: {_fmt(sig['tp3'])} (RR {_fmt(sig['rr3'], 2)})",
        f"H4: {sig['h4_state']} | H1: {sig['h1_state']} | M15: confirmed",
        f"Liquidity: {sig['liquidity_note']}",
        f"Price action: {sig['pa_note']}",
        f"Supporting: {sig['supporting_note']}",
        f"Data: {sig['data_status']} - {sig['data_source']} - {sig['last_update']}",
        f"Signal bar closed: {sig.get('signal_bar_iso', '-')}",
        f"Demo page: {PAGE_URL}",
    ]
    return title, "\n".join(lines)


def send_ntfy(title: str, message: str, priority: str = "default") -> Tuple[bool, str]:
    """POST one message to ntfy.sh. Returns (ok, detail). Never raises."""
    topic = _topic()
    if not topic:
        return False, "notifications disabled (empty topic)"
    url = f"{NTFY_SERVER}/{urllib.parse.quote(topic)}"
    headers = {
        "Title": title.encode("ascii", "ignore").decode("ascii") or "SIGNAL AI PRO LPA",
        "Priority": priority,
        "Click": PAGE_URL,
        "User-Agent": "SignalAIPro-LPA/1.0",
    }
    req = urllib.request.Request(url, data=message.encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = resp.read().decode("utf-8", "ignore")[:200]
            return bool(200 <= resp.status < 300), f"http {resp.status}: {body}"
    except Exception as exc:  # network failure must not stop the scan
        return False, f"{type(exc).__name__}: {str(exc)[:160]}"


def notify_signal(sig: Dict[str, Any]) -> Tuple[bool, str]:
    title, message = format_signal_message(sig)
    return send_ntfy(title, message, priority="high" if sig.get("confidence_label") == "HIGH" else "default")
