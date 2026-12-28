"""One scan + static site build, for a free scheduled GitHub Actions run.

Run:  LPA_ALLOW_DELAYED=1 python3 -m lpa.scan_static
Writes docs/index.html and docs/data.json (GitHub Pages source).
Demo only. No orders, no EA, no AutoPilot. USOIL is signal-only.
"""

from __future__ import annotations

import json
import os
import sys
import time
import traceback

from . import engine
from . import page
from . import store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    store.init_db()
    try:
        summary = engine.scan_once(verbose=True)
        print("scan:", json.dumps(summary, default=str)[:1500], flush=True)
    except Exception:
        traceback.print_exc()
    try:
        st = engine.stats()
        scans = store.latest_scans()
        decisions = store.latest_decisions()
    except Exception:
        traceback.print_exc()
        return 1
    docs = os.environ.get("LPA_DOCS_DIR") or os.path.join(ROOT, "docs")
    os.makedirs(docs, exist_ok=True)
    html = page.render_html()
    with open(os.path.join(docs, "index.html"), "w", encoding="utf-8") as f:
        f.write(html)
    data = {
        "engine": "lpa",
        "generated_at": engine.now_iso(),
        "stats": st,
        "scans": scans,
        "decisions": decisions,
        "signals": store.all_signals(200),
        "notify_topic": st.get("notify_topic"),
        "source": "Yahoo Finance proxies: BTC-USD, GC=F, CL=F",
    }
    with open(os.path.join(docs, "data.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, default=str)
    with open(os.path.join(docs, ".nojekyll"), "w", encoding="utf-8") as f:
        f.write("")
    print("wrote", os.path.join(docs, "index.html"), "signals:", st["signals_total"], flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
