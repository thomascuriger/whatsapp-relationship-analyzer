/* Training app: label messages with emotions / valence; train + apply the model. */
"use strict";

const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const css = (v) => getComputedStyle(document.body).getPropertyValue(v).trim();
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

const EMOTIONS = ["freude", "liebe", "dankbarkeit", "humor", "ueberraschung", "sorge", "trauer", "wut"];
const EMO_LABEL = { freude: "😊 Freude", liebe: "❤️ Zuneigung", dankbarkeit: "🙏 Dankbarkeit", humor: "😂 Humor",
  ueberraschung: "😮 Überraschung", sorge: "😟 Sorge/Stress", trauer: "😢 Traurigkeit", wut: "😠 Ärger" };
const EMO_VALENCE = { freude: 1, liebe: 1, dankbarkeit: 0.8, humor: 0.6, ueberraschung: 0, sorge: -0.7, trauer: -1, wut: -1 };
const emoColor = (e) => css(`--series-${EMOTIONS.indexOf(e) + 1}`);
const VAL_LABEL = { "-1": "negativ", "0": "neutral", "1": "positiv" };
const KIND = { image: "📷 Bild", video: "🎬 Video", audio: "🎤 Sprachnachricht", sticker: "Sticker", document: "📄 Dokument", media: "Medien" };

const st = {
  current: null,     // {message, context, suggestion, label}
  emotions: new Set(),
  valence: null,     // null = infer from emotions
  irony: false,
  history: [],       // ids shown before (for "back")
  skipped: new Set(),
  prefetch: null,    // promise of the next message, loaded while the user rates the current one
  busy: false,       // true while saving/loading: input is ignored so a rating can never
                     // land on the previous message (fast Enter presses)
};

/* run an action exclusively; key presses during it are dropped */
async function exclusive(fn) {
  if (st.busy) return;
  st.busy = true;
  document.body.classList.add("busy");
  try { await fn(); } finally {
    st.busy = false;
    document.body.classList.remove("busy");
  }
}

async function api(path, opts) {
  const r = await fetch("/api/train/" + path, opts);
  if (!r.ok) throw new Error(path + ": " + r.status);
  return r.json();
}
const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });

/* ---------------------------------------------------------------- loading */
function filters(extraExclude = []) {
  return new URLSearchParams({
    mode: $("#mode").value, emotion: $("#emotion").value, person: $("#person").value, side: $("#side").value,
    exclude: [...st.skipped].slice(-200).concat(extraExclude).join(","),
  });
}

function startPrefetch() {
  const ex = st.current ? [st.current.message.id] : [];
  st.prefetch = api("next?" + filters(ex)).catch(() => null);
}

async function loadNext() {
  // use the prefetched message if there is one (instant), otherwise ask the server
  let d = st.prefetch ? await st.prefetch : null;
  st.prefetch = null;
  if (!d || (!d.done && d.message && st.current && d.message.id === st.current.message.id)) {
    d = await api("next?" + filters());
  }
  if (d.done) {
    st.current = null;
    $("#convo").innerHTML = '<div class="done">Keine weiteren Nachrichten für diese Auswahl. 🎉</div>';
    $("#chat-title").textContent = "Fertig";
    $("#chat-meta").textContent = "";
    return;
  }
  show(d);
}

async function loadMessage(id, pushHistory = true) {
  const d = await api("message/" + id);
  show(d, pushHistory);
}

function show(d, pushHistory = true) {
  if (pushHistory && st.current) st.history.push(st.current.message.id);
  st.current = d;
  const lab = d.label;
  st.emotions = new Set(lab ? lab.emotions : []);
  st.valence = lab ? lab.valence : null;
  st.irony = lab ? lab.irony : false;
  const m = d.message;
  $("#chat-title").textContent = m.is_group ? m.chat : `Chat mit ${m.chat}`;
  $("#chat-meta").textContent = new Date(m.ts * 1000).toLocaleString("de-CH", { dateStyle: "medium", timeStyle: "short" })
    + (lab ? " · bereits bewertet (bearbeiten)" : "");
  $("#convo").innerHTML = d.context.map((c) => {
    const body = c.text ? esc(c.text) : esc(KIND[c.kind] || c.kind);
    const cls = ["bubble", c.from_me ? "me" : "", c.id === m.id ? "target" : "", c.text ? "" : "media"].join(" ");
    const who = m.is_group || c.id === m.id ? `<small>${esc(c.sender)}</small>` : "";
    return `<div class="${cls}">${who}${body}</div>`;
  }).join("");
  renderSuggestion();
  renderControls();
  startPrefetch();
}

function renderSuggestion() {
  const s = st.current?.suggestion;
  const on = $("#show-suggestion").checked && s;
  $("#suggestion").hidden = !on;
  if (!on) return;
  const v = s.valence > 0.2 ? "positiv" : s.valence < -0.2 ? "negativ" : "neutral";
  const emos = s.emotions.length ? s.emotions.map((e) => EMO_LABEL[e]).join(", ") : "keine Emotion";
  $("#suggestion").innerHTML = `${s.source === "model" ? "Modell" : "Lexikon"} meint: <b>${emos}</b> · ${v} (${Math.round(s.valence * 100)})`;
}

/* --------------------------------------------------------------- controls */
function inferredValence() {
  const v = [...st.emotions].reduce((a, e) => a + EMO_VALENCE[e], 0);
  return v > 0.2 ? 1 : v < -0.2 ? -1 : 0;
}

function renderControls() {
  $("#emo-buttons").innerHTML = EMOTIONS.map((e, i) =>
    `<button data-e="${e}" class="${st.emotions.has(e) ? "on" : ""}"><kbd>${i + 1}</kbd><i style="background:${emoColor(e)}"></i>${EMO_LABEL[e]}</button>`).join("");
  $$("#emo-buttons button").forEach((b) => (b.onclick = () => toggleEmotion(b.dataset.e)));
  const v = st.valence ?? inferredValence();
  $$("#valence button").forEach((b) => {
    const active = Number(b.dataset.v) === v;
    b.classList.toggle("active", active);
    b.classList.toggle("inferred", active && st.valence == null);
  });
  $("#valence-hint").textContent = st.valence == null ? "automatisch aus Emotionen" : "";
  $("#irony").checked = st.irony;
}

function toggleEmotion(e) {
  st.emotions.has(e) ? st.emotions.delete(e) : st.emotions.add(e);
  renderControls();
}

function setValence(v) {
  st.valence = st.valence === v ? null : v;
  renderControls();
}

const save = () => exclusive(async () => {
  if (!st.current) return;
  const id = st.current.message.id;
  const res = await post("label", { id, emotions: [...st.emotions], valence: st.valence, irony: st.irony });
  renderStats(res.stats);          // progress updates immediately from the save response
  flash();
  await loadNext();
});

const skip = () => exclusive(async () => {
  if (!st.current) return;
  st.skipped.add(st.current.message.id);
  await loadNext();
});

const back = () => exclusive(async () => {
  const id = st.history.pop();
  if (id != null) await loadMessage(id, false);
});

function flash() {
  const el = $("#n-labels");
  el.classList.remove("flash");
  void el.offsetWidth;  // restart animation
  el.classList.add("flash");
}

/* ------------------------------------------------------------ stats/model */
async function refreshStats() {
  renderStats(await api("stats"));
}

async function loadPersons() {
  const persons = await api("persons");
  $("#person").innerHTML = '<option value="">alle</option>'
    + persons.map((p) => `<option value="${esc(p.id)}">${esc(p.name)}</option>`).join("");
}

function renderStats(s) {
  $("#n-labels").textContent = s.n.toLocaleString("de-CH");
  $("#progress-note").textContent = s.n < s.min_labels
    ? `Noch ${s.min_labels - s.n} bis zum ersten Training. Pro Emotion braucht das Modell mind. ${s.min_class} Beispiele.`
    : `Pro Emotion mind. ${s.min_class} Beispiele nötig, damit das Modell sie lernt.`;
  const max = Math.max(s.min_class * 2, ...Object.values(s.emotions));
  $("#emo-progress").innerHTML = EMOTIONS.map((e) => {
    const n = s.emotions[e];
    const ok = n >= s.min_class;
    return `<div class="row"><span>${EMO_LABEL[e]}</span><div class="bar"><span style="width:${(100 * n) / max}%;background:${emoColor(e)};opacity:${ok ? 1 : 0.45}"></span></div><span class="num">${n}${ok ? "" : "*"}</span></div>`;
  }).join("") + `<div class="row"><span>Stimmung</span><span class="muted">${["-1", "0", "1"].map((k) => `${VAL_LABEL[k]} ${s.valence[k] || 0}`).join(" · ")}</span><span></span></div>`;
  $("#recent").innerHTML = s.recent.length ? s.recent.map((r) =>
    `<div data-id="${r.id}">${esc(r.text)} <em>· ${r.emotions.map((e) => EMO_LABEL[e].split(" ")[0]).join("") || "–"} ${VAL_LABEL[r.valence]}</em></div>`).join("")
    : '<span class="muted">noch nichts</span>';
  $$("#recent div").forEach((d) => (d.onclick = () => exclusive(() => loadMessage(Number(d.dataset.id)))));
  renderModel(s.metrics);
}

function renderModel(m) {
  if (!m) { $("#model-status").textContent = "Noch nicht trainiert."; $("#fit-result").innerHTML = ""; return; }
  const when = new Date(m.trained_at * 1000).toLocaleString("de-CH", { dateStyle: "short", timeStyle: "short" });
  $("#model-status").innerHTML = `Trainiert am ${when} mit ${m.n_labels} Bewertungen.
    Kreuzvalidierung: das Modell ersetzt das Lexikon nur dort, wo es besser abschneidet (F1).`;
  const row = (name, i) => {
    if (!i || i.model_f1 == null) return `<tr><td>${name}</td><td colspan="3" class="muted">${i ? i.positives + " Beispiele – zu wenig" : "–"}</td></tr>`;
    return `<tr><td>${name}</td><td>${i.model_f1.toFixed(2)}</td><td>${i.lexicon_f1.toFixed(2)}</td><td>${i.used ? "✅ Modell" : "Lexikon"}</td></tr>`;
  };
  $("#fit-result").innerHTML = `<table><thead><tr><th></th><th>Modell</th><th>Lexikon</th><th>verwendet</th></tr></thead><tbody>
    ${row("Stimmung", m.valence)}${EMOTIONS.map((e) => row(EMO_LABEL[e], m.emotions[e])).join("")}</tbody></table>`;
}

async function fit() {
  const b = $("#btn-fit");
  b.disabled = true;
  b.textContent = "Trainiere … (kann ~1 Min dauern)";
  try {
    const m = await post("fit");
    if (!m.ok) alert(m.reason);
    await refreshStats();
  } finally {
    b.disabled = false;
    b.textContent = "Trainieren & anwenden";
  }
}

/* ------------------------------------------------------------------- init */
document.addEventListener("keydown", (ev) => {
  if (ev.target.tagName === "SELECT" || ev.target.tagName === "INPUT" && ev.target.type !== "checkbox") return;
  if (ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const k = ev.key.toLowerCase();
  if (st.busy) { ev.preventDefault(); return; }   // never apply input to a message that is being replaced
  if (k >= "1" && k <= "8") toggleEmotion(EMOTIONS[Number(k) - 1]);
  else if (k === "0") { st.emotions.clear(); renderControls(); }
  else if (k === "a") setValence(-1);
  else if (k === "s") setValence(0);
  else if (k === "d") setValence(1);
  else if (k === "i") { st.irony = !st.irony; renderControls(); }
  else if (k === "v") { $("#show-suggestion").checked = !$("#show-suggestion").checked; renderSuggestion(); }
  else if (k === "enter") save();
  else if (k === "arrowright") skip();
  else if (k === "backspace" || k === "arrowleft") back();
  else return;
  ev.preventDefault();
});

$$("#valence button").forEach((b) => (b.onclick = () => setValence(Number(b.dataset.v))));
$("#irony").onchange = (e) => { st.irony = e.target.checked; };
$("#show-suggestion").onchange = renderSuggestion;
$("#btn-save").onclick = save;
$("#btn-skip").onclick = skip;
$("#btn-back").onclick = back;
$("#btn-fit").onclick = fit;
$("#emotion").innerHTML = EMOTIONS.map((e) => `<option value="${e}">${EMO_LABEL[e]}</option>`).join("");
// a filter change makes the prefetched message stale
$("#mode").onchange = () => { $("#emotion-wrap").hidden = $("#mode").value !== "emotion"; st.prefetch = null; exclusive(loadNext); };
["#emotion", "#person", "#side"].forEach((s) => ($(s).onchange = () => { st.prefetch = null; exclusive(loadNext); }));

(async () => {
  await refreshStats();
  loadPersons();  // slower (runs the analysis), not needed for the first message
  const m = location.hash.match(/msg=(\d+)/);   // deep link from the analysis ("korrigieren")
  await exclusive(() => (m ? loadMessage(Number(m[1]), false) : loadNext()));
})().catch((e) => { $("#convo").innerHTML = `<div class="done">Fehler: ${esc(e.message)}</div>`; });
