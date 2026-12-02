"""Ships in the Overview and the Directional Scanner: only the Type column is read, hull names only."""
import time

from PIL import Image

from openeve import recorder
from openeve.reader import ships


def test_a_type_cell_names_a_hull():
    assert ships.match("Revelation") == "Revelation"
    assert ships.match("Moros Navy Issue 13 km") == "Moros Navy Issue"       # the distance ran into it
    assert ships.match("Raven Navy Is") == "Raven Navy Issue"                # cut short: one longer name starts so
    assert ships.match("Revelat") == "Revelation"
    assert ships.match("nyx") == "Nyx"
    assert ships.match("Reve1ation") == "Revelation"                         # one letter read wrongly


def test_what_is_not_a_ship():
    assert ships.match("Nyx Wreck") is None
    assert ships.match("Stargate (Gallente E 13 km") is None
    assert ships.match("Customs Office") is None
    assert ships.match("Some Pilot's Nyx") is None        # a given name: the cell must start with the hull
    assert ships.match("") is None and ships.match("Hi") is None


def test_capitals():
    assert ships.is_capital("Nyx") and ships.is_capital("Revelation") and ships.is_capital("Rorqual") and ships.is_capital("Apostle")
    assert not ships.is_capital("Loki") and not ships.is_capital("Charon") and not ships.is_capital("no such hull")


def window(monkeypatch, rows):
    """rows: [[(text, x, width), ...], ...] as pieces of each row of the cropped window, top to bottom."""
    step = 1 / (len(rows) + 2)
    read = [("\t".join(t for t, _x, _w in row), (row[0][1], i * step, 0.9, step / 2), [[x, i * step, w, step / 2] for _t, x, w in row])
            for i, row in enumerate(rows)]
    monkeypatch.setattr(ships.vision, "read_lines", lambda img, *a, **k: read)
    monkeypatch.setattr(ships, "_STRIP", {})          # each test starts with nothing remembered about a window
    return Image.new("RGB", (640, 900))


def test_the_overview_gives_hulls_from_the_type_column_only(monkeypatch):
    img = window(monkeypatch, [
        [("Overview (default)", 0.02, 0.3)],
        [("[MAIN]", 0.02, 0.08), ("[FLEET]", 0.14, 0.08)],
        [("Distance", 0.06, 0.1), ("Name", 0.22, 0.06), ("Type", 0.60, 0.06)],
        [("12 km", 0.08, 0.08), ("Revelation Fan", 0.22, 0.2), ("Revelation", 0.60, 0.14)],      # a pilot named after a hull
        [("14 km", 0.08, 0.08), ("Nyx Lover", 0.22, 0.15), ("Loki", 0.60, 0.06)],
        [("15 km", 0.08, 0.08), ("Somebody", 0.22, 0.15), ("Loki", 0.601, 0.06)],
        [("30 km", 0.08, 0.08), ("Nyx Wreck", 0.22, 0.15), ("Gallente Supercarrier Wreck", 0.60, 0.3)],
        [("29 AU", 0.08, 0.08), ("Pakhshi - Star", 0.22, 0.2), ("Sun G5 (Yellow)", 0.60, 0.2)],
    ])
    seen, rect, note = ships.read(img, (10, 10, 1), "overview")
    assert dict(seen) == {"Revelation": 1, "Loki": 2} and note == "" and rect


def test_a_name_that_ran_into_the_type_is_still_read(monkeypatch):
    img = window(monkeypatch, [
        [("Directional Scanner", 0.02, 0.3)],
        [("Name", 0.05, 0.06), ("Type", 0.40, 0.06), ("Distance", 0.80, 0.1)],
        [("Fat Bee Thanatos 2,100 km", 0.05, 0.75)],          # one piece: the column starts 8 letters in
        [("x", 0.05, 0.02), ("Ishtar", 0.40, 0.08), ("14 km", 0.82, 0.08)],
    ])
    seen, _rect, _note = ships.read(img, (10, 10, 1), "dscan")
    assert dict(seen) == {"Thanatos": 1, "Ishtar": 1}


def test_no_type_column_reads_nothing_and_says_so(monkeypatch):
    img = window(monkeypatch, [
        [("Overview (gtfo)", 0.02, 0.3)],
        [("Distance", 0.06, 0.1), ("Name", 0.22, 0.06)],
        [("12 km", 0.08, 0.08), ("Nyx", 0.22, 0.05)],
    ])
    seen, _rect, note = ships.read(img, (10, 10, 1), "overview")
    assert not seen and note == "no Type column"


def test_a_window_that_moved_is_looked_for_again(monkeypatch):
    img = window(monkeypatch, [[("Inventory", 0.02, 0.3)], [("Name", 0.05, 0.06), ("Type", 0.4, 0.06)]])
    assert ships.read(img, (10, 10, 1), "overview")[0] is None


def test_the_recorder_keeps_the_picture_and_a_list_of_sightings(tmp_path, monkeypatch):
    monkeypatch.setattr(recorder.paths, "SHIPS_SEEN", str(tmp_path / "ships-seen.json"))
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.where["Test Pilot"] = "Amamake"
    rec.take_ships("Test Pilot", "Amamake", "overview", {"Loki": 2, "not a hull": 3})
    assert rec.ships_now("Test Pilot", "Amamake")["overview"] == {"Loki": 2}
    assert "Test Pilot" not in rec.capital_new
    rec.take_ships("Test Pilot", "Amamake", "overview", {"Loki": 3, "Nyx": 1})
    assert rec.capital_new["Test Pilot"] > time.time() - 5                   # a capital came on grid: called out
    called = rec.capital_new["Test Pilot"]
    rec.take_ships("Test Pilot", "Amamake", "overview", {"Nyx": 1})
    assert rec.capital_new["Test Pilot"] == called                           # the same one still there: not again
    rows = [(r["hull"], r["most"], r["source"]) for r in rec.ships_seen if r["system"] == "Amamake"]
    assert rows == [("Loki", 3, "overview"), ("Nyx", 1, "overview")]         # one sighting each, with the most seen at once
    rec.take_ships("Test Pilot", "Tama", "overview", {"Nyx": 1})             # not where the pilot is: ignored
    assert rec.ships_now("Test Pilot", "Tama")["overview"] == {}
    rec.where["Test Pilot"] = "Tama"
    assert rec.ships_now("Test Pilot", "Tama") == {"overview": {}, "dscan": {}, "notes": {}}    # the old system's list is not this one's


def test_the_type_column_is_found_by_what_is_in_it_when_its_header_did_not_read(monkeypatch):
    img = window(monkeypatch, [                      # as on Windows: the faint header row came back without "Type"
        [("Overview (# --- normal pvp)", 0.02, 0.3)],
        [("[MAIN]", 0.02, 0.08), ("[FLEET]", 0.14, 0.08)],
        [("Distance", 0.06, 0.1), ("Name", 0.22, 0.06)],
        [("12 km", 0.08, 0.08), ("Kor-Azor Prime", 0.22, 0.18), ("Stargate (Amarr Region)", 0.42, 0.25)],
        [("220,780 k", 0.06, 0.1), ("Some Pilot", 0.22, 0.18), ("Capsule", 0.42, 0.08), ("[WOMP]", 0.9, 0.06)],
        [("16.1 AU", 0.08, 0.08), ("Irnin", 0.22, 0.06), ("Stargate (Amarr System)", 0.42, 0.25)],
        [("21.5 AU", 0.08, 0.08), ("Empress Catiz I", 0.22, 0.18), ("Celestial Beacon", 0.42, 0.18)],
        [("21.9 AU", 0.08, 0.08), ("Amarr - Star", 0.22, 0.15), ("Sun K5 (Orange Bright)", 0.42, 0.25)],
    ])
    seen, _rect, note = ships.read(img, (10, 10, 1), "overview")
    assert dict(seen) == {"Capsule": 1} and note == ""


def test_a_header_read_as_tupe_is_still_the_type_column(monkeypatch):
    img = window(monkeypatch, [
        [("Overview", 0.02, 0.3)],
        [("Distance", 0.06, 0.1), ("Name", 0.22, 0.06), ("Tupe", 0.42, 0.06)],
        [("12 km", 0.08, 0.08), ("Nyx Lover", 0.22, 0.18), ("Loki", 0.42, 0.05)],
    ])
    assert dict(ships.read(img, (10, 10, 1), "overview")[0]) == {"Loki": 1}


def test_after_the_first_look_only_the_type_column_is_read(monkeypatch):
    """The distances beside it tick over every second; the hulls do not. The strip is a small
    picture that stays the same, so most looks cost nothing."""
    whole = [
        [("Overview (default)", 0.02, 0.3)],
        [("Distance", 0.06, 0.1), ("Name", 0.22, 0.06), ("Type", 0.60, 0.06), ("Tag", 0.85, 0.04)],
        [("12 km", 0.08, 0.08), ("Somebody", 0.22, 0.2), ("Revelation", 0.60, 0.14)],
        [("14 km", 0.08, 0.08), ("Nyx Lover", 0.22, 0.15), ("Loki", 0.60, 0.06)],
    ]
    sizes = []

    def read_lines(img, *a, **k):
        sizes.append(img.size)
        if img.width > 400:                          # the whole window
            step = 1 / (len(whole) + 2)
            return [("\t".join(t for t, _x, _w in row), (row[0][1], i * step, 0.9, step / 2), [[x, i * step, w, step / 2] for _t, x, w in row])
                    for i, row in enumerate(whole)]
        return [("Revelation", (0.03, 0.1, 0.5, 0.05), [[0.03, 0.1, 0.5, 0.05]]),       # the strip: what stands in the column
                ("Loki", (0.03, 0.2, 0.2, 0.05), [[0.03, 0.2, 0.2, 0.05]]),
                ("Loki", (0.03, 0.3, 0.2, 0.05), [[0.03, 0.3, 0.2, 0.05]])]              # one more came on grid

    monkeypatch.setattr(ships.vision, "read_lines", read_lines)
    monkeypatch.setattr(ships, "_STRIP", {})
    img = Image.new("RGB", (700, 900))
    first = ships.read(img, (10, 10, 1), "overview")
    assert dict(first[0]) == {"Revelation": 1, "Loki": 1} and sizes[-1][0] > 400
    second = ships.read(img, (10, 10, 1), "overview")
    assert dict(second[0]) == {"Revelation": 1, "Loki": 2} and second[2] == ""
    assert sizes[-1][0] < 200 and sizes[-1][1] < sizes[0][1]                             # a narrow strip below the header
    monkeypatch.setattr(ships, "WHOLE_EVERY", 0)                                         # time for the whole window again
    ships.read(img, (10, 10, 1), "overview")
    assert sizes[-1][0] > 400
