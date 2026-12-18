# Eidolon

**See the consequences before you commit the change.**

Eidolon is an offline-first Linux configuration analyzer. Its Hyprland adapter traces sourced files, parses legacy Hyprlang and Lua configuration without running it, compares temporary drafts with the current configuration, and checks changes against local rules and read-only Hyprland data. Applying changes requires an explicit prompt. AI explanations are optional and never determine validation results.

## Install

Arch packages used for local validation include `hyprland`, `hyprlang`, `grim`, `kitty`, `nano`, `python`, `python-pip`, `python-pillow` and `python-ruff`. Analysis also works without Hyprland. Runtime checks use `hyprctl` when available.

```bash
git clone https://github.com/NullBenZ/Eidolon.git
cd Eidolon
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
eidolon doctor
```

## Everyday commands

```bash
eidolon analyze ~/.config/hypr/hyprland.lua
eidolon check ~/.config/hypr/hyprland.conf
eidolon analyze ~/.config/hypr/hyprland/decoration.lua --root ~/.config/hypr/hyprland.lua
eidolon analyze ~/.config/hypr/hyprland.lua --json
eidolon edit ~/.config/hypr/hyprland.lua --preview
eidolon edit ~/.config/hypr/hyprland.conf --show-diff --no-ai
eidolon undo ~/.config/hypr/hyprland.conf
eidolon preview ~/.config/hypr/hyprland.lua --output /tmp/hypr-preview.png
eidolon preview ~/.config/hypr/hyprland.lua --before /tmp/old.conf --output /tmp/comparison.png
eidolon screenshot /tmp/live-desktop.png
```

The editor is selected from `--editor`, Eidolon settings, `VISUAL`, `EDITOR`, then `nano`. Use `--editor 'code --wait'` for graphical editors. Commands run without a shell.

Edit creates a temporary draft, analyzes changes, and asks whether to apply, discard or edit again. A bare Enter never approves. Before saving, Eidolon checks the target and included files for changes since review. It stages and syncs the draft, preserves file mode, creates a backup and atomically replaces the target. Symlinks are followed. Hard-linked files are refused because replacing one link breaks the shared inode.

Backups are timestamped next to the target. Undo consumes the newest unused backup and records the replaced state, so repeated undo operations work in order.

## Findings

Confidence and severity are separate. **VERIFIED** means a deterministic check established the stated fact. **LIKELY** means available evidence supports a prediction. **UNKNOWN** means the syntax or machine data did not support a conclusion. Severity is shown as error, warning or information. An option with no validation rule is never reported as checked successfully.

Terminal findings include file, line, evidence and a recommendation where available. JSON output includes source text, setting values, effective values, dependencies, the include graph and findings.

## Configuration coverage

The ordered Hyprlang scanner handles nested sections, comments, quoted values, variable assignment and reassignment, monitor declarations and monitorv2 blocks, binding variants and submaps, startup commands, includes and repeated rules. Includes support relative paths, home expansion, globs, symlinks and circular-include detection. Draft overlays flow through the root configuration.

The Lua frontend uses Tree-sitter and reads literal expressions only. It handles static tables, local strings and numbers, direct string concatenation, `hl.config`, `hl.monitor`, `hl.bind`, `hl.animation`, `hl.curve`, `hl.env`, `hl.exec_cmd`, `hl.on` startup callbacks and local `require` modules with literal returned tables. It never evaluates Lua. Dynamic expressions and functions remain unknown syntax.

Parsed settings retain source location, text, category, value, effective value and variable dependencies. Repeated declarations and effective values are compared across files. Unknown source constructs remain visible.

Checks include monitor mode syntax and available modes, scale and position syntax, display overlap, all-disabled output rules, duplicate bindings, command prefixes and executable lookup, include resolution, unresolved variables, overridden settings, common option types and ranges, colors, animation curves, booleans, workspace arguments and a basic terminal-launch recovery warning.

The tested Hyprland version exposes over 400 runtime option descriptions. Eidolon uses local descriptions to guide type checks, but validation remains partial. Workspace rules, device sections, window and layer rule expressions, plugins, some dispatchers and special monitor modes can remain unknown. A verified available mode describes the local reported mode list, not future hardware state.

## Visual previews

The Pillow renderer creates a labeled simulation with a generated mountain wallpaper, code editor, terminal and file manager. It uses parsed monitor geometry, scale, gaps, border size and colors, opacity, rounding, blur, shadow and selected layouts. Before and after images share the same scene. Negative coordinates and differently scaled outputs are supported.

`--before` creates a side-by-side image and separate before and after PNG files. Without an output path, Eidolon uses a temporary directory. Kitty graphics display is attempted inside Kitty. `--open` asks the system image viewer to open the image.

Supply an image with `--wallpaper`. Eidolon never captures the screen for a preview. `eidolon screenshot OUTPUT.png` is a separate explicit live capture command using `grim`.

The isolated Hyprland backend is not implemented. Selecting `--backend isolated` reports the limitation and uses local simulation. Simulated tiling and effects are approximate, not compositor screenshots.

## Optional AI

AI is disabled by default. Configure `~/.config/eidolon/config.toml` or `$XDG_CONFIG_HOME/eidolon/config.toml`.

```toml
[ai]
enabled = false
provider = "ollama"
model = "qwen2.5:7b"
base_url = "http://127.0.0.1:11434"
api_key_env = "EIDOLON_API_KEY"
timeout = 20

[editor]
command = ""

[preview]
backend = "auto"
open_image = false
```

For Ollama, install Ollama and pull a local model, then run `eidolon edit FILE --ai`. For a local OpenAI-compatible server, set `provider = "openai-compatible"`, its `base_url` and a model identifier. Local endpoints need no key.

Supported formats include OpenAI-compatible Chat Completions, OpenAI Responses, Anthropic Messages, Gemini generateContent, OpenRouter's compatible endpoint and Ollama chat. Provider, model, URL, key environment variable and timeout have CLI overrides.

```bash
export EIDOLON_API_KEY='your-key'
eidolon edit ~/.config/hypr/hyprland.conf --ai --provider openai-compatible \
  --base-url https://your-endpoint.example/v1 --model your-model
```

Secrets come from the named environment variable. Eidolon does not load `.env` files automatically. Explanations send recognized visual changes and selected validation evidence. Suggestions receive a small set of allowed visual settings. Command lines, unknown syntax, source files and screenshots are not sent. Suggestions are filtered to literal monitor or visual options, checked locally and shown in the usual review flow. AI output is never validation.

## Settings under review

Categories include general, decoration, input, touchpad, gestures, animations, bezier curves, dwindle, master, scrolling, misc, render, XWayland, monitors, workspaces, workspace rules, window rules, layer rules, keybindings, submaps, environment variables, startup, sources, variables, device, plugin and debug directives. Recognition does not imply full semantic validation. Unsupported directives are preserved as unknown findings in comparisons.

## Development

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m pytest -q
ruff check eidolon tests/test_analysis.py tests/test_providers.py tests/test_transactions.py tests/test_preview.py
python -m build
```

Hyprland parsing lives in `eidolon/adapters/hyprland`. File transactions are in `eidolon/storage.py`, AI providers in `eidolon/ai.py`, CLI flows in `eidolon/core.py` and `eidolon/cli.py`, and image generation in `eidolon/scene.py` and `eidolon/preview.py`.

## Privacy and limits

Normal use works offline without an API key. Compositor queries use read-only JSON commands. Configuration contents are never executed. AI calls require explicit enablement. Screenshots require the explicit screenshot command. Eidolon reduces risk and reports uncertainty. Review proposed settings before applying them.

## License

MIT. See [LICENSE](LICENSE).

Built at Hacktoberfest Hack Day Amaravati x FOSS SRM AP.
