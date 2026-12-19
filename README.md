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

## Review a draft

```bash
eidolon edit ~/.config/hypr/monitors.lua --no-ai
eidolon edit FILE --preview --preview-backend nested
eidolon edit FILE --no-preview --no-color
eidolon check FILE --json
eidolon doctor
eidolon doctor --preview
```

Interactive edits automatically preview changes to supported visual settings. Use `--preview` to request the same behavior with piped input. A binding or startup command alone never starts a compositor. The review shows the before and after values, newly introduced problems and a count of existing issues. For example, on a panel advertising only 1920×1200 at 60 Hz you might see

```text
EIDOLON   Configuration review
1 change   1 error   0 warnings
~/sample/monitors.lua:1  Display mode · eDP-1
BEFORE   1920x1200  60 Hz  Scale: 1.5  Position: auto
AFTER    1280x800  144 Hz  Scale: 1  Position: auto
Unsupported display mode   ERROR   [VERIFIED]
  Mode 1280x800@144 not listed.
  Available modes   1920x1200@60.0
  Use an available mode or preferred.
```

Use uppercase shortcuts immediately in a local interactive terminal, or enter lowercase letters or full action names followed by Enter. Only applicable choices appear.

| Key | Action |
| --- | --- |
| P | Preview or open the existing offline comparison |
| F | Choose a deterministic fix, return to the editor or cancel |
| E | Edit again with the current draft intact |
| D | Discard |
| A | Apply. New verified errors also require typing `APPLY` |
| V | Details including existing findings |
| R | Raw diff |

Fixes replace one literal span in the temporary draft and repeat analysis. Suggestions include preferred and advertised monitor modes, previously configured values, scale, connected output names, common booleans and numbers, opacity and unambiguous spelling corrections. An empty output name is a valid wildcard. Choosing a name narrows its scope. Dynamic Lua, ambiguous locations, indirect variables and complex blocks may require manual editing. No AI is involved in selecting a correction. Preview failures leave the draft available.

## Visual previews

This comparison shows **actual isolated Hyprland screenshots** at 1920×1200 with `general.gaps_out` changing from 5 to 40. The windows contain synthetic content. A GTK background layer displays a generated mountain landscape.

![Hyprland comparison with narrow gaps at left and wide gaps at right](docs/gaps-out.png)

```bash
work=$(mktemp -d)
printf 'monitor=,1920x1200,0x0,1\ngeneral:gaps_out=5\n' > "$work/old.conf"
sed 's/gaps_out=5/gaps_out=40/' "$work/old.conf" > "$work/new.conf"
eidolon preview "$work/new.conf" --backend auto --before "$work/old.conf" --output "$work/review.png"
eidolon preview "$work/new.conf" --backend nested --compare --open
eidolon preview "$work/new.conf" --backend simulated --wallpaper /path/to/image.png
```

`--before` compares two configurations. `--compare` alone uses a sample baseline. `--output review.png` writes the comparison, `review-before.png`, `review-after.png` and a self-contained `review.html`. A single preview produces one PNG. Without an output path the standalone command prints a private temporary location. Remove those files when finished. Edit sessions remove temporary images and HTML on exit unless `keep_images` is enabled. Use the viewer's Save links to retain individual images or the comparison. Choose unused output names.

| Backend or status | Meaning |
| --- | --- |
| `auto` | Try the private compositor. Explain failures and rerender both states using simulation if necessary. |
| `nested` | Require **COMPOSITOR RENDERED** output from a separate Hyprland process. Fail closed if isolation or capture fails. |
| `simulated` | **SIMULATED** Pillow approximation including multiple display positions and scales. Legacy `isolated` retains its old simulation behavior with a notice. |
| **PARTIAL** | Some changes have no representation in this scene. The report lists omissions. |
| **UNAVAILABLE** | No supported static effect, invalid geometry, no visible difference or an unavailable required backend. |
| **LIVE CAPTURE** | Only `eidolon screenshot OUTPUT.png` explicitly asks grim to capture the current desktop. Keep these files private. |

### Private compositor setup

The optional backend targets Arch Linux with Hyprland 0.57.2, Aquamarine 0.16.0 and an accessible Intel GPU render node. Analysis and simulation require none of the native host build tools. For genuine previews install the following through your distribution if needed.

- Hyprland with `hyprctl`, grim, bubblewrap with user namespaces, Mesa with GLES2, GTK 3 and gtk-layer-shell.
- The system `/usr/bin/python` needs PyGObject, Cairo and Pillow. Arch package names include `python-gobject`, `python-cairo` and `python-pillow`.
- Building the private host needs a C compiler, pkgconf, Wayland headers and scanner, wayland-protocols and `wlroots0.20`. The host uses the wlroots 0.20 ABI.

```bash
source .venv/bin/activate
tools/build-host.sh
eidolon doctor --preview
eidolon preview tests/fixtures/desktop.conf --backend nested
python tools/verify-previews.py
```

The build writes only to the virtual environment's `libexec/eidolon`. For a private build on Arch, extract verified distribution packages for `wlroots0.20` and `libliftoff` to the same temporary directory, then pass its `usr` directory to `tools/build-host.sh`. The script copies those two shared libraries into the environment. Rebuild after replacing the virtual environment or changing the wlroots ABI. The wheel alone does not install a native host. The verification script renders nine synthetic pairs into a new temporary directory and checks for pixel differences.

Each state runs in a fresh bubblewrap mount, PID and network namespace. A small Wayland host supplies one surface and DMA-BUF feedback. Hyprland connects only to that host. Eidolon exposes the GPU render node, system libraries, fonts and read-only device metadata. It supplies private home, temporary and runtime directories. No host Wayland socket, D-Bus session, input devices, DRM card nodes, user profiles or startup scripts are mounted. The supervisor verifies socket peer credentials, checks the virtual output and configuration, waits for three mapped windows with stable placement and focus, and runs grim against the child display. Timeouts terminate the dedicated process group. The PID namespace contains descendants. A render node still shares GPU resources and drivers with the system.

Only bounded visual literals from an explicit registry are serialized into new Lua. The sample clients receive synthetic data and an optional decoded local wallpaper. No source configuration, user Lua, executable directives, plugins or real application sessions are loaded. Choose a PNG, JPEG or WebP wallpaper up to 16 megapixels.

### Coverage and limits

- The scene supports inner and outer gaps, border width and colors including gradients, rounding and rounding power, opacity, shadows, blur, inactive dimming and selected dwindle and master options. A fullscreen opacity change uses the Files window fullscreen. The terminal has a translucent background so blur is visible. The supported Hyprlang rule subset accepts exact titles, for example `windowrule = match:title Files, rounding 24`. Targets are Workspace, Terminal and Files. Effects are rounding or border_size.
- Nested rendering uses **one** virtual output. Resolution, scale and a single `transform` option are supported. Use simulation for multi-output arrangements. Automatic modes use the active size if known or 1600×900, and automatic scale uses 1. Preview limits are 3840 per side, 5.2 million physical pixels, 8.5 million logical pixels and scales from 0.5 to 4. Nested windows need at least 640×360 logical pixels. A compositor may negotiate a different mode, in which case capture is rejected.
- A rendered mode says nothing about physical support. Check the independently reported monitor modes. A static screenshot cannot show refresh rate, timing, animations, input behavior or startup effects. Disabled effects, inactive layouts, unsupported rules and dynamic expressions can limit a comparison. A preview demonstrates the selected sample scene, not an exact replica of a shell, panel or personal workspace.

### Viewer and terminal

`--open` uses `xdg-open`. The HTML comparison works offline without a server. Left and right select individual states, Space toggles side by side and slider, S selects the slider, F toggles fullscreen, 0 fits the images and 1:1 restores original pixels. Drag the divider, drag the image to pan, and use the wheel or + and − to zoom. Escape exits fullscreen or closes the tab where allowed. The viewer cannot change a draft.

Kitty uses `kitten icat` after a terminal and protocol check. Wide terminals show the comparison, while narrower terminals stack individual images. Edit sessions remove their own image IDs. SSH, multiplexers, pipes, missing utilities and unsupported terminals use text and file paths. Set `display = "text"` to suppress inline images.

### Troubleshooting

`doctor` checks installed tools and read-only session information. `doctor --preview` also attempts one isolated screenshot. If the probe fails, check bubblewrap user namespace support, `/dev/dri/renderD128`, the system Python bindings and the native host build. Do not grant access to DRM card devices or the active desktop socket. Use `--backend simulated` when the required isolation or GPU access is unavailable.

On the tested machine standalone Hyprland without a Wayland host failed with `CBackend::create() failed!`. Headless Sway advertised xdg_wm_base v5 and Weston advertised wl_compositor v5. Aquamarine requested v6 of those interfaces. The dedicated host provides both v6 interfaces without exposing a live compositor. See the upstream [Hyprland backend setup](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/Compositor.cpp), [Aquamarine startup](https://github.com/hyprwm/aquamarine/blob/v0.16.0/src/backend/Backend.cpp) and [Kitty icat reference](https://sw.kovidgoyal.net/kitty/kittens/icat/).

## Settings and optional AI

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
enabled = true
backend = "auto"
display = "auto" # auto, inline, viewer or text
comparison = "slider" # slider, side, before or after
open_image = false
auto_preview = true
keep_images = false
timeout = 15
wallpaper = ""

[ui]
theme = "tokyo-night" # tokyo-night, native or light
compact = true
show_existing_issues = false
```

Rich adapts to terminal color support and preserves the terminal background. Set `NO_COLOR` or pass `--no-color` for plain output.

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
ruff check
python -m build
```

Hyprland parsing lives in `eidolon/adapters/hyprland`. File transactions are in `eidolon/storage.py`, AI providers in `eidolon/ai.py`, CLI flows in `eidolon/core.py` and `eidolon/cli.py`, and image generation in `eidolon/scene.py` and `eidolon/preview.py`.

## Privacy and limits

Normal use works offline without an API key. Compositor queries use read-only JSON commands. Configuration contents are never executed. AI calls require explicit enablement. Live desktop screenshots require the explicit screenshot command. Eidolon reduces risk and reports uncertainty. Review proposed settings before applying them.

## License

MIT. See [LICENSE](LICENSE).
