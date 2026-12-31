"""Command line interface: ``wara demo | import | serve | stats``."""

from __future__ import annotations

import argparse
import sys
import webbrowser
from pathlib import Path

from .importers import detect, txt_export, wce_json
from .store import Store

DEFAULT_DB = Path("data/wara.db")


def cmd_import(args) -> None:
    store = Store(args.db)
    if args.me:
        store.set_meta("me_names", args.me)
    me_names = store.get_meta("me_names", [])
    # JSON first: it carries phone numbers, so TXT names can be merged onto them
    paths = sorted(args.paths, key=lambda p: detect(p) != "wce_json")
    for p in paths:
        kind = detect(p)
        if kind == "wce_json":
            msgs = wce_json.read(p, source=args.source)
        else:
            msgs = txt_export.read([p], me_names=me_names, tz=args.tz, source=args.source or "txt")
        ins, skip = store.add_messages(msgs)
        print(f"{p}: {ins} new, {skip} duplicates ({kind})")
    print("Database:", args.db, store.stats())
    store.close()


def cmd_update_ios(args) -> None:
    from . import ios_backup

    try:
        ins, skip = ios_backup.update(args.db, args.backup)
    except ios_backup.BackupError as e:
        sys.exit(str(e))
    print(f"{ins} new messages, {skip} already known. Database: {args.db}")
    if args.serve:
        cmd_serve(args)
    else:
        print("If `wara serve` is running, restart it to see the new messages.")


def cmd_demo(args) -> None:
    from . import demo

    out = Path(args.out)
    db = Path(args.db) if args.db else out / "demo.db"
    if db.exists():
        db.unlink()
    info = demo.generate(out, seed=args.seed)
    print("Generated demo data:", info)
    store = Store(db)
    store.set_meta("me_names", [info["me"]])
    print("android:", store.add_messages(wce_json.read(out / "android" / "result.json")))
    ios = sorted((out / "ios").glob("*.zip"))
    print("ios (new, duplicates):", store.add_messages(txt_export.read(ios, me_names=[info["me"]], source="ios-txt")))
    print("Database:", db, store.stats())
    store.close()
    if args.serve:
        args.db = db
        cmd_serve(args)


def cmd_serve(args) -> None:
    from .server import create_app

    if not Path(args.db).exists():
        sys.exit(f"{args.db} not found – run `wara import ...` or `wara demo` first.")
    app = create_app(args.db, tz=args.tz)
    url = f"http://127.0.0.1:{args.port}/{getattr(args, 'path', '')}"
    print("Serving", args.db, "at", url)
    if not args.no_browser:
        webbrowser.open(url)
    app.run(host="127.0.0.1", port=args.port, debug=False)


def cmd_sentiment(args) -> None:
    from . import sentiment

    if args.method == "transformer":
        n = sentiment.compute_transformer(args.db, limit=args.limit)
        print(f"Scored {n} messages with the transformer model (cached in the database).")
    else:
        import sqlite3

        con = sqlite3.connect(args.db)
        con.execute(sentiment.SCHEMA)
        con.execute("DELETE FROM sentiment")
        con.commit()
        print("Cleared cached transformer scores – the lexicon is used again.")


def cmd_train(args) -> None:
    from . import training

    if args.fit:
        Store(args.db).close()  # brings databases of older versions up to date
        m = training.fit_and_apply(args.db)
        if not m.get("ok"):
            sys.exit(m["reason"])
        v = m.get("valence")
        if v:
            print(f"Valence: model F1 {v['model_f1']} vs lexicon {v['lexicon_f1']} -> {'used' if v['used'] else 'lexicon kept'}")
        for e, i in m["emotions"].items():
            if "model_f1" in i:
                print(f"{e:14s} model F1 {i['model_f1']} vs lexicon {i['lexicon_f1']} -> {'used' if i['used'] else 'lexicon kept'}")
            else:
                print(f"{e:14s} {i['positives']} labels (need {training.MIN_CLASS})")
        return
    args.path = "train"
    cmd_serve(args)


def cmd_labels(args) -> None:
    from . import training

    if args.action == "export":
        print(training.export_labels(args.db, args.file), "labels exported to", args.file)
    else:
        print(training.import_labels(args.db, args.file), "labels imported")


def cmd_stats(args) -> None:
    store = Store(args.db)
    print(store.stats())
    store.close()


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(prog="wara", description="WhatsApp Relationship Analyzer")
    ap.add_argument("--tz", default="Europe/Zurich", help="time zone for TXT exports and charts")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("import", help="import WCE JSON / TXT exports into the database")
    p.add_argument("paths", nargs="+")
    p.add_argument("--db", default=DEFAULT_DB)
    p.add_argument("--me", nargs="*", help="your name(s) as they appear in TXT exports (remembered)")
    p.add_argument("--source", help="label for this source, e.g. android / ios")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("update-ios", help="find the newest local iPhone backup and import new messages")
    p.add_argument("--db", default=DEFAULT_DB)
    p.add_argument("--backup", help="backup folder, if not the newest one in the default location")
    p.add_argument("--serve", action="store_true", help="start the web UI afterwards")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_update_ios)

    p = sub.add_parser("demo", help="generate fictional demo data and import it")
    p.add_argument("--out", default="data/demo")
    p.add_argument("--db", default=None)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--serve", action="store_true", help="start the web UI afterwards")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("serve", help="start the local web UI")
    p.add_argument("--db", default=DEFAULT_DB)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_serve)

    p = sub.add_parser("sentiment", help="compute message sentiment with a local model (optional)")
    p.add_argument("--db", default=DEFAULT_DB)
    p.add_argument("--method", choices=["transformer", "lexicon"], default="transformer",
                   help="transformer: score + cache with local XLM-R model; lexicon: drop cache")
    p.add_argument("--limit", type=int, help="only score this many messages (for testing)")
    p.set_defaults(func=cmd_sentiment)

    p = sub.add_parser("train", help="open the labelling app (or --fit to train headless)")
    p.add_argument("--db", default=DEFAULT_DB)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--fit", action="store_true", help="train on existing labels and apply, no UI")
    p.set_defaults(func=cmd_train)

    p = sub.add_parser("labels", help="export/import your labels (JSON, keyed by message, survives re-import)")
    p.add_argument("action", choices=["export", "import"])
    p.add_argument("file")
    p.add_argument("--db", default=DEFAULT_DB)
    p.set_defaults(func=cmd_labels)

    p = sub.add_parser("stats", help="print database statistics")
    p.add_argument("--db", default=DEFAULT_DB)
    p.set_defaults(func=cmd_stats)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
