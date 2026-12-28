"""Original cell artwork. All placement uses display cells."""

from hashlib import sha256

from rich.cells import cell_len, set_cell_size
from rich.text import Text

VEIL = (
    "        ▄▒▓▓▒▄",
    "      ▄▓▒░░░░▒▓▄",
    "     ▓▒░▄▓▀▀▓▄░▒▓",
    "    ▐▒▄▓▀    ▀▓▄▒▌",
    "    ▓▓█▌      ▐█▓▓",
    "   ▐░▓█▐      ▌█▓░▌",
    "   ▒░██▌▀▄  ▄▀▐██░▒",
    "  ▐░▒█▐▓  ▀▀  ▓▌█▒░▌",
    " ▄▒▓▐█▒█▌ ░░ ▐█▒█▌▓▒▄",
    "░▒▀ ▓▌░▐▓▄  ▄▓▌░▐▓ ▀▒░",
    "   ▒▀   ▀▓░░▓▀   ▀▒",
)
SMALL = (
    "    ▄▓▓▄",
    "  ▄▒▄▀▀▄▒▄",
    " ▐▓█    █▓▌",
    " ▒██    ██▒",
    "▐░█▐▀▄▄▀▌█░▌",
    "▒▓▌▓▄  ▄▓▐▓▒",
    " ▀  ▀▒▒▀  ▀",
)
ASCII = (
    r"    .::.",
    r"  .+::::+.",
    r" /#/'  '\#\ ",
    r" :#|    |#:",
    r".##:\  /:##.",
    r":#|| \/ ||#:",
    r"' /' :: '\ '",
)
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


def masthead(ui, width, height, lines, ink, unicode):
    compact = width < 80 or height < 23 or ui.interface == "minimal"
    art = ()
    if not compact and ui.mascot and ui.artwork != "off":
        if ui.artwork == "ascii" or not unicode:
            art = ASCII
        else:
            art = VEIL if width >= 105 and height >= 32 else SMALL
    word = () if compact else WORD
    left = max(map(cell_len, art), default=-3) + 3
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
        result.append(
            set_cell_size(art[i] if i < len(art) else "", left), ink["silver"]
        )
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
