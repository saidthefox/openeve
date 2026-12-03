"""Turn OCR'd overview lines into (planet, corp) readings.

An overview line reads "Customs Office (Niyabainen VIII) [Omega And Friends Medialabs]". Apple's
OCR garbles it in predictable ways: ')' and '[' and ']' come out as 'l', 'I' or '1', Roman numerals
come out as '1111' or 'Vllll', and accents appear ('Medièlabs'). So instead of trusting the
punctuation, the parser leans on what is known for certain: the system's exact name and planet
count (from EVE's API) and the list of corp names already on record."""
import difflib
import re
import unicodedata

CUSTOMS = re.compile(r"[cCgGoO0]\s?u\s?[s5$]\s?t\s?[o0]\s?m\s?[s5$]?", re.I)
# A planet in sovereign null has an Orbital Skyhook where its customs office would be (one or the
# other, never both), and its overview line is built the same way: "Orbital Skyhook (UDVW-O VI)
# [Another Drone Regions Crab Corp]". Windows' reader sees the y as a u ("Skuhook").
SKYHOOK = re.compile(r"[s5$]\s?k\s?[yuv]\s?h\s?[o0]\s?[o0]\s?k", re.I)
# OCR stand-ins for numeral glyphs. Planet numerals never contain D, so a D is a narrow I ('ID)').
NUMERAL_CHARS = {"I": "I", "l": "I", "1": "I", "|": "I", "i": "I", "!": "I", "D": "I", "V": "V", "v": "V",
                 "X": "X", "x": "X", "L": "L"}
# The name of a named planet and its closing brackets, as it follows the numeral: "(Malloc)) ".
NICKNAME = re.compile(r"\s*[(\[{<|]\s*[A-Za-z][A-Za-z' -]{1,28}?\s*[)\]}>|Il1]{1,3}\s+(?=\S)")
OPEN = "[({<IlL1|!"
CLOSE = "])}>Il1|!"


def _plain(s):
    return "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))


def roman(n):
    out = ""
    for v, r in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= v:
            out += r
            n -= v
    return out


def from_roman(s):
    vals = {"I": 1, "V": 5, "X": 10, "L": 50}
    total = 0
    for i, ch in enumerate(s):
        if ch not in vals:
            return None
        v = vals[ch]
        total += -v if i + 1 < len(s) and vals.get(s[i + 1], 0) > v else v
    return total if s and roman(total) == s else None


def what_of(line):
    """Which of the two a line names: "office", "skyhook", or None for neither."""
    c, k = CUSTOMS.search(line), SKYHOOK.search(line)
    if c and k:
        return "office" if c.start() < k.start() else "skyhook"
    return "office" if c else "skyhook" if k else None


def _location_part(line):
    """(what, the text after 'Customs Office' or 'Orbital Skyhook', starting at the system name)."""
    what = what_of(line)
    if not what:
        return None, None
    rest = line[(CUSTOMS if what == "office" else SKYHOOK).search(line).end():]
    if "(" in rest[:14]:
        return what, rest[rest.index("(") + 1:].strip()
    if what == "skyhook":        # the bracket did not read; nothing stands between the word and the system
        return what, rest.strip() or None
    parts = rest.split(None, 1)  # drop the (garbled) word 'Office'
    return what, parts[1].strip() if len(parts) == 2 else None


def match_system(loc, systems, expected=None):
    """Find which system name `loc` starts with. Returns (system dict, remaining text)."""
    low = _plain(loc).lower()
    pool = [expected] if expected else systems
    best, best_score = None, 0.0
    for s in pool:
        name = s["name"].lower()
        head = low[:len(name)]
        if head == name and (len(low) == len(name) or not low[len(name)].isalnum()):
            score = 1.0 + len(name) / 100  # prefer the longest exact name ('Kador Prime' over 'Kador')
        else:
            score = difflib.SequenceMatcher(None, head, name).ratio()
        if score > best_score:
            best, best_score = s, score
    if expected and best_score < 1.0:
        # The system is known, and its name was not read letter for letter. A reader may also change
        # how long the name is ("UDVW-O" came back as "IJDVW -O" on Windows): take as the name the
        # run of whole words that is most like it, spaces aside.
        n, score = _loose_head(low, expected["name"].lower())
        if score >= 0.75 and score > best_score:
            return expected, loc[n:].strip()
    if not best or best_score < (0.75 if expected else 0.86):
        return None, None
    return best, loc[len(best["name"]):].strip()


def _loose_head(low, name):
    """(how many characters at the start of `low` are the system's name as read, how alike they are)."""
    want, best = name.replace(" ", ""), (0, 0.0)
    for n in range(max(2, len(name) - 1), min(len(low), len(name) + 3) + 1):
        if n < len(low) and not low[n].isspace():
            continue                        # the name ends where a word ends
        score = difflib.SequenceMatcher(None, low[:n].replace(" ", ""), want).ratio()
        if score > best[1]:
            best = (n, score)
    return best


def _numeral(token):
    """'Vllll)' -> ('VIIII', had_close_paren). None if the token cannot be a numeral."""
    had_paren = token[-1:] in ")]}" if token else False
    core = token.rstrip(")]}>")
    mapped = "".join(NUMERAL_CHARS.get(ch, "?") for ch in core)
    if not mapped or "?" in mapped:
        return None, had_paren
    return mapped, had_paren


def clean_corp(text, corp_names):
    """Strip the bracket glyphs (read correctly or as I/l/1) and snap to a known corp name."""
    text = re.sub(r"\s+", " ", text).strip()
    cands = {text}
    if text[:1] in OPEN:
        cands.add(text[1:].strip())
    if text[-1:] in CLOSE:
        cands |= {c[:-1].strip() for c in list(cands)}
    known = {_plain(n).lower(): n for n in corp_names}
    best, best_score = None, 0.0
    for c in cands:
        for k, n in known.items():
            sc = difflib.SequenceMatcher(None, _plain(c).lower(), k).ratio()
            if sc > best_score:
                best, best_score = n, sc
    if best and best_score >= 0.84:
        return best, "known" if best_score >= 0.999 else "fuzzy"
    # A new name: brackets are always on screen, so the first and last glyphs are bracket glyphs.
    out = text
    if out[:1] in OPEN:
        out = out[1:]
    if out[-1:] in CLOSE:
        out = out[:-1]
    return out.strip(), "new"


def parse(lines, systems, corp_names, expected=None):
    """Parse a capture. Returns a list of readings for one system:
    {system_id, system, planet, corp, how, raw, what}; `what` is "office" or "skyhook". With `expected`
    (the system EVE's API says the character is in), lines naming any other system are ignored (e.g.
    a stale overview)."""
    rows = []
    # platform.common.rows joins everything on one screen row with tabs between distant pieces, so another
    # window beside the overview (the HUD panel's log mentions "customs offices" too) lands on the
    # same line. Each piece is read on its own; an overview row's name cell is always one piece.
    lines = [seg for line in lines for seg in line.split("\t")]
    for line in lines:
        what, loc = _location_part(line)
        if not loc:
            continue
        s, rest = match_system(loc, systems, expected)
        if not s or not rest:
            continue
        token, _, corp_text = rest.partition(" ")
        if ")" in token and not token.endswith(")"):  # 'VIII)[Omega' with no space
            token, corp_text = token[:token.index(")") + 1], token[token.index(")") + 1:] + " " + corp_text
        numeral, had_paren = _numeral(token)
        # A named planet: "(Luminaire IV (Malloc)) [Corp]". The name sits between the numeral and the
        # owner; drop it, and trust the numeral (a space follows it, so no ')' was read as an I).
        named = NICKNAME.match(corp_text) if numeral and not had_paren else None
        if named:
            corp_text, had_paren = corp_text[named.end():], True
        # The corp ends at its ']' or at the next column (a tab from platform.common.rows), whichever is first.
        corp_text = corp_text.split("\t", 1)[0]
        if "]" in corp_text:
            corp_text = corp_text[:corp_text.index("]") + 1]
        if not numeral or not corp_text.strip():
            continue
        rows.append({"s": s, "numeral": numeral, "paren": had_paren, "corp_text": corp_text, "raw": line, "what": what})
    if not rows:
        return []
    # One system per capture: the most common one wins.
    counts = {}
    for r in rows:
        counts[r["s"]["id"]] = counts.get(r["s"]["id"], 0) + 1
    sid = max(counts, key=counts.get)
    rows = [r for r in rows if r["s"]["id"] == sid]
    s = rows[0]["s"]
    # A line that kept its ')' has a trustworthy numeral. Where the ')' is missing it was usually
    # read as a trailing I ('VIII)' -> 'Vllll'): drop one I when that is the capture's pattern, or
    # when the numeral is impossible as read ('VIIII').
    absorbed = sum(not r["paren"] for r in rows) > sum(r["paren"] for r in rows)
    out = {}
    for r in rows:
        num = r["numeral"]
        if not r["paren"] and num.endswith("I") and from_roman(num[:-1]) and (absorbed or not from_roman(num)):
            num = num[:-1]
        n = from_roman(num)
        if not n or n > s["planets"]:
            continue
        corp, how = clean_corp(r["corp_text"], corp_names)
        planet = f"{s['name']} {roman(n)}"
        if planet not in out or (how != "new" and out[planet]["how"] == "new"):
            out[planet] = {"system_id": s["id"], "system": s["name"], "planet": planet, "corp": corp,
                           "how": how, "raw": r["raw"], "what": r["what"]}
    return sorted(out.values(), key=lambda e: from_roman(e["planet"].rsplit(" ", 1)[1]))
