# Crypto Quant System

A complete quantitative trading research framework for crypto — honest cost model, stable regime detection, walk-forward validation with holdout discipline.

---

## Postmortem

**Hypothesis tested:** A rule-based signal generator (RSI/MACD/ADX/squeeze/volume + HTF bias) gated on HMM-detected high-volatility regimes can produce positive expectancy on BTC/ETH after realistic transaction costs.

**What was run:**
- Spot long-only (5m, Binance cost model: 28 bps round-trip)
- Futures long+short (5m, 17 bps RT + funding term)
- 1h long-only spot (Path C)
- Regime variants: strict gate (high_vol_bear/bull only), loose gate (all four non-mean-reverting regimes)
- TP grid: fixed 0.3% through 1.5%, ATR 1.0×–2.0×
- All evaluated via walk-forward with a locked 14-day holdout never touched during search

**What killed each path:**

- *Original 64% WR short edge* — artifact of the old `RegimeDetector`, which relabeled HMM states arbitrarily on every refit. State 0 silently changed meaning between fits, producing phantom regime consistency. `StableRegimeHMM` (deterministic state labeling by volatility rank) corrected this; the edge evaporated.
- *TP geometry* — the 0.3% fixed TP against a 1.2×ATR stop-loss requires ~73% WR to break even. Nothing measured came close. Widening TP to 1.5% produced 0% hit rate on 5m bars — the SL fires before the target is reached, because typical 5m moves are smaller than the ATR-implied range. The timeframe is the mismatch, not the multiplier.
- *Signal drought* — with the stable HMM's correct (conservative) classification, the gated regimes occur ~1 trade/month per symbol. 22 OOS trades in 6 weeks of search data is insufficient to distinguish edge from noise.
- *Walk-forward confirmation (5m)* — no TP configuration produced a majority of positive OOS windows with 30+ combined trades. The holdout was never unlocked because nothing qualified.
- *1h bars* — also tested against the same framework with time-sensitive params rescaled (MAX_HOLD=24 bars, REFIT=72 bars, ATR-based TP). At 1h, fixed TPs become reachable (0.3% hits 67% of the time vs 5% at 5m), but R:R remains broken: 0.3% TP against a 1.2×ATR SL requires ~77% WR; measured WR is 67%. ATR-based targets hit 27% with 36% WR, still below the ~55% breakeven at 1:1 R:R. Sample drought persists (10–12 OOS trades in 9 months). No config qualified. Holdout never unlocked.

**One-line verdict:** No demonstrable edge at 5m or 1h with RSI/MACD-family signals at honest costs, any configuration tested.

**What this project is not:** a failure. The infrastructure is correct and reusable.

---

## What's Built

| Component | File | Purpose |
|---|---|---|
| Quantitative engine | `quant_engine.py` | Signal generation, regime detection, ML veto, live execution |
| Stable HMM | `regime_stable.py` | Deterministic regime labeling — states don't flip meaning on refit |
| Honest backtest | `backtest.py` | Per-side costs, funding, HTF lookahead fix, WF with holdout |
| Model training | `models/train_model.py` | LightGBM retrain with AUC gate (new model must beat old on held-out 20%) |
| Config | `config/config.yaml` | All tunable parameters |

**Cost model** (applied per side, entry and exit independently):
- Spot: 10 bps fee + 3 bps slippage + 1 bp spread = 28 bps RT
- Futures: 4.5 bps fee + 3 bps slippage + 1 bp spread = 17 bps RT + funding

**Regime gate:** `high_vol_bear` / `high_vol_bull` only (the two regimes with any measured edge). ML veto blocks longs when model predicts fall (prob < 0.38) and shorts when it predicts rise (prob > 0.62).

---

## Next Hypothesis (when the itch returns)

The cheapest next test is sitting in the file tree: 1h bars against the same framework. Targets are reachable relative to costs at that resolution, regime dwell time is longer (the HMM has more signal), and the walk-forward has 12 months to work with instead of 55 days. Same `backtest.py`, one flag change.

---

## Backtest Usage

```bash
# Standard backtest
python backtest.py --mode spot --months 2

# Futures + shorts
python backtest.py --mode futures --allow-shorts --months 2

# Walk-forward only
python backtest.py --walk-forward --mode futures --allow-shorts

# Combined TP grid × walk-forward with holdout (the honest experiment)
python backtest.py --tp-grid --walk-forward --loose-gate --mode futures --allow-shorts --holdout-days 14

# 1h long-only
python backtest.py --timeframe 1h --months 12 --mode spot
```
