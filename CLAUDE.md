# CLAUDE.md – WhatsApp Relationship Analyzer (`wara`)

## Goal
A Python app that analyzes the user's WhatsApp history (Android + iOS) and visualizes
relationships with each person in the browser: network, long-term per-person timeline,
**mood (positive / neutral / negative) over time**, response times, who initiates, etc.
The code will be published in a public git repo; the user's **own chats are private sample
data and must never be committed**.

User: German-speaking (Switzerland), communicates in German and **writes their chats mostly in
Swiss German** (no standard spelling!). Wants messages checked for **emotions**, not just
positive/negative. UI texts are German; code, comments and README are English.

## Privacy rules (non-negotiable)
- Everything under `data/` is git-ignored (except `data/README.md`). Also ignored globally:
  `*.db`, `*.crypt1x`, `msgstore*`, `ChatStorage*`, `*.vcf`, `WhatsApp Chat*.txt/zip`, `result.json`.
- Before any commit, run `git status` and check that no private data is staged.
- Never send message content to external services (no cloud LLM/sentiment APIs) unless the
  user explicitly asks for it. Server binds to 127.0.0.1 only.
- Demo data (`wara demo`) is fully fictional and generated on demand (not committed).

## User's data situation
- **Android**: has an end-to-end encrypted backup (`msgstore.db.crypt15`). Decrypting needs the
  64-digit key; if a password was used instead, it must be switched to the 64-digit key and a
  new backup made. Contact names are not in the backup → use a `.vcf` export with
  WCE `--enrich-from-vcards`.
- **iOS**: backs up to iCloud – not directly readable. Path: local Finder backup on the Mac
  (`~/Library/Application Support/MobileSync/Backup/<UDID>`), then WCE `-i`.
- Both devices have chats and images. The same chats may exist on both → dedupe matters.
- Status (2026-12-30): no real data imported yet; everything built/tested with demo data.

## Architecture
```
src/wara/
  cli.py            wara demo | import | serve | sentiment | stats
  store.py          normalized SQLite (meta, chats, persons, messages) + identity + dedupe
  importers/
    wce_json.py     Whatsapp-Chat-Exporter JSON (primary path for Android & iOS)
    txt_export.py   WhatsApp "Export chat" .txt/.zip (de/en, iOS/Android header formats)
  lexicon.py        Swiss German/German/English emotion + valence lexicon (spelling normalization,
                    emojis, laughter, negations, weak words) -> analyze(text) = (valence, {emotion: w})
  sentiment.py      valence: lexicon (default) or optional transformer (cached in `sentiment` table)
  training.py       labels (human ratings), Sampler (which message to rate next), model
                    (char n-gram TF-IDF + lexicon features -> logistic regression), fit_and_apply
  analysis.py       pandas analytics -> JSON for the UI (Analyzer class)
  server.py         Flask: / + /api/{summary,people,network,timeline,person/<id>,mood/<id>,reload}
                    /train + /api/train/{next,message/<id>,label,label/<id> DELETE,stats,fit}
  demo.py           fictional personas with intensity + mood keyframes -> WCE JSON + iOS TXT zips
  static/           index.html, app.js (vanilla JS + ECharts via CDN), style.css;
                    train.html/js/css = labelling app (keyboard: 1-8 emotions, A/S/D valence, I irony,
                    Enter save, → skip, Backspace back, V show suggestion)
tests/              pytest: importers, dedupe, lexicon (expected Swiss German cases), analysis on demo data
```

### Key design decisions
- **WCE as decryption/extraction layer**: we don't reimplement crypt15 decryption or iOS backup
  parsing; we consume WCE's JSON (`-j`). Direct readers for `msgstore.db` / `ChatStorage.sqlite`
  could be added later as importers if WCE's JSON lacks fields (e.g. reactions, quoted msgs,
  group sender JIDs).
- **Identity**: me = `"me"`; persons with phone → digits id (`41791234567`); otherwise
  `name:<Display Name>`. Group chats → `group:<jid-or-name>`. Names are resolved against known
  persons (case-insensitive) → import JSON before TXT (CLI sorts this automatically).
  `data/aliases.json` forces merges/renames.
- **Dedupe key**: chat|sender|minute(ts)|text-or-media|sha1(text)[:12]#occurrence. Minute
  precision because Android TXT exports have no seconds.
- **Time**: stored as UTC unix seconds. TXT exports are local time → converted with `--tz`
  (default Europe/Zurich).
- **Relationship score**: sum over direct messages of 0.5^(age_days/120) + 0.15 × weighted
  group messages. Tunable constants at top of `analysis.py`.
- **Mood**: per message score in [-1,1]; polarity with thresholds ±0.2; "net mood" of a set =
  mean polarity = (pos − neg)/n. Per-period values need ≥ 3 messages. The mood timeline spans
  the whole dataset so periods without contact show as gaps.
- **Training / human labels** (training.py): precedence in the analysis is
  human label > trained model > transformer valence > lexicon. Labels are keyed by
  `messages.dedupe` (stable across re-imports), exportable via `wara labels export`.
  The model is retrained by the user ("Trainieren & anwenden" or `wara train --fit`); it is
  evaluated with k-fold CV against the lexicon and used **only per component (valence / each
  emotion) where its F1 is higher**. Emotions need ≥ 8 positive labels (MIN_CLASS), first
  training ≥ 30 labels. Predictions for all messages are written to `model_pred`; the pickle
  lives next to the DB (`<db>.model.pkl`, git-ignored). Sampler: mixed = 40 % random,
  30 % uncertain (near thresholds / model vs lexicon disagree), 30 % rarest lexicon emotion;
  identical normalized texts are offered only once. Suggestions are hidden by default
  (anchoring bias). Simulation on demo data (168 oracle labels): model beat lexicon on
  valence, freude, wut.
- **Emotions** (lexicon.py): freude, liebe, dankbarkeit, humor, ueberraschung, sorge, trauer, wut.
  Normalization ä→ae/ö→oe/ü→ue + collapse repeated letters. NOT ä→a/e: that made "schön"=="schon"
  and the very common "scho" (already) counted as joy. Swiss "no" (= still) is not a negation;
  "mis" (= my) collides with "miss" after collapsing, so no `miss*` entries. Weak words
  ("ok", "guet", "merci", "sorry") alone keep a message neutral. 👍/👌 are acknowledgements,
  not emotions. When tuning: add cases to tests/test_lexicon.py first, check the
  "Beispiele" panel in the person view (shows what was classified as which emotion).
- Emotion UI: profile (me vs counterpart, % of messages), composition per period (100 % stacked),
  examples per emotion. Emotion colours = default categorical slots 1..8 in EMOTIONS order
  (a "semantic" colour order failed the palette validator).
- Lexicon sentiment has a positive baseline (small talk contains "guet", "merci", "super"),
  so absolute values are inflated; differences over time are the meaningful signal.
- Charts follow the dataviz skill palette: categorical slots in fixed order; me = series-1
  (blue), counterpart = series-2 (orange); mood uses the diverging pair red ↔ gray ↔ blue;
  timeline colours are fixed by the *unfiltered* rank so filtering doesn't repaint people.

## Commands
```bash
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'   # Python 3.11 via pyenv on this Mac
.venv/bin/wara demo --serve            # demo data -> data/demo/demo.db, UI on :8765
.venv/bin/wara import <json|txt|zip|dir>... [--me "Name"] [--db data/wara.db]
.venv/bin/wara serve [--db ...]        # Flask doesn't auto-reload: restart after Python changes
.venv/bin/wara train [--fit]           # labelling app on /train, or train headless
.venv/bin/wara labels export|import data/labels.json
.venv/bin/pytest -q
```
UI deep links for screenshots: `/#overview`, `/#person:<id>`. Headless check:
`"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --window-size=1500,1200 --virtual-time-budget=15000 --screenshot=out.png "http://127.0.0.1:8765/#person:41791110001"`

## Known gaps / ideas
- WCE JSON format assumed from WCE 0.12.x (keys: name, messages{from_me,timestamp,data,media,
  mime,meta,sticker,caption,sender}); verify against a real export and adapt `wce_json.py`.
- Transformer sentiment (`cardiffnlp/twitter-xlm-roberta-base-sentiment`) is implemented but
  untested (not installed). Swiss German is hard for every model.
- TXT groups can't be merged with JSON groups automatically (no jid) → aliases.json.
- Decided 2026-12-30: no LLM for now; stay with lexicon + human labels + trained model.
  Possible later: local LLM (Ollama) or Claude API (only with explicit consent, sends text).
- Irony flag is stored with labels but not used by the model yet.
- Ideas: media/image gallery per person, reactions, calls (not in WCE JSON?), mood relative to
  personal baseline, topic detection, export of a static HTML report, vendoring ECharts.
- License not chosen yet – ask the user.
- Repo: https://github.com/thomascuriger/whatsapp-relationship-analyzer (public code, data stays local).
