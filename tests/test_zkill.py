"""The zKillboard add-on: what counts as a Local list, the lookup with stand-in services, and that it
goes easy on zKillboard."""
import json

from openeve import addons, zkill


def test_what_is_a_local_list():
    assert zkill.local_list("Ann One\r\nBob Two\nBob Two\n\nC-3 P'O.\n") == ["Ann One", "Bob Two", "C-3 P'O."]
    assert zkill.local_list("Just One Name") == []                      # one line could be anything
    assert zkill.local_list("123\tHeron\tHeron\t1.2 AU\n456\tAtron\tAtron\t-") == []      # a d-scan
    assert zkill.local_list("hunter2!\nsecret") == [] and zkill.local_list("") == [] and zkill.local_list(None) == []
    assert zkill.local_list("\n".join(f"Pilot {i}" for i in range(zkill.MAX_LIST + 1))) == []


def test_the_digest_keeps_a_few_figures():
    z = zkill.digest({"shipsDestroyed": 120, "shipsLost": 30, "soloKills": 9, "dangerRatio": 80, "gangRatio": 91, "junk": [1],
                      "activepvp": {"kills": {"type": "Total Kills", "count": 14}},
                      "topLists": [{"type": "shipType", "values": [{"shipTypeID": 670, "shipName": "Capsule", "kills": 9},
                                                                   {"shipTypeID": 22456, "shipName": "Sabre", "kills": 7}]},
                                   {"type": "solarSystem", "values": [{"solarSystemName": "Tama"}]}]})
    assert z == {"shipsDestroyed": 120, "shipsLost": 30, "soloKills": 9, "dangerRatio": 80, "gangRatio": 91,
                 "week_ships": ["Sabre"], "week_systems": ["Tama"], "week_kills": 14}
    assert zkill.digest([]) == {} and zkill.digest(None) == {} and zkill.digest({"topLists": "x", "activepvp": []}) == {}


class Services:
    """EVE's API and zKillboard, standing in: they note what they were asked."""

    def __init__(self):
        self.asked, self.zkill_status = [], 200
        self.ids = {"ann one": 91, "bob two": 92}

    def __call__(self, method, url, body=None):
        self.asked.append((method, url, body))
        if url.endswith("/universe/ids/"):
            return 200, {"characters": [{"id": self.ids[n.lower()], "name": n} for n in body if n.lower() in self.ids]}
        if url.endswith("/characters/affiliation/"):
            return 200, [{"character_id": i, "corporation_id": 1000 + i, **({"alliance_id": 5000} if i == 91 else {})} for i in body]
        if url.endswith("/universe/names/"):
            return 200, [{"id": i, "name": "Org %d" % i, "category": "corporation"} for i in body]
        if "/stats/characterID/" in url:
            if self.zkill_status != 200:
                return self.zkill_status, None
            pid = int(url.rstrip("/").rsplit("/", 1)[1])
            return 200, {"shipsDestroyed": pid, "shipsLost": 1, "dangerRatio": 90 if pid == 92 else 10,
                         "activepvp": {"kills": {"count": 3 if pid == 92 else 0}}}
        return 404, None

    def to(self, part):
        return [a for a in self.asked if part in a[1]]


def run(look, steps=20):
    waits = []
    for _ in range(steps):
        waits.append(look.step())
    return waits


def test_pilots_are_looked_up_and_remembered(tmp_path):
    now = [1_000_000.0]
    svc, path = Services(), str(tmp_path / "pilots.json")
    look = zkill.Lookup(path, svc, clock=lambda: now[0])
    look.start = lambda: None                       # the test turns the handle itself
    first = look.ask(["Ann One", "Bob Two", "No Such Pilot"])
    assert [r["state"] for r in first["rows"]] == ["waiting"] * 3 and first["waiting"] == 3 and svc.asked == []
    waits = run(look)
    assert len(svc.to("/universe/ids/")) == 1 and svc.to("/universe/ids/")[0][2] == ["Ann One", "Bob Two", "No Such Pilot"]
    assert len(svc.to("/stats/characterID/")) == 2 and waits.count(zkill.PAUSE) == 2      # a pause after each question to zKillboard
    got = look.ask(["Ann One", "Bob Two", "No Such Pilot"])
    assert [(r["name"], r["state"]) for r in got["rows"]] == [("Bob Two", "known"), ("Ann One", "known"), ("No Such Pilot", "unknown")]
    bob, ann = got["rows"][0], got["rows"][1]
    assert (bob["kills"], bob["danger"], bob["week"], bob["corp"], bob["alliance"]) == (92, 90, 3, "Org 1092", "")
    assert (ann["corp"], ann["alliance"]) == ("Org 1091", "Org 5000") and got["waiting"] == 0
    # asked again at once: nobody is asked anything
    n = len(svc.asked)
    look.ask(["ann one", "BOB TWO", "No Such Pilot"])
    run(look, 5)
    assert len(svc.asked) == n
    # it is on disk, and another start knows them without asking
    look.save()
    assert "ann one" in json.load(open(path))["pilots"]
    again = zkill.Lookup(path, svc, clock=lambda: now[0])
    again.start = lambda: None
    assert again.ask(["Ann One"])["rows"][0]["kills"] == 91 and len(svc.asked) == n
    # a day later the figures are asked for once more
    now[0] += zkill.STATS_TTL + 10
    again.ask(["Ann One"])
    run(again, 5)
    assert len(svc.to("/stats/characterID/91/")) == 2


def test_a_busy_zkillboard_is_left_alone(tmp_path):
    now = [2_000_000.0]
    svc = Services()
    svc.zkill_status = 429
    look = zkill.Lookup(str(tmp_path / "p.json"), svc, clock=lambda: now[0])
    look.start = lambda: None
    look.ask(["Ann One", "Bob Two"])
    run(look, 30)
    assert len(svc.to("/stats/characterID/")) == 1              # one refusal, and then no more questions
    assert look.ask(["Ann One", "Bob Two"])["busy"]
    svc.zkill_status = 200
    now[0] += zkill.BUSY + 1
    run(look, 5)
    assert len(svc.to("/stats/characterID/")) == 3 and not look.ask(["Ann One", "Bob Two"])["waiting"]


def test_eve_api_down_is_tried_again_later(tmp_path):
    now = [3_000_000.0]
    calls = []

    def down(method, url, body=None):
        calls.append(url)
        return 0, None

    look = zkill.Lookup(str(tmp_path / "p.json"), down, clock=lambda: now[0])
    look.start = lambda: None
    look.ask(["Ann One"])
    run(look, 10)
    assert len(calls) == 1 and list(look.names) == ["ann one"]


def test_addons_are_off_until_installed(tmp_path):
    f = str(tmp_path / "addons.json")
    assert addons.installed(f) == set() and not addons.has("zkill", f)
    assert not addons.install("no-such-thing", f) and addons.install("zkill", f)
    assert addons.has("zkill", f) and json.load(open(f)) == ["zkill"]
    addons.remove("zkill", f)
    assert not addons.has("zkill", f)
    open(f, "w").write('["zkill", "made-up", 7]')
    assert addons.installed(f) == {"zkill"}                     # only add-ons this program has
    for a in addons.CATALOG:                                    # every one says who it asks and what they learn
        assert a["asks"] and a["told"] and a["what"] and a["name"]
