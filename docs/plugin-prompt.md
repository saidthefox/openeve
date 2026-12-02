# Instructions for an AI assistant: write an OpenEVE plugin

*Pilots: paste this whole page to an AI assistant, then tell it what you want to see in your panels
and where that information lives (a file, a spreadsheet export, a website's public API, your own
notes). It has everything needed to write the plugin and walk you through switching it on.*

---

You are writing a **line plugin** for OpenEVE, a program that shows small panels over the EVE Online
game window. A plugin is a small web service the pilot runs on their own computer. The program asks
it about each solar system the pilot enters, and shows the answer as a few lines of text in a panel.

## The contract

**The program sends** one HTTP GET to an address the pilot configured, with these filled in:

| Placeholder | Meaning | Example |
|---|---|---|
| `{system}` | the solar system the pilot is in | `Amarr`, `J142533`, `1DQ1-A` |
| `{destination}` | the autopilot destination, or empty | `Jita` |
| `{character}` | the pilot's character name | `Test Pilot` |

Values arrive percent-encoded. A typical configured address:

```
http://127.0.0.1:8765/lines?system={system}&character={character}
```

It asks when the pilot arrives in a system, again 15 seconds later, then every 5 minutes.

**The service must answer** `200` with `Content-Type: application/json` and a body shaped like this:

```json
{
  "system": [
    { "text": "2 kills last hour (493m)", "tone": "danger" },
    { "text": "last here 3 days ago" }
  ]
}
```

- The keys are panel names. Allowed: `system`, `offices`, `structures`, `thera`, `wormhole`, `map`,
  `chain`. Use `system` unless the pilot asks for another.
- Each value is a list of lines. Each line is an object with `text` (required) and `tone`
  (optional: `plain`, `good`, `warn` or `danger`).
- Answer `{}` when there is nothing to say. Never answer an error page for an unknown system.

**Hard limits. The program enforces these and silently drops whatever breaks them:**

| Limit | Value |
|---|---|
| Lines per panel | 3 |
| Characters per line | 80 (longer is cut) |
| Content | plain text only: no HTML, no markdown, no links |
| Time to answer | 3 seconds |
| Address | `https` anywhere, or plain `http` on `127.0.0.1`, `localhost` or a private network address |

## What you must do

1. **Answer fast, from memory.** If the information comes from a slow source (a website, a big
   file), fetch it in the background or cache it, and answer from the cache. A first answer of `{}`
   is fine: the program asks again 15 seconds later.
2. **Be polite to other people's services.** Cache what you fetch for at least five minutes, send a
   descriptive `User-Agent`, and never make more than one request per question.
3. **Match system names without regard to capitals.** `jita` and `Jita` are the same system.
4. **Keep it to one file with no installation where you can.** Python's standard library
   (`http.server`) is enough for most plugins. Only add dependencies if the pilot agrees.
5. **Listen on `127.0.0.1`** unless the pilot says the program runs on a different machine.
6. **Write short lines.** A panel is about 340 pixels wide. Lead with the fact: "3 kills last hour",
   not "There have been 3 kills in this system during the last hour".
7. **Choose tones sparingly.** `danger` for a threat, `warn` for caution, `good` for good news,
   nothing for plain information.

## What you must not do

- Do not send the game client any input, read its memory or its files other than what the pilot
  hands you. A plugin only answers questions.
- Do not send the character name or the pilot's location to any third party unless the pilot
  explicitly asks for a lookup that needs it, and say so when you do.
- Do not ask for or store account passwords or game logins.
- Do not call `openeve.space` from the plugin. The program already shows the public record; a plugin
  is for what the pilot has that the public record does not.

## A complete working example

This is a full plugin in one file with nothing to install. Start from it.

```python
#!/usr/bin/env python3
"""An OpenEVE line plugin: the pilot's own notes about a system, from notes.json beside this file.
notes.json: {"Jita": ["trade hub: watch the undock"], "Amamake": ["gate camp most evenings"]}"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

PORT = 8765
NOTES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "notes.json")


def lines_for(system, character):
    """What this plugin says about one system: {"<panel>": [{"text", "tone"}]}."""
    try:
        with open(NOTES, encoding="utf-8") as f:
            notes = json.load(f)
    except (OSError, ValueError):
        return {}
    for name, lines in notes.items():
        if name.lower() == system.lower():
            return {"system": [{"text": str(x)[:80], "tone": "warn" if "camp" in str(x).lower() else "plain"}
                               for x in lines[:3]]}
    return {}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path != "/lines":
            self.send_error(404)
            return
        q = parse_qs(url.query)
        body = json.dumps(lines_for((q.get("system") or [""])[0].strip(),
                                    (q.get("character") or [""])[0].strip())).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"plugin listening on http://127.0.0.1:{PORT}/lines?system=Jita")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
```

## How to hand it over

When the plugin is written, give the pilot these steps, adjusted for their system:

1. **Save** the file, for example as `my_plugin.py`.
2. **Start it:** `python3 my_plugin.py` (Windows: `py my_plugin.py`). Leave that window open.
3. **Check it** by opening `http://127.0.0.1:8765/lines?system=Jita` in a browser. They should see
   JSON, not an error.
4. **List it** in `plugins.json` in the program's settings folder. Create the file if it is not
   there. If it already lists other plugins, add an entry to the list and keep theirs.

   | System | Folder |
   |---|---|
   | macOS | `~/.config/openeve/` |
   | Windows | `%APPDATA%\OpenEVE\` |

   ```json
   [
     { "name": "My notes", "lines": "http://127.0.0.1:8765/lines?system={system}&character={character}" }
   ]
   ```
5. **Restart the program.** Jump to a system the plugin knows about. The lines appear in the System
   panel, marked with a small arrow, under the public ones.

## If nothing shows

Work through these in order with the pilot:

| Check | How |
|---|---|
| The service is running | the browser check in step 3 still returns JSON |
| The answer is the right shape | top-level object, panel name as key, list of `{"text": ...}` |
| The lines are not empty | `text` must be a non-empty string |
| The address is allowed | `http` must be `127.0.0.1`, `localhost` or a private network address |
| `plugins.json` is valid | a list in square brackets, double quotes, no trailing commas |
| The program was restarted | it reads `plugins.json` when it starts |
| It answers in time | under 3 seconds; if not, cache and answer `{}` first |
| The pilot is attached | the HUD must be attached to that character, with the System panel shown |

## Before you finish

Tell the pilot plainly:

- what the plugin shows and where its information comes from;
- whether it contacts any outside service, which one, and what it sends there;
- that everything it returns stays on their computer and is never added to the public record.
