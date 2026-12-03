"""The rules that turn read text into facts. The text here is what the reader really returned from
live clients, misreads included, so these run the same on every system."""
from PIL import Image

from openeve.reader import parse, watch

IMG = Image.new("RGB", (1600, 900))
BOX = (100, 200, 1.0)            # where the "Route" heading was found, and the picture's scale


def lines(monkeypatch, *texts):
    step = 1 / (len(texts) + 1)
    monkeypatch.setattr(watch.vision, "read_lines", lambda img, *a, **k: [(t, (0.1, i * step, 0.5, step / 2)) for i, t in enumerate(texts)])


def test_destination_is_the_last_system_line(monkeypatch):
    lines(monkeypatch, "A Route 34 Jumps", "Tama 0.3 < Isoma < The Citadel", "Keba 0.5 < Maal < Aridia", "Directional Scanner : - x")
    assert watch.route_text(IMG, BOX)[0] == "Keba 0.5 < Maal < Aridia | 34 Jumps"


def test_misread_security_still_counts_as_a_system_line(monkeypatch):
    lines(monkeypatch, "A Route 34 Jumps", "Tama 9.3 ‹ Isoma < The Citadel", "Keba 0.5 < Maal < Aridia")
    assert watch.route_text(IMG, BOX)[0].startswith("Keba 0.5")


def test_stray_text_between_the_two_lines_is_stepped_over(monkeypatch):
    lines(monkeypatch, "A Route 33 Jumps", "Kedama 0.3 ‹ Okakuola < Black Rise", "PTH*", "Keba 0.5 ‹ Maal < Aridia", "Factional Warfare")
    assert watch.route_text(IMG, BOX)[0].startswith("Keba 0.5")


def test_one_system_line_is_the_next_system_not_the_destination(monkeypatch):
    lines(monkeypatch, "A Route 12 Jumps", "Tama 0.3 < Isoma < The Citadel", "Factional Warfare")
    assert watch.route_text(IMG, BOX)[0] == ""


def test_no_destination(monkeypatch):
    lines(monkeypatch, "Route", "No Destination")
    assert watch.route_text(IMG, BOX)[0] == "No Destination"


def test_heading_gone_means_look_again(monkeypatch):
    lines(monkeypatch, "Directional Scanner", "Scan Results")
    assert watch.route_text(IMG, BOX)[0] is None


def test_current_system_off_the_info_panel(monkeypatch):
    names = {"nourvukaiken": "Nourvukaiken", "tama": "Tama", "o-zxuv": "O-ZXUV", "sazilid": "Sazilid", "nalnifan": "Nalnifan"}
    lines(monkeypatch, "Nourvukaiken 0.8 < Okela", "< Lonetrek", "A Route 34 Jumps", "Tama 0.3 < Isoma < The Citadel")
    assert watch.here_text(IMG, BOX, names)[0] == "Nourvukaiken"
    lines(monkeypatch, "Nourvukalken 0.8 < Okela", "Route")    # one letter misread: still that system
    assert watch.here_text(IMG, BOX, names)[0] == "Nourvukaiken"
    lines(monkeypatch, "Amarr Empire", "Something 0.5 < Else", "Route 3 Jumps")   # not a system on the list
    assert watch.here_text(IMG, BOX, names)[0] is None


def test_the_next_system_of_the_route_is_not_where_the_pilot_is(monkeypatch):
    names = {"sazilid": "Sazilid", "nalnifan": "Nalnifan"}
    # the heading line did not read; under "Route" comes the next system: that is not an answer
    lines(monkeypatch, "Amarr Empire", "A Route 28 Jumps", "Sazilid 0.6 < Sazdih < Aridia", "Amarr 0.9 < Throne Worlds < Domain")
    assert watch.here_text(IMG, BOX, names)[0] is None
    # the Route heading itself could not be found: nothing says which lines are above it
    lines(monkeypatch, "Nalnifan 0.5 < Sazdih < Aridia", "Sazilid 0.6 < Sazdih < Aridia")
    assert watch.here_text(IMG, BOX, names)[0] is None
    lines(monkeypatch, "Nalnifan 0.5 < Sazdih < Aridia", "A Route 28 Jumps", "Sazilid 0.6 < Sazdih < Aridia")
    assert watch.here_text(IMG, BOX, names)[0] == "Nalnifan"


def test_timer_planet_and_time():
    text = "Selected Item Customs Office (Zaveral IV) [6th Armored Division] 0 m Reinforced until 2026.11.27 04:59:27"
    assert watch.planet_of(text, "Zaveral", 12) == "Zaveral IV"
    assert watch.UNTIL.search(text).groups() == ("2026", "11", "27", "04", "59", "27")
    assert watch.planet_of("Customs Office (Luminaire IV (Malloc)) [Corp]", "Luminaire", 8) == "Luminaire IV"
    assert watch.duration("1 day, 4 hours, 34 minutes and 29 seconds") == 86400 + 4 * 3600 + 34 * 60 + 29


def test_upwell_name():
    name, kind = watch.upwell_of("Selected Item Ami - Little Red Reactions 12 km Armor Reinforced until 2026.11.26 01:47:41", "Ami")
    assert (name, kind) == ("Ami - Little Red Reactions", "armor")


SYSTEMS = [{"id": 1, "name": "Zaveral", "planets": 12}, {"id": 2, "name": "Luminaire", "planets": 8}]
CORPS = ["6th Armored Division", "Nusquam Vacuus Opus", "Intaki Liberation Front"]


def test_office_rows():
    got = parse.parse(["Customs Office (Zaveral IV) [6th Armored Division]\tCustoms Office",
                       "Customs Office (Zaveral Il) [Nusquam Vacuus Opus]"], SYSTEMS, CORPS, expected=SYSTEMS[0])
    assert {(e["planet"], e["corp"]) for e in got} == {("Zaveral IV", "6th Armored Division"), ("Zaveral II", "Nusquam Vacuus Opus")}


def test_named_planet_row():
    got = parse.parse(["Customs Office (Luminaire IV (Malloc)) [Intaki Liberation Front]"], SYSTEMS, CORPS, expected=SYSTEMS[1])
    assert [(e["planet"], e["corp"]) for e in got] == [("Luminaire IV", "Intaki Liberation Front")]


UDVW = [{"id": 30002825, "name": "UDVW-O", "planets": 6}]


def test_skyhook_rows():
    """A planet in sovereign null has an Orbital Skyhook where its customs office would be. The rows
    are as a live client showed them: the system's O reads as a zero, and Windows reads y as u."""
    got = parse.parse(["81,427 k\tOrbital Skyhook (UDVW-0 VI) [Another Drone Regions Crab Corp]\tOrbital Skyhook",
                       "27.1 AU\tOrbital Skuhook (UDVW-0 I) [Roid-rage]\tOrbital Skuhook",
                       "27.3 AU\tUDVW-0 - Star\tSun M0 (Orange",
                       "28.0 AU\tOrbital Skyhook (UDVW-0 Il) [Another Drone Regions Crab Corp]\tOrbital Skyhook"],
                      UDVW, [], expected=UDVW[0])
    assert [(e["planet"], e["corp"], e["what"]) for e in got] == [
        ("UDVW-O I", "Roid-rage", "skyhook"), ("UDVW-O II", "Another Drone Regions Crab Corp", "skyhook"),
        ("UDVW-O VI", "Another Drone Regions Crab Corp", "skyhook")]


def test_skyhook_rows_as_windows_read_them():
    """Read off a live client on Windows: the U came back as IJ and a space crept into the name, and
    two rows lost their planet altogether (those are left unread, not guessed)."""
    got = parse.parse(["81,427 k Orbital Skyhook (IJDVW -O VI) [Another Drone Regions Crab Corp]\tOrbital Skyhook",
                       "26.4 AU Orbital Skyhook (IJDVW -O Ill) [Another Drone Regions Crab Corp]\tOrbital Skyhook",
                       "Directional Scanner\t27.1 AU Orbital Skyhook (IJDVW -O l) [Roid-rage]\tOrbital Skyhook",
                       "27.3 AU UDVW-O - Star\tSun MO (Orange",
                       "27.4 AU Orbital Skyhook (IJDVW\t[Another Drone Regions Crab Corp]\tOrbital Skyhook",
                       "28.Ø AU Orbital Skyhook (UDVW-O II) [Another Drone Regions Crab Corp]\tOrbital Skyhook"],
                      UDVW, [], expected=UDVW[0])
    assert [(e["planet"], e["corp"], e["what"]) for e in got] == [
        ("UDVW-O I", "Roid-rage", "skyhook"), ("UDVW-O II", "Another Drone Regions Crab Corp", "skyhook"),
        ("UDVW-O III", "Another Drone Regions Crab Corp", "skyhook"), ("UDVW-O VI", "Another Drone Regions Crab Corp", "skyhook")]
    # a row naming some other system is still not this one's
    assert parse.parse(["Orbital Skyhook (UJXC-B II) [Roid-rage]"], UDVW, [], expected=UDVW[0]) == []


def test_an_office_row_is_not_a_skyhook_and_the_log_panel_is_neither():
    got = parse.parse(["Customs Office (Zaveral IV) [Skyhook Salvage]"], SYSTEMS, CORPS, expected=SYSTEMS[0])
    assert [(e["planet"], e["what"]) for e in got] == [("Zaveral IV", "office")]
    # the program's own log panel sits beside the overview and says both words
    assert parse.parse(["00:35 read 6 of 6 skyhooks in UDVW-O", "00:35 read 0 of 6 customs offices and skyhooks in UDVW-O",
                        "OFFICES & SKYHOOKS"], UDVW, [], expected=UDVW[0]) == []
    assert parse.what_of("Orbital Skyhook") == "skyhook" and parse.what_of("Customs Office") == "office"
    assert parse.what_of("Fortizar") is None


def test_local_count_off_the_chat_tab(monkeypatch):
    def read(img, *a, pieces=False, **k):
        rows = [("Local [13]\tCorp\tsamuelfox", (0.03, 0.72, 0.2, 0.02), [[0.03, 0.72, 0.04, 0.02], [0.08, 0.72, 0.02, 0.02], [0.1, 0.72, 0.05, 0.02]]),
                ("Directional Scanner", (0.03, 0.4, 0.1, 0.02), [[0.03, 0.4, 0.1, 0.02]])]
        return rows if pieces else [(t, b) for t, b, _ in rows]
    monkeypatch.setattr(watch.vision, "read_lines", read)
    n, where = watch.local_count(IMG)
    assert n == 13 and round(where[0]) == 48
    monkeypatch.setattr(watch.vision, "read_lines", lambda img, *a, **k: [("Local Alliance Corp samuelfox [2]", (0, 0, 1, 1), [[0, 0, 1, 1]])])
    assert watch.local_count(IMG)[0] == 1                     # alone: the tab shows no number
    monkeypatch.setattr(watch.vision, "read_lines", lambda img, *a, **k: [("EVE System > Channel changed to Local", (0, 0, 1, 1), [[0, 0, 1, 1]])])
    assert watch.local_count(IMG) == (None, None)
    monkeypatch.setattr(watch.vision, "read_lines", lambda img, *a, **k: [("Locai chat", (0, 0, 1, 1), [[0, 0, 1, 1]])])
    assert watch.local_count(IMG) == (None, None)


def test_room_for_an_unread_row_between_two_rows():
    rows = lambda *ys: [(y, 0.02) for y in ys]
    assert watch.row_gaps(rows(0.10, 0.14, 0.18, 0.22)) == []
    assert watch.row_gaps(rows(0.10, 0.14, 0.22, 0.26)) == [1]          # one row's place is empty
    assert watch.row_gaps(rows(0.10, 0.18, 0.26)) == [0, 1]             # every other row unread: no two are neighbours
    assert watch.row_gaps(rows(0.10, 0.14)) == [] and watch.row_gaps(rows(0.10, 0.18)) == [0]
    assert watch.row_gaps(rows(0.10)) == [] and watch.row_gaps([]) == []


def test_probe_scanner_rows(monkeypatch):
    rows = ["Probe Scanner", "Scan Results 19 Filtered", "Distance ID \u25b2 Name Group Signal",
            "5.85 AU ABS-522 Cosmic Signature 0.0%", "x 2.90 AU AHD-576 Cosmic Signature 0.0%",
            "* 2,444 m YCT-800 Unstable Wormhole Wormhole 100.0%", "41.61 AU JGQ-O1O Cosmic Signature 0.0%",
            "154,683 km H1R-869 Cosmic Signature\tData Site 25.0%", "junk without a signature",
            "3.1 AU ORE-123 Colossal Asteroid Cluster Ore Site 100.0%", "9.2 AU GAS-456 Bandit Nebula\tGas Site 100.0%",
            "1.0 AU ICE-789 Clear Icicle Belt Ice Belt 100.0%", "4.0 AU LRX-585 Gas Site Gas Si 62.5%",
            "4.1 AU HLF-001 Bandit Nebula Gas Si 100.0%", "4.2 AU PRT-002 Vast Frontier Reservoir Gas Site 75.0%",
            "5.0 AU BAS-012 Sizeable Perimeter Reservoir Gas Site, 100,0%", "5.1 AU UIL-576 Unstable Wormhole Wormhole 100"]
    lines(monkeypatch, *rows)
    sigs, where = watch.scan_results(IMG, (100, 0, 1.0))
    got = {x["id"]: x for x in sigs}
    assert set(got) == {"ABS-522", "AHD-576", "YCT-800", "JGQ-010", "HIR-869", "ORE-123", "GAS-456", "ICE-789", "LRX-585", "HLF-001", "PRT-002", "BAS-012", "UIL-576"}   # O/0 and 1/I put right
    assert (got["LRX-585"]["group"], got["LRX-585"]["name"]) == ("Gas Site", "")           # partly scanned: the group, no name yet
    assert (got["HLF-001"]["group"], got["HLF-001"]["name"]) == ("Gas Site", "Bandit Nebula")   # the Group column cut short
    assert got["PRT-002"]["name"] == ""                                                      # not at 100% yet
    assert got["BAS-012"]["name"] == "Sizeable Perimeter Reservoir" and got["UIL-576"]["name"] == "Unstable Wormhole"   # as really read
    assert (got["ORE-123"]["group"], got["ORE-123"]["name"]) == ("Ore Site", "Colossal Asteroid Cluster")
    assert (got["GAS-456"]["group"], got["GAS-456"]["name"]) == ("Gas Site", "Bandit Nebula")
    assert (got["ICE-789"]["group"], got["ICE-789"]["name"]) == ("Ice Belt", "Clear Icicle Belt")
    assert got["YCT-800"]["group"] == "Wormhole" and got["YCT-800"]["metres"] == 2444
    assert got["YCT-800"]["name"] == "Unstable Wormhole" and got["ABS-522"]["name"] == "" and got["HIR-869"]["name"] == ""
    assert got["HIR-869"]["group"] == "Data Site" and got["HIR-869"]["metres"] == 154_683_000
    assert got["ABS-522"]["group"] == "" and round(got["ABS-522"]["metres"] / 1e9) == 875
    assert watch.LOOKED["by_id"] is True                                             # the sort arrow beside ID
    assert watch.LOOKED["gaps"] == [4]                                               # the unread line after H1R-869: a row may hide there
    lines(monkeypatch, "Directional Scanner", "5.85 AU ABS-522 Cosmic Signature 0.0%")
    assert watch.scan_results(IMG, (100, 0, 1.0)) == (None, None)                    # the window is gone


def test_wormhole_info_window(monkeypatch):
    lines(monkeypatch, "i Wormhole: Information", "Wormhole P060", "Description",
          "An unstable wormhole, deep in space. Wormholes of this kind", "usually collapse after a few days, and can lead to anywhere.",
          "Destination: Class 1-3 wormhole systems", "Maximum Ship Size: Medium",
          "Reliable Lifetime: Less than 1 day remaining", "Mass Stability: More than 50% remaining")
    info, where = watch.hole_info(IMG, (100, 0, 1.0))
    assert (info["code"], info["dest"], info["size"], info["life"], info["mass"]) == ("P060", "Class 1-3 wormhole systems", "medium", 24, "stable")
    lines(monkeypatch, "Wormhole: Information", "Wormhole K162", "Destination: High security space", "Maximum Ship Size: Very Large",
          "Reliable Lifetime: More than 1 day remaining", "Mass Stability: Less than 10% remaining")
    info, _ = watch.hole_info(IMG, (100, 0, 1.0))
    assert (info["code"], info["size"], info["life"], info["mass"]) == ("K162", "xlarge", None, "critical")
    lines(monkeypatch, "Wormhole: Information", "Mass Stability: Less than 50% remaining", "Reliable Lifetime: Less than 4 hours remaining")
    info, _ = watch.hole_info(IMG, (100, 0, 1.0))
    assert (info["mass"], info["life"]) == ("reduced", 4)
    lines(monkeypatch, "Selected Item", "Wormhole P060")
    assert watch.hole_info(IMG, (100, 0, 1.0)) == (None, None)


def test_a_jump_is_said_by_the_quick_looks_without_waiting_for_the_next_full_look(monkeypatch, tmp_path):
    """The heading is read again between full looks: two reads that agree are a full look and the
    quick look after it, well inside one beat."""
    import threading
    import time
    v = watch.vision
    monkeypatch.setattr(watch.hub, "systems", lambda: [{"name": "Keba", "planets": 9}, {"name": "Maal", "planets": 5}])
    monkeypatch.setattr(watch.config, "options", lambda: {"route": True, "pilots": False, "wormholes": False, "timers": False, "ships": False})
    monkeypatch.setattr(watch.paths, "BOXES_WATCH", str(tmp_path / "boxes.json"))
    monkeypatch.setattr(watch, "QUICK", 0.1)
    monkeypatch.setattr(v, "clipboard_count", lambda: 0, raising=False)
    monkeypatch.setattr(v, "front_character", lambda: "Test Pilot", raising=False)
    monkeypatch.setattr(v, "eve_windows", lambda: [{"id": 1, "title": "EVE - Test Pilot", "bounds": {"width": 800, "height": 600}}], raising=False)
    monkeypatch.setattr(v, "grab_window", lambda win: (Image.new("RGB", (800, 600)), "test"), raising=False)
    monkeypatch.setattr(watch, "locate_route", lambda img, scale: (100, 300, 1.0))
    monkeypatch.setattr(watch, "route_text", lambda img, box: ("No Destination", []))
    monkeypatch.setattr(watch, "here_text", lambda img, box, names: ("Maal", (10, 10, 200, 20)))
    said, stop, began = [], threading.Event(), time.time()
    t = threading.Thread(target=watch.main, args=(lambda: {"Test Pilot": "Keba"}, lambda e: said.append((time.time() - began, e)), stop), daemon=True)
    t.start()
    time.sleep(1.2)
    stop.set()
    t.join(3)
    here = [(at, e) for at, e in said if e.get("kind") == "here"]
    assert here and here[0][1] == {"kind": "here", "character": "Test Pilot", "system": "Maal"}
    assert here[0][0] < 1.0, "said long before the second full look, three seconds in"
    assert len(here) == 1, "and not said again while the recorder catches up"


def test_small_rows_are_read_again_enlarged_and_kept_only_when_two_cuts_agree(monkeypatch):
    from openeve.reader import once
    img = Image.new("RGB", (2000, 1000))
    full = [("Local\t27.4 AU Orbital Skyhook (IJDVW\t[Another Drone Regions Crab Corp]", (0.05, 0.40, 0.9, 0.02),
             [[0.05, 0.40, 0.05, 0.02], [0.5, 0.40, 0.2, 0.02], [0.72, 0.40, 0.23, 0.02]]),
            ("28.0 AU Orbital Skyhook (UDVW-O II) [Another Drone Regions Crab Corp]", (0.5, 0.45, 0.45, 0.02), [[0.5, 0.45, 0.45, 0.02]]),
            ("27.3 AU UDVW-O - Star", (0.5, 0.5, 0.2, 0.02), [[0.5, 0.5, 0.2, 0.02]])]
    planets = lambda texts: sorted(e["planet"] for e in parse.parse(texts, UDVW, [], expected=UDVW[0]))
    sizes = []

    def reader(answers):
        def read(pic, min_height=900, pieces=False):
            sizes.append(pic.size)
            return [(answers.pop(0), (0.0, 0.25, 1.0, 0.5), [[0.0, 0.25, 1.0, 0.5]])]
        return read

    iv, ii = "Orbital Skyhook (UDVW-O %s) [Another Drone Regions Crab Corp]" % "IV", "Orbital Skyhook (UDVW-O II) [Another Drone Regions Crab Corp]"
    monkeypatch.setattr(once.vision, "read_lines", reader([iv, iv, ii, ii]))
    got = once._closer(img, full, 54, planets)
    assert planets([t for t, _, _ in got]) == ["UDVW-O II", "UDVW-O IV"]
    assert sizes[0][1] == 3 * (20 + 2 * 9) and sizes[1][1] == 3 * (20 + 2 * 17)      # the row and some around it, three times the size
    x, y, w, h = got[0][1]                                                           # in the whole picture's terms,
    assert 0.49 < x < 0.5 and 0.95 < x + w < 0.96 and 0.4 < y < 0.41                 # from "Orbital Skyhook", not from "Local"
    # the two cuts disagree: not kept
    monkeypatch.setattr(once.vision, "read_lines", reader([iv, iv.replace("IV", "Ill"), ii, ii]))
    assert planets([t for t, _, _ in once._closer(img, full, 54, planets)]) == ["UDVW-O II"]
    # two rows read as the same planet: neither kept
    monkeypatch.setattr(once.vision, "read_lines", reader([ii, ii, ii, ii]))
    assert once._closer(img, full, 54, planets) == []
    # rows tall enough, or a reader that needs no help: nothing is read again
    monkeypatch.setattr(once.vision, "read_lines", reader([]))
    assert once._closer(img, full, 30, planets) == [] and once._closer(img, full, 0, planets) == []
