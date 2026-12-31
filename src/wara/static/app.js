/* WhatsApp Relationship Analyzer – frontend (vanilla JS + ECharts) */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const css = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();
const SERIES = () => [1, 2, 3, 4, 5, 6, 7, 8].map((i) => css(`--series-${i}`));
const fmt = (n) => (n == null ? "–" : Number(n).toLocaleString("de-CH"));
const pct = (x) => (x == null ? "–" : Math.round(x * 100) + " %");
const mins = (m) => {
  if (m == null) return "–";
  if (m < 1) return "<1 min";
  if (m < 60) return Math.round(m) + " min";
  if (m < 1440) return (m / 60).toFixed(1).replace(".0", "") + " h";
  return (m / 1440).toFixed(1) + " d";
};
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const state = { start: "", end: "", tab: "network", person: null, people: [], allPeople: [], colorRank: {}, charts: {},
  moodFreq: "M", netColor: "group" };

/* emotions: fixed categorical slots (validated default order), German labels */
const EMOTIONS = ["freude", "liebe", "dankbarkeit", "humor", "ueberraschung", "sorge", "trauer", "wut"];
const EMO_LABEL = { freude: "😊 Freude", liebe: "❤️ Zuneigung", dankbarkeit: "🙏 Dankbarkeit", humor: "😂 Humor",
  ueberraschung: "😮 Überraschung", sorge: "😟 Sorge/Stress", trauer: "😢 Traurigkeit", wut: "😠 Ärger" };
const emoColor = (e) => SERIES()[EMOTIONS.indexOf(e)];
const emoList = (arr) => (arr && arr.length ? arr.map(([e, v]) => `${EMO_LABEL[e].split(" ")[0]} ${Math.round(v)}%`).join(" ") : "–");

/* diverging mood scale: red (negative) - gray (neutral) - blue (positive) */
const MOOD_MAX = 0.6;
function hexToRgb(h) { const n = parseInt(h.slice(1), 16); return [n >> 16, (n >> 8) & 255, n & 255]; }
function mix(a, b, t) {
  const x = hexToRgb(a), y = hexToRgb(b);
  return "#" + x.map((v, i) => Math.round(v + (y[i] - v) * t).toString(16).padStart(2, "0")).join("");
}
function moodColor(m) {
  if (m == null) return css("--other");
  const t = Math.max(-1, Math.min(1, m / MOOD_MAX));
  return t >= 0 ? mix(css("--div-mid"), css("--div-pos"), t) : mix(css("--div-mid"), css("--div-neg"), -t);
}
function moodLabel(m) {
  if (m == null) return "–";
  const word = m > 0.25 ? "positiv" : m > 0.08 ? "eher positiv" : m < -0.15 ? "negativ" : m < -0.04 ? "eher negativ" : "neutral";
  return `<span class="mood"><i style="background:${moodColor(m)}"></i>${word} (${m > 0 ? "+" : ""}${Math.round(m * 100)})</span>`;
}

function chart(id) {
  if (!state.charts[id]) state.charts[id] = echarts.init(document.getElementById(id), null, { renderer: "canvas" });
  return state.charts[id];
}
window.addEventListener("resize", () => Object.values(state.charts).forEach((c) => c.resize()));
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => render());

function qs(extra = {}) {
  const p = new URLSearchParams({ start: state.start, end: state.end });
  for (const [k, v] of Object.entries(extra)) [v].flat().forEach((x) => p.append(k, x));
  return "?" + p.toString();
}
async function api(path, extra) {
  const r = await fetch("/api/" + path + qs(extra));
  if (!r.ok) throw new Error(path + ": " + r.status);
  return r.json();
}

function baseOpts() {
  const text = css("--text-secondary");
  return {
    textStyle: { color: css("--text-primary"), fontFamily: "inherit" },
    tooltip: { backgroundColor: css("--surface-1"), borderColor: css("--border"), textStyle: { color: css("--text-primary") } },
    axisCommon: {
      axisLine: { lineStyle: { color: css("--border") } },
      axisTick: { show: false },
      axisLabel: { color: text },
      splitLine: { lineStyle: { color: css("--grid") } },
    },
  };
}
function axis(extra) {
  const b = baseOpts().axisCommon;
  return { ...b, ...extra };
}

/* colour follows the entity: rank in the *unfiltered* data decides the slot */
function personColor(id) {
  const r = state.colorRank[id];
  return r != null && r < 8 ? SERIES()[r] : css("--other");
}

/* ------------------------------------------------------------------ summary */
async function loadSummary() {
  const s = await api("summary");
  $("#dbname").textContent = s.db;
  if (!state.start && !state.end) {
    $("#start").min = $("#end").min = s.full_range.min;
    $("#start").max = $("#end").max = s.full_range.max;
    state.fullRange = s.full_range;
  }
  $("#summary").innerHTML = `
    <div><b>${fmt(s.messages)}</b><span>Nachrichten</span></div>
    <div><b>${pct(s.messages ? s.from_me / s.messages : null)}</b><span>von mir</span></div>
    <div><b>${fmt(s.chats_direct)}</b><span>Direktchats</span></div>
    <div><b>${fmt(s.chats_group)}</b><span>Gruppen</span></div>`;
}

/* ------------------------------------------------------------------ network */
async function renderNetwork() {
  const net = await api("network", { limit: 40 });
  const series = SERIES();
  const cats = net.categories.map((c, i) => {
    const isMe = c.name === "Ich";
    const isDirect = c.name === "nur direkt";
    const color = isMe ? css("--text-primary") : isDirect ? css("--other") : series[i % 8];
    return { name: c.name, itemStyle: { color } };
  });
  const o = baseOpts();
  chart("chart-network").setOption({
    textStyle: o.textStyle,
    tooltip: {
      ...o.tooltip,
      formatter: (p) => {
        if (p.dataType === "edge") {
          const d = p.data;
          return d.kind === "group"
            ? `${esc(nameOf(d.source))} ↔ ${esc(nameOf(d.target))}<br>${fmt(d.value)} Interaktionen in Gruppen`
            : `Ich ↔ ${esc(nameOf(d.target))}<br>Beziehungsstärke ${fmt(d.value)}`;
        }
        const d = p.data;
        return d.id === "me" ? "Ich" : `<b>${esc(d.name)}</b><br>${fmt(d.value)} Nachrichten<br>Stärke ${fmt(Math.round(d.score))}<br>Stimmung: ${moodLabel(d.mood)}<br>Emotionen: ${emoList(d.emotions)}`;
      },
    },
    legend: state.netColor === "group"
      ? { data: cats.map((c) => c.name), bottom: 0, textStyle: { color: css("--text-secondary") }, icon: "circle" }
      : { show: false },
    graphic: state.netColor === "mood" ? [{ type: "text", left: "center", bottom: 4, style: {
      text: "rot = negativ · grau = neutral · blau = positiv (Netto-Stimmung der Direktnachrichten)", fill: css("--text-secondary"), fontSize: 12 } }] : [],
    series: [{
      type: "graph", layout: "force", roam: true, draggable: true,
      data: net.nodes.map((n) => ({ ...n, itemStyle: {
        borderColor: css("--surface-1"), borderWidth: 2,
        ...(state.netColor === "mood" && n.id !== "me" ? { color: moodColor(n.mood) } : {}),
      } })),
      links: net.links,
      categories: cats,
      force: { repulsion: 420, edgeLength: [60, 260], gravity: 0.08, friction: 0.15 },
      label: { show: true, position: "right", color: css("--text-primary"), fontSize: 11, formatter: (p) => p.data.name },
      labelLayout: { hideOverlap: true },
      lineStyle: { color: "source", curveness: 0.08 },
      emphasis: { focus: "adjacency", lineStyle: { opacity: 0.9 } },
      blur: { itemStyle: { opacity: 0.15 }, lineStyle: { opacity: 0.05 } },
    }],
  }, true);
  const nodeNames = Object.fromEntries(net.nodes.map((n) => [n.id, n.name]));
  function nameOf(id) { return nodeNames[id] || id; }
  const c = chart("chart-network");
  c.off("click");
  c.on("click", (p) => { if (p.dataType === "node" && p.data.id !== "me") showSide(p.data.id); });
}

function showSide(id) {
  const p = state.people.find((x) => x.id === id);
  if (!p) return;
  $("#network-side").innerHTML = `
    <h2>${esc(p.name)}</h2>
    <dl>
      <dt>Direktnachrichten</dt><dd>${fmt(p.total)}</dd>
      <dt>davon von mir</dt><dd>${p.total ? pct(p.from_me / p.total) : "–"}</dd>
      <dt>Gespräche begonnen (ich)</dt><dd>${pct(p.init_me)}</dd>
      <dt>Antwortzeit ich</dt><dd>${mins(p.resp_me_min)}</dd>
      <dt>Antwortzeit ${esc(p.name.split(" ")[0])}</dt><dd>${mins(p.resp_them_min)}</dd>
      <dt>Nachrichten in Gruppen</dt><dd>${fmt(p.group_msgs)}</dd>
      <dt>Erste / letzte</dt><dd>${p.first} – ${p.last}</dd>
      <dt>Trend (90 Tage)</dt><dd>${trend(p.trend)}</dd>
      <dt>Stimmung</dt><dd>${moodLabel(p.mood)}</dd>
      <dt>– meine</dt><dd>${moodLabel(p.mood_me)}</dd>
      <dt>– ${esc(p.name.split(" ")[0])}</dt><dd>${moodLabel(p.mood_them)}</dd>
      <dt>Emotionen ${esc(p.name.split(" ")[0])}</dt><dd>${emoList(p.emotions_them)}</dd>
      <dt>meine Emotionen</dt><dd>${emoList(p.emotions_me)}</dd>
    </dl>
    <button id="side-detail">Details öffnen →</button>`;
  $("#side-detail").onclick = () => openPerson(id);
}

function trend(t) {
  if (t == null) return "–";
  const v = Math.round(t * 100);
  const cls = v > 10 ? "up" : v < -10 ? "down" : "";
  const arrow = v > 10 ? "▲" : v < -10 ? "▼" : "▶";
  return `<span class="${cls}">${arrow} ${v > 0 ? "+" : ""}${v} %</span>`;
}

/* ----------------------------------------------------------------- overview */
async function renderOverview() {
  const o = baseOpts();
  const top = state.people.filter((p) => p.total > 0).slice(0, 15).reverse();
  chart("chart-top").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    legend: { data: ["Ich", "Gegenüber"], top: 0, right: 0, textStyle: { color: css("--text-secondary") }, icon: "roundRect" },
    grid: { left: 8, right: 24, top: 30, bottom: 8, containLabel: true },
    xAxis: axis({ type: "value" }),
    yAxis: axis({ type: "category", data: top.map((p) => p.name), splitLine: { show: false }, axisLabel: { color: css("--text-primary") } }),
    series: [
      { name: "Ich", type: "bar", stack: "s", data: top.map((p) => p.from_me), itemStyle: { color: css("--series-1"), borderColor: css("--surface-1"), borderWidth: 1 }, barMaxWidth: 18 },
      { name: "Gegenüber", type: "bar", stack: "s", data: top.map((p) => p.from_them), itemStyle: { color: css("--series-2"), borderRadius: [0, 4, 4, 0], borderColor: css("--surface-1"), borderWidth: 1 }, barMaxWidth: 18 },
    ],
  }, true);
  chart("chart-top").off("click");
  chart("chart-top").on("click", (p) => openPerson(top[p.dataIndex].id));

  renderTable();
  await renderTimeline();
}

/* Timeline persons: null = top 8 of the current date range, otherwise the user's own selection.
   Each line keeps its style slot (colour, then dash pattern) while other persons come and go. */
const TL_TOP = 8;
const TL_DASHES = ["solid", "dashed", "dotted"];
const tl = { ids: null, slots: {}, request: 0, range: null, freq: "M" };
const timelineIds = () => tl.ids || state.people.filter((p) => p.total > 0).slice(0, TL_TOP).map((p) => p.id);

function assignSlots(ids) {
  const kept = {};
  ids.forEach((id) => { if (id in tl.slots) kept[id] = tl.slots[id]; });
  const used = new Set(Object.values(kept));
  // persons with a palette colour of their own get it first, so it matches the other charts
  const rank = (id) => state.colorRank[id] ?? Infinity;
  ids.filter((id) => !(id in kept)).sort((a, b) => rank(a) - rank(b)).forEach((id) => {
    let slot = rank(id) < SERIES().length && !used.has(rank(id)) ? rank(id) : 0;
    while (used.has(slot)) slot++;
    used.add(slot);
    kept[id] = slot;
  });
  tl.slots = kept;
}
const slotColor = (id) => SERIES()[tl.slots[id] % SERIES().length];
const slotDash = (id) => TL_DASHES[Math.floor(tl.slots[id] / SERIES().length) % TL_DASHES.length];

function setTimelineIds(ids) {
  tl.ids = ids;
  renderTimeline();
}

function renderTimelineList() {
  const q = $("#tl-search").value.trim().toLowerCase();
  const chosen = new Set(timelineIds());
  const hits = state.allPeople.filter((p) => p.total > 0 && p.name.toLowerCase().includes(q));
  $("#tl-list").innerHTML = hits.map((p) => `<label><input type="checkbox" value="${esc(p.id)}" ${chosen.has(p.id) ? "checked" : ""}>` +
    `<span class="name">${esc(p.name)}</span><span class="muted">${fmt(p.total)}</span></label>`).join("") || '<span class="muted">Niemand gefunden</span>';
}

function initTimelinePicker() {
  const panel = $("#tl-panel"), button = $("#tl-open");
  const toggle = (open) => {
    panel.hidden = !open;
    button.setAttribute("aria-expanded", open);
    if (open) { $("#tl-search").value = ""; renderTimelineList(); $("#tl-search").focus(); }
  };
  button.onclick = () => toggle(panel.hidden);
  document.addEventListener("click", (e) => { if (!panel.hidden && !e.target.closest("#tl-picker")) toggle(false); });
  $("#tl-picker").onkeydown = (e) => { if (e.key === "Escape" && !panel.hidden) { toggle(false); button.focus(); } };
  $("#tl-search").oninput = renderTimelineList;
  $("#tl-list").onchange = (e) => {
    const ids = timelineIds().filter((id) => id !== e.target.value);
    setTimelineIds(e.target.checked ? [...ids, e.target.value] : ids);
  };
  $("#tl-top").onclick = () => { setTimelineIds(null); renderTimelineList(); };
  $("#tl-clear").onclick = () => { setTimelineIds([]); renderTimelineList(); };
}

async function renderTimeline() {
  const o = baseOpts();
  const ids = timelineIds();
  const request = ++tl.request;
  assignSlots(ids);
  const names = Object.fromEntries(state.allPeople.map((p) => [p.id, p.name]));
  // ECharts identifies series by name: tell namesakes apart
  const label = (id) => (ids.some((x) => x !== id && names[x] === names[id]) ? `${names[id]} (${id})` : names[id]);
  $("#tl-chips").innerHTML = ids.map((id) => `<button class="chip btn" data-id="${esc(id)}" title="Aus dem Verlauf entfernen" aria-label="${esc(label(id))} aus dem Verlauf entfernen">` +
    `<i class="line" style="border-top-color:${slotColor(id)};border-top-style:${slotDash(id)}"></i>${esc(label(id))} ×</button>`).join("") ||
    '<span class="muted">Niemand ausgewählt – über «Personen wählen» hinzufügen.</span>';
  $$("#tl-chips button").forEach((b) => (b.onclick = () => setTimelineIds(ids.filter((id) => id !== b.dataset.id))));

  const data = ids.length ? await api("timeline", { id: ids, freq: tl.freq }) : { periods: [], series: [] };
  if (request !== tl.request) return; // a newer selection is already on its way
  const range = [state.start, state.end, tl.freq].join("|");
  const keepZoom = range === tl.range && ids.length > 0; // same period: only swap the lines
  tl.range = ids.length ? range : null;
  chart("chart-timeline").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, trigger: "axis", order: "valueDesc", confine: true },
    grid: { left: 8, right: 16, top: 16, bottom: 50, containLabel: true },
    dataZoom: [{ type: "inside" }, { type: "slider", height: 18, bottom: 8 }],
    xAxis: axis({ type: "category", data: data.periods, boundaryGap: false, splitLine: { show: false } }),
    yAxis: axis({ type: "value" }),
    series: data.series.map((s) => ({
      id: s.id, name: label(s.id), type: "line", data: s.data, smooth: 0.3, showSymbol: false, symbolSize: 8,
      lineStyle: { width: 2, type: slotDash(s.id) }, itemStyle: { color: slotColor(s.id) }, emphasis: { focus: "series" },
    })),
  }, keepZoom ? { replaceMerge: ["series"] } : true);
  onPeriodClick("chart-timeline", (i, y, c) => {
    const near = data.series.map((s) => ({ id: s.id, name: label(s.id), count: s.data[i], dist: curveDistance(c, s.data, i, y) }))
      .filter((s) => s.count > 0 && s.dist <= CURVE_HIT_PX).sort((a, b) => a.dist - b.dist);
    return { freq: tl.freq, period: data.periods[i], persons: near };
  });
}

/* -------------------------------------------- click on a period -> read the chat */
const CURVE_HIT_PX = 14;
const KIND = { image: "📷 Bild", video: "🎬 Video", audio: "🎤 Sprachnachricht", sticker: "Sticker", document: "📄 Dokument", media: "Medien" };

/* Distance in pixels between a click and the curve around period i. Lines are thin and have no symbols,
   so ECharts' own click events hardly ever hit; on steep parts the vertical distance alone would be misleading. */
function curveDistance(c, values, i, p) {
  const points = [i - 1, i, i + 1].filter((k) => values[k] != null).map((k) => c.convertToPixel({ gridIndex: 0 }, [k, values[k]]));
  let best = Infinity;
  points.forEach(([x1, y1], k) => {
    const [x2, y2] = points[k + 1] || [x1, y1];
    const dx = x2 - x1, dy = y2 - y1;
    const t = Math.max(0, Math.min(1, ((p.x - x1) * dx + (p.y - y1) * dy) / (dx * dx + dy * dy || 1)));
    best = Math.min(best, Math.hypot(p.x - x1 - t * dx, p.y - y1 - t * dy));
  });
  return best;
}

/* pick(index, pixel, chart) -> { freq, period, persons: [{ id, name, count }] } */
const periodPickers = {};
function onPeriodClick(id, pick) {
  const c = chart(id);
  const first = !(id in periodPickers);
  periodPickers[id] = pick;
  if (!first) return;
  const target = (e) => {
    const p = { x: e.offsetX, y: e.offsetY };
    if (!c.containPixel({ gridIndex: 0 }, [p.x, p.y])) return null;
    const i = c.convertFromPixel({ gridIndex: 0 }, [p.x, p.y])[0];
    const hit = periodPickers[id](i, p, c);
    return hit.period && hit.persons.length ? hit : null;
  };
  c.getZr().on("click", (e) => { const hit = target(e); if (hit) askForChat(hit); });
  c.getZr().on("mousemove", (e) => { if (target(e)) c.getZr().setCursorStyle("pointer"); });
}

function periodText(freq, period) {
  const d = (iso, opts) => new Date(iso + "T12:00:00").toLocaleDateString("de-CH", opts);
  if (freq === "Q") return `${period.slice(-1)}. Quartal ${period.slice(0, 4)}`;
  if (freq === "M") return d(period + "-01", { month: "long", year: "numeric" });
  const day = { day: "numeric", month: "long", year: "numeric" };
  return `Woche vom ${d(period, day)} bis ${d(addDays(period, 6), day)}`;
}

function askForChat({ freq, period, persons }) {
  const dialog = $("#ask"), select = $("#ask-person");
  const chosen = () => persons[select.selectedIndex];
  const text = () => {
    const p = chosen();
    $("#ask-text").innerHTML = `${p.count === 1 ? "Die Nachricht" : `Die ${fmt(p.count)} Nachrichten`} mit <b>${esc(p.name)}</b> laden?<br><span class="muted">${esc(periodText(freq, period))}</span>`;
  };
  select.innerHTML = persons.map((p) => `<option>${esc(p.name)}</option>`).join("");
  $("#ask-who").hidden = persons.length < 2; // curves lie on top of each other
  select.onchange = text;
  text();
  $("#ask-no").onclick = () => dialog.close();
  $("#ask-yes").onclick = () => { dialog.close(); openViewer(chosen(), freq, period); };
  dialog.showModal();
}

let viewerRequest = 0;
async function openViewer(person, freq, period) {
  const dialog = $("#viewer"), log = $("#viewer-log");
  const request = ++viewerRequest;
  $("#viewer-title").textContent = person.name;
  $("#viewer-meta").textContent = periodText(freq, period);
  log.innerHTML = '<span class="muted">Nachrichten werden geladen …</span>';
  dialog.showModal();
  let html;
  try {
    const d = await api("messages", { id: person.id, freq, period });
    let day = null;
    html = d.messages.map((m) => {
      const head = m.date === day ? "" : `<div class="day">${new Date(m.date + "T12:00:00").toLocaleDateString("de-CH", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</div>`;
      day = m.date;
      const media = m.kind === "text" ? "" : esc(KIND[m.kind] || m.kind);
      const body = [media, m.text && esc(m.text)].filter(Boolean).join("\n");
      return `${head}<div class="line${m.from_me ? " me" : ""}${m.text ? "" : " media"}">${body}<time>${m.time}</time></div>`;
    }).join("") || '<span class="muted">Keine Nachrichten in diesem Zeitraum.</span>';
    if (request === viewerRequest) $("#viewer-meta").textContent = `${periodText(freq, period)} · ${fmt(d.messages.length)} Nachrichten`;
  } catch (e) {
    html = `<span class="muted">Die Nachrichten konnten nicht geladen werden (${esc(e.message)}).</span>`;
  }
  if (request !== viewerRequest) return; // closed or another chat opened meanwhile
  log.innerHTML = html;
  log.scrollTop = 0;
  log.focus();
}

function initViewer() {
  $("#viewer-close").onclick = () => $("#viewer").close();
  $("#viewer").addEventListener("close", () => { viewerRequest++; $("#viewer-log").innerHTML = ""; });
  $$("dialog").forEach((d) => d.addEventListener("click", (e) => { if (e.target === d) d.close(); })); // backdrop
  $$("#tl-freq button").forEach((b) => (b.onclick = () => {
    tl.freq = b.dataset.f;
    $$("#tl-freq button").forEach((x) => x.classList.toggle("active", x === b));
    renderTimeline();
  }));
}

const COLUMNS = [
  ["name", "Name", (p) => esc(p.name)],
  ["score", "Stärke", (p) => fmt(Math.round(p.score))],
  ["total", "Direkt", (p) => fmt(p.total)],
  ["share_me", "von mir", (p) => (p.total ? pct(p.from_me / p.total) : "–")],
  ["init_me", "begonnen (ich)", (p) => pct(p.init_me)],
  ["resp_me_min", "Antwort ich", (p) => mins(p.resp_me_min)],
  ["resp_them_min", "Antwort sie/er", (p) => mins(p.resp_them_min)],
  ["group_msgs", "in Gruppen", (p) => fmt(p.group_msgs)],
  ["first", "erste", (p) => p.first],
  ["last", "letzte", (p) => p.last],
  ["trend", "Trend 90 T.", (p) => trend(p.trend)],
  ["mood", "Stimmung", (p) => moodLabel(p.mood)],
  ["emotions_them", "Top-Emotionen (sie/er)", (p) => emoList(p.emotions_them)],
];
let sortKey = "score", sortDir = -1;
function renderTable() {
  const val = (p, k) => (k === "share_me" ? (p.total ? p.from_me / p.total : null) : p[k]);
  const rows = [...state.people].sort((a, b) => {
    const x = val(a, sortKey), y = val(b, sortKey);
    if (x == null) return 1;
    if (y == null) return -1;
    return (x > y ? 1 : x < y ? -1 : 0) * sortDir;
  });
  $("#people-table").innerHTML =
    "<thead><tr>" + COLUMNS.map(([k, l]) => `<th data-k="${k}" class="${k === sortKey ? "sorted" : ""}">${l}${k === sortKey ? (sortDir > 0 ? " ▲" : " ▼") : ""}</th>`).join("") + "</tr></thead>" +
    "<tbody>" + rows.map((p) => `<tr data-id="${esc(p.id)}">` + COLUMNS.map(([, , f]) => `<td>${f(p)}</td>`).join("") + "</tr>").join("") + "</tbody>";
  $$("#people-table th").forEach((th) => (th.onclick = () => {
    const k = th.dataset.k;
    sortDir = k === sortKey ? -sortDir : k === "name" ? 1 : -1;
    sortKey = k;
    renderTable();
  }));
  $$("#people-table tbody tr").forEach((tr) => (tr.onclick = () => openPerson(tr.dataset.id)));
}

/* ------------------------------------------------------------------- person */
function fillPersonSelect() {
  const sel = $("#person-select");
  const cur = state.person;
  sel.innerHTML = state.people.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
  if (cur) sel.value = cur;
  sel.onchange = () => openPerson(sel.value);
}

function openPerson(id) {
  state.person = id;
  switchTab("person");
}

async function renderPerson() {
  if (!state.person && state.people.length) state.person = state.people[0].id;
  if (!state.person) return;
  $("#person-select").value = state.person;
  const d = await api("person/" + encodeURIComponent(state.person));
  const s = d.stats || {};
  const first = d.name.split(" ")[0];
  $("#person-name").textContent = d.name;
  $("#lbl-them").textContent = first;
  $$(".them-name").forEach((e) => (e.textContent = first));
  const tiles = [
    [fmt(s.total), "Direktnachrichten", `${fmt(s.from_me)} ich · ${fmt(s.from_them)} ${esc(first)}`],
    [s.total ? pct(s.from_me / s.total) : "–", "Anteil von mir", s.chars_me != null ? `Zeichen: ${pct(s.chars_me / Math.max(1, s.chars_me + s.chars_them))} von mir` : ""],
    [pct(s.init_me), "Gespräche von mir begonnen", `${fmt(s.conversations)} Gespräche`],
    [mins(s.resp_me_min), "meine Antwortzeit (Median)", `${esc(first)}: ${mins(s.resp_them_min)}`],
    [fmt(d.longest_streak_days), "längste Serie (Tage)", `${fmt(s.active_days)} aktive Tage`],
    [s.first || "–", "erste Nachricht", `letzte: ${s.last || "–"}`],
    [trend(s.trend), "Trend letzte 90 Tage", `${fmt(s.recent_90d)} vs. ${fmt(s.prev_90d)} davor`],
    [fmt(s.group_msgs), "Nachrichten in Gruppen", `${fmt(s.group_interactions)} Interaktionen mit mir`],
    [moodLabel(s.mood), "Stimmung gesamt", `ich ${s.mood_me == null ? "–" : Math.round(s.mood_me * 100)} · ${esc(first)} ${s.mood_them == null ? "–" : Math.round(s.mood_them * 100)}`],
  ];
  $("#person-tiles").innerHTML = tiles.map(([b, l, sm]) => `<div class="tile"><b>${b}</b><span>${l}</span><small>${sm}</small></div>`).join("");

  const ann = d.annotation || {};
  const parts = [d.sentiment_method === "model" ? "Stimmung: trainiertes Modell"
    : d.sentiment_method === "transformer" ? "Stimmung: Transformer-Modell" : "Stimmung: Lexikon"];
  parts.push(ann.model_emotions && ann.model_emotions.length
    ? `Emotionen: Modell für ${ann.model_emotions.map((e) => EMO_LABEL[e]).join(", ")}, sonst Lexikon` : "Emotionen: Lexikon");
  parts.push(ann.labels ? `${ann.labels} eigene Bewertungen berücksichtigt` : "noch keine eigenen Bewertungen – im Training verbessern");
  $("#sentiment-note").textContent = parts.join(" · ");
  renderMood(first);
  renderEmotions(d, first);

  const o = baseOpts();
  const m = d.monthly || { months: [], me: [], them: [] };
  chart("chart-monthly").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, trigger: "axis", axisPointer: { type: "shadow" } },
    grid: { left: 8, right: 16, top: 10, bottom: 40, containLabel: true },
    dataZoom: [{ type: "inside" }, { type: "slider", height: 16, bottom: 6 }],
    xAxis: axis({ type: "category", data: m.months, splitLine: { show: false } }),
    yAxis: axis({ type: "value" }),
    series: [
      { name: "Ich", type: "bar", stack: "s", data: m.me, itemStyle: { color: css("--series-1"), borderColor: css("--surface-1"), borderWidth: 1 } },
      { name: first, type: "bar", stack: "s", data: m.them, itemStyle: { color: css("--series-2"), borderRadius: [4, 4, 0, 0], borderColor: css("--surface-1"), borderWidth: 1 } },
    ],
  }, true);

  onPeriodClick("chart-monthly", (i) => ({ freq: "M", period: m.months[i],
    persons: [{ id: d.id, name: d.name, count: (m.me[i] || 0) + (m.them[i] || 0) }].filter((p) => p.count) }));

  const days = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"];
  const hm = d.heatmap || [];
  const maxv = Math.max(1, ...hm.map((x) => x[2]));
  chart("chart-heatmap").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, formatter: (p) => `${days[p.value[1]]}, ${p.value[0]}–${p.value[0] + 1} Uhr<br>${fmt(p.value[2])} Nachrichten` },
    grid: { left: 8, right: 16, top: 10, bottom: 50, containLabel: true },
    xAxis: axis({ type: "category", data: [...Array(24).keys()].map(String), splitLine: { show: false } }),
    yAxis: axis({ type: "category", data: days, inverse: true, splitLine: { show: false } }),
    visualMap: { min: 0, max: maxv, orient: "horizontal", left: "center", bottom: 0, itemHeight: 120, calculable: false,
      inRange: { color: matchMedia("(prefers-color-scheme: dark)").matches
        ? [css("--surface-0"), "#1757ac", "#338ced", "#84b9f3", "#cce3fd"]
        : ["#f0f6fe", "#b6d5f8", "#6aabf1", "#257de0", "#0f4a96"] }, textStyle: { color: css("--text-secondary") } },
    series: [{ type: "heatmap", data: hm, itemStyle: { borderColor: css("--surface-1"), borderWidth: 2, borderRadius: 3 } }],
  }, true);

  const r = d.response || {};
  const rows = [["Ich", r.me, css("--series-1")], [first, r.them, css("--series-2")]].filter((x) => x[1]);
  chart("chart-response").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, formatter: (p) => { const q = rows[p.dataIndex][1]; return `${esc(rows[p.dataIndex][0])}: Median ${mins(q.median)}<br>25–75 %: ${mins(q.p25)} – ${mins(q.p75)}<br>${fmt(q.n)} Antworten`; } },
    grid: { left: 8, right: 30, top: 6, bottom: 20, containLabel: true },
    xAxis: axis({ type: "log", min: 0.5, max: Math.max(10, ...rows.map((x) => x[1].p75)) * 2, axisLabel: { color: css("--text-secondary"), formatter: (v) => mins(v) } }),
    yAxis: axis({ type: "category", data: rows.map((x) => x[0]), splitLine: { show: false }, axisLabel: { color: css("--text-primary") } }),
    series: [
      { type: "custom", renderItem: (params, api) => {
          const i = api.value(0);
          const q = rows[i][1];
          const y = api.coord([1, i])[1];
          const a = api.coord([q.p25, i])[0], b = api.coord([q.p75, i])[0], med = api.coord([Math.max(q.median, 0.5), i])[0];
          return { type: "group", children: [
            { type: "rect", shape: { x: a, y: y - 9, width: Math.max(2, b - a), height: 18, r: 4 }, style: { fill: rows[i][2], opacity: 0.35 } },
            { type: "rect", shape: { x: med - 1.5, y: y - 13, width: 3, height: 26, r: 1 }, style: { fill: rows[i][2] } },
          ] };
        }, data: rows.map((_, i) => [i]), encode: { y: 0 } },
    ],
  }, true);

  const kinds = ["text", "image", "video", "audio", "sticker", "document", "media"];
  const kn = { text: "Text", image: "Bilder", video: "Videos", audio: "Sprachnachr.", sticker: "Sticker", document: "Dokumente", media: "Medien" };
  const k = d.kinds || { me: {}, them: {} };
  const used = kinds.filter((x) => k.me[x] || k.them[x]);
  $("#person-kinds").innerHTML = used.length ? `<table><thead><tr><th></th>${used.map((x) => `<th>${kn[x]}</th>`).join("")}</tr></thead>
    <tbody><tr><td>Ich</td>${used.map((x) => `<td>${fmt(k.me[x] || 0)}</td>`).join("")}</tr>
    <tr><td>${esc(first)}</td>${used.map((x) => `<td>${fmt(k.them[x] || 0)}</td>`).join("")}</tr></tbody></table>` : "";

  const chips = (arr) => (arr && arr.length ? arr.map(([w, n]) => `<span class="chip">${esc(w)}<em>${fmt(n)}</em></span>`).join("") : '<span class="muted">–</span>');
  $("#emoji-me").innerHTML = chips(d.emojis?.me);
  $("#emoji-them").innerHTML = chips(d.emojis?.them);
  $("#words").innerHTML = chips(d.words);
  const groups = Object.entries(d.groups || {});
  $("#person-groups-card").style.display = groups.length ? "" : "none";
  $("#person-groups").innerHTML = chips(groups);
}

/* -------------------------------------------------------- mood timeline */
async function renderMood(first) {
  const t = await api("mood/" + encodeURIComponent(state.person), { freq: state.moodFreq });
  const o = baseOpts();
  const periods = t.periods || [];
  const unit = { W: "Woche ab", M: "Monat", Q: "Quartal" }[t.freq] || "";
  const zoom = [{ type: "inside" }, { type: "slider", height: 16, bottom: 4 }];
  chart("chart-mood").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, formatter: (ps) => {
      const i = ps[0].dataIndex;
      const n = t.pos[i] + t.neu[i] + t.neg[i];
      if (!n && !t.group[i]) return `${unit} ${periods[i]}<br>kein Kontakt`;
      return `${unit} ${periods[i]}<br>${fmt(n)} Direktnachrichten: ${fmt(t.pos[i])} positiv, ${fmt(t.neu[i])} neutral, ${fmt(t.neg[i])} negativ`
        + (t.group[i] ? `<br>${fmt(t.group[i])} Nachrichten in Gruppen` : "")
        + `<br>Netto-Stimmung: ${moodLabel(t.net[i])}`;
    } },
    legend: { data: ["positiv", "neutral", "negativ"], top: 0, right: 0, textStyle: { color: css("--text-secondary") }, icon: "roundRect" },
    grid: { left: 90, right: 16, top: 28, bottom: 8 },
    dataZoom: [{ type: "inside", xAxisIndex: 0 }],
    xAxis: axis({ type: "category", data: periods, splitLine: { show: false }, axisLabel: { show: false } }),
    yAxis: axis({ type: "value", axisLabel: { color: css("--text-secondary"), formatter: (v) => Math.abs(v) } }),
    series: [
      { name: "neutral", type: "bar", stack: "up", data: t.neu, itemStyle: { color: css("--div-mid") }, barCategoryGap: "15%" },
      { name: "positiv", type: "bar", stack: "up", data: t.pos, itemStyle: { color: css("--div-pos"), borderRadius: [3, 3, 0, 0] } },
      { name: "negativ", type: "bar", stack: "down", data: t.neg.map((v) => -v), itemStyle: { color: css("--div-neg"), borderRadius: [0, 0, 3, 3] } },
    ],
  }, true);

  const rows = ["Gesamt", "Ich", first];
  const cells = [];
  periods.forEach((_, i) => {
    [t.net[i], t.net_me[i], t.net_them[i]].forEach((v, r) => { if (v != null) cells.push([i, r, v]); });
  });
  chart("chart-moodband").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, formatter: (p) => `${unit} ${periods[p.value[0]]} · ${esc(rows[p.value[1]])}<br>${moodLabel(p.value[2])}` },
    grid: { left: 90, right: 16, top: 4, bottom: 46 },
    dataZoom: zoom,
    xAxis: axis({ type: "category", data: periods, splitLine: { show: false } }),
    yAxis: axis({ type: "category", data: rows, inverse: true, splitLine: { show: false }, axisLabel: { color: css("--text-primary") } }),
    visualMap: { show: false, min: -MOOD_MAX, max: MOOD_MAX, dimension: 2,
      inRange: { color: [css("--div-neg"), css("--div-mid"), css("--div-pos")] } },
    series: [{ type: "heatmap", data: cells, itemStyle: { borderColor: css("--surface-1"), borderWidth: 1 } }],
  }, true);
  const emo = t.emotions || {};
  chart("chart-emotime").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, trigger: "axis", order: "seriesDesc", valueFormatter: (v) => (v == null ? "–" : v + " %") },
    legend: { data: EMOTIONS.map((e) => EMO_LABEL[e]), top: 0, textStyle: { color: css("--text-secondary") }, icon: "roundRect" },
    grid: { left: 90, right: 16, top: 34, bottom: 24 },
    dataZoom: [{ type: "inside" }],
    xAxis: axis({ type: "category", data: periods, splitLine: { show: false } }),
    yAxis: axis({ type: "value", max: 100, axisLabel: { color: css("--text-secondary"), formatter: "{value} %" } }),
    series: EMOTIONS.map((e) => ({
      name: EMO_LABEL[e], type: "bar", stack: "emo", data: emo[e] || [], barCategoryGap: "15%",
      itemStyle: { color: emoColor(e), borderColor: css("--surface-1"), borderWidth: 0.5 }, emphasis: { focus: "series" },
    })),
  }, true);
  const person = { id: state.person, name: $("#person-name").textContent };
  ["chart-mood", "chart-moodband", "chart-emotime"].forEach((id) => onPeriodClick(id, (i) => ({ freq: t.freq, period: periods[i],
    persons: [{ ...person, count: (t.pos[i] || 0) + (t.neu[i] || 0) + (t.neg[i] || 0) }].filter((p) => p.count) })));
  // all grids use the same fixed left offset, so the x positions match; link zoom + hover
  echarts.connect([chart("chart-mood"), chart("chart-moodband"), chart("chart-emotime")]);
}

/* ------------------------------------------------------------- emotions */
let emoSelected = null;
function renderEmotions(d, first) {
  const prof = d.emotion_profile || { me: {}, them: {} };
  const o = baseOpts();
  const cats = [...EMOTIONS].reverse();
  chart("chart-emoprofile").setOption({
    textStyle: o.textStyle,
    tooltip: { ...o.tooltip, trigger: "axis", axisPointer: { type: "shadow" }, valueFormatter: (v) => v + " %" },
    legend: { data: ["Ich", first], top: 0, right: 0, textStyle: { color: css("--text-secondary") }, icon: "roundRect" },
    grid: { left: 8, right: 40, top: 28, bottom: 8, containLabel: true },
    xAxis: axis({ type: "value", axisLabel: { color: css("--text-secondary"), formatter: "{value} %" } }),
    yAxis: axis({ type: "category", data: cats.map((e) => EMO_LABEL[e]), splitLine: { show: false }, axisLabel: { color: css("--text-primary") } }),
    series: [
      { name: "Ich", type: "bar", data: cats.map((e) => prof.me[e] || 0), itemStyle: { color: css("--series-1"), borderRadius: [0, 4, 4, 0] }, barMaxWidth: 12,
        label: { show: true, position: "right", color: css("--text-secondary"), fontSize: 10, formatter: (p) => (p.value >= 1 ? Math.round(p.value) + "%" : "") } },
      { name: first, type: "bar", data: cats.map((e) => prof.them[e] || 0), itemStyle: { color: css("--series-2"), borderRadius: [0, 4, 4, 0] }, barMaxWidth: 12,
        label: { show: true, position: "right", color: css("--text-secondary"), fontSize: 10, formatter: (p) => (p.value >= 1 ? Math.round(p.value) + "%" : "") } },
    ],
  }, true);
  const c = chart("chart-emoprofile");
  c.off("click");
  c.on("click", (p) => { emoSelected = cats[p.dataIndex]; showExamples(d, first); });
  if (!emoSelected || !(d.emotion_examples || {})[emoSelected]) {
    // default: strongest emotion of the counterpart
    emoSelected = EMOTIONS.reduce((a, b) => ((prof.them[b] || 0) > (prof.them[a] || 0) ? b : a), EMOTIONS[0]);
  }
  showExamples(d, first);
}

function showExamples(d, first) {
  $("#emo-chips").innerHTML = EMOTIONS.map((e) =>
    `<button class="chip btn ${e === emoSelected ? "active" : ""}" data-e="${e}">${EMO_LABEL[e]}</button>`).join("");
  $$("#emo-chips button").forEach((b) => (b.onclick = () => { emoSelected = b.dataset.e; showExamples(d, first); }));
  const ex = (d.emotion_examples || {})[emoSelected] || { me: [], them: [] };
  const col = (title, list) => `<div><h3>${esc(title)}</h3>${list.length
    ? list.map((m) => `<div class="msg" style="border-color:${emoColor(emoSelected)}">${esc(m.text)}<small>${m.date}<a href="/train#msg=${m.id}" target="_blank">✎ korrigieren</a></small></div>`).join("")
    : '<span class="muted">keine</span>'}</div>`;
  $("#emo-examples").innerHTML = col("Ich", ex.me) + col(first, ex.them);
}

/* --------------------------------------------------------------- navigation */
function switchTab(tab) {
  state.tab = tab;
  history.replaceState(null, "", "#" + (tab === "person" && state.person ? "person:" + state.person : tab));
  $$(".tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  $$(".tab").forEach((s) => s.classList.toggle("active", s.id === "tab-" + tab));
  render();
}

async function render() {
  if (state.tab === "network") await renderNetwork();
  else if (state.tab === "overview") await renderOverview();
  else await renderPerson();
  Object.values(state.charts).forEach((c) => c.resize());
}

async function refresh() {
  await loadSummary();
  state.people = await api("people");
  fillPersonSelect();
  await render();
}

function addDays(iso, n) {
  const d = new Date(iso);
  d.setDate(d.getDate() + n);
  return d.toISOString().slice(0, 10);
}

async function init() {
  $$(".tabs button").forEach((b) => (b.onclick = () => switchTab(b.dataset.tab)));
  $$("#mood-freq button").forEach((b) => (b.onclick = () => {
    state.moodFreq = b.dataset.f;
    $$("#mood-freq button").forEach((x) => x.classList.toggle("active", x === b));
    renderMood($("#lbl-them").textContent);
  }));
  $$("#net-color button").forEach((b) => (b.onclick = () => {
    state.netColor = b.dataset.c;
    $$("#net-color button").forEach((x) => x.classList.toggle("active", x === b));
    renderNetwork();
  }));
  $("#start").onchange = (e) => { state.start = e.target.value; refresh(); };
  $("#end").onchange = (e) => { state.end = e.target.value; refresh(); };
  $$(".presets button").forEach((b) => (b.onclick = () => {
    const p = b.dataset.preset;
    state.end = p === "all" ? "" : state.fullRange.max;
    state.start = p === "all" ? "" : addDays(state.fullRange.max, -Number(p));
    $("#start").value = state.start;
    $("#end").value = state.end;
    refresh();
  }));
  await loadSummary();
  // stable colour slots from the unfiltered ranking
  const all = await api("people");
  all.filter((p) => p.total > 0).forEach((p, i) => (state.colorRank[p.id] = i));
  state.people = state.allPeople = all;
  initTimelinePicker();
  initViewer();
  fillPersonSelect();
  // deep links: #overview, #person:<id>
  const h = decodeURIComponent(location.hash.slice(1));
  if (h.startsWith("person:")) { state.person = h.slice(7); state.tab = "person"; }
  else if (["network", "overview", "person"].includes(h)) state.tab = h;
  switchTab(state.tab);
}
init().catch((e) => { document.querySelector("main").innerHTML = `<div class="card">Fehler: ${esc(e.message)}</div>`; });
