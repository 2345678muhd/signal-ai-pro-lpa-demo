"""Configuration for the independent Liquidity + Price Action (LPA) engine.

This engine is separate from V3/S0 signals, Screenshot Analysis and the
production strategy rules and databases. Demo/research only: no orders, no EA,
no AutoPilot.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Instrument:
    symbol: str
    name: str
    yahoo: str
    tick_size: float
    spread_price: float
    slippage_ticks: int
    atr_stop_buffer: float


# Cost assumptions copied from the published JustMarkets Standard-account
# values used in Phase 6 (checked 2026-12-15). They are estimates, not fills.
INSTRUMENTS = {
    "BTCUSD": Instrument("BTCUSD", "Bitcoin vs US Dollar", "BTC-USD", 0.01, 51.0, 500, 0.5),
    "XAUUSD": Instrument("XAUUSD", "Gold vs US Dollar", "GC=F", 0.01, 0.18, 2, 0.5),
    "USOIL": Instrument("USOIL", "US Oil (WTI)", "CL=F", 0.01, 0.03, 3, 0.5),
}
SYMBOLS = ["BTCUSD", "XAUUSD", "USOIL"]

# --- Analysis rules (fixed before any replay was run) ---
SWING_LOOKBACK = 5
ATR_PERIOD = 14
EQUAL_LEVEL_ATR = 0.15          # swings within this distance form an equal-level pool
SWEEP_LOOKBACK_BARS = 16        # sweep must be in the last 16 closed M15 bars (4 hours)
REJECTION_MIN_WICK_ATR = 0.25   # rejection wick size at the sweep bar
DISPLACEMENT_BODY_ATR = 0.5     # strong confirmation candle body
BODY_RATIO_MIN = 0.5            # OR body >= 50% of the candle range
CLOSE_POSITION_MIN = 0.60       # close must be in the top/bottom 40% of the range
RECENT_STRUCTURE_BARS = 8       # M15 BOS/CHoCH counts as supporting evidence for 8 bars
H1_RECENT_EVENT_BARS = 3        # H1 BOS/CHoCH counts as supporting evidence for 3 H1 bars
FVG_MIN_ATR = 0.25
FVG_FLOOR_PCT = 0.0005
FVG_MAX_AGE_BARS = 24
OB_MAX_AGE_BARS = 12
OB_SEARCH_WINDOW = 10
SUPPORT_ZONE_MAX_ATR = 2.5      # supporting FVG/OB must be within 2.5 ATR of entry

# --- Plan rules ---
MIN_GROSS_RR = 1.5
MIN_NET_RR_TP1 = 1.2
TP_MIN_R = (1.5, 2.5, 4.0)      # minimum gross R for TP1, TP2, TP3
TP_CAP_R = (3.5, 6.0, 10.0)     # if a liquidity level is farther than this, use the R level
TP_ORDER_GAP_R = 0.5            # TP2/TP3 must be at least 0.5R beyond the previous target
MAX_RISK_ATR = 3.0              # do not take a setup whose stop is wider than 3 ATR
ALLOCATION = (0.40, 0.40, 0.20)
BE_AFTER_TP1 = True
MAX_HOLD_BARS = 96              # close the remainder after 96 M15 bars (24 hours)

# --- Evidence score (not a win probability) ---
REQUIRED_EVIDENCE_SCORE = 5.0   # H4 bias, H1 structure, sweep+rejection, M15 confirmation
SUPPORTING_EVIDENCE_MIN = 5.5   # at least one supporting item is required
CONFIDENCE_HIGH_MIN = 6.5

DEMO_START_BALANCE = 10000.0
DEMO_RISK_PER_TRADE = 0.01      # 1 percent of balance = 1R for drawdown percent

PAGE_URL = "https://2345678muhd.github.io/signal-ai-pro-lpa-demo/"
NTFY_SERVER = "https://ntfy.sh"
# ntfy.sh topic for this public demo. It is not a secret: all demo data is public.
NTFY_TOPIC = "sap-lpa-2ebdafcf"
