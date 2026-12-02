"""Which ships are in the Overview and the Directional Scanner, read off a picture of the client.

Only the Type column is read: a hull's name ("Revelation", "Loki"). The Name column, which holds
pilots' and ships' given names, is never matched and never kept. A window without a Type column
gives nothing."""
import difflib
import json
import os
import re
import time
from collections import Counter

from .. import platform as vision

with open(os.path.join(os.path.dirname(__file__), "ships.json"), encoding="utf-8") as _f:
    GROUPS = json.load(_f)                  # {"Titan": ["Avatar", ...], ...}: every hull, from EVE's public API
GROUP_OF = {name: group for group, names in GROUPS.items() for name in names}
_LOWER = {name.lower(): name for name in GROUP_OF}
_LONGEST_FIRST = sorted(_LOWER, key=len, reverse=True)
# What a pilot wants called out the moment it is on grid.
CAPITAL = ("Titan", "Supercarrier", "Carrier", "Dreadnought", "Lancer Dreadnought", "Force Auxiliary", "Capital Industrial Ship")
TITLES = {"overview": re.compile(r"^\W*overview\b", re.I), "dscan": re.compile(r"directional\s*scan", re.I)}
SIZE = {"overview": (1100, 900), "dscan": (700, 700)}        # how far right and down of its title a window is read (points)
_EDGE = " \t,;:.|-[](){}"
LAST = {}            # the first rows of each window as last read, for the debug log
WHOLE_EVERY = 30     # seconds between reads of a whole window; in between only its Type column is read
_STRIP = {}          # (window, where its title is, picture size) -> (when the whole was read, the column's strip, the window's rect)


def is_capital(name):
    return GROUP_OF.get(name) in CAPITAL


def match(text):
    """The hull a Type cell names, or None. The cell must START with the name: "Revelation",
    "Moros Navy Issue 13 km" (the distance ran into it), "Revelat" (the column cut it short, and
    one hull, with or without its special editions, starts so). A wreck ("Nyx Wreck") is not a ship."""
    t = re.sub(r"\s+", " ", text or "").strip(_EDGE).lower()
    if len(t) < 3:
        return None
    for low in _LONGEST_FIRST:
        if t.startswith(low) and (len(t) == len(low) or not t[len(low)].isalnum()):
            rest = t[len(low):].strip(_EDGE)
            if rest.startswith("wreck"):
                return None
            # "raven navy is" starts with "raven", but is the start of exactly one longer name
            longer = [n for n in _LOWER if n != low and rest and n.startswith(t)]
            return _LOWER[longer[0]] if len(longer) == 1 else _LOWER[low]
    if len(t) >= 5:                          # cut short by the column's width
        starts = [n for n in _LOWER if n.startswith(t)]
        base = min(starts, key=len) if starts else ""
        if starts and all(n.startswith(base) for n in starts):      # one hull, or one hull and its special editions
            return _LOWER[base]
    first = t.split(" ")[0]                  # one letter read wrongly ("Reve1ation")
    if len(first) >= 6 and " wreck" not in t:
        close = difflib.get_close_matches(first, [n for n in _LOWER if " " not in n and len(n) >= 6], n=2, cutoff=0.86)
        if len(close) == 1:
            return _LOWER[close[0]]
    return None


def locate(img, scale):
    """Where the titles of the Overview and the Directional Scanner are: {"overview": box, "dscan": box},
    each box (x, y, scale) or absent. One read of the whole window finds both."""
    found = {}
    for text, _b, segs in vision.read_lines(img, pieces=True):
        for seg, box in zip(text.split("\t"), segs):
            for key, title in TITLES.items():
                if key not in found and title.search(seg):
                    found[key] = (box[0] * img.width, box[1] * img.height, scale)
    return found


# What stands in a Type cell beside hulls: enough of these one under the other show where the column is.
_TYPE_WORDS = re.compile(r"^\W*(?:stargate\s*\(|celestial\s+beacon|sun\s+[A-Z]\d|planet\s*\(|asteroid\s+belt|moon\b|capsule\b)", re.I)
_HEADS = {"Type": r"[TI1l][yuvg]pe", "Name": "Name", "Distance": "Distance", "Corporation": "Corporation", "Alliance": "Alliance",
          "Velocity": "Velocity", "Tag": "Tag", "Size": "Size"}      # the readers give "Tupe" and "Iype" for "Type" at times


def _word_at(text, box, word):
    """The left edge (a fraction of the crop's width) of `word` inside one read piece, or None."""
    m = re.search(rf"(?<![A-Za-z])(?:{_HEADS.get(word, word)})(?![A-Za-z])", text, re.I)
    return None if not m else box[0] + box[2] * m.start() / max(1, len(text))


def columns(read):
    """Where the Type column starts and where the next column starts, from the header row:
    (row index, type_x, next_x) with next_x 1.0 when Type is the last column; or None."""
    for i, (text, _b, segs) in enumerate(read[:14]):
        pieces = list(zip(text.split("\t"), segs))
        heads = [(x, w) for seg, box in pieces for w in ("Type", "Name", "Distance", "Corporation", "Alliance", "Velocity", "Tag", "Size")
                 for x in [_word_at(seg, box, w)] if x is not None]
        tx = next((x for x, w in heads if w == "Type"), None)
        if tx is None or len(heads) < 2:
            continue
        later = sorted(x for x, w in heads if x > tx + 0.01)
        return i, tx, (later[0] if later else 1.0)
    return _by_content(read)


def _by_content(read):
    """The Type column found without its header (too faint to read, or scrolled under something):
    the place where two or more cells one under the other hold what only a Type cell holds, a hull
    or "Stargate (", "Celestial Beacon", "Sun K5". (first row index - 1, type_x, 1.0) or None."""
    starts = []                                  # (x, row index) of every piece that reads like a Type cell
    for i, (text, b, segs) in enumerate(read):
        for seg, sb in zip(text.split("\t"), segs):
            if _TYPE_WORDS.search(seg) or match(seg):
                starts.append((sb[0], i, 1.2 * b[3]))
    best = None
    for x, _i, tol in starts:
        same = [(x2, i2) for x2, i2, _t in starts if abs(x2 - x) <= tol]
        if len({i2 for _x, i2 in same}) >= 2 and (not best or len(same) > len(best)):
            best = same
    if not best:
        return None
    return min(i for _x, i in best) - 1, sum(x for x, _i in best) / len(best), 1.0


def read(img, box, key):
    """The hulls in one window's Type column: (Counter of names, rect, note). (None, None, "") when
    the window is no longer where it was. `note` says why nothing can be read ("no Type column")."""
    x, y, scale = box
    w, h = SIZE[key]
    x0, y0 = max(0, int(x - 16 * scale)), max(0, int(y - 6 * scale))
    # Once the column is known, only that strip of the window is read: a narrow picture, and one
    # that stays the same while the distances beside it tick over, so most looks need no reading at
    # all. The whole window is read again every WHOLE_EVERY seconds, to see that it is still there.
    memo = _STRIP.get((key, round(x), round(y), img.size))
    if memo and time.time() - memo[0] < WHOLE_EVERY:
        if memo[1] is None:                 # no Type column when last read whole: nothing to look at until the next whole read
            return Counter(), memo[2], "no Type column"
        seen, low = Counter(), memo[1][1]
        strip = img.crop(memo[1])
        for text, b, _segs in vision.read_lines(strip, min_height=0, pieces=True):
            name = match(text.split("\t")[0])
            if name:
                seen[name] += 1
                low = max(low, memo[1][1] + (b[1] + b[3]) * strip.height)
        rx, ry, rw, _rh = memo[2]
        return seen, (rx, ry, rw, max(low - ry, 0.05 * h * scale)), ""
    crop = img.crop((x0, y0, min(img.width, int(x + w * scale)), min(img.height, int(y + h * scale))))
    rows = vision.read_lines(crop, min_height=0, pieces=True)
    if not any(TITLES[key].search(seg) for t, _b, _s in rows[:4] for seg in t.split("\t")):
        return None, None, ""
    left = min(b[0] for _t, b, _s in rows); top = min(b[1] for _t, b, _s in rows); right = max(b[0] + b[2] for _t, b, _s in rows)
    rect = lambda low: (x0 + left * crop.width, y0 + top * crop.height, (right - left) * crop.width, (max(low, top + 0.05) - top) * crop.height)
    cols = columns(rows)
    LAST[key] = [t.replace("\t", " | ") for t, _b, _s in rows[:10]]
    if not cols:
        _STRIP[(key, round(x), round(y), img.size)] = (time.time(), None, rect(top))
        return Counter(), rect(top), "no Type column"
    head, tx, nx = cols
    seen, low = Counter(), rows[max(0, head)][1][1] + rows[max(0, head)][1][3]
    for text, b, segs in rows[head + 1:]:
        tol = 1.2 * b[3] * crop.height / max(1, crop.width)         # about one letter-height either way
        for seg, sb in zip(text.split("\t"), segs):
            cell = None
            if abs(sb[0] - tx) <= tol:                               # a piece that starts where the column does
                cell = seg
            elif sb[0] < tx < sb[0] + sb[2]:                         # the Name ran into the Type: start at the column's edge
                at = (tx - sb[0]) / sb[2] * len(seg)
                starts = [m.start() for m in re.finditer(r"(?<!\S)\S", seg) if abs(m.start() - at) <= 4]
                if starts:
                    cell = seg[min(starts, key=lambda s: abs(s - at)):]
            name = match(cell) if cell else None
            if name:
                seen[name] += 1
                low = max(low, b[1] + b[3])
                break
    under = rows[max(0, head)][1][1] + rows[max(0, head)][1][3]              # the header's lower edge
    sx0 = max(0, int(x0 + tx * crop.width - 6 * scale))
    sx1 = min(img.width, int(x0 + nx * crop.width - 4 * scale) if nx < 1.0 else int(sx0 + 280 * scale))
    if sx1 - sx0 > 40 * scale:
        whole = rect(low)
        _STRIP[(key, round(x), round(y), img.size)] = (time.time(), (sx0, int(y0 + under * crop.height), sx1, y0 + crop.height), whole)
    return seen, rect(low), ""
