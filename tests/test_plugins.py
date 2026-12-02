"""Plugins: which addresses are allowed, what is kept of an answer, and a round trip to a stand-in service."""
import http.server
import json
import threading

from openeve import plugins


def test_plain_http_only_to_this_computer_or_the_local_network():
    assert plugins.allowed("https://example.org/lines?s={system}")
    assert plugins.allowed("http://127.0.0.1:8094/plugin/lines") and plugins.allowed("http://localhost:9/x")
    assert plugins.allowed("http://192.168.1.10:8094/plugin/lines") and plugins.allowed("http://10.0.0.5/x")
    assert not plugins.allowed("http://example.org/lines") and not plugins.allowed("http://8.8.8.8/x")
    assert not plugins.allowed("file:///etc/passwd") and not plugins.allowed("javascript:alert(1)") and not plugins.allowed("")


def test_only_what_the_contract_allows_is_kept():
    got = plugins.clean({"system": [{"text": "  2 kills\nlast hour (493m) ", "tone": "danger"}, {"text": "x" * 200, "tone": "shouting"},
                                    {"text": ""}, "not a line", {"text": "three"}, {"text": "four"}],
                         "Offices": [{"text": "yours"}], "bad panel!": [{"text": "no"}], "log": "not a list"})
    assert got["system"][0] == {"text": "2 kills last hour (493m)", "tone": "danger"}
    assert got["system"][1] == {"text": "x" * 80, "tone": "plain"}
    assert [x["text"] for x in got["system"]] == ["2 kills last hour (493m)", "x" * 80, "three"]      # three lines, no more
    assert got["offices"] == [{"text": "yours", "tone": "plain"}] and set(got) == {"system", "offices"}
    assert plugins.clean(["nonsense"]) == {} and plugins.clean(None) == {}


def test_asking_a_service_of_ones_own(tmp_path):
    asked = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            body = json.dumps({"system": [{"text": "visit 20", "tone": "plain"}]} if "/lines" in self.path else "junk").encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    f = tmp_path / "plugins.json"
    f.write_text(json.dumps([{"name": "mine", "lines": base + "/lines?system={system}&character={character}"},
                             {"name": "broken", "lines": base + "/other?s={system}"},
                             {"name": "down", "lines": "http://127.0.0.1:9/x"},
                             {"name": "not allowed", "lines": "http://example.org/x"}, "nonsense"]))
    listed = plugins.load(str(f))
    assert [p["name"] for p in listed] == ["mine", "broken", "down"]
    got = plugins.ask("Kor-Azor Prime", character="Test Pilot", plugins=listed)
    srv.shutdown()
    assert got == {"system": [{"text": "visit 20", "tone": "plain"}]}
    assert asked[0] == "/lines?system=Kor-Azor%20Prime&character=Test%20Pilot"
    assert plugins.load(str(tmp_path / "none.json")) == []
