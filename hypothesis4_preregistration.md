# Hypothesis 4 Pre-Registration: Deribit DVOL Extremes (Options Fear → Spot Recovery)

**Locked before any DVOL series is written to disk for research, and before any backtest.**
Nothing above the results line changes after the first run.

### Pre-run amendment — Gate 2 definition (2026-07-11, before any backtest)

Sanity gate 2 originally said: episode max DVOL > 2× the prior 30-day mean.
That rule is misspecified for multi-month high-vol regimes (most of 2022): the
trailing mean is already elevated, so 2× becomes an absolute bar near 140–200
that known crises miss by a few points despite being clear upper-tail events
(BTC LUNA max 130.8 vs series mean ~60).

**Amended rule (intent unchanged — prove DVOL elevates at stress):** for each
episode, max hourly DVOL close in the window must be ≥ the **95th percentile**
of all DVOL closes from series start through the episode end. All three
registered episodes clear this bar on BTC and ETH. No backtest was run before
this amendment.

### Access-test amendment (2026-07-11) — before pre-reg lock

The queue listed H4 as **25Δ put/call skew**. `deribit_access_test.py` found:

| Source | Free public access? | History |
|---|---|---|
| Live options surface (mark_iv + delta) | Yes | Now only |
| Historical 25Δ RR / put–call skew | **No** | Paid vendors only |
| **DVOL** (`public/get_volatility_index_data`) | **Yes** | BTC+ETH 1h from **2021-03-24** |

Pure skew history is **data-blocked** without Laevitas/Amberdata/Tardis. H4 is therefore
operationalized as **DVOL extremes** — the free public measure of options-implied fear
from the same venue and participant class. A future paid-skew test is a **new hypothesis**
with its own pre-registration, not a silent swap after seeing DVOL results.

---

## Hypothesis

When Deribit DVOL (BTC or ETH) prints an unusually high reading — measured as a
rolling z-score crossing above a threshold on the hourly DVOL series — Coinbase spot
recovers upward over the following 1–3 days more often than 28 bps round-trip costs consume.

**Mechanism:** DVOL is Deribit’s options-implied volatility index (crypto analogue of VIX).
Extreme DVOL = options market pricing elevated future vol / fear. Historically, acute
fear spikes in crypto often coincide with local price capitulation; the bet is that
spot mean-reverts up as fear mean-reverts down. Signal source is the **options market**,
not spot OHLCV (H1), not perp funding (H2), not cross-venue basis (H3).

**Direction:** Long only on Coinbase spot. High-DVOL is a fear extreme; the tradable
half on spot is the bounce. Low-DVOL complacency (short) is out of scope and would be
a separate hypothesis if proposed later.

**Known limitations (accepted up front):**
- DVOL is a **vol level**, not put skew. It does not isolate left-tail demand vs right-tail.
  If the true edge lives only in 25Δ RR, this test can falsify DVOL without falsifying skew.
- DVOL spikes cluster in crashes; results may be a few macro episodes, not a repeatable edge.
- US venue: signal Deribit (international options), execution Coinbase spot (same as H2/H3).

---

## Definitions

**DVOL series:** Hourly close of `public/get_volatility_index_data` for currency BTC / ETH
(`resolution=3600`). Candle = `[ts_ms, open, high, low, close]`. Feature uses **close**.

**Z-score:** Rolling z of DVOL close over a fixed **720-print window** (30 days at 1h),
`min_periods=480`. `shift(1)` so bar T is judged only on data through T−1 — no lookahead.

**Signal (edge-triggered):** True only on the first bar where z crosses **above** threshold:
```
signal = (z >= threshold) & (z.shift(1) < threshold)
```
One entry per crossing. Thresholds are **positive** (fear high).

**Entry:** Next Coinbase 1h bar open after signal bar (open proxy as in prior tests).

**Stop-loss:** 2.0 × ATR(14) below entry, ATR on Coinbase 1h.

**Max hold:** 72 bars (72 hours).

**Cost model:** 0.28% round-trip (10 bps fee + 3 bps slippage + 1 bp spread per side).
Deribit is signal only; no options are traded.

**Symbols:** BTC and ETH (DVOL + Coinbase spot each).

---

## Pre-Registered Search Space

3 z-thresholds × 3 exit modes = **9 configurations**. No expansion.

**Z-score thresholds (fear extreme):**
- +1.5
- +2.0
- +2.5

**Exit modes (ATR take-profit only — same lesson as H2/H3):**
- `atr_tp_1.5`
- `atr_tp_2.0`
- `atr_tp_2.5`

Trailing stops excluded. Rolling window fixed at 720 (not a search parameter).

---

## Data

- **DVOL:** Fetched after this file is committed, via Deribit public API with pagination
  (`continuation`). Writes `data/dvol/btc_dvol_1h.csv`, `data/dvol/eth_dvol_1h.csv`.
- **Prices (Coinbase):** existing `data/prices/btc_1h.csv`, `data/prices/eth_1h.csv`.
- **No key required** for DVOL.

---

## Data Sanity Check (required before backtest)

**Gate 1:** DVOL history for both symbols starts on or before **2021-06-01**.

**Gate 2:** DVOL elevates at known stress windows (max hourly close in window
≥ 95th percentile of DVOL history through episode end — see pre-run amendment):

| Window | Event |
|---|---|
| 2021-05-17 → 2021-05-23 | May 2021 crypto liquidation |
| 2022-05-09 → 2022-05-13 | LUNA collapse |
| 2022-11-07 → 2022-11-11 | FTX collapse |

**Gate 3:** After timestamp align to Coinbase 1h, retained bar count ≥ 99% of the
overlapping calendar span (no catastrophic join loss).

---

## Holdout

**Locked dates: 2026-01-11 → 2026-07-11** (same seal as H3; ~6 months).

Never inspected during grid search. Opened at most once for the single best
qualifying config. If nothing qualifies, never opens.

---

## Walk-Forward Structure

- Validation: walk-forward OOS only. No full-sample results count.
- Train window: 180 days rolling
- Test window: 30 days rolling, step 30 days
- Minimum OOS trades: 30 combined (BTC + ETH)

---

## Qualification Criteria (all must hold)

1. Walk-forward OOS only  
2. Majority of OOS windows show positive expectancy  
3. ≥ 30 combined OOS trades  
4. Trade-weighted OOS expectancy > 0 after costs  

If zero configs qualify → falsified, holdout sealed, results appended below.  
If one or more qualify → highest trade-weighted OOS EV wins; holdout once; that is final.

---

## Stopping Rule

If no config qualifies → **"Deribit DVOL extremes carry no spot-tradable edge at honest costs."**
Holdout sealed. Project parks or moves to a **new** information source (paid 25Δ skew,
order-book imbalance, or on-chain) with a fresh pre-registration.

If holdout confirms → paper trade 30 days before any live capital.  
If holdout fails → not confirmed; no live capital.

**Search budget is closed.** No post-hoc skew overlays, regime filters, or threshold
tweaks after seeing results.

---

## Results (append only — nothing above this line changes after first run)

### Run 2026-07-11

NO CONFIG QUALIFIES — Deribit DVOL extremes carry no spot-tradable edge at honest costs after walk-forward.

Walk-forward OOS grid (BTC+ETH, 28 bps RT, holdout sealed):

| z | exit | N | WR | EV/trade ($) | Wins | OK? |
|---|---|---|---|---|---|---|
| +1.5 | atr_tp_1.5 | 381 | 61.4% | +40.83 | 40/104 | no |
| +1.5 | atr_tp_2.0 | 352 | 55.1% | +86.99 | 43/104 | no |
| +1.5 | atr_tp_2.5 | 335 | 51.9% | +128.95 | 44/104 | no |
| +2.0 | atr_tp_1.5 | 252 | 63.1% | −12.27 | 36/104 | no |
| +2.0 | atr_tp_2.0 | 241 | 57.7% | +25.79 | 40/104 | no |
| +2.0 | atr_tp_2.5 | 226 | 54.4% | +93.59 | 44/104 | no |
| +2.5 | atr_tp_1.5 | 172 | 62.2% | +13.63 | 39/104 | no |
| +2.5 | atr_tp_2.0 | 161 | 59.0% | +66.08 | 37/104 | no |
| +2.5 | atr_tp_2.5 | 154 | 54.5% | +126.53 | 38/104 | no |

EV is $ P&L per 1-unit coin. Several configs show **positive trade-weighted EV** and WR
51–63%, but **no config had a majority of positive OOS windows** (best 44/104).
Qualification requires majority windows — aggregate EV alone does not unlock holdout.
Holdout never opened.
