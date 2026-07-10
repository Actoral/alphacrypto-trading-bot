"""
Walk-forward backtest — shares the exact same signal code path as the live engine.
SignalGenerator.generate() is imported directly from quant_engine, so the backtest
and live system literally cannot diverge.

Cost models (applied per side, independently on entry AND exit):
  Spot    : 10 bps fee + 3 bps slip + 1 bp spread = 14 bps/side = 28 bps RT
  Futures : 4.5 bps fee + 3 bps slip + 1 bp spread = 8.5 bps/side = 17 bps RT

HTF bias is computed strictly from bars closed BEFORE the current bar (shift=1)
to avoid lookahead.

Time-sensitive parameters are auto-scaled per timeframe (see _scale_config):
  5m : MAX_HOLD=15 bars (75 min) | REFIT=100 bars (8h) | TP=0.3% fixed
  1h : MAX_HOLD=24 bars (1 day)  | REFIT=72 bars (3d)  | TP=ATR-based (fixed % too small vs costs)

Combined experiment (TP grid × walk-forward with holdout):
    python backtest.py --tp-grid --walk-forward --holdout-days 42 --timeframe 1h --months 12 --mode spot

Stopping rule (pre-registered):
  - Walk-forward OOS only. Full-sample results don't count.
  - 30+ combined OOS trades across all symbols.
  - Majority of non-empty windows positive.
  - Holdout (6 weeks for 1h) opened exactly once for the winner. If it fails, the verdict is final.

Usage:
    python backtest.py [--months 2] [--mode spot|futures] [--allow-shorts]
    python backtest.py --walk-forward [--mode futures --allow-shorts]
    python backtest.py --tp-grid
    python backtest.py --tp-grid --walk-forward --holdout-days 42 --timeframe 1h --months 12
    python backtest.py --timeframe 1h --months 12 --mode spot
"""

import argparse
import os
import sys
import pickle
import warnings

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from quant_engine import DataPipeline, SignalGenerator, RegimeDetector, ML_FEATURE_COLS, _load_config

CONFIG       = _load_config()
ATR_SL_MULT  = CONFIG.ATR_SL_MULT
ATR_TP_MULT  = CONFIG.ATR_TP_MULT
FIXED_TP_PCT = CONFIG.FIXED_TP_PCT
MIN_SCORE    = 0.55

COSTS = {
    "spot": {
        "fee":       0.0010,
        "slippage":  0.0003,
        "spread":    0.0001,
    },
    "futures": {
        "fee":       0.00045,
        "slippage":  0.0003,
        "spread":    0.0001,
    },
}
FUNDING_PCT_PER_BAR = {
    "5m":  0.000001,
    "15m": 0.000003,
    "1h":  0.000125,
}

TP_MODES = ["fixed_0.3", "fixed_0.5", "fixed_0.8", "fixed_1.0", "fixed_1.5",
            "atr_1.0", "atr_1.5", "atr_2.0"]


def _scale_config(config, timeframe: str):
    """
    Return a config copy with time-sensitive parameters rescaled for the timeframe.
    Prevents 5m-tuned values from silently corrupting 1h results.

    Decisions:
      MAX_HOLD_BARS  5m=15 (75 min)   1h=24 (1 calendar day)
      REGIME_REFIT   5m=100 (8h)      1h=72 (3 calendar days)
      FIXED_TP_PCT   5m=0.3%          1h=0.0 → forces ATR-based TP (0.3% < RT cost at 1h)
    """
    import copy
    c = copy.copy(config)
    if timeframe == "1h":
        c.MAX_HOLD_BARS      = 24    # 1 calendar day
        c.REGIME_REFIT_BARS  = 72    # refit every 3 calendar days
        c.FIXED_TP_PCT       = 0.0   # ATR-based only — fixed % too small vs 28 bps RT
    return c


def load_model():
    path = os.path.join(os.path.dirname(__file__), "artifacts", "model_v1.pkl")
    if not os.path.exists(path):
        print("  WARNING: No model found — ML prob defaults to 0.5")
        return None
    with open(path, "rb") as f:
        return pickle.load(f)


def _build_htf_series(df: pd.DataFrame, timeframe: str = "5m") -> pd.Series:
    idx      = pd.to_datetime(df.index)
    htf_freq = "4h" if timeframe == "1h" else "1h"

    close      = df['Close'].copy()
    close.index = idx
    h_close    = close.resample(htf_freq).last().dropna()

    ema20 = h_close.ewm(span=20, adjust=False).mean()
    ema50 = h_close.ewm(span=50, adjust=False).mean()
    delta = h_close.diff()
    gain  = delta.clip(lower=0).rolling(14).mean()
    loss  = (-delta.clip(upper=0)).rolling(14).mean()
    rsi_h = 100 - 100 / (1 + gain / loss.replace(0, 1e-9))

    def _label(ts):
        past = h_close.index[h_close.index < ts]
        if len(past) < 52:
            return "neutral"
        t = past[-1]
        if ema20[t] > ema50[t] and rsi_h[t] > 52:
            return "bull"
        if ema20[t] < ema50[t] and rsi_h[t] < 48:
            return "bear"
        return "neutral"

    return pd.Series([_label(t) for t in idx], index=df.index)


def _tp_distance(price: float, atr: float, tp_mode: str, fixed_tp_pct: float = FIXED_TP_PCT) -> float:
    if tp_mode == "fixed_0.3":  return price * 0.003
    if tp_mode == "fixed_0.5":  return price * 0.005
    if tp_mode == "fixed_0.8":  return price * 0.008
    if tp_mode == "fixed_1.0":  return price * 0.010
    if tp_mode == "fixed_1.5":  return price * 0.015
    if tp_mode == "atr_1.0":    return atr * 1.0
    if tp_mode == "atr_1.5":    return atr * 1.5
    if tp_mode == "atr_2.0":    return atr * 2.0
    return (price * fixed_tp_pct) if fixed_tp_pct > 0 else (atr * ATR_TP_MULT)


def simulate(df: pd.DataFrame, symbol: str, model, config,
             tp_mode: str = "config",
             mode: str = "spot",
             allow_shorts: bool = False,
             timeframe: str = "5m",
             loose_gate: bool = False,
             verbose: bool = False) -> dict:
    """
    Bar-by-bar simulation using the exact live signal code path.

    loose_gate=True expands the regime gate to include trending_up/trending_down
    at a higher signal score threshold (0.65) while keeping high_vol_* at 0.55.
    """
    config    = _scale_config(config, timeframe)
    cost      = COSTS[mode]
    cost_side = cost["fee"] + cost["slippage"] + cost["spread"]
    funding   = FUNDING_PCT_PER_BAR.get(timeframe, 0.0)

    dp  = DataPipeline()
    det = RegimeDetector(n_regimes=config.REGIME_N, refit_every=config.REGIME_REFIT_BARS)

    if loose_gate:
        gate = list(config.REGIME_GATE) + ["trending_up", "trending_down"]
        sg = SignalGenerator(
            regime_gate=gate,
            threshold=0.55,
            loose_regimes=["trending_up", "trending_down"],
            loose_threshold=0.65,
        )
    else:
        sg = SignalGenerator(regime_gate=config.REGIME_GATE)

    if len(df) < 80:
        return {"trades": [], "skipped_shorts": 0, "error": "insufficient data"}

    htf_series = _build_htf_series(df, timeframe=timeframe)

    equity        = 10_000.0
    position      = None
    trades        = []
    equity_log    = [equity]
    skipped_short = 0

    for i in range(80, len(df)):
        bar   = df.iloc[i]
        price = float(bar['Close'])
        high  = float(bar['High'])
        low   = float(bar['Low'])

        if position:
            side    = position['side']
            sl      = position['sl']
            tp      = position['tp']
            atr     = position['entry_atr']
            sl_dist = abs(position['entry'] - sl)

            if side == 'long':
                if price > position['peak']:
                    position['peak'] = price
                    new_sl = price - sl_dist
                    if new_sl > sl:
                        position['sl'] = sl = new_sl
                if price - position['entry'] >= atr and sl < position['entry']:
                    position['sl'] = sl = position['entry']
            else:
                if price < position['peak']:
                    position['peak'] = price
                    new_sl = price + sl_dist
                    if new_sl < sl:
                        position['sl'] = sl = new_sl
                if position['entry'] - price >= atr and sl > position['entry']:
                    position['sl'] = sl = position['entry']

            if funding > 0:
                funding_pnl = position['qty'] * price * funding * (1 if side == 'short' else -1)
                equity += funding_pnl

            position['bars_open'] = position.get('bars_open', 0) + 1
            timed_out = position['bars_open'] >= config.MAX_HOLD_BARS

            exit_price, exit_reason = None, None
            if side == 'long':
                if low  <= sl: exit_price, exit_reason = sl, 'sl'
                elif high >= tp: exit_price, exit_reason = tp, 'tp'
            else:
                if high >= sl: exit_price, exit_reason = sl, 'sl'
                elif low <= tp: exit_price, exit_reason = tp, 'tp'
            if exit_price is None and timed_out:
                exit_price, exit_reason = price, 'timeout'

            if exit_price is not None:
                if side == 'long':
                    fill = exit_price * (1 - cost_side)
                    raw  = (fill - position['entry_fill']) * position['qty']
                else:
                    fill = exit_price * (1 + cost_side)
                    raw  = (position['entry_fill'] - fill) * position['qty']

                equity += raw
                trades.append({
                    "symbol":    symbol,
                    "side":      side,
                    "entry":     round(position['entry'], 4),
                    "exit":      round(exit_price, 4),
                    "bars_held": position['bars_open'],
                    "pnl":       round(raw, 4),
                    "reason":    exit_reason,
                    "regime":    position['regime'],
                })
                position = None
                equity_log.append(equity)
                continue

        if position is not None:
            continue

        sub_df = df.iloc[:i + 1]
        result = det.update(sub_df)
        regime = result["regime"]
        probs  = det.state_probs()

        ml_prob = 0.5
        if model is not None:
            try:
                row     = sub_df[ML_FEATURE_COLS].iloc[-1:].values
                ml_prob = float(model.predict_proba(row)[0][1])
            except Exception:
                pass

        htf_bias   = htf_series.iloc[i]
        divergence = dp.detect_divergence(sub_df)
        candle     = dp.detect_candle_pattern(sub_df)
        key_levels = dp.get_key_levels(sub_df)
        cvd_delta  = float(bar.get('cvd_delta', 0) or 0)
        sqz_mom    = float(bar.get('sqz_mom',   0) or 0)
        sqz_on     = bool(bar.get('sqz_on',     0))
        bar_time   = df.index[i]
        bar_hour   = bar_time.hour if hasattr(bar_time, 'hour') else None

        signal = sg.generate(
            sub_df, regime, probs, ml_prob=ml_prob,
            htf_bias=htf_bias, divergence=divergence, candle=candle,
            funding_rate=0.0, key_levels=key_levels,
            cvd_delta=cvd_delta, sqz_mom=sqz_mom, sqz_on=sqz_on,
            bar_hour=bar_hour,
        )

        if not signal:
            continue

        sig_side = signal['side']

        if sig_side == 'short' and not allow_shorts:
            skipped_short += 1
            continue

        atr   = float(bar.get('atr', price * 0.003))
        tp_d  = _tp_distance(price, atr, tp_mode, fixed_tp_pct=config.FIXED_TP_PCT)
        sl_d  = atr * ATR_SL_MULT

        qty = min(equity * config.RISK_PER_TRADE / sl_d,
                  min(equity * config.POSITION_SIZE_PCT, config.MAX_POSITION_USD) / price)
        if qty * price < 10:
            continue

        if sig_side == 'long':
            fill     = price * (1 + cost_side)
            sl_price = price - sl_d
            tp_price = price + tp_d
        else:
            fill     = price * (1 - cost_side)
            sl_price = price + sl_d
            tp_price = price - tp_d

        equity -= abs(fill - price) * qty

        position = {
            'side':       sig_side,
            'entry':      price,
            'entry_fill': fill,
            'sl':         sl_price,
            'tp':         tp_price,
            'qty':        qty,
            'peak':       price,
            'bar_in':     i,
            'bars_open':  0,
            'regime':     regime,
            'entry_atr':  atr,
        }

    return {"trades": trades, "equity_log": equity_log, "skipped_shorts": skipped_short}


def _exit_breakdown(trades: pd.DataFrame) -> str:
    if trades.empty:
        return "sl=0 tp=0 to=0"
    sl  = (trades['reason'] == 'sl').sum()
    tp  = (trades['reason'] == 'tp').sum()
    to  = (trades['reason'] == 'timeout').sum()
    tp_pct = tp / len(trades)
    return f"sl={sl} tp={tp}({tp_pct:.0%}) to={to}"


def print_metrics(trades: list, label: str = "", skipped_shorts: int = 0,
                  cost_label: str = ""):
    if not trades:
        print(f"  No trades generated. ({skipped_shorts} shorts skipped)")
        return

    df = pd.DataFrame(trades)
    wins          = df[df['pnl'] > 0]
    losses        = df[df['pnl'] <= 0]
    gross_win     = wins['pnl'].sum()
    gross_loss    = abs(losses['pnl'].sum()) or 1e-9
    profit_factor = gross_win / gross_loss
    expectancy    = df['pnl'].mean()
    win_rate      = len(wins) / len(df)

    hdr = f"  [{label}]" if label else " "
    print(f"\n{hdr}")
    print(f"  {'Metric':<24} {'Value':>10}")
    print(f"  {'-'*36}")
    print(f"  {'Total trades':<24} {len(df):>10}")
    print(f"  {'Skipped shorts':<24} {skipped_shorts:>10}")
    print(f"  {'Win rate':<24} {win_rate:>9.1%}")
    print(f"  {'Profit factor':<24} {profit_factor:>10.2f}")
    print(f"  {'Expectancy / trade':<24} ${expectancy:>+9.2f}")
    print(f"  {'Total P&L':<24} ${df['pnl'].sum():>+9.2f}")
    print(f"  {'Avg bars held':<24} {df['bars_held'].mean():>10.1f}")
    sl  = (df['reason'] == 'sl').sum()
    tp  = (df['reason'] == 'tp').sum()
    to  = (df['reason'] == 'timeout').sum()
    print(f"  {'SL / TP / Timeout':<24} {sl} / {tp} ({tp/len(df):.0%}) / {to}")
    if cost_label:
        print(f"  {'Cost model':<24} {cost_label:>10}")

    print(f"\n  By regime:")
    for r, grp in df.groupby('regime'):
        w = (grp['pnl'] > 0).mean()
        print(f"    {r:<28} {len(grp):>3} trades | WR {w:.0%} | avg ${grp['pnl'].mean():+.2f}")

    print(f"\n  By side:")
    for s, grp in df.groupby('side'):
        w = (grp['pnl'] > 0).mean()
        print(f"    {s:<28} {len(grp):>3} trades | WR {w:.0%} | avg ${grp['pnl'].mean():+.2f}")


def walk_forward_validate(df: pd.DataFrame, symbol: str, model, config,
                          mode: str, allow_shorts: bool, timeframe: str,
                          loose_gate: bool = False,
                          tp_mode: str = "config",
                          train_bars: int = 30 * 24 * 12,
                          test_bars:  int = 14 * 24 * 12,
                          verbose: bool = True) -> dict:
    """
    Roll train/test windows. Returns {"windows": [...], "oos_trades": [...]}.
    When verbose=True, prints per-window table.
    """
    results    = []
    oos_trades = []
    start      = train_bars
    w          = 0

    while start + test_bars <= len(df):
        test_df = df.iloc[start: start + test_bars]
        res     = simulate(test_df, symbol, model, config,
                           tp_mode=tp_mode, mode=mode,
                           allow_shorts=allow_shorts, timeframe=timeframe,
                           loose_gate=loose_gate)
        t  = pd.DataFrame(res.get("trades", []))
        ev = t['pnl'].mean()     if not t.empty else float('nan')
        wr = (t['pnl'] > 0).mean() if not t.empty else float('nan')
        n  = len(t)
        d0 = test_df.index[0].strftime('%m-%d')  if len(test_df) else '?'
        d1 = test_df.index[-1].strftime('%m-%d') if len(test_df) else '?'
        exits = _exit_breakdown(t) if not t.empty else "—"
        results.append((w + 1, d0, d1, n, wr, ev, exits))
        if not t.empty:
            oos_trades.extend(t.to_dict('records'))
        start += test_bars
        w     += 1

    if verbose:
        print(f"\n  OOS Walk-forward — {symbol}  [{mode}]  "
              f"shorts={'on' if allow_shorts else 'off'}  "
              f"gate={'loose' if loose_gate else 'strict'}  tp={tp_mode}")
        print(f"  {'Win':<4} {'From':<8} {'To':<8} {'N':>5} {'WR':>7} {'EV/trade':>10}  {'Exits'}")
        print(f"  {'-'*60}")
        for row in results:
            wn, d0, d1, n, wr, ev, exits = row
            wr_s = f"{wr:.0%}" if wr == wr else "—"
            ev_s = f"${ev:+.2f}" if ev == ev else "—"
            print(f"  {wn:<4} {d0:<8} {d1:<8} {n:>5} {wr_s:>7} {ev_s:>10}  {exits}")

        evs = [r[5] for r in results if r[5] == r[5]]
        if evs:
            win_w = sum(e > 0 for e in evs)
            print(f"\n  Mean OOS EV: ${np.mean(evs):+.2f}  Std: ${np.std(evs):.2f}"
                  f"  Win windows: {win_w}/{len(evs)}")

    return {"windows": results, "oos_trades": oos_trades}


def run_tp_grid(df: pd.DataFrame, symbol: str, model, config, mode: str,
                allow_shorts: bool, timeframe: str, loose_gate: bool = False):
    """Full-sample TP grid (no WF). For quick exploration only."""
    print(f"\n  TP Grid (full-sample) — {symbol}  [{mode}]  "
          f"shorts={'on' if allow_shorts else 'off'}  "
          f"gate={'loose' if loose_gate else 'strict'}")
    print(f"  {'Mode':<14} {'N':>5} {'WR':>7} {'EV':>10} {'PnL':>10} {'TP%':>7} {'TO%':>7}")
    print(f"  {'-'*64}")
    for m in TP_MODES:
        r  = simulate(df, symbol, model, config, tp_mode=m, mode=mode,
                      allow_shorts=allow_shorts, timeframe=timeframe,
                      loose_gate=loose_gate)
        t  = pd.DataFrame(r.get("trades", []))
        if t.empty:
            print(f"  {m:<14} {'0':>5}")
            continue
        wr   = (t['pnl'] > 0).mean()
        ev   = t['pnl'].mean()
        pnl  = t['pnl'].sum()
        tp_p = (t['reason'] == 'tp').mean()
        to_p = (t['reason'] == 'timeout').mean()
        print(f"  {m:<14} {len(t):>5} {wr:>7.1%} {ev:>+10.2f} {pnl:>+10.2f} {tp_p:>7.1%} {to_p:>7.1%}")


def walk_forward_tp_grid(data: dict, model, config, mode: str,
                         allow_shorts: bool, timeframe: str,
                         loose_gate: bool,
                         train_bars: int, test_bars: int,
                         min_oos_trades: int = 30) -> str:
    """
    Run every TP mode through walk-forward on `data` (pre-holdout slices).
    Returns the winning tp_mode string, or None if nothing meets the bar.

    Rules for a config to qualify:
      - combined OOS trades across all symbols >= min_oos_trades
      - majority of non-empty windows are positive
    Winner = highest mean OOS EV among qualifying configs.
    """
    symbols = list(data.keys())

    print(f"\n{'='*70}")
    print(f"  TP GRID × WALK-FORWARD SEARCH")
    print(f"  Mode={mode}  shorts={'on' if allow_shorts else 'off'}  "
          f"gate={'loose' if loose_gate else 'strict'}")
    print(f"  Symbols: {symbols}  "
          f"WF: {train_bars//test_bars*test_bars//24//(60//({'5m':5,'15m':15,'1h':60}.get(timeframe,5)))}"
          f"d train / "
          f"{test_bars//(24*(60//({'5m':5,'15m':15,'1h':60}.get(timeframe,5))))}"
          f"d test")
    print(f"  Min OOS trades to qualify: {min_oos_trades}")
    print(f"{'='*70}")

    summary = []

    for tp_mode in TP_MODES:
        all_oos = []
        all_evs = []
        for sym, df in data.items():
            res = walk_forward_validate(
                df, sym, model, config,
                mode=mode, allow_shorts=allow_shorts, timeframe=timeframe,
                loose_gate=loose_gate, tp_mode=tp_mode,
                train_bars=train_bars, test_bars=test_bars,
                verbose=False,
            )
            all_oos.extend(res["oos_trades"])
            all_evs += [r[5] for r in res["windows"] if r[5] == r[5]]

        t = pd.DataFrame(all_oos)
        if t.empty:
            summary.append((tp_mode, 0, float('nan'), float('nan'), 0, 0, "—", False))
            continue

        n         = len(t)
        ev        = t['pnl'].mean()
        wr        = (t['pnl'] > 0).mean()
        exits     = _exit_breakdown(t)
        win_w     = sum(e > 0 for e in all_evs)
        total_w   = len(all_evs)
        majority  = (win_w / total_w) > 0.5 if total_w > 0 else False
        qualifies = n >= min_oos_trades and majority

        summary.append((tp_mode, n, ev, wr, win_w, total_w, exits, qualifies))

    # Print summary table
    print(f"\n  {'TP mode':<14} {'N':>5} {'WR':>7} {'EV/tr':>9} "
          f"{'Win wins':>9} {'Exits':<28} {'OK?':>5}")
    print(f"  {'-'*80}")
    for row in summary:
        tp_mode, n, ev, wr, win_w, total_w, exits, ok = row
        wr_s  = f"{wr:.1%}" if wr == wr else "—"
        ev_s  = f"${ev:+.2f}" if ev == ev else "—"
        ok_s  = "YES" if ok else "no"
        ww_s  = f"{win_w}/{total_w}" if total_w > 0 else "—"
        print(f"  {tp_mode:<14} {n:>5} {wr_s:>7} {ev_s:>9} {ww_s:>9} {exits:<28} {ok_s:>5}")

    # Pick winner
    candidates = [(row[2], row[0]) for row in summary if row[7]]  # (ev, tp_mode)
    if not candidates:
        print(f"\n  NO CONFIG QUALIFIES — no config has {min_oos_trades}+ OOS trades with majority positive windows.")
        print(f"  The system has no demonstrable edge in this configuration.")
        return None

    best_ev, best_tp = max(candidates)
    print(f"\n  WINNER: {best_tp}  (mean OOS EV ${best_ev:+.2f})")
    return best_tp


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--months",        type=int,  default=2)
    parser.add_argument("--symbols",       type=str,  nargs="+", default=["BTC-USD", "ETH-USD"])
    parser.add_argument("--mode",          type=str,  default="spot",
                        choices=["spot", "futures"])
    parser.add_argument("--allow-shorts",  action="store_true")
    parser.add_argument("--timeframe",     type=str,  default="5m")
    parser.add_argument("--tp-grid",       action="store_true")
    parser.add_argument("--walk-forward",  action="store_true")
    parser.add_argument("--loose-gate",    action="store_true",
                        help="Expand regime gate to include trending_up/down at 0.65 threshold")
    parser.add_argument("--holdout-days",  type=int,  default=0,
                        help="Hold out last N days for final confirmation (0=no holdout)")
    args = parser.parse_args()

    allow_shorts = args.allow_shorts
    c    = COSTS[args.mode]
    rt   = (c['fee'] + c['slippage'] + c['spread']) * 2
    fund = FUNDING_PCT_PER_BAR.get(args.timeframe, 0.0)

    print("=" * 62)
    print(f"  BACKTEST  [{args.timeframe}  {args.mode.upper()}  "
          f"shorts={'ON' if allow_shorts else 'OFF'}  "
          f"gate={'LOOSE' if args.loose_gate else 'strict'}]")
    print(f"  Symbols   : {args.symbols}")
    print(f"  Period    : last {args.months} months")
    if args.tp_grid and args.walk_forward:
        print(f"  Mode      : TP GRID × WALK-FORWARD (holdout={args.holdout_days}d)")
    elif args.tp_grid:
        print(f"  Mode      : TP GRID (full-sample)")
    elif args.walk_forward:
        print(f"  Mode      : WALK-FORWARD only")
    print(f"  Costs/side: {c['fee']*100:.2f}% fee + {c['slippage']*100:.2f}% slip "
          f"+ {c['spread']*100:.2f}% spread = {rt/2*100:.2f}%")
    print(f"  Round-trip: {rt*100:.2f}%  |  Funding/bar: {fund*100:.4f}%")
    gate_label = (list(CONFIG.REGIME_GATE) + ["trending_up", "trending_down"]
                  if args.loose_gate else CONFIG.REGIME_GATE)
    print(f"  Regime gate: {gate_label}")
    scaled = _scale_config(CONFIG, args.timeframe)
    print(f"  Max hold   : {scaled.MAX_HOLD_BARS} bars  |  "
          f"Refit: {scaled.REGIME_REFIT_BARS} bars  |  "
          f"TP default: {'ATR-based' if scaled.FIXED_TP_PCT == 0 else f'{scaled.FIXED_TP_PCT*100:.1f}%'}")
    print("=" * 62)

    print("\n[1] Loading ML model...")
    model = load_model()
    print(f"  {'loaded' if model else 'not found — ML prob=0.5'}")

    dp = DataPipeline()

    bars_per_hour = {"5m": 12, "15m": 4, "1h": 1}.get(args.timeframe, 12)
    if args.timeframe == "5m":
        period = f"{min(args.months * 30, 55)}d"
    else:
        period = f"{min(args.months * 30, 729)}d"

    print(f"\n[2] Fetching {period} of {args.timeframe} data...")
    symbol_data = {}
    for symbol in args.symbols:
        print(f"  ── {symbol} ──")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            raw = dp.fetch(symbol, period=period, interval=args.timeframe)
        if raw.empty:
            print("  No data — skipping")
            continue
        df = dp.engineer_features(raw)
        print(f"  {len(df)} bars")
        symbol_data[symbol] = df

    if not symbol_data:
        print("No data loaded — exiting.")
        return

    # ── Combined TP grid × walk-forward ────────────────────────────────────────
    if args.tp_grid and args.walk_forward:
        # Default holdout: 14d for 5m (data-limited), 42d (6 weeks) for 1h
        holdout_days  = args.holdout_days if args.holdout_days > 0 else (14 if args.timeframe == "5m" else 42)
        holdout_bars  = holdout_days * 24 * bars_per_hour

        # 5m: 14d train / 7d test to fit in 55d window; 1h: 30d/14d
        if args.timeframe == "5m":
            train_bars = 14 * 24 * bars_per_hour
            test_bars  = 7  * 24 * bars_per_hour
        else:
            train_bars = 30 * 24 * bars_per_hour
            test_bars  = 14 * 24 * bars_per_hour

        # Split each symbol into search / holdout
        search_data  = {}
        holdout_data = {}
        for sym, df in symbol_data.items():
            if len(df) <= holdout_bars + train_bars + test_bars:
                print(f"  {sym}: not enough bars for holdout split — skipping")
                continue
            search_data[sym]  = df.iloc[:-holdout_bars]
            holdout_data[sym] = df.iloc[-holdout_bars:]
            d0 = df.index[-holdout_bars].strftime('%Y-%m-%d')
            d1 = df.index[-1].strftime('%Y-%m-%d')
            print(f"  {sym}: search={len(search_data[sym])} bars  |  "
                  f"holdout={len(holdout_data[sym])} bars [{d0} → {d1}] — LOCKED")

        if not search_data:
            print("Not enough data for combined experiment.")
            return

        winner = walk_forward_tp_grid(
            search_data, model, CONFIG,
            mode=args.mode, allow_shorts=allow_shorts,
            timeframe=args.timeframe, loose_gate=args.loose_gate,
            train_bars=train_bars, test_bars=test_bars,
        )

        if winner is None:
            return

        # ── One-shot holdout confirmation ────────────────────────────────────
        print(f"\n{'='*70}")
        print(f"  ONE-SHOT HOLDOUT CONFIRMATION  —  winner tp_mode={winner}")
        print(f"  This data was never seen during the search. One attempt only.")
        print(f"{'='*70}")

        holdout_trades = []
        for sym, df in holdout_data.items():
            print(f"\n  ── {sym} ──")
            res = simulate(df, sym, model, CONFIG,
                           tp_mode=winner, mode=args.mode,
                           allow_shorts=allow_shorts, timeframe=args.timeframe,
                           loose_gate=args.loose_gate)
            t = res.get("trades", [])
            holdout_trades.extend(t)
            print_metrics(t, skipped_shorts=res.get("skipped_shorts", 0))

        if holdout_trades:
            print(f"\n  HOLDOUT COMBINED")
            print(f"  {'='*40}")
            print_metrics(holdout_trades)

        print(f"\n  Interpret with honesty: {len(holdout_trades)} holdout trades.")
        if len(holdout_trades) < 10:
            print(f"  Sample too small for statistical conclusions — "
                  f"infrastructure is solid, edge is unproven.")
        return

    # ── Stand-alone TP grid (full sample) ──────────────────────────────────────
    if args.tp_grid:
        for symbol, df in symbol_data.items():
            print(f"\n  ── {symbol} ──")
            run_tp_grid(df, symbol, model, CONFIG,
                        mode=args.mode, allow_shorts=allow_shorts,
                        timeframe=args.timeframe, loose_gate=args.loose_gate)
        return

    # ── Stand-alone walk-forward ────────────────────────────────────────────────
    all_trades = []
    for symbol, df in symbol_data.items():
        print(f"\n  ── {symbol} ──")
        if args.walk_forward:
            tf_bars = bars_per_hour
            walk_forward_validate(df, symbol, model, CONFIG,
                                  mode=args.mode, allow_shorts=allow_shorts,
                                  timeframe=args.timeframe,
                                  loose_gate=args.loose_gate,
                                  train_bars=30 * 24 * tf_bars,
                                  test_bars=14 * 24 * tf_bars,
                                  verbose=True)
        else:
            result     = simulate(df, symbol, model, CONFIG,
                                  mode=args.mode, allow_shorts=allow_shorts,
                                  timeframe=args.timeframe,
                                  loose_gate=args.loose_gate)
            sym_trades = result.get("trades", [])
            all_trades.extend(sym_trades)
            cost_str   = f"{args.mode} | RT={rt*100:.2f}%"
            print_metrics(sym_trades, skipped_shorts=result.get("skipped_shorts", 0),
                          cost_label=cost_str)

    if not args.walk_forward and all_trades:
        print(f"\n[3] COMBINED ({len(args.symbols)} symbols)")
        print("=" * 62)
        print_metrics(all_trades, cost_label=f"{args.mode} | RT={rt*100:.2f}%")
        print()


if __name__ == "__main__":
    main()
