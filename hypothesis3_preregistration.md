# Hypothesis 3 Pre-Registration: OKX–Coinbase Spot Basis

**Locked before any backtest run. Nothing above the results line changes after the first run.**

### Pre-run amendments (both made before any data was touched; commit d0f4d69 predates results)

**Amendment 1 — Sign convention:** The Definitions section below writes basis as
`(okx_close - cb_close) / cb_close` with positive thresholds (+1.0/+1.5/+2.0).
The implementation in `basis_features.py` uses the equivalent form
`(cb_close - okx_close) / okx_close` with sign-flipped thresholds (-1.0/-1.5/-2.0).
These are identical signals — the crossing event and trade direction are unchanged.
Code conforms to the pre-registration intent; this note documents the operationalization
so the audit trail is unambiguous.

**Amendment 2 — Rolling window:** Pre-registration specified 24h (24 prints). Amended to
720 prints (30 days × 24 h/day at 1h resolution). Rationale: H2 used a 30-calendar-day
window (90 prints at 8h cadence); 720 prints keeps the calendar window identical to H2's
convention rather than matching its bar count. A 24-print window on 1h data is too short
to distinguish signal from noise at the basis timescale.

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

**Specific bet — which leg closes the gap:** We are betting that the basis closes through
Coinbase rising to meet OKX (US market catches up to international demand), not through
OKX falling back to Coinbase (international froth correcting). The mechanism is arbitrage
pressure: when OKX trades at a persistent premium, arbitrageurs buy the cheaper Coinbase
leg, pushing Coinbase up. A long Coinbase position profits from this catch-up move.
If the basis historically closes primarily through OKX falling rather than Coinbase rising,
the hypothesis is wrong even if individual trades accidentally profit — because in that
case P&L depends on absolute price direction at entry, not basis convergence, and the
stated mechanism is not what drove the result. The backtest should be read with this
in mind: winning trades during periods of broad price decline (where OKX fell to CB, not
CB rose to OKX) are not validating this hypothesis.

**Operationalization of "elevated premium":** The z-score of the hourly basis series
crosses above a threshold (edge-triggered). Signal fires on the crossing bar, not on every
bar while above threshold.

**Direction:** Long only. The basis signal is plausibly symmetric — an OKX premium
(negative z-score under the implementation convention) suggests offshore demand leading;
a Coinbase premium (positive z-score) suggests US buying pressure leading, which
historically characterizes episodes like May 2021 where US retail drove the move.
On spot long-only, only the OKX-premium tail is tradable: when OKX leads up, buy
Coinbase expecting catch-up. The Coinbase-premium tail (positive z) is observed but
not traded — it would predict Coinbase mean-reverting downward, which requires a short.
This asymmetry is pre-committed: we test one tail only, and absence of edge in that
tail is not evidence about the other.

**Known confound — USDT/USD peg:** OKX prices in USDT, Coinbase in USD. The USDT peg
can deviate 20–100 bps from USD during stress events — the same periods where the basis
would appear widest. A large apparent OKX premium may reflect USDT premium rather than
demand differential. We do not correct for USDT/USD in this test. If signals cluster
heavily around known stress periods (FTX, LUNA), that is evidence the signal is capturing
peg noise rather than demand differential, and the result should be interpreted accordingly.

---

## Definitions

**Basis:** `(okx_close - cb_close) / cb_close` computed on aligned 1h bars.
Implemented as `(cb_close - okx_close) / okx_close` with sign-flipped thresholds —
see Amendment 1 above.

**Alignment:** Direct timestamp merge on UTC 1h bar close times (both exchanges close
1h bars at the same UTC boundary). `merge_asof(direction="backward")` as a safety net
for any timestamp misalignment.

**Z-score:** Rolling z-score of basis over a fixed 720-print window (30 days at 1h
resolution) — see Amendment 2 above. Not a search parameter.

`shift(1)` applied to z-score so each bar is judged against prior context only — no
lookahead.

**Signal (edge-triggered):** True only on the first bar where z-score crosses below
threshold (OKX-premium event). Under the implementation sign convention:
`signal = (z <= threshold) & (z.shift(1) > threshold)`  where threshold is negative.
One entry per crossing event.

**Entry:** Next bar's open after signal bar.

**Stop-loss:** 2.0 × ATR(14) below entry price. ATR computed on Coinbase 1h bars.

**Max hold:** 72 bars (72 hours).

**Cost model:** 0.28% round-trip (10 bps fee + 3 bps slippage + 1 bp spread, per side).
Applied on Coinbase only — OKX is signal source, not execution venue.

---

## Pre-Registered Search Space

3 z-score thresholds × 3 exit modes = **9 configurations total**. No expansion permitted.

**Z-score thresholds (OKX premium signal — negative under implementation convention):**
- −1.0  (registered as +1.0; sign-flipped per Amendment 1)
- −1.5  (registered as +1.5)
- −2.0  (registered as +2.0)

**Exit modes (ATR-based take-profit):**
- `atr_tp_1.5` — TP at entry + 1.5 × ATR
- `atr_tp_2.0` — TP at entry + 2.0 × ATR
- `atr_tp_2.5` — TP at entry + 2.5 × ATR

Trailing stops excluded: H2 showed trailing stops produce near-100% stop-out rates on
mean-reversion signals. ATR TP only.

**Rolling window:** 720 prints / 30 days (fixed, not a search parameter — see Amendment 2).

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

### Run 2026-07-11

NO CONFIG QUALIFIES — OKX–Coinbase basis carries no spot-tradable edge at honest costs after walk-forward.

Walk-forward OOS grid (BTC+ETH, 28 bps RT, holdout sealed):

| z | exit | N | WR | EV/trade ($) | Wins | OK? |
|---|---|---|---|---|---|---|
| −1.0 | atr_tp_1.5 | 1991 | 55.3% | −85.20 | 41/142 | no |
| −1.0 | atr_tp_2.0 | 1771 | 49.5% | −72.35 | 47/142 | no |
| −1.0 | atr_tp_2.5 | 1617 | 46.2% | −61.11 | 51/142 | no |
| −1.5 | atr_tp_1.5 | 1276 | 54.0% | −83.23 | 42/142 | no |
| −1.5 | atr_tp_2.0 | 1143 | 47.7% | −77.84 | 45/142 | no |
| −1.5 | atr_tp_2.5 | 1074 | 44.0% | −58.56 | 48/142 | no |
| −2.0 | atr_tp_1.5 | 781 | 51.9% | −106.80 | 41/142 | no |
| −2.0 | atr_tp_2.0 | 732 | 45.6% | −104.58 | 47/142 | no |
| −2.0 | atr_tp_2.5 | 688 | 41.1% | −104.77 | 45/142 | no |

EV is $ P&L per 1-unit coin (notional = entry price). All 9 configs negative EV; none had majority positive windows. Best (least bad): z≤−1.5 / atr_tp_2.5 at −$58.56/trade. Holdout never opened.
