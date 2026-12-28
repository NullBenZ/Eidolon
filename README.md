# Subaru

A local-first configuration analyzer, previewer and recovery tool for Hyprland.

Open `subaru` to check a configuration, follow a value to its source and try a change in a private draft. Compare the result, read the exact diff and decide whether to save it. Saved changes have a checkpoint history.

![Subaru home in Kitty with a disposable Hyprlang configuration](docs/home.png)

## Install

Use Linux with Python 3.10 or newer, venv and pip. Static checks work without a running desktop. From a checkout containing Subaru, run the installer below. The [upstream repository](https://github.com/NullBenZ/Eidolon) still uses the Eidolon name.

```sh
./install.sh standard
export PATH="$HOME/.local/bin:$PATH"
subaru doctor
```

The installer manages a virtual environment under `$XDG_DATA_HOME/subaru/venv` (default `~/.local/share/subaru/venv`) and a link in `~/.local/bin`. It leaves shell profiles and system packages alone. Use `--dry-run` to inspect the target. Repeat the command after updating the checkout. A smaller mode leaves previously installed extras in place.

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
subaru check "$lab/hyprland.conf"
subaru watch "$lab/hyprland.conf" --backend simulated
```

Choose **Appearance**, change a gap or corner radius and review the diff. Use `/discard` to leave the original files alone. Run `subaru` in an interactive terminal to open the home menu, or `subaru tui PATH` to select a particular root.

![Changing outer gaps from 5 to 40 in Kitty with two isolated Hyprland frames and synthetic clients](docs/appearance.png)

## Interactive workflow

Type `/` to browse commands, Tab to complete, Enter to select, Esc to go back, F1 for help and Ctrl+D with empty input to exit.

| Goal | Commands |
| --- | --- |
| Inspect files and findings | `/analyze PATH`, `/check`, `/errors`, `/warnings`, `/unknown`, `/coverage` |
| Inspect evidence and corrections | `/explain`, `/fix`, `/acknowledged` |
| Edit a private draft | `/edit`, `/watch`, `/files`, `/options`, `/appearance` |
| Review or close | `/changes`, `/review`, `/diff`, `/preview`, `/apply`, `/discard`, `/stop` |
| Check recovery and preferences | `/history`, `/undo`, `/recover`, `/settings`, `/doctor` |

In the appearance editor, use ← and → to adjust a value, Shift for larger steps, Space to toggle, Enter for precise input, R to reset and P to compare. The built-in editor saves to the draft with Ctrl+S. The live workspace tracks saves across files, including atomic replacements. Ctrl+Z and Ctrl+Y undo and redo draft edits. External editing uses `--editor`, the configured command, `VISUAL`, `EDITOR` or Nano.

Try `set rounding to 12` offline. Use `/options` to search declarations by name, category or file and inspect shared consumers. After `/watch`, finish the workspace before opening history. Ctrl+Z changes only draft history.

In `/settings`, choose **Appearance** to preview a theme or background. Enter saves and Esc cancels. The default uses the terminal background. Adaptive adds surfaces to controls and charcoal paints a solid background. Window opacity and blur belong to the terminal and compositor. Use the mono palette, `NO_COLOR`, ASCII artwork or minimal mode as needed.

## Command line and analysis

```sh
subaru --help
subaru analyze "$lab/hyprland.conf" --verbose
subaru check "$lab/hyprland.conf" --json
subaru coverage "$lab/hyprland.conf" --details
subaru edit "$lab/style.conf" --root "$lab/hyprland.conf" --no-ai
```

Use `check` for problems, `analyze` for a source overview and `coverage --live` for observable runtime comparisons. Add `--verbose` to inspect individual checks. `doctor` discovers capabilities and `doctor --preview` tests the private compositor.

Use explicit paths when multiple roots exist. Without a path, Subaru looks for a Hyprland configuration under the XDG configuration directory. Check and analyze return a nonzero exit status for errors. JSON reports can contain source lines and paths.

- **Hyprlang** scanning follows relative paths, ordered globs, variables, nested sections, shortcuts, monitor rules and common conditional forms. Repeated declarations and their source locations remain inspectable.
- **Lua** uses Tree-sitter and bounded interpretation of supported expressions, tables, loops, local helpers and modules. The analyzer never runs a Lua VM or launches commands from the configuration. Dynamic behavior, plugins and unsupported code can remain unknown.
- **Validation** uses local rules, installed stubs, bundled Hyprland 0.54.0 and 0.57.2 metadata and available read-only IPC. Severity and confidence are separate. A verified finding applies to the stated check. `LIKELY` and `UNKNOWN` call for review. Coverage counts encountered declarations. `--live` compares selected values with the running session.
- **Review** compares effective values, source dependencies, overrides, ordering and newly introduced issues. Inspect the raw diff whenever behavior is uncertain. A proposed correction still requires review and an explicit save.

`analyze --json` adds source chains, literal spans, affected record IDs, validation status and preview support to the check snapshot. Byte ranges use UTF-8 and exclude the end offset. Lines and columns start at one. An editable record has at least one directly replaceable literal. Indirect edits require review of the origin and its consumers. Neither count grants temporary application permission.

`coverage --json` separates parsed syntax, recognized categories and static resolution. Each encountered record receives one validation status. Validation includes failed checks. A callback can have a known registration and unknown future effects. Live comparison counts repeated bindings, reports observable action matches separately and leaves opaque callbacks inconclusive. A fallback monitor rule does not establish the physical mode.

## Visual previews

```sh
printf 'general:gaps_out=36\nsource=style.conf\n' > "$lab/changed.conf"
subaru preview "$lab/changed.conf" --before "$lab/hyprland.conf" \
  --backend simulated --output "$lab/compare.png" --no-open
```

The comparison writes two individual images, a side-by-side PNG and a self-contained HTML viewer. Choose unused paths. Open `compare.html` locally to drag the divider or press Space to switch views. Direct Kitty sessions can display live PNG pairs inside the workspace and enlarge frames with `kitten icat`. Other terminals use cell-based thumbnails or text. For a portable comparison save the PNG or HTML from the preview menu.

| Backend | Behavior |
| --- | --- |
| `simulated` | Pillow illustration of supported visual settings |
| `nested` | Genuine isolated Hyprland capture. Fails if unavailable |
| `auto` | Attempts nested rendering, with a labeled simulation fallback |

### Native requirements

The private host targets wlroots 0.20.x. Building requires a C compiler, pkg-config, wayland-scanner, Wayland server and protocols, pixman, libdrm, EGL and GLES2 development files. On Arch x86_64, `--arch-bundle` fetches pinned wlroots and libliftoff packages, checks hashes and signatures against the Arch keyring, and keeps the libraries and licenses user-local.

Runtime needs bubblewrap with user namespaces, Hyprland with Lua support, hyprctl, grim, a usable DRM render node with DMA-BUF and GLES2, and system Python with GTK 3, PyGObject, GtkLayerShell, Cairo and Pillow. GPU and compositor compatibility varies.

```sh
subaru setup native --check
subaru setup native                    # or add --arch-bundle on Arch x86_64
subaru doctor --gpu
subaru preview "$lab/hyprland.conf" --backend nested --output "$lab/native.png"
```

The sandbox receives generated visual settings and synthetic clients, with a private runtime, network and PID namespace. Its device access uses a render node. It has no physical display control or user session socket. The live workspace keeps its private compositor across supported updates. Geometry changes may restart it. Use `/refresh` to retry a stale frame.

A scene can span up to three virtual outputs with fractional scale and rotation, subject to size and geometry limits. Select one with `--monitor NAME`. Use `--frames NEW_DIRECTORY` for eight half-size samples of a supported window-opening animation. A still frame cannot verify physical modes, refresh rates, startup commands or arbitrary rules. The separate `screenshot OUTPUT.png` command explicitly captures the active desktop with grim.

## Checkpoints

Use `/history` to create a manual checkpoint, search saved changes, compare sources and prepare a restoration draft. The scope is the configuration graph, including loaded external sources. Review the file list before saving a snapshot. Checkpoint descriptions and source files can be sensitive.

```sh
subaru checkpoint create "$lab/hyprland.conf" --description "Before layout changes"
subaru history --root "$lab/hyprland.conf"
subaru checkpoint show "$id"
subaru checkpoint restore "$id"
```

Set `id` to the full identifier printed by history. Manual checkpoints target the saved files, replacing later edits after review. Change checkpoints target the state **before** the operation. Append `--select general.gaps_out` to reverse just that setting in a change checkpoint. Repeat `--select` for more settings. Only uniquely resolved direct appearance literals with matching applied values qualify. Inspect other edits manually. The CLI prints a draft by default. `--apply` requires typed confirmation. An applied restoration creates its own checkpoint.

When enough source evidence remains, **Regenerate appearance** renders with today's renderer, layout and wallpaper. Historical pixels are never captured automatically. Private records live in `$XDG_STATE_HOME/subaru/checkpoints`. Keep the adjacent backups too. `subaru checkpoint prune` previews eligible private records beyond the configured age or count. Add `--apply` to remove them. The defaults are 90 days and 100 records. Pinned manual checkpoints, the latest verified state per root and adjacent backups stay in place.

## Saves, trials and recovery

Applying a draft writes adjacent backups, checks for conflicts and replaces each target atomically. A multi-file operation uses a journal because separate renames can be interrupted. The TUI offers selective restoration. `subaru undo PATH` restores the most recent unused backup and preserves the displaced file. Keep an independent backup of important configurations.

An **armed trial writes real files** and may reload a verified original compositor. The following example is file-only. Keep the same state directory and the session signature unset throughout the exercise.

```sh
(
  unset HYPRLAND_INSTANCE_SIGNATURE
  export XDG_STATE_HOME="$lab/state"
  subaru try "$lab/hyprland.conf" --editor 'sed -i s/=8/=12/' --timeout 15
  subaru status
  subaru history
)
```

Type `TRY` to arm the independent watchdog. Use K then Enter to keep, R then Enter to restore, or let the deadline expire. The TUI offers `/try`, `/confirm` and `/rollback`. Both complete graphs must qualify. Trials accept restricted literal appearance settings and unchanged simple Hyprlang sources, or canonical single-file Lua assignments. They reject commands, variables, plugins and dynamic code.

Use `subaru status` to inspect pending work, `subaru rollback` to stop a trial and `subaru recover` for interrupted transactions. Startup may reconcile an expired trial. External changes, unverifiable backups or lost access can require manual recovery. Preserve the shared journal under `$XDG_STATE_HOME/eidolon` (default `~/.local/state/eidolon`) and inspect affected files before retrying.

## Migrating from Eidolon

Run `subaru status` first. Keep the old installation and its environment available until any pending trial is resolved. Both names share the journal, transaction lock and trial events. Older adjacent backups are available through `/undo`. Verified native builds and cached dependencies can remain in place.

`subaru migrate` previews preference and acknowledgement migration. `subaru migrate --apply` creates missing Subaru files when safe, verifies them and preserves the originals. Conflicts require manual review. The copy contains validated fields and the name of the credential variable. Keep any comments in the original. Without migration, missing Subaru preferences fall back to the old locations and preference edits use the active file.

The user installer adds an `eidolon` compatibility link when the name is free. Existing launchers keep their owners. The Python distribution exposes `subaru` only. Update scripts and editor commands during the pre-1.0 transition. Retirement of the alias will be announced separately.

## Editor integrations

Run `subaru lsp --stdio` through an LSP client. The server supports unsaved buffers, diagnostics, completion, hover, navigation, symbols and versioned edits. Rename is limited to a single resolved Hyprlang variable with all affected buffers open. Open only the trusted configuration folder.

- **Neovim 0.11+**. With `subaru` on PATH, run `:luafile /path/to/checkout/editors/subaru.lua` before opening a file beneath a Hyprland root. Try `K`, `:SubaruCoverage`, `:SubaruPreview` and `:SubaruCompare`.
- **VS Code or Code OSS**. Run `npm ci --ignore-scripts --prefix editors/vscode` from the checkout. Launch `code --user-data-dir "$(mktemp -d)" --extensions-dir "$(mktemp -d)" --extensionDevelopmentPath="$PWD/editors/vscode" "$lab"` with the appropriate executable. Trust only your own fixture. Set `subaru.executable` if the editor cannot find the installed command.

## Settings, AI and privacy

Ordinary analysis, editing and previews work offline. Settings live in `$XDG_CONFIG_HOME/subaru/config.toml` (default `~/.config/subaru/config.toml`). Use `/settings` or edit a TOML file.

```toml
[preview]
backend = "auto"
debounce_ms = 80
live_window = false

[ai]
enabled = false
provider = "openai-compatible"
model = ""
base_url = ""
api_key_env = "SUBARU_API_KEY"
```

AI is optional and disabled by default. Supported providers include OpenAI-compatible endpoints, OpenAI, Responses, Anthropic, Gemini, OpenRouter and Ollama. Set the endpoint and model deliberately and keep credentials in the named environment variable. When enabled, explanations and `subaru suggest PATH "request"` can send request text, selected settings or finding details to the configured service. Keep secrets out of requests. AI replies never decide validation results. Visual proposals are restricted to supported Hyprlang literals or an existing direct Lua appearance literal in the selected file. Lua proposals use the same validated byte edits as local adjustments.

## Troubleshooting and development

- Missing TUI or LSP dependencies usually mean the wrong installation is on PATH. Check `command -v subaru` and `subaru setup --check`.
- If rendering fails, use `subaru doctor --preview`, check the GTK bindings and render node, and rebuild with `subaru setup native --rebuild` plus the bundle flag if needed. Avoid granting access to a physical DRM card.
- If the live viewer is unavailable, use an explicit output file or check the graphical session. Avoid overwriting old exports.
- `subaru setup native --clean` removes verified managed native builds. To remove the script installation, first verify the launcher symlink and the environment's `.subaru` marker. Preserve settings, state, exports and backups separately.

For development run `./install.sh dev`, then use its Python environment for `python -m pytest`, `ruff check .`, `mypy subaru`, `python -m build` and `python tools/benchmark.py`. The optional GPU checks are `python tools/verify-previews.py` and `python tools/verify-live.py`. Both use disposable inputs.

## License

Subaru uses the [MIT license](LICENSE). Bundled Hyprland metadata retains the [upstream BSD 3-Clause notice](subaru/schema/LICENSE-Hyprland.txt).
