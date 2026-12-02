"""Hub, the helper: what it finds worth saying, the order it says things in, and that it draws."""
import time

import pytest

try:
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QApplication
    from openeve import buddy
except ImportError as e:
    pytest.skip(f"Qt not usable here: {e}", allow_module_level=True)


class FakeStore(dict):
    def flag(self, key):
        return self.get(key) is None or bool(self.get(key))

    def set(self, key, value):
        self[key] = value


class FakeHud:
    def __init__(self):
        self.store, self.attached, self.rows = FakeStore(), "Test Pilot", []

    def log_rows(self, who):
        return list(self.rows)


@pytest.fixture(scope="module")
def qt():
    return QApplication.instance() or QApplication([])


def test_what_is_worth_saying():
    assert buddy.worth_saying({"kind": "capital", "text": "capital on grid in Amamake: Nyx"}) == ("Capital on grid in Amamake: Nyx!", "danger", True)
    assert buddy.worth_saying({"kind": "combat", "text": "attacked by Some Pilot (Rifter)"})[2] is True
    assert buddy.worth_saying({"kind": "combat", "text": "attacking Some Pilot"}) is None          # your own shooting is no news
    assert buddy.worth_saying({"kind": "wormhole", "text": "through a wormhole from Jita to J123456"})[1] == "good"
    for quiet in ({"kind": "system", "text": "entered Jita"}, {"kind": "local_chat", "text": "a: b"}, {"kind": "capital", "text": ""}):
        assert buddy.worth_saying(quiet) is None


def test_it_says_new_rows_once_and_shouts_first(qt):
    hud = FakeHud()
    b = buddy.Buddy(hud)
    hud.rows = [{"at": "1", "kind": "capital", "text": "capital on grid in Old: Avatar"}]
    b.look_at_log("Test Pilot")
    assert not b.queue                                   # what was in the log before it started is old news
    hud.rows = [{"at": "3", "kind": "capital", "text": "capital on grid in Amamake: Nyx"},
                {"at": "2", "kind": "wormhole", "text": "through a wormhole from A to B"}] + hud.rows
    b.look_at_log("Test Pilot")
    assert [q[0] for q in b.queue] == ["Capital on grid in Amamake: Nyx!", "Noted: through a wormhole from A to B."]
    b.look_at_log("Test Pilot")
    assert len(b.queue) == 2                             # nothing new: nothing more
    b.set_area(QRect(0, 0, 1200, 800))
    b.step()
    assert b.said[0].startswith("Capital on grid") and b.hop > 0 and b.isVisible() and b.bubble.isVisible()
    assert QRect(0, 0, 1200, 800).contains(b.geometry()) and QRect(0, 0, 1200, 800).contains(b.bubble.geometry())
    b.grab()                                             # it draws
    b.hush()
    assert not b.bubble.isVisible()
    b.close_all()


def test_switched_off_it_stays_away(qt):
    hud = FakeHud()
    hud.store["show.buddy"] = False
    b = buddy.Buddy(hud)
    b.say("hello")
    b.set_area(QRect(0, 0, 800, 600))
    b.step()
    assert not b.isVisible() and not b.timer.isActive()
    b.close_all()


def test_sticky_words_wait_for_an_answer(qt):
    b = buddy.Buddy(FakeHud())
    done = []
    b.say("step one", sticky=True, buttons=[("Next", lambda: done.append(1))])
    b.say("later")
    b.set_area(QRect(0, 0, 800, 600))
    b.step()
    b.said = (b.said[0], b.said[1], time.monotonic() - 1, b.said[3], b.said[4])      # its time is long up
    b.step()
    assert b.said[0] == "step one" and len(b.bubble.buttons) == 1
    b.close_all()
