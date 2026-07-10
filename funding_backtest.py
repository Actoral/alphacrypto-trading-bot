"""
funding_backtest.py — Walk-forward backtest for Hypothesis 2.

Pre-registration: hypothesis2_preregistration.md (do not edit after first run).

Search space (pre-registered, no expansion):
  z-thresholds : -1.5, -2.0, -2.5
  exit modes   : atr_tp_1.5, atr_tp_2.0, atr_tp_2.5, trail_1.5, trail_2.0
  stop loss    : 2×ATR (fixed for all modes)
  max hold     : 72 bars (3 calendar days at 1h)
  costs        : 28 bps round-trip spot

Stopping rule (pre-registered):
  Qualifies only if:  OOS-only | majority windows positive | ≥30 OOS trades | EV > 0
  Holdout             : final 6 months, opened at most once for the winner.

Usage:
    python funding_backtest.py                         # full experiment
    python funding_backtest.py --symbols BTC ETH       # explicit symbols
    python funding_backtest.py --dry-run               # check data loads, no sim
"""

import argparse
import os
import sys
import warnings
from typing import List, Optional

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from quant_engine import DataPipeline
from funding_features import build_funding_features, entry_signal

COST_PER_SIDE = 0.0014      # 10 bps fee + 3 bps slip + 1 bp spread
ROUND_TRIP    = COST_PER_SIDE * 2   # 28 bps
SL_ATR_MULT   = 2.0
MAX_HOLD_BARS = 72           # 3 days at 1h

Z_THRESHOLDS  = [-1.5, -2.0, -2.5]

EXIT_MODES    = ["atr_tp_1.5", "atr_tp_2.0", "atr_tp_2.5", "trail_1.5", "trail_2.0"]

SYMBOL_MAP = {
    "BTC": {
        "yf":      "BTC-USD",
        "funding": "data/funding/btc_funding.csv",
        "prices":  "data/prices/btc_1h.csv",    # full history via fetch_prices.py
    },
    "ETH": {
        "yf":      "ETH-USD",
        "funding": "data/funding/eth_funding.csv",
        "prices":  "data/prices/eth_1h.csv",
    },
}


# ── Data loading ──────────────────────────────────────────────────────────────

def load_funding(path: str) -> pd.DataFrame:
    df = pd.read_csv(path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    return df.sort_values("timestamp").reset_index(drop=True)


def load_price_bars(sym_cfg: dict) -> pd.DataFrame:
    """
    Load 1h OHLCV bars. Prefers the full-history CSV from fetch_prices.py.
    Hard-fails if that CSV is missing — a silent yfinance fallback would
    silently cap at 730 days and miss the 2021-2022 episodes that are the
    ground truth for this hypothesis.
    """
    price_path = sym_cfg["prices"]
    if not os.path.exists(price_path):
        raise RuntimeError(
            f"\n  MISSING: {price_path}\n"
            f"  Run:  python fetch_prices.py\n"
            f"  (yfinance fallback is intentionally disabled — it caps at 730 days\n"
            f"   and silently omits May 2021, LUNA May 2022, and FTX Nov 2022.)"
        )

    df = pd.read_csv(price_path)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df = df.set_index("timestamp").sort_index()

    # engineer_features expects standard OHLCV column names; CSV already has them
    dp = DataPipeline()
    df = dp.engineer_features(df)
    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC")
    else:
        df.index = df.index.tz_convert("UTC")
    return df


# ── Simulation ────────────────────────────────────────────────────────────────

def _exit_price_and_reason(bar_high, bar_low, bar_close,
                           sl, tp, trail_dist,
                           peak_since_entry, exit_mode, bars_open):
    """Returns (exit_price, reason) or (None, None) if position stays open."""
    # Update trailing peak
    new_peak = max(peak_since_entry, bar_high)

    # Trailing stop recalculates from new peak
    if "trail" in exit_mode:
        trail_sl = new_peak - trail_dist
        sl = max(sl, trail_sl)   # ratchet only upward

    # Check exits (SL checked before TP — conservative)
    if bar_low <= sl:
        return sl, "sl", new_peak, sl
    if tp is not None and bar_high >= tp:
        return tp, "tp", new_peak, sl
    if bars_open >= MAX_HOLD_BARS:
        return bar_close, "timeout", new_peak, sl

    return None, None, new_peak, sl


def simulate(df: pd.DataFrame, funding: pd.DataFrame,
             z_threshold: float, exit_mode: str,
             symbol: str = "") -> dict:
    """
    Bar-by-bar simulation on a merged price+funding DataFrame.

    df      : 1h price bars with engineer_features() applied
    funding : raw funding CSV (timestamp, funding_rate)
    """
    feats  = build_funding_features(df, funding)
    sigs   = entry_signal(feats, z_threshold=z_threshold)

    trades = []
    equity = 10_000.0
    pos    = None   # None or dict

    atr_col = "atr" if "atr" in feats.columns else None

    for i in range(1, len(feats)):
        bar   = feats.iloc[i]
        prev  = feats.iloc[i - 1]
        price = float(bar["Close"])
        high  = float(bar["High"])
        low   = float(bar["Low"])
        atr   = float(bar[atr_col]) if atr_col else price * 0.005

        # ── Manage open position ──────────────────────────────────────────
        if pos is not None:
            ep, reason, pos["peak"], pos["sl"] = _exit_price_and_reason(
                high, low, price,
                pos["sl"], pos.get("tp"), pos.get("trail_dist"),
                pos["peak"], exit_mode, pos["bars_open"],
            )
            pos["bars_open"] += 1

            if ep is not None:
                fill = ep * (1 - COST_PER_SIDE)    # sell at slightly below exit
                raw  = (fill - pos["entry_fill"]) * pos["qty"]
                equity += raw
                trades.append({
                    "symbol":    symbol,
                    "entry_bar": pos["entry_bar"],
                    "bars_held": pos["bars_open"],
                    "entry":     round(pos["entry"], 2),
                    "exit":      round(ep, 2),
                    "pnl":       round(raw, 4),
                    "reason":    reason,
                    "z_at_entry": round(pos["z_entry"], 4),
                })
                pos = None
            continue

        # ── Entry logic ───────────────────────────────────────────────────
        # sigs is edge-triggered: True on the bar where the extreme FIRST appears.
        # We enter on the NEXT bar's open (current bar `i` if sig was on bar i-1).
        if not sigs.iloc[i - 1]:
            continue

        sl_dist = atr * SL_ATR_MULT
        sl      = price - sl_dist

        tp = None
        trail_dist = None
        if exit_mode == "atr_tp_1.5":
            tp = price + atr * 1.5
        elif exit_mode == "atr_tp_2.0":
            tp = price + atr * 2.0
        elif exit_mode == "atr_tp_2.5":
            tp = price + atr * 2.5
        elif exit_mode == "trail_1.5":
            trail_dist = atr * 1.5
        elif exit_mode == "trail_2.0":
            trail_dist = atr * 2.0

        fill = price * (1 + COST_PER_SIDE)   # buy at slightly above mid
        qty  = min(
            equity * 0.01 / sl_dist,          # 1% risk per trade
            min(equity * 0.10, 50.0) / price, # max 10% / $50 position
        )
        if qty * price < 10:
            continue

        equity -= (fill - price) * qty   # entry slippage friction
        pos = {
            "entry":      price,
            "entry_fill": fill,
            "sl":         sl,
            "tp":         tp,
            "trail_dist": trail_dist,
            "qty":        qty,
            "peak":       price,
            "bars_open":  0,
            "entry_bar":  feats.index[i],
            "z_entry":    float(prev.get("funding_z", float("nan"))),
        }

    return {"trades": trades, "equity": equity}


# ── Metrics ───────────────────────────────────────────────────────────────────

def _exit_breakdown(t: pd.DataFrame) -> str:
    if t.empty:
        return "sl=0 tp=0 to=0"
    sl = (t["reason"] == "sl").sum()
    tp = (t["reason"] == "tp").sum()
    to = (t["reason"] == "timeout").sum()
    return f"sl={sl} tp={tp}({tp/len(t):.0%}) to={to}"


def print_metrics(trades: list, label: str = ""):
    if not trades:
        print(f"  {label or 'No trades.'}")
        return
    t   = pd.DataFrame(trades)
    wr  = (t["pnl"] > 0).mean()
    ev  = t["pnl"].mean()
    pnl = t["pnl"].sum()
    pf  = t[t["pnl"] > 0]["pnl"].sum() / (abs(t[t["pnl"] <= 0]["pnl"].sum()) or 1e-9)
    hdr = f"  [{label}]" if label else ""
    print(hdr)
    print(f"  {'Trades':<22} {len(t):>8}")
    print(f"  {'Win rate':<22} {wr:>8.1%}")
    print(f"  {'Expectancy/trade':<22} ${ev:>+8.2f}")
    print(f"  {'Total P&L':<22} ${pnl:>+8.2f}")
    print(f"  {'Profit factor':<22} {pf:>8.2f}")
    print(f"  {'Avg bars held':<22} {t['bars_held'].mean():>8.1f}")
    print(f"  {'Exits':<22} {_exit_breakdown(t)}")
    print(f"  {'Avg z at entry':<22} {t['z_at_entry'].mean():>8.3f}")


# ── Walk-forward ──────────────────────────────────────────────────────────────

def walk_forward(df: pd.DataFrame, funding: pd.DataFrame,
                 z_threshold: float, exit_mode: str,
                 symbol: str,
                 train_bars: int = 30 * 24,    # 30-day warmup (z-score needs ~60 prints = 20d)
                 test_bars:  int = 30 * 24,    # 30-day OOS windows
                 verbose: bool = False) -> dict:
    """
    Roll test windows forward. Returns {"windows": [...], "oos_trades": [...]}.
    Train window is warmup only — no fitting, z-score is purely causal.
    """
    results    = []
    oos_trades = []
    start = train_bars
    w     = 0

    while start + test_bars <= len(df):
        # Give the simulation the full df up to end of this window so the
        # rolling z-score has proper history; we only COLLECT trades from
        # the test slice.
        window_df  = df.iloc[: start + test_bars]
        test_start = df.index[start]
        test_end   = df.index[min(start + test_bars - 1, len(df) - 1)]

        res = simulate(window_df, funding, z_threshold, exit_mode, symbol)
        # Filter to only trades that ENTERED within the test window
        t_all  = pd.DataFrame(res["trades"])
        if not t_all.empty:
            t_oos = t_all[
                (t_all["entry_bar"] >= test_start) &
                (t_all["entry_bar"] <= test_end)
            ]
        else:
            t_oos = t_all

        ev  = t_oos["pnl"].mean()     if not t_oos.empty else float("nan")
        wr  = (t_oos["pnl"] > 0).mean() if not t_oos.empty else float("nan")
        n   = len(t_oos)
        d0  = test_start.strftime("%m-%d")
        d1  = test_end.strftime("%m-%d")
        exits = _exit_breakdown(t_oos) if not t_oos.empty else "—"
        results.append((w + 1, d0, d1, n, wr, ev, exits))
        if not t_oos.empty:
            oos_trades.extend(t_oos.to_dict("records"))

        start += test_bars
        w     += 1

    if verbose:
        print(f"\n  WF — {symbol}  z≤{z_threshold}  exit={exit_mode}")
        print(f"  {'W':<3} {'From':<7} {'To':<7} {'N':>4} {'WR':>6} {'EV':>9}  Exits")
        print(f"  {'-'*55}")
        for row in results:
            wn, d0, d1, n, wr, ev, exits = row
            print(f"  {wn:<3} {d0:<7} {d1:<7} {n:>4} "
                  f"{wr:.0%}  {f'${ev:+.2f}':>9}  {exits}")
        evs   = [r[5] for r in results if r[5] == r[5]]
        win_w = sum(e > 0 for e in evs)
        if evs:
            print(f"  Mean OOS EV ${np.mean(evs):+.2f}  "
                  f"Win windows {win_w}/{len(evs)}")

    return {"windows": results, "oos_trades": oos_trades}


# ── Grid search ───────────────────────────────────────────────────────────────

def run_grid(data: dict, funding_map: dict,
             min_oos_trades: int = 30) -> Optional[tuple]:
    """
    Run full search grid on search_data (pre-holdout slices).
    Returns (z_threshold, exit_mode) of winner, or None if nothing qualifies.
    """
    print(f"\n{'='*72}")
    print(f"  TP/EXIT GRID × WALK-FORWARD SEARCH")
    print(f"  Symbols: {list(data.keys())}  |  "
          f"Costs: {ROUND_TRIP*100:.2f}% RT  |  SL: {SL_ATR_MULT}×ATR  |  "
          f"Max hold: {MAX_HOLD_BARS}h")
    print(f"  Min OOS trades to qualify: {min_oos_trades}")
    print(f"{'='*72}")

    summary = []

    for z in Z_THRESHOLDS:
        for em in EXIT_MODES:
            all_oos  = []
            all_evs  = []

            for sym, df in data.items():
                funding = funding_map[sym]
                res = walk_forward(df, funding, z_threshold=z, exit_mode=em,
                                   symbol=sym, verbose=False)
                all_oos.extend(res["oos_trades"])
                all_evs += [r[5] for r in res["windows"] if r[5] == r[5]]

            t       = pd.DataFrame(all_oos)
            n       = len(t)
            ev      = t["pnl"].mean()           if not t.empty else float("nan")
            wr      = (t["pnl"] > 0).mean()     if not t.empty else float("nan")
            exits   = _exit_breakdown(t)         if not t.empty else "—"
            win_w   = sum(e > 0 for e in all_evs)
            total_w = len(all_evs)
            majority   = (win_w / total_w) > 0.5 if total_w > 0 else False
            ev_pos     = float(ev) > 0 if ev == ev else False
            qualifies  = n >= min_oos_trades and majority and ev_pos
            summary.append((z, em, n, ev, wr, win_w, total_w, exits, qualifies))

    # Print table
    print(f"\n  {'z':>5} {'exit':<14} {'N':>5} {'WR':>6} {'EV/tr':>9} "
          f"{'Wins':>7} {'Exits':<28} {'OK?':>5}")
    print(f"  {'-'*82}")
    for row in summary:
        z, em, n, ev, wr, win_w, total_w, exits, ok = row
        wr_s = f"{wr:.1%}" if wr == wr else "—"
        ev_s = f"${ev:+.2f}" if ev == ev else "—"
        ww_s = f"{win_w}/{total_w}"
        print(f"  {z:>5} {em:<14} {n:>5} {wr_s:>6} {ev_s:>9} "
              f"{ww_s:>7} {exits:<28} {'YES' if ok else 'no':>5}")

    candidates = [(row[3], (row[0], row[1])) for row in summary if row[8]]
    if not candidates:
        print(f"\n  NO CONFIG QUALIFIES.")
        print(f"  Verdict: funding extremes carry no spot-tradable edge at honest costs.")
        return None

    best_ev, best_cfg = max(candidates)
    print(f"\n  WINNER: z≤{best_cfg[0]}  exit={best_cfg[1]}  "
          f"(mean OOS EV ${best_ev:+.2f})")
    return best_cfg


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols",  nargs="+", default=["BTC", "ETH"])
    ap.add_argument("--dry-run",  action="store_true",
                    help="Load data and print stats, skip simulation")
    ap.add_argument("--holdout-months", type=int, default=6)
    args = ap.parse_args()

    print("=" * 62)
    print("  HYPOTHESIS 2: FUNDING RATE EXTREMES — SPOT LONG-ONLY")
    print(f"  Z-thresholds: {Z_THRESHOLDS}")
    print(f"  Exit modes  : {EXIT_MODES}")
    print(f"  Costs RT    : {ROUND_TRIP*100:.2f}%  |  SL: {SL_ATR_MULT}×ATR  |  "
          f"Max hold: {MAX_HOLD_BARS}h")
    print(f"  Holdout     : final {args.holdout_months} months (LOCKED)")
    print("=" * 62)

    # ── Load data ──────────────────────────────────────────────────────────
    dp = DataPipeline()
    all_data    = {}
    funding_map = {}

    for sym in args.symbols:
        if sym not in SYMBOL_MAP:
            print(f"  Unknown symbol {sym} — skipping")
            continue
        sym_cfg   = SYMBOL_MAP[sym]
        fund_path = sym_cfg["funding"]

        if not os.path.exists(fund_path):
            print(f"\n  MISSING: {fund_path}")
            print(f"  Run:  python fetch_funding.py  (locally — Binance is geo-restricted here)")
            sys.exit(1)

        print(f"\n  ── {sym} ──")
        funding = load_funding(fund_path)
        print(f"  Funding: {len(funding)} prints  "
              f"[{funding['timestamp'].iloc[0].date()} → "
              f"{funding['timestamp'].iloc[-1].date()}]")
        print(f"  mean {funding['funding_rate'].mean():+.6f}  "
              f"min {funding['funding_rate'].min():+.6f}  "
              f"max {funding['funding_rate'].max():+.6f}")

        bars = load_price_bars(sym_cfg)   # full history — hard-fails if CSV missing
        print(f"  Price bars: {len(bars):,} 1h bars  "
              f"[{bars.index[0].date()} → {bars.index[-1].date()}]")

        feats     = build_funding_features(bars, funding)
        n_extreme = {z: int(entry_signal(feats, z).sum()) for z in Z_THRESHOLDS}
        print(f"  Extreme events: " +
              "  ".join(f"z≤{z}: {n}" for z, n in n_extreme.items()))

        all_data[sym]    = feats
        funding_map[sym] = funding

    if not all_data:
        print("No data loaded.")
        return

    if args.dry_run:
        print("\n  --dry-run: skipping simulation.")
        return

    # ── Holdout split ──────────────────────────────────────────────────────
    holdout_bars = args.holdout_months * 30 * 24
    search_data  = {}
    holdout_data = {}

    for sym, df in all_data.items():
        if len(df) <= holdout_bars:
            print(f"  {sym}: not enough bars for holdout — skipping")
            continue
        search_data[sym]  = df.iloc[:-holdout_bars]
        holdout_data[sym] = df.iloc[-holdout_bars:]
        d0 = df.index[-holdout_bars].strftime("%Y-%m-%d")
        d1 = df.index[-1].strftime("%Y-%m-%d")
        print(f"\n  {sym}: search={len(search_data[sym])} bars  |  "
              f"holdout={len(holdout_data[sym])} bars [{d0} → {d1}] — LOCKED")

    if not search_data:
        print("Not enough data.")
        return

    # ── Grid search (walk-forward, search data only) ───────────────────────
    winner = run_grid(search_data, funding_map)

    if winner is None:
        _append_result("NO CONFIG QUALIFIES — funding extremes carry no "
                       "spot-tradable edge at honest costs after walk-forward.")
        return

    # ── One-shot holdout ───────────────────────────────────────────────────
    z_win, em_win = winner
    print(f"\n{'='*72}")
    print(f"  ONE-SHOT HOLDOUT  —  z≤{z_win}  exit={em_win}")
    print(f"  This data was never seen during the grid search. One shot only.")
    print(f"{'='*72}")

    holdout_trades = []
    for sym, df in holdout_data.items():
        print(f"\n  ── {sym} ──")
        res = simulate(df, funding_map[sym], z_win, em_win, symbol=sym)
        t   = res["trades"]
        holdout_trades.extend(t)
        print_metrics(t, label=sym)

    print(f"\n  HOLDOUT COMBINED")
    print_metrics(holdout_trades)

    n_h = len(holdout_trades)
    verdict = (
        f"Holdout: {n_h} trades — "
        + ("INSUFFICIENT SAMPLE (<10)" if n_h < 10 else
           f"WR={pd.DataFrame(holdout_trades)['pnl'].gt(0).mean():.1%}  "
           f"EV=${pd.DataFrame(holdout_trades)['pnl'].mean():+.2f}/trade")
    )
    print(f"\n  {verdict}")
    _append_result(
        f"Winner: z≤{z_win}  exit={em_win}\n{verdict}"
    )


def _append_result(text: str):
    path = os.path.join(os.path.dirname(__file__), "hypothesis2_preregistration.md")
    with open(path, "a") as f:
        from datetime import date
        f.write(f"\n### Run {date.today()}\n\n{text}\n")
    print(f"\n  [Results appended to hypothesis2_preregistration.md]")


if __name__ == "__main__":
    main()
