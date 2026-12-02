"""What every operating system's backend shares: turning a text reader's scattered pieces into screen
rows, and choosing which client window to read."""
import time
import zlib

from PIL import Image, ImageChops

EVE_TITLE = "EVE - "          # a logged-in client's window is titled "EVE - <character>"


def upscale(img, min_height=900):
    """Small pictures are enlarged first: small UI text reads badly."""
    if img.height < min_height:
        f = 2 if img.height * 2 >= min_height else 3
        img = img.resize((img.width * f, img.height * f), Image.LANCZOS)
    return img


def sort_windows(wins, character=None):
    """Best match for `character` first, then windows on screen, then the largest."""
    for w in wins:
        w["named"] = bool(character) and character.lower() in w["title"].lower()
    wins.sort(key=lambda x: (x["named"], x["onscreen"], x["bounds"]["width"] * x["bounds"]["height"]), reverse=True)
    return wins


def pick(wins, character=None):
    """(window, None) for the client to read, or (None, why). With several clients open only the
    one titled with the character will do: reading somebody else's window says nothing."""
    if not wins:
        return None, "no_window"
    if character and not wins[0]["named"] and len(wins) > 1:
        return None, "window_not_found"
    return wins[0], None


REMEMBER_FOR = 60       # seconds a reading is reused for a picture that still looks the same
_read = {}              # (size, min_height, mark) -> (when read, rows with their pieces)
COUNT = {}              # picture size -> [times remembered, times read]: how well remembering works, for the log


def mark(img):
    """A number that stays the same while the text in a picture stays the same. Only what is bright
    counts (letters are; the dark panel behind them, with space showing faintly through, is not),
    so a drifting background does not make a new picture of the same words."""
    r, g, b = img.convert("RGB").split()
    bright = ImageChops.lighter(ImageChops.lighter(r, g), b).point(_BRIGHT).convert("1")
    return zlib.crc32(bright.tobytes())


_BRIGHT = [255 if v > 120 else 0 for v in range(256)]


def remembered(read):
    """Wrap a platform's read_lines: a picture whose bright parts are exactly those of one read in
    the last minute gets that reading back without being read again. Reading is by far the most
    costly thing the program does, and most of what it looks at (an overview, a scanner, the route)
    stays the same from one look to the next."""
    def read_lines(img, min_height=900, pieces=False):
        now = time.monotonic()
        try:
            key = (img.size, min_height, mark(img))
        except Exception:
            return read(img, min_height, pieces)
        hit = _read.get(key)
        tally = COUNT.setdefault(img.size, [0, 0])
        if hit and now - hit[0] < REMEMBER_FOR:
            rows = hit[1]
            tally[0] += 1
        else:
            tally[1] += 1
            rows = read(img, min_height, True)
            if len(_read) > 200:
                for k in [k for k, v in _read.items() if now - v[0] >= REMEMBER_FOR]:
                    _read.pop(k, None)
                if len(_read) > 200:
                    _read.clear()
            _read[key] = (now, rows)
        return [(t, b, [list(s) for s in segs]) for t, b, segs in rows] if pieces else [(t, b) for t, b, _s in rows]
    read_lines.__doc__ = read.__doc__
    read_lines.direct = read            # the reader itself, every time (the memory test wants that)
    return read_lines


def flat(img):
    """True when a picture is one flat colour: the system had nothing to show for that window."""
    lo, hi = img.resize((64, 64)).convert("L").getextrema()
    return hi - lo <= 24


def rows(obs, W, H, pieces=False):
    """The text readers split a widely spaced overview row into fragments ('Customs Office' | '(Sarum Prime I)
    [EXAMPLE' | 'HOLDINGS]' | 'Customs Office'). Rejoin fragments that share a row, left to right;
    a gap wider than 2.5x the text height is a column break and becomes a tab."""
    rows = []
    for t, (x, y, w, h) in sorted(obs, key=lambda o: o[1][1] + o[1][3] / 2):
        cy = (y + h / 2) * H
        for r in rows:
            if abs(r["cy"] - cy) < 0.5 * min(r["h"], h * H):
                r["items"].append((t, (x, y, w, h)))
                break
        else:
            rows.append({"cy": cy, "h": h * H, "items": [(t, (x, y, w, h))]})
    out = []
    for r in rows:
        items = sorted(r["items"], key=lambda i: i[1][0])
        text, (px, _, pw, ph) = items[0][0], items[0][1]
        segs = [list(items[0][1])]          # one box per tab-separated piece of the row
        for t, (x, y, w, h) in items[1:]:
            gap = (x - (px + pw)) * W
            if gap > 2.5 * max(ph, h) * H:
                text += "\t" + t
                segs.append([x, y, w, h])
            else:
                text += " " + t
                g = segs[-1]
                x1, y1 = max(g[0] + g[2], x + w), max(g[1] + g[3], y + h)
                g[0], g[1] = min(g[0], x), min(g[1], y)
                g[2], g[3] = x1 - g[0], y1 - g[1]
            px, pw, ph = x, w, h
        x0 = min(i[1][0] for i in items)
        y0 = min(i[1][1] for i in items)
        x1 = max(i[1][0] + i[1][2] for i in items)
        y1 = max(i[1][1] + i[1][3] for i in items)
        out.append((text, (x0, y0, x1 - x0, y1 - y0), segs) if pieces else (text, (x0, y0, x1 - x0, y1 - y0)))
    out.sort(key=lambda t: (round(t[1][1], 3), t[1][0]))
    return out


def crop_to(img, boxes, pad=0.01):
    """Crop to the union of the given boxes (fractions), for a small audit copy of a capture."""
    if not boxes:
        return img
    x0 = max(0, min(b[0] for b in boxes) - pad)
    y0 = max(0, min(b[1] for b in boxes) - pad)
    x1 = min(1, max(b[0] + b[2] for b in boxes) + pad)
    y1 = min(1, max(b[1] + b[3] for b in boxes) + pad)
    W, H = img.size
    return img.crop((int(x0 * W), int(y0 * H), int(x1 * W), int(y1 * H)))
