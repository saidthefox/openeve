"""What goes to the public record, and what never does."""
import http.server
import json
import threading

from openeve import config, share


class Server(http.server.BaseHTTPRequestHandler):
    got = []

    def do_POST(self):
        Server.got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b'{"taken": 1}')

    def log_message(self, *a):
        pass


READ = {"ok": True, "read": 2, "entries": [{"planet": "Keba VI", "corp": "EXAMPLE HOLDINGS"}, {"planet": "Keba I", "corp": "Ngai Tahu"}],
        "structures": [{"name": "Keba - Some Fort", "type": "Astrahus"}], "via": "window:EVE - Secret Pilot", "unsure": []}


def test_nothing_is_shared_without_an_address():
    config.save(public_url="")
    assert share.offer(share.from_read("Keba", READ)) == 0


def test_a_read_is_shared_without_naming_the_pilot():
    srv = http.server.HTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    config.save(public_url=f"http://127.0.0.1:{srv.server_port}/")
    try:
        assert share.offer(share.from_read("Keba", READ) + share.pilots("Keba", 13)) == 5
        share.flush()
    finally:
        srv.shutdown()
        config.save(public_url="")
    body = Server.got[0]
    assert body["install"] == share.install_id() and body["install"].startswith("oe-")
    assert sorted((r["kind"], r["subject"], r["value"]) for r in body["reports"]) == [
        ("checked", "", 2), ("office", "Keba I", "Ngai Tahu"), ("office", "Keba VI", "EXAMPLE HOLDINGS"),
        ("pilots", "", 13), ("structure", "Keba - Some Fort", "Astrahus")]
    assert "Secret Pilot" not in json.dumps(Server.got)


def test_probe_scan_rows_become_signatures():
    text = "ABC-123\tCosmic Signature\tWormhole\tUnstable Wormhole\t100.0%\t4.32 AU\r\nXYZ-789\tCosmic Signature\t\t\t0.0%\t12 AU\nDEF-456\tCosmic Anomaly\tCombat Site\tDrone Cluster\t100.0%\t3 AU"
    got = share.from_scan("J104351", text)
    assert [(r["subject"], r["value"]) for r in got] == [("ABC-123", "Wormhole"), ("XYZ-789", "")]
    assert share.from_scan("", text) == []


def test_a_wormhole_gone_through_is_a_link():
    assert share.link("Jita", "J104351", "B274")[0] | {"at": ""} == {"kind": "link", "system": "Jita", "subject": "J104351", "value": "B274", "sig": "", "info": None, "at": ""}
    assert share.link("Jita", "J104351", "", "YCT-800")[0]["sig"] == "YCT-800"


def test_a_look_that_found_nothing_counts_only_when_the_overview_was_up():
    assert share.from_read("Amarr", {"entries": [], "structures": [], "overview_seen": False}) == []
    got = share.from_read("Amarr", {"entries": [], "structures": [], "overview_seen": True})
    assert [(r["kind"], r["value"]) for r in got] == [("checked", 0)]
    got = share.from_read("Keba", READ)
    assert ("checked", 2) in [(r["kind"], r["value"]) for r in got]


def test_a_skyhook_is_shared_as_one():
    got = share.from_read("UDVW-O", {"entries": [{"planet": "UDVW-O VI", "corp": "Roid-rage", "what": "skyhook"},
                                                 {"planet": "UDVW-O I", "corp": "Roid-rage", "what": "office"}],
                                     "structures": [], "overview_seen": True})
    assert [(r["kind"], r["subject"], r["value"]) for r in got] == [
        ("skyhook", "UDVW-O VI", "Roid-rage"), ("office", "UDVW-O I", "Roid-rage"), ("checked", "", 2)]


def test_everyday_combat_anomalies_are_not_shared():
    share._ded.update(names={"angels red light district"}, asked=0.0)
    rows = [{"id": "AAA-111", "group": "Combat Site", "name": "Guristas Hideaway"},
            {"id": "BBB-222", "group": "Combat Site", "name": "Angel's Red Light District"},
            {"id": "CCC-333", "group": "Ore Site", "name": "Colossal Asteroid Cluster"},
            {"id": "DDD-444", "group": "Gas Site", "name": "Bandit Nebula"},
            {"id": "EEE-555", "group": "", "name": ""}]
    assert [x["id"] for x in share.worth_sharing(rows)] == ["BBB-222", "CCC-333", "DDD-444", "EEE-555"]
