"""Place local artwork and PNG frames in cells reserved by Textual, on direct Kitty only."""

import base64
import secrets
import zlib


def transmit(ident, x, y, columns, rows, data):
    fmt = "f=100"
    if isinstance(data, tuple):
        width, height, data = data
        fmt = f"f=32,s={width},v={height},o=z"
        data = zlib.compress(data)
    encoded = base64.b64encode(data).decode("ascii")
    yield f"\0337\033[{y + 1};{x + 1}H"
    header = f"a=T,{fmt},C=1,i={ident},c={columns},r={rows},"
    for i in range(0, len(encoded), 4096):
        more = int(i + 4096 < len(encoded))
        yield f"\033_G{header}q=2,m={more};{encoded[i : i + 4096]}\033\\"
        header = ""
    yield "\0338"


class Placements:
    """Keep two owned IDs. Text and layout remain usable if graphics fail."""

    def __init__(self):
        self.ids = [secrets.randbelow(2**31 - 1) + 1 for _ in range(2)]
        self.visible = {}

    def update(self, driver, requested=()):
        new = dict(zip(self.ids, requested))
        if new == self.visible:
            return
        commands = [
            f"\033_Ga=d,d=I,i={ident},q=2\033\\"
            for ident, old in self.visible.items()
            if new.get(ident) != old
        ]
        for ident, rect in new.items():
            if self.visible.get(ident) != rect:
                commands.extend(transmit(ident, *rect))
        driver.write("".join(commands))
        self.visible = new
