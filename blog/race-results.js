for (const section of document.querySelectorAll("section")) {
  const tbody = section.querySelector("tbody");
  if (!tbody) continue;
  const rows = [...tbody.querySelectorAll("tr")];
  const sorts = [...section.querySelectorAll("thead .sort")];

  function sortBy(button) {
    const key = button.dataset.sort;
    const dir = button.getAttribute("aria-sort") === "ascending" ? "descending" : "ascending";
    for (const s of sorts) s.removeAttribute("aria-sort");
    button.setAttribute("aria-sort", dir);
    const sign = dir === "ascending" ? 1 : -1;
    const value = r => key === "name" || key === "club" || key === "source" || key === "platform" ? r.dataset[key] : Number(r.dataset[key]);
    rows.sort((a, b) => {
      const va = value(a), vb = value(b);
      if (typeof va === "string") {
        if (!va !== !vb) return va ? -1 : 1; // riders without a club, power source or platform go last
        return sign * va.localeCompare(vb) || a.dataset.place - b.dataset.place;
      }
      return sign * (va - vb) || a.dataset.place - b.dataset.place;
    });
    tbody.prepend(...rows);
  }

  for (const s of sorts) s.addEventListener("click", () => sortBy(s));
}

function showSheet(id) {
  for (const tab of document.querySelectorAll(".gender-tabs [role=tab]")) {
    const selected = tab.getAttribute("aria-controls") === id;
    tab.setAttribute("aria-selected", String(selected));
    document.getElementById(tab.getAttribute("aria-controls")).hidden = !selected;
  }
  document.getElementById("insights").hidden = id !== "men"; // too few women for insights
  if (id === "men" && chartWidth() !== W) renderInsights(); // the window may have resized while hidden
}

for (const tab of document.querySelectorAll(".gender-tabs [role=tab]")) {
  tab.addEventListener("click", () => showSheet(tab.getAttribute("aria-controls")));
}

// --- Race insights (men only) ---
// Colors are picked to read on the blog's light paper background.
const CLUB_COLORS = {
  "BFCC": "#E0005F",
  "Team Ukraine": "#1B37C9",
  "VeloGO KCT": "#D9A400",
  "Fast Lane": "#169C5B",
  "01CC": "#A100DC",
};
const FALLBACK_COLORS = ["#E2640C", "#7C5CD6", "#0E8FB0", "#C8243F", "#6A9A0B"];
const UNATTACHED_COLOR = "#8A8E96";
const PACK_COLORS = ["#E0005F", "#A100DC", "#1B37C9", "#169C5B", "#D9A400", "#E2640C", "#5B6B70"];
const PODIUM_COLORS = ["#D9A400", "#8F9AA3", "#B4682F"];
const FASTER_COLOR = "#169C5B";
const SLOWER_COLOR = "#E0005F";
const TOP10_COLOR = "#E0005F";
const REST_COLOR = "#9AA3A8";
const PACK_GAP = 15; // seconds; a bigger gap to the rider ahead starts a new pack
let W = 540; // width of every chart's viewBox: the card's width, so text keeps its CSS size on phones

const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const mean = xs => xs.reduce((a, b) => a + b, 0) / xs.length;

function quantile(xs, q) {
  const s = [...xs].sort((a, b) => a - b);
  const i = (s.length - 1) * q;
  const lo = Math.floor(i);
  return s[lo] + (s[Math.ceil(i)] - s[lo]) * (i - lo);
}
const median = xs => quantile(xs, 0.5);

function fmtDuration(sec) {
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.round(sec % 60);
  return h > 0
    ? `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`
    : `${m}:${String(s).padStart(2, "0")}`;
}

function fmtGap(sec) {
  if (sec <= 0.05) return "+0:00";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return m > 0 ? `+${m}:${String(s).padStart(2, "0")}` : `+${s} с`;
}

// Rider metrics that can be plotted and correlated; 0 means unknown.
const METRICS = {
  time: { label: "Час фінішу", fmt: fmtDuration },
  wkg: { label: "Середні Вт/кг", unit: "Вт/кг", digits: 2 },
  watts: { label: "Середні вати", unit: "Вт" },
  effort: { label: "Середні вати, % FTP", unit: "%" },
  p15wkg: { label: "Пік 15 с, Вт/кг", unit: "Вт/кг", digits: 1 },
  p5wkg: { label: "Пік 5 хв, Вт/кг", unit: "Вт/кг", digits: 2 },
  p20wkg: { label: "Пік 20 хв, Вт/кг", unit: "Вт/кг", digits: 2 },
  ftp: { label: "FTP", unit: "Вт" },
  ftpwkg: { label: "FTP/кг", unit: "Вт/кг", digits: 2 },
  score: { label: "Гоночний рейтинг" },
  level: { label: "Рівень у Zwift" },
  distance: { label: "Дистанція в Zwift", unit: "км" },
};
const label = key => METRICS[key].label;

function fmt(key, v) {
  const m = METRICS[key];
  if (m.fmt) return m.fmt(v);
  const num = v.toFixed(m.digits ?? 0);
  return m.unit ? `${num} ${m.unit}` : num;
}

const fmtTick = (key, v) => (key === "time" ? fmtDuration(v) : METRICS[key].digits ? v.toFixed(1) : String(Math.round(v)));
const metricLine = (key, r) => `${esc(label(key))}: <b>${fmt(key, r[key])}</b>`;

const riders = [...document.querySelectorAll("#men tbody tr")].map(tr => {
  const d = tr.dataset;
  const n = key => Number(d[key]) || 0;
  const ftp = n("ftp"), watts = n("power");
  return {
    tr,
    place: n("place"),
    name: d.name || "",
    club: d.club || "",
    source: d.source || "",
    platform: d.platform || "",
    time: n("time"),
    timeText: tr.querySelector(".c-time b")?.textContent || "",
    gapText: tr.querySelector(".c-time small")?.textContent || "",
    wkg: n("wkg"),
    watts,
    effort: ftp ? (watts / ftp) * 100 : 0,
    p15: n("p15"),
    p5: n("p5"),
    p20: n("p20"),
    p15wkg: n("p15wkg"),
    p5wkg: n("p5wkg"),
    p20wkg: n("p20wkg"),
    ftp,
    ftpwkg: n("ftpwkg"),
    score: n("score"),
    level: n("level"),
    distance: n("distance"),
  };
}).sort((a, b) => a.place - b.place);

const clubs = [...new Set(riders.map(r => r.club).filter(Boolean))];
const state = { club: "ALL", x: "wkg", y: "time", packsMode: "pack", curveUnit: "wkg", groupsTab: "clubs" };

const has = key => r => r[key] > 0;
const isActive = r => state.club === "ALL" || r.club === (state.club === "__NONE__" ? "" : state.club);
const activeRiders = () => riders.filter(isActive);

function clubColor(club) {
  if (!club) return UNATTACHED_COLOR;
  return CLUB_COLORS[club] || FALLBACK_COLORS[clubs.indexOf(club) % FALLBACK_COLORS.length];
}

const tooltipEl = document.getElementById("chart-tooltip");
function showTip(evt, html) {
  tooltipEl.innerHTML = html;
  tooltipEl.classList.add("visible");
  const pad = 12;
  const r = tooltipEl.getBoundingClientRect();
  let x = evt.clientX + pad;
  let y = evt.clientY - r.height - pad;
  if (x + r.width > window.innerWidth - 8) x = evt.clientX - r.width - pad;
  if (y < 8) y = evt.clientY + pad;
  tooltipEl.style.left = `${x}px`;
  tooltipEl.style.top = `${y}px`;
}
function hideTip() {
  tooltipEl.classList.remove("visible");
}
function withTip(el, html) {
  el.addEventListener("mousemove", evt => showTip(evt, html()));
  el.addEventListener("mouseleave", hideTip);
  return el;
}

function focusRider(r) {
  r.tr.scrollIntoView({ behavior: "smooth", block: "center" });
  r.tr.classList.remove("row-flash");
  void r.tr.offsetWidth;
  r.tr.classList.add("row-flash");
  setTimeout(() => r.tr.classList.remove("row-flash"), 1400);
}

function svgEl(tag, attrs = {}, text) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  if (text !== undefined) el.textContent = text;
  return el;
}

function resetSvg(id, height) {
  const svg = document.getElementById(id);
  svg.innerHTML = "";
  svg.setAttribute("viewBox", `0 0 ${W} ${height}`);
  return svg;
}

const scale = (d0, d1, r0, r1) => v => r0 + ((v - d0) / (d1 - d0 || 1)) * (r1 - r0);

function padded(xs, frac = 0.08) {
  const lo = Math.min(...xs), hi = Math.max(...xs);
  const pad = (hi - lo) * frac || 1;
  return [lo - pad, hi + pad];
}

function riderTip(r, lines) {
  const head = `<b>${r.place} · ${esc(r.name)}</b><br>`
    + `<span class="tt-muted">${esc(r.club || "Без клубу")} · ${esc(r.timeText)} (${esc(r.gapText)})</span>`;
  return head + lines.map(l => `<br>${l}`).join("");
}

function riderDot(svg, r, cx, cy, color, lines, radius = 5) {
  const dot = svgEl("circle", {
    cx, cy, r: radius,
    fill: color,
    opacity: isActive(r) ? 0.9 : 0.14,
    stroke: "#fff",
    "stroke-width": 1,
    class: "dot-pt",
  });
  withTip(dot, () => riderTip(r, lines));
  dot.addEventListener("click", () => focusRider(r));
  svg.appendChild(dot);
}

// Horizontal and vertical grid with 5 ticks on each axis.
function drawGrid(svg, { sx, sy, xs, ys, xTick, yTick, box: [left, top, right, bottom] }) {
  for (let i = 0; i <= 4; i++) {
    const ty = ys[0] + ((ys[1] - ys[0]) * i) / 4;
    svg.appendChild(svgEl("line", { x1: left, y1: sy(ty), x2: right, y2: sy(ty), class: "grid-line" }));
    svg.appendChild(svgEl("text", { x: left - 6, y: sy(ty) + 4, "text-anchor": "end" }, yTick(ty)));
    if (!xs) continue;
    const tx = xs[0] + ((xs[1] - xs[0]) * i) / 4;
    svg.appendChild(svgEl("line", { x1: sx(tx), y1: top, x2: sx(tx), y2: bottom, class: "grid-line" }));
    svg.appendChild(svgEl("text", { x: sx(tx), y: bottom + 16, "text-anchor": "middle" }, xTick(tx)));
  }
}

function ranks(xs) {
  const order = xs.map((v, i) => [v, i]).sort((a, b) => a[0] - b[0]);
  const result = [];
  for (let i = 0; i < order.length;) {
    let j = i;
    while (j + 1 < order.length && order[j + 1][0] === order[i][0]) j++;
    for (let k = i; k <= j; k++) result[order[k][1]] = (i + j) / 2; // ties share their average rank
    i = j + 1;
  }
  return result;
}

function pearson(xs, ys) {
  const mx = mean(xs), my = mean(ys);
  let num = 0, dx = 0, dy = 0;
  xs.forEach((x, i) => {
    num += (x - mx) * (ys[i] - my);
    dx += (x - mx) ** 2;
    dy += (ys[i] - my) ** 2;
  });
  return dx && dy ? num / Math.sqrt(dx * dy) : 0;
}

// Spearman ρ between two metrics over riders that have both.
function correlation(a, b) {
  const list = riders.filter(r => r[a] > 0 && r[b] > 0);
  const rho = list.length < 5 ? 0 : pearson(ranks(list.map(r => r[a])), ranks(list.map(r => r[b])));
  return { rho, n: list.length };
}

function renderClubFilters() {
  const wrap = document.getElementById("club-filters");
  const items = [
    { key: "ALL", label: "Усі", count: riders.length, color: "var(--ink)" },
    ...clubs.map(c => ({ key: c, label: c, count: riders.filter(r => r.club === c).length, color: clubColor(c) })),
  ];
  const noClub = riders.filter(r => !r.club).length;
  if (noClub) items.push({ key: "__NONE__", label: "Без клубу", count: noClub, color: UNATTACHED_COLOR });
  wrap.innerHTML = "";
  for (const item of items) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "club-pill";
    btn.setAttribute("aria-pressed", String(state.club === item.key));
    btn.innerHTML = `<span class="dot" style="background:${item.color}"></span><span>${esc(item.label)}</span><span style="color:var(--muted)">${item.count}</span>`;
    btn.addEventListener("click", () => {
      state.club = item.key;
      renderInsights();
    });
    wrap.appendChild(btn);
  }
}

// Rider with the highest (or, with dir = -1, lowest) known value.
function bestBy(list, key, dir = 1) {
  const known = list.filter(has(key));
  return known.length ? known.reduce((a, b) => ((b[key] - a[key]) * dir > 0 ? b : a)) : null;
}

function renderKPIs() {
  const list = activeRiders();
  const unit = text => ` <span class="kpi-unit">${text}</span>`;
  const card = (title, r, val, sub) => ({ title, val: r ? val(r) : "–", sub: r ? `${esc(r.name)} · ${sub(r)}` : "" });
  const fieldMedian = key => median(list.filter(has(key)).map(r => r[key]));
  const [first, second] = riders;
  const fewestKm = bestBy(list, "distance", -1);
  const cards = [
    {
      title: "Відрив переможця",
      val: second ? fmtGap(second.time - first.time) : "–",
      sub: second ? `${esc(first.name)} проти ${esc(second.name)}` : "",
    },
    card("Найвищі середні Вт/кг", bestBy(list, "wkg"),
      r => r.wkg.toFixed(2) + unit("Вт/кг"),
      () => `медіана ${fieldMedian("wkg").toFixed(2)}`),
    card("Піковий спринт 15 с", bestBy(list, "p15"),
      r => r.p15 + unit("Вт"),
      r => fmt("p15wkg", r.p15wkg)),
    card("Найважче зусилля", bestBy(list, "effort"),
      r => Math.round(r.effort) + unit("% FTP"),
      r => `${r.watts} Вт проти FTP ${r.ftp}`),
    card("Найбільше км у Zwift", bestBy(list, "distance"),
      r => Math.round(r.distance).toLocaleString("uk") + unit("км"),
      () => `найменше: ${esc(fewestKm.name)}, ${Math.round(fewestKm.distance)}`),
  ];
  document.getElementById("kpi-strip").innerHTML = cards.map(c => `
    <div class="kpi-card">
      <p class="kpi-label">${c.title}</p>
      <p class="kpi-val">${c.val}</p>
      <p class="kpi-sub">${c.sub}</p>
    </div>
  `).join("");
}

function renderExplore() {
  for (const [id, prop] of [["explore-x", "x"], ["explore-y", "y"]]) {
    const select = document.getElementById(id);
    select.innerHTML = Object.keys(METRICS).map(k => `<option value="${k}">${esc(label(k))}</option>`).join("");
    select.value = state[prop];
  }
  const H = 310, ml = 66, mr = 18, mt = 16, mb = 38;
  const svg = resetSvg("chart-explore", H);
  const note = document.getElementById("explore-note");
  const { x, y } = state;
  const list = riders.filter(r => r[x] > 0 && r[y] > 0);
  note.textContent = "";
  if (list.length < 2) return;

  const xs = padded(list.map(r => r[x]));
  const ys = padded(list.map(r => r[y]));
  const sx = scale(xs[0], xs[1], ml, W - mr);
  const sy = y === "time" ? scale(ys[0], ys[1], mt, H - mb) : scale(ys[0], ys[1], H - mb, mt); // faster finish at the top
  drawGrid(svg, { sx, sy, xs, ys, xTick: v => fmtTick(x, v), yTick: v => fmtTick(y, v), box: [ml, mt, W - mr, H - mb] });
  svg.appendChild(svgEl("text", { x: ml + (W - mr - ml) / 2, y: H - 6, "text-anchor": "middle", class: "axis-label" }, label(x)));
  svg.appendChild(svgEl("text", {
    x: 0, y: 0, transform: `translate(12 ${mt + (H - mb - mt) / 2}) rotate(-90)`, "text-anchor": "middle", class: "axis-label",
  }, label(y)));

  // Least-squares trend line.
  const mx = mean(list.map(r => r[x])), my = mean(list.map(r => r[y]));
  const slope = list.reduce((s, r) => s + (r[x] - mx) * (r[y] - my), 0) / list.reduce((s, r) => s + (r[x] - mx) ** 2, 0);
  if (Number.isFinite(slope)) {
    const lo = Math.min(...list.map(r => r[x])), hi = Math.max(...list.map(r => r[x]));
    const at = v => sy(my + slope * (v - mx));
    svg.appendChild(svgEl("line", { x1: sx(lo), y1: at(lo), x2: sx(hi), y2: at(hi), class: "trend" }));
  }

  for (const r of list) riderDot(svg, r, sx(r[x]), sy(r[y]), clubColor(r.club), [metricLine(x, r), metricLine(y, r)]);

  const { rho, n } = correlation(x, y);
  note.textContent = `Рангова кореляція ρ = ${rho >= 0 ? "+" : ""}${rho.toFixed(2)} · ${n} гонщ.`;
}

function renderDrivers() {
  const rows = Object.keys(METRICS)
    .filter(key => key !== "time")
    .map(key => {
      const { rho, n } = correlation(key, "time");
      return { key, rho: -rho, n }; // positive: a higher value goes with a faster finish
    })
    .filter(row => row.n >= 5)
    .sort((a, b) => b.rho - a.rho);
  const rowH = 17, mt = 4, mb = 34;
  const H = mt + rows.length * rowH + mb;
  const svg = resetSvg("chart-drivers", H);
  const half = (W - 210) / 2, center = W - 15 - half, bottom = H - mb;

  for (const v of [-1, -0.5, 0, 0.5, 1]) {
    const px = center + v * half;
    svg.appendChild(svgEl("line", { x1: px, y1: mt, x2: px, y2: bottom, class: v ? "grid-line" : "zero-line" }));
    svg.appendChild(svgEl("text", { x: px, y: bottom + 14, "text-anchor": "middle" }, v > 0 ? `+${v}` : v));
  }
  const slowerX = W < 440 ? 0 : center - half; // narrow charts lack room for both captions under the bars
  svg.appendChild(svgEl("text", { x: slowerX, y: H - 4, class: "axis-label" }, "← повільніший фініш"));
  svg.appendChild(svgEl("text", { x: center + half, y: H - 4, "text-anchor": "end", class: "axis-label" }, "швидший фініш →"));

  rows.forEach((row, i) => {
    const cy = mt + i * rowH + rowH / 2;
    const g = svgEl("g", { class: row.key === state.x ? "driver selected" : "driver" });
    g.appendChild(svgEl("rect", { x: 0, y: cy - rowH / 2, width: W, height: rowH, fill: "transparent" }));
    g.appendChild(svgEl("text", { x: 150, y: cy + 4, "text-anchor": "end" }, label(row.key)));
    g.appendChild(svgEl("text", { x: 188, y: cy + 4, "text-anchor": "end", class: "num" }, `${row.rho >= 0 ? "+" : ""}${row.rho.toFixed(2)}`));
    g.appendChild(svgEl("rect", {
      x: row.rho >= 0 ? center : center + row.rho * half,
      y: cy - rowH / 2 + 3,
      width: Math.max(1, Math.abs(row.rho) * half),
      height: rowH - 6,
      rx: 2,
      fill: row.rho >= 0 ? FASTER_COLOR : SLOWER_COLOR,
    }));
    withTip(g, () => `<b>${esc(label(row.key))}</b><br>ρ = ${row.rho.toFixed(2)} · ${row.n} гонщ.<br>`
      + (row.rho >= 0 ? "Більше значення — швидший фініш" : "Більше значення — повільніший фініш")
      + `<br><span class="tt-muted">Натисніть, щоб порівняти з часом фінішу</span>`);
    g.addEventListener("click", () => {
      state.x = row.key;
      state.y = "time";
      renderExplore();
      renderDrivers();
    });
    svg.appendChild(g);
  });
}

function renderTimeline() {
  const list = riders.filter(has("time")).sort((a, b) => a.time - b.time);
  if (!list.length) return resetSvg("chart-timeline", 0);
  const lead = list[0].time;
  const maxGap = Math.max(list.at(-1).time - lead, 60);
  const ml = 18, mr = 18, mt = 24, mb = 38, rowH = 11;
  const sx = scale(0, maxGap, ml, W - mr);

  // Stack riders that would overlap: rows 0, +1, -1, +2, -2...
  let pack = 0;
  const placed = [];
  for (const [i, r] of list.entries()) {
    if (i && r.time - list[i - 1].time > PACK_GAP) pack++;
    const cx = sx(r.time - lead);
    let level = 0;
    for (let k = 1; placed.some(p => p.level === level && Math.abs(p.cx - cx) < rowH); k++) level = k % 2 ? (k + 1) / 2 : -k / 2;
    placed.push({ r, cx, level, pack });
  }
  const levels = placed.map(p => p.level);
  const minL = Math.min(...levels), maxL = Math.max(...levels);
  const H = Math.max(180, mt + (maxL - minL + 1) * rowH + mb + 16);
  const svg = resetSvg("chart-timeline", H);
  const bottom = H - mb;
  const mid = mt + (bottom - mt) / 2 - ((maxL + minL) / 2) * rowH;

  const step = [30, 60, 120, 300, 600, 900, 1800].find(s => maxGap / s <= 6) || 3600;
  for (let g = 0; g <= maxGap; g += step) {
    svg.appendChild(svgEl("line", { x1: sx(g), y1: mt, x2: sx(g), y2: bottom, class: "grid-line" }));
    svg.appendChild(svgEl("text", { x: sx(g), y: bottom + 16, "text-anchor": "middle" }, fmtGap(g)));
  }
  svg.appendChild(svgEl("text", { x: W / 2, y: H - 6, "text-anchor": "middle", class: "axis-label" }, "Відставання від переможця"));

  const packSize = id => placed.filter(p => p.pack === id).length;
  for (let id = 0; id <= pack; id++) {
    const members = placed.filter(p => p.pack === id);
    if (members.length < 2) continue;
    const x0 = Math.min(...members.map(p => p.cx)) - 8, x1 = Math.max(...members.map(p => p.cx)) + 8;
    svg.appendChild(svgEl("rect", { x: x0, y: mt, width: x1 - x0, height: bottom - mt, rx: 6, class: "pack-band" }));
    if (members.length >= 3) svg.appendChild(svgEl("text", { x: (x0 + x1) / 2, y: mt - 8, "text-anchor": "middle", class: "axis-label" }, `×${members.length}`));
  }

  for (const p of placed) {
    const color = state.packsMode === "pack" ? PACK_COLORS[p.pack % PACK_COLORS.length] : clubColor(p.r.club);
    riderDot(svg, p.r, p.cx, mid + p.level * rowH, color, [
      `Група ${p.pack + 1}: <b>${packSize(p.pack)}</b> гонщ.`,
      metricLine("wkg", p.r),
    ]);
  }
}

function renderCurve() {
  const H = 310, ml = 44, mr = 28, mt = 16, mb = 38;
  const svg = resetSvg("chart-curve", H);
  const isWkg = state.curveUnit === "wkg";
  const raceSec = Math.max(median(riders.filter(has("time")).map(r => r.time)), 1800);
  const points = [
    { sec: 15, label: "15 с", get: r => (isWkg ? r.p15wkg : r.p15) },
    { sec: 300, label: "5 хв", get: r => (isWkg ? r.p5wkg : r.p5) },
    { sec: 1200, label: "20 хв", get: r => (isWkg ? r.p20wkg : r.p20) },
    { sec: raceSec, label: "Сер. за гонку", get: r => (isWkg ? r.wkg : r.watts) },
  ];
  const list = riders.filter(r => points.every(p => p.get(r) > 0));
  if (list.length < 2) return;

  const ys = padded(list.flatMap(r => points.map(p => p.get(r))), 0.05);
  const sx = sec => scale(Math.log(15), Math.log(raceSec), ml, W - mr)(Math.log(sec));
  const sy = scale(ys[0], ys[1], H - mb, mt);
  const unitText = isWkg ? "Вт/кг" : "Вт";
  drawGrid(svg, { sx, sy, ys, yTick: v => (isWkg ? v.toFixed(1) : Math.round(v)), box: [ml, mt, W - mr, H - mb] });
  for (const p of points) {
    svg.appendChild(svgEl("line", { x1: sx(p.sec), y1: mt, x2: sx(p.sec), y2: H - mb, class: "grid-line" }));
    svg.appendChild(svgEl("text", { x: sx(p.sec), y: H - mb + 16, "text-anchor": "middle" }, p.label));
  }
  svg.appendChild(svgEl("text", { x: ml + (W - mr - ml) / 2, y: H - 6, "text-anchor": "middle", class: "axis-label" },
    `Пікова потужність за тривалістю, ${unitText}`));

  const stats = points.map(p => {
    const vals = list.map(p.get);
    return { x: sx(p.sec), q25: quantile(vals, 0.25), q50: median(vals), q75: quantile(vals, 0.75) };
  });
  const band = [...stats.map(s => `${s.x},${sy(s.q75)}`), ...[...stats].reverse().map(s => `${s.x},${sy(s.q25)}`)];
  svg.appendChild(svgEl("polygon", { points: band.join(" "), class: "curve-band" }));
  svg.appendChild(svgEl("polyline", { points: stats.map(s => `${s.x},${sy(s.q50)}`).join(" "), class: "curve-median" }));
  stats.forEach((s, i) => {
    const hit = svgEl("circle", { cx: s.x, cy: sy(s.q50), r: 6, fill: "transparent" });
    withTip(hit, () => `<b>${esc(points[i].label)} · учасники</b><br>`
      + `Медіана: <b>${s.q50.toFixed(isWkg ? 2 : 0)} ${unitText}</b><br>`
      + `Середні 50%: ${s.q25.toFixed(isWkg ? 2 : 0)}–${s.q75.toFixed(isWkg ? 2 : 0)}`);
    svg.appendChild(hit);
  });

  const podium = list.filter(r => r.place <= 3);
  const highlighted = state.club === "ALL" ? podium : [...new Set([...podium, ...list.filter(isActive)])];
  for (const r of highlighted.reverse()) { // podium drawn last, on top
    const color = podium.includes(r) && isActive(r) ? PODIUM_COLORS[r.place - 1] : clubColor(r.club);
    svg.appendChild(svgEl("polyline", {
      points: points.map(p => `${sx(p.sec)},${sy(p.get(r))}`).join(" "),
      fill: "none",
      stroke: color,
      "stroke-width": podium.includes(r) ? 2.5 : 1.5,
      opacity: isActive(r) ? 0.95 : 0.2,
    }));
    const lines = points.map(p => `${esc(p.label)}: <b>${p.get(r).toFixed(isWkg ? 2 : 0)} ${unitText}</b>`);
    for (const p of points) riderDot(svg, r, sx(p.sec), sy(p.get(r)), color, lines, 3.5);
  }
}

function renderProfile() {
  const strips = [
    ["ftpwkg", "FTP/кг"],
    ["level", "Рівень"],
    ["distance", "Км у Zwift"],
    ["score", "Рейтинг"],
  ];
  const rowH = 32, mt = 6, mb = 26, left = 96, right = W - 108;
  const H = mt + strips.length * rowH + mb;
  const svg = resetSvg("chart-profile", H);
  const isTop10 = r => r.place <= 10;

  strips.forEach(([key, name], i) => {
    const list = riders.filter(has(key));
    const cy = mt + i * rowH + rowH / 2;
    svg.appendChild(svgEl("text", { x: 0, y: cy + 4, class: "axis-label" }, name));
    if (list.length < 2) return;
    const vals = list.map(r => r[key]);
    const xs = padded(vals, 0.04);
    const sx = scale(xs[0], xs[1], left, right);
    svg.appendChild(svgEl("line", { x1: left, y1: cy, x2: right, y2: cy, class: "grid-line" }));
    for (const r of list) {
      const jitter = ((r.place * 37) % 7 - 3) * 1.6; // deterministic spread so equal values don't hide each other
      riderDot(svg, r, sx(r[key]), cy + jitter, isTop10(r) ? TOP10_COLOR : REST_COLOR, [metricLine(key, r)], 4);
    }
    const fieldMed = median(vals);
    const topVals = list.filter(isTop10).map(r => r[key]);
    svg.appendChild(svgEl("line", { x1: sx(fieldMed), y1: cy - 10, x2: sx(fieldMed), y2: cy + 10, class: "median-tick" }));
    svg.appendChild(svgEl("text", { x: W, y: cy - 2, "text-anchor": "end" }, fmt(key, fieldMed)));
    if (!topVals.length) return;
    const topMed = median(topVals);
    const tx = sx(topMed);
    svg.appendChild(svgEl("path", { d: `M${tx - 4},${cy - 14} L${tx + 4},${cy - 14} L${tx},${cy - 8} Z`, fill: TOP10_COLOR }));
    svg.appendChild(svgEl("text", { x: W, y: cy + 11, "text-anchor": "end", style: `fill:${TOP10_COLOR}` }, fmt(key, topMed)));
  });

  const ly = H - 8;
  const lx = W < 440 ? 0 : left; // narrow charts lack room to indent the legend
  const legend = [
    [svgEl("circle", { cx: lx + 4, cy: ly - 4, r: 4, fill: TOP10_COLOR }), lx + 12, "Топ-10"],
    [svgEl("circle", { cx: lx + 64, cy: ly - 4, r: 4, fill: REST_COLOR }), lx + 72, "Інші"],
    [svgEl("line", { x1: lx + 120, y1: ly - 10, x2: lx + 120, y2: ly + 2, class: "median-tick" }), lx + 126, "Медіана"],
    [svgEl("path", { d: `M${lx + 206},${ly - 9} L${lx + 214},${ly - 9} L${lx + 210},${ly - 3} Z`, fill: TOP10_COLOR }), lx + 220, "Медіана топ-10"],
  ];
  for (const [mark, x, text] of legend) {
    svg.appendChild(mark);
    svg.appendChild(svgEl("text", { x, y: ly }, text));
  }
}

function barList(rows) {
  return `<div class="bar-list">${rows.map(r => `
    <div class="bar-row">
      <span class="bar-name">${r.label}</span>
      <div class="bar-track"><div class="bar-fill" style="width:${r.frac * 100}%;background:${r.color}"></div></div>
      <span class="bar-val">${r.value}</span>
    </div>
  `).join("")}</div>`;
}

function groupRows(groups, color) {
  const rows = [...groups].map(([name, list]) => {
    const known = list.filter(has("wkg"));
    return {
      name,
      count: list.length,
      avg: known.length ? mean(known.map(r => r.wkg)) : 0,
      best: Math.min(...list.map(r => r.place)),
      color: color(name),
    };
  });
  const max = Math.max(...rows.map(r => r.avg), 0.01);
  return rows.map(r => ({
    label: `${esc(r.name || "Без клубу")} <span class="muted">(${r.count})</span>`,
    color: r.color,
    frac: r.avg / max,
    value: `${r.avg.toFixed(2)} Вт/кг · найкраще #${r.best}`,
    avg: r.avg,
  }));
}

function groupBy(list, keyOf) {
  const groups = new Map();
  for (const r of list) {
    const key = keyOf(r);
    if (key !== null) groups.set(key, [...(groups.get(key) || []), r]);
  }
  return groups;
}

function renderGroups() {
  const wrap = document.getElementById("chart-groups");
  const list = activeRiders();

  if (state.groupsTab === "clubs") {
    const rows = groupRows(groupBy(riders, r => r.club), clubColor).sort((a, b) => b.avg - a.avg);
    wrap.innerHTML = barList(rows);
    return;
  }

  const counts = key => {
    const groups = groupBy(list, r => r[key] || "Невідомо");
    return [...groups].sort((a, b) => b[1].length - a[1].length).map(([name, members]) => ({
      label: esc(name),
      frac: members.length / Math.max(1, list.length),
      value: `${members.length} <span class="muted">(${Math.round((members.length / Math.max(1, list.length)) * 100)}%)</span>`,
    }));
  };
  const section = (title, rows, color) => `
    <p class="kpi-label" style="margin:0 0 8px">${title}</p>
    ${barList(rows.map(r => ({ ...r, color })))}
  `;
  wrap.innerHTML = section("Джерело потужності", counts("source"), "var(--accent)")
    + `<div style="height:14px"></div>`
    + section("Платформа", counts("platform"), "var(--pink)");
}

function wireToggle(id, prop, attr) {
  const wrap = document.getElementById(id);
  for (const btn of wrap.querySelectorAll("button")) {
    btn.addEventListener("click", () => {
      state[prop] = btn.dataset[attr];
      for (const b of wrap.querySelectorAll("button")) b.setAttribute("aria-pressed", String(b === btn));
      renderInsights();
    });
  }
}

wireToggle("packs-color-toggle", "packsMode", "mode");
wireToggle("curve-unit-toggle", "curveUnit", "unit");
wireToggle("groups-toggle", "groupsTab", "tab");
for (const [id, prop] of [["explore-x", "x"], ["explore-y", "y"]]) {
  document.getElementById(id).addEventListener("change", evt => {
    state[prop] = evt.target.value;
    renderExplore();
  });
}

function chartWidth() {
  const w = document.getElementById("chart-explore").getBoundingClientRect().width;
  return w ? Math.min(540, Math.round(w)) : W; // 0 while the insights are hidden
}

function renderInsights() {
  if (!riders.length) return;
  W = chartWidth();
  renderClubFilters();
  renderKPIs();
  renderExplore();
  renderDrivers();
  renderTimeline();
  renderCurve();
  renderProfile();
  renderGroups();
}

renderInsights();
addEventListener("resize", () => { if (chartWidth() !== W) renderInsights(); });