"""
basis_backtest.py — Walk-forward backtest for Hypothesis 3: OKX-Coinbase spot basis.

Pre-registration: hypothesis3_preregistration.md
Signal: basis z-score (cb-okx)/okx crosses below threshold (OKX at premium).
Execution: long Coinbase spot. 9 configs (3 thresholds × 3 ATR exits).

Usage:
    python basis_backtest.py --dry-run   # event counts only, no simulation
    python basis_backtest.py             # full walk-forward + holdout if qualified
"""

import argparse
import os
from datetime import datetime, timezone

import pandas as pd

from basis_features import load_and_align, build_basis_features, entry_signal

# ── Constants ────────────────────────────────────────────────────────────────

COST_PER_SIDE  = 0.0014   # 14 bps per side = 28 bps RT
SL_ATR_MULT    = 2.0
MAX_HOLD_BARS  = 72

Z_THRESHOLDS   = [-1.0, -1.5, -2.0]
EXIT_MODES     = ["atr_tp_1.5", "atr_tp_2.0", "atr_tp_2.5"]

HOLDOUT_START  = "2026-01-11"
HOLDOUT_END    = "2026-07-11"

TRAIN_BARS     = 180 * 24   # 180 days at 1h
TEST_BARS      =  30 * 24   # 30 days at 1h

SYMBOL_MAP = {
    "BTC": {"cb": "data/prices/btc_1h.csv",     "okx": "data/prices/btc_okx_1h.csv"},
    "ETH": {"cb": "data/prices/eth_1h.csv",     "okx": "data/prices/eth_okx_1h.csv"},
}

PREREGISTRATION = "hypothesis3_preregistration.md"

# ── Simulation ────────────────────────────────────────────────────────────────

def simulate(df: pd.DataFrame, z_threshold: float, exit_mode: str,
             symbol: str = "") -> dict:
    """Simulate all trades for one config on a pre-merged DataFrame."""
    sigs  = entry_signal(df, z_threshold=z_threshold)
    atr   = df["cb_atr"]
    close = df["cb_close"]

    trades, in_trade = [], False
    entry_price = sl = tp = entry_bar = None

    tp_mult = float(exit_mode.split("_")[-1])

    for i in range(1, len(df)):
        bar   = df.index[i]
        price = close.iloc[i]

        if in_trade:
            exit_reason = None
            exit_price  = price

            if price <= sl:
                exit_reason, exit_price = "sl", sl
            elif price >= tp:
                exit_reason, exit_price = "tp", tp
            elif i - entry_idx >= MAX_HOLD_BARS:
                exit_reason = "timeout"

            if exit_reason:
                gross = (exit_price - entry_price) / entry_price
                net   = gross - 2 * COST_PER_SIDE
                trades.append({
                    "entry_bar":   entry_bar,
                    "exit_bar":    bar,
                    "entry_price": entry_price,
                    "exit_price":  exit_price,
                    "exit_reason": exit_reason,
                    "pnl":         net * entry_price,
                    "pnl_pct":     net,
                    "symbol":      symbol,
                })
                in_trade = False

        if not in_trade and sigs.iloc[i - 1]:
            a = atr.iloc[i]
            if pd.isna(a) or a <= 0:
                continue
            entry_price = close.iloc[i]   # entry at open proxy = prev close
            sl          = entry_price - SL_ATR_MULT * a
            tp          = entry_price + tp_mult * a
            entry_bar   = bar
            entry_idx   = i
            in_trade    = True

    return {"trades": trades}


def _exit_breakdown(trades) -> str:
    if not trades:
        return "—"
    t  = pd.DataFrame(trades)
    sl = (t["exit_reason"] == "sl").sum()
    tp = (t["exit_reason"] == "tp").sum()
    to = (t["exit_reason"] == "timeout").sum()
    tp_pct = int(tp / len(t) * 100) if len(t) else 0
    return f"sl={sl} tp={tp}({tp_pct}%) to={to}"


def print_metrics(trades, label: str = "") -> None:
    if not trades:
        print(f"  {label}: no trades")
        return
    t  = pd.DataFrame(trades)
    n  = len(t)
    wr = (t["pnl"] > 0).mean()
    ev = t["pnl"].mean()
    print(f"  {label}: N={n}  WR={wr:.1%}  EV/tr=${ev:+.2f}  {_exit_breakdown(trades)}")


# ── Walk-forward ──────────────────────────────────────────────────────────────

def walk_forward(df: pd.DataFrame, z_threshold: float, exit_mode: str,
                 symbol: str = "") -> dict:
    results, oos_trades = [], []
    start = TRAIN_BARS
    w     = 0

    while start + TEST_BARS <= len(df):
        window_df  = df.iloc[:start + TEST_BARS]
        test_start = df.index[start]
        test_end   = df.index[min(start + TEST_BARS - 1, len(df) - 1)]

        res   = simulate(window_df, z_threshold, exit_mode, symbol)
        t_all = pd.DataFrame(res["trades"])
        if not t_all.empty:
            t_oos = t_all[(t_all["entry_bar"] >= test_start) &
                          (t_all["entry_bar"] <= test_end)]
        else:
            t_oos = t_all

        ev  = t_oos["pnl"].mean()        if not t_oos.empty else float("nan")
        wr  = (t_oos["pnl"] > 0).mean() if not t_oos.empty else float("nan")
        n   = len(t_oos)
        results.append((w + 1, test_start.strftime("%m-%d"),
                        test_end.strftime("%m-%d"), n, wr, ev))
        oos_trades.extend(t_oos.to_dict("records") if not t_oos.empty else [])

        start += TEST_BARS
        w     += 1

    return {"windows": results, "oos_trades": oos_trades}


# ── Grid search ───────────────────────────────────────────────────────────────

def run_grid(data: dict) -> tuple:
    """Run all 9 configs. Returns the winning (z, exit) or None."""
    print(f"\n{'='*76}")
    print(f"  BASIS GRID × WALK-FORWARD SEARCH")
    print(f"  Symbols: {list(data.keys())}  |  Costs: {COST_PER_SIDE*2*100:.2f}% RT  "
          f"|  SL: {SL_ATR_MULT}×ATR  |  Max hold: {MAX_HOLD_BARS}h")
    print(f"  Min OOS trades to qualify: 30")
    print(f"{'='*76}")
    print(f"\n  {'z':>5} {'exit':<14} {'N':>5} {'WR':>6} {'EV/tr':>8} "
          f"{'Wins':>8} {'Exits':<30} {'OK?'}")
    print(f"  {'-'*76}")

    best_ev, winner = float("-inf"), None

    for z in Z_THRESHOLDS:
        for em in EXIT_MODES:
            all_oos = []
            win_windows, total_windows = 0, 0
            for sym, df in data.items():
                res = walk_forward(df, z, em, symbol=sym)
                all_oos.extend(res["oos_trades"])
                for _, _, _, n_w, wr_w, ev_w in res["windows"]:
                    total_windows += 1
                    if n_w > 0 and not pd.isna(ev_w) and ev_w > 0:
                        win_windows += 1

            t     = pd.DataFrame(all_oos) if all_oos else pd.DataFrame()
            n     = len(t)
            wr    = (t["pnl"] > 0).mean()       if not t.empty else float("nan")
            ev    = t["pnl"].mean()              if not t.empty else float("nan")
            exits = _exit_breakdown(all_oos)
            maj   = win_windows > (total_windows / 2)
            ok    = (not t.empty and n >= 30 and maj and
                     not pd.isna(ev) and ev > 0)

            wins_str = f"{win_windows}/{total_windows}"
            ev_str   = f"${ev:+.2f}" if not pd.isna(ev) else "  N/A"
            wr_str   = f"{wr:.1%}"   if not pd.isna(wr) else "  N/A"
            print(f"  {z:>5} {em:<14} {n:>5}  {wr_str:>6}  {ev_str:>8}  "
                  f"{wins_str:>6} {exits:<30} {'YES' if ok else 'no'}")

            if ok and ev > best_ev:
                best_ev, winner = ev, (z, em)

    return winner


# ── Main ──────────────────────────────────────────────────────────────────────

def _append_result(result_text: str) -> None:
    if os.environ.get("CRYPTO_QUANT_NO_APPEND", "").strip() in ("1", "true", "yes"):
        print("  [NO_APPEND] skip pre-reg write (research_replay / MCP)")
        return
    with open(PREREGISTRATION) as f:
        content = f.read()
    marker = "## Results (append only"
    idx    = content.find(marker)
    if idx == -1:
        return
    end_of_line = content.index("\n", idx)
    with open(PREREGISTRATION, "w") as f:
        f.write(content[:end_of_line + 1])
        f.write(f"\n### Run {datetime.now(timezone.utc).strftime('%Y-%m-%d')}\n\n")
        f.write(result_text + "\n")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true",
                    help="Print event counts only, no simulation")
    args = ap.parse_args()

    print("=" * 64)
    print("  HYPOTHESIS 3: OKX–COINBASE SPOT BASIS")
    print(f"  Z-thresholds: {Z_THRESHOLDS}")
    print(f"  Exit modes  : {EXIT_MODES}")
    print(f"  Costs RT    : {COST_PER_SIDE*2*100:.2f}%  |  "
          f"SL: {SL_ATR_MULT}×ATR  |  Max hold: {MAX_HOLD_BARS}h")
    print(f"  Holdout     : {HOLDOUT_START} → {HOLDOUT_END} (LOCKED)")
    print("=" * 64)

    # Load and merge all data
    search_data, holdout_data = {}, {}
    for sym, cfg in SYMBOL_MAP.items():
        for path in [cfg["cb"], cfg["okx"]]:
            if not os.path.exists(path):
                raise RuntimeError(
                    f"\n  MISSING: {path}\n"
                    f"  Run: python fetch_prices_coinbase.py / fetch_prices_okx.py\n"
                )
        df = build_basis_features(load_and_align(cfg["cb"], cfg["okx"]))
        n  = len(df)
        print(f"\n  ── {sym} ──")
        print(f"  Aligned bars: {n:,}  "
              f"[{df.index[0].date()} → {df.index[-1].date()}]")
        print(f"  Basis  mean={df['basis'].mean():+.6f}  "
              f"std={df['basis'].std():.6f}")

        holdout_mask = (df.index >= HOLDOUT_START) & (df.index <= HOLDOUT_END)
        search_df    = df[~holdout_mask]
        holdout_df   = df[holdout_mask]
        print(f"  Search: {len(search_df):,} bars  |  "
              f"Holdout: {len(holdout_df):,} bars [LOCKED]")

        # Event counts per threshold
        if args.dry_run:
            from basis_features import entry_signal as _es
            for z in Z_THRESHOLDS:
                sigs = _es(search_df, z_threshold=z)
                print(f"    z≤{z}: {sigs.sum()} events in search window")

        search_data[sym]  = search_df
        holdout_data[sym] = holdout_df

    if args.dry_run:
        print("\n  Dry run complete — review event counts above.")
        print("  If counts look reasonable, run: python basis_backtest.py")
        return

    # Walk-forward grid
    winner = run_grid(search_data)

    if winner is None:
        msg = ("NO CONFIG QUALIFIES — OKX–Coinbase basis carries no "
               "spot-tradable edge at honest costs after walk-forward.")
        print(f"\n  {msg}")
        _append_result(msg)
        print(f"\n  [Results appended to {PREREGISTRATION}]")
        return

    z_win, em_win = winner
    print(f"\n  WINNER: z≤{z_win}  exit={em_win}")

    # Holdout
    print(f"\n{'='*76}")
    print(f"  ONE-SHOT HOLDOUT  —  z≤{z_win}  exit={em_win}")
    print(f"  This data was never seen during the grid search. One shot only.")
    print(f"{'='*76}")

    holdout_trades = []
    for sym, df in holdout_data.items():
        print(f"\n  ── {sym} ──")
        res = simulate(df, z_win, em_win, symbol=sym)
        holdout_trades.extend(res["trades"])
        print_metrics(res["trades"], label=sym)

    print(f"\n  HOLDOUT COMBINED")
    print_metrics(holdout_trades)

    t     = pd.DataFrame(holdout_trades) if holdout_trades else pd.DataFrame()
    n_h   = len(t)
    ev_h  = t["pnl"].mean() if not t.empty else float("nan")
    passes = not t.empty and n_h >= 5 and not pd.isna(ev_h) and ev_h > 0

    if passes:
        verdict = (f"EDGE CONFIRMED. Winner: z≤{z_win}, exit={em_win}. "
                   f"Holdout: N={n_h}, EV=${ev_h:+.2f}/trade. "
                   f"Paper trade 30 days before live capital.")
    else:
        verdict = (f"HOLDOUT FAILED. Winner z≤{z_win}, exit={em_win} "
                   f"did not hold in the 6-month holdout. "
                   f"N={n_h}, EV=${ev_h:+.2f}/trade. No live capital.")

    print(f"\n  VERDICT: {verdict}")
    _append_result(verdict)
    print(f"\n  [Results appended to {PREREGISTRATION}]")


if __name__ == "__main__":
    main()
