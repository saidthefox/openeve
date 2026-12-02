#!/usr/bin/env python3
"""A complete line plugin for the OpenEVE program, in one file with nothing to install.

Run it:        python3 plugin_example.py
Try it:        http://127.0.0.1:8765/lines?system=Jita&character=Test%20Pilot
List it:       add to plugins.json in the program's settings folder
               [{"name": "My notes", "lines": "http://127.0.0.1:8765/lines?system={system}&character={character}"}]

It shows your own notes about a system, kept in notes.json beside this file:
    {"Jita": ["trade hub: watch the undock", "buy orders up on the 4-4 market"], "Amamake": ["gate camp most evenings"]}
and counts how often each pilot has asked about each system since it started.

The contract (docs/plugins.md): answer JSON {"<panel>": [{"text": "...", "tone": "plain|good|warn|danger"}]}
with at most 3 lines per panel, 80 characters a line, plain text, within 3 seconds. {} when there is nothing.
"""
import json
import os
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PORT = 8765
NOTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notes.json")
asked = Counter()


def notes_for(system):
    try:
        with open(NOTES, encoding="utf-8") as f:
            notes = json.load(f)
    except (OSError, ValueError):
        return []
    for name, lines in notes.items():           # system names in any spelling of capitals
        if name.lower() == system.lower():
            return [str(x) for x in lines] if isinstance(lines, list) else [str(lines)]
    return []


def lines_for(system, character):
    """What this plugin says about one system: {"<panel>": [{"text", "tone"}]}."""
    if not system:
        return {}
    asked[(character, system.lower())] += 1
    out = [{"text": note[:80], "tone": "warn" if "camp" in note.lower() else "plain"} for note in notes_for(system)[:2]]
    n = asked[(character, system.lower())]
    if n > 1:
        out.append({"text": f"asked about {n} times this session"})
    return {"system": out[:3]} if out else {}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path != "/lines":
            self.send_error(404)
            return
        q = parse_qs(url.query)
        body = json.dumps(lines_for((q.get("system") or [""])[0].strip(), (q.get("character") or [""])[0].strip())).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):               # quiet: one line per request is noise
        pass


if __name__ == "__main__":
    # 127.0.0.1: only this computer can reach it. Use "0.0.0.0" to let other machines on your network ask.
    print(f"plugin listening on http://127.0.0.1:{PORT}/lines?system=Jita")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
