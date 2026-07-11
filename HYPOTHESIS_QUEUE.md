# Hypothesis Queue

**Rule:** Nothing moves to ACTIVE until the current active hypothesis has a committed verdict.
One hypothesis. One verdict. Then the next.

**Global status (2026-07-11): RESEARCH PARKED**  
See [`RESEARCH_MEMO.md`](RESEARCH_MEMO.md) for the final memo, non-alpha product scope, and the only reopen paths (futures/shorts; paid 25Δ skew).

---

## PARKED

Alpha search under free public data + Coinbase spot + 28 bps + walk-forward bar is **closed**.
No ACTIVE hypothesis. Do not start H5 without a new pre-registration and an explicit unpark decision.

---

## CLOSED

### H1 — RSI/MACD Regime-Gated Signals
- **Verdict:** FALSIFIED
- **Date:** pre-2026-07
- **Summary:** No edge at 5m or 1h with RSI/MACD-family signals at honest costs. HMM state labeling artifact explained phantom 64% WR. Signal drought at strict regime gate. Holdout never opened.

### H2 — Funding Rate Extremes (Binance USDT-M perp z-score ≤ −2.0, spot long Coinbase)
- **Verdict:** FALSIFIED — 2026-07-10 (commit `1f5b21b`)
- **Summary:** 15 pre-registered configs (3 thresholds × 5 exit modes), all negative EV after 28 bps RT costs. Best: z≤−2.5 / atr_tp_2.5 at −$0.01/trade, 51.5% WR, 169 OOS trades. Directional tendency real; costs consume it. Holdout sealed.
- **Files:** `funding_backtest.py`, `hypothesis2_preregistration.md`

### H3 — OKX–Coinbase Spot Basis
- **Verdict:** FALSIFIED — 2026-07-11
- **Summary:** 9 pre-registered configs (3 z-thresholds × 3 ATR exits), all negative EV after 28 bps RT. Best (least bad): z≤−1.5 / atr_tp_2.5 at −$58.56/trade (1-unit notional), 44.0% WR, 1074 OOS trades. Sample size abundant; majority of windows never positive. Holdout sealed.
- **Files:** `basis_backtest.py`, `basis_features.py`, `basis_sanity_check.py`, `hypothesis3_preregistration.md`

### H4 — Deribit DVOL Extremes (options fear → spot long)
- **Verdict:** FALSIFIED — 2026-07-11
- **Summary:** 9 pre-registered configs (3 z × 3 ATR exits). Several configs had **positive** trade-weighted OOS EV (best z≥+1.5 / atr_tp_2.5 at +$128.95/trade, 51.9% WR, 335 trades) and WR 51–63%, but **none had majority positive windows** (best 44/104). Qualification failed on stability criterion; holdout sealed. Free 25Δ skew remains blocked (H4b).
- **Files:** `dvol_backtest.py`, `dvol_features.py`, `dvol_sanity_check.py`, `fetch_dvol.py`, `deribit_access_test.py`, `hypothesis4_preregistration.md`

---

## ACTIVE

_None. Research parked._

---

## REOPEN ONLY (documented in RESEARCH_MEMO.md — not queued for execution)

### Path A — Futures + shorts
- **Why different:** ~17 bps RT + funding; both tails tradable; not a free OHLCV remix.
- **Requirement:** New pre-reg, venue/legal fixed, funding in cost model, same WF bar.
- **Status:** Documented only. Do not implement until explicitly unparked.

### Path B — H4b Paid 25Δ put/call skew
- **Why different:** Smile shape ≠ DVOL level; needs vendor history (Laevitas / Amberdata / Tardis).
- **Requirement:** Budget + pilot + pre-reg before bulk research download; no threshold transfer from H4.
- **Status:** Documented only. Do not buy data until explicitly unparked.

---

## NON-ALPHA PRODUCT (allowed while parked)

Monitors, dashboard, diagnostics, research harness — **no edge claim**.  
Details: `RESEARCH_MEMO.md` §6.

---

## REJECTED / DEFERRED

### TradingView / MetaTrader Integration
- **Status:** **Implemented as rails** (2026-07-11) — see `BRIDGES.md`, `bridges/`, `POST /api/tv/webhook`, MT EA poll.
- **Still not edge:** H1–H4 falsified; bridges only move external signals into Executor under arming locks.
- **Caveats:** TV webhook path ≠ Pine backtest fills; MT crypto often CFD with wide spreads; set `BRIDGE_TOKEN`.

### Liquidation Cascade (OHLCV proxy)
- **Rejected:** Same information family as H1.
- **Note:** Raw liquidation feeds would be different; no free historical archive used here.

### Free OHLCV / funding / basis / DVOL variants
- **Rejected while parked:** Same families as H1–H4. Remixes are not new information.
