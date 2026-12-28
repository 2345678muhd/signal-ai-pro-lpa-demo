"""Static public page for the LPA demo (GitHub Pages, mobile-first).

The page is public. It has no login. It shows demo-only data from the
independent LPA demo database. No order buttons, no live price stream.
"""

from __future__ import annotations

import html
import json
import os

from . import engine
from . import notify
from . import store
from .config import (
    CONFIDENCE_HIGH_MIN, DEMO_RISK_PER_TRADE, FVG_MAX_AGE_BARS, INSTRUMENTS, MAX_HOLD_BARS,
    OB_MAX_AGE_BARS, RECENT_STRUCTURE_BARS, SUPPORTING_EVIDENCE_MIN, SWEEP_LOOKBACK_BARS,
    SYMBOLS,
)


def esc(v) -> str:
    return html.escape("-" if v is None else str(v))


def _fmt(v, nd=2) -> str:
    if v is None:
        return "-"
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return esc(v)


def _price(v) -> str:
    if v is None:
        return "-"
    try:
        x = float(v)
    except (TypeError, ValueError):
        return esc(v)
    if abs(x) >= 1000:
        return f"{x:.2f}"
    if abs(x) >= 10:
        return f"{x:.3f}"
    return f"{x:.4f}"


def _evidence_html(raw) -> str:
    try:
        items = json.loads(raw) if isinstance(raw, str) else (raw or [])
    except Exception:
        items = []
    if not items:
        return ""
    rows = []
    for it in items:
        mark = "&#10003;" if it.get("ok") else "&#10007;"
        cls = "ok" if it.get("ok") else "off"
        req = "required" if it.get("required") else "supporting"
        rows.append(
            f"<li class='{cls}'><b>{mark}</b> {esc(it.get('name'))} "
            f"<span class='muted'>({req}, {_fmt(it.get('weight'), 1)})</span>"
            f"<div class='sub'>{esc(it.get('detail'))}</div></li>"
        )
    return "<ul class='ev'>" + "".join(rows) + "</ul>"


def _signal_card(s) -> str:
    d = s["direction"]
    name = INSTRUMENTS.get(s["symbol"], None)
    name = name.name if name else s["symbol"]
    conf = s["confidence_label"]
    status = s["status"]
    zone = ""
    if s.get("entry_zone_kind") and s["entry_zone_kind"] != "entry_price":
        zone = (f"<div><span>Entry zone ({esc(s['entry_zone_kind'])})</span><strong>"
                f"{_price(s['entry_zone_low'])} - {_price(s['entry_zone_high'])}</strong></div>")
    parts = [f"<div class='sigcard'>"]
    parts.append(
        f"<div class='sighead'><div><b>{esc(s['symbol'])}</b> <span class='sub'>{esc(name)}</span></div>"
        f"<div><span class='dir {esc(d)}'>{esc(d)}</span> <span class='st {esc(status)}'>{esc(status)}</span> "
        f"<span class='conf {esc(conf)}'>{esc(conf)} confidence</span></div></div>"
    )
    parts.append(f"<div class='sub'>Signal bar closed: {esc(engine.iso_utc(s['signal_time']))} | "
                 f"Evidence score: {_fmt(s['confidence_score'], 1)} / 8 (not a win probability)</div>")
    parts.append("<div class='kv'>")
    parts.append(f"<div><span>Entry price</span><strong>{_price(s['entry'])}</strong></div>")
    parts.append(zone)
    parts.append(f"<div><span>Stop loss</span><strong>{_price(s['stop_loss'])}</strong></div>")
    parts.append(f"<div><span>TP1 (RR {_fmt(s['rr1'], 2)})</span><strong>{_price(s['tp1'])}</strong></div>")
    parts.append(f"<div><span>TP2 (RR {_fmt(s['rr2'], 2)})</span><strong>{_price(s['tp2'])}</strong></div>")
    parts.append(f"<div><span>TP3 (RR {_fmt(s['rr3'], 2)})</span><strong>{_price(s['tp3'])}</strong></div>")
    parts.append(f"<div><span>Risk (entry to SL)</span><strong>{_price(s['risk'])}</strong></div>")
    parts.append(f"<div><span>Net RR at TP1 after costs</span><strong>{_fmt(s['net_rr_tp1'], 2)}</strong></div>")
    parts.append(f"<div><span>H4 / H1 / M15</span><strong>{esc(s['h4_state'])} / {esc(s['h1_state'])} / confirmed</strong></div>")
    parts.append("</div>")
    parts.append(f"<p><b>Liquidity sweep:</b> {esc(s['liquidity_note'])}</p>")
    parts.append(f"<p><b>Price action:</b> {esc(s['pa_note'])}</p>")
    parts.append(f"<p><b>Market structure:</b> {esc(s['structure_note'])}</p>")
    parts.append(f"<p><b>Supporting evidence:</b> {esc(s['supporting_note'])}</p>")
    parts.append(_evidence_html(s.get("evidence_json")))
    parts.append(f"<div class='sub'>Data: {esc(s['data_status'])} - {esc(s['data_source'])} - last update {esc(s['last_update'])}</div>")
    if s["status"] == "CLOSED" or s["status"] == "OPEN":
        hits = []
        if s["tp1_hit"]:
            hits.append("TP1")
        if s["tp2_hit"]:
            hits.append("TP2")
        if s["tp3_hit"]:
            hits.append("TP3")
        if s["sl_hit"]:
            hits.append("SL")
        hits_text = ", ".join(hits) if hits else "none"
        parts.append(
            f"<div class='result'>Status: <b>{esc(status)}</b> | Outcome: <b>{esc(s['outcome'])}</b> | "
            f"TP/SL hits: {esc(hits_text)} | Net R: <b>{_fmt(s['net_R'], 2)}</b>"
            + (f" | Exit: {esc(s['exit_reason'])}" if s.get("exit_reason") else "")
            + "</div>"
        )
        if s.get("fill_price") is not None:
            parts.append(f"<div class='sub'>Demo fill: {_price(s['fill_price'])} at {esc(engine.iso_utc(s['fill_time']))}"
                         + (f" | Exit price: {_price(s['exit_price'])} at {esc(engine.iso_utc(s['exit_time']))}" if s.get("exit_price") is not None else "")
                         + "</div>")
    else:
        parts.append("<div class='result'>Waiting for the next closed M15 bar to fill this demo signal.</div>")
    parts.append("</div>")
    return "".join(parts)


def _replay_summary():
    path = os.environ.get("LPA_REPLAY_SUMMARY") or os.path.join(os.path.dirname(__file__), "replay_summary.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


CSS = """
*{box-sizing:border-box}
body{font-family:-apple-system,Helvetica,Arial,sans-serif;margin:0;padding:10px 10px 30px;background:#0b1220;color:#e2e8f0;font-size:14px;line-height:1.4}
.wrapmax{max-width:900px;margin:0 auto}
h1{font-size:20px;margin:2px 0 2px}
h2{font-size:16px;margin:20px 0 6px;color:#93c5fd;border-bottom:1px solid #1e293b;padding-bottom:4px}
h3{font-size:14px;margin:10px 0 4px}
.warn{background:#7f1d1d;color:#fff;padding:7px 9px;border-radius:8px;font-size:12px;margin:8px 0}
.pub{background:#1e3a5f;color:#dbeafe;padding:7px 9px;border-radius:8px;font-size:12px;margin:8px 0}
.sub{color:#94a3b8;font-size:11.5px}
.muted{color:#64748b}
table{width:100%;border-collapse:collapse;font-size:11.5px;margin-top:4px}
th,td{padding:4px 5px;border-bottom:1px solid #1e293b;text-align:left;white-space:nowrap}
th{color:#94a3b8;font-weight:600;background:#111c33}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
.badge{display:inline-block;padding:2px 7px;border-radius:9px;font-size:10.5px;font-weight:700}
.LIVE{background:#166534;color:#dcfce7}.DELAYED{background:#92400e;color:#fef3c7}.STALE{background:#475569;color:#e2e8f0}.OFFLINE{background:#7f1d1d;color:#fee2e2}.UNAVAILABLE{background:#3f3f46;color:#e4e4e7}
.card{background:#111c33;border:1px solid #1e293b;border-radius:10px;padding:9px;margin:7px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:7px}
.kv{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:5px 10px;margin:6px 0}
.kv div{background:#0f172a;border-radius:6px;padding:4px 6px}
.kv span{display:block;color:#94a3b8;font-size:10.5px}
.kv strong{font-size:13px}
.BUY{color:#4ade80}.SELL{color:#f87171}.WAIT{color:#fbbf24}
.dir{font-weight:800;font-size:15px}
.st{display:inline-block;padding:1px 7px;border-radius:9px;font-size:10.5px;font-weight:700;background:#334155}
.st.OPEN,.st.FILLED,.st.PENDING{background:#1d4ed8;color:#dbeafe}
.st.CLOSED{background:#334155;color:#e2e8f0}
.conf{display:inline-block;padding:1px 7px;border-radius:9px;font-size:10.5px;font-weight:700}
.conf.HIGH{background:#166534;color:#dcfce7}.conf.MEDIUM{background:#854d0e;color:#fef9c3}.conf.LOW{background:#475569;color:#e2e8f0}
.sigcard{background:#111c33;border:1px solid #1e293b;border-radius:10px;padding:10px;margin:8px 0}
.sighead{display:flex;flex-wrap:wrap;gap:6px;justify-content:space-between;align-items:center;margin-bottom:3px}
.sigcard p{margin:5px 0;font-size:12.5px}
.result{background:#0f172a;border-radius:6px;padding:5px 7px;margin-top:6px;font-size:12px}
ul.ev{list-style:none;padding:0;margin:5px 0;font-size:12px}
ul.ev li{padding:2px 0}
ul.ev li.ok b{color:#4ade80} ul.ev li.off b{color:#64748b} ul.ev li.off{color:#94a3b8}
a{color:#7dd3fc}
.pill{display:inline-block;background:#0f172a;border:1px solid #1e293b;border-radius:8px;padding:2px 7px;margin:2px 3px 2px 0;font-size:11.5px}
.foot{color:#64748b;font-size:11px;margin-top:14px}
"""


def render_html() -> str:
    st = engine.stats()
    scans = store.latest_scans()
    decisions = store.latest_decisions()
    signals = store.all_signals(150)
    active = [s for s in signals if s["status"] in ("PENDING", "FILLED", "OPEN")]
    history = signals[:80]
    ov = st["overall"]
    scan_by = {s["symbol"]: s for s in scans}
    dec_by = {d["symbol"]: d for d in decisions}
    built = engine.now_iso()

    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<meta http-equiv='refresh' content='60'>",
        "<title>SIGNAL AI PRO - Liquidity + Price Action Signals</title>",
        f"<style>{CSS}</style></head><body><div class='wrapmax'>",
    ]
    parts.append("<h1>SIGNAL AI PRO</h1>")
    parts.append("<div style='font-size:17px;font-weight:700;color:#93c5fd'>Liquidity + Price Action Signals</div>")
    parts.append("<div class='sub'>Separate engine: BTCUSD, XAUUSD, USOIL only</div>")
    parts.append("<div class='warn'>DEMO ONLY - NO ORDERS - NO EA - NO AUTOPILOT - NOT PRODUCTION - NOT PROFIT GUARANTEED. "
                 "This engine is independent from V3/S0 signals, Screenshot Analysis and the production databases.</div>")
    parts.append("<div class='pub'>PUBLIC DEMO PAGE - data is public. The scanner runs automatically on a free GitHub "
                 "schedule (about every 5 minutes; real delay can be longer). The page reloads itself every 60 seconds. "
                 "No login is used.</div>")
    parts.append(f"<div class='sub'>Page built: {esc(built)} | Last scan saved: {esc(st['last_scan'])} | "
                 f"Source: free Yahoo Finance proxy prices (BTC-USD, GC=F, CL=F) | One open signal per instrument</div>")

    # --- Data status ---
    parts.append("<h2>Data status</h2><div class='grid'>")
    for sym in SYMBOLS:
        sc = scan_by.get(sym, {})
        badge = esc(sc.get("data_status", "UNAVAILABLE"))
        note = sc.get("note") or ""
        parts.append(
            f"<div class='card'><b>{esc(sym)}</b> <span class='badge {badge}'>{badge}</span>"
            f"<div class='sub'>Last closed M15 bar: {esc(engine.iso_utc(sc.get('last_bar')))}</div>"
            f"<div class='sub'>Last price (close of that bar): {_price(sc.get('last_price'))}</div>"
            f"<div class='sub'>Source: {esc(sc.get('source', '-'))}</div>"
            + (f"<div class='sub'>Note: {esc(note)}</div>" if note else "")
            + "</div>"
        )
    parts.append("</div>")
    parts.append("<div class='sub'>LIVE = last closed M15 bar is at most 20 minutes old and the fetch worked. "
                 "DELAYED = up to 60 minutes and the fetch worked. STALE = older. OFFLINE = older than 24 hours. "
                 "UNAVAILABLE = no data. Signals are evaluated only on LIVE data (or DELAYED data when allowed by the schedule). "
                 "Stale prices are never shown as live.</div>")

    # --- Current decision ---
    parts.append("<h2>Current decision (each latest closed M15 bar)</h2><div class='grid'>")
    for sym in SYMBOLS:
        d = dec_by.get(sym, {})
        dec = d.get("decision", "WAIT")
        sc = scan_by.get(sym, {})
        if sc.get("data_status") in ("STALE", "OFFLINE", "UNAVAILABLE"):
            dec_text, dec_cls = "WAIT", "WAIT"
        else:
            dec_text, dec_cls = dec, dec
        checks = {}
        try:
            checks = json.loads(d.get("checks_json") or "{}")
        except Exception:
            checks = {}
        chk_bits = []
        if checks.get("h4"):
            chk_bits.append(f"H4 {checks['h4']}")
        if checks.get("h1"):
            chk_bits.append(f"H1 {checks['h1']}")
        if checks.get("m15"):
            chk_bits.append(f"M15 {checks['m15']}")
        if checks.get("sweep"):
            chk_bits.append(f"sweep of {_price(checks['sweep'].get('level'))}")
        parts.append(
            f"<div class='card'><b>{esc(sym)}</b> <span class='dir {esc(dec_cls)}'>{esc(dec_text)}</span>"
            f"<div class='sub'>Decision bar: {esc(engine.iso_utc(d.get('bar_time')))}</div>"
            + (f"<div class='sub'>{esc(' | '.join(chk_bits))}</div>" if chk_bits else "")
            + f"<div class='sub'>{esc(d.get('detail') or 'No decision recorded yet.')}</div>"
            + "</div>"
        )
    parts.append("</div>")

    # --- Active signals (full detail) ---
    parts.append("<h2>Active signals - full detail</h2>")
    if not active:
        parts.append("<div class='card sub'>No open or pending demo signal right now. The engine publishes BUY or SELL only "
                     "when all required evidence and at least one supporting item are present; otherwise it shows WAIT.</div>")
    for s in active:
        parts.append(_signal_card(s))

    # --- Performance ---
    parts.append("<h2>Performance - closed demo signals (forward test only)</h2>")
    parts.append("<div class='scroll'><table><tr><th>Published</th><th>Closed</th><th>Open</th><th>Wins</th><th>Losses</th>"
                 "<th>Win %</th><th>TP1 %</th><th>TP2 %</th><th>TP3 %</th><th>SL %</th><th>BE exits</th>"
                 "<th>Net R</th><th>Avg R</th><th>Max DD R</th><th>Profit factor</th></tr>")
    parts.append(
        f"<tr><td>{ov['published_signals']}</td><td>{ov['closed_trades']}</td><td>{ov['open_positions']}</td>"
        f"<td>{ov['wins']}</td><td>{ov['losses']}</td><td>{_fmt(ov['win_rate_pct'], 1)}</td>"
        f"<td>{_fmt(ov['tp1_rate_pct'], 1)}</td><td>{_fmt(ov['tp2_rate_pct'], 1)}</td><td>{_fmt(ov['tp3_rate_pct'], 1)}</td>"
        f"<td>{_fmt(ov['stop_loss_rate_pct'], 1)}</td><td>{ov['breakeven_exits']}</td>"
        f"<td>{_fmt(ov['net_R'])}</td><td>{_fmt(ov['avg_R'], 3)}</td><td>{_fmt(ov['max_drawdown_R'])}</td>"
        f"<td>{_fmt(ov['profit_factor'], 2)}</td></tr></table></div>")
    if ov["closed_trades"] < 20:
        parts.append("<div class='sub'>Small sample: fewer than 20 closed demo signals. Numbers are preliminary. "
                     "Win rate counts net R > 0 after estimated costs. Losing signals are recorded too.</div>")

    parts.append("<h3>By instrument</h3><div class='scroll'><table><tr><th>Symbol</th><th>Published</th><th>Closed</th>"
                 "<th>Open</th><th>Wins</th><th>Losses</th><th>Win %</th><th>TP1 %</th><th>TP2 %</th><th>TP3 %</th>"
                 "<th>SL %</th><th>Net R</th><th>Avg R</th><th>Max DD R</th></tr>")
    for sym in SYMBOLS:
        mm = st["per_symbol"][sym]
        parts.append(
            f"<tr><td>{sym}</td><td>{mm['published_signals']}</td><td>{mm['closed_trades']}</td>"
            f"<td>{mm['open_positions']}</td><td>{mm['wins']}</td><td>{mm['losses']}</td>"
            f"<td>{_fmt(mm['win_rate_pct'], 1)}</td><td>{_fmt(mm['tp1_rate_pct'], 1)}</td>"
            f"<td>{_fmt(mm['tp2_rate_pct'], 1)}</td><td>{_fmt(mm['tp3_rate_pct'], 1)}</td>"
            f"<td>{_fmt(mm['stop_loss_rate_pct'], 1)}</td><td>{_fmt(mm['net_R'])}</td>"
            f"<td>{_fmt(mm['avg_R'], 3)}</td><td>{_fmt(mm['max_drawdown_R'])}</td></tr>")
    parts.append("</table></div>")
    parts.append("<div class='sub'>Assumed demo account: 10000 USD, risk 1% per trade (drawdown % uses this). "
                 "Costs use published average spread plus estimated slippage per side; they are estimates, not real fills. "
                 f"Outcome rules: entry at next M15 bar open; stop checked first; TP1/TP2/TP3 take 40/40/20%; stop moves to "
                 f"breakeven after TP1; remainder closes after {MAX_HOLD_BARS} M15 bars (24h).</div>")
    parts.append(f"<div class='sub'>WAIT decisions recorded: {st['wait_count']} (out of {st['decisions_count']} bar evaluations).</div>")

    # --- Signal history ---
    parts.append("<h2>Signal history (all signals, including losses)</h2>")
    parts.append("<div class='scroll'><table><tr><th>Signal bar (UTC)</th><th>Symbol</th><th>Dir</th><th>Entry</th>"
                 "<th>SL</th><th>TP1</th><th>TP2</th><th>TP3</th><th>Conf.</th><th>Status</th><th>Outcome</th>"
                 "<th>Net R</th><th>Data</th></tr>")
    if not history:
        parts.append("<tr><td colspan='13' class='muted'>No signals recorded yet. The engine evaluates each new closed M15 bar "
                     "while data is LIVE or DELAYED and publishes only complete setups.</td></tr>")
    for s in history:
        parts.append(
            f"<tr><td>{esc(engine.iso_utc(s['signal_time']))}</td><td>{esc(s['symbol'])}</td>"
            f"<td class='{esc(s['direction'])}'><b>{esc(s['direction'])}</b></td>"
            f"<td>{_price(s['entry'])}</td><td>{_price(s['stop_loss'])}</td>"
            f"<td>{_price(s['tp1'])}</td><td>{_price(s['tp2'])}</td><td>{_price(s['tp3'])}</td>"
            f"<td>{esc(s['confidence_label'])}</td><td>{esc(s['status'])}</td><td>{esc(s['outcome'])}</td>"
            f"<td>{_fmt(s['net_R'], 2)}</td><td>{esc(s['data_status'])}</td></tr>")
    parts.append("</table></div>")

    # Latest closed signals (with full detail, last 3)
    closed = [s for s in signals if s["status"] == "CLOSED"]
    if closed:
        parts.append("<h2>Latest closed signals - full detail</h2>")
        for s in closed[:3]:
            parts.append(_signal_card(s))

    # --- Replay ---
    rp = _replay_summary()
    if rp:
        o = rp.get("overall", {})
        parts.append("<h2>Historical replay - 60-day logic test (NOT forward demo)</h2>")
        parts.append("<div class='scroll'><table><tr><th>Symbol</th><th>Published</th><th>Closed</th><th>Win %</th>"
                     "<th>TP1 %</th><th>TP2 %</th><th>TP3 %</th><th>SL %</th><th>Net R</th><th>Avg R</th><th>Max DD R</th></tr>")
        rows = [("ALL", o)]
        for sym in SYMBOLS:
            rows.append((sym, rp.get("per_symbol", {}).get(sym, {})))
        for name, mm in rows:
            parts.append(
                f"<tr><td>{esc(name)}</td><td>{mm.get('published_signals', mm.get('closed_trades', '-'))}</td>"
                f"<td>{mm.get('closed_trades', '-')}</td><td>{_fmt(mm.get('win_rate_pct'), 1)}</td>"
                f"<td>{_fmt(mm.get('tp1_rate_pct'), 1)}</td><td>{_fmt(mm.get('tp2_rate_pct'), 1)}</td>"
                f"<td>{_fmt(mm.get('tp3_rate_pct'), 1)}</td><td>{_fmt(mm.get('stop_loss_rate_pct'), 1)}</td>"
                f"<td>{_fmt(mm.get('net_R'))}</td><td>{_fmt(mm.get('avg_R'), 3)}</td>"
                f"<td>{_fmt(mm.get('max_drawdown_R'))}</td></tr>")
        parts.append("</table></div>")
        parts.append(f"<div class='sub'>{esc(rp.get('note', ''))} Replay generated: {esc(rp.get('generated_at', '-'))}.</div>")

    # --- Notifications ---
    parts.append("<h2>Phone notifications</h2><div class='card'>")
    topic = st.get("notify_topic") or ""
    if topic:
        parts.append(
            "<p><b>Free ntfy.sh topic:</b> <span class='pill'>" + esc(topic) + "</span></p>"
            "<p>1) Install the free <b>ntfy</b> app on the iPhone from the App Store (no account needed).<br>"
            "2) In the app, tap + and subscribe to the topic above (server: ntfy.sh).<br>"
            "3) Keep notifications allowed for ntfy. A push is sent when a new BUY/SELL signal is published.</p>"
            f"<p class='sub'>Topic link: <a href='https://ntfy.sh/{esc(topic)}'>https://ntfy.sh/{esc(topic)}</a>. "
            "Demo data is public. Notifications are sent only for new signals and only when a scheduled or manual scan runs. "
            "Delivery to the phone was not tested from this build.</p>"
        )
    else:
        parts.append("<p class='sub'>Notifications are disabled (empty topic).</p>")
    parts.append("</div>")

    # --- Rules summary ---
    parts.append("<h2>What the engine requires</h2><div class='card'>")
    parts.append(
        "<p><b>Required (all):</b> aligned H4 directional bias; aligned H1 market structure; a liquidity sweep with "
        f"rejection in the last {SWEEP_LOOKBACK_BARS} M15 bars; a strong closed M15 confirmation candle in the bias direction; "
        "a valid stop and at least 1.5R to TP1 (1.2R net after estimated costs); stop no wider than 3 ATR.</p>"
        "<p><b>Supporting (at least one, for confidence):</b> recent M15 BOS/CHoCH, H1 BOS/CHoCH, "
        f"unmitigated FVG (up to {FVG_MAX_AGE_BARS} bars old), unbroken order block (up to {OB_MAX_AGE_BARS} bars old), "
        "or an equal-level liquidity pool. Confidence is an evidence score out of 8, not a win probability. "
        f"HIGH >= {CONFIDENCE_HIGH_MIN}, MEDIUM >= {SUPPORTING_EVIDENCE_MIN}; otherwise WAIT.</p>"
        "<p>FVG and order blocks are supporting evidence only. They are not compulsory entry triggers. "
        "If any required evidence is missing, the result is WAIT. No trade is forced.</p>"
    )
    parts.append("</div>")

    parts.append("<h2>Limits</h2><div class='card sub'>"
                 "<p>Prices are free Yahoo Finance proxy prices (BTC-USD, GC=F, CL=F), not broker CFD quotes and not tick data. "
                 "M15 bars are used after they close. The demo fill and the outcomes come from closed M15 bars and the "
                 "next-bar-open entry assumption, with estimated spread and slippage costs. Intrabar order is unknown; the stop "
                 "is checked before targets (conservative).</p>"
                 "<p>GitHub scheduled runs are best-effort: runs can be late or skipped, so a scan interval can be longer than "
                 "5 minutes, and some M15 bars can be skipped. The scan is done by GitHub Actions, not by this page; the page "
                 "only displays the saved results. No orders are executed. USOIL and the other instruments are signal-only.</p>"
                 "<p>The signal history starts with this build. Forward results are not a promise of future profit.</p>"
                 "</div>")
    parts.append("<p class='foot'>SIGNAL AI PRO - Liquidity + Price Action Signals - independent demo engine. "
                 "V3/S0, Screenshot Analysis and production files, rules, thresholds and databases were not changed. "
                 "No charge was made.</p>")
    parts.append("</div></body></html>")
    return "".join(parts)
