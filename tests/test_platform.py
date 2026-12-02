"""The per-system layer. On Windows and macOS these call the real system (on the build machines,
where no EVE client runs); elsewhere only the shared parts run."""
import sys

import pytest
from PIL import Image, ImageDraw, ImageFont

from openeve import platform as plat
from openeve.platform import common

REAL = sys.platform in ("win32", "darwin")


def test_rows_join_pieces_and_mark_columns():
    # two words close together on one row, a far one on the same row, one on the next row
    obs = [("Customs", (0.10, 0.10, 0.06, 0.02)), ("Office", (0.17, 0.10, 0.05, 0.02)),
           ("12.2 AU", (0.60, 0.10, 0.05, 0.02)), ("Scan", (0.10, 0.20, 0.04, 0.02))]
    got = common.rows(obs, 1600, 900)
    assert [t for t, _ in got] == ["Customs Office\t12.2 AU", "Scan"]
    assert len(common.rows(obs, 1600, 900, pieces=True)[0][2]) == 2


def test_pick_needs_the_named_window_when_there_are_several():
    wins = [{"title": "EVE - A", "onscreen": True, "bounds": {"width": 10, "height": 10}},
            {"title": "EVE - B", "onscreen": True, "bounds": {"width": 20, "height": 10}}]
    assert common.pick(common.sort_windows(list(wins), "B"), "B")[0]["title"] == "EVE - B"
    assert common.pick(common.sort_windows(list(wins), "C"), "C") == (None, "window_not_found")
    assert common.pick([], "A") == (None, "no_window")


@pytest.mark.skipif(not REAL, reason="needs Windows or macOS")
def test_system_calls_answer():
    if plat.eve_clients() or plat.eve_windows():        # a player's own machine with the game open
        pytest.skip("an EVE client is running here")
    assert plat.eve_windows() == []                 # no client on a build machine; the call itself must work
    assert plat.pick_window("Nobody") == (None, "no_window")
    assert plat.front_character() == ""
    assert plat.eve_clients() == 0
    assert isinstance(plat.front_is_eve(), bool)
    assert isinstance(plat.clipboard_count(), int)
    assert isinstance(plat.clipboard_text(), str)
    assert plat.eve_logs_dir().replace("\\", "/").endswith("EVE/logs")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_big_pictures_are_cut_into_tiles_that_cover_them():
    from openeve.platform import win
    tiles = win._tiles(3840, 2160)
    assert all(x1 - x0 <= 2600 and y1 - y0 <= 2600 for (x0, y0, x1, y1), _ in tiles)
    owned = sum((ox1 - ox0) * (oy1 - oy0) for _, (ox0, oy0, ox1, oy1) in tiles)
    assert owned == 3840 * 2160                     # every pixel belongs to exactly one tile


def _font(size):
    for name in ("arial.ttf", "Arial.ttf", "/System/Library/Fonts/Helvetica.ttc", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


@pytest.mark.skipif(not REAL, reason="needs Windows or macOS")
def test_reads_an_overview_row_off_a_picture():
    """White text on black, drawn here: not EVE's font, but it proves the whole path from a picture
    to rows of text works on this system."""
    img = Image.new("RGB", (1400, 300), (10, 12, 16))
    d = ImageDraw.Draw(img)
    d.text((40, 60), "Customs Office (Zaveral IV) [Armored Division]", fill=(235, 235, 235), font=_font(26))
    d.text((1000, 60), "Customs Office", fill=(235, 235, 235), font=_font(26))
    d.text((40, 160), "Reinforced until 2026.11.27 04:59:27", fill=(235, 235, 235), font=_font(26))
    try:
        got = plat.read_lines(img)
    except RuntimeError as e:                       # a Windows machine with no reading language installed
        pytest.skip(str(e))
    text = " | ".join(t for t, _ in got)
    assert "Zaveral" in text and "Armored Division" in text, text
    assert "\t" in got[0][0], got                   # the far "Customs Office" is its own column
    assert "2026.11.27" in text, text               # (the clock time after it: see test_timer_with_its_clock_time)
    assert all(0 <= b[0] <= 1 and 0 <= b[1] <= 1 for _, b in got)


@pytest.mark.skipif(not REAL, reason="needs Windows or macOS")
def test_two_threads_can_read_at_once():
    """The office read and the screen watch read on their own threads. On Windows the reader refuses
    a second picture while it has one ("Another RecognizeAsync operation is already running")."""
    import threading
    img = Image.new("RGB", (1400, 300), (10, 12, 16))
    ImageDraw.Draw(img).text((40, 60), "Customs Office (Zaveral IV)", fill=(235, 235, 235), font=_font(26))
    try:
        plat.read_lines(img)
    except RuntimeError as e:                       # a Windows machine with no reading language installed
        pytest.skip(str(e))
    failed, texts = [], []

    def read():
        try:
            for _ in range(5):
                texts.append(" ".join(t for t, _ in getattr(plat.read_lines, "direct", plat.read_lines)(img)))
        except Exception as e:
            failed.append(f"{type(e).__name__}: {e}")

    threads = [threading.Thread(target=read) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(120)
    assert not failed, failed
    assert len(texts) == 20 and all("Zaveral" in t for t in texts), texts


def timer_read(px):
    """Draw a Selected Item window with a reinforced office at this text size and read its timer the
    way the watcher does. Returns the six numbers read, or None."""
    import re

    from openeve.reader import watch
    img = Image.new("RGB", (1600, 900), (10, 12, 16))
    d = ImageDraw.Draw(img)
    for i, t in enumerate(("Selected Item", "Customs Office (Zaveral IV) [6th Armored Division]", "0 m",
                           "Reinforced until 2026.11.27 04:59:27")):
        d.text((1100, 60 + i * (px + 9)), t, fill=(225, 225, 225), font=_font(px))
    lines, area = watch.selected_item(img, (1100, 60, 1.0))
    tail = re.split(r"re[il1]nforced", " ".join(lines), 1, flags=re.I)[-1]
    m = watch.UNTIL.search(tail)
    return m.groups() if m else watch.clock_after_date(tail)


@pytest.mark.skipif(not REAL, reason="needs Windows or macOS")
@pytest.mark.parametrize("px", [12, 14, 16])
def test_timer_with_its_clock_time(px):
    try:
        got = timer_read(px)
    except RuntimeError as e:
        pytest.skip(str(e))
    assert got == ("2026", "11", "27", "04", "59", "27")


def test_a_picture_that_still_says_the_same_is_not_read_again():
    """Reading is the costly part, and most windows look the same from one look to the next."""
    from openeve.platform import common
    calls = []

    def reader(img, min_height=900, pieces=False):
        calls.append(img.size)
        return [("Overview", (0.1, 0.1, 0.3, 0.05), [[0.1, 0.1, 0.3, 0.05]])]

    read = common.remembered(reader)
    img = Image.new("RGB", (400, 200), (10, 12, 16))
    ImageDraw.Draw(img).text((20, 20), "Revelation  12 km", fill=(235, 235, 235))
    assert read(img, 0) == [("Overview", (0.1, 0.1, 0.3, 0.05))] and len(calls) == 1
    assert read(img.copy(), 0, pieces=True)[0][2] == [[0.1, 0.1, 0.3, 0.05]] and len(calls) == 1     # the same words: remembered
    drift = img.copy()
    ImageDraw.Draw(drift).rectangle((200, 100, 390, 190), fill=(60, 40, 30))     # space showing through, dimly: still the same words
    read(drift, 0)
    assert len(calls) == 1
    other = img.copy()
    ImageDraw.Draw(other).text((20, 60), "Nyx  40 km", fill=(235, 235, 235))     # a new row: read again
    read(other, 0)
    assert len(calls) == 2
    red = img.copy()
    ImageDraw.Draw(red).text((20, 90), "0.1", fill=(200, 30, 0))                  # dark red text counts as text too
    read(red, 0)
    assert len(calls) == 3
    read(img, 900)                                                               # asked for differently: its own reading
    assert len(calls) == 4
