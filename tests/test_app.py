"""The app window code, as far as it can be tried with no desktop: it loads, and builds the page
address the server expects."""
import pytest

try:
    from openeve import app, config
except ImportError as e:            # a machine without Qt's web engine or the libraries it needs
    pytest.skip(f"Qt web engine not usable here: {e}", allow_module_level=True)


def test_page_address():
    assert app.hud_url() is None                        # no server set yet: nothing to show
    config.save(hub="https://hud.example.com/", token="a b/c")
    assert bytes(app.hud_url().toEncoded()).decode() == "https://hud.example.com/hud#k=a%20b%2Fc"
    one = bytes(app.hud_url("thera", "Test Pilot").toEncoded()).decode()
    assert one == "https://hud.example.com/hud?part=thera&c=Test%20Pilot#k=a%20b%2Fc"
    config.save(hub="", token="", public_url="https://open.example.org")
    assert app.part_url("pilots", "Test Pilot", "Keba") is None          # pilot names need a private server
    assert bytes(app.part_url("thera", "Test Pilot", "Keba", "Jita").toEncoded()).decode() == "https://open.example.org/?part=thera&system=Keba&dest=Jita"
    assert app.part_url("log", "Test Pilot", "Keba").toString() == "https://open.example.org/?part=log&system=Keba"   # the log needs no server of your own
    config.save(hub="https://hud.example.com", token="t")
    assert "hud.example.com/hud?part=offices" in app.part_url("offices", "Test Pilot", "Keba").toString()   # a private server keeps its own pages
    assert app.part_url("system", "Test Pilot", "Keba").toString() == "https://open.example.org/?part=system&system=Keba"   # but the system panel is the same for everyone
    config.save(hub="https://hud.example.com", token="t", public_url="")
    assert "hud.example.com/hud?part=system" in app.part_url("system", "Test Pilot", "Keba").toString()    # no public record set: the private page
    assert "hud.example.com/hud?part=log" in app.part_url("log", "Test Pilot", "Keba").toString()          # ... and the private server's log
    config.save(hub="https://hud.example.com", token="t", public_url="https://open.example.org")
    assert app.part_url("map", "Test Pilot", "Keba").toString().startswith("https://open.example.org/")
    # the zKillboard add-on brings its own pilots page: a frame of the public record that this program fills in
    from openeve import addons
    config.save(hub="", token="", public_url="https://open.example.org")
    addons.install("zkill")
    assert app.part_url("pilots", "Test Pilot", "Keba").toString() == "https://open.example.org/?part=pilots&system=Keba"
    config.save(hub="https://hud.example.com", token="t", public_url="https://open.example.org")
    assert "hud.example.com/hud?part=pilots" in app.part_url("pilots", "Test Pilot", "Keba").toString()    # a private server's own comes first
    addons.remove("zkill")
    config.save(hub="", token="", public_url="https://open.example.org")
    assert app.part_url("pilots", "Test Pilot", "Keba") is None
    config.save(hub="", token="", public_url="")


def test_parts_and_options_match_the_server():
    assert [p[0] if isinstance(p, tuple) else p.key for p in app.PARTS] == ["system", "offices", "pilots", "log", "thera", "wormhole", "map", "chain", "ships"]


def test_ships_are_summed_up_for_the_system_panel_with_capitals_first():
    said = app.ship_summary({"overview": {"Revelation": 2, "Nyx": 1, "Ishtar": 5, "Loki": 3, "Sabre": 1, "Capsule": 2},
                             "dscan": {"Nyx": 1, "Thanatos": 1, "Ishtar": 7}, "notes": {}})
    assert said == [{"text": "CAPITAL ON GRID: 2 Revelation, Nyx", "tone": "danger"},
                    {"text": "On grid: 11 ships (5 Ishtar, 3 Loki, 2 Capsule, +1)", "tone": "plain"},
                    {"text": "Capital on scan: Thanatos", "tone": "warn"},             # the Nyx on scan is the one on grid
                    {"text": "On scan: 8 ships (7 Ishtar, Nyx)", "tone": "plain"}]
    assert app.ship_summary({"overview": {}, "dscan": {}, "notes": {}}) == []
    assert app.ship_summary({"overview": {}, "dscan": {}, "notes": {"overview": "no Type column"}})[0]["tone"] == "plain"


def test_previews_show_the_other_clients_and_bring_one_to_the_front(monkeypatch, tmp_path):
    from PySide6.QtCore import QObject
    from PySide6.QtWidgets import QApplication
    qapp = QApplication.instance() or QApplication([])
    focused = []

    class Plat:
        eve_windows = staticmethod(lambda: [])
        front_character = staticmethod(lambda: "")
        small_picture = staticmethod(lambda win, width=240: None)
        live_thumbnail = staticmethod(lambda dest, win: None)
        focus_window = staticmethod(lambda win: focused.append(win["id"]) or True)

    class FakeHud(QObject):
        attached, quitting, last_target = "A", False, None
        store = app.Store(str(tmp_path / "layout.json"))
        shows = staticmethod(lambda key: True)

    monkeypatch.setattr(app, "plat", Plat)
    hud = FakeHud()
    p = app.Previews(hud)
    win = lambda i: {"id": i, "title": "EVE - x", "onscreen": True, "bounds": {"left": 0, "top": 0, "width": 1600, "height": 900}}
    three = {"A": win(1), "B": win(2), "C": win(3)}
    three["C"]["bounds"] = {"left": 0, "top": 0, "width": 2560, "height": 1050}     # one client of another shape
    p.on_state("A", three)
    assert sorted(p.thumbs) == ["A", "B", "C"] and p.thumbs["A"].active     # every client has one; the front one is marked
    assert len({(t.width(), t.height()) for t in p.thumbs.values()}) == 1   # all one size, whatever the client's shape
    wide = p.thumbs["C"]
    assert wide.fitted().width() == wide.picture_rect().width() and wide.fitted().height() < wide.picture_rect().height()
    p.set_opt("front", False)
    assert sorted(p.thumbs) == ["B", "C"]                   # switched off: every client but the one in front
    t = p.thumbs["B"]
    assert t.width() == app.THUMB_W and t.height() == round(app.THUMB_W * 9 / 16) + app.THUMB_NAME + 2
    p.switch("B")
    assert focused == [2]                                   # a click brings that client forward, nothing more
    p.on_state("B", three)
    assert sorted(p.thumbs) == ["A", "C"]
    t = p.thumbs["C"]
    t.home = app.QRect(140, 205, t.home.width(), t.home.height())      # as a drag leaves it, clear of the others
    p.dropped(t)
    assert hud.store.get("thumb.C") == [140, 205] and t.pos() == app.QPoint(140, 205)             # where it was dragged to is remembered
    # dropped close to another preview's edge, it is pulled onto it
    a, c = p.thumbs["A"], p.thumbs["C"]
    c.set_home(app.QRect(300, 300, c.home.width(), c.home.height()))
    a.home = app.QRect(300 + c.home.width() + 6, 304, a.home.width(), a.home.height())
    p.dropped(a)
    assert (a.home.x(), a.home.y()) == (300 + c.home.width(), 300)
    # under the pointer it grows about its middle, moved only as far as keeps it on its screen
    scr = qapp.primaryScreen().geometry()
    c.set_home(app.QRect(scr.center().x() - 50, scr.center().y() - 50, c.home.width(), c.home.height()))
    before = app.QRect(c.home)
    c.set_zoom(True)
    assert c.width() == round(before.width() * app.THUMB_ZOOM) and c.home == before
    if scr.width() > c.width() + 200 and scr.height() > c.height() + 200:
        assert abs(c.geometry().center().x() - before.center().x()) <= 1          # room all round: about its middle
    c.set_zoom(False)
    assert c.geometry() == before
    c.set_home(app.QRect(scr.right() - c.home.width() - 4, scr.top() + 20, c.home.width(), c.home.height()))
    c.set_zoom(True)
    assert c.geometry().right() <= scr.right() and c.geometry().left() >= scr.left()   # against the edge: stays on the screen
    c.set_zoom(False)
    c.set_home(app.QRect(300, 300, c.home.width(), c.home.height()))
    # only one grows at a time, though the grown one lies over its neighbour
    away = app.QPoint(-5000, -5000)
    p.hover(a.home.center())
    assert a.zoomed and not c.zoomed
    over = a.geometry().intersected(c.home)
    if not over.isEmpty():
        p.hover(over.center())
        assert a.zoomed and not c.zoomed                    # still on the grown one: the neighbour under it stays small
    p.hover(away)
    assert not a.zoomed and not c.zoomed
    p.hover(c.home.center())
    assert c.zoomed and not a.zoomed
    p.hover(away)
    # options: the client in front too, with its border; a hidden pilot; a size
    p.set_opt("front", True)
    assert sorted(p.thumbs) == ["A", "B", "C"] and p.thumbs["B"].active and not p.thumbs["A"].active
    p.hide_pilot("C")
    assert sorted(p.thumbs) == ["A", "B"] and p.feed.skip == {"C"}
    p.show_all()
    assert sorted(p.thumbs) == ["A", "B", "C"]
    p.set_width(160)
    assert {t.home.width() for t in p.thumbs.values()} == {160}
    p.set_opt("front", False)
    assert sorted(p.thumbs) == ["A", "C"]
    # the right-click menu opens and closes; "only while EVE is in front" takes everything out of sight
    p.open_menu(p.thumbs["A"])
    assert p.menu is not None and p.menu in p.widgets()
    p.set_opt("only_eve", True)
    p.on_state("B", three, False)
    assert p.widgets() == [] and len(p.all_windows()) >= 2
    p.on_state("B", three, True)
    assert len(p.widgets()) >= 2
    p.close_menu()
    p.arrange()
    area, placed = qapp.primaryScreen().availableGeometry(), sorted(p.thumbs.values(), key=lambda t: t.home.y())
    assert all(area.contains(t.home) for t in placed)       # arranged against the monitor: down its right edge
    if area.height() > 2 * placed[0].home.height() + 40:
        assert {t.home.right() for t in placed} == {area.right() - 12} and placed[0].home.bottom() < placed[1].home.top()
    assert hud.store.get("thumb.C") == [p.thumbs["C"].home.x(), p.thumbs["C"].home.y()]      # and that is where they stay
    p.on_state("A", {"A": win(1)})
    assert p.thumbs == {}                                   # one client alone: nothing to preview
    hud.attached = None
    p.on_state("A", three)
    assert p.thumbs == {}                                   # and none while the HUD is on no client
    p.stop()
    qapp.processEvents()


def test_the_screen_recording_window_names_both_steps(monkeypatch):
    """macOS, first start: the program asked for nothing and showed nothing, so a new user sat in
    front of a program that could not see the game."""
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    qapp = QApplication.instance() or QApplication([])
    opened, quit_ = [], []
    monkeypatch.setattr(app.plat, "open_capture_settings", lambda: opened.append(1), raising=False)
    hud = type("H", (), {"quit": lambda self: quit_.append(1)})()
    monkeypatch.setattr(app, "app_bundle", lambda: "")           # nothing is started again from a test
    d = app.ScreenAccessDialog(hud)
    text = d.findChild(QLabel).text()
    assert "Screen" in text and "Restart OpenEVE" in text
    buttons = {b.text(): b for b in d.findChildren(QPushButton)}
    assert set(buttons) == {"Open System Settings", "Reset and ask again", "Restart OpenEVE", "Later"}
    # the switch that is on and does nothing (an older build's): one click forgets it and asks afresh
    resets = []
    monkeypatch.setattr(app.plat, "reset_capture", lambda: resets.append(1) or True, raising=False)
    buttons["Reset and ask again"].click()
    assert resets == [1] and "Restart OpenEVE" in d.note.text()
    monkeypatch.setattr(app.plat, "reset_capture", lambda: False, raising=False)
    buttons["Reset and ask again"].click()
    assert "minus button" in d.note.text()
    buttons["Open System Settings"].click()
    buttons["Restart OpenEVE"].click()
    assert opened == [1] and quit_ == [1]
    assert isinstance(app.plat.capture_ready(), bool)
    d.deleteLater()
    qapp.processEvents()


def test_an_add_on_is_installed_and_removed_from_its_window():
    """Add-ons ask services other than OpenEVE: each says who and what, and does nothing until installed."""
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton
    from openeve import addons
    qapp = QApplication.instance() or QApplication([])
    changed = []
    hud = type("H", (), {"addons_changed": lambda self: changed.append(sorted(addons.installed()))})()
    addons.remove("zkill")
    d = app.AddOnsDialog(hud)
    said = " ".join(x.text() for x in d.findChildren(QLabel))
    assert "zkillboard.com" in said and "esi.evetech.net" in said and "never go to the" in said
    b = d.buttons["zkill"]
    assert b.text() == "Install"
    b.click()
    assert addons.has("zkill") and b.text() == "Remove" and "installed" in d.note.text()
    b.click()
    assert not addons.has("zkill") and b.text() == "Install" and "removed" in d.note.text()
    assert changed == [["zkill"], []]
    assert {x.text() for x in d.findChildren(QPushButton)} == {"Install", "Close"}
    d.deleteLater()
    qapp.processEvents()


def test_the_pilots_panel_is_handed_rows_only_while_the_add_on_is_installed(monkeypatch):
    from openeve import addons

    class Look:
        version, made, stopped = 3, 0, 0

        def __init__(self):
            Look.made += 1

        def ask(self, names):
            return {"rows": [{"name": n, "state": "waiting"} for n in names], "waiting": len(names), "busy": False}

        def stop(self):
            Look.stopped += 1

    monkeypatch.setattr(app.zkill, "Lookup", Look)
    rec = type("R", (), {"local_names": lambda self, who, system: ["Ann One", "Bob Two"]})()
    hud = type("H", (), {"lookup": None, "recorder": type("W", (), {"recorder": rec})()})()
    addons.remove("zkill")
    assert app.Hud.pilot_rows(hud, "Test Pilot", "Keba") == (None, 0) and Look.made == 0     # not installed: nobody is asked
    addons.install("zkill")
    got, mark = app.Hud.pilot_rows(hud, "Test Pilot", "Keba")
    assert got["system"] == "Keba" and got["total"] == 2 and [r["name"] for r in got["rows"]] == ["Ann One", "Bob Two"]
    assert mark == (3, 2, False) and Look.made == 1
    app.Hud.pilot_rows(hud, "Test Pilot", "Keba")
    assert Look.made == 1
    addons.remove("zkill")
    assert app.Hud.pilot_rows(hud, "Test Pilot", "Keba") == (None, 0) and Look.stopped == 1 and hud.lookup is None
