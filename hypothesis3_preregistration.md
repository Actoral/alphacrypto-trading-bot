# Hypothesis 3 Pre-Registration: OKX–Coinbase Spot Basis

**Locked before any backtest run. Nothing above the results line changes after the first run.**

---

## Hypothesis

When OKX BTC/USDT (or ETH/USDT) spot trades at an unusually high premium to
Coinbase BTC/USD (ETH/USD) — measured as a z-score crossing above threshold on the
hourly basis series — Coinbase price catches up upward within 1–3 days more often than
costs consume.

**Mechanism:** OKX represents international (primarily non-US) demand; Coinbase represents
US demand. When OKX leads up (z-score crossing above threshold), Coinbase tends to follow.
The signal is cross-venue positioning pressure — a genuinely different information source
from H1 (price-derived indicators) and H2 (funding rates).

**Operationalization of "elevated premium":** The z-score of the hourly basis series
crosses above a threshold (edge-triggered). Signal fires on the crossing bar, not on every
bar while above threshold.

**Direction:** Long only. OKX premium → buy Coinbase, expecting catch-up. OKX discount
is not traded (spot long-only; a discount would predict Coinbase decline, which is not
actionable here).

**Known confound — USDT/USD peg:** OKX prices in USDT, Coinbase in USD. The USDT peg
can deviate 20–100 bps from USD during stress events — the same periods where the basis
would appear widest. A large apparent OKX premium may reflect USDT premium rather than
demand differential. We do not correct for USDT/USD in this test. If signals cluster
heavily around known stress periods (FTX, LUNA), that is evidence the signal is capturing
peg noise rather than demand differential, and the result should be interpreted accordingly.

---

## Definitions

**Basis:** `(okx_close - cb_close) / cb_close` computed on aligned 1h bars.

**Alignment:** Direct timestamp merge on UTC 1h bar close times (both exchanges close
1h bars at the same UTC boundary). `merge_asof(direction="backward")` as a safety net
for any timestamp misalignment.

**Z-score:** Rolling z-score of basis over a fixed 24h window (24 prints). Reasoning:
the basis between two spot venues is driven by short-term arbitrage pressure that resolves
within hours, not days. A longer window would average away the signal; a shorter window
would be dominated by tick noise. 24h is not a search parameter — it is a pre-registered
assumption about the signal's natural timescale.

`shift(1)` applied to z-score so each bar is judged against prior context only — no
lookahead.

**Signal (edge-triggered):** True only on the first bar where z-score crosses above
threshold from below.
`signal = (z >= threshold) & (z.shift(1) < threshold)`
One entry per crossing event.

**Entry:** Next bar's open after signal bar.

**Stop-loss:** 2.0 × ATR(14) below entry price. ATR computed on Coinbase 1h bars.

**Max hold:** 72 bars (72 hours).

**Cost model:** 0.28% round-trip (10 bps fee + 3 bps slippage + 1 bp spread, per side).
Applied on Coinbase only — OKX is signal source, not execution venue.

---

## Pre-Registered Search Space

3 z-score thresholds × 3 exit modes = **9 configurations total**. No expansion permitted.

**Z-score thresholds (OKX premium signal):**
- +1.0
- +1.5
- +2.0

**Exit modes (ATR-based take-profit):**
- `atr_tp_1.5` — TP at entry + 1.5 × ATR
- `atr_tp_2.0` — TP at entry + 2.0 × ATR
- `atr_tp_2.5` — TP at entry + 2.5 × ATR

Trailing stops excluded: H2 showed trailing stops produce near-100% stop-out rates on
mean-reversion signals. ATR TP only.

**Rolling window:** 24h (fixed, not a search parameter — see Definitions).

---

## Data

- **Prices (Coinbase):** `data/prices/btc_1h.csv`, `data/prices/eth_1h.csv`
  (already fetched, 2019-09-01 → 2026-07-10)
- **Prices (OKX):** To be fetched via ccxt `okx.fetch_ohlcv('BTC/USDT', '1h')`
  from 2019-09-01. Writes `data/prices/btc_okx_1h.csv`, `data/prices/eth_okx_1h.csv`.
- **Symbols:** BTC and ETH.

---

## Data Sanity Check (required before backtest runs)

Three gates must pass before `basis_backtest.py` runs:

**Gate 1:** OKX price history starts ≤ 2020-01-01 and Coinbase history starts ≤ 2020-01-01.
A later start means the fetch truncated and misses key episodes.

**Gate 2:** Ground-truth episodes show basis behaved as expected during known stress events.
Check the following windows — basis should widen (positive or negative) during each:

| Date | Event | Expected |
|---|---|---|
| 2020-03-12/13 | COVID crash | Basis widens — venues diverge under stress |
| 2022-11-08/10 | FTX collapse | Basis widens — international panic precedes US |
| 2022-05-10/12 | LUNA collapse | Basis widens — international exposure higher |

"Widen" means absolute basis exceeds 2× its rolling mean for that window. If the basis is
flat during all three episodes, the signal has no variance where it should have the most.

**Gate 3:** OKX and Coinbase bar counts are within 1% of each other over the full history.
Large count divergence indicates gaps or misalignment that would corrupt the basis series.

---

## Holdout

**Locked dates: 2026-01-11 → 2026-07-11** (approximately 6 months, 4,320 bars per symbol).

This range is set before any data fetch or backtest. The holdout is never inspected during
the grid search. It is opened at most once, for the single winning configuration only.

---

## Walk-Forward Structure

- **Validation:** Walk-forward OOS only. No in-sample results count.
- **Train window:** 180 days (rolling)
- **Test window:** 30 days (rolling, steps forward by 30 days)
- **Minimum OOS trades:** 30 combined (BTC + ETH) across all walk-forward windows.

---

## Qualification Criteria (all must hold)

A configuration QUALIFIES only if ALL of:

1. Walk-forward OOS only (no in-sample results count)
2. Majority of OOS windows show positive expectancy
3. ≥ 30 combined OOS trades (BTC + ETH)
4. Trade-weighted OOS expectancy > 0 after costs

If zero configs qualify: verdict is falsified, holdout stays sealed, results appended below.
If one or more qualify: the config with the highest trade-weighted OOS EV is the winner.
Holdout opened exactly once for that winner. Holdout result is the final verdict.

---

## Stopping Rule

If no config qualifies → "OKX–Coinbase basis carries no spot-tradable edge at honest costs."
Holdout is never opened. Project moves to H4 (Deribit options skew) or parks.

If winner qualifies holdout → edge confirmed. Paper trade for 30 days before any live capital.
If winner fails holdout → edge not confirmed. No live capital.

---

## Results (append only — nothing above this line changes after first run)
