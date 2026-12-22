import numpy as np

from app import lyrics


def word(text, a, b):
    return {"word": " " + text, "start": a, "end": b}


LEVEL = np.concatenate((np.full(300, 0.1), np.zeros(300)))  # 30 s singing, then 30 s silence


def test_lines_split_on_pauses_and_length():
    seg = {"text": "hola mundo otra vez", "words": [word("hola", 1, 1.5), word("mundo", 1.6, 2), word("otra", 4, 4.5), word("vez", 4.6, 5)]}
    assert [t for *_, t in lyrics.to_lines([seg], LEVEL)] == ["hola mundo", "otra vez"]
    long = {"text": "x", "words": [word("palabra", i / 2, i / 2 + 0.4) for i in range(20)]}
    assert all(len(t) < 70 for *_, t in lyrics.to_lines([long], LEVEL))


def test_invented_text_is_dropped():
    silent = {"text": "fantasma", "words": [word("fantasma", 45, 46)]}
    credit = {"text": "Subtítulos realizados por la comunidad de Amara.org", "words": [word("Subtítulos", 3, 4)]}
    assert lyrics.to_lines([silent, credit], LEVEL) == []


def test_lrc_format():
    assert lyrics.to_lrc([(5.126, 7, "uno"), (8, 9, "dos"), (75.999, 80, "tres")]) == \
        "[00:05.13] uno\n[00:08.00] dos\n\n[01:16.00] tres"


def test_busiest_window_skips_intro():
    x = np.zeros(lyrics.RATE * 90, np.float32)
    x[lyrics.RATE * 50:] = 0.1
    assert np.abs(lyrics.busiest_window(x)).mean() > 0.09


def test_search_results():
    records = [
        {"trackName": "A", "artistName": "X", "duration": 300, "plainLyrics": "la", "syncedLyrics": None},
        {"trackName": "B", "artistName": "Y", "duration": 201, "plainLyrics": "la", "syncedLyrics": "[00:01.00] la"},
        {"trackName": "C", "duration": 200, "plainLyrics": None, "syncedLyrics": None, "instrumental": True},
    ]
    found = lyrics.parse_results(records, 200)
    assert [(r["title"], r["timed"], r["text"]) for r in found] == [("B", True, "[00:01.00] la"), ("A", False, "la")]


def test_sung_stretches():
    level = np.zeros(600)
    level[100:150] = level[160:200] = level[400:450] = 0.1  # a 1 s pause, then a 20 s pause
    assert lyrics.sung_stretches(level) == [9.6, 20.4, 39.6, 45.4]
    assert lyrics.sung_stretches(np.zeros(50)) == []


def test_music_symbols_are_removed():
    segments = [{"text": "x", "words": [word("🎵", 1, 1.1), word("hola", 1.1, 2), word("🎵", 2, 2.1)]},
                {"text": "x", "words": [word("🎵 Music 🎵", 5, 6)]}]
    assert [t for *_, t in lyrics.to_lines(segments, LEVEL)] == ["hola"]
