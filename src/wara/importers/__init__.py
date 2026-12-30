"""Importers turn a source (WCE JSON, TXT export, ...) into RawMessages for the Store."""

from __future__ import annotations

from pathlib import Path


def detect(path: str | Path) -> str:
    """Guess the source type of a path: 'wce_json' or 'txt'."""
    p = Path(path)
    if p.is_dir():
        if any(p.glob("*.json")):
            return "wce_json"
        return "txt"
    if p.suffix.lower() == ".json":
        return "wce_json"
    if p.suffix.lower() in (".txt", ".zip"):
        return "txt"
    raise ValueError(f"Unknown source type: {p}")
