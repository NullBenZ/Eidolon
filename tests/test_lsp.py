import json
import select
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("pygls")


class Client:
    def __init__(self, proc):
        self.proc = proc
        self.number = 0
        self.events = []

    def send(self, method, params=None, request=False):
        msg = {"jsonrpc": "2.0", "method": method, "params": params}
        if request:
            self.number += 1
            msg["id"] = self.number
        data = json.dumps(msg).encode()
        self.proc.stdin.write(f"Content-Length: {len(data)}\r\n\r\n".encode() + data)
        self.proc.stdin.flush()
        return self.number

    def read(self):
        assert select.select([self.proc.stdout], [], [], 8)[0], self.events
        header = self.proc.stdout.readline()
        assert header.startswith(b"Content-Length:"), header
        while self.proc.stdout.readline() != b"\r\n":
            pass
        body = b""
        size = int(header.split(b":")[1])
        while len(body) < size:
            chunk = self.proc.stdout.read(size - len(body))
            assert chunk
            body += chunk
        return json.loads(body)

    def ask(self, method, params=None):
        number = self.send(method, params, True)
        while True:
            msg = self.read()
            if msg.get("id") == number:
                assert "error" not in msg, msg
                return msg["result"]
            self.events.append(msg)

    def diagnostics(self, uri, version):
        while True:
            msg = self.read()
            self.events.append(msg)
            if (
                msg.get("method") == "textDocument/publishDiagnostics"
                and msg["params"]["uri"] == uri
                and msg["params"].get("version") == version
            ):
                return msg["params"]["diagnostics"]


@pytest.fixture
def client(tmp_path):
    with subprocess.Popen(
        [sys.executable, "-m", "subaru.cli", "lsp", "--stdio"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        bufsize=0,
    ) as proc:
        try:
            c = Client(proc)
            init = c.ask(
                "initialize", {"rootUri": tmp_path.as_uri(), "capabilities": {}}
            )
            assert init["serverInfo"]["name"] == "subaru"
            commands = init["capabilities"]["executeCommandProvider"]["commands"]
            assert set(commands) == {
                f"subaru.{name}"
                for name in (
                    "inspect",
                    "explain",
                    "related",
                    "coverage",
                    "preview",
                    "compare",
                )
            }
            assert init["capabilities"]["hoverProvider"]
            c.send("initialized", {})
            yield c
            c.ask("shutdown")
            c.send("exit")
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()


def test_stdio(client, tmp_path):
    c = client
    path = tmp_path / "hyprland.conf"
    path.write_text("general:gaps_in=9")
    uri = path.as_uri()
    doc = {"uri": uri}
    text = "# 🐧\r\ndecoration:rounding = -1\r\n"
    c.send(
        "textDocument/didOpen",
        {"textDocument": dict(doc, languageId="hyprlang", version=1, text=text)},
    )
    issues = c.diagnostics(uri, 1)
    assert issues[0]["code"] == "HYP-VALUE"
    assert issues[0]["range"]["start"]["line"] == 1
    pos = {"textDocument": doc, "position": {"line": 1, "character": 12}}
    assert "rounding" in str(c.ask("textDocument/hover", pos))
    actions = c.ask(
        "textDocument/codeAction",
        {
            "textDocument": doc,
            "range": issues[0]["range"],
            "context": {"diagnostics": issues},
        },
    )
    explain = next(
        action for action in actions if action.get("command") == "subaru.explain"
    )
    assert "rounding" in c.ask(
        "workspace/executeCommand",
        {"command": explain["command"], "arguments": explain["arguments"]},
    )
    assert actions[0]["edit"]["documentChanges"][0]["textDocument"]["version"] == 1
    c.send(
        "textDocument/didChange",
        {
            "textDocument": dict(doc, version=2),
            "contentChanges": [
                {
                    "range": {
                        "start": {"line": 1, "character": 22},
                        "end": {"line": 1, "character": 24},
                    },
                    "text": "8",
                }
            ],
        },
    )
    assert not c.diagnostics(uri, 2)
    assert "rounding" in str(c.ask("textDocument/completion", pos))
    for version in range(3, 11):
        c.send(
            "textDocument/didChange",
            {
                "textDocument": dict(doc, version=version),
                "contentChanges": [{"text": f"general:gaps_out={version}"}],
            },
        )
    assert not c.diagnostics(uri, 10)
    assert "10" in str(
        c.ask("textDocument/hover", dict(pos, position={"line": 0, "character": 6}))
    )
    assert (
        c.ask(
            "workspace/executeCommand",
            {"command": "subaru.coverage", "arguments": [uri]},
        )["total"]
        == 1
    )
    result = c.ask(
        "workspace/executeCommand", {"command": "subaru.compare", "arguments": [uri]}
    )
    assert Path(result.removeprefix("file://")).read_bytes().startswith(b"\x89PNG")
    assert path.read_text() == "general:gaps_in=9"
    c.send("textDocument/didClose", {"textDocument": doc})
    assert not c.diagnostics(uri, None)


def test_cross_file(client, tmp_path):
    c = client
    root = tmp_path / "hyprland.conf"
    child = tmp_path / "d.conf"
    for path, text in [
        (root, "$gap=3\nsource=d.conf"),
        (child, "general:gaps_in=$gap\n"),
    ]:
        c.send(
            "textDocument/didOpen",
            {
                "textDocument": {
                    "uri": path.as_uri(),
                    "languageId": "hyprlang",
                    "text": text,
                    "version": 1,
                }
            },
        )
    pos = {
        "textDocument": {"uri": child.as_uri()},
        "position": {"line": 0, "character": 18},
    }
    assert c.ask("textDocument/definition", pos)[0]["uri"] == root.as_uri()
    assert (
        len(
            c.ask(
                "textDocument/references",
                dict(pos, context={"includeDeclaration": True}),
            )
        )
        == 2
    )
    assert (
        len(c.ask("textDocument/rename", dict(pos, newName="pad"))["documentChanges"])
        == 2
    )
    assert c.ask("textDocument/documentSymbol", {"textDocument": pos["textDocument"]})
    assert c.ask("workspace/symbol", {"query": "gap"})
    c.send(
        "workspace/didChangeConfiguration",
        {"settings": {"subaru": {"severity": "error"}}},
    )
    c.send(
        "textDocument/didOpen",
        {
            "textDocument": {
                "uri": "untitled:example",
                "languageId": "lua",
                "text": "",
                "version": 1,
            }
        },
    )
    assert not c.ask(
        "textDocument/hover", dict(pos, textDocument={"uri": "untitled:example"})
    )


def test_unicode_cancel_and_close(client, tmp_path):
    c = client
    uri = (tmp_path / "hyprland.conf").as_uri()
    doc = {"uri": uri}
    c.send(
        "textDocument/didOpen",
        {
            "textDocument": dict(
                doc, languageId="hyprlang", version=1, text="# 🐧\r\ngeneral:gaps_in=6"
            )
        },
    )
    request = c.send(
        "textDocument/completion",
        {"textDocument": doc, "position": {"line": 0, "character": 0}},
        True,
    )
    c.send("$/cancelRequest", {"id": request})
    while True:
        msg = c.read()
        if msg.get("id") == request:
            assert msg["error"]["code"] == -32800
            break
    c.send(
        "textDocument/didChange",
        {
            "textDocument": dict(doc, version=2),
            "contentChanges": [
                {
                    "range": {
                        "start": {"line": 0, "character": 4},
                        "end": {"line": 1, "character": 0},
                    },
                    "text": "\n",
                }
            ],
        },
    )
    assert not c.diagnostics(uri, 2)
    c.send(
        "textDocument/didChange",
        {"textDocument": dict(doc, version=1), "contentChanges": [{"text": "bogus"}]},
    )
    pos = {"textDocument": doc, "position": {"line": 1, "character": 8}}
    assert "gaps_in" in str(c.ask("textDocument/hover", pos))
    c.send("textDocument/didSave", {"textDocument": doc})
    assert c.ask("textDocument/documentHighlight", pos)
    c.send("workspace/didChangeWatchedFiles", {"changes": [{"uri": uri, "type": 2}]})
    assert not c.diagnostics(uri, 2)


def test_disconnect():
    p = subprocess.run(
        [sys.executable, "-m", "subaru.cli", "lsp"],
        input=b"",
        check=True,
        capture_output=True,
        timeout=10,
    )
    assert not p.stdout and p.returncode == 0


@pytest.mark.parametrize(
    ("encoding", "units"), [("utf-8", 7), ("utf-16", 5), ("utf-32", 4)]
)
def test_position_units(encoding, units):
    from pygls.workspace import TextDocument
    from pygls.workspace.position_codec import PositionCodec

    from subaru.lsp import span

    doc = TextDocument(
        "file:///test.conf", "xx\r\n🐧\tab", position_codec=PositionCodec(encoding)
    )
    pos = span(doc, 4, 11)
    assert pos.start.line == 1 and pos.end.line == 1 and pos.end.character == units


def test_repeated_unsaved_updates_and_document_queries(client, tmp_path):
    path = tmp_path / "hyprland.conf"
    path.write_text("general:gaps_out=7\n")
    doc = {"uri": path.as_uri()}
    client.send(
        "textDocument/didOpen",
        {
            "textDocument": dict(
                doc, languageId="hyprlang", text=path.read_text(), version=1
            )
        },
    )
    for n in range(2, 102):
        text = f"general {{\n gaps_out={n}\n}}\nbind=SUPER,T,exec,sh\n"
        client.send(
            "textDocument/didChange",
            {
                "textDocument": dict(doc, version=n),
                "contentChanges": [{"text": text}],
            },
        )
    pos = {"textDocument": doc, "position": {"line": 1, "character": 4}}
    hover = client.ask("textDocument/hover", pos)
    assert "101" in str(hover)
    assert "general.gaps_out" in str(
        client.ask("textDocument/documentSymbol", {"textDocument": doc})
    )
    assert "general.gaps_out" in str(client.ask("workspace/symbol", {"query": "gaps"}))
    folds = client.ask("textDocument/foldingRange", {"textDocument": doc})
    assert folds[0]["startLine"] == 0 and folds[0]["endLine"] == 2
    lines = client.ask(
        "textDocument/selectionRange",
        {"textDocument": doc, "positions": [pos["position"]]},
    )
    assert lines[0]["range"]["end"]["character"] == len(" gaps_out=101")
    signature = client.ask(
        "textDocument/signatureHelp", dict(pos, position={"line": 3, "character": 8})
    )
    assert "dispatcher" in signature["signatures"][0]["label"]
    assert path.read_text() == "general:gaps_out=7\n"


def test_watched_dependency_and_buffer_close(client, tmp_path):
    root = tmp_path / "hyprland.conf"
    child = tmp_path / "part.conf"
    child.write_text("$gap=5\n")
    uri = root.as_uri()
    doc = {"uri": uri}
    client.send(
        "textDocument/didOpen",
        {
            "textDocument": dict(
                doc,
                languageId="hyprlang",
                text="source=part.conf\ndecoration:rounding=$gap",
                version=1,
            )
        },
    )
    assert not client.diagnostics(uri, 1)
    child.write_text("$gap=-1\n")
    client.send(
        "workspace/didChangeWatchedFiles",
        {"changes": [{"uri": child.as_uri(), "type": 2}]},
    )
    assert any(i["code"] == "HYP-VALUE" for i in client.diagnostics(uri, 1))
    child_doc = {"uri": child.as_uri()}
    client.send(
        "textDocument/didOpen",
        {
            "textDocument": dict(
                child_doc, languageId="hyprlang", text="$gap=9", version=2
            )
        },
    )
    assert not client.diagnostics(uri, 1)
    client.send("textDocument/didClose", {"textDocument": child_doc})
    assert any(i["code"] == "HYP-VALUE" for i in client.diagnostics(uri, 1))
    assert child.read_text() == "$gap=-1\n"


def test_lua_literal_definition(client, tmp_path):
    module = tmp_path / "sizes.lua"
    module.write_text('return {label="🌙", gap=12}\n')
    root = tmp_path / "hyprland.lua"
    doc = {"uri": root.as_uri()}
    text = 'local style=require("sizes")\nhl.config{general={gaps_in=style.gap}}\n'
    client.send(
        "textDocument/didOpen",
        {"textDocument": dict(doc, languageId="lua", version=1, text=text)},
    )
    pos = {"textDocument": doc, "position": {"line": 1, "character": 31}}
    definition = client.ask("textDocument/definition", pos)
    assert definition[0]["uri"] == module.as_uri()
    prefix = module.read_text().split("12")[0]
    start = len(prefix.encode("utf-16-le")) // 2
    assert definition[0]["range"] == {
        "start": {"line": 0, "character": start},
        "end": {"line": 0, "character": start + 2},
    }
