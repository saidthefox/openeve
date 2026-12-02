"""Plugins: services the user runs themselves, asked directly over the user's own connection.

One file, plugins.json in the settings folder, lists them:

    [{"name": "My server", "lines": "http://192.168.1.10:8094/plugin/lines?system={system}&character={character}"}]

`lines` is an address the program asks when the pilot arrives in a system. {system}, {destination}
and {character} are filled in. The answer is short lines for the panels:

    {"system": [{"text": "2 kills last hour (493m)", "tone": "danger"}], "offices": [...]}

What comes back is shown in the panels on this computer and goes nowhere else: it is never put in a
report to the public record. The public record is never asked on a plugin's behalf.
"""
import ipaddress
import json
import os
from urllib.parse import quote, urlsplit

import requests

from . import paths

FILE = os.path.join(paths.CONFIG_DIR, "plugins.json")
TONES = ("plain", "good", "warn", "danger")
MAX_LINES = 3           # per panel, per plugin
MAX_TEXT = 80
TIMEOUT = 3             # seconds; a slower answer is dropped


def allowed(url):
    """https anywhere; plain http only to this computer or the local network."""
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    if u.scheme == "https":
        return bool(u.hostname)
    if u.scheme != "http" or not u.hostname:
        return False
    if u.hostname == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(u.hostname)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private


def load(path=None):
    """[{"name", "lines"}] for every usable entry of plugins.json; [] when there is no file."""
    try:
        with open(path or FILE, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for p in got if isinstance(got, list) else []:
        if isinstance(p, dict) and isinstance(p.get("lines"), str) and allowed(p["lines"]):
            out.append({"name": str(p.get("name") or "plugin")[:40], "lines": p["lines"]})
    return out


def fill(template, system="", destination="", character=""):
    for key, value in (("{system}", system), ("{destination}", destination), ("{character}", character)):
        template = template.replace(key, quote(str(value or ""), safe=""))
    return template


def clean(answer):
    """Only what the contract allows: {panel: up to MAX_LINES of {"text", "tone"}}, plain text."""
    out = {}
    for panel, lines in (answer.items() if isinstance(answer, dict) else []):
        if not isinstance(panel, str) or not panel.isalpha() or not isinstance(lines, list):
            continue
        kept = []
        for line in lines:
            text = line.get("text") if isinstance(line, dict) else None
            if not isinstance(text, str) or not text.strip():
                continue
            text = " ".join(text.split())[:MAX_TEXT]
            kept.append({"text": text, "tone": line.get("tone") if line.get("tone") in TONES else "plain"})
            if len(kept) == MAX_LINES:
                break
        if kept:
            out[panel.lower()] = kept
    return out


def ask(system, destination="", character="", plugins=None):
    """Every plugin's lines for this system, joined per panel. A plugin that is slow, down or answers
    something else adds nothing."""
    out = {}
    for p in load() if plugins is None else plugins:
        try:
            r = requests.get(fill(p["lines"], system, destination, character), timeout=TIMEOUT,
                             headers={"User-Agent": "openeve", "Accept": "application/json"})
            got = clean(r.json()) if r.status_code == 200 else {}
        except (requests.RequestException, ValueError):
            continue
        for panel, lines in got.items():
            out.setdefault(panel, []).extend(lines)
    return out
