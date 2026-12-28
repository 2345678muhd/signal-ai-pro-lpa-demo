"""SQLite store for the LPA demo recorder (separate demo database).

This database is only for the Liquidity + Price Action demo. It is not the
production database and it is not shared with the Phase 6 V3 demo database.
"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def db_path() -> str:
    return os.environ.get("LPA_DB_PATH") or os.path.join(ROOT, "lpa_data", "lpa.sqlite")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect() -> sqlite3.Connection:
    path = db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = connect()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS scans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT, symbol TEXT, data_status TEXT, last_bar INTEGER,
            last_price REAL, source TEXT, note TEXT
        );
        CREATE TABLE IF NOT EXISTS signals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT, direction TEXT, signal_time INTEGER, bar_index INTEGER,
            entry REAL, entry_zone_low REAL, entry_zone_high REAL, entry_zone_kind TEXT,
            stop_loss REAL, tp1 REAL, tp2 REAL, tp3 REAL,
            rr1 REAL, rr2 REAL, rr3 REAL, risk REAL, cost_R REAL, net_rr_tp1 REAL,
            confidence_label TEXT, confidence_score REAL,
            h4_state TEXT, h1_state TEXT, m15_state TEXT,
            liquidity_note TEXT, pa_note TEXT, structure_note TEXT, supporting_note TEXT,
            evidence_json TEXT, data_status TEXT, data_source TEXT, last_update TEXT,
            status TEXT, fill_time INTEGER, fill_price REAL,
            exit_time INTEGER, exit_price REAL, exit_reason TEXT,
            tp1_hit INTEGER DEFAULT 0, tp2_hit INTEGER DEFAULT 0, tp3_hit INTEGER DEFAULT 0,
            sl_hit INTEGER DEFAULT 0, gross_R REAL, net_R REAL,
            outcome TEXT, last_price REAL, last_bar_time INTEGER,
            created_at TEXT, updated_at TEXT,
            UNIQUE(symbol, signal_time)
        );
        CREATE TABLE IF NOT EXISTS decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            symbol TEXT, bar_time INTEGER, decision TEXT, reasons TEXT,
            detail TEXT, checks_json TEXT, created_at TEXT, updated_at TEXT,
            UNIQUE(symbol, bar_time)
        );
        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT, signal_id INTEGER, ok INTEGER, detail TEXT
        );
        CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
        """
    )
    conn.commit()
    conn.close()


def get_meta(key: str, default: Optional[str] = None) -> Optional[str]:
    conn = connect()
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_meta(key: str, value: str) -> None:
    conn = connect()
    conn.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, value))
    conn.commit()
    conn.close()


def save_scan(symbol: str, data_status: str, last_bar: Optional[int], last_price: Optional[float],
              source: str, note: str = "") -> None:
    conn = connect()
    conn.execute("INSERT INTO scans(ts,symbol,data_status,last_bar,last_price,source,note) VALUES(?,?,?,?,?,?,?)",
                 (_now_iso(), symbol, data_status, last_bar, last_price, source, note))
    conn.commit()
    conn.close()


SIGNAL_COLUMNS = (
    "symbol", "direction", "signal_time", "bar_index",
    "entry", "entry_zone_low", "entry_zone_high", "entry_zone_kind",
    "stop_loss", "tp1", "tp2", "tp3", "rr1", "rr2", "rr3", "risk", "cost_R", "net_rr_tp1",
    "confidence_label", "confidence_score", "h4_state", "h1_state", "m15_state",
    "liquidity_note", "pa_note", "structure_note", "supporting_note",
    "evidence_json", "data_status", "data_source", "last_update",
    "status", "created_at", "updated_at",
)


def insert_signal(row: Dict[str, Any]) -> bool:
    conn = connect()
    now = _now_iso()
    values = [row.get(c) for c in SIGNAL_COLUMNS]
    values[SIGNAL_COLUMNS.index("status")] = "PENDING"
    values[SIGNAL_COLUMNS.index("created_at")] = now
    values[SIGNAL_COLUMNS.index("updated_at")] = now
    placeholders = ",".join("?" for _ in SIGNAL_COLUMNS)
    cur = conn.execute(
        f"INSERT OR IGNORE INTO signals({','.join(SIGNAL_COLUMNS)}) VALUES({placeholders})",
        values,
    )
    conn.commit()
    inserted = cur.rowcount > 0
    conn.close()
    return inserted


def update_signal(signal_id: int, sim: Dict[str, Any]) -> None:
    conn = connect()
    conn.execute(
        """UPDATE signals SET status=?, fill_time=?, fill_price=?, exit_time=?, exit_price=?,
           exit_reason=?, tp1_hit=?, tp2_hit=?, tp3_hit=?, sl_hit=?, gross_R=?, net_R=?,
           outcome=?, last_price=?, last_bar_time=?, updated_at=? WHERE id=?""",
        (sim.get("status"), sim.get("fill_time"), sim.get("fill_price"),
         sim.get("exit_time"), sim.get("exit_price"), sim.get("exit_reason"),
         int(bool(sim.get("tp1_hit"))), int(bool(sim.get("tp2_hit"))), int(bool(sim.get("tp3_hit"))),
         int(bool(sim.get("sl_hit"))), sim.get("gross_R"), sim.get("net_R"),
         sim.get("outcome"), sim.get("last_price"), sim.get("last_bar_time"),
         _now_iso(), signal_id),
    )
    conn.commit()
    conn.close()


def insert_decision(symbol: str, bar_time: int, decision: str, reasons: str, detail: str,
                    checks_json: str = "{}") -> None:
    conn = connect()
    now = _now_iso()
    conn.execute(
        """INSERT INTO decisions(symbol, bar_time, decision, reasons, detail, checks_json, created_at, updated_at)
           VALUES(?,?,?,?,?,?,?,?)
           ON CONFLICT(symbol, bar_time) DO UPDATE SET
             decision=excluded.decision, reasons=excluded.reasons, detail=excluded.detail,
             checks_json=excluded.checks_json, updated_at=excluded.updated_at""",
        (symbol, bar_time, decision, reasons, detail, checks_json, now, now),
    )
    conn.commit()
    conn.close()


def insert_notification(signal_id: Optional[int], ok: bool, detail: str) -> None:
    conn = connect()
    conn.execute("INSERT INTO notifications(ts,signal_id,ok,detail) VALUES(?,?,?,?)",
                 (_now_iso(), signal_id, int(bool(ok)), detail[:300]))
    conn.commit()
    conn.close()


def open_signals(symbol: Optional[str] = None) -> List[Dict[str, Any]]:
    conn = connect()
    if symbol:
        rows = conn.execute(
            "SELECT * FROM signals WHERE symbol=? AND status IN ('PENDING','FILLED','OPEN') ORDER BY id",
            (symbol,)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM signals WHERE status IN ('PENDING','FILLED','OPEN') ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def all_signals(limit: Optional[int] = None) -> List[Dict[str, Any]]:
    conn = connect()
    if limit:
        rows = conn.execute("SELECT * FROM signals ORDER BY signal_time DESC, id DESC LIMIT ?", (limit,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM signals ORDER BY signal_time DESC, id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def latest_scans() -> List[Dict[str, Any]]:
    conn = connect()
    rows = conn.execute(
        """SELECT s.* FROM scans s JOIN (SELECT symbol, MAX(id) AS mid FROM scans GROUP BY symbol) x
           ON s.id = x.mid ORDER BY s.symbol"""
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def latest_decisions() -> List[Dict[str, Any]]:
    conn = connect()
    rows = conn.execute(
        """SELECT d.* FROM decisions d JOIN (SELECT symbol, MAX(bar_time) AS mb FROM decisions GROUP BY symbol) x
           ON d.symbol = x.symbol AND d.bar_time = x.mb ORDER BY d.symbol"""
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def notification_summary(limit: int = 5) -> List[Dict[str, Any]]:
    conn = connect()
    rows = conn.execute("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return [dict(r) for r in rows]
