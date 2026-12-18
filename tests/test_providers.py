import httpx
import pytest

from eidolon.adapters.hyprland import parse_config
from eidolon.adapters.hyprland.comparator import compare_configs
from eidolon.ai import changes_to_ai_items, get_provider
from eidolon.cli import main
from eidolon.proposals import _filter_suggested_lines
from eidolon.settings import AI, load_settings

MESSAGE = '{"lines":["general:gaps_out = 10"]}'
CHAT = {"choices": [{"message": {"content": MESSAGE}}]}


@pytest.mark.parametrize(
    "kind,suffix,payload",
    [
        ("openai-compatible", "chat/completions", CHAT),
        ("openai", "chat/completions", CHAT),
        ("openrouter", "chat/completions", CHAT),
        ("ollama", "api/chat", {"message": {"content": MESSAGE}}),
        ("anthropic", "messages", {"content": [{"type": "text", "text": MESSAGE}]}),
        (
            "gemini",
            "generateContent",
            {"candidates": [{"content": {"parts": [{"text": MESSAGE}]}}]},
        ),
        (
            "responses",
            "responses",
            {"output": [{"content": [{"type": "output_text", "text": MESSAGE}]}]},
        ),
    ],
)
def test_wire(kind, suffix, payload, monkeypatch):
    sent = []

    def post(self, request, **kwargs):
        sent.append(request)
        return httpx.Response(200, json=payload, request=request)

    monkeypatch.setattr(httpx.Client, "send", post)
    monkeypatch.setenv("EIDOLON_API_KEY", "secret-abc")
    provider = get_provider(
        AI(model="model", provider=kind, base_url="https://example.org")
    )
    result, error = provider.suggest("set gaps password=pw-private", [])
    assert result and not error and len(sent) == 1
    assert str(sent[0].url).endswith(suffix) and b"pw-private" not in sent[0].content
    assert "secret-abc" not in str(sent[0].url)
    assert _filter_suggested_lines(result.lines)[0]


@pytest.mark.parametrize("status", [429, 404, 200, 0])
def test_failure(status, monkeypatch):
    def post(self, request, **kwargs):
        if not status:
            raise httpx.ReadTimeout("secret")
        return httpx.Response(status, text="secret", request=request)

    monkeypatch.setattr(httpx.Client, "send", post)
    monkeypatch.delenv("EIDOLON_API_KEY", raising=False)
    p = get_provider(AI(provider="ollama", model="example"))
    ok, reason = p.test_connection()
    assert not ok and "secret" not in reason


def test_no_sensitive_context():
    c = parse_config(
        "env=PRIVATE,password\n$foo=secret\nexec-once=sh --key password\nbind=,t,exec,secret"
    )
    assert not changes_to_ai_items(compare_configs(parse_config(""), c, []))


def test_xdg(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "eidolon").mkdir()
    (tmp_path / "eidolon/config.toml").write_text(
        '[ai]\nprovider="ollama"\nmodel="foo"\nenabled=true\n[editor]\ncommand="code --wait"'
    )
    assert load_settings(model="override").ai.model == "override"
    assert load_settings().editor.command == "code --wait"

    def fail(*args, **kw):
        pytest.fail("Unexpected HTTP")

    monkeypatch.setattr(httpx.Client, "send", fail)
    p = tmp_path / "file.conf"
    p.write_text("general:gaps_in = 5")
    assert main(["check", str(p)]) == 0
    assert main(["suggest", str(p), "gaps", "--no-ai"]) == 1


@pytest.mark.parametrize(
    "line",
    [
        "monitorX=exec",
        "monitor=A,1x1,0x0,1\nexec=sh",
        "monitor=A,1x1,0x0,1\rsource=bad",
        "general:gaps_in=$(sh)",
        "source=A",
        "hl.exec_cmd('sh')",
        "monitor=A,1x1,0x0,NaN",
    ],
)
def test_deny(line):
    assert not _filter_suggested_lines([line])[0]
