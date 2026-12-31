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
* **Chat viewer**: click a week or month in a chart to read the messages of that period.

Everything runs on your machine. The server binds to `127.0.0.1`; only the chart library
(ECharts) is loaded from a CDN. The user interface is in German.

![Overview with top contacts and timeline](docs/overview.png)

| Network | Person | Training |
|---|---|---|
| ![Relationship network](docs/network.png) | ![Relationship timeline of one person](docs/person.png) | ![Rating messages](docs/train.png) |

![Chat viewer opened from the timeline](docs/viewer.png)

*All screenshots show generated, fictional demo data.*

## Install

You need [Python](https://www.python.org/downloads/) 3.11 or newer (a stable release, not a beta)
and [Git](https://git-scm.com/downloads). Without Git, download the ZIP from the GitHub page,
unpack it and skip the `git clone` line.

**Windows (PowerShell)**

```powershell
git clone https://github.com/thomascuriger/whatsapp-relationship-analyzer.git
cd whatsapp-relationship-analyzer
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[export]"
```

If PowerShell refuses to run `Activate.ps1`, allow it for this window and try again:
`Set-ExecutionPolicy -Scope Process RemoteSigned`

**macOS / Linux**

```bash
git clone https://github.com/thomascuriger/whatsapp-relationship-analyzer.git
cd whatsapp-relationship-analyzer
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[export]"
```

In every new terminal, go to the project folder and activate the environment again
(`Activate.ps1` or `source …/activate`) before using the commands below.

## Try it with demo data

```bash
wara demo --serve        # generates fictional chats into data/demo and opens the UI
```

Stop the server with `Ctrl+C`.

## Your own data

You need three steps: get the backup onto your computer, convert it with
[Whatsapp-Chat-Exporter](https://github.com/KnugiHK/Whatsapp-Chat-Exporter) (installed above),
and import the result. All private data lives in `data/`, which is git-ignored
(see `data/README.md`). **Never share your backup password, 64-digit key or the files in `data/`.**

### Android

**1. Create the backup.** WhatsApp → Settings → Chats → Chat backup → End-to-end encrypted backup.
Turn it on and choose the **64-digit key** (not a password or passkey – those can't be decrypted
offline). Write the key down, then tap *Back up*. If you already use a password or passkey, turn
the encryption off and on again with the 64-digit key.

**2. Copy the file.** Connect the phone via USB, choose *File transfer* on the phone and copy the
newest `msgstore…crypt15` to `data/raw/android/msgstore.db.crypt15`. It is in one of these folders:

- `Android/media/com.whatsapp/WhatsApp/Databases/`
- `WhatsApp/Databases/` (older installations)

If there is only a file with a date in its name (`msgstore-2026-12-31.1.db.crypt15`), use that one
and rename it. A `.crypt14` file was made before you turned on the encrypted backup. The backup in
Google Drive can't be downloaded directly.

**3. Optional: contact names.** The backup contains few names. Export your contacts as
`data/raw/android/contacts.vcf`.

**4. Convert.** The tool asks for the 64-digit key; nothing is shown while you type or paste it.

Windows:

```powershell
mkdir data\exports\android -Force
cd data\exports\android
wtsexporter -a -b ..\..\raw\android\msgstore.db.crypt15 -o . -j result.json --no-html
cd ..\..\..
```

macOS / Linux:

```bash
mkdir -p data/exports/android
cd data/exports/android
wtsexporter -a -b ../../raw/android/msgstore.db.crypt15 -o . -j result.json --no-html
cd ../../..
```

With contacts, add `--enrich-from-vcards <path to contacts.vcf> --default-country-code 41`
(41 = Switzerland; use your own country code).

### iPhone

iCloud backups can't be read. You need a **local backup** on your computer.

**1. Check WhatsApp.** Settings → Chats → Chat backup → End-to-end encrypted backup must be **off**
while you create the backup, otherwise the chats may be missing from it. You can turn it on again
afterwards.

**2. Create the backup.** Connect the iPhone via USB and trust the computer.

- **Windows:** install *Apple Devices* from the Microsoft Store → General →
  "Back up all of the data on your iPhone to this computer" → *Back Up Now*.
- **macOS:** Finder → your iPhone → "Back up all of the data on your iPhone to this Mac" → *Back Up Now*.

Encrypting this local backup is recommended because it contains your whole phone. Remember the
password. To read encrypted backups, install one more package (it is not on PyPI; the commit is the
version this project was tested with):

```bash
pip install "git+https://github.com/KnugiHK/iphone_backup_decrypt@190d61c849045aded1863aa4bd1466e4d265f53d"
```

**3. Find the backup folder.** It has a long name (`<UDID>`), one per device:

| System | Folder |
|---|---|
| Windows, Apple Devices | `%USERPROFILE%\Apple\MobileSync\Backup\<UDID>` |
| Windows, classic iTunes | `%APPDATA%\Apple Computer\MobileSync\Backup\<UDID>` |
| macOS | `~/Library/Application Support/MobileSync/Backup/<UDID>` (Terminal needs Full Disk Access) |

**4. Convert.** If the backup is encrypted, the tool asks for its password.

Windows:

```powershell
mkdir data\exports\ios -Force
cd data\exports\ios
wtsexporter -i -b "$HOME\Apple\MobileSync\Backup\<UDID>" -o . -j result.json --no-html
cd ..\..\..
```

macOS:

```bash
mkdir -p data/exports/ios
cd data/exports/ios
wtsexporter -i -b "$HOME/Library/Application Support/MobileSync/Backup/<UDID>" -o . -j result.json --no-html
cd ../../..
```

**Later: add new messages.** Create a new backup as in step 2, then run:

```bash
wara update-ios --serve
```

It finds the newest backup, asks for its password, imports only what is new and deletes the
unencrypted temporary files. It temporarily needs as much disk space as your WhatsApp media.
This also works for the first import, instead of steps 3 and 4 and the import below.

### Single chats, any phone

WhatsApp → chat → *Export chat* (without media). Put the `.txt` / `.zip` files into `data/raw/txt/`.
No conversion needed.

### Import and explore

Import what you have, from one or several phones:

```bash
wara import data/exports/android/result.json data/exports/ios/result.json
wara import data/raw/txt/ --me "Your Name"      # TXT exports: your name as shown in the file
wara serve                                      # http://127.0.0.1:8765
```

Import JSON before TXT. Messages that exist in several sources are stored once, and importing the
same file again is safe. Persons are merged by phone number and, where only a name is known, by
display name. Large histories (hundreds of thousands of messages) take a while to load at first.

### Clean up

The converted files in `data/exports/` contain your chats and media **unencrypted**. Once the import
looks right you can delete `data/raw/` and `data/exports/`; the analysis only needs `data/wara.db`.
After reading an encrypted iPhone backup, a decrypted list of its files can remain in your system's
temp folder.

### Troubleshooting

| Problem | Solution |
|---|---|
| `incorrect password?` (iPhone) | It is the password of the local backup, not the iPhone passcode. |
| `You don't have the dependencies to handle encrypted backup` | Install the extra package from the iPhone section. |
| `Essential WhatsApp files are missing` | Turn off WhatsApp's end-to-end encrypted backup and back up again. |
| Installing pandas or scikit-learn fails | You are probably using a Python beta. Install a stable version. |
| UI looks outdated after an update | Restart `wara serve` and reload with `Ctrl+F5`. |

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
pip install -e ".[dev]"
pytest
```

## License

[MIT](LICENSE). This project is not affiliated with WhatsApp or Meta. Only analyze chats you are
part of, and respect the privacy of the people you write with.
