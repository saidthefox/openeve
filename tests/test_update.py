"""The update notice: which version numbers count as newer, and a round trip to a stand-in server."""
import http.server
import json
import os
import threading

import pytest

from openeve import __version__, update


def test_newer():
    assert update.newer("0.3.7", "0.3.6") and update.newer("0.4", "0.3.9") and update.newer("v1.0.0", "0.9.9")
    assert update.newer("0.3.10", "0.3.9")                       # numbers, not text
    assert not update.newer("0.3.6", "0.3.6") and not update.newer("0.3.5", "0.3.6") and not update.newer("0.3", "0.3.0")
    assert not update.newer("", "0.3.6") and not update.newer("latest", "0.3.6") and not update.newer(None, "0.3.6")


def test_check_asks_the_record_and_never_raises():
    says = {"version": "99.0.0"}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(says).encode() if self.path == "/v1/version" else b"nothing"
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    try:
        assert update.check(url) == "99.0.0"
        says["version"] = __version__
        assert update.check(url) == ""                            # the same version: nothing to say
        says["version"] = "<script>"
        assert update.check(url) == ""
    finally:
        srv.shutdown()
    assert update.check("http://127.0.0.1:9") == "" and update.check("") == ""


def test_the_record_names_this_version():
    """server/src/release.json is what programs are told is newest: it moves with the program's own number."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if not os.path.isdir(os.path.join(here, "server")):
        pytest.skip("a copy of the program without the server beside it")
    with open(os.path.join(here, "server", "src", "release.json"), encoding="utf-8") as f:
        assert json.load(f)["version"] == __version__
