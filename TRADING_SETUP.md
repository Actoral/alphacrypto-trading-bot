# Trading setup — what's ready vs what's missing

**H1–H4 are falsified.** This page is about **wiring**, not edge.

## Ready now (paper)

| Item | Status |
|------|--------|
| Engine + risk + SL/TP software | Yes |
| Paper fills (`trading.enable_paper: true`) | Yes (default) |
| Market data (yfinance) | Yes |
| ML model artifact | Yes |
| Dashboard / main | Yes |
| Position persistence | Yes |
| Readiness script | `python trade_readiness.py` |

```bash
python trade_readiness.py
python trade_readiness.py --paper-smoke
python main.py          # paper loop; fills if enable_paper true
# or: python app.py
```

## Missing for **live** money (your machine today)

| Item | Status | Action |
|------|--------|--------|
| Coinbase Advanced API keys | **Missing** | Add `COINBASE_API_KEY` + `COINBASE_API_SECRET` to `.env` |
| Binance keys | Placeholder only | Don't rely on them |
| Binance from this IP | **GEO-BLOCKED (451)** | Use `trading.venue: coinbase` |
| `enable_trading` | false | Set `true` only for live |
| `mode` | paper | Set `live` for real orders |
| `confirm_live_trading` | false | Second lock → `true` |
| `research_parked` | true | Blocks live until you unpark |

### Minimal live config (after keys)

```yaml
mode: live
enable_trading: true
research_parked: false   # only if you accept risk / new edge
trading:
  venue: coinbase
  enable_paper: true
  confirm_live_trading: true
  allow_live_while_parked: false
```

```bash
cp .env.example .env   # if needed
# edit .env with Coinbase Advanced credentials
python trade_readiness.py   # want live_ready: true
python main.py
```

## Still not exchange-native (know this)

| Gap | Reality |
|-----|---------|
| Exchange stop-loss / OCO | **Software-only** SL/TP in the engine loop. If process dies, live position is unprotected. |
| Futures / shorts | Spot long (+ sell to exit). No futures shorts path armed. |
| Validated strategy | None. Do not confuse paper fills with edge. |

## Arming matrix

| Goal | mode | enable_paper | enable_trading | confirm_live | parked |
|------|------|--------------|----------------|--------------|--------|
| Signals only | paper | false | false | false | true |
| Paper trade | paper | **true** | * | false | true |
| Live trade | **live** | * | **true** | **true** | **false** |

\* don't care
