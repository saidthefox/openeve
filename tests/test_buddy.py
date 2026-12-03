"""Hub, the helper: that it keeps to the program, the order it says things in, and that it draws."""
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


def test_it_says_nothing_about_the_game(qt):
    """The helper is about the program: the tour, a tip, a new version. Whatever is in the log (a
    capital, somebody shooting), it stays quiet about it."""
    assert not hasattr(buddy, "worth_saying") and not hasattr(buddy.Buddy, "look_at_log")
    assert not any(w in " ".join(buddy.TIPS).lower() for w in ("called out", "attacked", "shout"))
    hud = FakeHud()
    b = buddy.Buddy(hud)
    hud.rows = [{"at": "3", "kind": "capital", "text": "capital on grid in Amamake: Nyx"},
                {"at": "2", "kind": "combat", "text": "attacked by Some Pilot (Rifter)"}]
    b.set_area(QRect(0, 0, 1200, 800))
    for _ in range(5):
        b.step()
    assert not b.queue and b.said is None
    b.close_all()


def test_it_says_what_the_program_asks_it_to_and_draws(qt):
    hud = FakeHud()
    b = buddy.Buddy(hud)
    b.say("OpenEVE 9.9 is out.", tone="good", shout=True)
    b.say("Double-click a panel's top strip to roll it up.")
    b.set_area(QRect(0, 0, 1200, 800))
    b.step()
    assert b.said[0].startswith("OpenEVE 9.9") and b.hop > 0 and b.isVisible() and b.bubble.isVisible()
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
