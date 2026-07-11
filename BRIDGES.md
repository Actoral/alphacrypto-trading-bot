# TradingView + MetaTrader bridges

**Rails only.** H1–H4 are falsified. Bridges do not create edge — they move signals into paper/live execution under the same arming locks as `quant_engine`.

## Security

Set a shared secret (required — empty token **rejects** all webhooks):

```bash
# .env
BRIDGE_TOKEN=long-random-string-here
```

Or in `config/config.yaml`:

```yaml
bridges:
  enabled: true
  token: "long-random-string-here"   # prefer env BRIDGE_TOKEN
```

## TradingView

### 1. Start the cockpit (webhook host)

```bash
python app.py
# listens http://127.0.0.1:8083
```

For TradingView cloud alerts you need a **public HTTPS URL** (ngrok, cloudflared, reverse proxy):

```bash
# example
ngrok http 8083
# use https://xxxx.ngrok.io/api/tv/webhook
```

### 2. Alert message (JSON)

TradingView → Alert → Webhook URL → paste:

`https://YOUR_HOST/api/tv/webhook`

Message body:

```json
{
  "token": "YOUR_BRIDGE_TOKEN",
  "symbol": "{{ticker}}",
  "action": "{{strategy.order.action}}",
  "price": {{close}},
  "strategy": "tv_strategy_name"
}
```

`action`: `buy` / `sell` (or `long` / `short`). Spot engine: **sell closes long**.

### 3. Test locally

```bash
curl -s -X POST http://127.0.0.1:8083/api/tv/webhook \
  -H 'Content-Type: application/json' \
  -d '{"token":"YOUR_BRIDGE_TOKEN","symbol":"BTCUSD","action":"buy","price":64000}'
```

Logs: `data/bridge_signals.jsonl`

---

## MetaTrader 5

Official `MetaTrader5` Python package is **Windows-only**. On macOS/Linux use the **HTTP poll EA**.

### 1. Enable WebRequest in MT5

`Tools → Options → Expert Advisors`  
☑ Allow WebRequest for listed URL  
Add: `http://127.0.0.1:8083` (or your host)

### 2. Install EA

Copy:

`bridges/metatrader/AlphaCryptoBridge.mq5`

→ MT5 `MQL5/Experts/` → compile → attach to chart.

Inputs:

| Input | Value |
|-------|--------|
| BridgeUrl | `http://127.0.0.1:8083` |
| BridgeToken | same as `BRIDGE_TOKEN` |
| ExecuteTrades | `false` until you trust the path |
| LotSize | broker-dependent |

### 3. API (EA already uses these)

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/mt/signals/pending?token=...` | Pending signals |
| POST | `/api/mt/signals/ack` | `{"token","id","status"}` |
| POST | `/api/mt/webhook` | MT/EA → engine (same schema as TV) |

### 4. Flow

```
TradingView ──webhook──► app.py ──► Executor (paper/live)
                              └──► MT queue ──poll──► EA ──► MT broker
```

Or: MT strategy posts to `/api/mt/webhook` → Executor.

---

## Config

```yaml
bridges:
  enabled: true
  token: ""   # prefer BRIDGE_TOKEN env
  tradingview:
    enabled: true
  metatrader:
    enabled: true
    queue_outbound: true   # TV/engine signals also go to MT queue
```

## Fills still respect

| Mode | Condition |
|------|-----------|
| Paper | `mode: paper` + `trading.enable_paper: true` |
| Live | `mode: live` + keys + `enable_trading` + `confirm_live_trading` + unpark |

## Caveats

1. **TV webhook → fill is not the same path as historical bars in a Pine backtest.** Expectation mismatch is common.
2. **MT crypto is usually CFDs** with spreads often > the 28 bps that already killed H1–H3.
3. **No validated strategy** in this repo — bridges are optional rails.
4. EA JSON parser is minimal; production teams should swap in a proper MQL JSON lib.
