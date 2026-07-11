import asyncio
import json
import os
import threading
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request, Header, Query
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

try:
    from quant_engine import QuantEngine, CONFIG
    engine = QuantEngine()
    ENGINE_OK = True
except Exception as _engine_err:
    engine = None
    CONFIG = None
    ENGINE_OK = False
    _ENGINE_IMPORT_ERROR = str(_engine_err)

ROOT = os.path.dirname(os.path.abspath(__file__))
MARKET_STATE_PATH = os.path.join(ROOT, "data", "market_state.json")
BLOT_PATH = os.path.join(ROOT, "data", "paper_blotter.jsonl")
JOURNAL_LATEST = os.path.join(ROOT, "logs", "journal_latest.md")


def _run_engine():
    if engine is None:
        return
    asyncio.run(engine.run())

@asynccontextmanager
async def lifespan(app: FastAPI):
    if engine is not None:
        t = threading.Thread(target=_run_engine, daemon=True)
        t.start()
    yield
    if engine is not None:
        engine.running = False

app = FastAPI(title="AlphaSignals", lifespan=lifespan)

_DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>AlphaSignals — Trading Cockpit</title>
<style>
*{box-sizing:border-box;margin:0;padding:0}
html,body{width:100vw;height:100vh;overflow:hidden;background:#07070f;font-family:'Courier New',monospace}

/* ── TRAIN SHELL ── */
.train{display:flex;flex-direction:column;height:100vh;width:100vw}

/* ── CEILING ── */
.ceiling{
  height:44px;flex-shrink:0;
  background:linear-gradient(180deg,#131320 0%,#0b0b18 100%);
  border-bottom:2px solid #22223a;
  display:flex;align-items:center;justify-content:space-between;
  padding:0 24px;position:relative;overflow:hidden;
}
.ceiling-lights{
  position:absolute;top:10px;left:80px;right:80px;height:3px;
  background:repeating-linear-gradient(90deg,
    rgba(0,217,233,.9) 0,rgba(0,217,233,.9) 18px,
    rgba(0,217,233,.06) 18px,rgba(0,217,233,.06) 28px);
  filter:blur(1px);
}
.ceiling-title{color:#00d9e9;font-size:.8rem;letter-spacing:5px;text-transform:uppercase;font-weight:bold;z-index:1}
.park-banner{
  flex-shrink:0;height:28px;display:flex;align-items:center;justify-content:center;
  background:linear-gradient(90deg,#2a1500,#3a2000,#2a1500);
  border-bottom:1px solid #664400;color:#ffb300;font-size:.62rem;letter-spacing:2px;
  text-transform:uppercase;font-weight:bold;
}
.ms-grid{display:grid;grid-template-columns:1fr 1fr;gap:6px;padding:6px;font-size:.55rem}
.ms-card{border:1px solid #1e1e30;border-radius:4px;padding:6px 8px;background:#0a0a12}
.ms-sym{color:#00d9e9;letter-spacing:2px;margin-bottom:4px}
.ms-row{display:flex;justify-content:space-between;gap:8px;color:#666;padding:1px 0}
.ms-row b{color:#ccc;font-weight:normal}
.ms-err{color:#ff1744}
.ceiling-right{display:flex;gap:20px;z-index:1}
.ceiling-stat{text-align:right}
.ceiling-stat-label{font-size:.5rem;color:#2a2a4a;letter-spacing:2px;text-transform:uppercase}
.ceiling-stat-value{font-size:.75rem;font-weight:bold}

/* ── CABIN (WINDOWS + MONITORS) ── */
.cabin{flex:1;display:flex;overflow:hidden;min-height:0}

/* ── WINDOWS ── */
.window-col{
  width:220px;flex-shrink:0;
  background:#0a0a14;
  display:flex;flex-direction:column;
  padding:14px 10px;gap:10px;
}
.window-col.right{border-left:2px solid #16162a}
.window-col.left{border-right:2px solid #16162a}
.window-pane{
  flex:1;border-radius:18px;overflow:hidden;position:relative;
  border:5px solid #1e1e30;
  box-shadow:inset 0 0 30px rgba(0,0,0,.9),0 0 10px rgba(0,217,233,.05);
}
/* rain streak overlay */
.window-pane::after{
  content:'';position:absolute;inset:0;pointer-events:none;z-index:10;
  background:repeating-linear-gradient(
    175deg,
    transparent 0,transparent 6px,
    rgba(100,160,255,.03) 6px,rgba(100,160,255,.03) 7px
  );
}
/* reflection glint */
.window-pane::before{
  content:'';position:absolute;inset:0;pointer-events:none;z-index:11;
  background:linear-gradient(130deg,rgba(255,255,255,.04) 0%,transparent 55%);
}
.window-pane canvas{width:100%;height:100%;display:block}
.window-label{
  text-align:center;font-size:.5rem;letter-spacing:2px;
  color:#1a1a2a;text-transform:uppercase;
}

/* ── MONITORS GRID ── */
.monitors{flex:1;display:grid;grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr;gap:10px;padding:12px;min-width:0}

.monitor{
  display:flex;flex-direction:column;overflow:hidden;
  border-radius:6px;border:2px solid #1e1e30;position:relative;
}
/* scanlines */
.monitor::after{
  content:'';position:absolute;inset:0;pointer-events:none;z-index:20;
  background:repeating-linear-gradient(0deg,transparent,transparent 3px,rgba(0,0,0,.07) 3px,rgba(0,0,0,.07) 4px);
}

.mon-hdr{
  display:flex;justify-content:space-between;align-items:center;
  padding:5px 10px;font-size:.58rem;letter-spacing:3px;text-transform:uppercase;
  border-bottom:1px solid;flex-shrink:0;
}
.mon-dot{width:6px;height:6px;border-radius:50%;animation:blink-dot 2s ease-in-out infinite}
@keyframes blink-dot{0%,100%{opacity:1}50%{opacity:.2}}

.mon-body{flex:1;padding:8px 10px;overflow:hidden;position:relative}

/* themes */
.m-equity{background:#000a00;border-color:#003300}
.m-equity .mon-hdr{color:#00ff41;background:#001200;border-color:#003300}
.m-equity .mon-dot{background:#00ff41;box-shadow:0 0 4px #00ff41}

.m-pos{background:#00080a;border-color:#003040}
.m-pos .mon-hdr{color:#00d9e9;background:#001018;border-color:#003040}
.m-pos .mon-dot{background:#00d9e9;box-shadow:0 0 4px #00d9e9}

.m-sig{background:#0a0800;border-color:#302000}
.m-sig .mon-hdr{color:#ffb300;background:#180e00;border-color:#302000}
.m-sig .mon-dot{background:#ffb300;box-shadow:0 0 4px #ffb300}

.m-trades{background:#0a0008;border-color:#300020}
.m-trades .mon-hdr{color:#ff4081;background:#180010;border-color:#300020}
.m-trades .mon-dot{background:#ff4081;box-shadow:0 0 4px #ff4081}

/* ── EQUITY MONITOR ── */
.eq-row{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:6px;flex-shrink:0}
.eq-card{background:#010f01;border:1px solid #002200;border-radius:3px;padding:5px 7px}
.eq-card-lbl{font-size:.5rem;color:#1a3a1a;letter-spacing:2px;text-transform:uppercase}
.eq-card-val{font-size:.95rem;font-weight:bold;margin-top:1px}
#equity-canvas{width:100%;display:block;min-height:0}

/* ── POSITIONS MONITOR ── */
.pos-card{border:1px solid #003040;border-radius:4px;padding:6px 8px;margin-bottom:6px;background:#000d10}
.pos-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:3px}
.pos-sym{font-size:.85rem;font-weight:bold;color:#00d9e9}
.pos-badge{font-size:.6rem;padding:1px 6px;border-radius:2px;font-weight:bold}
.pos-badge.long{background:#002a12;color:#00ff41;border:1px solid #00ff4130}
.pos-badge.short{background:#2a0008;color:#ff1744;border:1px solid #ff174430}
.pos-grid{display:grid;grid-template-columns:1fr 1fr 1fr;gap:2px}
.pos-cell{font-size:.58rem}
.pos-cell-lbl{color:#1a3a4a;letter-spacing:1px;text-transform:uppercase}
.pos-cell-val{color:#aaa;margin-top:1px}
.pos-bar-wrap{height:3px;background:#001820;border-radius:2px;margin-top:5px;overflow:hidden}
.pos-bar{height:100%;border-radius:2px;background:linear-gradient(90deg,#ff1744,#00d9e9,#00ff41);transition:width .6s}
.pos-empty{color:#1a3a4a;font-size:.7rem;padding:16px 0;text-align:center}

/* ── SIGNAL LOG ── */
.sig-log{height:100%;overflow:hidden;display:flex;flex-direction:column;gap:2px}
.sig-line{
  font-size:.6rem;padding:3px 4px;border-bottom:1px solid #180e00;
  display:grid;grid-template-columns:52px 56px 1fr 40px 50px;gap:4px;align-items:center;
  white-space:nowrap;overflow:hidden;
}
.sig-line.hdr{color:#302000;font-size:.5rem;letter-spacing:1px}
.sig-act-long{color:#00ff41;font-weight:bold}
.sig-act-short{color:#ff1744;font-weight:bold}
.sig-act-none{color:#302000}
.sig-regime{color:#776040;font-size:.55rem;overflow:hidden;text-overflow:ellipsis}
.sig-score{color:#ffb300}
.sig-ml{color:#554020}
.ai-confirm{color:#00e676;font-size:.5rem;font-weight:bold}
.ai-skip{color:#ff6d00;font-size:.5rem;font-weight:bold}
.ai-neutral{color:#302000;font-size:.5rem}
/* AI ticker bar */
#ai-ticker{position:fixed;bottom:0;left:0;right:0;height:22px;background:#060300;
  border-top:1px solid #2a1800;overflow:hidden;z-index:100;display:flex;align-items:center}
#ai-ticker-inner{white-space:nowrap;font-family:monospace;font-size:.58rem;color:#ff8c00;
  animation:ticker-scroll 60s linear infinite}
@keyframes ticker-scroll{0%{transform:translateX(100vw)}100%{transform:translateX(-100%)}}

/* ── TRADES MONITOR ── */
.tr-hdr{display:grid;grid-template-columns:56px 36px 1fr 1fr 56px;gap:4px;font-size:.5rem;color:#400028;letter-spacing:1px;padding:2px 0 4px;border-bottom:1px solid #200015}
.tr-row{display:grid;grid-template-columns:56px 36px 1fr 1fr 56px;gap:4px;font-size:.6rem;padding:3px 0;border-bottom:1px solid #120008;align-items:center}
.tr-sym{color:#cc2060}
.tr-entry{color:#664455}
.tr-exit{color:#664455}
.tr-pnl-pos{color:#00ff41;font-weight:bold}
.tr-pnl-neg{color:#ff1744;font-weight:bold}
.tr-badge.long{color:#00ff41;font-size:.55rem}
.tr-badge.short{color:#ff1744;font-size:.55rem}
.tr-empty{color:#300020;font-size:.7rem;padding:16px 0;text-align:center}

/* ── BOTTOM DASHBOARD BAR ── */
.dash{
  height:52px;flex-shrink:0;
  background:linear-gradient(0deg,#080810 0%,#0f0f1e 100%);
  border-top:2px solid #1e1e30;
  display:flex;align-items:center;padding:0 16px;gap:0;overflow:hidden;
}
.dash-sep{width:1px;height:32px;background:#1e1e30;margin:0 14px;flex-shrink:0}

.dash-block{display:flex;flex-direction:column;align-items:center;gap:1px;flex-shrink:0}
.dash-lbl{font-size:.48rem;color:#1e1e3a;letter-spacing:2px;text-transform:uppercase}
.dash-val{font-size:.78rem;font-weight:bold}

/* speed bars */
.spd-bars{display:flex;align-items:flex-end;gap:2px;height:20px}
.spd-bar{width:4px;border-radius:1px;background:#00ff41;transition:height .3s}

/* ticker tape */
.ticker-wrap{flex:1;overflow:hidden;position:relative;height:100%;display:flex;align-items:center}
.ticker-wrap::before{content:'';position:absolute;left:0;top:0;bottom:0;width:20px;background:linear-gradient(90deg,#080810,transparent);z-index:2}
.ticker-wrap::after{content:'';position:absolute;right:0;top:0;bottom:0;width:20px;background:linear-gradient(-90deg,#080810,transparent);z-index:2}
.ticker{display:flex;gap:36px;white-space:nowrap;will-change:transform}
.t-item{display:flex;gap:8px;font-size:.7rem;align-items:center}
.t-sym{color:#2a2a4a;letter-spacing:1px}
.t-val{font-weight:bold}

/* utils */
.green{color:#00ff41}.cyan{color:#00d9e9}.amber{color:#ffb300}.red{color:#ff1744}.pink{color:#ff4081}.dim{color:#333}
@keyframes blink{50%{opacity:0}}
.blink{animation:blink 1s step-end infinite}
</style>
</head>
<body>
<div class="train">

  <!-- CEILING -->
  <div class="ceiling">
    <div class="ceiling-lights"></div>
    <div class="ceiling-title">&#9632; AlphaSignals Cockpit</div>
    <div class="ceiling-right">
      <div class="ceiling-stat">
        <div class="ceiling-stat-label">Equity</div>
        <div class="ceiling-stat-value green" id="hdr-equity">—</div>
      </div>
      <div class="ceiling-stat">
        <div class="ceiling-stat-label">Daily P&amp;L</div>
        <div class="ceiling-stat-value" id="hdr-pnl">—</div>
      </div>
      <div class="ceiling-stat">
        <div class="ceiling-stat-label">UTC</div>
        <div class="ceiling-stat-value cyan" id="hdr-time">—</div>
      </div>
    </div>
  </div>
  <div class="park-banner" id="park-banner">
    RESEARCH PARKED — no validated edge · monitors only · see RESEARCH_MEMO.md
  </div>

  <!-- CABIN -->
  <div class="cabin">

    <!-- LEFT WINDOW -->
    <div class="window-col left">
      <div class="window-pane"><canvas id="wnd-left"></canvas></div>
      <div class="window-label">Window A</div>
      <div class="window-pane"><canvas id="wnd-left2"></canvas></div>
      <div class="window-label">Window B</div>
    </div>

    <!-- MONITORS 2×2 -->
    <div class="monitors">

      <!-- EQUITY -->
      <div class="monitor m-equity">
        <div class="mon-hdr">
          <span>&#9655; Equity Curve</span>
          <div style="display:flex;align-items:center;gap:6px">
            <span id="eq-mode" style="font-size:.5rem;letter-spacing:2px;color:#1a3a1a">PAPER</span>
            <div class="mon-dot"></div>
          </div>
        </div>
        <div class="mon-body" style="display:flex;flex-direction:column">
          <div class="eq-row">
            <div class="eq-card">
              <div class="eq-card-lbl">Equity</div>
              <div class="eq-card-val green" id="eq-equity">$—</div>
            </div>
            <div class="eq-card">
              <div class="eq-card-lbl">Daily P&amp;L</div>
              <div class="eq-card-val" id="eq-pnl">$—</div>
            </div>
            <div class="eq-card">
              <div class="eq-card-lbl">Positions</div>
              <div class="eq-card-val cyan" id="eq-pos">—</div>
            </div>
            <div class="eq-card">
              <div class="eq-card-lbl">Trades</div>
              <div class="eq-card-val amber" id="eq-trades">—</div>
            </div>
          </div>
          <div id="eq-analytics" style="font-size:.52rem;padding:2px 6px 3px;color:#443300;letter-spacing:.5px;min-height:14px"></div>
          <div id="eq-events" style="font-size:.48rem;padding:0 6px 2px;letter-spacing:.5px;color:#444"></div>
          <canvas id="equity-canvas" style="flex:1;min-height:0"></canvas>
        </div>
      </div>

      <!-- POSITIONS -->
      <div class="monitor m-pos">
        <div class="mon-hdr">
          <span>&#9632; Open Positions</span>
          <div class="mon-dot"></div>
        </div>
        <div class="mon-body" id="pos-body">
          <div class="pos-empty dim">No open positions</div>
        </div>
      </div>

      <!-- MARKET STATE (non-alpha) -->
      <div class="monitor m-sig">
        <div class="mon-hdr">
          <span>&#9670; Market State</span>
          <div style="display:flex;align-items:center;gap:6px">
            <span id="ms-age" style="font-size:.48rem;color:#554020;letter-spacing:1px">—</span>
            <div class="mon-dot"></div>
          </div>
        </div>
        <div class="mon-body" style="overflow:auto">
          <div id="ms-body" class="ms-grid">
            <div class="pos-empty dim">Run: python market_state.py</div>
          </div>
          <div id="ms-disclaimer" style="font-size:.48rem;color:#443300;padding:4px 8px;letter-spacing:.5px">
            INFORMATIONAL ONLY — not a trade signal
          </div>
        </div>
      </div>

      <!-- PAPER BLOTTER (manual only) -->
      <div class="monitor m-trades">
        <div class="mon-hdr">
          <span>&#9830; Paper Blotter</span>
          <div style="display:flex;align-items:center;gap:6px">
            <span style="font-size:.45rem;color:#554020;letter-spacing:1px">MANUAL ONLY</span>
            <div class="mon-dot"></div>
          </div>
        </div>
        <div class="mon-body">
          <div class="tr-hdr" style="grid-template-columns:52px 40px 48px 1fr 70px">
            <span>Time</span><span>Sym</span><span>Side</span><span>Note</span><span>Reason</span>
          </div>
          <div id="trades-body">
            <div class="tr-empty">No blotter rows — python paper_blotter.py add ...</div>
          </div>
          <div id="journal-link" style="font-size:.48rem;color:#443300;padding:4px 8px;letter-spacing:.5px">
            Journal: run python export_journal.py
          </div>
        </div>
      </div>

    </div><!-- /monitors -->

    <!-- RIGHT WINDOW -->
    <div class="window-col right">
      <div class="window-pane"><canvas id="wnd-right"></canvas></div>
      <div class="window-label">Window C</div>
      <div class="window-pane"><canvas id="wnd-right2"></canvas></div>
      <div class="window-label">Window D</div>
    </div>

  </div><!-- /cabin -->

  <!-- DASHBOARD BAR -->
  <div class="dash">
    <div class="dash-block">
      <div class="dash-lbl">Speed</div>
      <div class="spd-bars" id="spd-bars"></div>
    </div>
    <div class="dash-sep"></div>
    <div class="dash-block">
      <div class="dash-lbl">km/h</div>
      <div class="dash-val green" id="spd-val">—</div>
    </div>
    <div class="dash-sep"></div>
    <div class="dash-block">
      <div class="dash-lbl">Status</div>
      <div class="dash-val cyan blink" id="dash-status">LIVE</div>
    </div>
    <div class="dash-sep"></div>
    <div class="dash-block">
      <div class="dash-lbl">Circuit</div>
      <div class="dash-val" id="dash-circuit">OK</div>
    </div>
    <div class="dash-sep"></div>
    <div class="ticker-wrap">
      <div class="ticker" id="ticker"></div>
    </div>
  </div>

</div><!-- /train -->

<script>
// ═══════════════════════════════════════════════════
//  SCENERY ENGINE — canvas-based parallax night scene
// ═══════════════════════════════════════════════════
class Scenery {
  constructor(canvas) {
    this.cv = canvas;
    this.cx = canvas.getContext('2d');
    this.off = Math.random() * 1000;
    this.stars = Array.from({length:70}, () => ({
      x: Math.random(), y: Math.random() * 0.38,
      r: Math.random() * 1.3 + 0.3,
      twinkle: Math.random() * Math.PI * 2
    }));
    this.mountains = this._genMountains();
    this.hills     = this._genHills();
    this.trees     = this._genTrees(55);
    this.cityLights = Array.from({length:18}, () => ({
      x: Math.random(), col: Math.random() > .5 ? [255,160,40] : [80,180,255],
      blink: Math.random() * Math.PI * 2
    }));
  }

  _genMountains() {
    const m = [];
    for (let x = 0; x < 2.5; x += .12)
      m.push({ x, h: .18 + Math.random() * .22, w: .09 + Math.random() * .05 });
    return m;
  }

  _genHills() {
    const h = [];
    for (let x = 0; x < 2.5; x += .08)
      h.push({ x, h: .08 + Math.random() * .1, w: .12 + Math.random() * .08 });
    return h;
  }

  _genTrees(n) {
    return Array.from({length:n}, (_, i) => ({
      x: i / n, h: .13 + Math.random() * .16,
      w: .018 + Math.random() * .012,
      shade: Math.random() > .5
    }));
  }

  draw(trainSpeed) {
    const cv = this.cv, cx = this.cx;
    const W = cv.width, H = cv.height;
    const t = Date.now() * .001;

    this.off += trainSpeed * 0.00018;

    const horzY = H * 0.60;

    // Sky
    const sky = cx.createLinearGradient(0,0,0,horzY);
    sky.addColorStop(0, '#01010d');
    sky.addColorStop(1, '#05051a');
    cx.fillStyle = sky;
    cx.fillRect(0, 0, W, horzY);

    // Stars
    this.stars.forEach(s => {
      const tw = .6 + .4 * Math.sin(t * .8 + s.twinkle);
      cx.globalAlpha = tw * .85;
      cx.fillStyle = '#fff';
      cx.beginPath();
      cx.arc(s.x * W, s.y * H, s.r, 0, Math.PI * 2);
      cx.fill();
    });
    cx.globalAlpha = 1;

    // Moon
    cx.fillStyle = 'rgba(240,240,200,.92)';
    cx.beginPath(); cx.arc(W * .75, H * .1, 11, 0, Math.PI * 2); cx.fill();
    cx.fillStyle = 'rgba(240,240,200,.12)';
    cx.beginPath(); cx.arc(W * .75, H * .1, 18, 0, Math.PI * 2); cx.fill();

    // Distant city glow
    const cg = cx.createRadialGradient(W*.5, horzY, 0, W*.5, horzY, W*.55);
    cg.addColorStop(0, 'rgba(255,100,20,.12)');
    cg.addColorStop(1, 'rgba(0,0,0,0)');
    cx.fillStyle = cg;
    cx.fillRect(0, horzY - 25, W, 50);

    // City lights on horizon
    const lOff = (this.off * 0.08) % 1;
    this.cityLights.forEach(l => {
      const lx = ((l.x - lOff + 2) % 1) * W;
      const bl = .4 + .6 * Math.sin(t * .5 + l.blink);
      cx.fillStyle = `rgba(${l.col[0]},${l.col[1]},${l.col[2]},${bl})`;
      cx.fillRect(lx, horzY - 3 + Math.sin(l.blink) * 2, 2, 2);
    });

    // Mountains (slow)
    const mOff = (this.off * .12) % 1;
    cx.fillStyle = '#08082a';
    cx.beginPath();
    cx.moveTo(0, horzY);
    this.mountains.forEach(m => {
      const mx = ((m.x - mOff + 2) % 1) * W;
      const my = horzY - m.h * H;
      cx.lineTo(mx - m.w * W * .5, horzY);
      cx.lineTo(mx, my);
      cx.lineTo(mx + m.w * W * .5, horzY);
    });
    cx.lineTo(W, horzY);
    cx.lineTo(W, horzY + 2);
    cx.lineTo(0, horzY + 2);
    cx.closePath();
    cx.fill();

    // Hills (medium)
    const hillOff = (this.off * .35) % 1;
    cx.fillStyle = '#050f05';
    cx.beginPath();
    cx.moveTo(0, horzY);
    this.hills.forEach(h => {
      const hx = ((h.x - hillOff + 2) % 1) * W;
      const hy = horzY - h.h * H;
      const hw = h.w * W;
      cx.moveTo(hx - hw, horzY);
      cx.bezierCurveTo(hx - hw * .5, hy, hx + hw * .5, hy, hx + hw, horzY);
    });
    cx.lineTo(W, horzY);
    cx.lineTo(W, horzY + 2);
    cx.lineTo(0, horzY + 2);
    cx.fill();

    // Ground
    const gnd = cx.createLinearGradient(0, horzY, 0, H);
    gnd.addColorStop(0, '#030308');
    gnd.addColorStop(1, '#020205');
    cx.fillStyle = gnd;
    cx.fillRect(0, horzY, W, H - horzY);

    // Trees (fast)
    const tOff = (this.off * .9) % 1;
    this.trees.forEach(tr => {
      const tx = ((tr.x - tOff + 2) % 1) * W;
      const th = tr.h * H;
      const tw = tr.w * W;
      const ty = horzY - th;
      // trunk
      cx.fillStyle = '#020602';
      cx.fillRect(tx - tw * .12, ty + th * .62, tw * .24, th * .38);
      // canopy layers
      const c1 = tr.shade ? '#061206' : '#091a09';
      const c2 = tr.shade ? '#091a09' : '#0c220c';
      cx.fillStyle = c1;
      cx.beginPath();
      cx.moveTo(tx, ty);
      cx.lineTo(tx - tw * .52, ty + th * .6);
      cx.lineTo(tx + tw * .52, ty + th * .6);
      cx.closePath(); cx.fill();
      cx.fillStyle = c2;
      cx.beginPath();
      cx.moveTo(tx, ty + th * .18);
      cx.lineTo(tx - tw * .62, ty + th * .82);
      cx.lineTo(tx + tw * .62, ty + th * .82);
      cx.closePath(); cx.fill();
    });

    // Fence posts (very close, motion blur)
    const fOff = (this.off * 4.5) % 1;
    for (let i = 0; i < 10; i++) {
      const fx = ((i / 10 - fOff + 2) % 1) * W;
      cx.fillStyle = 'rgba(0,0,0,.85)';
      cx.fillRect(fx - 1.5, horzY + 6, 3, H - horzY - 6);
      // cross wire
      cx.fillStyle = 'rgba(20,20,30,.5)';
      cx.fillRect(fx - 8, horzY + 16, 16, 1);
    }

    // Track rails
    cx.strokeStyle = 'rgba(40,40,70,.7)';
    cx.lineWidth = 1.5;
    cx.beginPath(); cx.moveTo(W*.37, H); cx.lineTo(W*.475, horzY); cx.stroke();
    cx.beginPath(); cx.moveTo(W*.63, H); cx.lineTo(W*.525, horzY); cx.stroke();

    // Track ties (scrolling)
    const tiOff = (this.off * 6) % 1;
    for (let i = 0; i < 9; i++) {
      const tf = ((i / 9 - tiOff + 2) % 1);
      const ty2 = horzY + tf * (H - horzY);
      const tw2 = tf * W * .32;
      cx.strokeStyle = `rgba(35,35,55,${tf * .9})`;
      cx.lineWidth = 1 + tf * 3.5;
      cx.beginPath();
      cx.moveTo(W * .5 - tw2, ty2);
      cx.lineTo(W * .5 + tw2, ty2);
      cx.stroke();
    }
  }
}

// Resize canvas to actual pixel size
function sizeCanvas(cv) {
  const rect = cv.parentElement.getBoundingClientRect();
  cv.width  = Math.floor(rect.width);
  cv.height = Math.floor(rect.height);
}

const cvL  = document.getElementById('wnd-left');
const cvL2 = document.getElementById('wnd-left2');
const cvR  = document.getElementById('wnd-right');
const cvR2 = document.getElementById('wnd-right2');
const cvEq = document.getElementById('equity-canvas');

let sceneries = [];

function initSceneries() {
  [cvL, cvL2, cvR, cvR2].forEach(cv => sizeCanvas(cv));
  sceneries = [cvL, cvL2, cvR, cvR2].map(cv => new Scenery(cv));
  // mirror the right-side scenes slightly
  sceneries[2].off += 300;
  sceneries[3].off += 600;
}

// ═══════════════════════════════════════════════════
//  SPEED SIMULATION
// ═══════════════════════════════════════════════════
let trainSpeed = 180;
let targetSpeed = 180;
function tickSpeed() {
  if (Math.random() < .02) targetSpeed = 120 + Math.random() * 180;
  trainSpeed += (targetSpeed - trainSpeed) * .008;
  document.getElementById('spd-val').textContent = Math.round(trainSpeed);
  const bars = document.getElementById('spd-bars');
  const norm = (trainSpeed - 100) / 200;
  bars.innerHTML = Array.from({length:8}, (_, i) => {
    const h = Math.max(4, Math.min(20, (i < norm * 8 ? 8 + i * 1.8 : 2)));
    const lit = i < norm * 8;
    return `<div class="spd-bar" style="height:${h}px;background:${lit?(i>5?'#ff4081':i>3?'#ffb300':'#00ff41'):'#111'}"></div>`;
  }).join('');
}

// ═══════════════════════════════════════════════════
//  EQUITY CHART
// ═══════════════════════════════════════════════════
function drawEquityChart(data) {
  if (!data || data.length < 2) return;
  const cv = cvEq;
  const parent = cv.parentElement;
  cv.width  = Math.floor(parent.clientWidth);
  cv.height = Math.floor(parent.clientHeight);
  const cx = cv.getContext('2d');
  const W = cv.width, H = cv.height;

  const vals = data.map(d => d.equity);
  const mn = Math.min(...vals);
  const mx = Math.max(...vals);
  const range = mx - mn || 1;

  // Grid
  cx.strokeStyle = 'rgba(0,255,65,.06)';
  cx.lineWidth = 1;
  for (let i = 0; i <= 4; i++) {
    const y = H - (i / 4) * H;
    cx.beginPath(); cx.moveTo(0, y); cx.lineTo(W, y); cx.stroke();
  }

  const pts = vals.map((v, i) => ({
    x: (i / (vals.length - 1)) * W,
    y: H - ((v - mn) / range) * H * .88 - H * .06
  }));

  // Fill
  const gr = cx.createLinearGradient(0, 0, 0, H);
  gr.addColorStop(0, 'rgba(0,255,65,.25)');
  gr.addColorStop(1, 'rgba(0,255,65,.01)');
  cx.beginPath();
  cx.moveTo(pts[0].x, H);
  pts.forEach(p => cx.lineTo(p.x, p.y));
  cx.lineTo(pts[pts.length-1].x, H);
  cx.closePath();
  cx.fillStyle = gr;
  cx.fill();

  // Line
  cx.strokeStyle = '#00ff41';
  cx.lineWidth = 1.5;
  cx.shadowBlur = 5;
  cx.shadowColor = '#00ff41';
  cx.beginPath();
  pts.forEach((p, i) => i === 0 ? cx.moveTo(p.x, p.y) : cx.lineTo(p.x, p.y));
  cx.stroke();
  cx.shadowBlur = 0;

  // Last price dot
  const lp = pts[pts.length - 1];
  cx.fillStyle = '#00ff41';
  cx.shadowBlur = 8; cx.shadowColor = '#00ff41';
  cx.beginPath(); cx.arc(lp.x, lp.y, 3, 0, Math.PI * 2); cx.fill();
  cx.shadowBlur = 0;
}

// ═══════════════════════════════════════════════════
//  DATA UPDATE
// ═══════════════════════════════════════════════════
let equityHistory = [];
let tickerItems = {};

function fmtZ(z) {
  if (z === null || z === undefined || Number.isNaN(z)) return 'n/a';
  const s = (z >= 0 ? '+' : '') + Number(z).toFixed(2);
  return s;
}

function renderMarketState(ms) {
  const body = document.getElementById('ms-body');
  const ageEl = document.getElementById('ms-age');
  const disc = document.getElementById('ms-disclaimer');
  if (!ms || ms.error) {
    body.innerHTML = `<div class="pos-empty dim">${(ms && ms.error) || 'No market_state.json'}</div>`;
    return;
  }
  if (ageEl) ageEl.textContent = (ms.checked_at || '').slice(0, 16).replace('T', ' ') + 'Z';
  if (disc) disc.textContent = ms.disclaimer || 'INFORMATIONAL ONLY — not a trade signal';
  const ban = document.getElementById('park-banner');
  if (ban && ms.research_parked) {
    ban.textContent = 'RESEARCH PARKED — no validated edge · trading ' +
      (ms.enable_trading ? 'ON (unsafe)' : 'OFF') + ' · see RESEARCH_MEMO.md';
  }
  const syms = ms.symbols || {};
  body.innerHTML = Object.keys(syms).map(sym => {
    const b = syms[sym] || {};
    const row = (name, block) => {
      if (!block) return '';
      if (block.error) return `<div class="ms-row"><span>${name}</span><span class="ms-err">${block.error}</span></div>`;
      return `<div class="ms-row"><span>${name}</span><b>z ${fmtZ(block.z)}</b></div>`;
    };
    return `<div class="ms-card"><div class="ms-sym">${sym}</div>` +
      row('funding', b.funding) + row('dvol', b.dvol) + row('basis', b.basis) +
      `</div>`;
  }).join('') || '<div class="pos-empty dim">empty</div>';
}

async function fetchAll() {
  try {
    const [status, trades, equityData, logData, marketState, blotter, journal] = await Promise.all([
      fetch('/api/status').then(r => r.json()),
      fetch('/api/trades').then(r => r.json()),
      fetch('/api/equity').then(r => r.json()),
      fetch('/api/log').then(r => r.json()),
      fetch('/api/market-state').then(r => r.json()).catch(() => null),
      fetch('/api/blotter').then(r => r.json()).catch(() => []),
      fetch('/api/journal').then(r => r.json()).catch(() => ({})),
    ]);
    if (marketState) renderMarketState(marketState);
    const jl = document.getElementById('journal-link');
    if (jl) {
      jl.textContent = journal && journal.exists
        ? ('Journal: ' + (journal.path || 'logs/journal_latest.md') + ' · ' + (journal.mtime || '').slice(0, 16))
        : 'Journal: run python export_journal.py';
    }

    const eq = status.equity || 0;
    const pnl = status.risk?.daily_pnl || 0;
    const pnlStr = (pnl >= 0 ? '+' : '') + '$' + pnl.toFixed(2);
    const pnlCol = pnl >= 0 ? '#00ff41' : '#ff1744';

    // Ceiling
    document.getElementById('hdr-equity').textContent = '$' + eq.toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('hdr-pnl').textContent = pnlStr;
    document.getElementById('hdr-pnl').style.color = pnlCol;

    // Equity monitor
    document.getElementById('eq-equity').textContent = '$' + eq.toLocaleString(undefined,{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('eq-pnl').textContent = pnlStr;
    document.getElementById('eq-pnl').style.color = pnlCol;
    document.getElementById('eq-pos').textContent = status.risk?.open_positions ?? '—';
    document.getElementById('eq-trades').textContent = status.risk?.total_trades ?? '—';
    document.getElementById('eq-mode').textContent = (status.mode || 'paper').toUpperCase();
    const st = status.running ? (status.enable_trading ? 'LIVE' : 'PAPER/PARK') : 'STOPPED';
    document.getElementById('dash-status').textContent = st;
    document.getElementById('dash-circuit').textContent = status.risk?.circuit_breaker ? 'TRIPPED' : 'OK';
    document.getElementById('dash-circuit').style.color = status.risk?.circuit_breaker ? '#ff1744' : '#00ff41';

    // Analytics overlay on equity monitor
    const an = status.analytics || {};
    const anEl = document.getElementById('eq-analytics');
    if (anEl && an.total > 0) {
      const pfCol = (an.profit_factor||0) >= 1.5 ? '#00ff41' : (an.profit_factor||0) >= 1.0 ? '#ffb300' : '#ff1744';
      const wrCol = (an.win_rate||0) >= 0.5 ? '#00ff41' : '#ff1744';
      anEl.innerHTML =
        `<span style="color:#554020">WR</span> <span style="color:${wrCol}">${((an.win_rate||0)*100).toFixed(0)}%</span> &nbsp;`+
        `<span style="color:#554020">PF</span> <span style="color:${pfCol}">${(an.profit_factor||0).toFixed(2)}</span> &nbsp;`+
        `<span style="color:#554020">EXP</span> <span style="color:${(an.expectancy||0)>=0?'#00ff41':'#ff1744'}">${(an.expectancy||0).toFixed(2)}</span> &nbsp;`+
        `<span style="color:#554020">EV</span> <span style="color:${(an.total_pnl||0)>=0?'#00ff41':'#ff1744'}">$${(an.total_pnl||0).toFixed(2)}</span>`;
    }
    // Events blackout indicator
    const evEl = document.getElementById('eq-events');
    if (evEl) {
      evEl.textContent = status.events_blackout ? '⬛ MACRO BLACKOUT' : '◻ EVENTS OK';
      evEl.style.color = status.events_blackout ? '#ff6d00' : '#444';
    }

    equityHistory = equityData;
    drawEquityChart(equityHistory);

    // Positions
    const posBody = document.getElementById('pos-body');
    const positions = status.positions || [];
    if (positions.length === 0) {
      posBody.innerHTML = '<div class="pos-empty dim">No open positions</div>';
    } else {
      posBody.innerHTML = positions.map(p => {
        const isLong = p.side === 'long';
        const sl = p.stop_loss, tp = p.take_profit, en = p.entry;
        const range = Math.abs(tp - sl) || 1;
        const pct = Math.max(0, Math.min(100, Math.abs((en - sl) / range) * 100));
        tickerItems[p.symbol] = { price: en, side: p.side };
        const barsOpen   = p.bars_open || 0;
        const maxBars    = 15;
        const timerPct   = Math.min(100, (barsOpen / maxBars) * 100);
        const timerCol   = timerPct > 80 ? '#ff6d00' : timerPct > 60 ? '#ffb300' : '#2a1a00';
        const partialTxt = p.partial_done ? ' <span style="color:#00e676;font-size:.5rem">½TP✓</span>' : '';
        return `
          <div class="pos-card">
            <div class="pos-top">
              <span class="pos-sym">${p.symbol}</span>
              <span class="pos-badge ${p.side}">${p.side.toUpperCase()}</span>
              <span style="font-size:.5rem;color:#443300;margin-left:auto">${barsOpen}/${maxBars}b${partialTxt}</span>
            </div>
            <div class="pos-grid">
              <div class="pos-cell"><div class="pos-cell-lbl">Entry</div><div class="pos-cell-val">$${en.toLocaleString(undefined,{maximumFractionDigits:2})}</div></div>
              <div class="pos-cell"><div class="pos-cell-lbl">Stop</div><div class="pos-cell-val red">$${sl.toLocaleString(undefined,{maximumFractionDigits:2})}</div></div>
              <div class="pos-cell"><div class="pos-cell-lbl">Target</div><div class="pos-cell-val green">$${tp.toLocaleString(undefined,{maximumFractionDigits:2})}</div></div>
            </div>
            <div class="pos-bar-wrap"><div class="pos-bar" style="width:${pct}%"></div></div>
            <div style="height:2px;background:#1a0d00;border-radius:1px;margin:2px 0 0">
              <div style="height:2px;width:${timerPct}%;background:${timerCol};border-radius:1px;transition:width .5s"></div>
            </div>
          </div>`;
      }).join('');
    }

    // Signal feed replaced by Market State panel (non-alpha product)

    // Paper blotter (manual journal — not system trades)
    const tradesEl = document.getElementById('trades-body');
    const blotRows = Array.isArray(blotter) ? blotter.slice().reverse().slice(0, 12) : [];
    if (blotRows.length === 0) {
      tradesEl.innerHTML = '<div class="tr-empty">No blotter rows — python paper_blotter.py add ...</div>';
    } else {
      tradesEl.innerHTML = blotRows.map(t => {
        const ts = (t.ts || '').slice(5, 16).replace('T', ' ');
        const note = (t.note || '').slice(0, 28);
        return `<div class="tr-row" style="grid-template-columns:52px 40px 48px 1fr 70px">
          <span style="color:#554">${ts}</span>
          <span class="amber">${t.symbol||'—'}</span>
          <span>${t.side||'—'}</span>
          <span style="color:#887;overflow:hidden;text-overflow:ellipsis">${note||'—'}</span>
          <span style="color:#665">${t.reason||'—'}</span>
        </div>`;
      }).join('');
    }

    // Ticker
    updateTicker(positions, status);

  } catch(e) { console.warn('fetch error', e); }
}

function updateTicker(positions, status) {
  const items = [
    { sym:'MODE', val: (status.mode||'paper').toUpperCase(), col:'#00d9e9' },
    { sym:'EQUITY', val: '$'+(status.equity||0).toLocaleString(undefined,{maximumFractionDigits:0}), col:'#00ff41' },
    ...positions.map(p => ({
      sym: p.symbol,
      val: '$'+(p.entry||0).toLocaleString(undefined,{maximumFractionDigits:2}),
      col: p.side === 'long' ? '#00ff41' : '#ff1744'
    })),
    { sym:'TRADES', val: status.risk?.total_trades ?? 0, col:'#ffb300' },
    { sym:'POSITIONS', val: status.risk?.open_positions ?? 0, col:'#00d9e9' },
  ];
  // Duplicate for seamless loop
  const all = [...items, ...items];
  document.getElementById('ticker').innerHTML = all.map(i =>
    `<div class="t-item"><span class="t-sym">${i.sym}</span><span class="t-val" style="color:${i.col}">${i.val}</span></div>`
  ).join('');

  const ticker = document.getElementById('ticker');
  const totalW = ticker.scrollWidth / 2;
  ticker.style.animation = 'none';
  ticker.style.transition = 'none';
  ticker.offsetHeight; // reflow
  ticker.style.animation = `ticker-move ${Math.max(12, totalW / 40)}s linear infinite`;
}

// Ticker CSS animation (dynamic duration)
const tickerStyle = document.createElement('style');
tickerStyle.textContent = `@keyframes ticker-move{from{transform:translateX(0)}to{transform:translateX(-50%)}}`;
document.head.appendChild(tickerStyle);

// ═══════════════════════════════════════════════════
//  MAIN LOOP
// ═══════════════════════════════════════════════════
let lastFetch = 0;

function loop(ts) {
  requestAnimationFrame(loop);

  // Time
  document.getElementById('hdr-time').textContent =
    new Date().toUTCString().slice(17, 25);

  // Speed
  tickSpeed();

  // Draw scenery
  sceneries.forEach(s => s.draw(trainSpeed));

  // Fetch data every 5s
  if (ts - lastFetch > 5000) {
    lastFetch = ts;
    fetchAll();
  }
}

// ═══════════════════════════════════════════════════
//  AI COMMENTARY TICKER
// ═══════════════════════════════════════════════════
let aiEnabled = false;

async function fetchAIStatus() {
  try {
    const s = await fetch('/api/ai-status').then(r=>r.json());
    aiEnabled = s.enabled;
    const bar = document.getElementById('ai-ticker');
    if (!aiEnabled) {
      bar.innerHTML = '<span style="color:#443300;font-family:monospace;font-size:.58rem;padding:0 20px">⬡ FABLE 5 AI ADVISOR — add ANTHROPIC_API_KEY to .env to activate ⬡</span>';
    }
  } catch(e) {}
}

async function fetchAILog() {
  if (!aiEnabled) return;
  try {
    const data = await fetch('/api/ai-log').then(r=>r.json());
    if (!data.length) return;
    const inner = document.getElementById('ai-ticker-inner');
    const text = data.slice().reverse().map(e => `⬡ [${e.ts}] ${e.text}`).join('  ·  ');
    inner.textContent = text + '  ·  ' + text;
    // Reset animation so new content scrolls
    inner.style.animation = 'none';
    inner.offsetHeight;
    const dur = Math.max(30, text.length * 0.12);
    inner.style.animation = `ticker-scroll ${dur}s linear infinite`;
  } catch(e) {}
}

// Startup
window.addEventListener('resize', initSceneries);
initSceneries();
fetchAll();
fetchAIStatus();
setInterval(fetchAILog, 30000);
setTimeout(fetchAILog, 5000);
requestAnimationFrame(loop);
</script>
<div id="ai-ticker"><span id="ai-ticker-inner" style="padding-left:100vw">⬡ FABLE 5 AI ADVISOR INITIALIZING...</span></div>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return _DASHBOARD_HTML


# ── TradingView + MetaTrader bridges ─────────────────────────────────────────

def _extract_token(request_headers, body: dict, query_token: str = None) -> str:
    auth = request_headers.get("authorization") or request_headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (
        query_token
        or request_headers.get("x-bridge-token")
        or (body or {}).get("token")
        or ""
    )


@app.post("/api/tv/webhook")
async def tradingview_webhook(request: Request):
    """TradingView alert webhook. JSON body + token (body/header/query)."""
    from bridges.signal_router import normalize_signal, route_signal, verify_token

    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    token = _extract_token(request.headers, body, request.query_params.get("token"))
    if not verify_token(token):
        return JSONResponse({"ok": False, "error": "unauthorized — set BRIDGE_TOKEN"}, status_code=401)

    sig = normalize_signal(body, source="tradingview")
    if not sig:
        return JSONResponse({
            "ok": False,
            "error": "could not parse signal — need symbol + action (buy/sell)",
            "received_keys": list(body.keys())[:20],
        }, status_code=400)

    result = await route_signal(sig, engine=engine, also_queue_mt=True)
    return JSONResponse(result.to_dict(), status_code=200 if result.ok else 500)


@app.post("/api/mt/webhook")
async def metatrader_webhook(request: Request):
    """MetaTrader / EA → engine (same schema as TradingView)."""
    from bridges.signal_router import normalize_signal, route_signal, verify_token

    try:
        body = await request.json()
    except Exception:
        body = {}
    if not isinstance(body, dict):
        body = {}
    token = _extract_token(request.headers, body, request.query_params.get("token"))
    if not verify_token(token):
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)

    sig = normalize_signal(body, source="metatrader")
    if not sig:
        return JSONResponse({"ok": False, "error": "need symbol + action"}, status_code=400)

    # Inbound from MT: execute on our engine; do not re-queue to MT
    result = await route_signal(sig, engine=engine, also_queue_mt=False)
    return JSONResponse(result.to_dict(), status_code=200 if result.ok else 500)


@app.get("/api/mt/signals/pending")
async def mt_signals_pending(token: str = Query(default="")):
    """EA polls this for outbound signals (TV/engine → MT)."""
    from bridges.signal_router import verify_token, mt_pending

    if not verify_token(token):
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    rows = mt_pending(50)
    return JSONResponse({"ok": True, "count": len(rows), "signals": rows})


@app.post("/api/mt/signals/ack")
async def mt_signals_ack(request: Request):
    from bridges.signal_router import verify_token, mt_ack

    try:
        body = await request.json()
    except Exception:
        body = {}
    token = _extract_token(request.headers, body if isinstance(body, dict) else {}, None)
    if not verify_token(token):
        return JSONResponse({"ok": False, "error": "unauthorized"}, status_code=401)
    sid = (body or {}).get("id") or (body or {}).get("signal_id")
    if not sid:
        return JSONResponse({"ok": False, "error": "id required"}, status_code=400)
    ok = mt_ack(str(sid), status=str((body or {}).get("status") or "acked"),
                detail=str((body or {}).get("detail") or ""))
    return JSONResponse({"ok": ok, "id": sid})


@app.get("/api/bridges/status")
async def bridges_status():
    from bridges.signal_router import expected_token, mt_pending, LOG_PATH, MT_QUEUE_PATH
    import yaml
    bridges = {}
    try:
        with open(os.path.join(ROOT, "config", "config.yaml")) as f:
            bridges = (yaml.safe_load(f) or {}).get("bridges") or {}
    except Exception:
        pass
    tok = expected_token()
    return JSONResponse({
        "enabled": bridges.get("enabled", True),
        "token_configured": bool(tok),
        "tradingview": bridges.get("tradingview", {}),
        "metatrader": bridges.get("metatrader", {}),
        "mt_pending": len(mt_pending(100)),
        "log_path": "data/bridge_signals.jsonl",
        "mt_queue_path": "data/mt_signal_queue.json",
        "endpoints": {
            "tv_webhook": "POST /api/tv/webhook",
            "mt_webhook": "POST /api/mt/webhook",
            "mt_pending": "GET /api/mt/signals/pending?token=...",
            "mt_ack": "POST /api/mt/signals/ack",
        },
        "docs": "BRIDGES.md",
    })

@app.get("/api/market-state")
async def api_market_state():
    if not os.path.exists(MARKET_STATE_PATH):
        return JSONResponse({
            "error": "missing data/market_state.json — run: python market_state.py",
            "research_parked": True,
        })
    try:
        with open(MARKET_STATE_PATH) as f:
            return JSONResponse(json.load(f))
    except Exception as e:
        return JSONResponse({"error": str(e), "research_parked": True})

@app.get("/api/park")
async def api_park():
    trading = False
    parked = True
    mode = "paper"
    if CONFIG is not None:
        trading = bool(getattr(CONFIG, "ENABLE_TRADING", False))
        mode = getattr(CONFIG, "MODE", "paper")
    try:
        import yaml
        with open(os.path.join(ROOT, "config", "config.yaml")) as f:
            raw = yaml.safe_load(f) or {}
        parked = bool(raw.get("research_parked", True))
        trading = bool(raw.get("enable_trading", False))
        mode = raw.get("mode", mode)
    except Exception:
        pass
    return JSONResponse({
        "research_parked": parked,
        "enable_trading": trading,
        "mode": mode,
        "engine_ok": ENGINE_OK,
        "memo": "RESEARCH_MEMO.md",
        "disclaimer": "INFORMATIONAL ONLY — not a trade signal",
    })

@app.get("/api/status")
async def api_status():
    if engine is None:
        return JSONResponse({
            "running": False, "mode": "paper", "enable_trading": False,
            "equity": 0, "research_parked": True,
            "engine_error": globals().get("_ENGINE_IMPORT_ERROR", "engine unavailable"),
        })
    st = engine.get_status()
    st["enable_trading"] = bool(getattr(CONFIG, "ENABLE_TRADING", False)) if CONFIG else False
    st["research_parked"] = True
    return JSONResponse(st)

@app.get("/api/positions")
async def api_positions():
    if engine is None:
        return JSONResponse([])
    return JSONResponse([
        {"symbol": p.symbol, "side": p.side, "qty": p.qty,
         "entry": p.entry_price, "stop_loss": p.stop_loss, "take_profit": p.take_profit}
        for p in engine.risk.positions.values()
    ])

@app.get("/api/trades")
async def api_trades():
    if engine is None:
        return JSONResponse([])
    return JSONResponse(engine.risk.trade_log)

@app.get("/api/equity")
async def api_equity():
    if engine is None:
        return JSONResponse([])
    return JSONResponse(engine.executor.equity_history[-200:])

@app.get("/api/log")
async def api_log():
    if engine is None:
        return JSONResponse([])
    return JSONResponse(engine.signal_log[-40:])

@app.get("/api/analytics")
async def api_analytics():
    if engine is None:
        return JSONResponse({})
    return JSONResponse(engine.analyzer.analyze(engine.risk.trade_log))

@app.get("/api/ai-log")
async def api_ai_log():
    if engine is None:
        return JSONResponse([])
    return JSONResponse(engine.ai.commentary_log[-20:])

@app.get("/api/ai-status")
async def api_ai_status():
    if engine is None:
        return JSONResponse({"enabled": False, "model": None, "note": "experimental — not validated edge"})
    return JSONResponse({
        "enabled": engine.ai.enabled,
        "model": engine.ai.MODEL,
        "note": "experimental — not validated edge",
    })

@app.get("/api/feature-importance")
async def api_feature_importance():
    if engine is None:
        return JSONResponse([])
    m = engine.ml_model
    if m is None:
        return JSONResponse([])
    try:
        from quant_engine import ML_FEATURE_COLS
        imp = m["clf"].feature_importances_
        return JSONResponse(sorted(
            [{"feature": f, "importance": round(float(v), 4)}
             for f, v in zip(ML_FEATURE_COLS, imp)],
            key=lambda x: x["importance"], reverse=True,
        ))
    except Exception as e:
        return JSONResponse({"error": str(e)})


@app.get("/api/blotter")
async def api_blotter():
    try:
        from paper_blotter import list_entries
        return JSONResponse(list_entries(50))
    except Exception as e:
        return JSONResponse({"error": str(e)})


@app.post("/api/blotter")
async def api_blotter_add(payload: dict):
    """Manual paper blotter only — never auto-filled from signals."""
    try:
        from paper_blotter import add_entry
        e = add_entry(
            symbol=str(payload.get("symbol", "")),
            side=str(payload.get("side", "note")),
            reason=str(payload.get("reason", "other")),
            note=str(payload.get("note", "")),
            qty=payload.get("qty"),
            price=payload.get("price"),
        )
        return JSONResponse(e)
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=400)


@app.get("/api/journal")
async def api_journal():
    if not os.path.exists(JOURNAL_LATEST):
        return JSONResponse({"exists": False, "path": "logs/journal_latest.md"})
    mtime = datetime_from_mtime(JOURNAL_LATEST)
    return JSONResponse({
        "exists": True,
        "path": "logs/journal_latest.md",
        "mtime": mtime,
    })


def datetime_from_mtime(path: str) -> str:
    from datetime import datetime, timezone
    return datetime.fromtimestamp(os.path.getmtime(path), tz=timezone.utc).isoformat()


if __name__ == "__main__":
    print("=" * 55)
    print("  ALPHASIGNALS COCKPIT (RESEARCH PARKED)")
    print("  http://localhost:8083")
    print("  trading default OFF — monitors only")
    print("=" * 55)
    uvicorn.run(app, host="127.0.0.1", port=8083, log_level="warning")
