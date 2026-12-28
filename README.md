# Eidolon

Eidolon helps you review Hyprland configuration changes before you save them. It follows included files, shows which values take effect, and lets you compare a draft with the original in a private Hyprland session or a local simulation.

![Two frames captured from one private Hyprland compositor with synthetic windows](docs/live-comparison.png)

[Watch a sequence of saved drafts](docs/live-drafts.mp4) · [Compare outer gaps](docs/gaps-out.png) · [Browse terminal screenshots](docs/terminal/)

## Install

Use Linux with Python 3.10 or newer, venv and pip. Static checks work without a running desktop. Run these commands from a checkout.

```sh
git clone https://github.com/NullBenZ/Eidolon.git
cd Eidolon
./install.sh standard
export PATH="$HOME/.local/bin:$PATH"
eidolon doctor
```

The installer manages a virtual environment under `$XDG_DATA_HOME/eidolon/venv` (default `~/.local/share/eidolon/venv`) and a link in `~/.local/bin`. It leaves shell profiles and system packages alone. Use `--dry-run` to inspect the target. Repeat the command after updating the checkout. A smaller mode leaves previously installed extras in place.

| Mode | Includes |
| --- | --- |
| `minimal` | CLI, analysis, review, backups, simulated images and offline viewer |
| `standard` | Adds Textual, TOML editing and the optional AI HTTP client |
| `full` | Adds a native host build and preview probe. On Arch x86_64 use `./install.sh full --arch-bundle` for private wlroots libraries |
| `lsp` | Core tools and the pygls language server |
| `dev` | Editable installation with all Python extras and developer tools |

For the TUI and language server together, install `python -m pip install '.[tui,lsp]'` in a dedicated virtual environment. Add the `ai` extra for HTTP providers.

## Try a disposable configuration

```sh
lab=$(mktemp -d)
printf 'general:gaps_out=8\nsource=style.conf\n' > "$lab/hyprland.conf"
printf 'decoration:rounding=6\n' > "$lab/style.conf"
eidolon check "$lab/hyprland.conf"
eidolon watch "$lab/hyprland.conf" --backend simulated
```

Choose **Appearance**, change a gap or corner radius and review the diff. Use `/discard` to leave the original files alone. Run `eidolon` in an interactive terminal to open the home menu, or `eidolon tui PATH` to select a particular root.

![Eidolon home menu](docs/terminal/home-80x24.png)

## Interactive workflow

Type `/` to browse commands, Tab to complete, Enter to select, Esc to go back, F1 for help and Ctrl+D with empty input to exit.

| Goal | Commands |
| --- | --- |
| Inspect files and findings | `/analyze PATH`, `/check`, `/errors`, `/warnings`, `/unknown`, `/coverage` |
| Inspect evidence and corrections | `/explain`, `/fix`, `/acknowledged` |
| Edit a private draft | `/edit`, `/watch`, `/files`, `/appearance` |
| Review or close | `/changes`, `/review`, `/diff`, `/preview`, `/apply`, `/discard`, `/stop` |
| Check recovery and preferences | `/history`, `/undo`, `/recover`, `/settings`, `/doctor` |

In the [appearance editor](docs/terminal/live-appearance-100x30.png), use ← and → to adjust a value, Shift for larger steps, Space to toggle, Enter for precise input, R to reset and P to compare. The [built-in editor](docs/terminal/live-editor-80x24.png) saves to the draft with Ctrl+S. The live workspace tracks saves across files, including atomic replacements. Ctrl+Z and Ctrl+Y undo and redo draft edits. External editing uses `--editor`, the configured command, `VISUAL`, `EDITOR` or Nano.

## Command line and analysis

```sh
eidolon --help
eidolon analyze "$lab/hyprland.conf" --verbose
eidolon check "$lab/hyprland.conf" --json
eidolon coverage "$lab/hyprland.conf" --details
eidolon edit "$lab/style.conf" --root "$lab/hyprland.conf" --no-ai
```

Use explicit paths when multiple roots exist. Without a path, Eidolon looks for a Hyprland configuration under the XDG configuration directory. Check and analyze return a nonzero exit status for errors. JSON reports can contain source lines and paths.

- **Hyprlang** scanning follows relative paths, ordered globs, variables, nested sections, shortcuts, monitor rules and common conditional forms. Repeated declarations and their source locations remain inspectable.
- **Lua** uses Tree-sitter and bounded interpretation of supported expressions, tables, loops, local helpers and modules. The analyzer never runs a Lua VM or launches commands from the configuration. Dynamic behavior, plugins and unsupported code can remain unknown.
- **Validation** uses local rules, installed stubs, bundled Hyprland 0.54.0 and 0.57.2 metadata and available read-only IPC. Severity and confidence are separate. A verified finding applies to the stated check. `LIKELY` and `UNKNOWN` call for review. Coverage counts encountered declarations. `--live` compares selected values with the running session.
- **Review** compares effective values, source dependencies, overrides, ordering and newly introduced issues. Inspect the raw diff whenever behavior is uncertain. A proposed correction still requires review and an explicit save.

`analyze --json` adds source chains, literal spans, affected record IDs, validation status and preview support to the check snapshot. Byte ranges use UTF-8 and exclude the end offset. Lines and columns start at one. An editable record has at least one directly replaceable literal. Indirect edits require review of the origin and its consumers. Neither count grants temporary application permission.

`coverage --json` separates parsed syntax, recognized categories and static resolution. Each encountered record receives one validation status. Validation includes failed checks. A callback can have a known registration and unknown future effects. Live comparison counts repeated bindings, reports observable action matches separately and leaves opaque callbacks inconclusive. A fallback monitor rule does not establish the physical mode.

## Visual previews

```sh
printf 'general:gaps_out=36\nsource=style.conf\n' > "$lab/changed.conf"
eidolon preview "$lab/changed.conf" --before "$lab/hyprland.conf" \
  --backend simulated --output "$lab/compare.png" --no-open
```

The comparison writes two individual images, a side-by-side PNG and a self-contained HTML viewer. Choose unused paths. Open `compare.html` locally to drag the divider or press Space to switch views. Kitty can display previews with `kitten icat` on a supported local terminal. Pipes, SSH and multiplexers use text and file paths.

| Backend | Behavior |
| --- | --- |
| `simulated` | Pillow illustration of supported visual settings |
| `nested` | Genuine isolated Hyprland capture. Fails if unavailable |
| `auto` | Attempts nested rendering, with a labeled simulation fallback |

### Native requirements

The private host targets wlroots 0.20.x. Building requires a C compiler, pkg-config, wayland-scanner, Wayland server and protocols, pixman, libdrm, EGL and GLES2 development files. On Arch x86_64, `--arch-bundle` fetches pinned wlroots and libliftoff packages, checks hashes and signatures against the Arch keyring, and keeps the libraries and licenses user-local.

Runtime needs bubblewrap with user namespaces, Hyprland with Lua support, hyprctl, grim, a usable DRM render node with DMA-BUF and GLES2, and system Python with GTK 3, PyGObject, GtkLayerShell, Cairo and Pillow. GPU and compositor compatibility varies.

```sh
eidolon setup native --check
eidolon setup native                    # or add --arch-bundle on Arch x86_64
eidolon doctor --gpu
eidolon preview "$lab/hyprland.conf" --backend nested --output "$lab/native.png"
```

The sandbox receives generated visual settings and synthetic clients, with a private runtime, network and PID namespace. Its device access uses a render node. It has no physical display control or user session socket. The live workspace keeps its private compositor across supported updates. Geometry changes may restart it. Use `/refresh` to retry a stale frame.

A scene can span up to three virtual outputs with fractional scale and rotation, subject to size and geometry limits. Select one with `--monitor NAME`. Use `--frames NEW_DIRECTORY` for eight half-size samples of a supported window-opening animation. A still frame cannot verify physical modes, refresh rates, startup commands or arbitrary rules. The separate `screenshot OUTPUT.png` command explicitly captures the active desktop with grim.

## Saves, trials and recovery

Applying a draft writes adjacent backups, checks for conflicts and replaces each target atomically. A multi-file operation uses a journal because separate renames can be interrupted. The TUI offers selective restoration. `eidolon undo PATH` restores the most recent unused backup and preserves the displaced file. Keep an independent backup of important configurations.

An **armed trial writes real files** and may reload a verified original compositor. The following example is file-only. Keep the same state directory and the session signature unset throughout the exercise.

```sh
(
  unset HYPRLAND_INSTANCE_SIGNATURE
  export XDG_STATE_HOME="$lab/state"
  eidolon try "$lab/hyprland.conf" --editor 'sed -i s/=8/=12/' --timeout 15
  eidolon status
  eidolon history
)
```

Type `TRY` to arm the independent watchdog. Use K then Enter to keep, R then Enter to restore, or let the deadline expire. The TUI offers `/try`, `/confirm` and `/rollback`. Both complete graphs must qualify. Trials accept restricted literal appearance settings and unchanged simple Hyprlang sources, or canonical single-file Lua assignments. They reject commands, variables, plugins and dynamic code.

Use `eidolon status` to inspect pending work, `eidolon rollback` to stop a trial and `eidolon recover` for interrupted transactions. Startup may reconcile an expired trial. External changes, unverifiable backups or lost access can require manual recovery. Preserve the journal under `$XDG_STATE_HOME/eidolon` (default `~/.local/state/eidolon`) and inspect affected files before retrying.

## Editor integrations

Run `eidolon lsp --stdio` through an LSP client. The server supports unsaved buffers, diagnostics, completion, hover, navigation, symbols and versioned edits. Rename is limited to a single resolved Hyprlang variable with all affected buffers open. Open only the trusted configuration folder.

- **Neovim 0.11+**. With `eidolon` on PATH, run `:luafile /path/to/Eidolon/editors/eidolon.lua` before opening a file beneath a Hyprland root. Try `K`, `:EidolonCoverage`, `:EidolonPreview` and `:EidolonCompare`.
- **VS Code or Code OSS**. Run `npm ci --ignore-scripts --prefix editors/vscode` from the checkout. Launch `code --user-data-dir "$(mktemp -d)" --extensions-dir "$(mktemp -d)" --extensionDevelopmentPath="$PWD/editors/vscode" "$lab"` with the appropriate executable. Trust only your own fixture. Set `eidolon.executable` if the editor cannot find the installed command.

## Settings, AI and privacy

Ordinary analysis, editing and previews work offline. Settings live in `$XDG_CONFIG_HOME/eidolon/config.toml` (default `~/.config/eidolon/config.toml`). Use `/settings` or edit a TOML file.

```toml
[preview]
backend = "auto"
debounce_ms = 80
live_window = true

[ai]
enabled = false
provider = "openai-compatible"
model = ""
base_url = ""
api_key_env = "EIDOLON_API_KEY"
```

AI is optional and disabled by default. Supported providers include OpenAI-compatible endpoints, OpenAI, Responses, Anthropic, Gemini, OpenRouter and Ollama. Set the endpoint and model deliberately and keep credentials in the named environment variable. When enabled, explanations and `eidolon suggest PATH "request"` can send request text, selected settings or finding details to the configured service. Keep secrets out of requests. AI replies never decide validation results. Visual proposals are restricted to supported Hyprlang literals or an existing direct Lua appearance literal in the selected file. Lua proposals use the same validated byte edits as local adjustments.

## Troubleshooting and development

- Missing TUI or LSP dependencies usually mean the wrong installation is on PATH. Check `command -v eidolon` and `eidolon setup --check`.
- If rendering fails, use `eidolon doctor --preview`, check the GTK bindings and render node, and rebuild with `eidolon setup native --rebuild` plus the bundle flag if needed. Avoid granting access to a physical DRM card.
- If the live viewer is unavailable, use an explicit output file or check the graphical session. Avoid overwriting old exports.
- `eidolon setup native --clean` removes verified managed native builds. To remove the script installation, first verify the launcher symlink and the environment's `.eidolon` marker. Preserve settings, state, exports and backups separately.

For development run `./install.sh dev`, then use its Python environment for `python -m pytest`, `ruff check .`, `mypy eidolon`, `python -m build` and `python tools/benchmark.py`. The optional GPU checks are `python tools/verify-previews.py` and `python tools/verify-live.py`. Both use disposable inputs.

## License

Eidolon uses the [MIT license](LICENSE). Bundled Hyprland metadata retains the [upstream BSD 3-Clause notice](eidolon/schema/LICENSE-Hyprland.txt).
