# CLAUDE.md – WhatsApp Relationship Analyzer (`wara`)

Local Python app: imports WhatsApp histories (Android + iOS), detects mood and emotions
(tuned for **Swiss German**), and visualizes relationships in the browser. Users can rate
messages in a training app; ratings and a model trained on them feed back into the analysis.
Public repo – the users' chats never are.

## Rules
- **Privacy first.** Everything in `data/` is git-ignored (except `data/README.md`), as are
  `*.db`, `*.model.pkl`, `labels*.json`, backups, `.vcf`, chat exports. Before every commit,
  check `git diff --cached --name-only` for private files.
- **No message content to external services** (cloud LLMs, sentiment APIs) unless the user
  explicitly asks. Server binds to 127.0.0.1. Only ECharts is loaded from a CDN.
- **Languages:** UI text German; code, comments, README, commits English.
- Demo data (`wara demo`) is fictional and generated on demand – use it for all development
  and screenshots; never put real messages in tests, docs or commits.

## Releases
- Release only when CI is green. Exception (decided 2026-12-31 for v1.0.1): a job that never started
  because GitHub had no free runner does not block a release, if the same OS passed with another
  Python version. A test that ran and failed always blocks.

## Commands
```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/wara demo --serve                 # fictional data -> data/demo/demo.db, UI on :8765
.venv/bin/wara import <json|txt|zip|dir>... [--me "Name"] [--db data/wara.db]
.venv/bin/wara update-ios [--serve]         # newest local iPhone backup -> import (ios_backup.py)
.venv/bin/wara serve [--db ...]             # no auto-reload: restart after Python changes
.venv/bin/wara train [--fit]                # labelling app on /train, or train headless
.venv/bin/wara labels export|import data/labels.json
.venv/bin/wara sentiment --method transformer|lexicon   # optional local model
.venv/bin/pytest -q
```
Visual check: deep links `/#overview`, `/#person:<id>`, `/train#msg=<id>`; headless screenshot:
`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --window-size=1500,1200 --virtual-time-budget=15000 --screenshot=out.png "http://127.0.0.1:8765/#person:41791110001"`

## Data flow
```
phone backup ──Whatsapp-Chat-Exporter──> result.json ─┐
"Export chat" .txt/.zip ──────────────────────────────┴─> importers/ ─> store.py (SQLite)
                                                                          │
lexicon.py ─┐                                                             v
training.py (labels, model_pred) ─┼─> analysis.py (Analyzer, pandas) ─> server.py ─> static/
sentiment.py (optional transformer)┘
```
- `store.py` – schema, identity resolution, dedupe. `importers/wce_json.py`, `importers/txt_export.py`.
- `lexicon.py` – `analyze(text) -> (valence, {emotion: weight})`; `sentiment.py` wraps it.
- `training.py` – labels, `Sampler` (what to rate next), model, `fit_and_apply`, `load_overrides`.
- `analysis.py` – everything the UI shows; `demo.py` – personas with intensity + mood keyframes.
- `static/` – `index.html`/`app.js` (analysis), `train.*` (training app); vanilla JS + ECharts.

## Design decisions & gotchas
**Import / identity**
- We don't decrypt backups ourselves; Whatsapp-Chat-Exporter (WCE) does, we read its JSON.
- Person ids: `me`; phone digits (`41791234567`); else `name:<Display Name>`; groups `group:<jid|name>`.
  TXT names are resolved against known persons → JSON must be imported before TXT (CLI sorts).
  `data/aliases.json` forces merges/renames (e.g. TXT group ↔ JSON group).
- Dedupe key = chat|sender|minute|text-or-media|sha1(text)[:12]#occurrence (minute: Android TXT
  has no seconds). WhatsApp's message id (`ext_id`, WCE `key_id`) takes precedence: real Android
  and iOS exports differ in text details and group senders (number vs. name). Databases older
  than `ext_id`: re-import all JSON into a fresh DB. Direct chats are read before groups so that
  group senders known by name resolve to the phone number regardless of chat order. Times stored UTC; TXT local times converted with `--tz` (Europe/Zurich).

- Newer backups of the same phone: `ext_id` + time identifies a message even if it was edited or the
  contact renamed; direct chats that moved to an `@lid` key are recognized by their first messages.
- WCE skips extraction if its media folder exists and silently reuses the old chats → always
  convert into an empty folder (`update-ios` uses a temporary one and deletes it).

**Lexicon (Swiss German)** – tune by adding cases to `tests/test_lexicon.py` first
- Normalize ä→ae, ö→oe, ü→ue and collapse repeated letters. *Not* ä→a/e: "schön" became
  "schon" and the frequent "scho" (already) counted as joy.
- "no" = "still" in Swiss German → not a negation. No `miss*` entries ("mis" = my).
- Weak words alone ("ok", "guet", "merci", "sorry") stay neutral; 👍/👌 are not emotions.
- Lexicon valence has a positive baseline → changes over time matter more than absolute values.

**Training**
- Precedence: human label > trained model > transformer > lexicon (`Analyzer.reload`).
- Labels keyed by `messages.dedupe` → survive re-imports into a fresh DB.
- Model = char n-gram TF-IDF (normalized text) + lexicon features → logistic regression;
  per component (valence, each emotion) used **only if its CV-F1 beats the lexicon**.
  Thresholds: first fit ≥ 30 labels, emotion ≥ 8 positives (`MIN_LABELS`, `MIN_CLASS`).
- Sampler: 40 % random / 30 % uncertain / 30 % rarest emotion; identical texts offered once;
  suggestions hidden by default (anchoring).
- Training UI: every action runs through `exclusive()` and input is dropped while busy –
  otherwise a fast Enter rated the *previous* message (reproduced with Playwright: 2 of 34
  labels on the wrong message). The next message is prefetched while rating, so the busy
  window is tiny. Save returns the progress stats (`label_stats()`) – no second request;
  the slow persons list has its own endpoint.
- Labelled media messages have `text` = NaN in pandas: never call string methods on it
  unchecked (that crash froze the progress panel).

**Analysis / charts**
- Relationship score = Σ 0.5^(age_days/120) over direct messages + 0.15 × group messages.
- Net mood = (pos − neg)/n, thresholds ±0.2, ≥ 3 messages per period; timelines span the whole
  dataset so "no contact" shows as a gap.
- Clicking a period in the timeline or a person's charts opens the direct chat (`onPeriodClick` ->
  `/api/messages`). Weeks are Monday-Sunday = pandas `W-SUN` (`FREQS`; `W-MON` would *end* on Monday).
- Colours follow the dataviz palette: me = series-1, counterpart = series-2, mood = diverging
  red–gray–blue, emotions = slots 1–8 in `EMOTIONS` order (a "semantic" order failed the
  validator). Timeline: any persons selectable; style slots (colour,
  then dash pattern) prefer the unfiltered ranking and stay fixed while the selection changes.

## Open points
- Real WCE 0.14.0 exports (Android crypt15 + encrypted iOS) import correctly. WCE writes line breaks as
  `<br>`: the importer converts them, `Store` migrates older DBs (`PRAGMA user_version`) incl. label keys.
- Transformer sentiment implemented but untested. No LLM for now (decided); if ever, local
  (Ollama) or Claude API only with explicit consent.
- Irony flag is stored but unused by the model.
- Ideas: media gallery, reactions, mood relative to personal baseline, static HTML report,
  vendoring ECharts.
