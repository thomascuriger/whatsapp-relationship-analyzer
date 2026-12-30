# WhatsApp Relationship Analyzer (`wara`)

Visualize your relationships from your own WhatsApp history – locally, in the browser.

* **Network** of everyone you talk to: node size = relationship strength (volume weighted by
  recency), dashed links = people who interact with each other in groups, colour = main group
  or mood.
* **Overview**: top contacts, monthly timeline, sortable table (share of messages, who starts
  conversations, response times, trend, mood).
* **Emotions** (joy, affection, gratitude, humour, surprise, worry/stress, sadness, anger),
  tuned for **Swiss German** chats: profile per person, change over time, and example messages
  so you can see what was classified how.
* **Person view**: long-term relationship timeline (contact volume per week/month/quarter split
  into positive/neutral/negative, plus a mood band where gaps mean "no contact"), activity
  heatmap, response times, media types, emojis, frequent words, shared groups.

Everything runs on your machine. The server binds to `127.0.0.1`; only the chart library
(ECharts) is loaded from a CDN.

## Quick start (demo data)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
wara demo --serve        # generates fictional chats into data/demo and opens the UI
```

## Your own data

All private data lives in `data/` which is git-ignored (see `data/README.md`).

### 1. Get your chats out of the phone

| Source | How |
|---|---|
| **Android, E2E-encrypted backup** | Copy `Android/media/com.whatsapp/WhatsApp/Databases/msgstore.db.crypt15` (and optionally `Media/`) via USB to `data/raw/android/`. You need the **64-digit key** of the end-to-end encrypted backup. If you protected the backup with a *password*, it can't be decrypted offline: in WhatsApp → Settings → Chats → Chat backup → End-to-end encrypted backup, switch to the 64-digit key and create a new backup. |
| **iPhone (iCloud backup)** | iCloud backups can't be read directly. Make a **local backup with Finder** (Mac: connect the iPhone → Finder → "Back up all data to this Mac"; encryption optional). Backups are stored in `~/Library/Application Support/MobileSync/Backup/<UDID>` (Terminal needs Full Disk Access). |
| **Any phone, single chats** | WhatsApp → chat → "Export chat" (without media) → `.txt` / `.zip` into `data/raw/txt/`. |

### 2. Convert with Whatsapp-Chat-Exporter

[Whatsapp-Chat-Exporter](https://github.com/KnugiHK/Whatsapp-Chat-Exporter) decrypts and
reads the databases and writes JSON:

```bash
pip install -e '.[export]'

# Android (crypt15 + 64-digit key or key file)
wtsexporter -a -k <64-digit-key> -b data/raw/android/msgstore.db.crypt15 \
            -o data/exports/android -j data/exports/android/result.json

# iOS (local Finder backup; prompts for the password if encrypted)
wtsexporter -i -b ~/Library/Application\ Support/MobileSync/Backup/<UDID> \
            -o data/exports/ios -j data/exports/ios/result.json
```

Android backups don't contain your contact names (`wa.db` isn't in the backup). Export your
contacts as `.vcf` and add `--enrich-from-vcards contacts.vcf --default-country-code 41`.
Check `wtsexporter --help` for the options of your version.

### 3. Import and explore

```bash
wara import data/exports/android/result.json data/exports/ios/result.json
wara import data/raw/txt/ --me "Your Name"      # TXT exports: your name as shown in the file
wara serve
```

Messages that exist in more than one source (Android + iOS, JSON + TXT) are deduplicated.
Persons are merged by phone number and, for TXT exports, by display name.

### Merging / renaming persons

`data/aliases.json` (read on import, then re-import into a fresh DB):

```json
{
  "aliases": { "name:Anna": "41791234567", "group:Familie": "group:120363000000000001" },
  "names":   { "41791234567": "Anna Muster" }
}
```

### Teach it your language (training app)

```bash
wara train          # opens http://127.0.0.1:8765/train
```

Rate messages (shown with their conversation context) by emotion and mood – mostly with the
keyboard: `1`–`8` emotions, `A`/`S`/`D` negative/neutral/positive, `I` irony, `Enter` save,
`→` skip. Your ratings are used directly, and "Train & apply" fits a small model (character
n-grams, robust to Swiss German spelling) on them. It replaces the lexicon only where it
scores better in cross-validation. Labels survive re-imports; back them up with
`wara labels export data/labels.json`.

### Better sentiment (optional)

The default emotion/sentiment detection is an offline lexicon (`src/wara/lexicon.py`) for
Swiss German, German and English with spelling normalization, emojis and negations.
For better results, score messages with a local multilingual transformer model
(large download, nothing leaves your machine):

```bash
pip install -e '.[sentiment]'
wara sentiment --method transformer     # cached in the DB; `--method lexicon` reverts
```

## Development

```bash
pytest
```
