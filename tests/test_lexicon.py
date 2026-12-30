"""Expected behaviour of the Swiss German emotion lexicon. Add cases when tuning lexicon.py."""
import pytest

from wara.lexicon import analyze, dominant, normalize


@pytest.mark.parametrize("text,emotion", [
    ("Mega schön gsi geschter", "freude"),
    ("Ich freu mi riesig!", "freude"),
    ("Vermiss di ❤️", "liebe"),
    ("Ha di gern", "liebe"),
    ("Merci viel mal 🙏", "dankbarkeit"),
    ("hahaha", "humor"),
    ("Krass, ernsthaft??", "ueberraschung"),
    ("Ha voll Schiss vor dä Prüefig", "sorge"),
    ("Bin total gstresst", "sorge"),
    ("Huere truurig 😢", "trauer"),
    ("Bin so hässig", "wut"),
    ("Das nervt mi grad", "wut"),
])
def test_emotions(text, emotion):
    assert dominant(analyze(text)[1]) == emotion


@pytest.mark.parametrize("text", [
    "Weisch scho, wänn?", "Bin no am schaffe", "Hesch d'Schlüssel?", "Ok 👌", "Das isch mis Auto",
    "Sorry, ha's erst jetzt gseh", "Merci!",
])
def test_neutral(text):
    score, emos = analyze(text)
    assert emos == {} and abs(score) < 0.2


def test_negation_flips():
    assert analyze("Das isch nöd guet")[0] < 0
    assert analyze("gar nid schön")[0] < 0


def test_normalize_spelling_variants():
    assert normalize("schön") == normalize("schoen") != normalize("scho")
    assert normalize("truurig") == normalize("trurig")
