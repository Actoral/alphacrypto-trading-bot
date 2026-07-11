# Hypothesis Queue

**Rule:** Nothing moves to ACTIVE until the current active hypothesis has a committed verdict.
One hypothesis. One verdict. Then the next.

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

---

## ACTIVE

### H4 — Deribit DVOL Extremes (options fear → spot long)
- **Signal:** Hourly DVOL z-score crosses above +1.5 / +2.0 / +2.5 → long Coinbase spot; ATR TP grid; 28 bps RT.
- **Why genuine:** Options-implied vol (Deribit DVOL) is a different information family from H1–H3.
- **Access test:** `deribit_access_test.py` — free API OK; **25Δ skew history BLOCKED** (no free archive); **DVOL 1h OK from 2021-03-24** BTC+ETH.
- **Operationalization:** Queued item was 25Δ put/call skew; free path is DVOL. Pure skew deferred to a future paid-data hypothesis.
- **Status:** Pre-registered. **Do not fetch research CSVs or backtest until this commit is on the record.** Next: fetch DVOL → sanity gates → `dvol_backtest.py` walk-forward.
- **Files:** `hypothesis4_preregistration.md`, `deribit_access_test.py`

---

## QUEUED

### H4b — Deribit 25Δ Put/Call Skew (paid data only)
- **Signal:** Extreme 25Δ put skew (put IV − call IV) → spot recovery.
- **Blocker:** No free historical skew series from Deribit public API.
- **Status:** Parked until a paid feed (Laevitas / Amberdata / Tardis) is justified. Own pre-reg required; not a post-hoc H4 swap.

---

## REJECTED

### TradingView / MetaTrader Integration
- **Deferred:** Execution rails, not edge. Revisit only if a hypothesis qualifies walk-forward.
- **Why not now:** Measured edge after three rigorous falsifications is zero. Execution multiplies edge — anything times zero.
- **Additional blockers:** MetaTrader crypto = CFD brokers with spreads heavier than the 28 bps that already killed H1–H3; most MT crypto CFD brokers don't serve US residents. TradingView webhooks introduce a signal-to-fill layer the backtest can't simulate, breaking the shared-code-path rule.
- **When to revisit:** After a hypothesis clears walk-forward qualification and holdout. Then paper-trade it through the webhook/MT bridge before any live capital.

### Liquidation Cascade (OHLCV proxy)
- **Rejected:** Same information family as H1. "Sharp drop + high volume" is computed from the same price/volume series as RSI, MACD, squeeze momentum. Not a new information source — disqualified on pre-registration grounds.
- **Note:** Real liquidation data (raw forced-order feed) would be a different information source, but no historical archive is publicly accessible.
