"""
regime_stable.py — Fix #5: stop HMM state labels from flipping meaning.

hmmlearn assigns state indices arbitrarily on every fit. Refit every 100 bars
and "state 0" can silently change from high-vol-bear to mean-reverting — which
corrupts your regime gate, the single biggest win-rate driver in your system.

This wrapper:
1. Refits EXCLUDING the current (still-forming) bar — no lookahead.
2. Relabels states DETERMINISTICALLY after every fit:
   - states sorted by mean absolute return (volatility proxy), descending
   - the highest-vol state splits into high_vol_bear / high_vol_bull by the
     sign of its mean return
   - remaining states named by mean-return sign: trending_up / trending_down /
     mean_reverting (lowest-vol state)
3. Exposes confidence (posterior prob of the decoded state) for your
   HMM-conviction layer.

Requires: hmmlearn (pip install hmmlearn)
"""

import warnings
from typing import List, Optional

import numpy as np
import pandas as pd

try:
    from hmmlearn.hmm import GaussianHMM
except ImportError as e:
    raise ImportError("pip install hmmlearn") from e


class StableRegimeHMM:
    def __init__(self, n_states: int = 3, refit_every: int = 100,
                 min_history: int = 500, random_state: int = 42):
        self.n_states      = n_states
        self.refit_every   = refit_every
        self.min_history   = min_history
        self.random_state  = random_state
        self.model: Optional[GaussianHMM] = None
        self.state_names: List[str] = []
        self._bars_since_fit = 0

    # ---------- features ----------
    @staticmethod
    def make_features(df: pd.DataFrame) -> np.ndarray:
        """Log return + rolling realized vol. Keep it simple and stable."""
        # Accept both 'Close' (yfinance) and 'close' column names
        col = "Close" if "Close" in df.columns else "close"
        close  = df[col].astype(float)
        logret = np.log(close).diff()
        vol    = logret.rolling(20).std()
        X = np.column_stack([logret.to_numpy(), vol.to_numpy()])
        return X

    # ---------- deterministic relabeling ----------
    def _name_states(self, X: np.ndarray, states: np.ndarray) -> List[str]:
        stats = []
        for s in range(self.n_states):
            mask = states == s
            if mask.sum() == 0:
                stats.append((s, 0.0, 0.0))
                continue
            rets = X[mask, 0]
            stats.append((s, float(np.mean(np.abs(rets))), float(np.mean(rets))))

        # sort by volatility descending → index 0 is the high-vol state
        by_vol = sorted(stats, key=lambda t: t[1], reverse=True)
        names  = [""] * self.n_states

        hv_state, _, hv_ret = by_vol[0]
        names[hv_state] = "high_vol_bear" if hv_ret < 0 else "high_vol_bull"

        rest = by_vol[1:]
        if rest:
            lowest = rest[-1]
            names[lowest[0]] = "mean_reverting"
            for s, _, mret in rest[:-1]:
                names[s] = "trending_up" if mret >= 0 else "trending_down"
        return names

    # ---------- fit / update ----------
    def _fit(self, df_history: pd.DataFrame) -> None:
        X     = self.make_features(df_history)
        valid = np.isfinite(X).all(axis=1)
        Xv    = X[valid]
        if len(Xv) < self.min_history:
            return
        m = GaussianHMM(n_components=self.n_states, covariance_type="diag",
                        n_iter=50, tol=1e-2, random_state=self.random_state)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            m.fit(Xv)
        states           = m.predict(Xv)
        self.state_names = self._name_states(Xv, states)
        self.model       = m
        self._bars_since_fit = 0

    def update(self, df_including_current_bar: pd.DataFrame) -> dict:
        """Call once per closed bar. Fits on df[:-1] (current bar excluded),
        then decodes the regime of the latest CLOSED bar.

        Returns {"regime": str, "confidence": float}.
        """
        history = df_including_current_bar.iloc[:-1]   # exclude forming bar
        if self.model is None or self._bars_since_fit >= self.refit_every:
            self._fit(history)
        self._bars_since_fit += 1

        if self.model is None:
            return {"regime": "unknown", "confidence": 0.0}

        X     = self.make_features(history)
        valid = np.isfinite(X).all(axis=1)
        Xv    = X[valid]
        if len(Xv) == 0:
            return {"regime": "unknown", "confidence": 0.0}

        post = self.model.predict_proba(Xv)[-1]
        s    = int(np.argmax(post))
        name = self.state_names[s] if s < len(self.state_names) else "unknown"
        return {"regime": name, "confidence": float(post[s])}


if __name__ == "__main__":
    print(__doc__)
