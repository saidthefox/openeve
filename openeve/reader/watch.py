"""Keep an eye on each client's Selected Item window, Route box and system heading.

Every few seconds it pictures each client window (by itself, so a covered client still reads) and
reads three small patches of it. It reports through `emit`:
  {"kind": "timer", character, system, structure, planet, owner, type, ends}   a reinforced customs
        office or Upwell structure is selected ("Reinforced until 2026.11.24 01:47:38")
  {"kind": "dest", character, text}     the lines under "Route" changed (the server works out the system)
  {"kind": "here", character, system}   the system named at the top of the info panel
  {"kind": "front", character} / {"kind": "copied"}   which client is in front; something was copied
`where()` gives {character: system}, kept by the recorder.

Strict, because nobody checks it: a customs office's planet must be one of the system the character
is in, an Upwell structure's name must start with that system ("Ihakana - ..."), and two
reads in a row must agree."""
import difflib
import json
import os
import re
import time
from datetime import datetime, timezone

from PIL import Image, ImageFilter, ImageOps

from .. import config, paths
from .. import platform as vision
from . import hub, ships

EVERY = 3            # seconds between looks
QUICK = 0.75         # seconds between quick looks at the system heading alone, in between (a jump shows sooner)
COUNT_EVERY = 60     # seconds between counts of Local
RELOCATE = 30        # seconds before the Selected Item window is looked for again
ROMAN = ["I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII", "XIV", "XV",
         "XVI", "XVII", "XVIII", "XIX", "XX", "XXI", "XXII", "XXIII", "XXIV", "XXV"]
UNIT = re.compile(r"(\d+)\s*(days?|d|hours?|h|minutes?|mins?|m|seconds?|secs?|s)\b", re.I)
CLOCK = re.compile(r"\b(?:(\d+)\s*d\s*)?(\d{1,2}):(\d{2}):(\d{2})\b", re.I)
# "until 2026.11.27 04:59:27". A reader may drop a dot or a colon ("2026.1127 04:5927"): the digits decide.
UNTIL = re.compile(r"until\s*(\d{4})[.\-/ ]?(\d{2})[.\-/ ]?(\d{2})\s+(\d{2})[:. ]?(\d{2})[:. ]?(\d{2})(?!\d)", re.I)
DATE_ONLY = re.compile(r"until\s*(\d{4})[.\-/ ]?(\d{2})[.\-/ ]?(\d{2})(?!\d)", re.I)
CLOCK_END = re.compile(r"(?<!\d)(\d{2})[:. ]?(\d{2})[:. ]?(\d{2})\s*$")
PLANET = re.compile(r"\(\s*([^()]+?)\s+([IVXLl1|]+)\s*[()]")     # ")" or, on a named planet, " (Malloc))"
DEBUG = paths.DEBUG_WATCH


def duration(text):
    """Seconds in "1 day, 2 hours, 38 minutes and 46 seconds" / "2d 3h 4m 5s" / "02:38:46", or None."""
    m = CLOCK.search(text)
    if m:
        d, h, mi, s = (int(x or 0) for x in m.groups())
        return d * 86400 + h * 3600 + mi * 60 + s
    total, seen = 0, set()
    for n, unit in UNIT.findall(text):
        u = unit[0].lower()
        if u in seen:
            continue
        seen.add(u)
        total += int(n) * {"d": 86400, "h": 3600, "m": 60, "s": 1}[u]
    return total if seen and (seen & {"m", "s", "h"}) else None


def planet_of(text, system, planets):
    """"Otomainen II" when the text names a planet of this system in brackets, else None."""
    for name, numeral in PLANET.findall(text):
        numeral = numeral.replace("l", "I").replace("1", "I").replace("|", "I")
        if numeral in ROMAN[:planets] and difflib.SequenceMatcher(None, name.lower(), system.lower()).ratio() >= 0.8:
            return f"{system} {numeral}"
    return None


def upwell_of(text, system):
    """("Ihakana - Some Citadel", "armor") from the Selected Item text of a reinforced Upwell structure,
    or (None, None). The name runs from "<System> - " to the distance or the state."""
    m = re.search(rf"({re.escape(system)}\s*[-\u2013\u2014]\s*\S.*?)\s*(?:[\d.,]+\s*(?:km|m|AU)\b|(?:shield|armou?r|hull)\s*re[il1]nforced|re[il1]nforced)",
                  text, re.I)
    if not m:
        return None, None
    name = re.sub(r"\s+", " ", m.group(1)).strip(" .\u2026")
    name = re.sub(r"^(.+?)\s*[-\u2013\u2014]\s*", lambda x: f"{system} - ", name, count=1)
    k = re.search(r"(shield|armou?r|hull)\s*re[il1]nforced", text, re.I)
    kind = {"s": "shield", "a": "armor", "h": "hull"}[k.group(1)[0].lower()] if k else "other"
    return (name if len(name) > len(system) + 5 else None), kind


def selected_item(img, box):
    """Text of the Selected Item window and where it is: (lines, (x, y, w, h) in picture pixels or
    None). `box` is where its title was found last, in image pixels."""
    x, y, scale = box
    x0, y0 = max(0, int(x - 12 * scale)), max(0, int(y - 8 * scale))
    crop = img.crop((x0, y0, min(img.width, int(x + 460 * scale)), min(img.height, int(y + 150 * scale))))
    read = vision.read_lines(crop)
    if not read:
        return [], None
    l = min(b[0] for _, b in read); t = min(b[1] for _, b in read)
    r = max(b[0] + b[2] for _, b in read); d = max(b[1] + b[3] for _, b in read)
    LOOK.update(crop=crop, read=read)
    return [t_ for t_, _ in read], (x0 + l * crop.width, y0 + t * crop.height, (r - l) * crop.width, (d - t) * crop.height)


# How the line is prepared for the second read: (enlarge, stretch sideways, soften). Measured on a
# Windows build machine over ten text sizes (tests/probe_reader.py): stretching the line sideways is
# what gets the clock time read (9 of 10 for the first entry, 4 of 10 unstretched).
TREATMENTS = ((2, 1.4, True), (1.5, 1.4, True), (3, 1.4, True), (2, 1, False), (2.5, 1.4, True), (1, 1.4, True), (2, 1.8, True))
LOOK = {}            # the last Selected Item patch and what was read in it, for clock_after_date


def clock_after_date(tail):
    """The Windows reader often returns "Reinforced until 2026.11.27" and nothing for the clock time
    after it. When a date came without its time, that one line is read again by itself at several
    sizes; the first read that ends in a clock time gives (year, month, day, h, m, s) as strings."""
    d = DATE_ONLY.search(tail)
    crop, read = LOOK.get("crop"), LOOK.get("read") or []
    row = next((b for t, b in read if DATE_ONLY.search(t)), None)
    if not d or crop is None or not row:
        return None
    pad = row[3] * 0.6
    y0, y1 = max(0, int((row[1] - pad) * crop.height)), min(crop.height, int((row[1] + row[3] + pad) * crop.height))
    for left in (0, int((row[0] + row[2] * 0.45) * crop.width)):        # the whole line, then its right half
        band = crop.crop((left, y0, crop.width, y1))
        for grow, stretch, soft in TREATMENTS:
            pic = band.resize((max(1, int(band.width * grow * stretch)), max(1, int(band.height * grow))), Image.LANCZOS)
            if soft:
                pic = pic.filter(ImageFilter.GaussianBlur(0.8))
            pic = ImageOps.expand(pic, border=int(pic.height * 0.5), fill=pic.getpixel((0, 0)))
            try:
                text = " ".join(t.replace("\t", " ") for t, _ in vision.read_lines(pic, min_height=0))
            except Exception:
                return None
            m = UNTIL.search(text)
            if m:
                return m.groups()
            m = CLOCK_END.search(text.strip())
            if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 and int(m.group(3)) < 60:
                return (*d.groups(), *m.groups())
    return None


def locate(img, scale):
    for text, (bx, by, bw, bh) in vision.read_lines(img):
        for seg in text.split("\t"):
            if re.search(r"selected\s*item", seg, re.I):
                # a joined row starts at its left-most piece; the title is the piece itself
                off = text.find(seg) / max(1, len(text))
                return (bx + bw * off) * img.width, by * img.height, scale
    return None


def locate_route(img, scale):
    """Where the info panel's "Route" heading is (top-left quarter of the client), or None."""
    for text, (bx, by, bw, bh) in vision.read_lines(img.crop((0, 0, img.width // 2, img.height // 2))):
        for seg in text.split("\t"):
            if re.fullmatch(r"\W*(?:[A-Z]\s+)?Route(?:\s+\d+\s*Jumps?)?\W*", seg.strip()):   # its "A" icon reads as a letter
                off = text.find(seg) / max(1, len(text))
                return (bx + bw * off) * (img.width // 2), by * (img.height // 2), scale
    return None


RAW = {}
# A system line of the Route box: "Keba 0.5 < Maal < Aridia" (system, security, constellation, region).
# The security is small and coloured and now and then misreads ("9.3" for a red 0.3) or drops out, so a
# line counts with any one-decimal number before a "<", or with the two "<" alone.
SEP = r"[<\u2039\u00ab\u3008]"
SYSLINE = re.compile(rf"^\W*(\S.*?)\s+-?\d{{1,2}}[.,]\d\s*{SEP}\s*\S|^\W*[A-Z0-9][\w' -]{{1,30}}?\s*{SEP}\s*\w[\w' -]*{SEP}\s*\w")


def route_text(img, box):
    """What the Route box says, and where: (text, rects). Text is "No Destination", or its last system
    line, which is the destination ("Route 31 Jumps" / the next system / the coloured jump markers /
    the destination); None when the heading is not where it was; "" when nothing under it could be
    read. Rects are [(what, (x, y, w, h))] in picture pixels: "route" (the heading) and "dest"."""
    x, y, scale = box
    x0, y0 = max(0, int(x - 40 * scale)), max(0, int(y - 4 * scale))
    crop = img.crop((x0, y0, min(img.width, int(x + 420 * scale)), min(img.height, int(y + 260 * scale))))
    read = [(t.replace("\t", " ").strip(), (x0 + b[0] * crop.width, y0 + b[1] * crop.height, b[2] * crop.width, b[3] * crop.height))
            for t, b in vision.read_lines(crop)]
    lines = [t for t, _ in read]
    RAW["lines"] = lines
    at = next((i for i, t in enumerate(lines) if re.search(r"\bRoute\b", t)), None)
    if at is None:
        return None, []
    rects = [("route", read[at][1])]
    under = read[at + 1:]
    if under and re.search(r"no\s*destination", under[0][0], re.I):
        return "No Destination", rects + [("dest", under[0][1])]
    # The next system and the destination are the first two system lines under the heading. Stray text
    # of the scene behind may sit between them, so lines that are not system lines are stepped over.
    names = [(t, b) for t, b in under[:6] if SYSLINE.match(t)][:2]
    m = re.search(r"(\d+)\s*Jumps?", lines[at])
    n = int(m.group(1)) if m else None
    # Two system lines are on show (next, destination). With only one read, the destination line was
    # missed (text of the scene behind it runs through) and what is left is the next system: say nothing.
    if len(names) < 2 and n != 1:
        return "", rects
    rects.append(("dest", names[-1][1]))
    return (f"{names[-1][0]} | {n} Jumps" if n else names[-1][0]), rects


def here_text(img, box, names):
    """The system the client is in, read off the info panel: its heading line ("Tama 0.3 < Isoma <
    The Citadel") sits above the Route box. Returns (system name or None, rect or None). `names` maps
    lower-case system names to their proper spelling; a read that is not a system is no answer.

    The panel's lines move up and down as its location block grows and shrinks, so the Route heading
    is found again in this same read, and only lines ABOVE it count. Without that, when the heading
    had moved up, the first line under it (the NEXT system of the route) was taken for where the
    pilot is, and the HUD jumped a system ahead and back."""
    x, y, scale = box
    x0, y0 = max(0, int(x - 40 * scale)), max(0, int(y - 190 * scale))
    crop = img.crop((x0, y0, min(img.width, int(x + 420 * scale)), min(img.height, int(y + 70 * scale))))
    read = [(t.replace("\t", " ").strip(), b) for t, b in vision.read_lines(crop)]
    heading = next((b[1] for t, b in read if re.search(r"\bRoute\b", t) and not SYSLINE.match(t)), None)
    if heading is None:
        return None, None                    # cannot tell which lines are above the route: no answer
    for t, b in read:
        if b[1] >= heading:
            break
        m = re.match(rf"^\W*([A-Za-z0-9][\w' -]{{1,30}}?)\s+-?\d{{1,2}}[.,]\d", t) or re.match(rf"^\W*([A-Za-z0-9][\w' -]{{1,30}}?)\s*\W*{SEP}", t)
        if not m:
            continue
        got = m.group(1).strip().lower()
        hit = names.get(got) or next(iter(names[n] for n in difflib.get_close_matches(got, names, 1, 0.88)), None)
        if hit:
            return hit, (x0 + b[0] * crop.width, y0 + b[1] * crop.height, b[2] * crop.width, b[3] * crop.height)
    return None, None


HOLE = re.compile(r"\bWormhole\s+([A-Za-z]\d{3})\b")
LOCAL = re.compile(r"\bLoca[l1I]\s*[\[(]\s*(\d{1,4})\s*[\])]")
# Alone in a system the tab carries no number: "Local" and then straight the next tab's name.
LOCAL_ALONE = re.compile(r"^\W*Loca[l1I]\s+(?:Alliance|Corp|Fleet|[A-Za-z][\w' -]{1,24}\s*[\[(]\s*\d)")


def local_count(img):
    """How many pilots are in Local, off the chat window's tab ("Local [13]"), and where that is:
    (count, rect in picture pixels) or (None, None). The tab shows the count whichever channel is open."""
    for text, (bx, by, bw, bh), segs in vision.read_lines(img, pieces=True):
        for seg, box in zip(text.split("\t"), segs):
            m = LOCAL.search(seg)
            if m or LOCAL_ALONE.search(seg):
                return int(m.group(1)) if m else 1, (box[0] * img.width, box[1] * img.height, box[2] * img.width, box[3] * img.height)
    return None, None


SIG_ROW = re.compile(r"(\d[\d.,]*)\s*(AU|km|m)\b\W*([A-Za-z0-9]{3})\s*[-\u2013\u2014]\s*([0-9OoIlSB]{3})\b(.*)$")
# The signal at the end of a row reads "100.0%", but also "100,0 %", "100 0%" or just "100".
SIGNAL = re.compile(r"(\d{1,3})(?:\s*[.,]?\s*\d)?\s*%?\s*$")
JUNK = " \t,;:.|-"
SIG_GROUPS = ("Wormhole", "Data Site", "Relic Site", "Gas Site", "Combat Site", "Ore Site", "Ice Belt")
_TO_LETTER = str.maketrans("015826", "OISBZG")
_TO_DIGIT = str.maketrans("OoIlSB", "001158")
_METRES = {"au": 149_597_870_700.0, "km": 1000.0, "m": 1.0}


INFO_TITLE = re.compile(r"wormhole\s*[:;.]?\s*information", re.I)
_SIZES = (("very large", "xlarge"), ("capital", "capital"), ("large", "large"), ("medium", "medium"), ("small", "small"))


def locate_info(img, scale):
    """Where a wormhole's Show Info window ("Wormhole: Information") is, or None."""
    for text, (bx, by, bw, bh), segs in vision.read_lines(img, pieces=True):
        for seg, box in zip(text.split("\t"), segs):
            m = INFO_TITLE.search(seg)
            if m:
                return (box[0] + box[2] * m.start() / max(1, len(seg))) * img.width, box[1] * img.height, scale
    return None


def hole_info(img, box):
    """What a wormhole's Show Info window says: ({code, dest, size, life, mass}, rect), or (None, None)
    when the window is gone. The window reads:
        Wormhole P060
        Destination: Class 1-3 wormhole systems
        Maximum Ship Size: Medium
        Reliable Lifetime: Less than 1 day remaining
        Mass Stability: More than 50% remaining
    life = hours it has left AT MOST when the text says "less than" (None for "more than");
    mass = "stable" (more than half left), "reduced" (less than half), "critical" (less than a tenth)."""
    x, y, scale = box
    x0, y0 = max(0, int(x - 60 * scale)), max(0, int(y - 10 * scale))
    crop = img.crop((x0, y0, min(img.width, int(x + 440 * scale)), min(img.height, int(y + 380 * scale))))
    read = [(t.replace("\t", " ").strip(), b) for t, b in vision.read_lines(crop, min_height=0)]
    if not any(INFO_TITLE.search(t) for t, _ in read[:4]):
        return None, None
    text = "\n".join(t for t, _ in read)
    out = {"code": "", "dest": "", "size": "", "life": None, "mass": ""}
    m = re.search(r"^\W*Wormhole\s+([A-Za-z]\d{3})\b", text, re.M)
    if m:
        out["code"] = m.group(1).upper()
    m = re.search(r"Destination\s*[:;.]?\s*(.+)", text, re.I)
    if m:
        out["dest"] = m.group(1).strip()[:60]
    m = re.search(r"Maximum\s*Ship\s*Size\s*[:;.]?\s*(.+)", text, re.I)
    if m:
        out["size"] = next((code for word, code in _SIZES if word in m.group(1).lower()), "")
    m = re.search(r"Lifetime\s*[:;.]?\s*(More|Less)\s*than\s*(\d+)\s*(day|hour)", text, re.I)
    if m and m.group(1).lower() == "less":
        out["life"] = int(m.group(2)) * (24 if m.group(3).lower() == "day" else 1)
    out["life_text"] = (re.search(r"Lifetime\s*[:;.]?\s*(.+)", text, re.I) or [None, ""])[1].strip()[:60]
    m = re.search(r"Stability\s*[:;.]?\s*(More|Less)\s*than\s*(\d+)\s*%", text, re.I)
    if m:
        n = int(m.group(2))
        out["mass"] = "stable" if m.group(1).lower() == "more" else "critical" if n <= 10 else "reduced"
    if not (out["dest"] or out["size"] or out["mass"] or out["life_text"]):
        return None, None                   # the title alone: another tab of the window, or still drawing
    l = min(b[0] for _, b in read); t0 = min(b[1] for _, b in read)
    r = max(b[0] + b[2] for _, b in read); d = max(b[1] + b[3] for _, b in read)
    return out, (x0 + l * crop.width, y0 + t0 * crop.height, (r - l) * crop.width, (d - t0) * crop.height)


LOOKED = {}          # about the last Probe Scanner read: {"by_id": the header showed the sort arrow beside ID,
                     # "gaps": [i, ...] where a row may stand unread between row i and row i + 1}


def row_gaps(rows):
    """Between which rows of a list another row may stand unread. `rows` = [(middle, height)] from
    the top down; the answer lists i where rows i and i + 1 are further apart than neighbours are.
    A row the reader could not make out (highlighted, half drawn, a bar behind it) leaves its place
    empty: whatever belongs there is hidden, not gone."""
    steps = [b[0] - a[0] for a, b in zip(rows, rows[1:])]
    if not steps:
        return []
    pitch = min((d for d in steps if d > 0), default=0)
    tall = sorted(h for _, h in rows)[len(rows) // 2]
    return [i for i, d in enumerate(steps) if d <= 0 or d > 1.5 * pitch or d > 2.75 * tall]


def locate_scanner(img, scale):
    """Where the Probe Scanner window's title is, or None."""
    for text, (bx, by, bw, bh), segs in vision.read_lines(img, pieces=True):
        for seg, box in zip(text.split("\t"), segs):
            if re.search(r"probe\s*scanner", seg, re.I):
                return box[0] * img.width, box[1] * img.height, scale
    return None


def _number(text):
    """"2,444" / "5.85" / "154,683" as a number: a comma or dot followed by exactly three digits
    groups thousands, anything else is the decimal point."""
    t = re.sub(r"[.,](?=\d{3}(?:\D|$))", "", text).replace(",", ".")
    try:
        return float(t)
    except ValueError:
        return None


def scan_results(img, box):
    """The rows of the Probe Scanner window: ([{id, group, metres}], rect) or (None, None) when the
    window is no longer where it was. A row reads "2,444 m  YCT-800  Unstable Wormhole  Wormhole  100.0%"."""
    x, y, scale = box
    x0, y0 = max(0, int(x - 16 * scale)), max(0, int(y - 6 * scale))
    crop = img.crop((x0, y0, min(img.width, int(x + 540 * scale)), min(img.height, int(y + 560 * scale))))
    read = vision.read_lines(crop, min_height=0)
    if not any(re.search(r"probe\s*scanner", t, re.I) for t, _ in read[:4]):
        return None, None
    out, low, at = [], 0.0, []
    # The little arrow beside "ID" in the header says the list is sorted by id.
    LOOKED["by_id"] = any(re.search(r"\bID\s*[\^\u25b2\u25b3\u25b4\u25bc\u25bd\u2303A]\s+Name\b", t.replace("\t", " ")) for t, _ in read[:6])
    for t, b in read:
        m = SIG_ROW.search(t.replace("\t", " "))
        if not m:
            continue
        n, unit = _number(m.group(1)), m.group(2).lower()
        sig = m.group(3).upper().translate(_TO_LETTER) + "-" + m.group(4).translate(_TO_DIGIT)
        if n is None or not re.fullmatch(r"[A-Z]{3}-\d{3}", sig):
            continue
        rest = m.group(5)
        group = next((g for g in SIG_GROUPS if re.search(g.split()[0] + r"\s*(?:site)?\s*\d{1,3}[.,]\d\s*%|" + g.replace(" ", r"\s*") , rest, re.I)), "")
        if not group:                   # the Group column cut short by its width: "Bandit Nebula  Gas Si  100.0%"
            before = re.sub(SIGNAL, "", rest.strip()).strip(JUNK).lower()
            group = next((g for g in SIG_GROUPS for n in range(len(g) - 1, 4, -1) if before.endswith(" " + g[:n].lower())), "")
        # The site's name, known once it is scanned down ("Unstable Wormhole", "Central Guristas
        # Sparking Transmitter"): what stands between the id and the group. Unscanned it reads
        # "Cosmic Signature", which says nothing.
        pct = SIGNAL.search(rest.strip())
        name = (rest.strip()[:pct.start()] if pct else rest).strip(JUNK)
        if group:
            # the Group column may be cut short by its width ("Gas Si"): drop what is left of it
            words = name.split()
            for k in range(min(3, len(words)), 0, -1):
                tail = " ".join(words[-k:]).lower().strip(JUNK)
                if len(tail) >= 3 and group.lower().startswith(tail):
                    name = " ".join(words[:-k]).strip(JUNK)
                    break
        # A name only counts from a fully scanned row. Before that the Name column shows "Cosmic
        # Signature" or just repeats the group, which is not what the site is called.
        if (not group or not pct or int(pct.group(1)) < 100 or name.lower() == group.lower()
                or re.fullmatch(r"cosmic\s*signature", name, re.I)):
            name = ""
        out.append({"id": sig, "group": group, "name": name[:60], "metres": n * _METRES[unit]})
        at.append((b[1] + b[3] / 2, b[3]))
        low = max(low, b[1] + b[3])
    LOOKED["gaps"] = row_gaps(at)
    l = min(b[0] for _, b in read); t0 = min(b[1] for _, b in read); r = max(b[0] + b[2] for _, b in read)
    return out, (x0 + l * crop.width, y0 + t0 * crop.height, (r - l) * crop.width, (max(low, t0 + 0.05) - t0) * crop.height)


def write_boxes(path, shown):
    """Tell the HUD app what is being looked at, for its highlight boxes: {character: [{label, state, r}]},
    r = [x, y, w, h] as fractions of the client window. state: ok (read), unsure (seen, not read), watch."""
    try:
        with open(path + ".tmp", "w") as f:
            json.dump({"at": time.time(), "boxes": shown}, f)
        os.replace(path + ".tmp", path)
    except OSError:
        pass


def main(where, emit, stop):
    """Runs until `stop` (a threading.Event) is set. `where()` -> {character: system}; `emit(dict)`."""
    systems = None
    for wait in (0, 3, 6, 12, 24):       # right after the program starts the network may not be allowed yet (macOS)
        if stop.wait(wait):
            return
        try:
            systems = {s["name"]: s for s in hub.systems()}
            break
        except Exception:
            if wait == 24:
                raise
    front = clip = None
    odd = set()
    boxes, last, picked = {}, {}, {}         # per window id / per (character, planet) / the timer reported for what a character has selected
    names = {n.lower(): n for n in systems}
    iboxes, ilast, isaid = {}, {}, {}        # a wormhole's info window per client / last read / last said, per character
    sboxes, slast = {}, {}                   # the Probe Scanner window per client / the ids read last, per character
    hsel, hsaid = {}, {}                     # the wormhole a character has selected / when that was last said
    clast = {}                               # window id -> (system, count) read last
    counted = {}                             # window id -> when Local was last counted
    hlast, htold = {}, {}                    # the system read off the screen: (name, reads in a row) / when last told
    rboxes, rlast, rsent = {}, {}, {}        # the Route box: where it is / last read / last told, per character
    kboxes, klast, ksaid = {}, {}, {}        # the Overview and Directional Scanner per client / hulls read last / last told
    box_file = paths.BOXES_WATCH
    tallied = time.time()
    beat, shown_before = 0, {}

    def read_here(who, here, system, at):
        """A system name read off a client's screen. Said when two reads in a row agree and it is news,
        and again every half minute as a reminder (the recorder trusts the screen only while it hears from it)."""
        seen = hlast.get(who)
        hlast[who] = (here, seen[1] + 1 if seen and seen[0] == here else 1)
        told = htold.get(who)
        news = here != system and (not told or told[0] != here or at - told[1] > 5)     # not twice while the recorder catches up
        if hlast[who][1] >= 2 and (news or not told or at - told[1] > 30):
            htold[who] = (here, at)
            emit({"kind": "here", "character": who, "system": here})

    def quick_look():
        """Only the system heading, where the Route box was last found: one small read. Of the client in
        front when one is (that is the one being flown); of every client when none is."""
        here_now = where()
        wins = vision.eve_windows()
        flown = front if any(w["title"] == "EVE - " + str(front) for w in wins) else None
        for win in wins:
            who = win["title"][6:] if win["title"].startswith("EVE - ") else ""
            if flown and who != flown:
                continue
            system, rbox = here_now.get(who) or "", rboxes.get(win["id"])
            if not who or not system or not rbox or not rbox[0]:
                continue
            img, _how = vision.grab_window(win)
            if img is None:
                continue
            here, _r = here_text(img, rbox[0], names)
            if here:
                read_here(who, here, system, time.time())

    while not stop.is_set():
        started = time.time()
        shown = {}
        opt = config.options()                # what the HUD's menu has switched on
        here_now = where()
        count = vision.clipboard_count()
        if count != clip:                     # something was copied, even the same text as before
            if clip is not None:
                emit({"kind": "copied"})
            clip = count
        now_front = vision.front_character()
        if now_front != front:                # the recorder credits what is copied to this character
            front = now_front
            emit({"kind": "front", "character": front})
        beat += 1
        wins = vision.eve_windows()
        flown = front if any(w["title"] == "EVE - " + str(front) for w in wins) else None
        for win in wins:
            who = win["title"][6:] if win["title"].startswith("EVE - ") else ""
            system = here_now.get(who) or ""
            s = systems.get(system)
            if not who or not system:
                continue
            if flown and who != flown and beat % 2:
                if who in shown_before:       # a client in the background is looked at every other time
                    shown[who] = shown_before[who]
                continue
            img, how = vision.grab_window(win)
            if img is None:
                continue
            scale = img.width / max(1, win["bounds"]["width"])
            mine = shown.setdefault(who, [])

            def show(label, state, r):
                mine.append({"label": label, "state": state,
                             "r": [r[0] / img.width, r[1] / img.height, r[2] / img.width, r[3] / img.height]})

            rbox = rboxes.get(win["id"])
            if not opt.get("route", True):
                rbox = (None, started)
            elif not rbox or started - rbox[1] > RELOCATE:
                rboxes[win["id"]] = rbox = (locate_route(img, scale), started)
            if rbox[0]:
                route, rects = route_text(img, rbox[0])
                for what, r in rects:
                    if what == "route":
                        show("route" if route else "route: cannot read the destination", "watch" if route else "unsure", r)
                    else:
                        show("destination" if route != "No Destination" else "no destination", "ok", r)
                # Where the client is, off the same panel: the chat log says so too, but up to half a
                # minute late, and a pilot on the move is then shown one system behind.
                here, hr = here_text(img, rbox[0], names)
                if here:
                    show(f"here: {here}", "ok", hr)
                    read_here(who, here, system, started)
                if os.path.exists(DEBUG):
                    emit({"kind": "debug", "character": who, "text": f"route: {route} | raw: {RAW.get('lines')}"})
                if route is None:
                    rboxes.pop(win["id"], None)         # the heading moved: look for it again
                elif route and route == rlast.get(who) and route != rsent.get(who):
                    rsent[who] = route                  # read twice the same, and news
                    emit({"kind": "dest", "character": who, "text": route[:300]})
                rlast[who] = route
            # Pilots in Local, once a minute (it means reading the whole window, which is the slow part).
            # Not in wormhole space: Local there lists only who has spoken.
            if opt.get("pilots", True) and s and s.get("sec_class") != "wh" and started - counted.get(win["id"], 0) > COUNT_EVERY:
                counted[win["id"]] = started
                n, where_ = local_count(img)
                if os.path.exists(DEBUG):
                    near = [t for t, _ in vision.read_lines(img) if re.search(r"oca|corp|alliance", t, re.I)][:6]
                    emit({"kind": "debug", "character": who, "text": f"local count: {n} | lines: {near}"})
                if n is not None:
                    show(f"local: {n}", "ok", where_)
                    if clast.get(win["id"]) == (system, n):       # read twice the same: said
                        emit({"kind": "local_count", "character": who, "system": system, "count": n})
                    else:                                         # look again on the next beat to make sure
                        counted[win["id"]] = started - COUNT_EVERY
                    clast[win["id"]] = (system, n)
            # The Probe Scanner window, when it is open: every signature with its distance. Looked for
            # every so often (that means reading the whole window); once found, read on every beat.
            if opt.get("wormholes", True):
                sbox = sboxes.get(win["id"])
                if not sbox or (not sbox[0] and started - sbox[1] > RELOCATE):
                    sboxes[win["id"]] = sbox = (locate_scanner(img, scale), started)
                if sbox[0]:
                    sigs, where_ = scan_results(img, sbox[0])
                    if sigs is None:
                        sboxes.pop(win["id"], None)             # closed or moved: look for it again
                    else:
                        show(f"probe scanner: {len(sigs)} signatures", "watch", where_)
                        # an id counts when two reads in a row have it: one misread letter makes a new id
                        was = slast.get(who) or {}
                        slast[who] = {x["id"]: x for x in sigs}
                        sure = [x for x in sigs if x["id"] in was]
                        if sure:
                            # `listed`: every id on show in this read, in the order shown (the
                            # recorder works out from it which known signatures are gone)
                            emit({"kind": "scan", "character": who, "system": system, "sigs": sure,
                                  "listed": [x["id"] for x in sigs], "by_id": bool(LOOKED.get("by_id")),
                                  "gaps": list(LOOKED.get("gaps") or [])})
            # A wormhole's Show Info window, while it is open: where it leads, what fits, how long it
            # has, how much mass. Looked for often in wormhole space and right after a hole was
            # selected (the window is only up for a moment), seldom otherwise.
            if opt.get("wormholes", True):
                often = (s and s.get("sec_class") == "wh") or started - hsaid.get(who, 0) < 120
                ibox = iboxes.get(win["id"])
                if not ibox or (not ibox[0] and started - ibox[1] > (6 if often else RELOCATE)):
                    iboxes[win["id"]] = ibox = (locate_info(img, scale), started)
                if ibox[0]:
                    info, where_ = hole_info(img, ibox[0])
                    if info is None:
                        iboxes.pop(win["id"], None)
                    else:
                        show(f"wormhole info: {info['code'] or '?'} {info['mass']}", "ok", where_)
                        key = json.dumps(info, sort_keys=True)
                        if ilast.get(who) == key and isaid.get(who) != (system, key):     # read twice the same, and news
                            isaid[who] = (system, key)
                            emit({"kind": "hole_info", "character": who, "system": system, **info})
                        ilast[who] = key
            # Ships: the Type column of the Overview and of the Directional Scanner, when they are open.
            # Hull names only; the Name column is not read. Said when two reads in a row agree, on a
            # change, and again every so often (the recorder forgets a list it stops hearing about).
            if opt.get("ships", True):
                kbox = kboxes.get(win["id"])
                if not kbox or (len(kbox[0]) < len(ships.TITLES) and started - kbox[1] > RELOCATE):
                    kboxes[win["id"]] = kbox = (ships.locate(img, scale), started)
                for key in list(kbox[0]):
                    seen, where_, note = ships.read(img, kbox[0][key], key)
                    if seen is None:
                        kbox[0].pop(key)                        # closed or moved: looked for again on the next beat
                        kboxes[win["id"]] = (kbox[0], 0)
                        continue
                    if note and os.path.exists(DEBUG):          # what the window read as, to see why nothing could be made of it
                        emit({"kind": "debug", "character": who, "text": f"{key}: {note} | " + " / ".join(ships.LAST.get(key) or [])})
                    caps = sum(n for name, n in seen.items() if ships.is_capital(name))
                    show(f"{key}: {note}" if note else f"{key}: {sum(seen.values())} ships" + (f", {caps} capital" if caps else ""),
                         "unsure" if note else "ok" if seen else "watch", where_)
                    now_, was = dict(seen), klast.get((who, key))
                    klast[(who, key)] = now_
                    said = ksaid.get((who, key))
                    if was == now_ and (not said or said[0] != (system, now_, note) or started - said[1] > 20):
                        ksaid[(who, key)] = ((system, now_, note), started)
                        emit({"kind": "ships", "character": who, "system": system, "source": key, "ships": now_, "note": note})
            if not opt.get("timers", True):
                continue
            box = boxes.get(win["id"])
            if not box or started - box[1] > RELOCATE:
                found = locate(img, scale)
                boxes[win["id"]] = box = (found, started)
            if not box[0]:
                continue
            lines, area = selected_item(img, box[0])
            text = " ".join(lines)
            mark = {"label": "selected item", "state": "watch"}
            if area:
                mine.append(mark)
                mark["r"] = [area[0] / img.width, area[1] / img.height, area[2] / img.width, area[3] / img.height]
            if os.path.exists(DEBUG):
                emit({"kind": "debug", "character": who, "text": text[:400]})
            # A wormhole is selected ("Wormhole B274"): said once per selection. If the pilot is in
            # another system moments later, they went through it, and the recorder reports the connection.
            wh = HOLE.search(text)
            if wh and opt.get("wormholes", True):
                mark.update(label=f"wormhole {wh.group(1).upper()}", state="ok")
                if hsel.get(who) != (system, wh.group(1).upper()) or started - hsaid.get(who, 0) > 20:
                    hsel[who], hsaid[who] = (system, wh.group(1).upper()), started
                    emit({"kind": "hole", "character": who, "system": system, "code": wh.group(1).upper()})
            if not re.search(r"re[il1]nforced", text, re.I):
                picked.pop(who, None)         # nothing reinforced is selected: the next one is a fresh look
                continue
            mark.update(label="reinforced: cannot read it yet", state="unsure")
            tail = re.split(r"re[il1]nforced", text, 1, flags=re.I)[-1]
            m = UNTIL.search(tail)
            when = m.groups() if m else clock_after_date(tail)
            if when:                          # "Reinforced until 2026.11.24 01:47:38": EVE's own exact time (UTC)
                try:
                    ends = datetime(*map(int, when), tzinfo=timezone.utc).timestamp()
                except ValueError:
                    continue
            else:                             # a countdown: less exact, worked out from now
                left = duration(tail)
                ends = started + left if left else None
            if not ends or not 0 < ends - started < 8 * 86400:
                continue
            planet = planet_of(text, s["name"], s["planets"]) if s and s["planets"] else None
            if planet:                        # (a skyhook stands where the planet's office would, and has timers too)
                name, kind = f"{planet} {'Skyhook' if re.search(r'sk[yu]hook', text, re.I) else 'POCO'}", "poco"
            elif re.search(r"customs\s*office|orbital\s*sk[yu]hook", text, re.I):
                continue                      # an office whose planet did not read: not worth a guess
            else:                             # an Upwell structure: always named "<System> - <its name>"
                name, kind = upwell_of(text, system)
                if not name:
                    if text not in odd:       # say once what could not be made sense of
                        odd.add(text)
                        emit({"kind": "debug", "character": who, "text": "reinforced, no name: " + text[:300]})
                    continue
            mark.update(label=f"timer: {name} {datetime.fromtimestamp(ends, timezone.utc):%H:%M:%S}", state="ok")
            prev = last.get((who, name))
            last[(who, name)] = (ends, started)
            if not prev or started - prev[1] > 15 or abs(prev[0] - ends) > 5:
                continue                      # wait for a second read that agrees
            at = datetime.fromtimestamp((prev[0] + ends) / 2, timezone.utc).replace(microsecond=0)
            # One report per look: selecting the structure again later reports it again, and the hub
            # counts the looks, which is how a wrong read loses to the right one.
            if picked.get(who) == (name, int(at.timestamp() // 120)):
                continue
            picked[who] = (name, int(at.timestamp() // 120))
            owner = re.search(r"\[\s*([^\[\]]{2,60}?)\s*\]", text)
            emit({"kind": "timer", "character": who, "system": system, "planet": planet or "",
                              "structure": name, "type": kind, "owner": owner.group(1) if owner else "",
                              "ends": at.strftime("%Y-%m-%dT%H:%M:%SZ")})
        if started - tallied > 120:             # every two minutes: how many pictures were read and how many remembered
            tallied = started
            from ..platform import common
            sizes = sorted(common.COUNT.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))
            emit({"kind": "debug", "character": "", "text": "reads (remembered/read by picture size): "
                  + ", ".join(f"{w}x{h} {a}/{b}" for (w, h), (a, b) in sizes[:8])
                  + f" | all {sum(v[0] for v in common.COUNT.values())}/{sum(v[1] for v in common.COUNT.values())}"})
            common.COUNT.clear()
        write_boxes(box_file, shown)
        shown_before = shown
        # Until the next full look: quick looks at the heading. A look that ran long leaves no time for them.
        looked = False
        while True:
            left = started + EVERY - time.time()
            if left <= QUICK or not opt.get("route", True):
                stop.wait(max(0.05 if looked else 0.5, left))
                break
            if stop.wait(QUICK):
                break
            looked = True
            try:
                quick_look()
            except Exception:
                break                           # the full look reports what is wrong; do not die here

