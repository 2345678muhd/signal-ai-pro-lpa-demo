# SIGNAL AI PRO — Liquidity + Price Action Signals (independent demo)

Public demo page: **https://2345678muhd.github.io/signal-ai-pro-lpa-demo/**

This is a separate, independent signal engine and demo dashboard. It is **not**
the production system and it is **not** Phase 6 / V3 / S0.

- Instruments: **BTCUSD, XAUUSD, USOIL only**.
- Strategy: liquidity + price action, supported by market structure
  (H4 directional bias, H1 market structure, closed M15 entry confirmation,
  buy-side and sell-side liquidity, liquidity sweeps and rejection, strong
  bullish or bearish price-action confirmation, BOS and CHoCH, and FVG /
  order blocks as supporting evidence only).
- **DEMO RESEARCH ONLY.** No orders, no EA, no AutoPilot, no trade execution.
- USOIL stays signal-only. All instruments are signal-only in this demo.
- Not profit guaranteed. The 60-day historical replay was **negative** on this
  sample. Forward results are unknown until the demo records them.
- No login. All demo data is public.
- No card, no paid hosting, no charge. Free GitHub Actions + free GitHub Pages.

This engine does **not** read or write V3/S0 signals, Screenshot Analysis, the
production strategy rules, thresholds or production databases. It has its own
SQLite database (`lpa_data/lpa.sqlite`) and its own page/data files.

## How it runs with zero cost

- **GitHub Actions** (free for public repositories) runs `lpa.scan_static`
  from `.github/workflows/lpa-demo.yml` on a 5-minute schedule and on manual
  `workflow_dispatch`.
- One scan fetches closed M15/H1/H4 bars for the three instruments, evaluates
  the latest closed M15 bar, records the decision (BUY, SELL or WAIT), updates
  outcomes of open demo signals, and sends an ntfy.sh phone notification when a
  new BUY/SELL signal is published.
- The job commits `lpa_data/lpa.sqlite`, `docs/index.html`, `docs/data.json`
  and `docs/.nojekyll` back to this repository so state survives between runs.
- **GitHub Pages** (free for public repositories, HTTPS) serves `docs/` at the
  URL above. Open it in Safari on an iPhone. The page reloads every 60 seconds
  and has no login.

## Engine rules (fixed before the first replay)

Analysis on closed bars only, no look-ahead:

1. **H4 directional bias**: H4 market structure trend from BOS/CHoCH. NEUTRAL
   means WAIT.
2. **H1 market structure** must agree with the H4 bias.
3. **Liquidity sweep and rejection** in the last 16 closed M15 bars, in the
   bias direction: wick through a confirmed swing low/high (or an equal-level
   pool) and close back inside; the wick must be at least 0.25 ATR; later
   closes must stay back inside the swept level.
4. **Strong closed M15 confirmation candle** at the latest closed bar:
   direction of the bias, body at least 0.5 ATR or at least 50% of the range,
   close in the top/bottom 40% of the range, and close beyond the sweep candle
   high/low (or, if the sweep is the same candle, in the correct half).
5. **Plan**: entry price = confirmation close; stop loss = sweep extreme minus
   0.5 ATR; stop no wider than 3 ATR; TP1/TP2/TP3 at least 1.5R/2.5R/4R
   (a genuine opposing swing level can replace an R level if it is between the
   R level and the cap of 3.5R/6R/10R); TP1 must be at least 1.5R gross and
   1.2R net after estimated costs.
6. **Supporting evidence (at least one is required)**: recent M15 BOS/CHoCH,
   recent aligned H1 BOS/CHoCH, unmitigated FVG (up to 24 bars old), unbroken
   order block (up to 12 bars old), or an equal-level pool swept.
7. **Confidence** is an evidence score out of 8 (required evidence 5.0, the
   rest supporting). HIGH >= 6.5, MEDIUM >= 5.5, otherwise WAIT. It is **not**
   a win probability.
8. If any required item is missing, or supporting evidence is missing, the
   result is **WAIT**. No trade is forced.

One open signal per instrument at a time. A new bar is evaluated once.

## Demo outcome tracking

- Fill: open of the next M15 bar after the confirmation bar closes.
- Stop checked before targets in each bar (conservative).
- TP1/TP2/TP3 take 40% / 40% / 20%. Stop moves to breakeven after TP1.
- Remainder closes after 96 M15 bars (24 hours).
- Costs: published average spread plus estimated slippage per side, subtracted
  in R. These are estimates, not real broker fills.
- Losing and breakeven signals are recorded, not removed.
- Outcomes are read from genuine closed Yahoo Finance bars.

## Data sources and status

- Free Yahoo Finance chart endpoint: **BTC-USD, GC=F, CL=F** (proxies, not
  broker CFD quotes, not tick data).
- Status per instrument: **LIVE** (last closed M15 bar <= 20 minutes old and
  fetch worked), **DELAYED** (<= 60 minutes and fetch worked), **STALE**
  (older than 60 minutes up to 24 hours), **OFFLINE** (older than 24 hours),
  **UNAVAILABLE** (no data).
- Signals are evaluated only on LIVE data, or DELAYED data when
  `LPA_ALLOW_DELAYED=1` is set by the workflow. Stale prices are never shown
  as live.

## Phone notifications (free)

- Service: **ntfy.sh** (free, no account, no card). Topic: `sap-lpa-2ebdafcf`.
- On the iPhone: install the free **ntfy** app from the App Store, tap +, and
  subscribe to topic `sap-lpa-2ebdafcf` on server `ntfy.sh`.
- A push is sent when a new BUY/SELL signal is published. The message has
  instrument, direction, entry, stop loss, TP1-TP3, RR, confidence, evidence
  notes, data source and time. The demo topic is public (all demo data is
  public).
- Notifications are sent only when a scan runs. Delivery to a phone was not
  tested in this build. Set the `LPA_NTFY_TOPIC` environment variable to use a
  different topic, or to an empty value to disable notifications.
- To test delivery without waiting for a signal: open GitHub → Actions →
  **LPA demo recorder** → **Run workflow** → set `test_notify` to true. A TEST
  push is sent (it is not a signal).

## Limits (honest)

- GitHub scheduled runs are best-effort: runs can be delayed or skipped. Scans
  can be more than 5 minutes apart and some M15 bars can be skipped.
- In the historical replay on 60 days of proxy data, 159 signals were
  published: 52 wins, 107 losses, net -41.35R, average -0.26R, win rate 32.7%.
  The rules were fixed before the first run and were not tuned. This is not
  the forward demo and it does not promise future results.
- Yahoo proxy prices differ from broker CFD prices; costs are estimates.
- GitHub may disable a scheduled workflow after 60 days without repository
  activity. Bot commits keep it active, but check the Actions tab during the
  one-week test.
- The page shows saved results. The scan is done by GitHub Actions, not by
  the page and not by the phone.

## Files

- `lpa/config.py` — instruments, costs, strategy constants, ntfy topic.
- `lpa/feed.py` — Yahoo OHLC fetch, resample, closed-bar filter, status helpers.
- `lpa/analysis.py` — structure, liquidity pools/sweeps, confirmation,
  supporting evidence, plan, decision.
- `lpa/outcomes.py` — demo fill/exit simulator and metrics.
- `lpa/store.py` — separate SQLite store (`lpa_data/lpa.sqlite`).
- `lpa/notify.py` — ntfy.sh notification.
- `lpa/engine.py` — one scan: fetch, update outcomes, evaluate, notify.
- `lpa/page.py` — static mobile-first page builder.
- `lpa/scan_static.py` — one scan + writes `docs/index.html`, `docs/data.json`.
- `lpa/replay.py` — 60-day historical logic test → `lpa/replay_summary.json`.
- `.github/workflows/lpa-demo.yml` — scheduled scan and Pages deploy.

Do not use this repository for live trading or real money.
