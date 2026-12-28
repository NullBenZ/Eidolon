"""Original cell artwork. All placement uses display cells."""

from functools import lru_cache
from hashlib import sha256
from itertools import zip_longest

from rich.cells import cell_len, set_cell_size
from rich.text import Text

# Two vertical pixels per terminal cell. Dots leave the terminal untouched.
# Read each pair of rows as the upper and lower halves of a line.
VEIL = (
    "..........33321",
    "........34321112",
    "......34311000233",
    ".....4321000024543",
    "....331000002564223",
    "...23100000354200123",
    "...32004103532033212",
    "..2310343031134544213",
    "..3104524312455455312",
    "..21000401245430045412",
    "..2000001345320000542",
    ".12100124545200000453",
    ".210023454300000001532",
    ".213453454000000001432",
    ".3453204530000000034143",
    "35200134530000000034103",
    "21000234530000000034002",
    "01000353540000000254013",
    ".200045144200000235412",
    "01203540253000000354123",
    ".0314530253001200145203",
    ".21344001540201300453023",
    "2104520015400001003521023",
    "1015300015400000002541003",
)
# Hand-tuned 20-column silhouette for terminals with fixed-size blocks.
MEDIUM = (
    "........33321",
    "......34311232",
    ".....3210003443",
    "....320002564223",
    "...3214013520123",
    "..320353431343212",
    "..304524123455431",
    "..2100401453004532",
    ".12000134530000532",
    ".21002454500000452",
    ".21353453000000243",
    "1453024530000003423",
    "3200145300000003413",
    "1000235400000013402",
    "0100344540000025413",
    ".20453143000023542",
    "0134530253000035423",
    ".214401530120014523",
    "21452015400010035213",
    "10531015400000025413",
)
SMALL = (
    "......332",
    "....330023",
    "...32003543",
    "..3100350123",
    "..2040303432",
    ".314441454431",
    ".210413530043",
    ".200345300053",
    "12443540000432",
    "34102440000422",
    "20032450003503",
    ".2043152004512",
    "214501520024303",
    "214301530015402",
)
ASCII = (
    r"      .---.",
    r"    .'   .^\ ",
    r"   /  +./.-.\ ",
    r"  /  *+*/'  |\ ",
    r" /.-'/||    |:",
    r"/'  /| \\   ||\ ",
    r":  /.' ||   :| \ ",
)
SILVERS = ("#101113", "#202124", "#38393B", "#565758", "#838383", "#ABA9A7", "#D7D4CC")


@lru_cache(maxsize=1)
def veil_rgba():
    """Use nearest-neighbor pixels and a transparent surround on direct Kitty."""
    palette = {str(i): bytes.fromhex(rgb[1:] + "ff") for i, rgb in enumerate(SILVERS)}
    palette["."] = bytes(4)
    # Pre-expand to keep the tiny sprite sharp when Kitty scales to the cells.
    zoom = 8
    width = max(map(len, VEIL))
    data = b"".join(
        b"".join(palette[pixel] * zoom for pixel in row.ljust(width, ".")) * zoom
        for row in VEIL
    )
    return width * zoom, len(VEIL) * zoom, data


@lru_cache(maxsize=4)
def portrait(pixels, shaded):
    """Precompose the indexed sprite once. Density still works without color."""
    lines = []
    for top, bottom in zip(pixels[::2], pixels[1::2]):
        row = Text()
        for upper, lower in zip_longest(top, bottom, fillvalue="."):
            if not shaded:
                tone = max(upper, lower)
                row.append("  ·░▒▓█"[int(tone)] if tone != "." else " ")
            elif upper == lower == ".":
                row.append(" ")
            elif upper == ".":
                row.append("▄", SILVERS[int(lower)])
            elif lower == "." or lower == upper:
                row.append("▀" if lower == "." else "█", SILVERS[int(upper)])
            else:
                row.append("▀", SILVERS[int(upper)] + " on " + SILVERS[int(lower)])
        lines.append(row)
    return lines


WORD = (
    " ___  _  _  ___    _   ___   _  _",
    "/ __|| || || _ )  /_\\ | _ \\ | || |",
    "\\__ \\| || || _ \\ / _ \\|   / | || |",
    "|___/ \\__/ |___//_/ \\_\\_|_\\  \\__/",
)
STARS = ("   ·      ✦", "        ·    ╲", " ✧ ·  ✦       ·   ✦", "            ✧")
SEALS = (
    ("   .::.  ", " .:|  |:.", " :/\\../\\:"),
    ("  .+::+. ", "  |:  :| ", " ./|..|\\."),
    ("  /'  '\\ ", " :.|  |.:", "  /:..:\\ "),
    (" .::+::. ", "   |  |  ", " .:|..|:."),
    ("   /\\    ", " ./:  :\\.", " ://..\\\\:"),
    ("  .---.  ", " ./|  |\\.", "  ':..:' "),
    (" :+...+: ", " : |  | :", " /./..\\.\\"),
)


def seal(identity):
    return SEALS[
        int.from_bytes(sha256(identity.encode()).digest()[:4], "big") % len(SEALS)
    ]


def fit(text, width):
    if cell_len(text) <= width:
        return text
    return set_cell_size(text, max(0, width - 1)) + "…"


def masthead(ui, width, height, lines, ink, unicode, *, basic=False, reserve=None):
    compact = width < 76 or height < 23 or ui.interface == "minimal"
    art = ()
    if not compact and ui.mascot and ui.artwork != "off":
        if reserve:
            columns, rows = reserve
            art = (Text(" " * columns),) * rows
        elif ui.artwork == "ascii" or not unicode:
            art = tuple(Text(row, ink["silver"]) for row in ASCII)
        else:
            pixels = MEDIUM if width >= 105 and height >= 32 else SMALL
            shaded = (
                ui.theme not in {"mono", "native"}
                and not basic
                and ui.color != "ansi"
                and ink["silver"] != "default"
            )
            art = portrait(pixels, shaded)
    word = () if compact else WORD
    left = max((row.cell_len for row in art), default=-3) + 3
    stars = (
        ui.constellation and width >= 108 and word and unicode and ui.artwork != "ascii"
    )
    rows = [*word, *lines]
    if not word:
        rows[0] = "subaru   " + rows[0]
    if len(art) > len(rows):
        rows.insert(len(word), "")
    result = Text(no_wrap=True, overflow="ellipsis")
    for i in range(max(len(rows), len(art))):
        if i:
            result.append("\n")
        if i < len(art):
            result.append(art[i])
            result.append(" " * (left - art[i].cell_len))
        else:
            result.append(" " * left)
        line = rows[i] if i < len(rows) else ""
        role = (
            "heading"
            if i < max(1, len(word))
            else "text"
            if i == len(word) + 1
            else "secondary"
        )
        result.append(fit(line, width - left), ink[role])
        if stars and i < len(STARS) and left + cell_len(line) < width - 24:
            result.append(
                " " * (width - left - cell_len(line) - 22) + STARS[i], ink["muted"]
            )
    return result
