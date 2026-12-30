function cdNote(r) { return r && r.cooldown ? ` (${r.cooldown_h ? (r.cooldown_h < 1 ? Math.round(r.cooldown_h * 60) + "m" : r.cooldown_h + "h") : ""} cooldown)`.replace("( ", "(") : ""; }
let currentItemId = 12360; // Default landing item (Arcanite Bar)
let currentHouseId = 110;

// Read ?house= and ?item= query parameters on load
const _urlParams = new URLSearchParams(window.location.search);
const _validHouses = [110, 111, 113, 114, 119, 120, 123, 124, 10110, 10111, 10113, 10114, 10119, 10120, 10123, 10124, 20110, 20111, 20113, 20114, 30110, 30111, 30113, 30114];
const _qHouse = parseInt(_urlParams.get("house"), 10);
const _qItem = parseInt(_urlParams.get("item"), 10);
// Realm: a ?house= link wins, then the realm you last picked (kept in this browser
// only, never sent anywhere), then the default.
const _savedHouse = (() => { try { return parseInt(localStorage.getItem("ft_house_v2") || "0", 10); } catch { return 0; } })();
if (_validHouses.includes(_qHouse)) currentHouseId = _qHouse;
else if (_validHouses.includes(_savedHouse)) currentHouseId = _savedHouse;
if (_qItem > 0) currentItemId = _qItem;
const _houseSel = document.getElementById("house");
if (_houseSel) _houseSel.value = String(currentHouseId);

// Escape API strings before putting them into innerHTML
function esc(v) {
  return String(v == null ? "" : v).replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));
}
// " + 6 Demonic Rune (farm)" when a craft needs soulbound materials you farm yourself.
function farmNote(r) {
  const f = (r && r.farm) || [];
  return f.length ? " + " + f.map(x => `${x.qty} ${x.name}`).join(", ") + " (farm)" : "";
}

function syncUrlParams() {
  const url = new URL(window.location);
  url.searchParams.set("house", currentHouseId);
  url.searchParams.set("item", currentItemId);
  window.history.replaceState({}, "", url);
}
let currentMode = "1D";
let showMA = true;
let showUSAvg = true;
let usAvgSeries = null;
let showCraft = true;
let craftCostSeries = null;
let useP5 = true;
// Decimal prices by default ("113.40g", like the addon); the button switches to "113g 40s", remembered per browser
let useDecimal = true;
try { if (localStorage.getItem("ft_fmt_v1") === "gsc") useDecimal = false; } catch {}
let lastData = null;
let allCrafts = [];
let selectedProf = "All";

const chartEl = document.getElementById("chart");
let chart, mainSeries, maSeries, volSeries;

function buildChart() {
  if (chart) chart.remove();
  const isLight = document.documentElement.getAttribute("data-theme") === "light";
  chart = LightweightCharts.createChart(chartEl, {
    autoSize: true,
    layout: { attributionLogo: false, background: { color: isLight ? "#ffffff" : "#111a2e" }, textColor: isLight ? "#475569" : "#94a3b8" },
    grid: { vertLines: { color: isLight ? "#e2e8f0" : "#1e293b" }, horzLines: { color: isLight ? "#e2e8f0" : "#1e293b" } },
    timeScale: { timeVisible: true, secondsVisible: false, borderColor: isLight ? "#cbd5e1" : "#23314f" },
    rightPriceScale: { borderColor: isLight ? "#cbd5e1" : "#23314f", minimumWidth: window.innerWidth < 640 ? 88 : 132 },
    crosshair: { mode: LightweightCharts.CrosshairMode.Normal },
  });
  volSeries = chart.addHistogramSeries({ priceFormat: { type: "volume" }, priceScaleId: "", title: "", lastValueVisible: false, priceLineVisible: false });
  volSeries.priceScale().applyOptions({ scaleMargins: { top: 0.78, bottom: 0 } });
  mainSeries = null; maSeries = null;
}
buildChart();

// Supply counts: 289, 4.4K, 12K.
function fmtCount(n) {
  n = Math.round(Number(n) || 0);
  return n >= 10000 ? Math.round(n / 1000) + "K" : n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, "") + "K" : String(n);
}

// Each supply bar's count written vertically inside it, at the bottom. Hidden
// when the bars are too thin for the text.
function updateVolLabels(points, paneH) {
  const box = document.getElementById("volLabels");
  if (!box) return;
  const ts = chart.timeScale();
  const xs = points.map(p => ts.timeToCoordinate(p.time));
  const spacing = xs.length > 1 ? Math.min(...xs.slice(1).map((x, i) => (x != null && xs[i] != null) ? x - xs[i] : Infinity)) : 0;
  if (!(spacing >= 11)) { box.innerHTML = ""; return; }
  box.style.height = `${paneH}px`;
  box.innerHTML = points.map((p, i) => xs[i] == null ? "" :
    `<span class="vol-num" data-x="${Math.round(xs[i])}">${fmtCount(p.vol)}</span>`).join("");
  box.querySelectorAll(".vol-num").forEach(el => { el.style.left = `${el.dataset.x}px`; });
}

// The Arcane Salvager's bonus as the site uses it: measured from players' Salvager disenchants
// once there are enough, else the 15% players reported. Shown on both Salvager checkboxes.
function salvPct(b) { return `+${Math.round(Number(b || 0) * 100)}%`; }
function setSalvagerLabels(bonus, measuredN) {
  if (bonus == null) return;
  const how = measuredN > 0 ? `measured from ${Number(measuredN)} WoW: Forever disenchants` : "players' reports, unconfirmed";
  const main = document.querySelector("#deSalvager + b + span");
  if (main) main.textContent = `${salvPct(bonus)} dust and essence on every disenchant, no extra shards (${how})`;
  const calc = document.querySelector("label.de-salv-calc");
  if (calc) {
    calc.title = `Arcane Salvager: ${salvPct(bonus)} dust and essence per disenchant, shards unchanged (${how})`;
    const box = calc.querySelector("input");
    calc.textContent = "";
    if (box) calc.appendChild(box);
    calc.appendChild(document.createTextNode(` Arcane Salvager (${salvPct(bonus)} dust & essence)`));
  }
}

function fmtGold(c) {
  if (c == null) return "--";
  const neg = c < 0 ? "-" : "";
  const a = Math.abs(Math.round(c));
  if (useDecimal) {
    if (a >= 10000) return `${neg}${Math.floor(a / 10000).toLocaleString("en-US")}.${String(Math.floor((a % 10000) / 100)).padStart(2, "0")}g`;
    if (a >= 100) return `${neg}${Math.floor(a / 100)}.${String(a % 100).padStart(2, "0")}s`;
    return `${neg}${a}c`;
  }
  const g = Math.floor(a / 10000);
  const s = Math.floor((a % 10000) / 100);
  const cop = a % 100;
  if (g > 0) return `${neg}${g}g ${String(s).padStart(2,"0")}s`;
  if (s > 0) return `${neg}${s}s ${String(cop).padStart(2,"0")}c`;
  return `${neg}${cop}c`;
}

// Profit cell: no number at all when a price is missing ("+0c" read as break-even)
function profitCell(c) {
  if (c.status === "NO DATA") return `<td class="num ft-muted" title="Some prices are missing, so profit can't be worked out">—</td>`;
  const up = (c.net_profit_c || 0) >= 0;
  return `<td class="num ${up ? 'ft-profit-up' : 'ft-profit-down'}" title="${esc(craftProfitTip(c))}">${up ? '+' : ''}${fmtGold(c.net_profit_c)}</td>`;
}
const STATUS_TIPS = {
  SLOW: "Profitable on paper, but sells less than once a day region-wide",
  "NO DATA": "Some reagent or sell prices are missing on this realm",
};
const STATUS_RANK = { PROFIT: 0, TIGHT: 1, SLOW: 2, LOSS: 3, "NO DATA": 4 };
function cooldownTag(c) {
  const cd = c.cooldown ? ` <span class="pill pill-none" title="Cooldown craft: can only be made every few days, so you can't repeat it at will">Cooldown</span>` : "";
  const f = c.farm || [];
  const farm = f.length ? ` <span class="pill pill-none" title="${esc("Also needs soulbound materials you farm yourself, not in the cost: " + f.map(x => `${x.qty} ${x.name}`).join(", "))}">+ Farm</span>` : "";
  return cd + farm;
}

function pillClass(st) {
  if (st === "PROFIT") return "pill pill-profit";
  if (st === "TIGHT") return "pill pill-tight";
  if (st === "SLOW") return "pill pill-tight";
  if (st === "LOSS") return "pill pill-loss";
  return "pill pill-none";
}

function fmtAsOf(tsSec) {
  if (!tsSec) return "";
  const dt = new Date(tsSec * 1000);
  const mins = Math.max(0, Math.round((Date.now() - dt.getTime()) / 60000));
  const ago = mins < 1 ? "just now" : mins < 60 ? `${mins}m ago` : `${Math.floor(mins / 60)}h ${mins % 60}m ago`;
  const tStr = dt.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `as of ${tStr}, ${ago}`;
}

// Chart prices are always in gold, rounded to 2 decimals (0.0761g shows as 0.08g); under half a silver shows "<0.01g".
function fmtChartC(c) {
  if (c == null || !isFinite(c)) return "--";
  if (!useDecimal) return fmtGold(c);
  const neg = c < 0 ? "-" : "";
  const a = Math.abs(Math.round(c));
  if (a > 0 && a < 50) return `${neg}<0.01g`;
  const g = Math.round(a / 100) / 100;
  return `${neg}${g.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}g`;
}

function fmtGoldAxis(g) {
  const c = Math.round(g * 10000);
  if (!isFinite(c) || c <= 0) return useDecimal ? "0g" : "0c";
  const go = Math.floor(c / 10000), si = Math.floor((c % 10000) / 100), co = c % 100;
  if (go >= 100) return `${go.toLocaleString()}g`;
  if (useDecimal) return fmtChartC(c);
  if (go > 0) return si > 0 ? `${go}g ${si}s` : `${go}g`;
  if (si > 0) return co > 0 ? `${si}s ${co}c` : `${si}s`;
  return `${co}c`;
}

function renderChart() {
  if (!lastData) return;
  if (mainSeries) { chart.removeSeries(mainSeries); mainSeries = null; }
  if (maSeries) { chart.removeSeries(maSeries); maSeries = null; }
  if (usAvgSeries) { chart.removeSeries(usAvgSeries); usAvgSeries = null; }
  if (craftCostSeries) { chart.removeSeries(craftCostSeries); craftCostSeries = null; }

  const curved = (window.LightweightCharts && LightweightCharts.LineType && LightweightCharts.LineType.Curved != null)
    ? LightweightCharts.LineType.Curved : 0;
  const pf = { type: "custom", minMove: 0.0001, formatter: fmtGoldAxis };

  if (!window._ftStyled) {
    window._ftStyled = true;
    chart.applyOptions({
      grid: { vertLines: { color: "rgba(148,163,184,0.07)" }, horzLines: { color: "rgba(148,163,184,0.09)" } },
      crosshair: {
        vertLine: { color: "rgba(56,189,248,0.45)", width: 1, style: 2, labelBackgroundColor: "#1e293b" },
        horzLine: { color: "rgba(56,189,248,0.45)", width: 1, style: 2, labelBackgroundColor: "#1e293b" },
      },
      rightPriceScale: { borderColor: "rgba(148,163,184,0.16)" },
      timeScale: { borderColor: "rgba(148,163,184,0.16)" },
    });
  }

  // Each range shows its own span: 1D/7D/14D from hourly prices (kept 30 days), 30D from daily closes.
  const span = { "1D": 1, "7D": 7, "14D": 14, "30D": 30 }[currentMode] || 1;
  const hourlyAll = lastData.hourly || [];
  const lastTs = hourlyAll.length ? hourlyAll[hourlyAll.length - 1].ts : 0;
  const cutDay = new Date((lastTs - span * 86400) * 1000).toISOString().slice(0, 10);
  const validDaily = (lastData.daily || []).filter(d => (d.close_c || 0) > 0 && d.day > cutDay);
  const useDaily = span >= 30 && validDaily.length >= 2;
  let points = (useDaily
    ? validDaily.map(d => ({ time: d.day, value: d.close_c / 10000, vol: d.avg_qty }))
    : hourlyAll.filter(h => h.ts > lastTs - span * 86400)
        .map(h => ({ time: h.ts, value: (useP5 ? h.p5_copper : h.min_copper) / 10000, vol: h.total_qty }))).filter(p => p.value > 0);
  // 7D / 14D draw every hour, so one bought-out hour (the cheap listings gone, the next one 20x
  // higher) would set the scale and flatten the real trend. A centred rolling median of 5 hours
  // (7D) or 7 (14D) drops moves that last a couple of hours and keeps ones that last. The newest
  // point stays as it is, so the line ends at the current price. 1D shows every hour as it was.
  const smoothW = !useDaily && span === 7 ? 5 : !useDaily && span === 14 ? 7 : 0;
  if (smoothW && points.length > smoothW) {
    const half = (smoothW - 1) / 2;
    points = points.map((p, i) => {
      if (i === points.length - 1) return p;
      const win = points.slice(Math.max(0, i - half), Math.min(points.length, i + half + 1)).map(x => x.value).sort((a, b) => a - b);
      return { ...p, value: win[Math.floor((win.length - 1) / 2)] };
    });
  }
  window._ftSmoothed = smoothW;
  if (!points.length) return;

  mainSeries = chart.addAreaSeries({
    lineColor: "#38bdf8",
    topColor: "rgba(56,189,248,0.38)",
    bottomColor: "rgba(56,189,248,0.01)",
    lineWidth: 2.5,
    lineType: curved,
    crosshairMarkerVisible: true,
    crosshairMarkerRadius: 5,
    crosshairMarkerBorderWidth: 2,
    crosshairMarkerBorderColor: "#0b1220",
    crosshairMarkerBackgroundColor: "#38bdf8",
    lastValueVisible: false,
    priceLineVisible: true,
    priceFormat: pf,
  });
  mainSeries.setData(points.map(p => ({ time: p.time, value: p.value })));
  volSeries.setData(points.map(p => ({ time: p.time, value: p.vol, color: "rgba(56,189,248,0.20)" })));

  // High / Low markers on the line
  let hiIdx = 0, loIdx = 0;
  points.forEach((p, i) => {
    if (p.value > points[hiIdx].value) hiIdx = i;
    if (p.value < points[loIdx].value) loIdx = i;
  });
  if (points.length >= 3 && points[hiIdx].value !== points[loIdx].value) {
    const mk = [
      { idx: hiIdx, time: points[hiIdx].time, position: "aboveBar", color: "#34d399", shape: "circle", text: "Hi " + fmtGoldAxis(points[hiIdx].value) },
      { idx: loIdx, time: points[loIdx].time, position: "belowBar", color: "#fb7185", shape: "circle", text: "Lo " + fmtGoldAxis(points[loIdx].value) },
    ].sort((a, b) => a.idx - b.idx);
    mainSeries.setMarkers(mk);
  }

  window._lastMaVal = null;
  if (showMA && points.length >= 2) {
    maSeries = chart.addLineSeries({
      color: "#facc15", lineWidth: 2, lineType: curved,
      priceLineVisible: false, lastValueVisible: false, title: "",
      crosshairMarkerRadius: 4, priceFormat: pf,
    });
    const win = useDaily ? 7 : 24;
    const maPts = points.map((p, idx) => {
      const slice = points.slice(Math.max(0, idx - win + 1), idx + 1);
      return { time: p.time, value: slice.reduce((s, x) => s + x.value, 0) / slice.length };
    });
    window._lastMaVal = maPts.length ? maPts[maPts.length - 1].value : null;
    maSeries.setData(maPts);
  }

  const usC = lastData.region_avg_c || 0;   // v2: median across this region's realms, our own data
  if (showUSAvg && usC > 0) {
    usAvgSeries = chart.addLineSeries({
      color: "#c084fc", lineWidth: 2, lineStyle: 2,
      priceLineVisible: true, lastValueVisible: false, title: "",
      crosshairMarkerVisible: false, priceFormat: pf,
    });
    usAvgSeries.setData(points.map(p => ({ time: p.time, value: usC / 10000 })));
  }

  const craftC = (lastData.this_recipe && lastData.this_recipe.craft_cost_c > 0) ? lastData.this_recipe.craft_cost_c : 0;
  const btnCraft = document.getElementById("btnCraft");
  if (btnCraft) {
    btnCraft.style.display = craftC > 0 ? "" : "none";
    btnCraft.classList.toggle("craft-active", craftC > 0 && showCraft);
    btnCraft.classList.toggle("overlay-off", craftC > 0 && !showCraft);
    document.getElementById("btnMA")?.classList.toggle("overlay-off", !showMA);
    document.getElementById("btnUSAvg")?.classList.toggle("overlay-off", !showUSAvg);
  }
  if (showCraft && craftC > 0) {
    // Craft cost over time: the recipe re-priced at each hour's (or day's) material
    // prices. Falls back to today's cost as a flat line when there's no history yet.
    const ch = lastData.craft_history || {};
    const hist = useDaily
      ? (ch.daily || []).map(x => ({ time: x.day, value: x.c / 10000 }))
      : (ch.hourly || []).map(x => ({ time: x.ts, value: x.c / 10000 }));
    const onChart = new Set(points.map(p => p.time));
    const craftPts = hist.filter(x => onChart.has(x.time));
    craftCostSeries = chart.addLineSeries({
      color: "#fb923c", lineWidth: 2, lineStyle: 2, lineType: curved,
      priceLineVisible: false, lastValueVisible: false, title: "",
      crosshairMarkerVisible: false, priceFormat: pf,
    });
    const craftData = craftPts.length >= 2 ? craftPts : points.map(p => ({ time: p.time, value: craftC / 10000 }));
    craftCostSeries.setData(craftData);
    window._lastCraftVal = craftData.length ? craftData[craftData.length - 1].value : 0;
  }

  const bar = document.getElementById("ohlcBar");
  const lastP = points[points.length - 1];
  // Legend above the chart: one entry per line, its colour dot, name and value.
  // Shows the latest values, and the hovered point's values while you hover.
  const lg = (cls, name, val, extra = "") =>
    `<span class="ohlc-item"><span class="lg-dot ${cls}"></span>${name} <b>${val}</b>${extra}</span>`;
  const netTag = (sellC, costC) => {
    const net = sellC * 0.95 - costC;
    return `<span class="ohlc-meta ${net >= 0 ? "ft-c-pos" : "ft-c-neg"}">(${net >= 0 ? "+" : "-"}${fmtChartC(Math.abs(net))} net)</span>`;
  };
  const legend = (ahC, avgC, usCv, craftCv, listed) => {
    const p = [lg("lg-ah", "AH Price", fmtChartC(ahC))];
    if (craftCv > 0) p.push(lg("lg-craft", `Craft Cost${esc(cdNote(lastData.this_recipe) + farmNote(lastData.this_recipe))}`, fmtChartC(craftCv), netTag(ahC, craftCv)));
    const nowC = lastData.this_recipe?.now;
    if (craftCv > 0 && nowC && nowC.per_item > 0)
      p.push(lg("lg-craft", esc((nowC.complete ? "Craft Now" : "Craft Now (not enough listed)") + farmNote(lastData.this_recipe)), (nowC.complete ? "" : "≥") + fmtChartC(nowC.per_item), nowC.complete ? netTag(ahC, nowC.per_item) : ""));
    if (avgC > 0) p.push(lg("lg-avg", "Server Avg", fmtChartC(avgC)));
    if (usCv > 0) p.push(lg("lg-us", `${esc(lastData.region || "Region")} Avg`, fmtChartC(usCv)));
    if (listed != null) p.push(lg("lg-vol", "Listed", Math.round(listed).toLocaleString()));
    return p.join(`<span class="ohlc-sep"></span>`);
  };
  const defaultBar = () => {
    bar.innerHTML = legend(lastP.value * 10000, showMA && window._lastMaVal ? window._lastMaVal * 10000 : 0,
                           showUSAvg ? usC : 0, showCraft ? craftC : 0, lastP.vol);   // today's typical craft cost; hover shows each point's
  };
  defaultBar();
  window._ftDefaultBar = defaultBar;

  if (!window._ftHoverBound) {
    window._ftHoverBound = true;
    chart.subscribeCrosshairMove(param => {
      if (!param || !param.time || !mainSeries) { window._ftDefaultBar?.(); return; }
      const d = param.seriesData.get(mainSeries);
      const v = param.seriesData.get(volSeries);
      const m = maSeries ? param.seriesData.get(maSeries) : null;
      const u = usAvgSeries ? param.seriesData.get(usAvgSeries) : null;
      const cc = craftCostSeries ? param.seriesData.get(craftCostSeries) : null;
      const tip = document.getElementById("supplyHoverTip");
      if (!d || d.value == null) {
        if (tip) tip.style.display = "none";
        return;
      }
      if (tip) tip.style.display = "none";
      bar.innerHTML = legend(d.value * 10000, m ? m.value * 10000 : 0, u ? u.value * 10000 : 0,
                             cc ? cc.value * 10000 : 0, v ? v.value : null);
    });
  }
  chart.timeScale().fitContent();

  const [livePill, avgPill, usPill, craftPill, volPill] = ["liveAxisPill", "avgAxisPill", "usAxisPill", "craftAxisPill", "volAxisPill"].map(id => document.getElementById(id));
  // Named value tags drawn ON the price axis (the column of price numbers on the
  // right), one per line, in its colour: "AH Price 44g 95s". Kept apart so they
  // never overlap, and never over the plot.
  const updateLivePill = () => {
    const tags = [livePill, avgPill, usPill, craftPill, volPill];
    if (!mainSeries || !lastData || !points.length) { tags.forEach(p => { if (p) p.style.display = "none"; }); return; }
    const chartBox = document.getElementById("chart");
    const axisW = chart.priceScale("right").width();
    const paneH = chartBox.clientHeight - chart.timeScale().height();
    const items = [];
    const add = (el, series, value, name, text) => {
      const y = (series && value != null && value > 0) ? series.priceToCoordinate(value) : null;
      if (el && y != null && y >= 0 && y <= paneH) items.push({ el, y, html: `<span class="lbl">${name}</span><span class="val">${text}</span>` });
      else if (el) el.style.display = "none";
    };
    const short = chartBox.clientWidth < 520;          // phones: short names, narrow axis
    const reg = esc(lastData.region || "Region");
    add(livePill, mainSeries, points[points.length - 1].value, short ? "AH" : "AH Price", fmtGoldAxis(points[points.length - 1].value));
    add(craftPill, showCraft ? craftCostSeries : null, window._lastCraftVal || 0, short ? "Craft" : "Craft Cost", fmtGoldAxis(window._lastCraftVal || 0));
    add(avgPill, showMA ? maSeries : null, window._lastMaVal, short ? "Avg" : "Server Avg", fmtGoldAxis(window._lastMaVal || 0));
    const usVal = lastData.region_avg_c ? lastData.region_avg_c / 10000 : 0;
    add(usPill, showUSAvg ? usAvgSeries : null, usVal, short ? reg : `${reg} Avg`, fmtGoldAxis(usVal));
    if (volPill) volPill.style.display = "none";       // counts are in the bars and the legend
    items.sort((p, q) => p.y - q.y);
    const gap = 19, minY = 9, maxY = Math.max(minY, paneH - 9);
    for (let i = 1; i < items.length; i++) if (items[i].y < items[i - 1].y + gap) items[i].y = items[i - 1].y + gap;
    if (items.length && items[items.length - 1].y > maxY) {
      items[items.length - 1].y = maxY;
      for (let i = items.length - 2; i >= 0; i--) if (items[i].y > items[i + 1].y - gap) items[i].y = Math.max(minY, items[i + 1].y - gap);
    }
    items.forEach(it => {
      it.el.innerHTML = it.html;
      it.el.style.top = `${it.y}px`;
      it.el.style.left = `${chartBox.clientWidth - axisW + 1}px`;
      it.el.style.width = `${axisW - 2}px`;
      it.el.style.display = "flex";
    });
    updateVolLabels(points, paneH);
  };
  requestAnimationFrame(updateLivePill);
  if (!window._ftPillBound) {
    window._ftPillBound = true;
    window.addEventListener("resize", updateLivePill);
    chart.timeScale().subscribeVisibleLogicalRangeChange(updateLivePill);
  }
}

function renderMargins(d) {
  const head = document.getElementById("marginHead");
  const body = document.getElementById("marginBody");
  const title = document.getElementById("marginTitle");
  const sub = document.getElementById("marginSub");

  if (d.related_crafts && d.related_crafts.length > 0) {
    title.textContent = `What's Moving ${d.name} — Live Crafting Margins`;
    sub.textContent = `${d.related_crafts.length} recipes use ${d.name} • Net profit after the 5% AH cut`;
    head.innerHTML = `<tr><th>Craft & Role</th><th class="num">Craft Cost</th><th class="num">AH Sell Price</th><th class="num">Net Profit (5% Cut)</th><th class="num">Status</th></tr>`;
    body.innerHTML = d.related_crafts.map(c => `
      <tr class="click-row" data-open-item="${Number(c.item_id || 0)}">
        <td><b>${esc(c.name)}</b>${(c.yield_qty > 1) ? ` <span class="ft-s-47">Makes ${c.yield_qty}x</span>` : ""}${cooldownTag(c)}<div class="ft-s-48">${(c.role_note && c.role_note.startsWith(c.profession)) ? esc(c.role_note) : `${esc(c.profession)} • ${esc(c.role_note || c.category || "")}`}${(c.yield_qty > 1) ? " • Cost shown per unit" : ""}</div></td>
        <td class="num">${fmtGold(c.craft_cost_c)}${nowLine(c.now_cost_c, c.now_complete, c.craft_cost_c, c.farm)}</td>
        <td class="num">${c.sell_price_c ? fmtGold(c.sell_price_c) : "--"}</td>
        ${profitCell(c)}
        <td class="num"><span class="${pillClass(c.status)}" title="${esc(STATUS_TIPS[c.status] || "")}">${esc(c.status)}</span></td>
      </tr>`).join("");
    document.getElementById("marginCard").classList.remove("hidden");
  } else if (d.this_recipe) {
    const r = d.this_recipe;
    title.textContent = `${d.name} — Live Reagent Breakdown (${r.profession})`;
    const now = r.now;
    const chg = r.changed ? `Recipe changed ${fmtDay(r.changed.ts)}: ${r.changed.text} • ` : "";
    const ann = (r.announced || []).length ? `Hotfix announced ${fmtDay(r.announced[0].date)}, not live in our data yet: ${r.announced[0].text} • ` : "";
    sub.textContent = chg + ann + `Craft Cost (typical, 3 days)${cdNote(r)}: ${fmtGold(r.craft_cost_c)}${farmNote(r)}` +
      (now ? ` • If bought right now: ${now.complete ? "" : "at least "}${fmtGold(now.per_item)}${farmNote(r)}${now.complete ? "" : " (not enough listed)"}` : "") +
      ` • Break-even: ${r.break_even_c ? fmtGold(r.break_even_c) : '--'} • Net Profit: ${r.net_profit_c>=0?'+':''}${fmtGold(r.net_profit_c)} (${r.roi_pct}% ROI)`;
    const nowBy = {};
    (now?.reagents || []).forEach(x => { nowBy[x.item_id] = x; });
    const HOW = { buy: "AH now", vendor: "Vendor", craft: "Crafted now", farm: "Farm" };
    const nowCell = b => {
      const x = nowBy[b.item_id];
      if (!x) return `<td class="num">--</td><td class="num">--</td>`;
      if (x.how === "farm") return `<td class="num ft-muted" title="Soulbound: you farm it yourself, so it is not in the cost">Farm</td><td class="num">--</td>`;
      if (x.short) return `<td class="num ft-c-neg" title="Only ${Number(b.qty) - Number(x.short)} listed right now">${Number(x.short)} short</td><td class="num">${x.cost ? fmtGold(x.cost) + "+" : "--"}</td>`;
      const d = x.cost - b.subtotal_copper;
      return `<td class="num">${fmtGold(x.unit)}<div class="ft-s-49">${esc(HOW[x.how] || x.how)}</div></td>` +
             `<td class="num"><b>${fmtGold(x.cost)}</b><div class="${d <= 0 ? "ft-c-pos" : "ft-c-neg"} ft-s-49">${d === 0 ? "same" : (d < 0 ? "-" : "+") + fmtGold(Math.abs(d))}</div></td>`;
    };
    head.innerHTML = `<tr><th>Reagent</th><th>Source</th><th class="num">Qty</th><th class="num">Unit (typical)</th><th class="num">Subtotal (typical)</th>` +
      (now ? `<th class="num">Unit (right now)</th><th class="num">Subtotal (right now)</th>` : "") + `</tr>`;
    body.innerHTML = r.breakdown.map(b => `
      <tr class="${b.item_id ? 'click-row' : ''}" data-open-item="${Number(b.item_id || 0)}">
        <td><b>${esc(b.name)}</b></td>
        <td class="ft-s-49">${esc(b.source)}</td>
        <td class="num">${b.qty}×</td>
        <td class="num">${fmtGold(b.unit_copper)}</td>
        <td class="num"><b>${fmtGold(b.subtotal_copper)}</b></td>
        ${now ? nowCell(b) : ""}
      </tr>`).join("");
    document.getElementById("marginCard").classList.remove("hidden");
  } else {
    document.getElementById("marginCard").classList.add("hidden");
  }
}

async function loadTicker() {
  const days = currentMode === "1D" ? 2 : parseInt(currentMode);
  const r = await fetch(`/api/ticker/${currentHouseId}/${currentItemId}?days=${days}`);
  if (!r.ok) {
    lastData = null;
    const realm = document.getElementById("house")?.selectedOptions?.[0]?.textContent || "this realm";
    document.getElementById("itemName").textContent = "No listings on this realm yet";
    document.getElementById("itemIdTag").textContent = `#${currentItemId}`;
    document.getElementById("itemMeta").textContent = `Nobody has listed this item on ${realm} recently. Try another realm or search for a different item.`;
    document.getElementById("priceBig").textContent = "—";
    document.getElementById("priceChg").textContent = "—";
    document.getElementById("priceChg").className = "chg-pill";
    document.getElementById("scanSub").textContent = "";
    document.getElementById("srcBlizAge").textContent = "";
    document.getElementById("liveSub").textContent = "";
    // Clear the previous item's chart so it isn't shown under this item's name
    [mainSeries, maSeries, volSeries, usAvgSeries, craftCostSeries].forEach(sr => { try { sr?.setData?.([]); } catch {} });
    document.querySelectorAll(".axis-pill").forEach(el => { el.textContent = ""; });
    const ohlc = document.getElementById("ohlcBar");
    if (ohlc) ohlc.textContent = "No price history for this item on this realm";
    document.getElementById("marginCard")?.classList.add("hidden");
    document.getElementById("deCard")?.classList.add("hidden");
    return;
  }
  const d = await r.json();
  lastData = d;

  const iconWrap = document.getElementById("iconWrap");
  iconWrap.innerHTML = d.icon_url
    ? `<img src="${esc(d.icon_url)}" alt="${esc(d.name)}" />`
    : `<span class="ft-s-50">✦</span>`;

  document.getElementById("itemName").textContent = d.name;
  try { localStorage.setItem("ft_last_item_v1", String(d.item_id || currentItemId)); } catch {}
  window._ftRenderWatchlist?.(d.item_id || currentItemId, d.name, true);
  document.getElementById("itemIdTag").textContent = `#${d.item_id}`;
  document.getElementById("itemMeta").textContent = `${d.house_name} • ${d.hourly.length} hourly ticks • ${d.daily.length} daily averages`;

  const price = useP5 ? d.latest.p5_copper : d.latest.min_copper;
  document.getElementById("priceBig").textContent = fmtGold(price);
  const chgEl = document.getElementById("priceChg");
  const up = d.change_copper >= 0;
  chgEl.textContent = `${up ? "▲ +" : "▼ "}${fmtGold(d.change_copper)} (${up ? "+" : ""}${d.change_pct}%)`;
  chgEl.className = "chg-pill " + (up ? "up" : "down");
  // When Blizzard published the snapshot (its Last-Modified), not the hour the price is filed under
  const snapTs = d.snapshot_ts || d.latest.ts;
  const late = (Date.now() / 1000 - snapTs) > 75 * 60;
  // Blizzard API: the hourly snapshot behind the big price and the chart
  document.getElementById("srcBlizAge").textContent = "(" + fmtAsOf(snapTs) + ")";
  document.getElementById("scanSub").innerHTML = esc(`Market ${fmtGold(d.latest.p5_copper)} · cheapest ${fmtGold(d.latest.min_copper)}` +
      (d.avg_7d_copper ? ` · 7-day avg ${fmtGold(d.avg_7d_copper)}` : "")) +
    `<br><span class="src-dim">${late ? "Blizzard hasn't published a newer one yet (checked every 10 minutes)" : "Blizzard updates about once an hour"}</span>`;
  // ForeverTicker: players' shared scans newer than Blizzard's snapshot (right-now prices only)
  const liveEl = document.getElementById("liveSub");
  const lv = d.live;
  if (liveEl) {
    liveEl.innerHTML = lv
      ? esc(`Shared ${fmtGold(lv.p5_c)} · cheapest ${fmtGold(lv.min_c)} · ${Number(lv.qty).toLocaleString()} listed`) +
        `<br><span class="src-dim">${esc(`${lv.age_min < 1 ? "just now" : lv.age_min + "m ago"} · ${lv.installs} ${lv.installs === 1 ? "player" : "players"}`)} · <a href="/legal#prices">How prices work</a></span>`
      : `<span class="src-dim">No shared scans newer than Blizzard's yet.</span><br>` +
        `<span class="src-dim">Players who share keep prices live between Blizzard's hourly updates. <a href="/install">Join the Floor</a></span>`;
  }

  // Range cards
  const pct = (val, lo, hi) => hi > lo ? Math.min(100, Math.max(0, Math.round((val - lo) / (hi - lo) * 100))) : 50;
  const pDay = pct(d.latest.p5_copper, d.day_low, d.day_high);
  const p14 = pct(d.latest.p5_copper, d.d14_low, d.d14_high);
  document.getElementById("stDayRange").textContent = `${fmtGold(d.day_low)} — ${fmtGold(d.day_high)}`;
  document.getElementById("barDay").style.width = `${pDay}%`;
  document.getElementById("pctDay").textContent = `${pDay}% of range`;
  document.getElementById("st14Range").textContent = `${fmtGold(d.d14_low)} — ${fmtGold(d.d14_high)}`;
  document.getElementById("bar14").style.width = `${p14}%`;
  document.getElementById("pct14").textContent = `${p14}% of range`;

  document.getElementById("stQty").textContent = d.latest.total_qty.toLocaleString();
  const sUp = d.supply_vs_7d_pct >= 0;
  document.getElementById("stSupDelta").innerHTML = `<span class="pill ${sUp?'pill-tight':'pill-profit'}">${sUp?'▲ +':'▼ '}${d.supply_vs_7d_pct}% vs 7D avg</span><span>${sUp?'Building':'Tightening'}</span>`;

  const sig = document.getElementById("stSigBadge");
  if (d.vs_7d_pct >= 8) { sig.textContent = "▲ BREAKOUT / PEAK"; sig.className = "sig-badge sig-up"; }
  else if (d.vs_7d_pct <= -8) { sig.textContent = "▼ DIP / BUY ZONE"; sig.className = "sig-badge sig-down"; }
  else { sig.textContent = "▬ FAIR VALUE"; sig.className = "sig-badge sig-warn"; }
  document.getElementById("stSigSub").textContent = `${d.vs_7d_pct>=0?'+':''}${d.vs_7d_pct}% vs 7D avg (${fmtGold(d.avg_7d_copper)})`;

  renderChart();
  renderMargins(d);
  if (typeof renderItemDisenchant === "function") renderItemDisenchant(d);
}

// Crafts tab: "Top 20 to sell" (default) or every recipe.
let craftsMode = "top";
let profitsData = null;

function setCraftsMode(m) {
  craftsMode = m;
  for (const [id, on] of [["craftsModeTop", m === "top"], ["craftsModeAll", m === "all"]]) {
    const b = document.getElementById(id);
    b.classList.toggle("active", on);
    b.setAttribute("aria-pressed", String(on));
  }
  document.getElementById("profitsTop").classList.toggle("hidden", m !== "top");
  document.getElementById("craftsAllTable").classList.toggle("hidden", m !== "all");
  document.getElementById("craftsAllControls").classList.toggle("hidden", m !== "all");
  document.getElementById("craftsSub").textContent = m === "top"
    ? "The best crafts to sell right now, per profession: at least 50s profit if it sells on the first post, still profitable after a repost, and selling on most posts • Click a row to open its chart"
    : "Every WoW Forever recipe: cost to craft at live prices vs. what it sells for, after the 5% AH cut • Click a row to open its chart";
  loadCrafts();
}
document.getElementById("craftsModeTop")?.addEventListener("click", () => setCraftsMode("top"));
document.getElementById("craftsModeAll")?.addEventListener("click", () => setCraftsMode("all"));

function renderProfFilters(profs) {
  if (!profs.includes(selectedProf)) selectedProf = "All";
  document.getElementById("profFilters").innerHTML = profs.map(p =>
    `<button class="${p===selectedProf?'active':''}" data-prof="${esc(p)}" aria-pressed="${p===selectedProf}">${esc(p)}</button>`
  ).join("");
  document.querySelectorAll("#profFilters button[data-prof]").forEach(b => { b.onclick = () => setProf(b.dataset.prof); });
}

// ---- What changed: recipe changes now live on the site, and hotfixes announced but not live yet ----
let _wcAll = false;
function fmtDay(tsOrIso) {
  const d = typeof tsOrIso === "number" ? new Date(tsOrIso * 1000) : new Date(tsOrIso + "T12:00:00");
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}
async function loadWhatChanged() {
  const box = document.getElementById("whatChanged");
  if (!box) return;
  let d;
  try {
    const r = await fetch("/api/changes?days=14");
    if (!r.ok) throw new Error(r.status);
    d = await r.json();
  } catch { box.classList.add("hidden"); return; }
  const ch = d.changes || [], an = d.announced || [];
  if (!ch.length && !an.length) { box.classList.add("hidden"); return; }
  const shown = _wcAll ? ch : ch.slice(0, 6);
  const src = c => c.source === "floor" ? `seen in game by ${Number(c.installs || 2)} Floor players`
    : (c.source === "confirmed" ? "confirmed in game" : "Blizzard's data");
  box.innerHTML = `<div class="wc-head"><b>What changed</b> <span class="ft-muted">Recipe changes in the last 14 days. Craft costs, profits and leveling routes already use them.</span></div>` +
    (an.length ? `<div class="wc-pending"><b>Announced, not live in our data yet</b> <span class="ft-muted">Prices update as soon as Blizzard's data or Floor players' games show it.</span>` +
      an.slice(0, 8).map(a => `<div class="wc-row"><span class="wc-date">${esc(fmtDay(a.date))}</span><span>${esc(a.text)}</span></div>`).join("") +
      (an.length > 8 ? `<div class="ft-muted">…and ${an.length - 8} more</div>` : "") + `</div>` : "") +
    shown.map(c => `<div class="wc-row click-row" data-open-item="${Number(c.item_id || 0)}">
      <span class="wc-date">${esc(fmtDay(c.ts))}</span>
      <span><b>${esc(c.recipe)}</b> <span class="ft-muted">${esc(c.profession)}</span>: ${esc(c.text)} <span class="wc-src">live • ${esc(src(c))}</span></span></div>`).join("") +
    (ch.length > 6 ? `<button type="button" class="wc-more" id="wcMore">${_wcAll ? "Show fewer" : `Show all ${ch.length}`}</button>` : "");
  box.classList.remove("hidden");
  document.getElementById("wcMore")?.addEventListener("click", () => { _wcAll = !_wcAll; loadWhatChanged(); });
}

async function loadProfits() {
  const box = document.getElementById("profitsTop");
  try {
    const r = await fetch(`/api/profits/${currentHouseId}`);
    if (!r.ok) throw new Error(r.status);
    profitsData = await r.json();
  } catch {
    box.innerHTML = `<div class="ft-muted profits-note">Couldn't load profits right now. Try again in a minute.</div>`;
    return;
  }
  renderProfFilters(["All", ...Object.keys(profitsData.professions)]);
  renderProfits();
}

function pct(x) { return x == null ? "--" : Math.round(x * 100) + "%"; }

// "Right now (as of the last scan)" beside a typical (3-day) cost: green when cheaper now.
function nowLine(nowC, complete, typicalC, farm) {
  if (nowC == null) return "";
  const f = farm && farm.length ? " + farm" : "";
  const cls = !complete ? "ft-now" : (nowC < typicalC ? "ft-now ft-now-lo" : (nowC > typicalC ? "ft-now ft-now-hi" : "ft-now"));
  const tip = (complete ? "Every material bought off the listings up at the last scan" : "Not enough of a material is listed right now; this covers what is") +
    (f ? ". Soulbound materials you farm yourself aren't in the cost: " + farm.map(x => `${x.qty} ${x.name || "item " + x.item_id}`).join(", ") : "");
  return `<div class="${cls}" title="${esc(tip)}">now ${complete ? "" : "≥"}${fmtGold(nowC)}${f}</div>`;
}

function profitsRows(list, measured) {
  return list.map((e, i) => `
    <tr class="click-row" data-open-item="${Number(e.item_id || 0)}">
      <td class="num ft-muted">${measured ? i + 1 : ""}</td>
      <td>
        <div class="ft-s-51">
          ${e.icon_url ? `<img class="res-icon" src="${esc(e.icon_url)}" alt="" loading="lazy" decoding="async" width="28" height="28"/>` : ""}
          <div><b>${esc(e.name)}</b>${cooldownTag(e)}<div class="ft-s-52">${esc(e.category || "")}${e.yield > 1 ? ` • makes ${esc(String(e.yield))}` : ""}</div></div>
        </div>
      </td>
      <td class="num">${fmtGold(e.unit_cost_c)}${nowLine(e.now_cost_c, e.now_complete, e.unit_cost_c, e.farm)}</td>
      <td class="num" title="${e.sell_c < e.market_c ? "Today's cheapest listings are under the market value, so this is what you'd list at" : "Market value"}">${fmtGold(e.sell_c)}</td>
      <td class="num ft-profit-up">+${fmtGold(e.profit_first_c)}${e.now_profit_first_c != null ? `<div class="ft-now ${e.now_profit_first_c >= 0 ? "ft-now-lo" : "ft-now-hi"}">now ${e.now_profit_first_c >= 0 ? "+" : "-"}${fmtGold(Math.abs(e.now_profit_first_c))}</div>` : ""}</td>
      <td class="num ${e.profit_second_c >= 0 ? "" : "ft-profit-down"}" title="If the first post doesn't sell: one 24h deposit (${esc(fmtGold(e.deposit_c))}) lost">${e.profit_second_c >= 0 ? "+" : ""}${fmtGold(e.profit_second_c)}</td>
      <td class="num ${measured ? "ft-up" : "ft-muted"}" title="${measured ? `Sells within two posts about ${esc(pct(e.within_two_posts))} of the time` : "Not measured yet"}">${measured ? pct(e.sell_rate) : "--"}</td>
      <td class="num">${e.sold_per_day == null ? "--" : Number(e.sold_per_day).toFixed(1)}</td>
    </tr>`).join("");
}

function renderProfits() {
  const box = document.getElementById("profitsTop");
  const d = profitsData;
  if (!d) return;
  const profs = Object.keys(d.professions).filter(p => selectedProf === "All" || p === selectedProf);
  const days = Number(d.sales_days_tracked || 0);
  const head = `<thead><tr><th class="num">#</th><th>Craft Item</th><th class="num">Cost Each</th><th class="num">List At</th>
    <th class="num" title="After the 5% AH cut, if it sells on the first post">Profit (1st Post)</th>
    <th class="num" title="If it takes a second post: one 24h deposit lost">If Reposted</th>
    <th class="num" title="Share of listings near the market price that sold, last 7 days">Sells Per Post</th>
    <th class="num">Sold/Day</th></tr></thead>`;
  const note = days < 1
    ? `<div class="profits-note">Sales tracking started recently (${esc(days.toFixed(1))} days). Crafts show under "Not ranked yet" until enough listings on this realm have sold or expired to measure them.</div>`
    : "";
  box.innerHTML = note + (profs.length ? profs.map(p => {
    const x = d.professions[p];
    const ranked = x.ranked.length
      ? `<div class="ft-s-16"><table>${head}<tbody>${profitsRows(x.ranked, true)}</tbody></table></div>`
      : `<div class="ft-muted profits-note">No ${esc(p)} craft meets every rule right now.</div>`;
    const pending = x.unmeasured.length
      ? `<details class="profits-pending"><summary>Not ranked yet: ${x.unmeasured.length} profitable craft${x.unmeasured.length === 1 ? "" : "s"} with too few finished listings to measure how well they sell</summary>
         <div class="ft-s-16"><table>${head}<tbody>${profitsRows(x.unmeasured, false)}</tbody></table></div></details>`
      : "";
    const slow = x.slow ? `<div class="ft-muted profits-slow">${x.slow} more profitable craft${x.slow === 1 ? "" : "s"} left out: they sell on fewer than ${Math.round(d.rules.min_sell_rate * 100)}% of posts.</div>` : "";
    return `<section class="profits-prof"><h3 class="profits-title">${esc(p)}</h3>${ranked}${pending}${slow}</section>`;
  }).join("") : `<div class="ft-muted profits-note">No craft clears 50s profit on this realm right now.</div>`);
}

async function loadCrafts() {
  loadWhatChanged();
  if (craftsMode === "top") return loadProfits();
  const r = await fetch(`/api/crafts/${currentHouseId}`);
  allCrafts = await r.json();
  const profs = ["All", ...new Set(allCrafts.map(c => c.profession))];
  document.getElementById("profFilters").innerHTML = profs.map(p =>
    `<button class="${p===selectedProf?'active':''}" data-prof="${esc(p)}" aria-pressed="${p===selectedProf}">${esc(p)}</button>`
  ).join("");
  document.querySelectorAll("#profFilters button[data-prof]").forEach(b => { b.onclick = () => setProf(b.dataset.prof); });
  renderCraftsTable();
}

function setProf(p) {
  selectedProf = p;
  document.querySelectorAll("#profFilters button").forEach(b => { const on = b.dataset.prof === p; b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on)); });
  if (craftsMode === "top") { renderProfits(); return; }
  renderCraftsTable();
}

// Hover text for a Net Profit cell: what one 2h listing is worth once unsold risk is included
function craftProfitTip(c) {
  const parts = [];
  if (c.expected_profit_c != null) {
    parts.push("Expected per listing: " + (c.expected_profit_c >= 0 ? "+" : "") + fmtGold(c.expected_profit_c)
      + " (" + ((c.sale_rate || 0) * 100).toFixed(0) + "% sale rate)");
  }
  if (c.deposit_c != null) parts.push("2h deposit " + fmtGold(c.deposit_c) + ", lost if it doesn't sell");
  else if (c.expected_profit_c != null) parts.push("deposit not included (vendor price unknown)");
  return parts.join(" • ");
}

const CRAFTS_PAGE = 200; // rows drawn at once; "Show more" draws the next batch
let craftsShown = CRAFTS_PAGE;

function renderCraftsTable(keepCount) {
  if (!keepCount) craftsShown = CRAFTS_PAGE;
  const q = document.getElementById("craftFilter").value.trim().toLowerCase();
  const minSold = parseFloat((document.getElementById("demandFilter") || {value: "0"}).value) || 0;
  const sortBy = (document.getElementById("craftSort") || {value: "profit"}).value;
  const rows = allCrafts.filter(c =>
    (selectedProf === "All" || c.profession === selectedProf) &&
    (!q || c.name.toLowerCase().includes(q)) &&
    ((c.sold_per_day || 0) >= minSold)
  ).slice();
  if (sortBy === "sold") rows.sort((a, b) => (b.sold_per_day || 0) - (a.sold_per_day || 0));
  else if (sortBy === "rate") rows.sort((a, b) => (b.sale_rate || 0) - (a.sale_rate || 0));
  else if (sortBy === "roi") rows.sort((a, b) => (b.roi_pct || 0) - (a.roi_pct || 0));
  else rows.sort((a, b) => ((STATUS_RANK[a.status] ?? 5) - (STATUS_RANK[b.status] ?? 5)) || ((b.net_profit_c || 0) - (a.net_profit_c || 0)));

  const total = rows.length;
  const more = total > craftsShown
    ? `<tr><td colspan="9" class="crafts-more"><button type="button" id="craftsMoreBtn">Show ${Math.min(CRAFTS_PAGE, total - craftsShown)} more (${total - craftsShown} hidden)</button></td></tr>`
    : "";
  document.getElementById("craftsBody").innerHTML = rows.slice(0, craftsShown).map(c => {
    const spd = Number(c.sold_per_day || 0);
    const sr = Number(c.sale_rate || 0);
    return `
    <tr class="click-row" data-open-item="${Number(c.item_id || 0)}">
      <td>
        <div class="ft-s-51">
          ${c.icon_url ? `<img class="res-icon" src="${esc(c.icon_url)}" alt="" loading="lazy" decoding="async" width="28" height="28"/>` : ""}
          <div><b>${esc(c.name)}</b>${cooldownTag(c)}<div class="ft-s-52">${c.skill ? `Skill ${esc(c.skill)}${c.category ? " • " : ""}` : ""}${esc(c.category || "")}</div></div>
        </div>
      </td>
      <td class="ft-s-49">${esc(c.profession)}</td>
      <td class="num">${fmtGold(c.craft_cost_c)}${nowLine(c.now_cost_c, c.now_complete, c.craft_cost_c, c.farm)}</td>
      <td class="num">${c.sell_price_c ? fmtGold(c.sell_price_c) : "--"}</td>
      ${profitCell(c)}
      <td class="num">${c.status === "NO DATA" ? "—" : c.roi_pct + "%"}</td>
      <td class="num ${spd>=1?'ft-spd-high':(spd>0?'ft-spd-mid':'ft-spd-low')}">${spd>0?spd.toFixed(1):'0.0'}</td>
      <td class="num ${sr>=0.25?'ft-up':'ft-muted'}">${sr>0?(sr*100).toFixed(1)+'%':'--'}</td>
      <td class="num"><span class="${pillClass(c.status)}" title="${esc(STATUS_TIPS[c.status] || "")}">${esc(c.status)}</span></td>
    </tr>`;
  }).join("") + more;
  document.getElementById("craftsMoreBtn")?.addEventListener("click", (e) => {
    e.stopPropagation();
    craftsShown += CRAFTS_PAGE;
    renderCraftsTable(true);
  });
}
window._ftNameToId = window._ftNameToId || {};
function _ftRegisterItemName(name, id) {
  if (name && id) window._ftNameToId[String(name).trim().toLowerCase()] = Number(id);
}
function _ftResolveItemId(obj) {
  if (!obj) return 0;
  const direct = Number(obj.item_id || obj.output_item_id || obj.craft_item_id || obj.mat_id || obj.reagent_id || obj.id || 0);
  if (direct > 0) return direct;
  const key = String(obj.name || "").trim().toLowerCase();
  return Number(window._ftNameToId[key] || 0);
}
async function _ftLookupIdByName(name) {
  const clean = String(name || "").trim();
  if (!clean) return 0;
  const k = clean.toLowerCase();
  if (window._ftNameToId[k]) return window._ftNameToId[k];
  if (clean.length < 2) return 0;
  try {
    const r = await fetch(`/api/search?q=${encodeURIComponent(clean)}&house_id=${currentHouseId}`);
    if (r.ok) {
      const list = await r.json();
      if (Array.isArray(list) && list.length) {
        // Exact name only (or a single unambiguous hit) — never guess, e.g. "Linen Cloth" must not open "Bolt of Linen Cloth".
        const exact = list.find(it => String(it.name || "").trim().toLowerCase() === k) || (list.length === 1 ? list[0] : null);
        const foundId = Number(exact?.item_id || exact?.id || 0);
        if (foundId) {
          _ftRegisterItemName(exact.name || clean, foundId);
          return foundId;
        }
      }
    }
  } catch {}
  return 0;
}
// Open an item by id, falling back to a name lookup; if that is ambiguous, hand the name to the search box.
async function _ftOpenByIdOrName(id, name) {
  let itemId = Number(id || 0);
  if (!itemId && name) itemId = await _ftLookupIdByName(name);
  if (itemId) { openItem(itemId); return; }
  const s = document.getElementById("search");
  if (s && name) { s.value = name; s.dispatchEvent(new Event("input", { bubbles: true })); s.focus(); }
}

function openItem(id) {
  const WL_KEY = "ft_watchlist_v1";
  window._ftItemNames = window._ftItemNames || {}; window._ftNameToId = window._ftNameToId || {};
  const getWL = () => { try { const raw = JSON.parse(localStorage.getItem(WL_KEY) || "[]"); return Array.isArray(raw) ? raw.filter(x => x && x.id) : []; } catch { return []; } };
  const setWL = (arr) => { try { localStorage.setItem(WL_KEY, JSON.stringify(arr)); } catch {} };
  const resolveName = (itemId, explicitName) => { const domName = (document.getElementById("itemName")?.textContent || "").trim(); const goodDom = domName && domName !== "Loading..." && domName !== "No data on this house yet" ? domName : ""; return explicitName || window._ftItemNames[itemId] || goodDom || ("#" + itemId); };
  window._ftRenderWatchlist = (curId, curName = "", syncSavedName = false) => {
    const barEl = document.getElementById("watchlistBar"); if (!barEl) return;
    const activeId = curId || currentItemId;
    const activeName = resolveName(activeId, curName);
    let wl = getWL();
    if (syncSavedName && activeName && !activeName.startsWith("#")) { wl = wl.map(x => String(x.id) === String(activeId) ? { id: x.id, name: activeName } : x); setWL(wl); }
    const pinned = wl.some(x => String(x.id) === String(activeId));
    const chips = wl.map(x => `<button type="button" class="watchlist-chip" data-wl-id="${esc(x.id)}">${esc(x.name || window._ftItemNames[x.id] || ("#" + x.id))}</button>`).join("");
    barEl.innerHTML = `<button type="button" class="watchlist-pin ${pinned ? "pinned" : ""}" id="wlPinBtn">${pinned ? "★ Pinned" : "☆ Pin Item"}</button>${chips || `<span class="ohlc-meta">Pin items for quick switching</span>`}`;
    barEl.querySelectorAll("[data-wl-id]").forEach(btn => { btn.onclick = () => openItem(Number(btn.dataset.wlId)); });
    const pinBtn = document.getElementById("wlPinBtn");
    if (pinBtn) { pinBtn.onclick = () => { const cur = getWL(); const already = cur.some(x => String(x.id) === String(activeId)); const nextList = already ? cur.filter(x => String(x.id) !== String(activeId)) : [...cur.filter(x => String(x.id) !== String(activeId)), { id: activeId, name: activeName }]; setWL(nextList); window._ftRenderWatchlist(activeId, activeName, false); }; }
  };
  window._ftRenderWatchlist(id, "", false);
  if (!id) return;
  currentItemId = id;
  showView("terminal");  // new history entry first, so Back returns to the page the item was opened from
  syncUrlParams();
  loadTicker();
}

let allEnchants = [];
let expandedEnchantName = null;

// Pages live in the URL (?tab=crafts|enchants|leveling) so refresh, shared links and the Back button work.
const VIEWS = { terminal: "Terminal", crafts: "Crafts", enchants: "Enchants", consumes: "Consumes", disenchant: "Disenchant", leveling: "Leveling" };
let currentView = "terminal";

function showView(v, opts = {}) {
  if (!VIEWS[v]) v = "terminal";
  for (const [key, suffix] of Object.entries(VIEWS)) {
    document.getElementById("view" + suffix).classList.toggle("hidden", v !== key);
    const tab = document.getElementById("tab" + suffix);
    tab.classList.toggle("active", v === key);
    if (v === key) tab.setAttribute("aria-current", "page"); else tab.removeAttribute("aria-current");
  }
  const changed = v !== currentView;
  currentView = v;
  if (opts.push !== false) {
    const url = new URL(window.location);
    if (v === "terminal") url.searchParams.delete("tab"); else url.searchParams.set("tab", v);
    if (url.href !== window.location.href) window.history.pushState({ view: v }, "", url);
  }
  if (changed && opts.scroll !== false) window.scrollTo({ top: 0 });
  if (v === "leveling") loadLeveling();
  if (v === "crafts") loadCrafts();
  if (v === "enchants") loadEnchants();
  if (v === "consumes") loadConsumes();
  if (v === "disenchant") { loadDeCraft(); setTimeout(() => { if (typeof recalcDeShuffle === "function") recalcDeShuffle(); }, 0); }
}

window.addEventListener("popstate", () => {
  const q = new URLSearchParams(window.location.search);
  const item = parseInt(q.get("item"), 10);
  if (item > 0 && item !== currentItemId) {
    currentItemId = item;
    window._ftRenderWatchlist?.(currentItemId, "", false);
    loadTicker();
  }
  showView(q.get("tab") || "terminal", { push: false });
});

async function loadEnchants() {
  const r = await fetch(`/api/enchants/${currentHouseId}?raw=${!useP5}`);
  allEnchants = await r.json();
  renderEnchantsTable();
}

function toggleEnchantRow(name) {
  expandedEnchantName = (expandedEnchantName === name) ? null : name;
  renderEnchantsTable();
}

// A role's pick for a slot, then its alternatives, then everything else: when someone filters to
// "Healer" the enchant they should buy is the first row, not alphabetically wherever it lands.
function bisRank(e, role) {
  const picks = e.bis || [];
  if (role === "bis") return picks.length ? Math.min(...picks.map(p => p.rank)) : 99;
  const mine = picks.filter(p => p.role === role);
  return mine.length ? Math.min(...mine.map(p => p.rank)) : 99;
}

function renderEnchantsTable() {
  const q = (document.getElementById("enchantFilter")?.value || "").trim().toLowerCase();
  const slot = document.getElementById("enchantSlot")?.value || "All";
  const role = document.getElementById("enchantRole")?.value || "All";
  let list = allEnchants.filter(e =>
    (slot === "All" || e.slot === slot) &&
    (!q || e.name.toLowerCase().includes(q) || e.breakdown.some(b => b.name.toLowerCase().includes(q)))
  );
  if (role !== "All") {
    list = list.filter(e => bisRank(e, role) < 99)
               .sort((a, b) => bisRank(a, role) - bisRank(b, role) || a.slot.localeCompare(b.slot)
                               || a.name.localeCompare(b.name));
  }
  const body = document.getElementById("enchantsBody");
  if (!body) return;
  body.innerHTML = list.map(e => {
    const isOpen = expandedEnchantName === e.name;
    const summary = e.breakdown.map(b => `${b.qty}x ${esc(b.name)}`).join(", ");
    const rows = e.breakdown.map(b => `
      <div class="ft-s-53">
        <span><b>${b.qty}x</b> ${esc(b.name)} <small class="ft-s-49">(${esc(b.source)} • ${fmtGold(b.unit_copper)} ea)</small></span>
        <b>${b.unit_copper ? fmtGold(b.subtotal_copper) : "Missing"}</b>
      </div>`).join("");
    // "Tank pick" for a role's first choice, bare role names for the rest. The reason text comes
    // from the server and is the only place that says why, so it rides along under the name.
    const picks = e.bis || [];
    const best = picks.length ? Math.min(...picks.map(p => p.rank)) : 99;
    const tags = picks.map(p =>
      `<span class="id-tag${p.rank === 1 ? " ft-bis" : ""}">${esc(p.label)}${p.rank === 1 ? " pick" : ""}</span>`
    ).join(" ");
    const why = picks.length ? (picks.find(p => p.rank === best) || picks[0]).why : "";
    const sub = [esc(e.note || ""), why ? esc(why) : ""].filter(Boolean).join(" • ");
    return `
      <tr class="click-row" data-enchant-name="${esc(e.name)}">
        <td><b>${esc(e.name)}</b> ${tags}<div class="ft-s-48">${sub}</div></td>
        <td><span class="id-tag">${esc(e.slot)}</span></td>
        <td class="num">${e.skill || "--"}</td>
        <td class="num ft-s-54">${e.total_cost_c ? fmtGold(e.total_cost_c) : "--"}${e.total_cost_c ? nowLine(e.now_cost_c, e.now_complete, e.total_cost_c) : ""}</td>
        <td class="num ft-s-55">${summary}</td>
      </tr>
      ${isOpen ? `<tr class="ft-s-56"><td colspan="5" class="ft-s-57">${rows}</td></tr>` : ""}`;
  }).join("");
  body.querySelectorAll("tr[data-enchant-name]").forEach(tr => { tr.onclick = () => toggleEnchantRow(tr.dataset.enchantName); });
}

document.querySelectorAll(".nav-tab[data-view]").forEach(t => t.addEventListener("click", () => showView(t.dataset.view)));
{
  const startView = new URLSearchParams(window.location.search).get("tab");
  if (startView && startView !== "terminal" && VIEWS[startView]) setTimeout(() => showView(startView, { push: false, scroll: false }), 0);
}
document.getElementById("enchantFilter").addEventListener("input", renderEnchantsTable);
document.getElementById("craftFilter").addEventListener("input", () => renderCraftsTable());

// Search (click or press Enter / Arrow keys)
let timer, searchResults = [], searchIdx = -1;
const searchEl = document.getElementById("search");
const resEl = document.getElementById("results");

function openEnchant(name) {
  if (!name) return;
  expandedEnchantName = name;
  showView("enchants");
  const filterEl = document.getElementById("enchantFilter");
  if (filterEl) filterEl.value = name;
  if (!allEnchants.length) {
    loadEnchants().then(() => renderEnchantsTable());
  } else {
    renderEnchantsTable();
  }
}

function renderSearchList() {
  resEl.innerHTML = searchResults.map((i, idx) => {
    if (i.kind === "enchant") {
      return `
        <div class="res-item ${idx === searchIdx ? "kb-active" : ""}" data-enchant="${encodeURIComponent(i.name)}">
          <div class="res-left">
            <span class="id-tag ft-s-58">Enchant</span>
            <span>${esc(i.name)}</span>
          </div>
          <span class="ft-s-59">${i.total_cost_c ? fmtGold(i.total_cost_c) : "--"}</span>
        </div>`;
    }
    return `
      <div class="res-item ${idx === searchIdx ? "kb-active" : ""}" data-id="${i.item_id}">
        <div class="res-left">
          ${i.icon_url ? `<img class="res-icon" src="${esc(i.icon_url)}" alt=""/>` : ""}
          <span>${esc(i.name)}</span>
        </div>
        <span class="ft-s-60">${fmtGold(i.p5_copper)}</span>
      </div>`;
  }).join("");

  resEl.querySelectorAll(".res-item[data-id]").forEach(el => {
    el.addEventListener("click", () => {
      resEl.style.display = "none";
      openItem(Number(el.dataset.id));
    });
  });

  resEl.querySelectorAll(".res-item[data-enchant]").forEach(el => {
    el.addEventListener("click", () => {
      resEl.style.display = "none";
      openEnchant(decodeURIComponent(el.dataset.enchant));
    });
  });

  resEl.style.display = searchResults.length ? "block" : "none";
}

async function fetchSearch(q) {
  const [itemRes, enchRes] = await Promise.all([
    fetch(`/api/search?q=${encodeURIComponent(q)}&house_id=${currentHouseId}`),
    fetch(`/api/enchants/${currentHouseId}?raw=${!useP5}`),
  ]);
  const items = await itemRes.json();
  let enchants = [];
  try {
    const rawEnch = await enchRes.json();
    const ql = q.toLowerCase();
    enchants = (Array.isArray(rawEnch) ? rawEnch : [])
      .filter(e =>
        e.name.toLowerCase().includes(ql) ||
        (e.slot || "").toLowerCase().includes(ql) ||
        (e.breakdown || []).some(b => b.name.toLowerCase().includes(ql))
      )
      .slice(0, 6)
      .map(e => ({
        kind: "enchant",
        name: e.name,
        total_cost_c: e.total_cost_c, now_cost_c: e.now_cost_c, now_complete: e.now_complete,
      }));
  } catch (_) {
    enchants = [];
  }
  searchResults = [...enchants, ...items];
  searchIdx = searchResults.length ? 0 : -1;
  renderSearchList();
  return searchResults;
}

function selectSearchItem(id) {
  if (!id) return;
  clearTimeout(timer);
  searchEl.value = "";
  searchResults = [];
  searchIdx = -1;
  resEl.style.display = "none";
  openItem(id);
}

searchEl.addEventListener("input", () => {
  clearTimeout(timer);
  const q = searchEl.value.trim();
  if (q.length < 2) { searchResults = []; searchIdx = -1; resEl.style.display = "none"; return; }
  timer = setTimeout(() => fetchSearch(q), 140);
});

searchEl.addEventListener("keydown", async (e) => {
  if (e.key === "ArrowDown" && searchResults.length) {
    e.preventDefault();
    searchIdx = (searchIdx + 1) % searchResults.length;
    renderSearchList();
  } else if (e.key === "ArrowUp" && searchResults.length) {
    e.preventDefault();
    searchIdx = (searchIdx - 1 + searchResults.length) % searchResults.length;
    renderSearchList();
  } else if (e.key === "Escape") {
    resEl.style.display = "none";
  } else if (e.key === "Enter") {
    e.preventDefault();
    clearTimeout(timer);
    const q = searchEl.value.trim();
    if (q.length < 2) return;
    if (!searchResults.length) await fetchSearch(q);
    const pick = searchResults[Math.max(0, searchIdx)];
    if (pick) selectSearchItem(parseInt(pick.item_id));
  }
});

resEl.addEventListener("click", (e) => {
  const row = e.target.closest(".res-item");
  if (!row) return;
  selectSearchItem(parseInt(row.dataset.id));
});
document.addEventListener("click", (e) => { if (!e.target.closest(".controls")) resEl.style.display = "none"; });

document.getElementById("house").addEventListener("change", (e) => {
  currentHouseId = parseInt(e.target.value);
  try { localStorage.setItem("ft_house_v2", String(currentHouseId)); } catch {}
  syncUrlParams();
  
  window._ftRenderWatchlist?.(currentItemId, "", false);
  loadTicker();
  if (currentView === "crafts") loadCrafts();
  if (currentView === "leveling") loadLeveling();
  if (currentView === "enchants") loadEnchants();
  if (currentView === "consumes") loadConsumes();
  if (currentView === "disenchant") { loadDeCraft(); if (typeof recalcDeShuffle === "function") recalcDeShuffle(); }
});
document.querySelectorAll(".tf").forEach(b => b.addEventListener("click", () => {
  document.querySelectorAll(".tf").forEach(x => x.classList.remove("active"));
  b.classList.add("active"); currentMode = b.dataset.mode; 
  window._ftRenderWatchlist?.(currentItemId, "", false);
  loadTicker();
}));
document.getElementById("btnMA").addEventListener("click", () => {
  showMA = !showMA; btnMA.classList.toggle("ma-active", showMA); renderChart();
});
document.getElementById("btnUSAvg").addEventListener("click", () => {
  showUSAvg = !showUSAvg; btnUSAvg.classList.toggle("us-active", showUSAvg); renderChart();
});
document.getElementById("btnCraft")?.addEventListener("click", () => {
  showCraft = !showCraft;
  renderChart();
});
document.getElementById("btnP5").addEventListener("click", () => {
  useP5 = true; btnP5.classList.add("active"); btnRaw.classList.remove("active"); 
  window._ftRenderWatchlist?.(currentItemId, "", false);
  loadTicker();
});
document.getElementById("btnRaw").addEventListener("click", () => {
  useP5 = false; btnRaw.classList.add("active"); btnP5.classList.remove("active"); 
  window._ftRenderWatchlist?.(currentItemId, "", false);
  loadTicker();
});
document.getElementById("btnFmt").textContent = useDecimal ? "10.21g" : "10g 21s";
document.getElementById("btnFmt").addEventListener("click", () => {
  useDecimal = !useDecimal;
  try { localStorage.setItem("ft_fmt_v1", useDecimal ? "dec" : "gsc"); } catch {}
  document.getElementById("btnFmt").textContent = useDecimal ? "10.21g" : "10g 21s";
  
  window._ftRenderWatchlist?.(currentItemId, "", false);
  loadTicker();
  if (currentView === "crafts") renderCraftsTable();
  if (currentView === "enchants") renderEnchantsTable();
  if (currentView === "leveling") loadLeveling();
});
document.getElementById("btnTheme").addEventListener("click", () => {
  const html = document.documentElement;
  const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
  html.setAttribute("data-theme", next);
  document.getElementById("btnTheme").textContent = next === "dark" ? "☀ Light" : "☾ Dark";
  buildChart(); renderChart();
});

new ResizeObserver(() => chart && chart.applyOptions({ width: chartEl.clientWidth })).observe(chartEl);

const iconWrapEl = document.getElementById("iconWrap");
const tooltipEl = document.getElementById("itemTooltip");
function showTooltip(e) {
  if (!lastData) return;
  const d = lastData;
  const sub = [d.quality, d.item_class, d.subclass].filter(Boolean).join(" • ");
  tooltipEl.innerHTML = `
    <div class="tt-head"><span class="tt-title">${esc(d.name)}</span><span class="tt-id">#${d.item_id}</span></div>
    <div class="tt-type">${esc(sub || "WoW: Forever Item")}${d.item_source === "classic1x" ? " • unverified (from Classic data)" : ""}</div>
    <div class="tt-row"><span>Live AH (${esc(d.house_name)})</span><b>${fmtGold(d.latest.p5_copper)}</b></div>
    <div class="tt-row"><span>Available on AH</span><b>${d.latest.total_qty.toLocaleString()}</b></div>
    <div class="tt-row"><span>Avg Server Price (7D)</span><b class="ft-s-46">${fmtGold(d.avg_7d_copper)}</b></div>
    <div class="tt-row"><span>${esc(d.region || "Region")} Avg (All Realms)</span><b class="ft-s-45">${d.region_avg_c ? fmtGold(d.region_avg_c) : "--"}</b></div>
    <div class="tt-row"><span>Price Confidence</span><b>${d.confidence != null ? Math.round(d.confidence * 100) + "%" : "--"}${(d.flags || []).length ? " • " + esc(d.flags.join(", ").replace(/_/g, " ")) : ""}</b></div>`;
  tooltipEl.style.display = "block";
  tooltipEl.style.left = Math.min(window.innerWidth - 310, Math.max(12, e.clientX + 14)) + "px";
  tooltipEl.style.top = Math.min(window.innerHeight - 230, Math.max(12, e.clientY + 14)) + "px";
}
iconWrapEl.addEventListener("mouseenter", showTooltip);
iconWrapEl.addEventListener("mousemove", showTooltip);
iconWrapEl.addEventListener("mouseleave", () => { tooltipEl.style.display = "none"; });

  const WL_KEY = "ft_watchlist_v1";
  window._ftItemNames = window._ftItemNames || {};
  const getWL = () => { try { const raw = JSON.parse(localStorage.getItem(WL_KEY) || "[]"); return Array.isArray(raw) ? raw.filter(x => x && x.id) : []; } catch { return []; } };
  const setWL = (arr) => { try { localStorage.setItem(WL_KEY, JSON.stringify(arr)); } catch {} };
  const resolveName = (itemId, explicitName) => { const domName = (document.getElementById("itemName")?.textContent || "").trim(); const goodDom = domName && domName !== "Loading..." && domName !== "No data on this house yet" ? domName : ""; return explicitName || window._ftItemNames[itemId] || goodDom || ("#" + itemId); };
  window._ftRenderWatchlist = (curId, curName = "", syncSavedName = false) => {
    const barEl = document.getElementById("watchlistBar"); if (!barEl) return;
    const activeId = curId || currentItemId;
    const activeName = resolveName(activeId, curName);
    let wl = getWL();
    if (syncSavedName && activeName && !activeName.startsWith("#")) { wl = wl.map(x => String(x.id) === String(activeId) ? { id: x.id, name: activeName } : x); setWL(wl); }
    const pinned = wl.some(x => String(x.id) === String(activeId));
    const chips = wl.map(x => `<button type="button" class="watchlist-chip" data-wl-id="${esc(x.id)}">${esc(x.name || window._ftItemNames[x.id] || ("#" + x.id))}</button>`).join("");
    barEl.innerHTML = `<button type="button" class="watchlist-pin ${pinned ? "pinned" : ""}" id="wlPinBtn">${pinned ? "★ Pinned" : "☆ Pin Item"}</button>${chips || `<span class="ohlc-meta">Pin items for quick switching</span>`}`;
    barEl.querySelectorAll("[data-wl-id]").forEach(btn => { btn.onclick = () => openItem(Number(btn.dataset.wlId)); });
    const pinBtn = document.getElementById("wlPinBtn");
    if (pinBtn) { pinBtn.onclick = () => { const cur = getWL(); const already = cur.some(x => String(x.id) === String(activeId)); const nextList = already ? cur.filter(x => String(x.id) !== String(activeId)) : [...cur.filter(x => String(x.id) !== String(activeId)), { id: activeId, name: activeName }]; setWL(nextList); window._ftRenderWatchlist(activeId, activeName, false); }; }
  };
  const lastSavedItem = (() => { try { return parseInt(localStorage.getItem("ft_last_item_v1") || "0", 10); } catch { return 0; } })();
  const wlBoot = getWL();
  if (!_qItem) {
    if (lastSavedItem > 0) { currentItemId = lastSavedItem; }
    else if (wlBoot.length && wlBoot[0].id) { currentItemId = Number(wlBoot[0].id); }
    else { currentItemId = 12360; } // first visit: Arcanite Bar, a busy market, instead of an empty chart
  }
  window._ftRenderWatchlist(currentItemId, "", false);
  if (currentItemId > 0) { loadTicker(); } else { document.getElementById("itemName").textContent = "Search an item to begin"; document.getElementById("itemIdTag").textContent = "Ready"; document.getElementById("itemMeta").textContent = "Use the search bar above or pin items to your watchlist"; document.getElementById("priceBig").textContent = "--"; document.getElementById("priceChg").textContent = "--"; }
;
(function() {
  async function loadTrending() {
    try {
      const res = await fetch(`/api/movers?house_id=${currentHouseId}&limit=15`);
      if (!res.ok) return;
      const data = await res.json();
      const items = (data && data.items) || [];
      if (!items.length) return;

      let bar = document.getElementById("ftTrendingBar");
      if (!bar) {
        const pinBtn = document.getElementById("wlPinBtn");
        const anchor = (pinBtn && pinBtn.parentElement) || document.querySelector(".watchlist-bar");
        if (!anchor || !anchor.parentElement) return;
        bar = document.createElement("div");
        bar.id = "ftTrendingBar";
        bar.className = "trending-bar";
        anchor.parentElement.insertBefore(bar, anchor.nextSibling);
        bar.addEventListener("wheel", (e) => { if (e.deltaY !== 0) { e.preventDefault(); bar.scrollLeft += e.deltaY; } }, { passive: false });
      }

      const chips = items.map((it, idx) =>
        `<button type="button" class="trending-chip" data-trend-id="${it.item_id}" title="${fmtGold(it.last_c)} now (24h move)"><span class="trending-rank ${it.change_24h >= 0 ? "up" : "down"}">${it.change_24h >= 0 ? "▲" : "▼"} ${Math.abs(it.change_24h * 100).toFixed(0)}%</span>${esc(it.name)}</button>`
      ).join("");

      bar.innerHTML = `<span class="trending-label">📈 Biggest Movers (24h)</span>${chips}`;
      bar.querySelectorAll("[data-trend-id]").forEach(btn => {
        btn.onclick = () => {
          const id = Number(btn.dataset.trendId);
          if (typeof openItem === "function") openItem(id);
        };
      });
    } catch (e) {
      console.warn("Trending load failed:", e);
    }
  }

  window.addEventListener("load", () => {
    setTimeout(loadTrending, 350);
    setInterval(loadTrending, 300000);
  });
})();
;
(function(){
  const modal = document.getElementById("ftAddonModal");
  const btnOpen = document.getElementById("btnAddon");
  const btnClose = document.getElementById("ftAddonClose");
  // Price-file download for the realm you're looking at
  function openModal(){
    const a = document.getElementById("ftAddonData");
    if (a) a.href = `/api/addon/${currentHouseId}.zip`;
    const sel = document.getElementById("house");
    const r = document.getElementById("ftAddonRealm");
    if (r && sel && sel.selectedIndex >= 0) r.textContent = sel.options[sel.selectedIndex].text;
    modal.classList.add("open");
  }
  function closeModal(){ modal.classList.remove("open"); if (location.hash === "#addon") history.replaceState(null, "", location.pathname + location.search); }

  if (btnOpen) btnOpen.addEventListener("click", openModal);
  if (btnClose) btnClose.addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && modal.classList.contains("open")) closeModal(); });
  if (location.hash === "#addon") openModal();
})();

// Plain titles for route notes (the API sends codes).
const LVL_NOTE_TITLES = {
  ROUTE_GAP: "Gap in route", STALE_SYNC: "Old prices", PRICE_SPIKE: "Prices are high right now",
  OUT_OF_STOCK: "Out of stock", LOW_STOCK: "Low stock", LEFTOVERS: "Leftovers",
  TRAINER_ASSUMED: "Trainer recipes", VENDOR_PATTERNS: "Vendor patterns", DATA_SOURCES: "Where the data comes from",
  DROP_PATTERNS_SKIPPED: "Drop patterns", COOLDOWNS_EXCLUDED: "Cooldowns", RECIPES_SKIPPED: "Recipes left out",
  REUSED_CRAFTS: "Reused crafts", VENDOR_MATS: "Vendor materials", RECOVER_RULES: "Recover mode", SKIPPED_BY_YOU: "Your skips",
};
const LVL_ALERT_CODES = new Set(["LOW_STOCK", "OUT_OF_STOCK", "ROUTE_GAP", "PRICE_SPIKE", "STALE_SYNC"]);
function lvlNoteTitle(code) {
  return LVL_NOTE_TITLES[code] || String(code || "").toLowerCase().replace(/_/g, " ").replace(/^./, c => c.toUpperCase());
}
// Recipes the player chose to skip, per profession. Kept in this browser only.
const LVL_SKIP_KEY = "ft_lvl_skip_v2";
function lvlSkipMap() { try { const m = JSON.parse(localStorage.getItem(LVL_SKIP_KEY) || "{}"); return (m && typeof m === "object") ? m : {}; } catch { return {}; } }
function lvlSkips(prof) { const ids = lvlSkipMap()[prof]; return Array.isArray(ids) ? ids.filter(n => Number.isInteger(n)).slice(0, 200) : []; }
function lvlSetSkip(prof, id, on) {
  const m = lvlSkipMap(); const cur = new Set(lvlSkips(prof));
  if (on) cur.add(id); else cur.delete(id);
  m[prof] = [...cur];
  try { localStorage.setItem(LVL_SKIP_KEY, JSON.stringify(m)); } catch {}
}
async function loadLeveling() {
  const hid = document.getElementById("house").value;
  const prof = document.getElementById("lvlProf").value;
  const start = Math.max(1, Math.min(299, parseInt(document.getElementById("lvlStart").value || "1", 10)));
  const target = Math.max(start + 1, Math.min(300, parseInt(document.getElementById("lvlTarget").value || "300", 10)));
  const overpay = parseFloat(document.getElementById("lvlOverpay").value || "25");
  const baseline = document.getElementById("lvlBase").value;
  const mode = document.getElementById("lvlMode")?.value || "cheapest";
  document.getElementById("lvlOverpayVal").textContent = `+${overpay}%`;

  const skips = lvlSkips(prof);
  const url = `/api/leveling/${hid}/${encodeURIComponent(prof)}?start=${start}&target=${target}&max_overpay_pct=${overpay}&baseline=${baseline}&mode=${mode}&skip=${skips.join(",")}`;
  try {
    const res = await fetch(url);
    const d = await res.json();
    if (!res.ok) {   // v2: routes are paused until Forever skill-up data exists
      document.getElementById("lvlWarnings").textContent = d.detail || "Leveling routes are not available yet.";
      ["lvlTotalLive", "lvlTotalBase", "lvlOverpayPct", "lvlSnapAge"].forEach(id => { document.getElementById(id).textContent = "—"; });
      document.getElementById("lvlBracketsBody").innerHTML = "";
      document.getElementById("lvlShopBody").innerHTML = "";
      return;
    }

    const totLiveEl = document.getElementById("lvlTotalLive");
    if (d.total_live_c < 0) {
      totLiveEl.textContent = `+${fmtGold(-d.total_live_c)} profit`;
      totLiveEl.style.color = "#4ade80";
    } else {
      totLiveEl.textContent = fmtGold(d.total_live_c);
      totLiveEl.style.color = "";
    }
    document.getElementById("lvlTotalBase").textContent = fmtGold(d.total_base_c);
    let nowEl = document.getElementById("lvlTotalNow");
    if (!nowEl && totLiveEl.parentNode) {
      nowEl = document.createElement("div");
      nowEl.id = "lvlTotalNow";
      totLiveEl.parentNode.appendChild(nowEl);
    }
    if (nowEl) {
      const n = d.total_now_c;
      nowEl.className = n == null ? "ft-now" : (n < d.total_live_c ? "ft-now ft-now-lo" : (n > d.total_live_c ? "ft-now ft-now-hi" : "ft-now"));
      nowEl.title = "Every AH material on the shopping list bought off the listings up at the last scan";
      nowEl.textContent = n == null ? "" : (n < 0 ? `now +${fmtGold(-n)} profit` : `now ${d.now_complete ? "" : "≥"}${fmtGold(n)}${d.now_complete ? "" : " (not enough listed)"}`);
    }
    const pct = d.route_overpay_pct || 0;
    const pctEl = document.getElementById("lvlOverpayPct");
    pctEl.textContent = `${pct >= 0 ? "+" : ""}${pct}%`;
    pctEl.style.color = pct > overpay ? "#f87171" : (pct <= 0 ? "#4ade80" : "#fbbf24");
    document.getElementById("lvlSnapAge").textContent = d.snapshot_age_min != null ? `${d.snapshot_age_min}m ago` : "N/A";

    const wBox = document.getElementById("lvlWarnings");
    let skipBar = document.getElementById("lvlSkippedBar");
    const wBox0 = document.getElementById("lvlWarnings");
    if (!skipBar && wBox0 && wBox0.parentNode) {
      skipBar = document.createElement("div");
      skipBar.id = "lvlSkippedBar";
      skipBar.className = "lvl-skipped-bar";
      wBox0.parentNode.insertBefore(skipBar, wBox0);
    }
    if (skipBar) {
      const sk = d.skipped_by_you || [];
      skipBar.innerHTML = sk.length ? `<span class="lvl-skipped-label">Skipped by you:</span>` + sk.map(x =>
        `<button type="button" class="lvl-restore" data-restore-id="${Number(x.recipe_id)}" title="Put this recipe back and recalculate">${esc(x.name)} ✕</button>`).join("") : "";
      skipBar.querySelectorAll("[data-restore-id]").forEach(btn => btn.addEventListener("click", () => {
        lvlSetSkip(prof, Number(btn.dataset.restoreId), false);
        loadLeveling();
      }));
    }
    let riskBar = document.getElementById("lvlSmartRiskBar");
    if (!riskBar && wBox && wBox.parentNode) {
      riskBar = document.createElement("div");
      riskBar.id = "lvlSmartRiskBar";
      riskBar.style.marginBottom = "10px";
      wBox.parentNode.insertBefore(riskBar, wBox);
    }
    if (riskBar) {
      if (mode === "smart") {
        const rawC = d.total_raw_c != null ? d.total_raw_c : Math.max(0, d.total_live_c || 0);
        const recC = d.total_recovery_c != null ? d.total_recovery_c : Math.max(0, rawC - (d.total_live_c || 0));
        const recPct = d.recovery_pct != null ? d.recovery_pct : (rawC > 0 ? Math.round((recC / rawC) * 1000) / 10 : 0);
        const roiPct = d.roi_pct != null ? d.roi_pct : (rawC > 0 ? Math.round(((recC - rawC) / rawC) * 1000) / 10 : 0);
        const isProfit = (d.total_live_c || 0) < 0;
        let riskBadge = `<span class="ft-s-61">${recPct}% of buy-in recovered</span>`;
        if (isProfit) {
          if (roiPct < 15) {
            riskBadge = `<span class="ft-s-62">+${roiPct}% ROI · Thin Margin / High Risk</span>`;
          } else if (roiPct < 35) {
            riskBadge = `<span class="ft-s-63">+${roiPct}% ROI · Moderate Margin</span>`;
          } else {
            riskBadge = `<span class="ft-s-64">+${roiPct}% ROI · Strong Margin</span>`;
          }
        }
        const netTxt = isProfit
          ? `<span class="ft-s-65">+${fmtGold(-d.total_live_c)} profit</span>`
          : fmtGold(d.total_live_c);
        riskBar.innerHTML = `<div class="ft-s-66">
          <div><div class="ft-s-67">Upfront Buy-In Needed</div><div class="ft-s-68">${fmtGold(rawC)}</div></div>
          <div><div class="ft-s-67">Est. Recovery (Vendor)</div><div class="ft-s-69">${fmtGold(recC)}</div></div>
          <div><div class="ft-s-67">Est. Net Result</div><div class="ft-s-70">${netTxt}</div></div>
          <div><div class="ft-s-67">Capital Risk / Return</div><div class="ft-s-71">${riskBadge}</div></div>
        </div>`;
        riskBar.style.display = "block";
      } else {
        riskBar.innerHTML = "";
        riskBar.style.display = "none";
      }
    }
    // Things you need to act on sit above the route, one line each; the rest
    // (how the route was built) folds away below it.
    const ws = d.warnings || [];
    const isAlert = w => w.severity === "danger" || w.severity === "warning" || LVL_ALERT_CODES.has(w.code);
    wBox.innerHTML = ws.filter(isAlert).map(w => {
      const wCls = w.severity === "danger" ? "ft-warn-danger" : (w.severity === "warning" ? "ft-warn-warning" : "ft-warn-info");
      return `<div class="ft-warn ft-warn-compact ${wCls}"><b>${esc(lvlNoteTitle(w.code))}:</b> ${esc(w.message)}</div>`;
    }).join("");
    const notes = ws.filter(w => !isAlert(w) && w.code !== "SKIPPED_BY_YOU");
    const notesEl = document.getElementById("lvlNotes");
    if (notesEl) {
      notesEl.classList.toggle("hidden", !notes.length);
      document.getElementById("lvlNotesSum").textContent = `About this route (${notes.length} note${notes.length === 1 ? "" : "s"})`;
      document.getElementById("lvlNotesList").innerHTML = notes.map(w =>
        `<li><b>${esc(lvlNoteTitle(w.code))}</b> ${esc(w.message)}</li>`).join("");
    }

    const lvlBracketsEl = document.getElementById("lvlBracketsBody");
    lvlBracketsEl.innerHTML = (d.brackets || []).map((b, idx) => {
      const craftId = _ftResolveItemId(b);
      if (craftId) _ftRegisterItemName(b.name, craftId);
      const mats = (b.mats || []).map(m => {
        const mid = _ftResolveItemId(m);
        if (mid) _ftRegisterItemName(m.name, mid);
        const label = `${m.qty}x ${esc(m.name)}`;
        return `<a href="javascript:void(0)" data-mat-name="${encodeURIComponent(m.name || "")}" data-item-id="${mid}" class="ft-s-72">${label}</a>`;
      }).join(", ");
      const badge = b.over_cap ? ' <span class="ft-s-73">SPIKED</span>' : "";
      let srcBadge = ' <span class="ft-s-74">Trainer</span>';
      const patAttrs = (b.pattern_item_id || b.pattern_name)
        ? ` data-pattern-id="${Number(b.pattern_item_id || 0)}" data-pattern-name="${encodeURIComponent(b.pattern_name || "")}" title="Open ${String(b.pattern_name || "pattern").replace(/"/g, "&quot;")} in the terminal"`
        : "";
      if (b.pattern_source === "AH") {
        srcBadge = ` <span${patAttrs} class="ft-s-75">AH Pattern (${fmtGold(b.pattern_price_c || b.pattern_live_c)})</span>`;
      } else if (b.pattern_source === "Vendor") {
        srcBadge = ` <span${patAttrs} class="ft-s-76">Vendor Pattern (${b.pattern_price_known === false ? "price unknown" : fmtGold(b.pattern_price_c || b.pattern_live_c)})</span>`;
      }
      else if (b.pattern_source === "Trainer?") {
        srcBadge = ' <span class="ft-s-74" title="Assumed to be taught by your trainer; not confirmed yet in WoW Forever">Trainer?</span>';
      } else if (b.pattern_source === "Trainer") {
        srcBadge = ` <span class="ft-s-74" title="Confirmed taught by the trainer in WoW Forever">Trainer${b.pattern_live_c ? " (" + fmtGold(b.pattern_live_c) + ")" : ""}</span>`;
      } else if (b.pattern_source === "Drop") {
        srcBadge = ` <span${patAttrs} class="ft-s-73" title="Pattern isn't sold by vendors or listed on the AH: you have to find it">Drop Pattern</span>`;
      }
      return `<tr class="click-row" data-bracket-idx="${idx}" data-item-id="${craftId}" data-item-name="${encodeURIComponent(b.name || "")}">
        <td><b>${b.from_skill} → ${b.to_skill}</b></td>
        <td><b class="ft-s-72">${esc(b.name)}</b>${srcBadge}${badge} <button type="button" class="lvl-skip" data-skip-id="${Number(b.recipe_id)}" title="Leave this recipe out (for example, the pattern isn't in stock) and recalculate the route">Skip</button></td>
        <td>~${b.est_crafts}x</td>
        <td>${mode === "smart" && b.est_raw_c != null ? `<div class="ft-s-77">Buy-In: ${fmtGold(b.est_raw_c)}</div>` : ""}${b.est_live_c < 0 ? `<span class="ft-s-64">+${fmtGold(-b.est_live_c)} profit</span>` : fmtGold(b.est_live_c)}${b.est_recovery_c ? ` <span class="ft-s-78">(-${fmtGold(b.est_recovery_c)} ${esc(b.recovery_tag || "")})</span>` : ""}</td>
        <td class="ft-s-79">${mats}</td>
      </tr>`;
    }).join("") || '<tr><td colspan="5" class="ft-s-49">No route found for this range.</td></tr>';

    lvlBracketsEl.querySelectorAll("tr[data-bracket-idx]").forEach(tr => {
      tr.addEventListener("click", (ev) => {
        const sk = ev.target.closest("[data-skip-id]");
        if (sk) {
          ev.preventDefault();
          ev.stopPropagation();
          lvlSetSkip(document.getElementById("lvlProf").value, Number(sk.dataset.skipId), true);
          loadLeveling();
          return;
        }
        if (window.getSelection && String(window.getSelection()).length) return; // allow copying text without navigating
        const link = ev.target.closest("a[data-mat-name]");
        if (link) {
          ev.preventDefault();
          ev.stopPropagation();
          _ftOpenByIdOrName(link.dataset.itemId, decodeURIComponent(link.dataset.matName || ""));
          return;
        }
        const pat = ev.target.closest("[data-pattern-name]");
        if (pat) {
          ev.stopPropagation();
          _ftOpenByIdOrName(pat.dataset.patternId, decodeURIComponent(pat.dataset.patternName || ""));
          return;
        }
        _ftOpenByIdOrName(tr.dataset.itemId, decodeURIComponent(tr.dataset.itemName || ""));
      });
    });

    const lvlShopEl = document.getElementById("lvlShopBody");
    lvlShopEl.innerHTML = (d.shopping_list || []).map(m => {
      const matId = _ftResolveItemId(m);
      if (matId) _ftRegisterItemName(m.name, matId);
      let st = '<span class="ft-s-64">OK</span>';
      if (m.is_spiked) st = `<span class="ft-s-80">+${m.overpay_pct}% SPIKE</span>`;
      else if (m.low_stock) st = `<span class="ft-s-62">LOW (${m.avail_qty} AH)</span>`;
      return `<tr class="click-row" data-item-id="${matId}" data-item-name="${encodeURIComponent(m.name || "")}">
        <td><b class="ft-s-72">${esc(m.name)}</b></td>
        <td>${esc(m.source)}</td>
        <td>${m.qty_needed}</td>
        <td>${fmtGold(m.unit_live_c)}${m.source === "AH" && m.unit_now_c != null ? nowLine(m.unit_now_c, !m.short_now, m.unit_live_c) : ""}</td>
        <td>${fmtGold(m.max_buy_c)}</td>
        <td><b>${fmtGold(m.subtotal_live_c)}</b>${m.source === "AH" && m.subtotal_now_c != null ? nowLine(m.subtotal_now_c, !m.short_now, m.subtotal_live_c) : ""}</td>
        <td>${st}</td>
      </tr>`;
    }).join("");

    lvlShopEl.querySelectorAll("tr[data-item-name]").forEach(tr => {
      tr.addEventListener("click", () => {
        if (window.getSelection && String(window.getSelection()).length) return;
        _ftOpenByIdOrName(tr.dataset.itemId, decodeURIComponent(tr.dataset.itemName || ""));
      });
    });
    if (typeof recalcDeShuffle === "function") recalcDeShuffle();
  } catch (e) {
    console.error("Leveling load error:", e);
  }
}

["lvlProf", "lvlStart", "lvlTarget", "lvlBase", "lvlMode", "lvlOverpay"].forEach(id => {
  const el = document.getElementById(id);
  if (el) el.addEventListener("change", loadLeveling);
});
document.getElementById("lvlOverpay")?.addEventListener("input", e => {
  document.getElementById("lvlOverpayVal").textContent = `+${e.target.value}%`;
});
;
// ---- Disenchant (DE) value: shared renderer for the item screen and the Leveling DE Shuffle calculator ----
// All math runs server-side in disenchant.py (same code the leveling solver uses); the UI only renders it.
const DE_MIN_BATCH = 10;
let DE_TABLE = null;
let _deItemSeq = 0, _deCalcSeq = 0;

function deClampBatch(v, dflt) {
  const n = parseInt(v, 10);
  return Math.max(DE_MIN_BATCH, Math.min(1000, Number.isFinite(n) ? n : dflt));
}
function deSigned(c) { return (c > 0 ? "+" : "") + fmtGold(c); }
function deColor(c) { return c > 0 ? "var(--up)" : c < 0 ? "var(--down)" : "var(--muted)"; }

// res = disenchant.evaluate() output. Renders stat cards + outcome table + note.
function renderDeResult(res, els) {
  if (els.warn) { els.warn.textContent = res.table_warning ? `⚠ ${res.table_warning}` : ""; els.warn.hidden = !res.table_warning; }
  setSalvagerLabels(res.salvager_bonus_now, res.salvager_bonus_measured_n);
  const n = res.batch;
  const hasCost = res.cost_per_item_c > 0;
  const pp = res.prob_profit;
  const ppPct = pp == null ? null : Math.round(pp * 100);
  const ppPill = ppPct == null ? "pill-none" : ppPct >= 80 ? "pill-profit" : ppPct >= 50 ? "pill-tight" : "pill-loss";
  const card = (top, right, main, foot, color = "") => `
    <div class="stat-card">
      <div class="stat-top"><span>${top}</span><span>${right}</span></div>
      <div class="stat-main${!color ? "" : (color.includes("up") || color.includes("34d399") || color.includes("4ade80")) ? " ft-up" : (color.includes("down") || color.includes("fb7185") || color.includes("f87171")) ? " ft-down" : ""}">${main}</div>
      <div class="stat-foot">${foot}</div>
    </div>`;
  els.stats.innerHTML =
    card("Expected Net", `${n} DEs`,
      hasCost ? deSigned(res.batch_net_ev_c) : fmtGold(res.batch_gross_ev_c),
      `<span>${fmtGold(res.ev_per_de_c)} / DE</span><span>${hasCost ? `cost ${fmtGold(res.batch_cost_c)}` : "no cost entered"}</span>`,
      hasCost ? deColor(res.batch_net_ev_c) : "") +
    card("Safe Profit", "9 in 10 batches",
      hasCost ? deSigned(res.batch_safe_net_c) : fmtGold(res.batch_safe_net_c),
      `<span>lower of live / 7D avg</span><span>10th pct roll</span>`,
      hasCost ? deColor(res.batch_safe_net_c) : "") +
    card("Chance of Profit", `${n}-item batch`,
      ppPct == null ? "—" : `<span class="pill ${ppPill} ft-s-81">${ppPct}%</span>`,
      `<span>single DE: ${res.single_de_prob_profit == null ? "—" : Math.round(res.single_de_prob_profit * 100) + "%"}</span><span>${ppPct == null ? "enter a cost" : "simulated"}</span>`) +
    card("Likely Range", "10th – 90th pct",
      `${hasCost ? deSigned(res.batch_net_p10_c) : fmtGold(res.batch_gross_p10_c)} <span class="ft-s-82">to</span> ${hasCost ? deSigned(res.batch_net_p90_c) : fmtGold(res.batch_gross_p90_c)}`,
      `<span>break-even buy ${fmtGold(res.break_even_buy_c)}</span><span>safe max ${fmtGold(res.safe_max_buy_c)}</span>`);

  els.body.innerHTML = (res.outcomes || []).map(o => `
    <tr class="click-row" data-open-item="${Number(o.item_id)}">
      <td><span class="de-name">${esc(o.name)}</span>${o.observed ? ` <span class="pill pill-none" title="Times this material was logged from Forever disenchants in this band">seen ${o.observed}×</span>` : ""}</td>
      <td class="num">${(o.prob * 100).toFixed(o.prob < 0.01 ? 1 : 0)}%</td>
      <td class="num">${o.salvager_bonus ? `<span title="With the Arcane Salvager: about ${Number(o.avg_qty).toFixed(2)} on average (logged Salvager disenchants, and the table plus the Salvager's ${salvPct(res.salvager_bonus)} bonus)">${Number(o.avg_qty).toFixed(2)} <span class="salv-tag">Salvager</span></span>` : (o.qty_min === o.qty_max ? o.qty_min : `${o.qty_min}–${o.qty_max}`)}</td>
      <td class="num">${o.live_c ? fmtGold(o.live_c) : '<span class="pill pill-none">No AH data</span>'}</td>
      <td class="num">${o.avg7d_c ? fmtGold(o.avg7d_c) : "—"}</td>
      <td class="num">${o.live_c ? fmtGold(o.net_c) : "—"}</td>
      <td class="num">${fmtGold(o.ev_per_de_c)}</td>
      <td class="num">${o.expected_qty_batch}×</td>
    </tr>`).join("");

  if (els.note) {
    const srcPill = res.odds_source === "forever" ? "pill-profit" : res.odds_source === "blended" ? "pill-tight" : "pill-none";
    const tail = (res.missing_prices || []).length
      ? `No AH data on this house for ${esc(res.missing_prices.join(", "))}, so it's valued at 0 and EV is understated.`
      : `Each of the ${n} items rolls independently; ranges come from simulating the batch, not just averaging. Click a material to open its chart.`;
    els.note.innerHTML = `<span class="pill ${srcPill}">Odds</span> ${esc(res.odds_label || "")}<br>${tail}`;
  }
}

// ---------- Item screen ----------
let _deBasis = "buy";
function renderItemDisenchant(d) {
  const cardEl = document.getElementById("deCard");
  if (!cardEl) return;
  const de = d && d.disenchant;
  if (!de || !de.can_de) { cardEl.classList.add("hidden"); return; }
  cardEl.classList.remove("hidden");
  // Only offer the craft basis when every reagent is priced (status "NO DATA" means some cost was counted as 0).
  const craftC = d?.this_recipe && d.this_recipe.status !== "NO DATA" ? Number(d.this_recipe.craft_cost_c || 0) : 0;
  const craftBtn = document.getElementById("deBasisCraft");
  if (craftBtn) {
    craftBtn.disabled = !craftC;
    craftBtn.title = craftC ? "Cost = what it costs to craft this item at live reagent prices"
      : (d?.this_recipe ? "Craft cost unavailable: some reagents have no price on this house" : "No known recipe for this item");
  }
  if (!craftC && _deBasis === "craft") _deBasis = "buy";
  document.querySelectorAll("#deBasisGroup button").forEach(b => b.classList.toggle("active", b.dataset.basis === _deBasis));
  document.getElementById("deTitle").textContent = `Disenchant Value — ${de.kind_label}${de.required_level ? `, requires level ${de.required_level}` : ""}`;
  document.getElementById("deSub").textContent =
    `DE table: requires level ${(de.req_band || de.band)[0]}–${(de.req_band || de.band)[1]} (item level ${de.ilvl}) • cost basis: ${_deBasis === "craft" ? `craft cost ${fmtGold(craftC)}` : `Clean Floor ${fmtGold(d.latest?.p5_copper || 0)}`} • 5% AH cut on mats`;
  const batch = deClampBatch(document.getElementById("deItemBatch")?.value, DE_MIN_BATCH);
  const els = { stats: document.getElementById("deItemStats"), body: document.getElementById("deItemBody"), note: document.getElementById("deItemNote"), warn: document.getElementById("deItemWarn") };
  if (batch === de.batch && _deBasis === "buy") { renderDeResult(de, els); return; }
  refreshItemDisenchant();
}

async function refreshItemDisenchant() {
  const d = lastData;
  if (!d || !d.disenchant || !d.disenchant.can_de) return;
  const seq = ++_deItemSeq;
  const batchEl = document.getElementById("deItemBatch");
  const batch = deClampBatch(batchEl?.value, DE_MIN_BATCH);
  const craftOk = d?.this_recipe && d.this_recipe.status !== "NO DATA";
  const cost = _deBasis === "craft" && craftOk ? Number(d.this_recipe.craft_cost_c || 0) : Number(d.latest?.p5_copper || 0);
  try {
    const r = await fetch(`/api/disenchant/${currentHouseId}/item/${d.item_id}?batch=${batch}&cost_c=${Math.round(cost)}`);
    if (!r.ok || seq !== _deItemSeq || lastData !== d) return;
    const res = await r.json();
    if (!res.can_de) return;
    renderDeResult(res, { stats: document.getElementById("deItemStats"), body: document.getElementById("deItemBody"), note: document.getElementById("deItemNote"), warn: document.getElementById("deItemWarn") });
  } catch {}
}

(function initItemDisenchant() {
  const batchEl = document.getElementById("deItemBatch");
  let t = null;
  batchEl?.addEventListener("input", () => { clearTimeout(t); t = setTimeout(refreshItemDisenchant, 250); });
  batchEl?.addEventListener("change", () => { batchEl.value = deClampBatch(batchEl.value, DE_MIN_BATCH); refreshItemDisenchant(); });
  document.querySelectorAll("#deBasisGroup button").forEach(btn => btn.addEventListener("click", () => {
    if (btn.disabled) return;
    _deBasis = btn.dataset.basis;
    renderItemDisenchant(lastData);
  }));
})();

// ---------- Leveling page: DE Shuffle calculator ----------
async function deLoadTable() {
  if (DE_TABLE) return DE_TABLE;
  try {
    const r = await fetch("/api/disenchant/table");
    if (r.ok) {
      const j = await r.json();
      DE_TABLE = j.kinds || null;
      setSalvagerLabels(j.salvager_dust_bonus, j.salvager_bonus_measured_n);
    }
  } catch {}
  return DE_TABLE;
}

function deFillBands() {
  const type = document.getElementById("deType")?.value || "armor";
  const sel = document.getElementById("deBand");
  if (!sel || !DE_TABLE) return;
  const bands = DE_TABLE[type] || [];
  const prev = sel.value;
  sel.innerHTML = bands.map((b, i) => `<option value="${i}">Requires level ${b.req_min}–${b.req_max}</option>`).join("");
  sel.value = prev !== "" && Number(prev) < bands.length ? prev : String(bands.length - 1);
}

async function recalcDeShuffle() {
  const cardEl = document.getElementById("deShuffleCard");
  if (!cardEl || cardEl.offsetParent === null) return; // only while the Disenchanting view is visible
  const note = document.getElementById("deShuffleNote");
  if (!(await deLoadTable())) { if (note) note.textContent = "Could not load disenchant tables."; return; }
  if (!document.getElementById("deBand")?.options.length) deFillBands();
  const seq = ++_deCalcSeq;
  const type = document.getElementById("deType")?.value || "armor";
  const band = (DE_TABLE[type] || [])[parseInt(document.getElementById("deBand")?.value || "0", 10) || 0];
  if (!band) return;
  const batch = deClampBatch(document.getElementById("deBatchQty")?.value, 25);
  const costC = Math.max(0, Math.round((parseFloat(document.getElementById("deCostG")?.value || "0") || 0) * 10000));
  try {
    const r = await fetch(`/api/disenchant/${currentHouseId}/calc?kind=${type}&ilvl=${band.ilvl_min}&batch=${batch}&cost_c=${costC}&salvager=${deSalvager()}`);
    if (seq !== _deCalcSeq) return;
    if (!r.ok) { if (note) note.textContent = "DE estimate unavailable right now."; return; }
    const res = await r.json();
    if (seq !== _deCalcSeq) return;
    renderDeResult(res, { stats: document.getElementById("deShuffleSummary"), body: document.getElementById("deShuffleBody"), note, warn: document.getElementById("deShuffleWarn") });
  } catch { if (note) note.textContent = "DE estimate unavailable right now."; }
}

(function initDeShuffle() {
  deLoadTable().then(() => { deFillBands(); recalcDeShuffle(); });
  document.getElementById("deType")?.addEventListener("change", () => { deFillBands(); recalcDeShuffle(); });
  document.getElementById("deBand")?.addEventListener("change", recalcDeShuffle);
  let t = null;
  ["deBatchQty", "deCostG"].forEach(id => document.getElementById(id)?.addEventListener("input", () => { clearTimeout(t); t = setTimeout(recalcDeShuffle, 250); }));
  const bq = document.getElementById("deBatchQty");
  bq?.addEventListener("change", () => { bq.value = deClampBatch(bq.value, 25); recalcDeShuffle(); });
  // Prices differ per house; gold format changes the display.
  document.getElementById("house")?.addEventListener("change", () => setTimeout(recalcDeShuffle, 0));
  document.getElementById("btnFmt")?.addEventListener("click", () => setTimeout(recalcDeShuffle, 0));
})();

;
(function respectReducedMotion() {
  const v = document.getElementById("brandLogo");
  if (v && window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    v.removeAttribute("autoplay");
    try { v.pause(); } catch {}
  }
})();

(function bindCspSafeHandlers() {
  const brand = document.getElementById("brandHomeLink");
  if (brand) {
    brand.addEventListener("click", (event) => {
      if (!event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey) {
        event.preventDefault();
        showView("terminal");
      }
    });
  }
  document.getElementById("enchantSlot")?.addEventListener("change", () => {
    if (typeof renderEnchantsTable === "function") renderEnchantsTable();
  });
  document.getElementById("enchantRole")?.addEventListener("change", () => {
    if (typeof renderEnchantsTable === "function") renderEnchantsTable();
  });
  document.getElementById("demandFilter")?.addEventListener("change", () => {
    if (typeof renderCraftsTable === "function") renderCraftsTable();
  });
  document.getElementById("craftSort")?.addEventListener("change", () => {
    if (typeof renderCraftsTable === "function") renderCraftsTable();
  });
  document.addEventListener("click", (event) => {
    const row = event.target.closest("[data-open-item]");
    if (!row) return;
    const id = Number(row.dataset.openItem);
    if (id > 0 && typeof openItem === "function") openItem(id);
  });
})();


// ---- Disenchanting tab: Arcane Salvager flag, kept in this browser ----
// Two checkboxes (top of the tab, and in the calculator) stay in step.
const SALV_BOXES = ["deSalvager", "deSalvagerCalc"];
function deSalvager() { return SALV_BOXES.some(id => document.getElementById(id)?.checked); }
(function initSalvager() {
  let on = false;
  try { on = localStorage.getItem("ft_salvager") === "1"; } catch {}
  SALV_BOXES.forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.checked = on;
    el.addEventListener("change", () => {
      SALV_BOXES.forEach(o => { const x = document.getElementById(o); if (x) x.checked = el.checked; });
      try { localStorage.setItem("ft_salvager", el.checked ? "1" : "0"); } catch {}
      // The calculator and the craft list's profit odds use the Salvager bonus; the page
      // stays where it is while they update.
      const y = window.scrollY;
      Promise.all([recalcDeShuffle(), loadDeCraft()]).finally(() => { if (Math.abs(window.scrollY - y) > 2) window.scrollTo(0, y); });
    });
  });
})();

// ---- Cheapest to craft for disenchanting, per required-level bracket ----
async function loadDeCraft() {
  const body = document.getElementById("dcBody");
  if (!body) return;
  if (body.querySelector("tr.click-row")) body.classList.add("ft-reloading");   // keep the rows (and the page height) while loading
  else body.innerHTML = `<tr><td colspan="6" class="ft-muted">Loading…</td></tr>`;
  const filt = (document.getElementById("dcFilter")?.value || "").trim().toLowerCase();
  const per = parseInt(document.getElementById("dcPer")?.value || "10", 10) || 10;
  let d;
  try {
    // with a name filter, fetch every item per bracket and filter here
    const salv = deSalvager() ? "&salvager=true" : "";
    const r = await fetch(`/api/disenchant/${currentHouseId}/craft?per_bracket=${filt ? 50 : per}${salv}`);
    if (!r.ok) throw new Error(r.status);
    d = await r.json();
  } catch {
    body.classList.remove("ft-reloading");
    body.innerHTML = `<tr><td colspan="6" class="ft-muted">Couldn't load craft costs right now.</td></tr>`;
    return;
  }
  body.classList.remove("ft-reloading");
  document.getElementById("dcNote").textContent = d.note;
  if (filt) d.brackets = d.brackets.map(b => ({ ...b, items: b.items.filter(e => e.name.toLowerCase().includes(filt)).slice(0, per) }))
                                   .filter(b => b.items.length);
  if (!d.brackets.length) { body.innerHTML = `<tr><td colspan="6" class="ft-muted">${filt ? "No reliably profitable craft matches that name right now." : "Nothing is reliably profitable to craft and disenchant on this realm right now."}</td></tr>`; return; }
  body.innerHTML = d.brackets.map(b => `<tr class="dc-bracket"><td colspan="6">Requires level ${Number(b.req_min)}–${Number(b.req_max)} <span class="ft-muted">• ${Number(b.count)} reliably profitable</span></td></tr>` +
    b.items.map(e => `<tr class="click-row" data-open-item="${Number(e.item_id)}">
      <td><div class="ft-s-51">${e.icon_url ? `<img class="res-icon" src="${esc(e.icon_url)}" alt="" loading="lazy" width="26" height="26"/>` : ""}<div><b>${esc(e.name)}</b><div class="ft-s-52">${esc(e.kind_label)} • item level ${Number(e.ilvl)}</div></div></div></td>
      <td>${esc(e.profession)}</td>
      <td class="num">${Number(e.required_level)}</td>
      <td class="num"><b>${fmtGold(e.craft_c)}</b><div class="ft-now" title="The 3-day typical cost the rest of the site uses">typical ${fmtGold(e.typical_c)}</div></td>
      <td class="num"><b class="up">+${fmtGold(e.net_ev_c)}</b><div class="ft-now" title="Share of ${Number(d.batch)}-disenchant sessions that end in profit">${Math.round(Number(e.prob_profit) * 100)}% of sessions profit</div></td>
      <td class="num"><button type="button" class="dc-calc" data-dc-kind="${esc(e.kind)}" data-dc-ilvl="${Number(e.ilvl)}" data-dc-cost="${Number(e.craft_c)}" data-dc-name="${esc(e.name)}" title="Send this craft cost to the disenchant calculator below">Calculate ↓</button></td></tr>`).join("")).join("");
}
(function initDeCraft() {
  let t;
  document.getElementById("dcFilter")?.addEventListener("input", () => { clearTimeout(t); t = setTimeout(loadDeCraft, 300); });
  document.getElementById("dcPer")?.addEventListener("change", loadDeCraft);
  document.getElementById("dcBody")?.addEventListener("click", async ev => {
    const btn = ev.target.closest("[data-dc-calc], .dc-calc");
    if (!btn) return;
    ev.stopPropagation();                       // don't open the item page
    if (!(await deLoadTable())) return;
    const kind = btn.dataset.dcKind, ilvl = Number(btn.dataset.dcIlvl);
    const typeEl = document.getElementById("deType");
    if (typeEl) typeEl.value = kind;
    deFillBands();
    const idx = (DE_TABLE[kind] || []).findIndex(b => b.ilvl_min <= ilvl && ilvl <= b.ilvl_max);
    if (idx >= 0) document.getElementById("deBand").value = String(idx);
    document.getElementById("deCostG").value = (Number(btn.dataset.dcCost) / 10000).toFixed(2);
    document.getElementById("deShuffleCard")?.scrollIntoView({ behavior: "smooth", block: "start" });
    recalcDeShuffle();
  }, true);
})();

// ---- Raid consumables: buy now on the AH vs craft now ----
// The list lives in this browser only (localStorage), never on our server.
const CS_KEY = "ft_consumes_v2";
// Role kits for a ~3 hour raid night (WoW: Forever, checked against live item ids
// Dec 2026). Counts: flask lasts 2h through death; 30-min elixirs x6, 1-hour x3,
// food x12, weapon stones/oils x6, plus potions for boss pulls. One crit elixir
// only (crit doesn't stack); one Well Fed buff; Natural flasks only work in
// Mount Hyjal / Hyjal Summit / Barrow Deeps, so they sit in the extras.
const CS_KITS = [
  ["Tank", "Warrior, Bear, Prot Paladin", [
    [13510, 1, "Flask of the Titans"], [250329, 6, "Elixir of the Phalanx"], [13453, 3, "Elixir of Brute Force"],
    [20004, 3, "Major Troll's Blood Elixir"], [9088, 6, "Gift of Arthas"], [250068, 12, "Savory Turtle Stew"],
    [12404, 6, "Dense Sharpening Stone"], [13455, 4, "Greater Stoneshield Potion"], [13446, 4, "Major Healing Potion"],
    [5634, 2, "Free Action Potion"]]],
  ["Physical DPS", "Warrior, Rogue, Feral, Hunter", [
    [13510, 1, "Flask of the Titans"], [13452, 6, "Elixir of the Mongoose"], [246948, 9, "Distilled Firewater"],
    [20452, 12, "Smoked Desert Dumplings"], [18262, 6, "Elemental Sharpening Stone"], [250943, 4, "Major Frenzy Potion"],
    [13446, 2, "Major Healing Potion"], [5634, 2, "Free Action Potion"]]],
  ["Caster", "Mage, Warlock, Shadow, Balance, Elemental", [
    [13512, 1, "Flask of Supreme Power"], [13454, 3, "Greater Arcane Elixir"], [250337, 6, "Elixir of the Owl"],
    [13933, 12, "Lobster Stew"], [20749, 6, "Brilliant Wizard Oil"], [250937, 4, "Major Spellblasting Potion"],
    [13444, 6, "Major Mana Potion"], [13446, 2, "Major Healing Potion"]]],
  ["Healer", "Priest, Paladin, Shaman, Druid", [
    [13511, 1, "Flask of Distilled Wisdom"], [250333, 6, "Greater Cleric's Elixir"], [250341, 6, "Greater Mageblood Elixir"],
    [249870, 12, "Sage's Tea"], [20748, 6, "Brilliant Mana Oil"], [13444, 8, "Major Mana Potion"],
    [250949, 3, "Major Mender's Potion"], [20520, 4, "Dark Rune"]]],
];
// Single adds, for swaps the kits can't guess (spell school, Str vs Agi, fight-specific).
const CS_PRESETS = [
  ["Flasks", [[274274, "Natural Aggression"], [274273, "Natural Accuracy"], [274276, "Natural Swiftness"], [274275, "Natural Precision"], [13513, "Chromatic Resist"]]],
  ["Elixirs", [[250351, "Grizzly"], [250350, "Ferocity"], [250328, "Cunning"], [9187, "Gr. Agility"], [250335, "Gr. Fortitude"], [13445, "Gr. Defense"],
    [9264, "Shadow Power"], [250343, "Nature Power"], [17708, "Frost Power"], [250338, "Sages (Spirit)"], [13447, "the Sages"], [12820, "Winterfall Firewater"]]],
  ["Potions", [[13442, "Mighty Rage"], [13457, "Gr. Fire Prot"], [13456, "Gr. Frost Prot"], [13458, "Gr. Nature Prot"], [13459, "Gr. Shadow Prot"], [13461, "Gr. Arcane Prot"],
    [3387, "Limited Invuln"], [13462, "Purification"]]],
  ["Food", [[250072, "Swiftstrike Steak"], [13935, "Baked Salmon"], [13928, "Grilled Squid"], [13931, "Nightfin Soup"], [21023, "Chimaerok Chops"], [12217, "Dragonbreath Chili"]]],
  ["Stones", [[12643, "Dense Weightstone"]]],
];
// A kit puts its items on the list at 1 each (items already there keep their count);
// you type how many you want on each row.
function csAddKit(ids) {
  const l = csLoad();
  for (const id of ids) if (!l.some(x => x.id === id) && l.length < 40) l.push({ id, qty: 1 });
  csSave(l); loadConsumes();
}
function csLoad() { try { const l = JSON.parse(localStorage.getItem(CS_KEY) || "[]"); return Array.isArray(l) ? l.filter(x => Number.isInteger(x.id) && Number.isInteger(x.qty)).map(x => ({ id: x.id, qty: x.qty, ...(x.pick === "a" || x.pick === "c" ? { pick: x.pick } : {}) })).slice(0, 40) : []; } catch { return []; } }
function csSave(l) { try { localStorage.setItem(CS_KEY, JSON.stringify(l)); } catch {} }
function csAdd(id, qty) {
  const l = csLoad(); const e = l.find(x => x.id === id);
  if (e) e.qty = Math.min(1000, e.qty + qty); else l.push({ id, qty });
  csSave(l); loadConsumes();
}
let _csTimer = null, _csSeq = 0;

async function loadConsumes() {
  const pre = document.getElementById("csPresets");
  if (pre && !pre.dataset.built) {
    pre.innerHTML = `<div class="cs-kits">` + CS_KITS.map(([role, who, xs], k) =>
      `<button type="button" class="cs-kit" data-cs-kit="${k}" title="${esc(xs.map(([, , n]) => n).join("\n"))}"><b>+ ${esc(role)} kit</b><span>${esc(who)}</span></button>`).join("") +
      `</div><div class="cs-kitnote ft-muted">A kit adds that role's usual raid consumables to your list. Type how many you want of each in the Qty box. Hover a kit to see what's in it.</div>` +
      CS_PRESETS.map(([g, xs]) => `<div class="cs-group"><span class="cs-glabel">${esc(g)}</span>` +
      xs.map(([id, n]) => `<button type="button" class="cs-chip" data-cs-add="${Number(id)}" title="Add 1 (Shift: add 10)">+ ${esc(n)}</button>`).join("") + `</div>`).join("");
    pre.dataset.built = "1";
  }
  const list = csLoad();
  const body = document.getElementById("csBody"), mats = document.getElementById("csMats"), tot = document.getElementById("csTotals");
  if (!list.length) {
    body.innerHTML = `<tr><td colspan="6" class="ft-muted">Your list is empty. Tap a role kit above, or search and add items one at a time.</td></tr>`;
    mats.innerHTML = ""; tot.innerHTML = ""; document.getElementById("csAsOf").textContent = "";
    return;
  }
  const seq = ++_csSeq;
  let d;
  try {
    const picks = list.filter(x => x.pick).map(x => `${x.id}:${x.pick}`).join(",");
    const r = await fetch(`/api/consumes/${currentHouseId}?items=${list.map(x => `${x.id}:${x.qty}`).join(",")}${picks ? `&pick=${picks}` : ""}`);
    if (!r.ok) throw new Error(r.status);
    d = await r.json();
  } catch {
    body.innerHTML = `<tr><td colspan="6" class="ft-muted">Couldn't price your list right now. Try again in a minute.</td></tr>`;
    return;
  }
  if (seq !== _csSeq) return;
  const t = d.totals;
  const card = (title, sub, val, note, cls = "") => `<div class="stat-card ${cls}"><div class="stat-top"><span>${title}</span><span>${sub}</span></div><div class="stat-main">${val}</div><div class="table-sub">${note}</div></div>`;
  const anyPicked = list.some(x => x.pick);
  tot.innerHTML =
    card("Your Total", `${t.mine_buying} buy • ${t.mine_crafting} craft`, fmtGold(t.mine),
         (t.mine_complete ? (t.mine === t.best ? "Your picks are the cheapest mix" : `${fmtGold(t.mine - t.best)} more than the cheapest mix`) : "Some items are short on the AH (see list)") +
         (anyPicked ? ` • <button type="button" class="cs-reset" id="csResetPicks">reset to cheapest</button>` : ""), "cs-mine") +
    card("Buy It All on the AH", "right now", fmtGold(t.ah), t.ah_complete ? "Everything is listed" : "Not enough listed for some items: total covers what is listed") +
    card("Craft It All", "materials bought now", t.craft ? fmtGold(t.craft) : "--",
         !t.craft_covers_all ? "Some items can't be crafted (see list)" : t.craft_complete ? "Every material is listed" : "Some materials are short on the AH") +
    card("Cheapest Mix", "best of each line", fmtGold(t.best), (t.ah > t.best ? `Saves ${fmtGold(t.ah - t.best)} vs buying it all` : "Buying on the AH is cheapest") +
         (t.best_complete ? "" : " • some items short (see list)"), "cs-best");
  document.getElementById("csAsOf").textContent = d.as_of ? `Prices from the latest Blizzard AH snapshot (${new Date(d.as_of).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })})` : "";
  const each = (c, n) => n > 0 ? `<div class="cs-each">${fmtGold(Math.round(c / n))} each</div>` : "";
  body.innerHTML = d.lines.map(l => {
    const useCraft = l.cheaper === "craft";
    const hasAh = l.ah.filled > 0, hasCraft = !!l.craft;
    const tie = hasAh && hasCraft && l.ah.cost === l.craft.cost;
    const choice = l.chosen || l.cheaper, iid = Number(l.item_id);
    const box = (how, label) => (hasAh && hasCraft)
      ? `<label class="cs-choose${choice === (how === "a" ? "ah" : "craft") ? "" : " cs-off"}"><input type="radio" name="cs-pick-${iid}" data-cs-choose="${iid}" value="${how}" ${choice === (how === "a" ? "ah" : "craft") ? "checked" : ""} aria-label="${label} ${esc(l.name)}"/><span class="cs-price${(how === "a" ? !useCraft : useCraft) && !tie ? " cs-win" : ""}">`
      : `<span class="cs-price${(how === "a" ? !useCraft : useCraft) && hasAh && hasCraft && !tie ? " cs-win" : ""}">`;
    const boxEnd = (hasAh && hasCraft) ? `</span></label>` : `</span>`;
    let ah = `<span class="ft-muted">none listed</span>`;
    if (hasAh) ah = `${box("a", "Buy")}${fmtGold(l.ah.cost)}${boxEnd}${each(l.ah.cost, l.ah.filled)}` +
      (l.ah.short ? `<div class="cs-warn">only ${Number(l.ah.filled)} listed</div>` : "");
    let cr = `<span class="ft-muted">not craftable</span>`;
    if (hasCraft) {
      cr = `${box("c", "Craft")}${fmtGold(l.craft.cost)}${boxEnd}${each(l.craft.cost, l.qty)}`;
      if (l.craft.short_mats.length) cr += `<div class="cs-warn">short: ${esc(l.craft.short_mats.join(", "))}</div>`;
      if (l.craft.farm.length) cr += `<div class="cs-note">+ farm ${esc(l.craft.farm.map(f => `${f.qty} ${f.name}`).join(", "))}</div>`;
      if (l.crafts && Number(l.crafts) !== Number(l.qty)) cr += `<div class="cs-note">${Number(l.crafts)} crafts</div>`;
    }
    // Cheaper: which way wins and by how much, only when both sides are fully priced.
    let verdict;
    if (!hasCraft) verdict = hasAh ? `<span class="pill pill-none">Buy</span><div class="cs-note">only option</div>` : `<span class="ft-muted">--</span>`;
    else if (!hasAh) verdict = `<span class="pill pill-profit">Craft</span><div class="cs-note">none on the AH</div>`;
    else {
      const both = l.craft.complete && !l.ah.short;
      const diff = Math.abs(l.ah.cost - l.craft.cost);
      verdict = (useCraft ? `<span class="pill pill-profit">Craft</span>` : `<span class="pill pill-none">Buy</span>`) +
        (both ? (diff > 0 ? `<div class="cs-save">saves ${fmtGold(diff)}</div>` : `<div class="cs-note">same price</div>`)
              : `<div class="cs-note">some prices short</div>`);
    }
    return `<tr>
      <td><div class="ft-s-51">${l.icon_url ? `<img class="res-icon" src="${esc(l.icon_url)}" alt="" loading="lazy" width="28" height="28"/>` : ""}<span class="cs-open click-link" data-open-item="${Number(l.item_id)}"><b>${esc(l.name)}</b></span></div></td>
      <td class="num"><input type="number" class="cs-qty" min="1" max="1000" value="${Number(l.qty)}" data-cs-qty="${Number(l.item_id)}" aria-label="How many ${esc(l.name)}" /></td>
      <td class="num">${ah}</td><td class="num">${cr}</td><td class="cs-verdict">${verdict}</td>
      <td><button type="button" class="cs-del" data-cs-del="${Number(l.item_id)}" aria-label="Remove">✕</button></td></tr>`;
  }).join("");
  const where = { buy: "AH", vendor: "Vendor", farm: "Farm (soulbound)" };
  mats.innerHTML = d.materials.length ? d.materials.map(m => `<tr>
      <td><div class="ft-s-51">${m.icon_url ? `<img class="res-icon" src="${esc(m.icon_url)}" alt="" loading="lazy" width="24" height="24"/>` : ""}<span>${esc(m.name)}</span></div></td>
      <td class="num">${Number(m.need)}</td>
      <td>${where[m.how] || esc(m.how)}${m.how === "buy" && m.short ? `<div class="cs-warn">only ${Number(m.filled)} listed</div>` : ""}</td>
      <td class="num">${m.how === "farm" ? "--" : fmtGold(m.cost)}</td>
      <td class="num">${m.how === "buy" && m.top_unit ? fmtGold(m.top_unit) : m.how === "vendor" ? fmtGold(m.unit) : "--"}</td></tr>`).join("")
    : `<tr><td colspan="5" class="ft-muted">You're not crafting anything on your list: tick Craft on an item to see its materials.</td></tr>`;
}

(function initConsumes() {
  const view = document.getElementById("viewConsumes");
  if (!view) return;
  view.addEventListener("click", ev => {
    const add = ev.target.closest("[data-cs-add]");
    if (add) { csAdd(Number(add.dataset.csAdd), ev.shiftKey ? 10 : 1); return; }
    const kit = ev.target.closest("[data-cs-kit]");
    if (kit) { const k = CS_KITS[Number(kit.dataset.csKit)]; if (k) csAddKit(k[2].map(([id]) => id)); return; }
    const del = ev.target.closest("[data-cs-del]");
    if (del) { csSave(csLoad().filter(x => x.id !== Number(del.dataset.csDel))); loadConsumes(); return; }
    const pick = ev.target.closest("[data-cs-pick]");
    if (pick) {
      csAdd(Number(pick.dataset.csPick), 1);
      document.getElementById("csResults").classList.add("hidden");
      document.getElementById("csSearch").value = "";
    }
  });
  view.addEventListener("change", ev => {
    const c = ev.target.closest("[data-cs-choose]");
    if (!c) return;
    const l = csLoad(); const e = l.find(x => x.id === Number(c.dataset.csChoose));
    if (e) { e.pick = c.value === "c" ? "c" : "a"; csSave(l); loadConsumes(); }
  });
  view.addEventListener("click", ev => {
    if (!ev.target.closest("#csResetPicks")) return;
    csSave(csLoad().map(({ id, qty }) => ({ id, qty }))); loadConsumes();
  });
  let qtyTimer = null;
  view.addEventListener("input", ev => {
    const q = ev.target.closest("[data-cs-qty]");
    if (!q || !(parseInt(q.value, 10) > 0)) return;
    clearTimeout(qtyTimer);
    qtyTimer = setTimeout(() => q.dispatchEvent(new Event("change", { bubbles: true })), 600);
  });
  view.addEventListener("change", ev => {
    const q = ev.target.closest("[data-cs-qty]");
    if (!q) return;
    clearTimeout(qtyTimer);
    const n = Math.max(1, Math.min(1000, parseInt(q.value, 10) || 1));
    const l = csLoad(); const e = l.find(x => x.id === Number(q.dataset.csQty));
    if (e) { e.qty = n; csSave(l); loadConsumes(); }
  });
  document.getElementById("csClear").addEventListener("click", () => { csSave([]); loadConsumes(); });
  const inp = document.getElementById("csSearch"), res = document.getElementById("csResults");
  inp.addEventListener("input", () => {
    clearTimeout(_csTimer);
    const q = inp.value.trim();
    if (q.length < 2) { res.classList.add("hidden"); return; }
    _csTimer = setTimeout(async () => {
      try {
        const r = await fetch(`/api/search?q=${encodeURIComponent(q)}&house_id=${currentHouseId}`);
        const xs = await r.json();
        res.innerHTML = xs.length ? xs.map(x => `<button type="button" class="cs-res" data-cs-pick="${Number(x.item_id)}">${x.icon_url ? `<img src="${esc(x.icon_url)}" alt="" width="20" height="20"/>` : ""}<span>${esc(x.name)}</span><span class="ft-muted">${x.p5_copper ? fmtGold(x.p5_copper) : ""}</span></button>`).join("")
          : `<div class="ft-muted cs-none">No items found</div>`;
        res.classList.remove("hidden");
      } catch { res.classList.add("hidden"); }
    }, 250);
  });
  document.addEventListener("click", ev => { if (!ev.target.closest(".cs-add")) res.classList.add("hidden"); });
})();
