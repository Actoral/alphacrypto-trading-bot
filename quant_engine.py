import asyncio
import json
import os
import pickle
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
import yfinance as yf
import ta
import yaml
from sklearn.preprocessing import StandardScaler
from hmmlearn.hmm import GaussianHMM

import warnings
warnings.filterwarnings("ignore", category=UserWarning)
import ccxt.async_support as ccxt
from prometheus_client import Counter, Histogram, Gauge, start_http_server

# ==================== CONFIG ====================
@dataclass
class Config:
    SYMBOLS: List[str] = field(default_factory=lambda: ["BTC-USD", "ETH-USD"])
    TIMEFRAME: str = "5m"
    HTF_TIMEFRAME: str = "1h"
    LOOKBACK: int = 300
    REGIME_N: int = 3
    REGIME_REFIT_BARS: int = 100
    RISK_PER_TRADE: float = 0.01
    MAX_LEVERAGE: float = 3.0
    POSITION_SIZE_PCT: float = 0.1
    MAX_DAILY_LOSS: float = 0.05
    ATR_SL_MULT: float = 1.5
    ATR_TP_MULT: float = 3.0
    TRAILING_STOP: bool = True
    BREAKEVEN_R: float = 1.0
    TRADE_COOLDOWN_BARS: int = 3
    CORR_GUARD: bool = True
    SESSION_FILTER: bool = True
    MODE: str = "paper"
    PAPER_BALANCE: float = 10000.0
    MAX_POSITION_USD: float = 50.0
    ENABLE_TRADING: bool = False  # default off — research parked
    POLL_INTERVAL: int = 30
    RETRAIN_INTERVAL_HOURS: int = 24
    EVENTS_FILTER: bool = True
    MAX_HOLD_BARS: int = 15
    REGIME_GATE: List[str] = field(default_factory=lambda: ["high_vol_bear", "high_vol_bull"])
    FIXED_TP_PCT: float = 0.003   # 0.3% fixed TP; 0 = use ATR-based TP
    # Trading infrastructure (see config trading: section)
    RESEARCH_PARKED: bool = True
    VENUE: str = "paper"                 # paper | binance | coinbase
    CONFIRM_LIVE_TRADING: bool = False
    ALLOW_LIVE_WHILE_PARKED: bool = False
    ENABLE_PAPER: bool = True   # paper fills without live capital
    MIN_NOTIONAL_USD: float = 11.0
    PERSIST_POSITIONS: bool = True
    POSITIONS_PATH: str = "data/positions.json"

def _load_config() -> Config:
    path = os.path.join(os.path.dirname(__file__), "config", "config.yaml")
    if not os.path.exists(path):
        return Config()
    with open(path) as f:
        raw = yaml.safe_load(f) or {}
    tr = raw.get("trading") or {}
    return Config(
        SYMBOLS=raw.get("symbols", ["BTC-USD", "ETH-USD"]),
        TIMEFRAME=raw.get("timeframe", "5m"),
        HTF_TIMEFRAME=raw.get("htf_timeframe", "1h"),
        LOOKBACK=raw.get("lookback", 300),
        REGIME_N=raw.get("regime_n", 3),
        REGIME_REFIT_BARS=raw.get("regime_refit_bars", 100),
        RISK_PER_TRADE=raw.get("risk_per_trade", 0.01),
        MAX_LEVERAGE=raw.get("max_leverage", 3.0),
        POSITION_SIZE_PCT=raw.get("position_size_pct", 0.1),
        MAX_DAILY_LOSS=raw.get("max_daily_loss", 0.05),
        ATR_SL_MULT=raw.get("atr_sl_mult", 1.5),
        ATR_TP_MULT=raw.get("atr_tp_mult", 3.0),
        TRAILING_STOP=raw.get("trailing_stop", True),
        BREAKEVEN_R=raw.get("breakeven_r", 1.0),
        TRADE_COOLDOWN_BARS=raw.get("trade_cooldown_bars", 3),
        CORR_GUARD=raw.get("corr_guard", True),
        SESSION_FILTER=raw.get("session_filter", True),
        MODE=raw.get("mode", "paper"),
        PAPER_BALANCE=raw.get("paper_balance", 10000.0),
        MAX_POSITION_USD=raw.get("max_position_usd", 50.0),
        ENABLE_TRADING=raw.get("enable_trading", False),
        POLL_INTERVAL=raw.get("poll_interval", 30),
        RETRAIN_INTERVAL_HOURS=raw.get("retrain_interval_hours", 24),
        EVENTS_FILTER=raw.get("events_filter", True),
        MAX_HOLD_BARS=raw.get("max_hold_bars", 15),
        REGIME_GATE=raw.get("regime_gate", ["high_vol_bear", "high_vol_bull"]),
        FIXED_TP_PCT=raw.get("fixed_tp_pct", 0.003),
        RESEARCH_PARKED=bool(raw.get("research_parked", True)),
        VENUE=str(tr.get("venue", "paper")).lower(),
        CONFIRM_LIVE_TRADING=bool(tr.get("confirm_live_trading", False)),
        ALLOW_LIVE_WHILE_PARKED=bool(tr.get("allow_live_while_parked", False)),
        ENABLE_PAPER=bool(tr.get("enable_paper", True)),
        MIN_NOTIONAL_USD=float(tr.get("min_notional_usd", 11.0)),
        PERSIST_POSITIONS=bool(tr.get("persist_positions", True)),
        POSITIONS_PATH=str(tr.get("positions_path", "data/positions.json")),
    )

# Yahoo Finance ticker → exchange spot pairs
SPOT_SYMBOL_MAP: Dict[str, str] = {
    "BTC-USD": "BTC/USDT",   # binance
    "ETH-USD": "ETH/USDT",
}
COINBASE_SYMBOL_MAP: Dict[str, str] = {
    "BTC-USD": "BTC/USD",
    "ETH-USD": "ETH/USD",
}

def _project_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
    except Exception:
        pass

# Assets that move together — don't hold both in the same direction
CORRELATED_GROUPS: List[List[str]] = [["BTC-USD", "ETH-USD"]]

# Liquid trading windows (UTC hour ranges). None = trade any time.
TRADING_SESSIONS: Dict[str, Optional[List[Tuple[int, int]]]] = {
    "GC=F":    [(7, 12), (13, 17)],   # London open + NY session
    "BTC-USD": None,
    "ETH-USD": None,
}

CONFIG = _load_config()

# ==================== METRICS ====================
REGIME_GAUGE = Gauge('quant_regime', 'Current market regime', ['symbol'])
SIGNAL_COUNTER = Counter('quant_signals', 'Signals generated', ['symbol', 'side'])
LATENCY_HIST = Histogram('quant_latency', 'Loop latency seconds')
EQUITY_GAUGE = Gauge('quant_equity', 'Total equity')

# ==================== DATA PIPELINE ====================
class DataPipeline:
    def fetch(self, symbol: str, period: str = "60d", interval: str = "1h") -> pd.DataFrame:
        try:
            df = yf.download(symbol, period=period, interval=interval, progress=False)
            if df.empty:
                return pd.DataFrame()
            df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]
            df = df.dropna()
            return df
        except Exception as e:
            print(f"[Data] Error fetching {symbol}: {e}")
            return pd.DataFrame()

    def engineer_features(self, df: pd.DataFrame) -> pd.DataFrame:
        if len(df) < 50:
            return df
        df = df.copy()
        close = df['Close']
        high = df['High']
        low = df['Low']
        volume = df['Volume'] if 'Volume' in df.columns else pd.Series(1, index=df.index)

        df['returns'] = close.pct_change()
        df['log_returns'] = np.log(close / close.shift(1))
        df['volatility'] = df['returns'].rolling(20).std()
        df['rv'] = df['returns'].rolling(5).std()

        df['sma20'] = ta.trend.sma_indicator(close, window=20)
        df['sma50'] = ta.trend.sma_indicator(close, window=50)
        df['ema12'] = ta.trend.ema_indicator(close, window=12)
        df['macd'] = ta.trend.macd(close)
        df['macd_signal'] = ta.trend.macd_signal(close)
        df['adx'] = ta.trend.adx(high, low, close)

        df['rsi'] = ta.momentum.rsi(close, window=14)
        df['stoch'] = ta.momentum.stoch(high, low, close)
        df['williams'] = ta.momentum.williams_r(high, low, close)

        df['obv'] = ta.volume.on_balance_volume(close, volume)
        df['mfi'] = ta.volume.money_flow_index(high, low, close, volume)

        df['macd_diff'] = ta.trend.macd_diff(close)
        df['bb_width'] = ta.volatility.BollingerBands(close).bollinger_wband()

        df['atr'] = ta.volatility.average_true_range(high, low, close, window=14)

        # VWAP with daily reset — key scalping reference level
        if 'Volume' in df.columns and df['Volume'].sum() > 0:
            df['_date'] = df.index.normalize() if hasattr(df.index, 'normalize') else pd.to_datetime(df.index).normalize()
            typical = (high + low + close) / 3
            df['_tp_vol'] = typical * volume
            df['vwap'] = (df.groupby('_date')['_tp_vol'].cumsum() /
                          df.groupby('_date')[volume.name if hasattr(volume, 'name') and volume.name else 'Volume'].cumsum())
            df.drop(columns=['_date', '_tp_vol'], inplace=True)
        else:
            df['vwap'] = close.rolling(20).mean()
        df['price_vs_vwap'] = (close - df['vwap']) / df['vwap']

        # Volume spike: current bar volume vs 20-bar average
        df['volume_ratio'] = volume / volume.rolling(20).mean().replace(0, 1)

        # TTM Squeeze momentum (LazyBear) — detects low-vol coil before expansion
        sma20_sqz = close.rolling(20).mean()
        std20     = close.rolling(20).std()
        atr20     = ta.volatility.average_true_range(high, low, close, window=20)
        bb_upper  = sma20_sqz + 2.0 * std20
        bb_lower  = sma20_sqz - 2.0 * std20
        kc_upper  = sma20_sqz + 1.5 * atr20
        kc_lower  = sma20_sqz - 1.5 * atr20
        df['sqz_on']  = ((bb_lower > kc_lower) & (bb_upper < kc_upper)).astype(float)
        hh20          = high.rolling(20).max()
        ll20          = low.rolling(20).min()
        df['sqz_mom'] = close - ((hh20 + ll20) / 2 + sma20_sqz) / 2

        # CVD approximation: buy vol = volume × (close-low)/(high-low)
        hl = (high - low).replace(0, np.nan).fillna(1e-10)
        buy_vol = volume * (close - low) / hl
        sell_vol = volume - buy_vol
        df['cvd']       = (buy_vol - sell_vol).cumsum()
        df['cvd_delta'] = df['cvd'].diff(10)  # 10-bar buy/sell pressure momentum

        df = df.dropna()
        return df

    def get_htf_bias(self, symbol: str, timeframe: str = "1h") -> str:
        """Bull/bear/neutral based on 1h trend — used to filter 5m signals."""
        df = self.fetch(symbol, period="30d", interval=timeframe)
        if df.empty or len(df) < 55:
            return "neutral"
        close = df['Close']
        sma20 = close.rolling(20).mean()
        sma50 = close.rolling(50).mean()
        cur, s20, s50 = close.iloc[-1], sma20.iloc[-1], sma50.iloc[-1]
        slope = (sma20.iloc[-1] - sma20.iloc[-5]) / (sma20.iloc[-5] + 1e-10)
        if cur > s20 > s50 and slope > 0:
            return "bull"
        if cur < s20 < s50 and slope < 0:
            return "bear"
        return "neutral"

    def detect_divergence(self, df: pd.DataFrame, lookback: int = 20) -> str:
        """Detects RSI divergence vs price over the last `lookback` bars."""
        if len(df) < lookback + 5 or 'rsi' not in df.columns:
            return "none"
        half = lookback // 2
        price = df['Close']
        rsi   = df['rsi']
        p1, p2 = price.iloc[-lookback:-half], price.iloc[-half:]
        r1, r2 = rsi.iloc[-lookback:-half],   rsi.iloc[-half:]
        # Bullish: price lower low, RSI higher low → buyers stepping in
        if p2.min() < p1.min() and r2.min() > r1.min():
            return "bullish"
        # Bearish: price higher high, RSI lower high → sellers stepping in
        if p2.max() > p1.max() and r2.max() < r1.max():
            return "bearish"
        return "none"

    def detect_candle_pattern(self, df: pd.DataFrame) -> str:
        """Detects key reversal candle patterns on the last two bars."""
        if len(df) < 2 or 'Open' not in df.columns:
            return "none"
        c = df.iloc[-1];  p = df.iloc[-2]
        o, h, l, cl = c['Open'], c['High'], c['Low'], c['Close']
        po, ph, pl, pc = p['Open'], p['High'], p['Low'], p['Close']
        body = abs(cl - o);  rng = h - l + 1e-10
        upper = h - max(o, cl);  lower = min(o, cl) - l
        # Hammer: small body, long lower wick, previous bar down
        if lower > body * 2 and upper < body * 0.5 and body / rng < 0.4 and pc < po:
            return "hammer"
        # Shooting star: small body, long upper wick, previous bar up
        if upper > body * 2 and lower < body * 0.5 and body / rng < 0.4 and pc > po:
            return "shooting_star"
        # Bullish engulfing
        if cl > o and pc < po and o <= pc and cl >= po:
            return "bull_engulf"
        # Bearish engulfing
        if cl < o and pc > po and o >= pc and cl <= po:
            return "bear_engulf"
        # Doji (indecision)
        if body / rng < 0.08:
            return "doji"
        return "none"

    def get_funding_rate(self, symbol: str) -> float:
        """Fetch Binance perp funding rate. >0 = longs crowded; <0 = shorts crowded."""
        mapping = {"BTC-USD": "BTCUSDT", "ETH-USD": "ETHUSDT"}
        bn_sym = mapping.get(symbol)
        if not bn_sym:
            return 0.0
        try:
            import requests
            r = requests.get(
                f"https://fapi.binance.com/fapi/v1/premiumIndex?symbol={bn_sym}",
                timeout=5,
            )
            return float(r.json().get("lastFundingRate", 0))
        except Exception:
            return 0.0

    def get_key_levels(self, df: pd.DataFrame, window: int = 14) -> Dict:
        """Nearest swing high (resistance) and swing low (support)."""
        if len(df) < window * 2:
            return {}
        current  = float(df['Close'].iloc[-1])
        highs    = df['High']
        lows     = df['Low']
        high_max = highs.rolling(window, center=True).max()
        low_min  = lows.rolling(window, center=True).min()
        swing_highs = highs[highs == high_max].dropna()
        swing_lows  = lows[lows  == low_min].dropna()
        above = swing_highs[swing_highs > current]
        below = swing_lows[swing_lows  < current]
        resistance = float(above.min()) if not above.empty else None
        support    = float(below.max()) if not below.empty else None
        return {
            "resistance":        resistance,
            "support":           support,
            "dist_to_resistance": (resistance - current) / current if resistance else 1.0,
            "dist_to_support":    (current - support)    / current if support    else 1.0,
        }

    def get_feature_matrix(self, df: pd.DataFrame) -> np.ndarray:
        feature_cols = ['returns', 'volatility', 'rv', 'adx', 'rsi', 'macd', 'stoch', 'mfi']
        available = [c for c in feature_cols if c in df.columns]
        if not available:
            return np.array([]).reshape(0, 1)
        X = df[available].fillna(0.0).replace([np.inf, -np.inf], 0.0).values
        return StandardScaler().fit_transform(X)

# Features used by both the ML model at training time and at inference time.
# Column names must match exactly what DataPipeline.engineer_features() produces.
ML_FEATURE_COLS = [
    "rsi", "macd_diff", "bb_width", "log_returns",
    "adx", "stoch", "mfi", "volatility", "price_vs_vwap",
    "sqz_mom", "cvd_delta",
    # dropped: "williams" (LightGBM importance: 123 vs 1093 for adx — pure noise)
]

# ==================== REGIME DETECTOR ====================
# ==================== EVENTS FILTER ====================
class EventsFilter:
    """Pauses trading ±30 min around high-impact macro events (Forex Factory calendar)."""

    _FF_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
    _HIGH_IMPACT_COUNTRIES = {"USD", "EUR", "CNY", "GBP"}

    def __init__(self):
        self._windows: List[Tuple[datetime, datetime]] = []
        self._last_fetch: Optional[datetime] = None

    async def refresh(self):
        if (self._last_fetch and
                (datetime.utcnow() - self._last_fetch).total_seconds() < 3600 * 6):
            return
        try:
            import aiohttp
            import pytz
            et = pytz.timezone("America/New_York")
            async with aiohttp.ClientSession() as sess:
                async with sess.get(self._FF_URL, timeout=aiohttp.ClientTimeout(total=8)) as resp:
                    data = await resp.json(content_type=None)
            windows = []
            for ev in data:
                if ev.get("impact") != "High":
                    continue
                if ev.get("country") not in self._HIGH_IMPACT_COUNTRIES:
                    continue
                t_str = (ev.get("time") or "").strip()
                if not t_str or t_str.lower() in ("tentative", "all day"):
                    continue
                try:
                    naive = datetime.strptime(f"{ev['date']} {t_str}", "%b %d, %Y %I:%M%p")
                    utc_dt = et.localize(naive).astimezone(pytz.utc).replace(tzinfo=None)
                    windows.append((utc_dt - timedelta(minutes=30), utc_dt + timedelta(minutes=30)))
                except ValueError:
                    continue
            self._windows = windows
            self._last_fetch = datetime.utcnow()
            print(f"[Events] {len(windows)} high-impact event windows loaded for the week")
        except Exception as e:
            print(f"[Events] Calendar fetch failed ({e}) — events filter bypassed until next refresh")

    def is_blackout(self) -> bool:
        now = datetime.utcnow()
        for start, end in self._windows:
            if start <= now <= end:
                return True
        return False


class RegimeDetector:
    """Thin adapter around StableRegimeHMM that preserves the existing call sites."""

    def __init__(self, n_regimes: int = 3, refit_every: int = 100):
        from regime_stable import StableRegimeHMM
        self._hmm = StableRegimeHMM(
            n_states=n_regimes,
            refit_every=refit_every,
            min_history=200,   # ~16 hours of 5m bars — enough to see multiple regimes
        )
        self.n_regimes = n_regimes
        self._last: dict = {"regime": "unknown", "confidence": 0.0}

    def update(self, df: pd.DataFrame) -> dict:
        """Primary API: call once per bar with the full df. Returns regime + confidence."""
        self._last = self._hmm.update(df)
        return self._last

    @property
    def regime(self) -> str:
        return self._last["regime"]

    @property
    def confidence(self) -> float:
        return self._last["confidence"]

    def state_probs(self) -> np.ndarray:
        """Returns a 1-element array containing confidence for use with state_probs.max()."""
        return np.array([self._last["confidence"]])

# ==================== SIGNAL GENERATOR ====================
class SignalGenerator:
    def __init__(self, regime_gate: Optional[List[str]] = None,
                 threshold: float = 0.55,
                 loose_regimes: Optional[List[str]] = None,
                 loose_threshold: float = 0.65):
        self.threshold       = threshold
        self.regime_gate     = regime_gate or []
        self.loose_regimes   = loose_regimes or []
        self.loose_threshold = loose_threshold

    def generate(self, df: pd.DataFrame, regime: str, state_probs: np.ndarray,
                 ml_prob: float = 0.5, htf_bias: str = "neutral",
                 divergence: str = "none", candle: str = "none",
                 funding_rate: float = 0.0, key_levels: Optional[Dict] = None,
                 cvd_delta: float = 0.0, sqz_mom: float = 0.0,
                 sqz_on: bool = False, bar_hour: Optional[int] = None) -> Optional[Dict]:
        if len(df) < 50:
            return None

        # ── Regime gate ───────────────────────────────────────────────────────
        # Only trade in regimes where the system has demonstrated edge.
        # high_vol_bear: 45% WR (near breakeven); high_vol_bull: 38% WR
        # Trending and mean-reverting regimes have 0-21% WR — blocked.
        if self.regime_gate and regime not in self.regime_gate:
            return None

        close = df['Close'].iloc[-1]
        rsi = df['rsi'].iloc[-1] if 'rsi' in df.columns else 50
        macd = df['macd'].iloc[-1] if 'macd' in df.columns else 0
        macd_sig = df['macd_signal'].iloc[-1] if 'macd_signal' in df.columns else 0
        macd_diff = df['macd_diff'].iloc[-1] if 'macd_diff' in df.columns else 0
        adx = df['adx'].iloc[-1] if 'adx' in df.columns else 20
        atr = df['atr'].iloc[-1] if 'atr' in df.columns else close * 0.003
        price_vs_vwap = df['price_vs_vwap'].iloc[-1] if 'price_vs_vwap' in df.columns else 0
        volume_ratio = df['volume_ratio'].iloc[-1] if 'volume_ratio' in df.columns else 1.0

        # Score starts at 0 — every point must be earned by a confirming factor.
        # Threshold is 0.55, so 3-4 independent signals must stack to trigger.
        score = 0.0
        side  = "long" if macd > macd_sig else "short"

        # ── Regime + indicator stacking ──────────────────────────────────────
        if regime in ("trending_up", "high_vol_bull"):
            if macd > macd_sig:
                score += 0.15; side = "long"
            if rsi > 52:
                score += 0.08
            if price_vs_vwap > 0.001:
                score += 0.08
        elif regime in ("trending_down", "high_vol_bear"):
            if macd < macd_sig:
                score += 0.15; side = "short"
            if rsi < 48:
                score += 0.08
            if price_vs_vwap < -0.001:
                score += 0.08
        elif regime == "mean_reverting":
            if rsi < 30 and price_vs_vwap < -0.002:
                score += 0.20; side = "long"   # oversold + below VWAP
            elif rsi > 70 and price_vs_vwap > 0.002:
                score += 0.20; side = "short"  # overbought + above VWAP
            else:
                return None   # mean-rev needs extreme readings — skip otherwise
        elif regime == "high_vol_chop":
            if rsi < 25 and macd_diff > 0:
                score += 0.18; side = "long"
            elif rsi > 75 and macd_diff < 0:
                score += 0.18; side = "short"
            else:
                return None
        elif regime in ("trending_up", "trending_down"):
            # Backtest shows 20-22% win rate in trend regimes on 5m bars.
            # Only trade the highest-conviction trend continuations.
            if regime == "trending_up" and macd > macd_sig and rsi > 55 and adx > 30 and price_vs_vwap > 0.003:
                score += 0.18; side = "long"
            elif regime == "trending_down" and macd < macd_sig and rsi < 45 and adx > 30 and price_vs_vwap < -0.003:
                score += 0.18; side = "short"
            else:
                return None   # skip weak trend signals entirely
        else:
            return None        # unknown regime — no trade

        # ── Regime conviction (HMM probability) ────────────────────────────
        regime_conf = float(state_probs.max())
        if regime_conf > 0.75:
            score += 0.10
        elif regime_conf > 0.55:
            score += 0.05
        else:
            score -= 0.08   # low-confidence regime — penalise

        # ML is a veto-only filter applied after scoring — removed from score math

        # ── Volume confirmation ──────────────────────────────────────────────
        if volume_ratio > 1.6:
            score += 0.08
        elif volume_ratio > 1.2:
            score += 0.04
        elif volume_ratio < 0.6:
            score -= 0.10   # thin volume — suspect

        # ── VWAP alignment ───────────────────────────────────────────────────
        if (side == "long"  and price_vs_vwap > 0.002) or \
           (side == "short" and price_vs_vwap < -0.002):
            score += 0.07
        elif (side == "long"  and price_vs_vwap < -0.005) or \
             (side == "short" and price_vs_vwap >  0.005):
            score -= 0.07   # going against VWAP is a penalty in strong regimes

        # ── ADX trend filter (only meaningful in trend regimes) ──────────────
        if regime in ("trending_up", "trending_down"):
            if adx < 20:
                score -= 0.12   # no real trend strength — bad signal
            elif adx > 30:
                score += 0.06

        # ── HTF alignment: biggest filter — block trades against the 1h trend ──
        if htf_bias == "bull" and side == "short":
            score -= 0.20
        elif htf_bias == "bear" and side == "long":
            score -= 0.20
        elif htf_bias != "neutral":
            # Trading with the 1h trend — bonus
            score += 0.08

        # ── RSI divergence — leading signal, strong boost ──
        if divergence == "bullish" and side == "long":
            score += 0.12
        elif divergence == "bearish" and side == "short":
            score += 0.12
        elif divergence == "bullish" and side == "short":
            score -= 0.08
        elif divergence == "bearish" and side == "long":
            score -= 0.08

        # ── Candle patterns ──
        if candle in ("hammer", "bull_engulf") and side == "long":
            score += 0.10
        elif candle in ("shooting_star", "bear_engulf") and side == "short":
            score += 0.10
        elif candle in ("hammer", "bull_engulf") and side == "short":
            score -= 0.06
        elif candle in ("shooting_star", "bear_engulf") and side == "long":
            score -= 0.06
        elif candle == "doji":
            score -= 0.05  # indecision — reduce confidence

        # ── Funding rate: crowded positioning fade ──
        # Strongly positive funding → longs paying shorts → fade the crowd on longs
        if funding_rate > 0.0001:       # > 0.01% per 8h
            score += 0.09 if side == "short" else -0.06
        elif funding_rate < -0.0001:    # negative → shorts crowded → fade on shorts
            score += 0.09 if side == "long"  else -0.06

        # ── CVD momentum: confirms who's actually buying/selling ──
        if cvd_delta > 0 and side == "long":
            score += 0.07
        elif cvd_delta < 0 and side == "short":
            score += 0.07
        elif cvd_delta > 0 and side == "short":
            score -= 0.05
        elif cvd_delta < 0 and side == "long":
            score -= 0.05

        # ── Key levels: protect R:R, avoid buying into resistance ──
        if key_levels:
            dist_res = key_levels.get("dist_to_resistance") or 1.0
            dist_sup = key_levels.get("dist_to_support")    or 1.0
            if side == "long":
                if 0 < dist_res < 0.005:    # resistance within 0.5% above
                    score -= 0.18           # terrible R:R — ceiling is too close
                if dist_sup > 0.012:        # support is far below
                    score -= 0.05           # wide stop needed, hurts expectancy
            elif side == "short":
                if 0 < dist_sup < 0.005:    # support within 0.5% below
                    score -= 0.18
                if dist_res > 0.012:        # resistance is far above
                    score -= 0.05

        # ── Squeeze momentum — breakout direction confirmation ──────────────
        # sqz_on means BB inside KC = coiled spring — strong signal when it fires
        if sqz_on:
            if sqz_mom > 0 and side == "long":
                score += 0.10   # breakout long from squeeze
            elif sqz_mom < 0 and side == "short":
                score += 0.10   # breakout short from squeeze
        elif sqz_mom > 0 and side == "long":
            score += 0.04
        elif sqz_mom < 0 and side == "short":
            score += 0.04

        # ── Session quality weighting ─────────────────────────────────────────
        hour = bar_hour if bar_hour is not None else datetime.utcnow().hour
        if 13 <= hour <= 16:     # NY open — highest crypto + macro volume
            score += 0.06
        elif 8 <= hour <= 11:    # London open — good volume
            score += 0.03
        elif 4 <= hour <= 6:     # Asian dead zone — thin, whippy
            score -= 0.07
        elif 21 <= hour <= 23:   # After NY close — drying up
            score -= 0.04

        print(f"[SignalGen] {regime} | HTF={htf_bias} | sqz={'ON' if sqz_on else 'off'} | cvd={cvd_delta:+.0f} | fr={funding_rate:+.5f} | ml={ml_prob:.2f} | score={score:.2f} → {side}")

        eff_threshold = (self.loose_threshold
                         if self.loose_regimes and regime in self.loose_regimes
                         else self.threshold)
        if score < eff_threshold:
            return None

        # ── ML veto gate ─────────────────────────────────────────────────────
        # The rule-based system decides direction and timing independently.
        # ML only blocks when it is confident the signal is wrong.
        #   Long veto : ml_prob < 0.38 → model strongly predicts price will fall
        #   Short veto: ml_prob > 0.62 → model strongly predicts price will rise
        # When the model is uncertain (0.38–0.62), it stays out of the way.
        if side == "long"  and ml_prob < 0.38:
            print(f"[ML VETO] {side} blocked — ml_prob={ml_prob:.2f} predicts fall")
            return None
        if side == "short" and ml_prob > 0.62:
            print(f"[ML VETO] {side} blocked — ml_prob={ml_prob:.2f} predicts rise")
            return None

        return {
            "side": side,
            "score": round(score, 3),
            "regime": regime,
            "price": float(close),
            "atr": float(atr),
            "ml_prob": round(ml_prob, 3),
            "timestamp": datetime.utcnow().isoformat(),
        }

# ==================== RISK MANAGER ====================
@dataclass
class Position:
    symbol: str
    side: str
    qty: float
    entry_price: float
    timestamp: str
    stop_loss: float = 0.0
    take_profit: float = 0.0
    peak_price: float = 0.0
    bars_open: int = 0        # bars since entry — triggers timeout exit
    partial_done: bool = False # True once the 50% partial TP has fired

class RiskManager:
    def __init__(self, config: Config):
        self.config = config
        self.daily_pnl = 0.0
        self.daily_start_equity = config.PAPER_BALANCE
        self.positions: Dict[str, Position] = {}
        self.circuit_breaker = False
        self.trade_log: List[Dict] = []
        self._last_close: Dict[str, datetime] = {}

    def can_trade(self, symbol: str, side: str, qty: float, price: float, equity: float) -> bool:
        if self.circuit_breaker:
            return False
        if self.daily_pnl <= -self.config.MAX_DAILY_LOSS * self.daily_start_equity:
            self.circuit_breaker = True
            print(f"[RISK] CIRCUIT BREAKER: Daily loss limit hit ({self.daily_pnl:.2f})")
            return False
        # Session filter — skip illiquid windows
        if self.config.SESSION_FILTER and not self.is_session_active(symbol):
            print(f"[RISK] {symbol} outside active session — skipping")
            return False
        # Correlation guard — don't double up on correlated assets
        if self.config.CORR_GUARD and self.is_correlated_blocked(symbol, side):
            print(f"[RISK] {symbol} {side} blocked — correlated position already open")
            return False
        # Cooldown after closing a position
        if symbol in self._last_close:
            bar_secs = int(self.config.TIMEFRAME.replace("m", "")) * 60 if "m" in self.config.TIMEFRAME else 3600
            cooldown_secs = self.config.TRADE_COOLDOWN_BARS * bar_secs
            elapsed = (datetime.utcnow() - self._last_close[symbol]).total_seconds()
            if elapsed < cooldown_secs:
                print(f"[RISK] Cooldown {symbol}: {int(cooldown_secs - elapsed)}s remaining")
                return False
        notional = qty * price
        if notional > self.config.POSITION_SIZE_PCT * equity * 1.001:
            print(f"[RISK] Position too large: {notional:.2f} > {self.config.POSITION_SIZE_PCT * equity:.2f}")
            return False
        total_exposure = sum(p.qty * price for p in self.positions.values())
        if total_exposure + notional > self.config.MAX_LEVERAGE * equity:
            return False
        return True

    def add_position(self, pos: Position):
        self.positions[pos.symbol] = pos

    def close_position(self, symbol: str, exit_price: float) -> float:
        if symbol not in self.positions:
            return 0.0
        pos = self.positions.pop(symbol)
        mult = 1 if pos.side == "long" else -1
        pnl = (exit_price - pos.entry_price) * pos.qty * mult
        self.daily_pnl += pnl
        self._last_close[symbol] = datetime.utcnow()
        self.trade_log.append({
            "symbol": symbol,
            "side": pos.side,
            "entry": pos.entry_price,
            "exit": exit_price,
            "qty": pos.qty,
            "pnl": round(pnl, 2),
            "timestamp": datetime.utcnow().isoformat()
        })
        return pnl

    def reset_daily(self):
        self.daily_pnl = 0.0
        self.circuit_breaker = False
        self.daily_start_equity = self.config.PAPER_BALANCE

    def is_session_active(self, symbol: str) -> bool:
        sessions = TRADING_SESSIONS.get(symbol)
        if sessions is None:
            return True
        hour = datetime.utcnow().hour
        return any(start <= hour < end for start, end in sessions)

    def is_correlated_blocked(self, symbol: str, side: str) -> bool:
        """Returns True if a correlated asset already holds the same direction."""
        for group in CORRELATED_GROUPS:
            if symbol not in group:
                continue
            for peer in group:
                if peer != symbol and peer in self.positions:
                    if self.positions[peer].side == side:
                        return True
        return False

    def check_breakeven(self, symbol: str, current_price: float):
        """Move SL to entry once trade is BREAKEVEN_R × stop-distance in profit."""
        pos = self.positions.get(symbol)
        if not pos:
            return
        sl_dist = abs(pos.entry_price - pos.stop_loss)
        if pos.side == "long":
            if current_price - pos.entry_price >= sl_dist * self.config.BREAKEVEN_R:
                if pos.stop_loss < pos.entry_price:
                    pos.stop_loss = round(pos.entry_price, 4)
                    print(f"[BREAKEVEN] {symbol} SL → entry {pos.entry_price}")
        else:
            if pos.entry_price - current_price >= sl_dist * self.config.BREAKEVEN_R:
                if pos.stop_loss > pos.entry_price:
                    pos.stop_loss = round(pos.entry_price, 4)
                    print(f"[BREAKEVEN] {symbol} SL → entry {pos.entry_price}")

    def check_partial_tp(self, symbol: str, current_price: float) -> Optional[float]:
        """Close 50% of position at 1×risk distance, move SL to breakeven. Returns pnl or None."""
        pos = self.positions.get(symbol)
        if not pos or pos.partial_done:
            return None
        sl_dist = abs(pos.entry_price - pos.stop_loss)
        if sl_dist == 0:
            return None
        partial_level = (pos.entry_price + sl_dist) if pos.side == "long" else (pos.entry_price - sl_dist)
        if pos.side == "long" and current_price < partial_level:
            return None
        if pos.side == "short" and current_price > partial_level:
            return None
        half = pos.qty / 2
        mult = 1 if pos.side == "long" else -1
        pnl  = (current_price - pos.entry_price) * half * mult
        pos.qty         -= half
        pos.partial_done = True
        pos.stop_loss    = pos.entry_price   # breakeven — can't lose on this trade now
        self.daily_pnl  += pnl
        self.trade_log.append({
            "symbol": symbol, "side": pos.side, "entry": pos.entry_price,
            "exit": current_price, "qty": round(half, 6),
            "pnl": round(pnl, 2), "type": "partial_tp",
            "timestamp": datetime.utcnow().isoformat(),
        })
        return pnl

    def check_sl_tp(self, symbol: str, current_price: float) -> Optional[str]:
        """Returns 'sl', 'tp', or 'timeout' if position should be closed, else None."""
        pos = self.positions.get(symbol)
        if not pos:
            return None

        # Max hold time — exit if trade hasn't resolved in MAX_HOLD_BARS bars
        if pos.bars_open >= self.config.MAX_HOLD_BARS:
            return "timeout"

        # Trailing stop: ratchet SL toward current price as it moves in our favour
        if self.config.TRAILING_STOP:
            if pos.side == "long" and current_price > pos.peak_price:
                pos.peak_price = current_price
                trail = pos.peak_price - (pos.entry_price - pos.stop_loss)
                if trail > pos.stop_loss:
                    pos.stop_loss = round(trail, 4)
            elif pos.side == "short" and (pos.peak_price == 0 or current_price < pos.peak_price):
                pos.peak_price = current_price
                trail = pos.peak_price + (pos.stop_loss - pos.entry_price)
                if trail < pos.stop_loss:
                    pos.stop_loss = round(trail, 4)

        if pos.side == "long":
            if current_price <= pos.stop_loss:
                return "sl"
            if current_price >= pos.take_profit:
                return "tp"
        else:
            if current_price >= pos.stop_loss:
                return "sl"
            if current_price <= pos.take_profit:
                return "tp"
        return None

    def get_status(self) -> Dict:
        return {
            "daily_pnl": round(self.daily_pnl, 2),
            "circuit_breaker": self.circuit_breaker,
            "open_positions": len(self.positions),
            "total_trades": len(self.trade_log)
        }

# ==================== TRADE ANALYTICS ====================
class TradeAnalyzer:
    def analyze(self, trade_log: List[Dict]) -> Dict:
        if not trade_log:
            return {"total": 0, "win_rate": 0, "profit_factor": 0,
                    "expectancy": 0, "total_pnl": 0, "by_side": {}}
        wins   = [t for t in trade_log if t['pnl'] > 0]
        losses = [t for t in trade_log if t['pnl'] <= 0]
        gross_win  = sum(t['pnl'] for t in wins)
        gross_loss = abs(sum(t['pnl'] for t in losses)) or 1e-9
        by_side: Dict = {}
        for side in ("long", "short"):
            bucket = [t for t in trade_log if t.get("side") == side]
            if bucket:
                w = [t for t in bucket if t['pnl'] > 0]
                by_side[side] = {
                    "count":    len(bucket),
                    "win_rate": round(len(w) / len(bucket), 3),
                    "avg_pnl":  round(sum(t['pnl'] for t in bucket) / len(bucket), 2),
                }
        return {
            "total":         len(trade_log),
            "wins":          len(wins),
            "losses":        len(losses),
            "win_rate":      round(len(wins) / len(trade_log), 3),
            "total_pnl":     round(sum(t['pnl'] for t in trade_log), 2),
            "avg_win":       round(gross_win  / max(len(wins),   1), 2),
            "avg_loss":      round(gross_loss / max(len(losses), 1), 2),
            "profit_factor": round(gross_win  / gross_loss, 2),
            "expectancy":    round(sum(t['pnl'] for t in trade_log) / len(trade_log), 2),
            "by_side":       by_side,
        }


# ==================== EXECUTION ====================
class Executor:
    def __init__(self, config: Config, risk: RiskManager):
        self.config = config
        self.risk = risk
        self.exchange = None
        self.venue = (config.VENUE or "paper").lower()
        self.paper_balance = config.PAPER_BALANCE
        self._live_equity: float = config.PAPER_BALANCE  # updated each heartbeat in live mode
        self.equity_history: List[Dict] = []
        if config.PERSIST_POSITIONS:
            self._load_positions()

    def _positions_path(self) -> str:
        p = self.config.POSITIONS_PATH
        if not os.path.isabs(p):
            p = os.path.join(os.path.dirname(__file__), p)
        return p

    def _load_positions(self) -> None:
        path = self._positions_path()
        if not os.path.exists(path):
            return
        try:
            with open(path) as f:
                rows = json.load(f)
            for r in rows:
                pos = Position(
                    r["symbol"], r["side"], float(r["qty"]), float(r["entry_price"]),
                    r.get("timestamp", datetime.utcnow().isoformat()),
                    stop_loss=float(r.get("stop_loss") or 0),
                    take_profit=float(r.get("take_profit") or 0),
                    peak_price=float(r.get("peak_price") or r.get("entry_price") or 0),
                    bars_open=int(r.get("bars_open", 0)),
                    partial_done=bool(r.get("partial_done", False)),
                )
                self.risk.positions[pos.symbol] = pos
            if rows:
                print(f"[Executor] Restored {len(rows)} position(s) from {path}")
        except Exception as e:
            print(f"[Executor] Position restore failed: {e}")

    def _save_positions(self) -> None:
        if not self.config.PERSIST_POSITIONS:
            return
        path = self._positions_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        rows = []
        for p in self.risk.positions.values():
            rows.append({
                "symbol": p.symbol, "side": p.side, "qty": p.qty,
                "entry_price": p.entry_price, "timestamp": p.timestamp,
                "stop_loss": p.stop_loss, "take_profit": p.take_profit,
                "peak_price": p.peak_price, "bars_open": p.bars_open,
                "partial_done": p.partial_done,
            })
        with open(path, "w") as f:
            json.dump(rows, f, indent=2)

    def _assert_live_armed(self) -> None:
        """Refuse live connect unless all arming locks are open."""
        if self.config.MODE != "live":
            return
        if self.config.RESEARCH_PARKED and not self.config.ALLOW_LIVE_WHILE_PARKED:
            raise RuntimeError(
                "[Executor] LIVE blocked: research_parked=true. "
                "Unpark only after a NEW qualified hypothesis, or set "
                "trading.allow_live_while_parked (not recommended)."
            )
        if not self.config.CONFIRM_LIVE_TRADING:
            raise RuntimeError(
                "[Executor] LIVE blocked: set trading.confirm_live_trading: true"
            )
        if not self.config.ENABLE_TRADING:
            raise RuntimeError(
                "[Executor] LIVE blocked: set enable_trading: true"
            )

    def _map_symbol(self, symbol: str) -> Optional[str]:
        if self.venue == "coinbase":
            return COINBASE_SYMBOL_MAP.get(symbol)
        return SPOT_SYMBOL_MAP.get(symbol)

    async def connect(self):
        _project_dotenv()
        mode = self.config.MODE
        venue = self.venue

        if mode == "paper" or venue == "paper":
            paper_on = self.config.ENABLE_PAPER or self.config.ENABLE_TRADING
            print("[Executor] PAPER MODE: simulated fills (no exchange orders)")
            print(f"[Executor] enable_paper={self.config.ENABLE_PAPER} "
                  f"enable_trading={self.config.ENABLE_TRADING} "
                  f"→ paper fills={'ON' if paper_on else 'OFF'}")
            return

        if mode == "live":
            self._assert_live_armed()
            if venue == "binance":
                api_key    = os.getenv("BINANCE_API_KEY")
                api_secret = os.getenv("BINANCE_SECRET_KEY")
                if not api_key or not api_secret:
                    raise ValueError(
                        "[Executor] BINANCE_API_KEY / BINANCE_SECRET_KEY missing in .env"
                    )
                self.exchange = ccxt.binance({
                    "apiKey": api_key,
                    "secret": api_secret,
                    "enableRateLimit": True,
                    "options": {"defaultType": "spot"},
                })
                try:
                    await self.exchange.load_markets()
                except Exception as e:
                    msg = str(e)
                    if "451" in msg or "restricted location" in msg.lower():
                        raise RuntimeError(
                            "[Executor] Binance GEO-BLOCKED from this location (HTTP 451). "
                            "Set trading.venue: coinbase and Coinbase API keys, or use mode: paper."
                        ) from e
                    raise
                print("[Executor] LIVE MODE: Connected to Binance Spot")
                await self.reconcile_positions()
            elif venue == "coinbase":
                api_key = os.getenv("COINBASE_API_KEY")
                api_secret = os.getenv("COINBASE_API_SECRET")
                if not api_key or not api_secret:
                    raise ValueError(
                        "[Executor] COINBASE_API_KEY / COINBASE_API_SECRET missing in .env"
                    )
                password = os.getenv("COINBASE_PASSWORD") or os.getenv("COINBASE_PASSPHRASE") or ""
                klass = getattr(ccxt, "coinbaseadvanced", None) or ccxt.coinbase
                self.exchange = klass({
                    "apiKey": api_key,
                    "secret": api_secret,
                    "password": password,
                    "enableRateLimit": True,
                })
                await self.exchange.load_markets()
                print(f"[Executor] LIVE MODE: Connected to Coinbase ({klass.__name__})")
                await self.reconcile_positions()
            else:
                raise ValueError(f"[Executor] Unknown venue {venue!r} for live mode")
        else:
            print(f"[Executor] MODE={mode} VENUE={venue} — no live connection")

    async def reconcile_positions(self):
        """On startup, sync engine state with actual Binance spot balances."""
        if not self.exchange:
            return
        try:
            balance = await self.exchange.fetch_balance()
            usdt_free = float(balance.get('USDT', {}).get('free', 0))
            self._live_equity = usdt_free
            print(f"[Reconcile] USDT free: ${usdt_free:,.2f}")
            for yf_sym, ex_sym in SPOT_SYMBOL_MAP.items():
                if yf_sym not in self.config.SYMBOLS:
                    continue
                base = ex_sym.split('/')[0]
                held = float(balance.get(base, {}).get('free', 0))
                if held > 1e-5:
                    ticker = await self.exchange.fetch_ticker(ex_sym)
                    price = float(ticker['last'])
                    pos = Position(
                        yf_sym, 'long', held, price, datetime.utcnow().isoformat(),
                        stop_loss=round(price * 0.98, 4),
                        take_profit=round(price * 1.04, 4),
                        peak_price=price,
                    )
                    self.risk.add_position(pos)
                    print(f"[Reconcile] {yf_sym}: found {held} {base} @ ${price:,.2f}")
        except Exception as e:
            print(f"[Reconcile] Failed: {e}")

    def get_equity(self) -> float:
        return self._live_equity if self.config.MODE == "live" else self.paper_balance

    def _can_fill(self) -> bool:
        """Paper: enable_paper (default on). Live: enable_trading + armed locks."""
        if self.config.MODE == "paper" or self.venue == "paper":
            return bool(self.config.ENABLE_PAPER or self.config.ENABLE_TRADING)
        return bool(self.config.ENABLE_TRADING)

    async def execute(self, symbol: str, signal: Dict) -> Optional[Dict]:
        if not self._can_fill():
            print(f"[Executor] Fills disabled "
                  f"(paper needs enable_paper; live needs enable_trading). Signal: {signal.get('side')}")
            return None
        price = signal['price']
        side  = signal['side']

        # Binance Spot only supports long entries. A "short" signal with no open
        # position means there is nothing to sell — skip it.
        if side == "short" and symbol not in self.risk.positions:
            print(f"[Executor] SHORT signal skipped — Spot only, no {symbol} holdings to sell")
            return None

        equity = self.get_equity()

        atr       = signal.get('atr', price * 0.003)
        sl_dist   = atr * self.config.ATR_SL_MULT
        tp_dist   = (price * self.config.FIXED_TP_PCT) if self.config.FIXED_TP_PCT > 0 else (atr * self.config.ATR_TP_MULT)
        max_notional = min(equity * self.config.POSITION_SIZE_PCT, self.config.MAX_POSITION_USD)
        min_notional = float(self.config.MIN_NOTIONAL_USD)

        risk_based_qty = (equity * self.config.RISK_PER_TRADE / sl_dist) if sl_dist > 0 else 0
        max_qty = max_notional / price
        qty = round(min(risk_based_qty, max_qty), 6)
        if qty * price < min_notional:
            qty = round(min_notional / price, 6)
        if qty <= 0:
            return None
        if not self.risk.can_trade(symbol, side, qty, price, equity):
            return None

        # ── PAPER MODE ─────────────────────────────────────────────────────────
        if self.config.MODE == "paper" or self.venue == "paper":
            if symbol in self.risk.positions:
                old = self.risk.positions[symbol]
                pnl = self.risk.close_position(symbol, price)
                self.paper_balance += pnl
                self._live_equity = self.paper_balance
                print(f"[PAPER] Closed {old.side} {symbol} @ {price} | PnL: {pnl:.2f}")
            notional = qty * price
            self.paper_balance -= notional * 0.001  # 0.1% fee simulation
            self._live_equity = self.paper_balance
            sl = round(price - sl_dist, 4) if side == "long" else round(price + sl_dist, 4)
            tp = round(price + tp_dist, 4) if side == "long" else round(price - tp_dist, 4)
            pos = Position(symbol, side, qty, price, datetime.utcnow().isoformat(),
                           stop_loss=sl, take_profit=tp, peak_price=price)
            self.risk.add_position(pos)
            self._save_positions()
            SIGNAL_COUNTER.labels(symbol=symbol, side=side).inc()
            print(f"[PAPER] OPEN {side.upper()} {qty} {symbol} @ {price} | SL={sl} TP={tp} | R:R=1:{tp_dist/sl_dist:.1f}")
            return {"status": "filled", "side": side, "qty": qty, "price": price,
                    "paper_balance": round(self.paper_balance, 2)}

        # ── LIVE MODE ──────────────────────────────────────────────────────────
        if self.exchange is None:
            return None
        ccxt_sym = self._map_symbol(symbol)
        if not ccxt_sym:
            print(f"[LIVE] No symbol mapping for {symbol} on venue={self.venue}")
            return None
        try:
            if side == "long":
                if symbol in self.risk.positions:
                    return None  # already holding, don't add to position
                notional = min(equity * self.config.POSITION_SIZE_PCT, self.config.MAX_POSITION_USD)
                if notional < min_notional:
                    print(f"[LIVE] Insufficient quote for trade (${notional:.2f} < ${min_notional:.2f})")
                    return None
                # quoteOrderQty works on Binance; Coinbase uses amount in base
                if self.venue == "binance":
                    order = await self.exchange.create_market_buy_order(
                        ccxt_sym, None, {"quoteOrderQty": notional}
                    )
                else:
                    amount = notional / price
                    order = await self.exchange.create_market_buy_order(ccxt_sym, amount)
                filled  = float(order.get("filled", 0) or 0)
                avg_px  = float(order.get("average", price) or price)
                if filled <= 0:
                    # some venues fill async — fall back to requested amount
                    filled = float(order.get("amount", 0) or amount if self.venue != "binance" else 0)
                if filled <= 0:
                    return None
                pos = Position(
                    symbol, "long", filled, avg_px, datetime.utcnow().isoformat(),
                    stop_loss=round(avg_px - sl_dist, 4),
                    take_profit=round(avg_px + tp_dist, 4),
                    peak_price=avg_px,
                )
                self.risk.add_position(pos)
                self._save_positions()
                SIGNAL_COUNTER.labels(symbol=symbol, side="long").inc()
                print(f"[LIVE] BUY {filled} {ccxt_sym} @ ${avg_px:,.4f} | notional=${notional:.2f} | SL={pos.stop_loss} TP={pos.take_profit}")
                return {"status": "live_filled", "side": "long", "qty": filled, "price": avg_px}

            else:  # side == "short" → exit any open long position
                if symbol not in self.risk.positions:
                    return None
                pos = self.risk.positions[symbol]
                order = await self.exchange.create_market_sell_order(ccxt_sym, pos.qty)
                avg_px = float(order.get("average", price) or price)
                pnl = self.risk.close_position(symbol, avg_px)
                self._save_positions()
                print(f"[LIVE] SELL {pos.qty} {ccxt_sym} @ ${avg_px:,.4f} | PnL=${pnl:.2f}")
                return {"status": "live_sold", "side": "short", "pnl": round(pnl, 2)}

        except Exception as e:
            print(f"[LIVE] Order failed for {symbol}: {e}")
            return None

    async def heartbeat(self):
        # Refresh live balance from exchange
        if self.config.MODE == "live" and self.exchange:
            try:
                balance = await self.exchange.fetch_balance()
                usdt = float(balance.get('USDT', {}).get('free', 0))
                # Add value of held assets
                for yf_sym, pos in list(self.risk.positions.items()):
                    ex_sym = SPOT_SYMBOL_MAP.get(yf_sym)
                    if ex_sym:
                        ticker = await self.exchange.fetch_ticker(ex_sym)
                        usdt += pos.qty * float(ticker['last'])
                self._live_equity = usdt
            except Exception as e:
                print(f"[Heartbeat] Balance update failed: {e}")

        equity = self.get_equity()
        self.equity_history.append({
            "timestamp": datetime.utcnow().isoformat(),
            "equity": round(equity, 2),
            "daily_pnl": round(self.risk.daily_pnl, 2)
        })
        EQUITY_GAUGE.set(equity)
        if len(self.equity_history) > 10000:
            self.equity_history = self.equity_history[-5000:]
        os.makedirs("data", exist_ok=True)
        with open("data/equity.jsonl", "a") as f:
            f.write(json.dumps(self.equity_history[-1]) + "\n")

    async def shutdown(self):
        if self.exchange:
            await self.exchange.close()

# ==================== MAIN ENGINE ====================
# ==================== AI ADVISOR (Fable 5) ====================
class AIAdvisor:
    """Uses Claude Fable 5 as a final trade filter and market analyst."""

    MODEL = "claude-fable-5"

    def __init__(self, config: Config):
        self.config = config
        self._client = None
        self.enabled = False
        self.commentary_log: List[Dict] = []

    def connect(self):
        from dotenv import load_dotenv
        load_dotenv()
        key = os.getenv("ANTHROPIC_API_KEY", "")
        if not key or key.startswith("your-"):
            print("[AI] No ANTHROPIC_API_KEY set — AI advisor running in pass-through mode")
            return
        try:
            from anthropic import AsyncAnthropic
            self._client = AsyncAnthropic(api_key=key)
            self.enabled = True
            print(f"[AI] Fable 5 advisor connected (model={self.MODEL})")
        except Exception as e:
            print(f"[AI] Could not init Anthropic client: {e}")

    async def _ask(self, prompt: str, max_tokens: int = 120) -> str:
        if not self.enabled or not self._client:
            return ""
        try:
            response = await asyncio.wait_for(
                self._client.messages.create(
                    model=self.MODEL,
                    max_tokens=max_tokens,
                    messages=[{"role": "user", "content": prompt}],
                ),
                timeout=10.0,
            )
            return response.content[0].text.strip()
        except asyncio.TimeoutError:
            print("[AI] Request timeout")
            return ""
        except Exception as e:
            print(f"[AI] Request failed: {e}")
            return ""

    async def review_signal(
        self, symbol: str, side: str, score: float,
        regime: str, htf_bias: str, divergence: str, candle: str,
        ml_prob: float, rsi: float, adx: float,
        price: float, atr: float, price_vs_vwap: float,
        open_position: bool,
    ) -> Tuple[bool, str]:
        """Ask Fable 5 whether to take the trade. Returns (confirmed, reasoning)."""
        if not self.enabled:
            return True, ""

        prompt = (
            f"You are a quantitative trade risk filter. Review this signal and respond with "
            f"CONFIRM or SKIP on the first line, then one sentence of reasoning.\n\n"
            f"Signal: {side.upper()} {symbol} @ ${price:,.4f}\n"
            f"5m Regime: {regime} | 1h Trend: {htf_bias}\n"
            f"RSI: {rsi:.1f} | ADX: {adx:.1f} | ATR: {atr:.4f}\n"
            f"Price vs VWAP: {price_vs_vwap:+.4f} | ML prob: {ml_prob:.2f}\n"
            f"Divergence: {divergence} | Candle: {candle}\n"
            f"Score: {score:.2f} | Position already open: {open_position}\n\n"
            f"Only CONFIRM if the evidence is genuinely aligned. Be strict."
        )
        text = await self._ask(prompt, max_tokens=120)
        if not text:
            return True, "ai_timeout"
        confirmed = text.upper().startswith("CONFIRM")
        lines = text.splitlines()
        reason = lines[1].strip() if len(lines) > 1 else text[7:].strip()
        return confirmed, reason

    async def market_commentary(
        self, snapshots: List[Dict],
        equity: float, daily_pnl: float, open_positions: int,
    ) -> str:
        """Write a 2-sentence market commentary shown in the dashboard."""
        if not self.enabled:
            return ""
        snap_txt = "\n".join(
            f"  {s['symbol']}: ${s['price']:,.2f} | RSI {s['rsi']:.1f} | "
            f"ADX {s['adx']:.1f} | regime={s['regime']} | htf={s['htf']}"
            for s in snapshots
        )
        prompt = (
            f"You are a quant trading assistant. Write exactly 2 sentences of market commentary "
            f"for this crypto scalping system. Be specific, no fluff.\n\n"
            f"Market snapshot:\n{snap_txt}\n"
            f"Portfolio: equity=${equity:,.2f} | daily PnL=${daily_pnl:+.2f} | open positions={open_positions}"
        )
        text = await self._ask(prompt, max_tokens=160)
        if text:
            ts = datetime.utcnow().strftime("%H:%M")
            entry = {"ts": ts, "text": text}
            self.commentary_log.append(entry)
            if len(self.commentary_log) > 50:
                self.commentary_log = self.commentary_log[-30:]
        return text

    async def post_trade_analysis(
        self, symbol: str, side: str, entry: float, exit_price: float,
        pnl: float, reason: str, bars_held: int,
    ) -> str:
        """One-sentence post-mortem on a closed trade."""
        if not self.enabled:
            return ""
        direction = "profit" if pnl >= 0 else "loss"
        prompt = (
            f"One sentence post-trade analysis for a quant scalping system:\n"
            f"{side.upper()} {symbol}: entry ${entry:.4f} → exit ${exit_price:.4f} "
            f"({direction} ${pnl:+.2f}, closed by {reason}, held ~{bars_held} bars of 5m)"
        )
        return await self._ask(prompt, max_tokens=80)


class QuantEngine:
    def __init__(self):
        self.config = CONFIG
        self.data = DataPipeline()
        self.signal_gen = SignalGenerator(regime_gate=self.config.REGIME_GATE)
        self.risk = RiskManager(self.config)
        self.executor = Executor(self.config, self.risk)
        self.ai = AIAdvisor(self.config)
        self.events = EventsFilter()
        self.analyzer = TradeAnalyzer()
        self.last_signals: Dict[str, str] = {}   # symbol → "long"/"short"/"—"
        self.running = False
        self.detectors: Dict[str, RegimeDetector] = {}  # one per symbol — avoids shared-state race
        self.refit_counters: Dict[str, int] = {}
        self.bar_counters: Dict[str, int] = {}
        self.ml_model = self._load_ml_model()
        self.signal_log: List[Dict] = []  # circular buffer for dashboard feed

    def _load_ml_model(self):
        path = os.path.join(os.path.dirname(__file__), "artifacts", "model_v1.pkl")
        if not os.path.exists(path):
            print("[Engine] No ML model found at artifacts/model_v1.pkl")
            return None
        try:
            with open(path, "rb") as f:
                model = pickle.load(f)
            print("[Engine] ML model loaded from artifacts/model_v1.pkl")
            return model
        except Exception as e:
            print(f"[Engine] Failed to load ML model: {e}")
            return None

    async def run_symbol(self, symbol: str):
        print(f"[Engine] Starting loop for {symbol}")
        while self.running:
            start_t = datetime.utcnow()
            df = self.data.fetch(symbol, period="7d", interval=self.config.TIMEFRAME)
            if df.empty or len(df) < 100:
                await asyncio.sleep(self.config.POLL_INTERVAL)
                continue
            df = self.data.engineer_features(df)
            if len(df) < 80:
                await asyncio.sleep(self.config.POLL_INTERVAL)
                continue

            # StableRegimeHMM handles its own refit schedule internally
            if symbol not in self.detectors:
                self.detectors[symbol] = RegimeDetector(
                    n_regimes=self.config.REGIME_N,
                    refit_every=self.config.REGIME_REFIT_BARS,
                )
            det    = self.detectors[symbol]
            result = det.update(df)
            regime = result["regime"]
            probs  = det.state_probs()   # [confidence] — used by conviction layer
            REGIME_GAUGE.labels(symbol=symbol).set(list(det._hmm.state_names).index(regime)
                                                   if regime in det._hmm.state_names else 0)

            current_price = float(df['Close'].iloc[-1])

            # Increment bars_open counter for open position
            if symbol in self.risk.positions:
                self.risk.positions[symbol].bars_open += 1

            # Breakeven stop
            self.risk.check_breakeven(symbol, current_price)

            # Partial TP: exit 50% at 1×risk, move SL to entry
            partial_pnl = self.risk.check_partial_tp(symbol, current_price)
            if partial_pnl is not None:
                self.executor.paper_balance += partial_pnl
                self.executor._live_equity   = self.executor.paper_balance
                print(f"[PARTIAL TP] {symbol} 50% exit @ {current_price} | PnL: {partial_pnl:.2f}")

            exit_reason = self.risk.check_sl_tp(symbol, current_price)
            if exit_reason:
                pnl = self.risk.close_position(symbol, current_price)
                self.executor.paper_balance += pnl
                self.executor._live_equity   = self.executor.paper_balance
                self.executor._save_positions()
                print(f"[{exit_reason.upper()}] {symbol} closed @ {current_price} | PnL: {pnl:.2f}")

            # Events blackout — skip trading ±30 min around macro releases
            if self.config.EVENTS_FILTER and self.events.is_blackout():
                print(f"[Events] Blackout active — skipping {symbol}")
                await asyncio.sleep(self.config.POLL_INTERVAL)
                continue

            # Higher-timeframe bias
            htf_bias = self.data.get_htf_bias(symbol, self.config.HTF_TIMEFRAME)

            # Divergence + candle pattern on the 5m frame
            divergence = self.data.detect_divergence(df)
            candle     = self.data.detect_candle_pattern(df)

            # Funding rate — run in executor to avoid blocking event loop
            loop = asyncio.get_event_loop()
            funding_rate = await loop.run_in_executor(None, self.data.get_funding_rate, symbol)

            # Support / resistance key levels
            key_levels = self.data.get_key_levels(df)

            # CVD momentum
            cvd_delta = float(df['cvd_delta'].iloc[-1]) if 'cvd_delta' in df.columns else 0.0

            # Squeeze momentum
            sqz_mom = float(df['sqz_mom'].iloc[-1]) if 'sqz_mom' in df.columns else 0.0
            sqz_on  = bool(df['sqz_on'].iloc[-1])  if 'sqz_on'  in df.columns else False

            ml_prob = 0.5
            if self.ml_model is not None:
                try:
                    available = [c for c in ML_FEATURE_COLS if c in df.columns]
                    if len(available) == len(ML_FEATURE_COLS):
                        row = df[ML_FEATURE_COLS].iloc[-1:].values
                        ml_prob = float(self.ml_model.predict_proba(row)[0][1])
                except Exception as e:
                    print(f"[ML] predict failed for {symbol}: {e}")

            signal = self.signal_gen.generate(
                df, regime, probs,
                ml_prob=ml_prob, htf_bias=htf_bias,
                divergence=divergence, candle=candle,
                funding_rate=funding_rate, key_levels=key_levels,
                cvd_delta=cvd_delta, sqz_mom=sqz_mom, sqz_on=sqz_on,
            )

            # Market breadth: do other symbols' last signals agree?
            if signal:
                peers = [v for k, v in self.last_signals.items()
                         if k != symbol and v in ("long", "short")]
                if peers:
                    agree = sum(1 for p in peers if p == signal["side"])
                    if agree == 0:                   # all peers disagree
                        signal["score"] -= 0.10
                    elif agree == len(peers):        # all peers agree
                        signal["score"] += 0.06
                    if signal["score"] < self.signal_gen.threshold:
                        signal = None
            self.last_signals[symbol] = signal["side"] if signal else "—"
            # Gather latest indicator values for AI context
            last = df.iloc[-1]
            rsi_val  = float(last.get('rsi',  50))
            adx_val  = float(last.get('adx',  20))
            atr_val  = float(last.get('atr',  current_price * 0.003))
            vwap_d   = float(last.get('price_vs_vwap', 0))

            ai_decision = "—"
            ai_reason   = ""

            if signal:
                confirmed, ai_reason = await self.ai.review_signal(
                    symbol=symbol, side=signal['side'], score=signal['score'],
                    regime=regime, htf_bias=htf_bias,
                    divergence=divergence, candle=candle,
                    ml_prob=ml_prob, rsi=rsi_val, adx=adx_val,
                    price=current_price, atr=atr_val, price_vs_vwap=vwap_d,
                    open_position=(symbol in self.risk.positions),
                )
                ai_decision = "CONFIRM" if confirmed else "SKIP"
                if not confirmed:
                    print(f"[AI] SKIP {symbol}: {ai_reason}")
                    signal = None

            self.signal_log.append({
                "ts": datetime.utcnow().strftime("%H:%M:%S"),
                "symbol": symbol,
                "regime": regime,
                "htf": htf_bias,
                "div": divergence,
                "candle": candle,
                "ml": round(ml_prob, 2),
                "fr": round(funding_rate * 100, 4),
                "cvd": round(cvd_delta, 0),
                "res": round(key_levels.get("dist_to_resistance", 1.0) * 100, 2) if key_levels else None,
                "sup": round(key_levels.get("dist_to_support", 1.0)    * 100, 2) if key_levels else None,
                "action": signal["side"].upper() if signal else "—",
                "score": signal["score"] if signal else None,
                "ai": ai_decision,
                "ai_reason": ai_reason,
            })
            if len(self.signal_log) > 120:
                self.signal_log = self.signal_log[-60:]
            if signal:
                print(f"[Signal] {symbol} | {regime} | HTF={htf_bias} | {signal['side']} | score={signal['score']} | AI={ai_decision}")
                await self.executor.execute(symbol, signal)

            # Periodic AI market commentary (every REGIME_REFIT_BARS cycles)
            self.bar_counters[symbol] = self.bar_counters.get(symbol, 0) + 1
            if self.bar_counters[symbol] % max(self.config.REGIME_REFIT_BARS, 1) == 0:
                snapshots = []
                for sym in self.config.SYMBOLS:
                    if sym in self.risk.positions or True:
                        try:
                            d = self.data.fetch(sym, period="1d", interval="5m")
                            if not d.empty:
                                d = self.data.engineer_features(d)
                                row = d.iloc[-1]
                                snapshots.append({
                                    "symbol": sym,
                                    "price": float(d['Close'].iloc[-1]),
                                    "rsi": float(row.get('rsi', 50)),
                                    "adx": float(row.get('adx', 20)),
                                    "regime": regime if sym == symbol else "unknown",
                                    "htf": htf_bias if sym == symbol else "—",
                                })
                        except Exception:
                            pass
                if snapshots:
                    commentary = await self.ai.market_commentary(
                        snapshots,
                        equity=self.executor.get_equity(),
                        daily_pnl=self.risk.daily_pnl,
                        open_positions=len(self.risk.positions),
                    )
                    if commentary:
                        print(f"[AI Commentary] {commentary}")

            await self.executor.heartbeat()
            latency = (datetime.utcnow() - start_t).total_seconds()
            LATENCY_HIST.observe(latency)
            await asyncio.sleep(self.config.POLL_INTERVAL)

    async def _auto_retrain(self):
        """Retrain ML model on a rolling schedule. Only hot-swaps if new model
        beats current model AUC on a shared holdout AND exceeds MIN_AUC floor."""
        MIN_AUC = 0.56
        await asyncio.sleep(self.config.RETRAIN_INTERVAL_HOURS * 3600)
        while self.running:
            print("[Engine] Scheduled model retrain starting...")
            try:
                from sklearn.metrics import roc_auc_score
                from sklearn.model_selection import train_test_split
                loop = asyncio.get_event_loop()
                from models.train_model import build_dataset, train
                X, y = await loop.run_in_executor(None, build_dataset)
                # Hold out last 20% as a shared evaluation window
                split = int(len(X) * 0.80)
                X_train, X_hold = X[:split], X[split:]
                y_train, y_hold = y[:split], y[split:]
                new_model = await loop.run_in_executor(None, train, X_train, y_train)
                new_auc   = roc_auc_score(y_hold, new_model.predict_proba(X_hold)[:, 1])
                cur_auc   = 0.0
                if self.ml_model is not None:
                    try:
                        cur_auc = roc_auc_score(y_hold, self.ml_model.predict_proba(X_hold)[:, 1])
                    except Exception:
                        cur_auc = 0.0
                if new_auc >= MIN_AUC and new_auc >= cur_auc:
                    path = os.path.join(os.path.dirname(__file__), "artifacts", "model_v1.pkl")
                    with open(path, "wb") as f:
                        pickle.dump(new_model, f)
                    self.ml_model = new_model
                    print(f"[Engine] Model hot-swapped: new AUC={new_auc:.4f} > current={cur_auc:.4f}")
                else:
                    print(f"[Engine] Retrain rejected: new AUC={new_auc:.4f} (floor={MIN_AUC}, current={cur_auc:.4f}) — keeping old model")
            except Exception as e:
                print(f"[Engine] Auto-retrain failed: {e}")
            await asyncio.sleep(self.config.RETRAIN_INTERVAL_HOURS * 3600)

    async def _refresh_events(self):
        """Refresh macro event calendar every 6 hours."""
        while self.running:
            await self.events.refresh()
            await asyncio.sleep(3600 * 6)

    async def _daily_reset(self):
        while self.running:
            now = datetime.utcnow()
            next_midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            await asyncio.sleep((next_midnight - now).total_seconds())
            self.risk.reset_daily()
            print(f"[Engine] Daily reset — equity baseline: {self.executor.get_equity():.2f}")

    async def run(self):
        self.running = True
        self.ai.connect()
        await self.executor.connect()
        start_http_server(9090)
        print("[Engine] Prometheus metrics on :9090")
        tasks = (
            [asyncio.create_task(self.run_symbol(s)) for s in self.config.SYMBOLS]
            + [asyncio.create_task(self._daily_reset())]
            + [asyncio.create_task(self._auto_retrain())]
            + [asyncio.create_task(self._refresh_events())]
        )
        try:
            await asyncio.gather(*tasks)
        except asyncio.CancelledError:
            print("[Engine] Shutting down...")
        finally:
            self.running = False
            await self.executor.shutdown()

    def get_status(self) -> Dict:
        return {
            "running": self.running,
            "mode": self.config.MODE,
            "venue": self.config.VENUE,
            "enable_trading": self.config.ENABLE_TRADING,
            "research_parked": self.config.RESEARCH_PARKED,
            "confirm_live_trading": self.config.CONFIRM_LIVE_TRADING,
            "symbols": self.config.SYMBOLS,
            "risk": self.risk.get_status(),
            "equity": self.executor.get_equity(),
            "events_blackout": self.events.is_blackout(),
            "ai_enabled": self.ai.enabled,
            "analytics": self.analyzer.analyze(self.risk.trade_log),
            "positions": [
                {
                    "symbol": p.symbol, "side": p.side, "qty": p.qty,
                    "entry": p.entry_price, "stop_loss": p.stop_loss, "take_profit": p.take_profit,
                    "bars_open": p.bars_open, "partial_done": p.partial_done,
                }
                for p in self.risk.positions.values()
            ]
        }
