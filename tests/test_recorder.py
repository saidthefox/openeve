"""The recorder end to end, without EVE: a Local chat log like the client writes, and a stand-in
server that keeps what it is sent."""
import http.server
import json
import os
import threading
import time

from openeve import recorder


class Server(http.server.BaseHTTPRequestHandler):
    got = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert self.headers["X-Hud-Token"] == "secret"
        Server.got += body["events"]
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


HEAD = "﻿\r\n\r\n  Channel Name:    Local\r\n  Listener:        Test Pilot\r\n  Session started: 2026.11.26 18:00:00\r\n\r\n"


def test_system_change_and_local_chat_reach_the_server(tmp_path, monkeypatch):
    chat = tmp_path / "Chatlogs"
    chat.mkdir()
    (tmp_path / "Gamelogs").mkdir()
    log = chat / "Local_20261126_180000_12345.txt"
    log.write_bytes((HEAD + "[ 2026.11.26 18:00:05 ] EVE System > Channel changed to Local : Jita\r\n").encode("utf-16-le"))
    srv = http.server.HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(recorder.plat, "eve_logs_dir", lambda: str(tmp_path))
    rec = recorder.Recorder({"hub": f"http://127.0.0.1:{srv.server_port}", "token": "secret", "screen_read": False})
    t = threading.Thread(target=rec.run, daemon=True)
    t.start()
    time.sleep(1.5)
    assert rec.where == {"Test Pilot": "Jita"}          # where the character already was
    with open(log, "ab") as f:
        f.write(("[ 2026.11.26 18:01:00 ] EVE System > Channel changed to Local : Perimeter\r\n"
                 "[ 2026.11.26 18:01:09 ] Some Body > o7\r\n").encode("utf-16-le"))
    for _ in range(40):
        if any(e["kind"] == "local_chat" for e in Server.got):
            break
        time.sleep(0.25)
    rec.stop.set()
    t.join(5)
    srv.shutdown()
    kinds = {e["kind"]: e for e in Server.got}
    assert kinds["system"]["system"] == "Perimeter" and kinds["system"]["character"] == "Test Pilot"
    assert kinds["local_chat"]["speaker"] == "Some Body"
    assert rec.where == {"Test Pilot": "Perimeter"}
    assert not os.path.exists(recorder.SPOOL)           # everything was delivered


def scan(rec, system, *sigs):
    rec.watch_lines.append({"kind": "scan", "character": "P", "system": system,
                            "sigs": [{"id": i, "group": g, "metres": float(m)} for i, g, m in sigs]})
    rec.watch_proc = type("T", (), {"is_alive": lambda self: True})()
    rec.eve_running = True
    rec.poll_watch()


def test_a_jump_is_tied_to_the_wormhole_the_scanner_showed_nearby(monkeypatch):
    sent = []
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.where["P"] = "Hiroudeh"
    rec.set_where("P", "J152544")                       # old log lines read at start-up are not jumps seen now
    assert sent == []
    rec.started = True
    links = lambda: [(r["system"], r["subject"], r["value"], r["sig"]) for r in sent if r["kind"] == "link"]
    sigs = lambda: sorted((r["system"], r["subject"]) for r in sent if r["kind"] == "sig")
    rec.where["P"] = "Jita"
    scan(rec, "Jita", ("YCT-800", "Wormhole", 2444), ("ABS-522", "", 8.7e11))
    # the scanner already lists the next system (its own hole close by, not yet scanned) while the
    # program still thinks the pilot is in Jita: none of it may be taken for Jita's
    scan(rec, "Jita", ("NEW-111", "", 3000), ("NEW-222", "", 5e11))
    assert sigs() == [("Jita", "ABS-522"), ("Jita", "YCT-800")]
    rec.set_where("P", "J104351")                       # no wormhole was selected: the scanner is enough
    assert links() == [("Jita", "J104351", "", "YCT-800")]
    assert ("J104351", "NEW-111") in sigs() and ("Jita", "NEW-111") not in sigs()   # the held list went to the new system
    sent.clear()
    scan(rec, "J104351", ("AAA-111", "Wormhole", 3000), ("BBB-222", "Wormhole", 4000), ("NEW-111", "", 9e11))
    rec.hole["P"] = ("J104351", "K162", time.time())
    rec.set_where("P", "Keba")                          # two holes this close: the type is said, the signature is not guessed
    assert links() == [("J104351", "Keba", "K162", "")]
    sent.clear()
    scan(rec, "Keba", ("CCC-333", "Wormhole", 9.0e9))
    rec.set_where("P", "Zaveral")                       # a gate jump with a wormhole far away: nothing
    assert links() == []
    rec.set_where("P", "J212417")                       # into wormhole space: a wormhole, whatever was seen
    rec.set_where("P", "J154824")
    assert links() == [("Zaveral", "J212417", "", ""), ("J212417", "J154824", "", "")]
    sent.clear()
    rec.set_where("P", "Jita")                          # out of it with no sign of a hole: could be a lost ship
    assert links() == []


def test_a_signature_missing_between_two_on_show_is_gone(monkeypatch):
    sent = []
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    monkeypatch.setattr(recorder.share, "known_sigs", lambda system: {"AAA-111", "MMM-555", "ZZZ-999", "CCC-333"})
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.started = True
    rec.where["P"] = "J104351"
    row = lambda i: {"id": i, "group": "", "name": "", "metres": 1e11}
    gone = lambda: [r["subject"] for r in sent if r["kind"] == "gone"]

    def look(*ids, by_id=False):
        rec.take_scan("P", "J104351", [row(i) for i in ids], list(ids), by_id)
        time.sleep(0.05)                                # the public record's list arrives on a thread

    for _ in range(3):                                  # three ids in order could be chance: nothing concluded
        look("BBB-222", "CCC-333", "NNN-666")
    assert gone() == []
    look("BBB-222", "CCC-333", "NNN-666", by_id=True)   # the header's arrow says: sorted by id
    look("BBB-222", "CCC-333", "NNN-666", by_id=True)
    assert gone() == []                                 # twice is not enough
    look("BBB-222", "CCC-333", "NNN-666", by_id=True)
    assert gone() == ["MMM-555"]                        # AAA and ZZZ lie outside what is on show: scrolled off, perhaps
    sent.clear()
    for _ in range(4):                                  # sorted by distance: nothing can be concluded
        look("NNN-666", "BBB-222", "CCC-333")
    for _ in range(4):
        look("NNN-666", "BBB-222")
    assert gone() == []


def test_a_signature_hidden_by_an_unread_row_is_not_gone(monkeypatch):
    """While scanning, rows are highlighted and redrawn, and the reader misses one now and then: the
    same signature was reported gone and back several times in ten minutes (IZO-769, 2026-12-01)."""
    sent = []
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    monkeypatch.setattr(recorder.share, "known_sigs", lambda system: set())
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.started = True
    row = lambda i: {"id": i, "group": "", "name": "", "metres": 1e11}
    gone = lambda: [r["subject"] for r in sent if r["kind"] == "gone"]
    ids = ["AAA-111", "BBB-222", "IZO-769", "PPP-444", "ZZZ-999"]
    rest = [i for i in ids if i != "IZO-769"]

    def look(listed, gaps=(), steady=None):
        rec.take_scan("P", "J103404", [row(i) for i in (steady or listed)], list(listed), True, gaps)

    look(ids)
    for _ in range(6):                                  # its row unread: the rows either side stand two rows apart
        look(rest, gaps=[1])
    assert gone() == []
    for _ in range(6):                                  # the same with the list sorted the other way round
        look(rest[::-1], gaps=[1])
    assert gone() == []
    for _ in range(6):                                  # read as another id, not seen twice yet: that is its row
        look(["AAA-111", "BBB-222", "IZX-769", "PPP-444", "ZZZ-999"], steady=rest)
    assert gone() == []
    for _ in range(3):                                  # really gone: its neighbours stand right under each other
        look(rest)
    assert gone() == ["IZO-769"]
    sent.clear()
    look(ids)                                           # ... and there it is again: that report was wrong
    for _ in range(6):
        look(rest)
    assert gone() == []                                 # so it takes far more to say it a second time
    for _ in range(6):
        look(rest)
    assert gone() == ["IZO-769"]


def test_what_the_info_window_said_goes_with_the_jump(monkeypatch):
    sent = []
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.started = True
    rec.where["P"] = "Amarr"
    rec.watch_proc = type("T", (), {"is_alive": lambda self: True})()
    rec.eve_running = True
    rec.watch_lines.append({"kind": "hole_info", "character": "P", "system": "Amarr", "code": "P060",
                            "dest": "Class 1-3 wormhole systems", "size": "medium", "life": 24, "mass": "stable", "life_text": "Less than 1 day remaining"})
    rec.poll_watch()
    assert sent == []                                   # no signature known: nothing to tie it to yet
    rec.set_where("P", "Jita")                          # k-space to k-space, but the hole's info was open: that is the proof
    assert [(r["kind"], r["system"], r["subject"], r["value"], r["info"]) for r in sent] == [
        ("link", "Amarr", "Jita", "P060", {"dest": "Class 1-3 wormhole systems", "size": "medium", "life": 24, "mass": "stable"})]


def test_an_id_read_two_ways_is_one_signature(monkeypatch):
    sent = []
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    monkeypatch.setattr(recorder.share, "known_sigs", lambda system: set())
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.started = True
    row = lambda i: {"id": i, "group": "", "name": "", "metres": 1e11}
    ids = ["AAA-111", "BBB-222", "CCC-333", "TRP-560", "ZZZ-999"]
    rec.take_scan("P", "Hek", [row(i) for i in ids], ids, True)
    for _ in range(4):                                  # the 0 now reads as an 8, again and again
        flip = ["AAA-111", "BBB-222", "CCC-333", "TRP-568", "ZZZ-999"]
        rec.take_scan("P", "Hek", [row(i) for i in flip], flip, True)
    assert sorted(r["subject"] for r in sent if r["kind"] == "sig") == ids      # the misreading was never shared
    assert [r for r in sent if r["kind"] == "gone"] == []                       # and the real one never reported gone


def test_a_jump_made_while_the_program_was_down_is_still_seen(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    monkeypatch.setattr(recorder.paths, "RECORDER_STATE", str(tmp_path / "state.json"))
    monkeypatch.setattr(recorder.plat, "eve_logs_dir", lambda: str(tmp_path))
    one = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    one.where["P"] = "J212417"
    one.near["P"] = ("J212417", "PJN-348", time.time())
    one.sig_info[("J212417", "PJN-348")] = ({"dest": "Class 1-3 wormhole systems", "size": "medium", "life": 24, "mass": "stable"}, time.time())
    one.save_state()                                    # ...and the program stops here
    two = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    two.discover = lambda: two.where.update(P="J154824")    # the logs now say the pilot is one system on
    two.stop.set()                                      # run() does its start-up work and returns
    two.run()
    assert [(r["kind"], r["system"], r["subject"], r["sig"], r["info"]["size"]) for r in sent] == [("link", "J212417", "J154824", "PJN-348", "medium")]


def test_the_game_log_says_a_jump_before_the_screen_does(monkeypatch):
    monkeypatch.setattr(recorder.share, "offer", lambda reports: len(reports))
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.started = True
    rec.where["P"] = "Jita"
    tail = type("T", (), {"listener": "P"})()
    stamp = lambda ago: time.strftime("[ %Y.%m.%d %H:%M:%S ]", time.gmtime(time.time() - ago))
    rec.handle_game(tail, [f"{stamp(400)} (None) Jumping from Jita to Maurasi"])        # written long ago: history
    assert rec.where["P"] == "Jita"
    rec.handle_game(tail, [f"{stamp(2)} (None) Jumping from Perimeter to Urlen"])       # not where we think they are
    assert rec.where["P"] == "Jita"
    rec.handle_game(tail, [f"{stamp(2)} (None) Jumping from Jita to Perimeter"])
    assert rec.where["P"] == "Perimeter"
    assert [e["system"] for e in rec.pending if e["kind"] == "system"] == ["Perimeter"]
    # mid-jump the screen still shows Jita: not believed for a while; the system arrived in is
    rec.watch_proc = type("T", (), {"is_alive": lambda self: True})()
    rec.eve_running = True
    rec.watch_lines.append({"kind": "here", "character": "P", "system": "Jita"})
    rec.poll_watch()
    assert rec.where["P"] == "Perimeter"
    # and a chat-log line from before the jump, written late, does not take them back
    chat = type("T", (), {"listener": "P", "path": ""})()
    old = time.strftime("[ %Y.%m.%d %H:%M:%S ]", time.gmtime(time.time() - 30))
    rec.handle_chat(chat, [f"{old} EVE System > Channel changed to Local : Jita"])
    assert rec.where["P"] == "Perimeter"


def test_the_log_panel_is_kept_on_this_computer_with_no_server():
    """The Log panel once needed a private server to draw it. Every row is made here."""
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    at = "2026-12-02T10:00:00Z"
    rec.put({"at": at, "kind": "system", "character": "P", "system": "Keba"})
    rec.put({"at": at, "kind": "system", "character": "P", "system": "Keba"})        # told twice: one row
    rec.put({"at": at, "kind": "local_chat", "character": "P", "speaker": "Someone", "text": "o7"})
    rec.put({"at": at, "kind": "combat", "character": "P", "direction": "from", "other": "A Pirate", "ship": "Loki", "line": "x"})
    rec.put({"at": at, "kind": "combat", "character": "Q", "direction": "to", "other": "A Hauler", "ship": "", "line": "x"})
    rec.put({"at": at, "kind": "timer", "character": "P", "structure": "Customs Office (Keba IV)", "ends": "2026-12-03T04:00:00Z"})
    rec.put({"at": at, "kind": "heartbeat", "clients": 1, "characters": ["P"]})       # nothing to say
    rec.jot("P", "wormhole", "through a wormhole P060 from Keba to J103404")
    rows = rec.log_rows("P")
    assert [r["text"] for r in rows] == ["through a wormhole P060 from Keba to J103404",
                                         "timer: Customs Office (Keba IV) comes out 12-03 04:00",
                                         "attacked by A Pirate (Loki)", "Someone: o7", "entered Keba"]     # newest first, this pilot's only
    assert rows[-1]["at"] == recorder.epoch(at) and rows[-1]["kind"] == "system"
    assert [r["text"] for r in rec.log_rows("Q")] == ["attacking A Hauler"]
    rec.send()                                          # no private server: the events are dropped,
    assert rec.pending == [] and len(rec.log_rows("P")) == 5     # the log stays
    for i in range(400):
        rec.jot("P", "system", f"entered System {i}")
    assert len(rec.journal) == recorder.LOG_KEPT


def test_capitals_on_grid_are_shared_by_hull_and_number(monkeypatch):
    """A capital in the Overview goes to the public record as a hull and a number: when it arrives,
    when its number changes, and again after a few minutes. Other ships and the scanner's list do not."""
    sent = []
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.set_where("Test Pilot", "Amamake")
    rec.take_ships("Test Pilot", "Amamake", "overview", {"Nyx": 1, "Rifter": 4})
    rec.take_ships("Test Pilot", "Amamake", "dscan", {"Avatar": 1})
    assert [(r["kind"], r["system"], r["subject"], r["value"]) for r in sent] == [("capital", "Amamake", "Nyx", 1)]
    assert set(sent[0]) == {"kind", "system", "subject", "value", "at"}          # nothing about who
    rec.take_ships("Test Pilot", "Amamake", "overview", {"Nyx": 1, "Rifter": 4})
    assert len(sent) == 1                                                        # still there: not said again at once
    rec.take_ships("Test Pilot", "Amamake", "overview", {"Nyx": 2})
    assert sent[-1]["value"] == 2 and len(sent) == 2
    rec.caps_shared[("Amamake", "Nyx")] = (2, time.time() - recorder.CAPS_AGAIN - 1)
    rec.take_ships("Test Pilot", "Amamake", "overview", {"Nyx": 2})
    assert len(sent) == 3


def test_a_copied_local_list_is_kept_for_the_pilots_panel_and_shared_with_nobody(monkeypatch):
    """The zKillboard add-on's Pilots panel: the names in the Local list the pilot copied, and who
    spoke in Local. They stay in the program; no report to the public record carries them."""
    sent, clip = [], [""]
    monkeypatch.setattr(recorder.share, "offer", lambda reports: sent.extend(reports) or len(reports))
    monkeypatch.setattr(recorder.plat, "clipboard_text", lambda: clip[0], raising=False)
    monkeypatch.setattr(recorder.plat, "front_is_eve", lambda: True, raising=False)
    rec = recorder.Recorder({"hub": "", "token": "", "screen_read": False})
    rec.set_where("Test Pilot", "Amamake")
    rec.last_char = "Test Pilot"
    rec.poll_clipboard()                                     # what was there before is not ours
    clip[0] = "Test Pilot\nAnn One\nBob Two"
    rec.poll_clipboard()
    assert rec.local_names("Test Pilot", "Amamake") == ["Ann One", "Bob Two"]        # never the pilot's own character
    rec.local_spoke.setdefault("Amamake", {}).update({"Cy Three": time.time(), "Ann One": time.time(),
                                                      "Old Voice": time.time() - recorder.SPOKE_FOR - 5})
    assert rec.local_names("Test Pilot", "Amamake") == ["Ann One", "Bob Two", "Cy Three"]
    assert rec.local_names("Test Pilot", "Jita") == []                                # another system: another Local
    assert sent == []
