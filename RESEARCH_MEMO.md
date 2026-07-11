# Final Research Memo — Crypto Quant System

**Status: PARKED** (2026-07-11)  
**Scope:** Alpha research closed under current constraints. This memo is the single source of truth for what was learned, what the product is *without* edge claims, and the only two research reopen paths worth writing down (futures/shorts; paid options skew).

Nothing in this document is a trade recommendation. Live capital remains **off**.

---

## 1. One-page verdict

Four pre-registered hypotheses were tested with honest costs, walk-forward out-of-sample windows, and locked holdouts. **None cleared the qualification bar.**

| ID | Information family | Free data? | Spot long-only? | Verdict |
|----|--------------------|------------|-----------------|---------|
| H1 | Price/volume + regime (RSI/MACD family) | Yes | Yes (+ futures path in engine) | Falsified |
| H2 | Perp funding extremes | Yes | Yes (Coinbase exec) | Falsified — direction real, costs win |
| H3 | OKX–Coinbase spot basis | Yes | Yes | Falsified — abundant sample, negative EV |
| H4 | Deribit DVOL (options fear proxy) | Yes | Yes | Falsified — **positive aggregate EV**, failed **majority-window** stability |

**Realistic conclusion (not slogans):**

- Free, public, crowded signals on **Coinbase spot at ~28 bps RT** do not produce a **stable, walk-forward-qualified** rule set in this framework.
- Some effects are **directionally real** (funding bounce, DVOL fear). “Real” ≠ “tradable under our bar.”
- H4 is the important nuance: trade-weighted EV can look good while **regime concentration** fails majority positive windows. That is not a green light; sealing holdout was correct.
- Historical **25Δ put/call skew** is **not free** on Deribit public API. Untested ≠ false. Untested = unpaid.

**Alpha research is parked.** The codebase remains a **research + monitoring product**, not a proven money machine.

---

## 2. Qualification bar (do not weaken after the fact)

A config **qualifies** only if **all** hold:

1. Walk-forward OOS only (no full-sample cherry-pick)
2. Majority of OOS windows have positive expectancy
3. ≥ 30 combined OOS trades (BTC + ETH unless stated otherwise)
4. Trade-weighted OOS EV > 0 **after** costs

Holdout (typically final ~6 months) opens **at most once**, only for the single best qualifier. If nothing qualifies, holdout stays sealed forever for that hypothesis.

**Why this bar exists:** H4-style results (good aggregate EV, bad window stability) are exactly what discretionary traders and curve-fitters promote. The bar rejects them.

---

## 3. Cost model (ground truth for this project)

| Mode | Round-trip (approx) | Notes |
|------|---------------------|--------|
| Spot | **28 bps** | 10 fee + 3 slip + 1 spread per side |
| Futures (engine path) | **17 bps** + funding | Lower friction; enables shorts |

Many “edges” online assume near-zero costs. Under 28 bps spot, **breakeven WR is brutal** once stop/target geometry is honest.

---

## 4. Hypothesis dossier (realistic summary)

### H1 — RSI/MACD + regime
- **Killers:** HMM state relabeling artifact (phantom 64% WR), bad TP/SL geometry on 5m, signal drought under stable regimes, 1h still failed R:R + sample.
- **Lesson:** Indicator soup on OHLCV is the same information family. Don’t retest dressed variants.

### H2 — Funding extremes → spot long
- **Killers:** WR often >50% but EV ≈ 0 or negative after 28 bps; trailing stops catastrophic.
- **Lesson:** Positioning signal can be real and still untradable on spot.

### H3 — OKX–Coinbase basis → spot long
- **Killers:** All 9 configs negative EV; hundreds–thousands of OOS trades — not a sample problem.
- **Lesson:** Cross-venue basis widens in stress; that does not fund a long-Coinbase catch-up rule after costs.

### H4 — DVOL extremes → spot long
- **Killers:** Stability — best window win rates ~42% (44/104). Several configs **positive** $EV and WR 51–63%.
- **Lesson:** Options-implied fear has intermittent value; not a productized rule under the bar. Free path is DVOL; **true 25Δ skew is paid**.

Detail lives in: `README.md` postmortems, `hypothesis{2,3,4}_preregistration.md`, `HYPOTHESIS_QUEUE.md`.

---

## 5. PARK rules

While parked:

| Do | Do not |
|----|--------|
| Use the system as a **non-alpha product** (below) | Claim “edge found” from H1–H4 |
| Keep holdouts sealed for closed hypotheses | Re-open holdouts or retune thresholds post-hoc |
| Log market state (funding, DVOL, basis) for later | Run live capital on unqualified signals |
| Draft a **new** pre-reg before any new backtest | “Just try one more z” on free OHLCV/funding/basis/DVOL |

**Reopen research only via §7 or §8** (or a new information family with its own pre-reg). Not via H1–H4 remixes.

---

## 6. Non-alpha product features

These are **what the project is for while alpha is parked**. No expectancy claim. Value = observation, risk hygiene, research discipline, and operator tooling.

### 6.1 Research lab (already built)

| Capability | Files | Product use |
|------------|-------|-------------|
| Honest backtest + WF + holdout | `backtest.py`, `funding_backtest.py`, `basis_backtest.py`, `dvol_backtest.py` | Reproduce past experiments; template for any future pre-reg |
| Pre-registration discipline | `hypothesis*_preregistration.md`, `HYPOTHESIS_QUEUE.md` | Prevents silent curve-fitting |
| Stable regime labels | `regime_stable.py` | Regime *context* for dashboards (not a trade gate marketed as edge) |
| Cost model in code | shared 14 bps/side constants | Teach “after costs” thinking |
| Sanity gates | `sanity_check.py`, `basis_sanity_check.py`, `dvol_sanity_check.py` | Data integrity before any study |
| Access tests | `deribit_access_test.py` | Know free vs paid data walls *before* promising a study |

**Product framing:** “Quant research notebook + validation harness,” not “alpha generator.”

### 6.2 Market state monitors (observe, don’t auto-trade)

| Feed | Files | Non-alpha feature |
|------|-------|-------------------|
| Funding z-score | `live_monitor.py`, funding CSVs | Alert when funding is extreme (context / journal) |
| DVOL level / z | `fetch_dvol.py`, `dvol_features.py` | Fear gauge on dashboard |
| OKX–CB basis | `basis_features.py`, price CSVs | Cross-venue stress indicator |
| Multi-venue prices | `fetch_prices_*.py` | Data quality + alignment checks |

**Rules for monitors:**

- Alerts are **informational** (log, webhook optional later).
- Default: **no order routing** from monitors.
- If a human trades after an alert, that is **discretionary** and outside the validated system — log it separately; do not backfill as “system PnL.”

### 6.3 Operator cockpit (UI / ops)

| Piece | Files | Non-alpha feature |
|-------|-------|-------------------|
| Dashboard shell | `app.py` | Status, positions (paper), feeds health |
| Engine shell | `quant_engine.py`, `main.py`, `run_system.sh` | Paper loop, logging, config-driven modes |
| Preflight | `diagnostic.py` | Config, deps, keys present, model file exists |
| Config | `config/config.yaml` | Single place for modes and symbols |
| ML artifact pipeline | `models/train_model.py`, `tune_lightgbm.py` | Retrain *experiments* with AUC gate — not marketed as live edge |

**Product framing:** “Paper trading cockpit + health checks.” `ENABLE_TRADING` stays false until a future hypothesis qualifies **and** a 30-day paper period is completed (per historical stopping rules).

### 6.4 Suggested non-alpha roadmap (build without reopening alpha)

**Shipped (Phases 0–3, 2026-07-11):**

| Phase | Deliverable |
|-------|-------------|
| 0 | `enable_trading: false`, `research_parked: true`, parked banner, diagnostic park checks |
| 1 | `market_state.py` → `data/market_state.json` (funding + DVOL + basis z) |
| 2 | `refresh_data.py` freshness gates (+ optional `--fetch`) |
| 3 | Dashboard `/api/market-state`, `/api/park`, Market State panel, engine-optional APIs |

```bash
python diagnostic.py
python market_state.py
python refresh_data.py          # exit 1 if stale
python app.py                   # http://127.0.0.1:8083
```

**Shipped (Phases 4–6, 2026-07-11):**

| Phase | Deliverable |
|-------|-------------|
| 4 | `alert_notify.py` — webhook/Telegram via env; 8h dedup; called from `market_state` |
| 5 | `export_journal.py` → `logs/journal_*.md` + `journal_latest.md` |
| 6 | `paper_blotter.py` + `/api/blotter` + dashboard Paper Blotter panel (manual only) |

```bash
python export_journal.py
python paper_blotter.py add --symbol BTC --side note --reason discretionary --note "..."
# env: ALERT_WEBHOOK_URL and/or TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID
```

**Still deferred:** TradingView/MT bridge until §7/§8 qualifies.

### 6.5 MCP bridge (research lab)

| Item | Path |
|------|------|
| Server | `mcp_server.py` (stdio FastMCP) |
| Project config | `.grok/config.toml` → `[mcp_servers.crypto_quant]` |
| Tools | `get_park_status`, `list_engines`, `refresh_data`, `market_state`, `export_journal`, `run_backtest` |

**Modes for `run_backtest`:**
- `research_replay` (default) — diagnostic full-history runs; sets `CRYPTO_QUANT_NO_APPEND=1` so sealed pre-reg files are not rewritten
- `qualification` — **blocked** while `research_parked: true`

```bash
python mcp_server.py --self-test
# Restart Grok session so project MCP is picked up; then: grok mcp list / doctor
```

### 6.5 Explicit non-goals (while parked)

- Marketing “AI alpha” or “64% win rate” (that number was an artifact).
- Optimizing H1–H4 thresholds for prettier equity curves.
- Live size on Coinbase/Binance from this repo’s signals.

---

## 7. Reopen path A — Futures + shorts

**Why this is a different game (not a free remix of H1–H4):**

- Cost model drops toward **~17 bps RT + funding** (still honest; still not free).
- **Shorts** become available — H2/H3/H4 all threw away half the distribution (only long spot).
- Funding *earning* on shorts when funding is positive is a **different economic claim** than “spot bounce after negative funding.”

### 7.1 What must be true before any futures backtest

1. **New pre-registration file** (e.g. `hypothesis5_futures_*.md`) — H2/H3/H4 results must not be used to pick thresholds.
2. **Venue + legal path** fixed (who holds the futures account; US constraints).
3. **Cost model locked:** fees, slip, spread, **funding accrual** on both longs and shorts.
4. **Shared code path:** same simulator for research and paper; no “backtest magic fills.”
5. **Search budget locked** before first run (thresholds × exits × direction flags).
6. **Holdout locked** by calendar dates before fetch for that study.

### 7.2 Sensible first futures hypotheses (examples only — still need pre-reg)

| Idea | Why not “just H2 again” |
|------|-------------------------|
| Symmetric funding extremes (long on z≤−k, short on z≥+k) | Uses both tails; funding PnL explicit |
| DVOL spike with **optional short** only if structure allows | Different from H4 spot-only |
| Inventory / basis on **perps vs spot** with hedge | Closer to structural arb than prediction |

Do **not** start with “H1 RSI but on futures.” Same information family, lower fees might still not save bad R:R.

### 7.3 Engineering checklist (when unparked)

- [ ] Futures cost + funding module in one place (extend existing futures path in `backtest.py` / engine)
- [ ] Symbol map: which perp, which index, which settle currency
- [ ] Paper futures blotter in dashboard (non-alpha until qualified)
- [ ] Liquidation / max leverage caps in sim (realism)
- [ ] Pre-reg → sanity → dry-run event counts → WF → holdout

### 7.4 Kill criteria (same bar)

Majority windows + N≥30 + EV>0 after costs. No “shorts always work in bears” storytelling after seeing results.

---

## 8. Reopen path B — Paid 25Δ put/call skew (H4b)

**Why this is not H4:**

- H4 tested **DVOL level** (vol height). Skew tests **put vs call demand** (shape of the smile).
- Free Deribit API: live surface OK; **historical 25Δ RR / skew archive not available** (`deribit_access_test.py`).
- Vendors (illustrative): Laevitas, Amberdata, Tardis — **budget + contract before any study**.

### 8.1 Preconditions (all required)

1. **Budget approved** for ≥ full history needed for 180d train / 30d test WF + 6m holdout (roughly multi-year BTC+ETH 1h or daily skew).
2. **Vendor pilot:** pull sample, verify timestamps, units (RR vs (put−call)/ATM), survivorship.
3. **Pre-registration** *before* bulk download used for research (`hypothesis_H4b_preregistration.md`).
4. Explicit statement: H4 DVOL results **do not** set H4b thresholds (no peek transfer).
5. Execution model chosen up front: still Coinbase spot long-only, or futures — **costs must match**.

### 8.2 Suggested locked definition (draft — finalize in pre-reg only)

- **Skew:** 25Δ risk reversal or normalized (IV_put_25 − IV_call_25) / IV_ATM, fixed tenor (e.g. 7d or 30d — pick one).
- **Signal:** edge-triggered z-score of skew (fear = elevated put skew).
- **Search:** ≤ 3 thresholds × ≤ 3 ATR exits (match H2–H4 discipline).
- **Sanity:** skew spikes at May 2021 / LUNA / FTX (upper tail vs history).
- **Bar:** same four qualification rules; holdout sealed by default.

### 8.3 Product features that support H4b without claiming edge

Even before buying data:

| Feature | Purpose |
|---------|---------|
| Live Deribit surface snapshot | Daily job: store mark_iv + delta by strike for *future* history build |
| Vendor adapter interface | `data/skew/` schema + loader stubs |
| Cost of data in memo | Never hide subscription burn in “research” |

Optional: start **collecting live surface** now so a free-ish history accumulates; still not a substitute for multi-year vendor history if the study needs 2021–2022 crises.

### 8.4 Kill criteria

If paid skew fails the same bar → document and **stop options-fear line** unless a new family (e.g. dealer gamma) is pre-registered with new data.

---

## 9. What “success” means from here

| Mode | Success looks like |
|------|--------------------|
| **Parked product** | Reliable monitors, clean data, honest research archive, no false alpha claims |
| **Futures reopen** | One pre-reg, one verdict, holdout discipline unchanged |
| **Paid skew reopen** | Paid data justified by pilot quality; same bar; no DVOL threshold reuse |

**Failure mode to avoid:** using this memo’s H4 positive EV as emotional permission to trade DVOL live. That path is explicitly closed.

---

## 10. File map (parked inventory)

| Area | Paths |
|------|--------|
| Queue / this memo | `HYPOTHESIS_QUEUE.md`, `RESEARCH_MEMO.md` |
| H1 engine / backtest | `quant_engine.py`, `backtest.py`, `regime_stable.py` |
| H2 | `funding_*.py`, `hypothesis2_preregistration.md` |
| H3 | `basis_*.py`, `fetch_prices_okx.py`, `hypothesis3_preregistration.md` |
| H4 | `dvol_*.py`, `fetch_dvol.py`, `deribit_access_test.py`, `hypothesis4_preregistration.md` |
| Non-alpha ops | `app.py`, `diagnostic.py`, `live_monitor.py`, `main.py`, `config/config.yaml` |

Data under `data/` is local (gitignored). Reproduce with fetch scripts.

---

## 11. Sign-off

| Item | State |
|------|--------|
| Alpha research | **PARKED** |
| Live capital | **OFF** |
| Holdouts H2–H4 | **Sealed** |
| Non-alpha product | **Allowed** (monitors, cockpit, research lab) |
| Futures + shorts | **Documented only** — needs new pre-reg to unpark |
| Paid 25Δ skew | **Documented only** — needs budget + pre-reg to unpark |

*Memo frozen at park. Amend only with dated sections if a reopen path is activated.*
