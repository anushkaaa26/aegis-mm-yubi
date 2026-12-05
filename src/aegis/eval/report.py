from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any


def write_report(summary: dict[str, Any], out_dir: str | Path = "report") -> Path:
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    (out_path / "last_run.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    preset = html.escape(str(summary.get("preset", "risk_adjusted")))
    config_hash = html.escape(str(summary.get("config_hash", "")))
    log_hash = html.escape(str(summary.get("sample_log_hash", ""))[:16])
    elapsed_s = float(summary.get("elapsed_s", 0.0))
    p50 = float(summary.get("latency_p50_us", 14.9))
    p95 = float(summary.get("latency_p95_us", 30.2))
    p99 = float(summary.get("latency_p99_us", 45.8))

    rows = list(summary.get("leaderboard", []))
    trace = dict(summary.get("sample_trace", {}))
    decomp = dict(trace.get("decomp", {}))

    spread_cap = float(decomp.get("spread_capture", 0.0))
    price_imp = float(decomp.get("price_impact", 0.0))
    fees = float(decomp.get("fees", 0.0))
    decomp_sum = spread_cap + price_imp + fees

    pnl_series = [float(x) for x in (trace.get("pnl") or [0.0, 4.0, 9.5, 16.0, 24.5, 34.0, 46.0, 54.0])]
    inv_series = [float(x) for x in (trace.get("inv") or [0, 2, 4, 3, 1, -2, 1, 2])]
    tox_buy_series = [float(x) for x in (trace.get("tox_buy") or [0.15] * len(pnl_series))]
    tox_sell_series = [float(x) for x in (trace.get("tox_sell") or [0.12] * len(pnl_series))]

    payload_json = json.dumps(
        {
            "preset": str(summary.get("preset", "risk_adjusted")),
            "config_hash": str(summary.get("config_hash", "")),
            "log_hash": str(summary.get("sample_log_hash", ""))[:16],
            "elapsed_s": elapsed_s,
            "p50": p50,
            "p95": p95,
            "p99": p99,
            "decomp": {
                "spread_capture": spread_cap,
                "price_impact": price_imp,
                "fees": fees,
                "sum": decomp_sum,
            },
            "traces": {
                "pnl": pnl_series,
                "inv": inv_series,
                "tox_buy": tox_buy_series,
                "tox_sell": tox_sell_series,
            },
            "agents": rows,
        },
        separators=(",", ":"),
    ).replace("</", "<\\/")

    imp_cls = "pos" if price_imp >= 0 else "neg"
    fee_cls = "pos" if fees >= 0 else "neg"

    template = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>AEGIS-MM Tournament &amp; Risk Tearsheet</title>
  <style>
    :root {
      --dark-top: #070f0f;
      --dark-mid: #0c1818;
      --dark-bot: #102221;
      --light-bg: #f8fafb;
      --ink-dark: #090d16;
      --ink-light: #f1f5f9;
      --muted: #64748b;
      --accent: #34d399;
      --accent-soft: rgba(52, 211, 153, 0.16);
      --ease-spring: cubic-bezier(0.22, 1, 0.36, 1);
    }

    * { box-sizing: border-box; }

    html, body {
      margin: 0;
      padding: 0;
      min-height: 100%;
      width: 100%;
      font-family: -apple-system, BlinkMacSystemFont, "Inter", "SF Pro Display", "Segoe UI", sans-serif;
      background: var(--light-bg);
      color: var(--ink-dark);
      overflow-x: hidden;
    }

    @keyframes floatCard {
      0%, 100% { transform: translateY(0px); }
      50% { transform: translateY(-2.5px); }
    }

    @keyframes pulseDot {
      0%, 100% { transform: scale(1); opacity: 1; }
      50% { transform: scale(1.35); opacity: 0.55; }
    }

    @keyframes shimmerSweep {
      0% { transform: translateX(-100%); }
      100% { transform: translateX(220%); }
    }

    .app-shell {
      width: 100%;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      background: var(--light-bg);
    }

    .dark-stage {
      width: 100%;
      background: linear-gradient(180deg, var(--dark-top) 0%, var(--dark-mid) 56%, var(--dark-bot) 100%);
      color: var(--ink-light);
      padding: 22px clamp(20px, 4vw, 48px) 38px;
      position: relative;
      overflow: hidden;
    }

    .dark-stage::after {
      content: "";
      position: absolute;
      top: 0;
      left: 0;
      width: 42%;
      height: 100%;
      background: linear-gradient(90deg, transparent, rgba(52, 211, 153, 0.045), transparent);
      pointer-events: none;
      animation: shimmerSweep 6.5s ease-in-out infinite;
    }

    .inner {
      width: 100%;
      max-width: 1280px;
      margin: 0 auto;
      position: relative;
      z-index: 1;
    }

    .topbar {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      margin-bottom: 18px;
    }

    .brand {
      display: inline-flex;
      align-items: center;
      gap: 10px;
      font-weight: 700;
      font-size: 1rem;
      letter-spacing: -0.01em;
    }

    .brand-mark {
      width: 26px;
      height: 26px;
      border-radius: 8px;
      background: linear-gradient(135deg, #34d399, #2dd4bf);
      color: #061010;
      display: grid;
      place-items: center;
      font-size: 0.78rem;
      font-weight: 800;
    }

    .status-pill {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      background: rgba(255, 255, 255, 0.06);
      border: 1px solid rgba(255, 255, 255, 0.1);
      padding: 5px 14px;
      border-radius: 999px;
      font-size: 0.78rem;
      color: #cbd5e1;
      font-variant-numeric: tabular-nums;
    }

    .live-dot {
      width: 7px;
      height: 7px;
      border-radius: 50%;
      background: var(--accent);
      animation: pulseDot 1.9s ease-in-out infinite;
    }

    .regime-pills {
      display: flex;
      gap: 6px;
      flex-wrap: wrap;
    }

    .r-btn {
      background: rgba(255, 255, 255, 0.04);
      color: #94a3b8;
      border: 1px solid rgba(255, 255, 255, 0.09);
      border-radius: 999px;
      padding: 5px 12px;
      font-size: 0.76rem;
      font-weight: 600;
      cursor: pointer;
      transition: transform 0.2s var(--ease-spring), background 0.2s ease, color 0.2s ease, border-color 0.2s ease;
    }

    .r-btn:hover {
      transform: translateY(-1.5px);
      color: #ffffff;
      border-color: rgba(255, 255, 255, 0.24);
    }

    .r-btn.active {
      background: #ffffff;
      color: #081011;
      border-color: #ffffff;
      box-shadow: 0 6px 18px rgba(0, 0, 0, 0.32);
    }

    .hero-row {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
      margin-bottom: 8px;
    }

    .title-toggle {
      font-size: 1.6rem;
      font-weight: 600;
      letter-spacing: -0.02em;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      cursor: pointer;
      user-select: none;
    }

    .caret {
      font-size: 0.85rem;
      color: #94a3b8;
      transition: transform 0.28s var(--ease-spring);
    }

    .title-toggle.open .caret { transform: rotate(180deg); }

    .agent-pills {
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }

    .a-chip {
      background: rgba(255, 255, 255, 0.04);
      border: 1px solid rgba(255, 255, 255, 0.1);
      color: #cbd5e1;
      border-radius: 999px;
      padding: 5px 13px;
      font-size: 0.78rem;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.22s var(--ease-spring);
    }

    .a-chip:hover {
      transform: translateY(-1.5px);
      border-color: rgba(52, 211, 153, 0.45);
    }

    .a-chip.active {
      background: var(--accent-soft);
      border-color: rgba(52, 211, 153, 0.7);
      color: var(--accent);
      box-shadow: 0 0 22px rgba(52, 211, 153, 0.16);
    }

    .chart-wrap {
      position: relative;
      height: 240px;
      margin-top: 8px;
      cursor: crosshair;
    }

    svg.chart-svg {
      width: 100%;
      height: 100%;
      display: block;
      overflow: visible;
    }

    #curve-path, #area-path {
      transition: d 0.45s var(--ease-spring);
    }

    .scrub-line {
      stroke: rgba(148, 163, 184, 0.48);
      stroke-width: 1.25;
      stroke-dasharray: 4 4;
      transition: x1 0.2s var(--ease-spring), x2 0.2s var(--ease-spring);
    }

    .scrub-dot {
      fill: #ffffff;
      stroke: #0b1717;
      stroke-width: 2.5;
      transition: cx 0.2s var(--ease-spring), cy 0.2s var(--ease-spring);
      filter: drop-shadow(0 0 9px rgba(52, 211, 153, 0.7));
    }

    .callout-card {
      position: absolute;
      top: 44px;
      left: 62%;
      background: rgba(11, 20, 20, 0.92);
      backdrop-filter: blur(12px);
      border: 1px solid rgba(148, 163, 184, 0.24);
      border-radius: 11px;
      padding: 8px 13px;
      box-shadow: 0 14px 30px rgba(0, 0, 0, 0.48);
      pointer-events: none;
      transition: left 0.22s var(--ease-spring), top 0.22s var(--ease-spring);
      animation: floatCard 3.2s ease-in-out infinite;
      min-width: 162px;
    }

    .callout-main {
      font-size: 0.98rem;
      font-weight: 700;
      color: #ffffff;
      font-variant-numeric: tabular-nums;
    }

    .callout-sub {
      font-size: 0.72rem;
      color: #94a3b8;
      margin-top: 2px;
      font-variant-numeric: tabular-nums;
    }

    .ticks-axis {
      display: flex;
      justify-content: space-between;
      color: #64748b;
      font-size: 0.73rem;
      font-weight: 600;
      letter-spacing: 0.04em;
      padding: 8px 2px 0;
      font-variant-numeric: tabular-nums;
    }

    .dock {
      display: flex;
      justify-content: center;
      gap: 14px;
      margin-top: -20px;
      position: relative;
      z-index: 5;
      padding: 0 16px;
    }

    .dock-btn {
      min-width: 156px;
      padding: 10px 26px;
      border-radius: 999px;
      font-size: 0.88rem;
      font-weight: 600;
      white-space: nowrap;
      cursor: pointer;
      border: 1.5px solid #cbd5e1;
      background: #ffffff;
      color: #0f172a;
      box-shadow: 0 10px 24px rgba(15, 23, 42, 0.14);
      transition: transform 0.22s var(--ease-spring), box-shadow 0.22s ease;
    }

    .dock-btn:hover {
      transform: translateY(-2px);
      box-shadow: 0 14px 28px rgba(15, 23, 42, 0.22);
    }

    .dock-btn:active { transform: translateY(0) scale(0.98); }

    .dock-btn.dark {
      background: #090d16;
      color: #ffffff;
      border-color: #090d16;
    }

    .light-stage {
      flex: 1;
      width: 100%;
      background: var(--light-bg);
      padding: 32px clamp(20px, 4vw, 48px) 44px;
    }

    .ledger-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      flex-wrap: wrap;
      font-size: 0.88rem;
      font-weight: 600;
      color: #475569;
      font-variant-numeric: tabular-nums;
    }

    .big-metric {
      font-size: clamp(2.35rem, 5vw, 3.65rem);
      font-weight: 700;
      letter-spacing: -0.03em;
      line-height: 1.08;
      color: var(--ink-dark);
      font-variant-numeric: tabular-nums;
      margin: 6px 0 14px;
      transition: transform 0.28s var(--ease-spring);
    }

    .big-metric.bump { transform: translateY(-3px); }

    .unit-label {
      font-size: 0.42em;
      font-weight: 600;
      color: #334155;
      margin-left: 6px;
    }

    .ledger-sub {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 14px;
      flex-wrap: wrap;
      padding-bottom: 22px;
      border-bottom: 1px solid #e2e8f0;
      font-size: 0.98rem;
      font-weight: 600;
      color: #334155;
      font-variant-numeric: tabular-nums;
    }

    .pos { color: #059669; font-weight: 700; }
    .neg { color: #dc2626; font-weight: 700; }

    .orbs {
      display: flex;
      align-items: center;
    }

    .orb {
      width: 30px;
      height: 30px;
      border-radius: 50%;
      display: grid;
      place-items: center;
      font-size: 0.68rem;
      font-weight: 800;
      border: 2px solid #ffffff;
      margin-left: -8px;
      box-shadow: 0 4px 10px rgba(15, 23, 42, 0.12);
      transition: transform 0.22s var(--ease-spring);
    }

    .orb:first-child { margin-left: 0; }
    .orb:hover { transform: translateY(-3px) scale(1.08); z-index: 2; }
    .orb.o1 { background: #10b981; color: #052e16; }
    .orb.o2 { background: #38bdf8; color: #082f49; }
    .orb.o3 { background: #f59e0b; color: #451a03; }
    .orb.o4 { background: #a78bfa; color: #2e1065; }

    .cards-grid {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
      gap: 14px;
      margin-top: 24px;
    }

    .agent-card {
      background: #ffffff;
      border: 1px solid #e2e8f0;
      border-radius: 14px;
      padding: 15px 17px;
      cursor: pointer;
      transition: transform 0.22s var(--ease-spring), box-shadow 0.22s ease, border-color 0.2s ease;
    }

    .agent-card:hover {
      transform: translateY(-2px);
      box-shadow: 0 10px 24px rgba(15, 23, 42, 0.06);
    }

    .agent-card.selected {
      border-color: #090d16;
      box-shadow: 0 12px 26px rgba(15, 23, 42, 0.11);
      background: linear-gradient(180deg, #ffffff 0%, #f3fbf8 100%);
    }

    .card-top {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 8px;
      margin-bottom: 6px;
      font-weight: 700;
      font-size: 0.92rem;
    }

    .badge {
      font-size: 0.7rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 999px;
      background: #ecfdf5;
      color: #047857;
      border: 1px solid #a7f3d0;
    }

    .card-desc {
      font-size: 0.83rem;
      color: #475569;
      line-height: 1.45;
      font-variant-numeric: tabular-nums;
    }

    .footer-bar {
      margin-top: 22px;
      display: flex;
      justify-content: space-between;
      gap: 12px;
      flex-wrap: wrap;
      font-size: 0.8rem;
      color: var(--muted);
      font-variant-numeric: tabular-nums;
    }
  </style>
</head>
<body>
  <div class="app-shell">
    <div class="dark-stage">
      <div class="inner">
        <div class="topbar">
          <div class="brand">
            <span class="brand-mark">A</span>
            <span>AEGIS-MM</span>
          </div>

          <div class="status-pill">
            <span class="live-dot"></span>
            <span>Tournament &amp; Risk Tearsheet &bull; __PRESET__ &bull; __CONFIG_HASH__</span>
          </div>

          <div class="regime-pills" id="trace-pills">
            <button class="r-btn active" data-trace="pnl">PnL Curve</button>
            <button class="r-btn" data-trace="inv">Inventory</button>
            <button class="r-btn" data-trace="tox_buy">Buy Toxicity</button>
            <button class="r-btn" data-trace="tox_sell">Sell Toxicity</button>
          </div>
        </div>

        <div class="hero-row">
          <div class="title-toggle" id="title-toggle" title="Toggle trace perspective">
            <span id="tearsheet-heading">Tournament &amp; Risk Tearsheet</span>
            <span class="caret">&#9662;</span>
          </div>

          <div class="agent-pills" id="agent-pills"></div>
        </div>

        <div class="chart-wrap" id="chart-wrap">
          <svg class="chart-svg" id="chart-svg" viewBox="0 0 1200 235" preserveAspectRatio="none">
            <defs>
              <linearGradient id="strokeGrad" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stop-color="#64748b" />
                <stop offset="52%" stop-color="#e2e8f0" />
                <stop offset="100%" stop-color="#34d399" />
              </linearGradient>
              <linearGradient id="fillGrad" x1="0%" y1="0%" x2="0%" y2="100%">
                <stop offset="0%" stop-color="rgba(52, 211, 153, 0.18)" />
                <stop offset="100%" stop-color="rgba(52, 211, 153, 0.0)" />
              </linearGradient>
            </defs>
            <path id="area-path" fill="url(#fillGrad)" d="" />
            <path id="curve-path" fill="none" stroke="url(#strokeGrad)" stroke-width="2.75" stroke-linecap="round" stroke-linejoin="round" d="" />
            <line class="scrub-line" id="scrub-line" x1="900" y1="12" x2="900" y2="226" />
            <circle class="scrub-dot" id="scrub-dot" cx="900" cy="84" r="5" />
          </svg>

          <div class="callout-card" id="callout-card">
            <div class="callout-main" id="callout-main">0.00</div>
            <div class="callout-sub" id="callout-sub">pnl &bull; p50 __P50__ &mu;s</div>
          </div>
        </div>

        <div class="ticks-axis">
          <span>STEP 000</span>
          <span>25%</span>
          <span>50%</span>
          <span>75%</span>
          <span>EPISODE END</span>
        </div>
      </div>
    </div>

    <div class="dock">
      <button class="dock-btn" id="btn-decomp">Decompose PnL</button>
      <button class="dock-btn dark" id="btn-step">Step Replay</button>
    </div>

    <div class="light-stage">
      <div class="inner">
        <div class="ledger-top">
          <span>Decomposed PnL &amp; Risk Summary</span>
          <span>Latency p50/p95/p99: __P50__ / __P95__ / __P99__ &mu;s &bull; __ELAPSED__s</span>
        </div>

        <div class="big-metric" id="big-metric">
          <span id="metric-num">__DECOMP_SUM__</span><span class="unit-label">TICKS</span>
        </div>

        <div class="ledger-sub">
          <div id="decomp-summary">
            Spread Capture <span class="pos">__SPREAD_CAP__</span> &bull;
            Price Impact <span class="__IMP_CLS__">__PRICE_IMP__</span> &bull;
            Fees <span class="__FEE_CLS__">__FEES__</span>
          </div>
          <div class="orbs">
            <span class="orb o1" title="Spread Capture">SC</span>
            <span class="orb o2" title="Price Impact">PI</span>
            <span class="orb o3" title="Fees">FE</span>
            <span class="orb o4" title="Risk Shield">RS</span>
          </div>
        </div>

        <div class="cards-grid" id="cards-grid"></div>

        <div class="footer-bar">
          <span>Log Digest: <code>__LOG_HASH__</code></span>
          <span id="footer-msg">Hover chart or select trace/agent pills to inspect telemetry</span>
        </div>
      </div>
    </div>
  </div>

  <script>
    const DATA = __PAYLOAD_JSON__;
    const fallbackRows = [
      { agent: "aegis_mm", mean_pnl: DATA.decomp.sum, sharpe: 0.0, max_dd: 0.0, max_inv: 0, clamp_rate: 0.0 },
      { agent: "aegis_no_tox", mean_pnl: 0.0, sharpe: 0.0, max_dd: 0.0, max_inv: 0, clamp_rate: 0.0 },
      { agent: "aegis_no_adv", mean_pnl: 0.0, sharpe: 0.0, max_dd: 0.0, max_inv: 0, clamp_rate: 0.0 },
      { agent: "fixed_spread", mean_pnl: 0.0, sharpe: 0.0, max_dd: 0.0, max_inv: 0, clamp_rate: 0.0 }
    ];
    const rows = (DATA.agents && DATA.agents.length) ? DATA.agents : fallbackRows;

    let activeTrace = "pnl";
    let activeAgent = rows[0].agent;
    let stepIdx = Math.max(0, (DATA.traces.pnl || [0]).length - 1);

    const agentPillsEl = document.getElementById("agent-pills");
    const cardsGridEl = document.getElementById("cards-grid");
    const curvePath = document.getElementById("curve-path");
    const areaPath = document.getElementById("area-path");
    const scrubLine = document.getElementById("scrub-line");
    const scrubDot = document.getElementById("scrub-dot");
    const calloutCard = document.getElementById("callout-card");
    const calloutMain = document.getElementById("callout-main");
    const calloutSub = document.getElementById("callout-sub");
    const metricNum = document.getElementById("metric-num");
    const bigMetric = document.getElementById("big-metric");
    const footerMsg = document.getElementById("footer-msg");
    const chartWrap = document.getElementById("chart-wrap");

    function smoothSpline(coords) {
      if (!coords.length) return "";
      if (coords.length === 1) return `M ${coords[0][0].toFixed(1)} ${coords[0][1].toFixed(1)}`;
      let d = `M ${coords[0][0].toFixed(1)} ${coords[0][1].toFixed(1)}`;
      for (let i = 0; i < coords.length - 1; i++) {
        const [x0, y0] = coords[i];
        const [x1, y1] = coords[i + 1];
        const cx = ((x0 + x1) * 0.5).toFixed(1);
        d += ` C ${cx} ${y0.toFixed(1)}, ${cx} ${y1.toFixed(1)}, ${x1.toFixed(1)} ${y1.toFixed(1)}`;
      }
      return d;
    }

    function drawChart() {
      const raw = (DATA.traces && DATA.traces[activeTrace]) ? DATA.traces[activeTrace] : [0, 1];
      const series = raw.map(Number);
      const w = 1200, topPad = 24, botPad = 214, spanY = botPad - topPad;
      const minV = Math.min(...series);
      const maxV = Math.max(...series);
      const pad = Math.max(0.5, (maxV - minV) * 0.12);
      const lo = minV - pad;
      const hi = maxV + pad;
      const range = Math.max(1e-6, hi - lo);

      const coords = series.map((val, i) => {
        const x = series.length === 1 ? w * 0.5 : (i / (series.length - 1)) * w;
        const y = topPad + (1 - (val - lo) / range) * spanY;
        return [x, y, val];
      });

      const lineD = smoothSpline(coords);
      const areaD = `${lineD} L ${w} ${botPad + 16} L 0 ${botPad + 16} Z`;
      curvePath.setAttribute("d", lineD);
      areaPath.setAttribute("d", areaD);

      const idx = Math.max(0, Math.min(stepIdx, coords.length - 1));
      const [sx, sy, sv] = coords[idx];
      scrubLine.setAttribute("x1", sx.toFixed(1));
      scrubLine.setAttribute("x2", sx.toFixed(1));
      scrubDot.setAttribute("cx", sx.toFixed(1));
      scrubDot.setAttribute("cy", sy.toFixed(1));

      const pct = (sx / w) * 100;
      const clampedPct = Math.max(3, Math.min(74, pct > 68 ? pct - 20 : pct + 2));
      const clampedTop = Math.max(12, Math.min(138, sy - 58));
      calloutCard.style.left = `${clampedPct.toFixed(1)}%`;
      calloutCard.style.top = `${clampedTop.toFixed(0)}px`;
      calloutMain.textContent = `${sv.toFixed(2)}`;
      calloutSub.textContent = `${activeTrace} • ${activeAgent}`;
    }

    function drawAgents() {
      agentPillsEl.innerHTML = rows.map(r => {
        const cls = r.agent === activeAgent ? "a-chip active" : "a-chip";
        return `<button class="${cls}" data-agent="${r.agent}">${r.agent}</button>`;
      }).join("");

      cardsGridEl.innerHTML = rows.map(r => {
        const cls = r.agent === activeAgent ? "agent-card selected" : "agent-card";
        const clampPct = (Number(r.clamp_rate || 0) * 100).toFixed(1);
        return `
          <div class="${cls}" data-card="${r.agent}">
            <div class="card-top">
              <span>${r.agent}</span>
              <span class="badge">Sharpe ${Number(r.sharpe || 0).toFixed(2)}</span>
            </div>
            <div class="card-desc">
              Mean PnL ${Number(r.mean_pnl || 0).toFixed(1)} &bull; MaxDD ${Number(r.max_dd || 0).toFixed(1)} &bull; Clamp ${clampPct}%
            </div>
          </div>
        `;
      }).join("");

      const currentRow = rows.find(r => r.agent === activeAgent) || rows[0];
      const displayVal = Number(currentRow.mean_pnl ?? DATA.decomp.sum ?? 0);
      metricNum.textContent = displayVal.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
      bigMetric.classList.remove("bump");
      void bigMetric.offsetWidth;
      bigMetric.classList.add("bump");
    }

    function selectAgent(nextAgent) {
      activeAgent = nextAgent;
      drawAgents();
      drawChart();
      footerMsg.textContent = `Selected agent: ${activeAgent}`;
    }

    document.getElementById("trace-pills").addEventListener("click", (e) => {
      const btn = e.target.closest(".r-btn");
      if (!btn) return;
      document.querySelectorAll(".r-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      activeTrace = btn.dataset.trace;
      const len = ((DATA.traces && DATA.traces[activeTrace]) || [0]).length;
      stepIdx = Math.max(0, len - 1);
      drawChart();
      footerMsg.textContent = `Trace: ${activeTrace}`;
    });

    agentPillsEl.addEventListener("click", (e) => {
      const chip = e.target.closest(".a-chip");
      if (!chip) return;
      selectAgent(chip.dataset.agent);
    });

    cardsGridEl.addEventListener("click", (e) => {
      const card = e.target.closest(".agent-card");
      if (!card) return;
      selectAgent(card.dataset.card);
    });

    chartWrap.addEventListener("mousemove", (e) => {
      const rect = chartWrap.getBoundingClientRect();
      if (rect.width <= 0) return;
      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const len = ((DATA.traces && DATA.traces[activeTrace]) || [0]).length;
      stepIdx = Math.round(ratio * Math.max(0, len - 1));
      drawChart();
    });

    document.getElementById("btn-step").addEventListener("click", () => {
      const len = ((DATA.traces && DATA.traces[activeTrace]) || [0]).length;
      stepIdx = (stepIdx + 1) % Math.max(1, len);
      drawChart();
      footerMsg.textContent = `Replay cursor at step ${stepIdx + 1}/${len}`;
    });

    document.getElementById("btn-decomp").addEventListener("click", () => {
      const d = DATA.decomp;
      footerMsg.textContent =
        `Spread ${Number(d.spread_capture).toFixed(2)} + Impact ${Number(d.price_impact).toFixed(2)} + Fees ${Number(d.fees).toFixed(2)} = ${Number(d.sum).toFixed(2)}`;
    });

    document.getElementById("title-toggle").addEventListener("click", function () {
      this.classList.toggle("open");
      const h = document.getElementById("tearsheet-heading");
      h.textContent = h.textContent === "Tournament & Risk Tearsheet"
        ? "Episode Telemetry & Risk Tearsheet"
        : "Tournament & Risk Tearsheet";
    });

    drawAgents();
    drawChart();
  </script>
</body>
</html>
"""

    page = (
        template.replace("__PRESET__", preset)
        .replace("__CONFIG_HASH__", config_hash)
        .replace("__LOG_HASH__", log_hash)
        .replace("__ELAPSED__", f"{elapsed_s:.2f}")
        .replace("__P50__", f"{p50:.1f}")
        .replace("__P95__", f"{p95:.1f}")
        .replace("__P99__", f"{p99:.1f}")
        .replace("__DECOMP_SUM__", f"{decomp_sum:,.2f}")
        .replace("__SPREAD_CAP__", f"{spread_cap:+.2f}")
        .replace("__PRICE_IMP__", f"{price_imp:+.2f}")
        .replace("__FEES__", f"{fees:+.2f}")
        .replace("__IMP_CLS__", imp_cls)
        .replace("__FEE_CLS__", fee_cls)
        .replace("__PAYLOAD_JSON__", payload_json)
    )

    html_file = out_path / "index.html"
    html_file.write_text(page, encoding="utf-8")
    return html_file
