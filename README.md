# Crypto Quant System

A complete quantitative trading research framework for crypto — honest cost model, stable regime detection, walk-forward validation with holdout discipline.

**Status: RESEARCH PARKED (2026-07-11).**  
Four hypotheses falsified under the pre-registered bar. No live edge claim.  
→ **Canonical write-up:** [`RESEARCH_MEMO.md`](RESEARCH_MEMO.md) (findings, non-alpha product features, futures/shorts reopen path, paid 25Δ skew path).  
→ **Queue:** [`HYPOTHESIS_QUEUE.md`](HYPOTHESIS_QUEUE.md)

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

## Postmortem — Hypothesis 2: Funding Rate Extremes (2026-07-10)

**Hypothesis tested:** When Binance USDT-M perpetual funding is extremely negative (z-score ≤ −2.0 on 30-day rolling window), spot price mean-reverts upward over the following 1–3 days more often than costs consume. Signal from Binance perps; execution on Coinbase spot (US-legal venue match).

**What was run:**
- Spot long-only, 1h bars, Coinbase prices (2019-09-01 → 2026-07-10, 60k bars/symbol)
- Funding: Binance USDT-M perps via data.binance.vision, 7,119 prints/symbol
- 3 z-score thresholds × 5 exit modes = 15 pre-registered configs
- Edge-triggered entry (one trade per extreme event, not one per bar-while-extreme)
- Walk-forward OOS with locked 6-month holdout — never opened, nothing qualified
- Cost model: 28 bps round-trip
- Ground-truth episodes confirmed in data: COVID crash, May 2021, LUNA, FTX

**Results (all 15 configs failed):**

| Config | N | WR | EV/trade |
|---|---|---|---|
| z≤−2.5, atr_tp_2.5 (best) | 169 | 51.5% | −$0.01 |
| z≤−2.5, atr_tp_2.0 | 172 | 55.8% | −$0.08 |
| z≤−2.0, atr_tp_2.5 | 277 | 48.7% | −$0.07 |
| trailing stop configs | 175–539 | 21–35% | −$0.29 to −$0.47 |

**What the data showed:**
- Directional tendency is real — ATR-TP configs hit 47–59% WR, above chance. Mean reversion after funding extremes happens.
- 28 bps round-trip cost consumes it entirely. The closest config (z≤−2.5, atr_tp_2.5) lands at −$0.01/trade after costs.
- Trailing stops fatal: nearly 100% of exits were stop-outs. The signal's edge lives in a narrow window that trailing logic can't hold.
- Sample size was not the issue: 169–539 OOS trades per config.

**One-line verdict:** Funding extremes carry a real directional signal, but not large enough to survive honest spot execution costs at any pre-registered configuration.

---

## Postmortem — Hypothesis 3: OKX–Coinbase Spot Basis (2026-07-11)

**Hypothesis tested:** When OKX BTC/ETH spot trades at an unusually high premium to Coinbase (basis z-score crosses below threshold), Coinbase catches up upward within 1–3 days more often than 28 bps RT costs consume. Cross-venue demand differential as the information source.

**What was run:**
- Spot long-only Coinbase, 1h bars (2019-09-01 → 2026-07-10, ~60k bars/symbol)
- OKX 1h closes via ccxt; Coinbase 1h from prior fetch
- 3 z-thresholds (−1.0 / −1.5 / −2.0) × 3 ATR exits = 9 pre-registered configs
- Edge-triggered entry on OKX-premium crossing; SL 2×ATR; max hold 72h
- Walk-forward OOS (180d train / 30d test) with locked 6-month holdout — never opened
- Sanity gates passed: history from 2019-09, basis widens at COVID/LUNA/FTX, bar counts within 0.05%

**Results (all 9 configs failed):**

| Config | N | WR | EV/trade (1-unit $) | Wins |
|---|---|---|---|---|
| z≤−1.5, atr_tp_2.5 (best) | 1074 | 44.0% | −$58.56 | 48/142 |
| z≤−1.0, atr_tp_2.5 | 1617 | 46.2% | −$61.11 | 51/142 |
| z≤−1.0, atr_tp_1.5 | 1991 | 55.3% | −$85.20 | 41/142 |
| z≤−2.0, atr_tp_1.5 | 781 | 51.9% | −$106.80 | 41/142 |

**What the data showed:**
- Sample size was never the problem: 688–1991 OOS trades per config.
- Some configs clear 50% WR (e.g. z≤−1.0 / atr_tp_1.5 at 55.3%), but not enough to cover SL geometry + 28 bps after costs.
- No config had a majority of positive walk-forward windows (best: 51/142).
- Basis does widen under stress (sanity gate 2), but the edge-triggered long-Coinbase catch-up bet does not produce positive expectancy.

**One-line verdict:** OKX–Coinbase spot basis carries no spot-tradable edge at honest costs at any pre-registered configuration. Holdout sealed.

---

## Postmortem — Hypothesis 4: Deribit DVOL Extremes (2026-07-11)

**Hypothesis tested:** When Deribit DVOL (options-implied vol index) prints an unusually high z-score, Coinbase spot recovers within 1–3 days more often than 28 bps RT costs consume. Free-path operationalization of options-market fear after historical 25Δ skew proved unavailable without paid vendors.

**What was run:**
- Spot long-only Coinbase, 1h bars aligned to DVOL 1h (2021-03-24 → 2026-07-10, ~46k bars/symbol)
- DVOL via Deribit `public/get_volatility_index_data` (paginated, no key)
- 3 z-thresholds (+1.5 / +2.0 / +2.5) × 3 ATR exits = 9 pre-registered configs
- Edge-triggered entry on fear spike; SL 2×ATR; max hold 72h
- Walk-forward OOS (180d train / 30d test) with locked 6-month holdout — never opened
- Sanity gates passed (history from 2021-03; upper-tail DVOL at May 2021 / LUNA / FTX; 99.97% join retention)

**Results (all 9 configs failed majority-window rule):**

| Config | N | WR | EV/trade (1-unit $) | Wins |
|---|---|---|---|---|
| z≥+1.5, atr_tp_2.5 (best EV) | 335 | 51.9% | **+$128.95** | 44/104 |
| z≥+2.5, atr_tp_2.5 | 154 | 54.5% | **+$126.53** | 38/104 |
| z≥+2.0, atr_tp_2.5 | 226 | 54.4% | **+$93.59** | 44/104 |
| z≥+2.0, atr_tp_1.5 | 252 | 63.1% | −$12.27 | 36/104 |

**What the data showed:**
- Unlike H2/H3, several configs had **positive trade-weighted OOS EV** after costs and WR 51–63%.
- Sample size fine: 154–381 OOS trades.
- **Stability failed:** no config had a majority of positive walk-forward windows (best 44/104 ≈ 42%). Edge is concentrated in a minority of regimes — not a reliably tradable rule under the pre-registered bar.
- Holdout correctly stayed sealed. Positive aggregate EV without window majority is not a green light.

**One-line verdict:** DVOL extremes show an intermittent positive tendency that does not clear walk-forward stability; no spot-tradable edge under pre-registered qualification. Holdout sealed.

---

## What's Built

| Component | File | Purpose |
|---|---|---|
| Quantitative engine | `quant_engine.py` | Signal generation, regime detection, ML veto, live execution |
| Stable HMM | `regime_stable.py` | Deterministic regime labeling — states don't flip meaning on refit |
| Honest backtest | `backtest.py` | Per-side costs, funding, HTF lookahead fix, WF with holdout |
| Funding features / backtest | `funding_features.py`, `funding_backtest.py` | H2 signal + walk-forward |
| Basis features / backtest | `basis_features.py`, `basis_backtest.py` | H3 OKX–Coinbase basis + walk-forward |
| DVOL features / backtest | `dvol_features.py`, `dvol_backtest.py`, `fetch_dvol.py` | H4 Deribit DVOL + walk-forward |
| Model training | `models/train_model.py` | LightGBM retrain with AUC gate (new model must beat old on held-out 20%) |
| Hyperparam search | `tune_lightgbm.py` | Optuna time-series CV for the LightGBM classifier |
| Health check | `diagnostic.py` | Config/deps/model/API preflight before starting the engine |
| Dashboard | `app.py` | FastAPI cockpit wrapping `QuantEngine` (paper/live UI) |
| Funding monitor | `live_monitor.py` | OKX funding z-score poller + `alerts.log` (H2 tooling; no live capital) |
| Config | `config/config.yaml` | All tunable parameters |
| Hypothesis queue | `HYPOTHESIS_QUEUE.md` | Serial discipline: one hypothesis, one verdict, then next |

**Cost model** (applied per side, entry and exit independently):
- Spot: 10 bps fee + 3 bps slippage + 1 bp spread = 28 bps RT
- Futures: 4.5 bps fee + 3 bps slippage + 1 bp spread = 17 bps RT + funding

**Regime gate:** `high_vol_bear` / `high_vol_bull` only (the two regimes with any measured edge). ML veto blocks longs when model predicts fall (prob < 0.38) and shorts when it predicts rise (prob > 0.62).

---

## Parked — what happens next

Alpha research is **closed** under free data + spot + 28 bps. See [`RESEARCH_MEMO.md`](RESEARCH_MEMO.md).

| Track | Action |
|-------|--------|
| **Non-alpha product** | Monitors, dashboard, diagnostics, research harness — no edge claims (§6 of memo) |
| **Reopen A** | Futures + shorts — new pre-reg only (§7) |
| **Reopen B** | Paid 25Δ skew — budget + pre-reg only (§8) |
| **Do not** | Remix H1–H4 free signals; open sealed holdouts; trade live on these configs |

### Non-alpha product commands (Phases 0–3)

```bash
# Park health
python diagnostic.py

# Unified funding + DVOL + basis snapshot → data/market_state.json
python market_state.py

# Freshness report (exit 1 if stale); --fetch re-downloads (slow)
python refresh_data.py
python refresh_data.py --fetch

# Dashboard (trading default OFF; parked banner + market state panel)
python app.py   # http://127.0.0.1:8083

# Phase 4–6
python export_journal.py
python paper_blotter.py add --symbol BTC --side note --reason discretionary --note "watching DVOL"
python paper_blotter.py list
# Optional alerts: set ALERT_WEBHOOK_URL and/or TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID

# MCP bridge (Grok / any MCP client) — project config: .grok/config.toml
python mcp_server.py --self-test
# tools: get_park_status, list_engines, refresh_data, market_state,
#         export_journal, run_backtest (research_replay default; qualification blocked while parked)

# Trading readiness (infrastructure — H1–H4 are still falsified)
python trade_readiness.py              # prints WHAT'S STILL MISSING FOR LIVE
python trade_readiness.py --paper-smoke
# Paper: mode=paper + trading.enable_paper=true (default) → python main.py
# Live: see TRADING_SETUP.md — needs Coinbase keys; Binance geo-blocked here

# TradingView + MetaTrader bridges (see BRIDGES.md)
# export BRIDGE_TOKEN=... then python app.py
# TV webhook: POST /api/tv/webhook
# MT poll:    GET  /api/mt/signals/pending?token=...
# EA sample:  bridges/metatrader/AlphaCryptoBridge.mq5
```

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

# H3 OKX–Coinbase basis (after sanity gates)
python basis_sanity_check.py
python basis_backtest.py --dry-run
python basis_backtest.py

# H4 Deribit DVOL extremes
python deribit_access_test.py
python fetch_dvol.py
python dvol_sanity_check.py
python dvol_backtest.py --dry-run
python dvol_backtest.py
```
