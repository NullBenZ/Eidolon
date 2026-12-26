# Eidolon

**See the consequences before you commit the change.**

Eidolon is an offline-first Linux configuration analyzer. Its Hyprland adapter traces sourced files, parses legacy Hyprlang and Lua configuration without running it, compares temporary drafts with the current configuration, and checks changes against local rules and read-only Hyprland data. Applying changes requires an explicit prompt. AI explanations are optional and never determine validation results.

[Architecture](ARCHITECTURE.md) · [Learning map](LEARNING_MAP.md) · [Verification notes](IMPLEMENTATION_STATUS.md)

## Install

Use Linux with Python 3.10+ and its venv and pip modules. The installer works from a checkout, installs for the current user and never changes shell profiles or system packages.

```bash
git clone https://github.com/NullBenZ/Eidolon.git
cd Eidolon
./install.sh
export PATH="$HOME/.local/bin:$PATH"
eidolon
eidolon doctor
eidolon check
```

The export affects the current shell only. Skip it when the directory is already on PATH. Run the following alternatives from the checkout.

| Command | What it installs |
| --- | --- |
| `./install.sh minimal` | Static analysis, editing, undo, Pillow simulation and offline comparisons |
| `./install.sh standard` | Default mode. Adds the terminal UI and HTTP client for optional AI |
| `./install.sh full` | Standard plus a system-linked native host build and real capture probe |
| `./install.sh full --arch-bundle` | Full with a signed private wlroots and libliftoff build on Arch x86_64 |
| `./install.sh lsp` | Core and pygls without Textual or HTTP providers |
| `./install.sh dev` | Editable package, terminal UI, AI client, pygls, tests, Ruff, mypy, coverage and build tools |

Use `--dry-run` to check the target without writing or `--non-interactive` for automation. Set `PYTHON` to choose the interpreter. Repeating the installer reuses the managed environment and skips unchanged installations. Installing minimal over standard leaves previously installed optional packages in place. For an independent minimal installation, `pipx install .` is another option. Run `eidolon setup --check` for the dependency inventory. Analysis works without a Hyprland session.

### Upgrades and removal

After updating the sources, repeat the same install command. For a preexisting editable checkout, retain the current environment and run

```bash
source .venv/bin/activate
python -m pip install -e '.[dev]'
eidolon setup native --arch-bundle
eidolon doctor --preview
```

Omit `--arch-bundle` with compatible system development files. The old environment's `libexec/eidolon` remains a fallback when no managed build is selected. Its original binary may only work with the device it was compiled for.

Run `eidolon setup native --clean` to remove verified managed builds. It leaves modified and unrelated files, the old environment and cache intact. For pipx use `pipx uninstall eidolon`. For the script, remove only its symlink `~/.local/bin/eidolon` after checking `readlink`, then its marked `${XDG_DATA_HOME:-$HOME/.local/share}/eidolon/venv`. Optional downloads and requested images are under `${XDG_CACHE_HOME:-$HOME/.cache}/eidolon`. Preserve any desired exports before clearing the cache. Settings and adjacent file backups are independent of uninstallation.

## Interactive mode

Run `eidolon` in a terminal, or start with `eidolon tui PATH` to choose a configuration. The header reports the installed version, detected root, editor and preview prerequisites. “Native host · untested” is an installation check. Only a successful isolated capture earns the compositor-rendered label. Startup never contacts a provider or launches a compositor.

![Eidolon home in an 80 by 24 terminal](docs/terminal/home-80x24.png)

Select **Check configuration**. Open an error, expand a group and inspect the actual source line. **Evidence and advice** shows confidence, the rule, recommendations and related declarations. Repeated shortcuts can run multiple actions. Eidolon keeps press and release handlers and submaps distinct. Acknowledging an ambiguous warning leaves the original counts and safety checks intact. **Ignore this session** expires on exit. Persistent acknowledgements store hashes under `$XDG_STATE_HOME/eidolon` (default `~/.local/state/eidolon`). Changed declarations or evidence can bring a warning back. Use `/acknowledged` to restore it. Errors always remain visible.

| Key | In the session |
| --- | --- |
| ↑ ↓, Enter | Move and select. In the composer, recall slash commands or submit input. |
| /, Tab, Esc | Search commands, complete a name, dismiss a list or go back |
| F1 or ? | Open keyboard and command help from an empty composer |
| Home, End, Ctrl+← or Ctrl+→ | Move within input |
| Ctrl+J | Insert a line break. Bracketed paste also preserves newlines. |
| Ctrl+R, PgUp, PgDn | Recall a command, scroll through previous output |
| Ctrl+F, Enter | Search a diff or report, advance to the next match. Use ← and → for long lines. |
| Ctrl+C, Ctrl+L | Cancel input or work, clear visible history |
| Ctrl+D | Exit from empty input. Pending drafts offer review or discard. |

### Session commands

| Task | Commands |
| --- | --- |
| Analyze and inspect | `/check`, `/analyze [PATH]`, `/errors`, `/warnings`, `/unknown`, `/acknowledged`, `/explain [SETTING]`, `/coverage` |
| Prepare changes | `/edit [PATH]`, `/fix`, `/suggest [REQUEST]`, `/preview [PATH]` |
| Review a pending draft | `/review`, `/diff`, `/apply`, `/discard` |
| Temporary settings | `/try [PATH]`, `/confirm`, `/rollback`, `/recover` |
| Browse and recover | `/history`, `/undo` |
| Configure or troubleshoot | `/settings`, `/theme`, `/model`, `/doctor` |
| Navigate | `/home`, `/help`, `/clear`, `/exit` |

Type a path literally after a space, including spaces in filenames. Run `/check` to refresh after an external edit. The file picker searches the loaded include graph. It shows errors and warnings, parent files and links. Use `eidolon tui --editor 'vim -Nu NONE'` to override the configured editor. Eidolon suspends the interface during editing. The editor receives a private copy of one file. Select **Edit again** to keep working on the same draft.

Try `set rounding to 12` or `change my gaps to 20` (outer gaps). These requests use local literal transformations, including supported existing Lua literals. Missing program fixes offer installed alternatives for simple standalone commands. Commands with arguments, shell syntax or indirect values need manual review. No packages are installed. Every staged change runs the analyzer again.

![A temporary gaps change under review](docs/terminal/review-100x30.png)

Choose **View raw diff** or **Preview changes**. Auto preview can be disabled under **Settings → Preview**. The backend label distinguishes simulation and genuine screenshots. **Rendering details** lists omissions. Use the offline HTML comparison or individual PNGs. Kitty display temporarily suspends the session and clears its image IDs on return. Save the HTML before exiting unless preview retention is enabled. Ctrl+C stops the private compositor. Other in-flight synchronous work can take until completion or timeout to release its worker. Cancelled results are ignored.

Applying requires a separate confirmation with Cancel selected first, then typing `APPLY`. A backup restoration requires `RESTORE`. The target and included files are checked again at save time. History also shows consumed backups and pre-undo records for inspection. Discarding a draft leaves the live files untouched.

Use `/model` to choose the provider, model, endpoint, timeout and **name** of the key environment variable. Check the endpoint before enabling AI. Test the connection explicitly or discover models on a loopback Ollama or OpenAI-compatible server. For other visual requests, enabled AI can propose restricted Hyprlang changes after a send confirmation. Rule explanations are labeled unverified. Neither action sends screenshots. The session retains up to 200 transcript entries and 100 slash command names in memory. It writes no prompt history. The interactive JSON export omits values and source text.

Use `/theme` for Midnight, terminal-native, light or monochrome colors. **Settings → Appearance** also offers automatic, truecolor, 256-color and basic ANSI modes, compact review and mascot controls. `NO_COLOR` and `eidolon tui --no-color` take precedence. Reset individual settings in their value menus. A default root takes effect on the next launch.

If bare `eidolon` prints help, check that both input and output are terminals and that `TERM` is set to a usable terminal type. For a minimal installation, install the `tui` extra or run `./install.sh standard`. If root discovery is ambiguous use `/analyze`. If the editor returns too soon, configure its wait flag. Use `/doctor` for dependencies and `eidolon doctor --preview` for an explicit capture test.

[More rendered terminal captures](docs/terminal/) cover the picker, grouped findings, diff, settings, preview, backups and exit prompt. All examples use a temporary test configuration.

## Live workspace

Choose **Live workspace** or enter `/watch` in the terminal UI. A separate GTK window shows the draft as you save. You can try it with an entirely disposable configuration.

```bash
work=$(mktemp -d)
printf 'monitor=,1280x800,0x0,1\ngeneral:gaps_out=5\ngeneral:border_size=2\ngeneral:col.active_border=rgb(bb9af7)\nsource=style.conf\n' > "$work/hyprland.conf"
printf 'decoration:rounding=8\ndecoration:inactive_opacity=0.85\ndecoration:blur:enabled=true\n' > "$work/style.conf"
eidolon watch "$work/hyprland.conf" --backend nested
```

Use `eidolon watch` for automatic discovery, `eidolon watch PATH` for another file or `eidolon watch "$work/style.conf" --root "$work/hyprland.conf" --backend simulated` without a native host. Watch requires the `tui` extra and a terminal. The optional window uses system Python with GTK 3, PyGObject and Cairo. See [Private compositor setup](#private-compositor-setup) for genuine captures. No extra Python packages are needed in an existing Phase 3.6 development install.

![Eidolon appearance controls in a 100 by 30 terminal](docs/terminal/live-appearance-100x30.png)

| Command | In a live session |
| --- | --- |
| `/watch [PATH]` | Start a workspace or return to its menu |
| `/appearance [CATEGORY]` | Adjust configured settings. Choose general, decoration, blur, shadow, layout or animations. |
| `/files`, `/edit [PATH]` | Select a draft, edit, see its temporary path, inspect its diff or reset it |
| `/check`, `/errors`, `/warnings`, `/fix` | Inspect the combined draft and stage literal corrections |
| `/preview`, `/refresh` | Reopen the viewer, compare or force a fresh analysis and frame |
| `/changes`, `/review`, `/diff` | Review semantic changes, new issues and individual or combined diffs |
| `/apply`, `/discard`, `/stop` | Confirm a save or close the session with a chance to review first |
| `/recover` | Outside the workspace, review recovery after an interrupted application |

### Adjust and edit

Move with ↑ ↓. Use ← → for one step, Shift for five steps, Space for a switch, Enter for a value or choices, R to reset an existing setting, P to compare and Esc to go back. Opacity steps are 0.01 and 0.05. Use the [color editor](docs/terminal/live-colors-80x24.png) for RGB and alpha channels, individual gradient stops or direct entry. Supported inputs include `rgb(112233)`, `rgba(112233ff)`, `0xff112233` and `rgb(112233) rgb(445566) 45deg`. Direct color entry also accepts `#RRGGBB` and `#RRGGBBAA`.

The options come from the detected schema and the bounded visual registry. Controls cover gaps, borders, rounding and power, opacity, dimming, blur, shadows and selected layouts. The scene is tiled and static. The animation switch edits the draft only. Fullscreen opacity needs a fullscreen scene, and animation styles and timings need manual editing. Shared variables, generated fields and computed Lua expressions can require manual edits. Inspect their source and affected settings before changing them. **Add setting to root draft** appends an explicit declaration only when absent and verifies the resulting effective value.

In the [built-in editor](docs/terminal/live-editor-80x24.png), Ctrl+F finds text, Ctrl+G jumps to a line and Ctrl+S saves to the private draft. Unsaved keystrokes stay in the buffer. Ctrl+Z and Ctrl+Y undo and redo within the buffer. In workspace menus these keys undo and redo saved draft revisions across files. **Draft history and reset** can reset the whole workspace. Outside the session `/undo` uses real backups.

External editing respects `--editor`, Eidolon settings, `VISUAL`, `EDITOR`, then Nano. Vim, Neovim and Nano take the terminal while watching continues in another thread. Code, Code-OSS, Codium, Sublime Text, gedit, Kate and Zed can run alongside Eidolon. Save and close external buffers before ending the session. A window may remain open after its temporary file has been removed.

### What the preview shows

![Two genuine frames from one isolated Hyprland instance](docs/live-comparison.png)

[Six-second sequence of actual captured frames](docs/live-drafts.mp4) · synthetic content, played at two frames per second. The player shows saved states, with no recording of the active desktop.

The private compositor stays alive across supported edits. Changing output geometry can require a new scene. **Nested** requests one to three virtual outputs and requires verified child sockets. **Simulated** uses Pillow. **Auto** can fall back to simulation. Choose Draft, Original, Compare or Fit in the viewer. Close the window independently and reopen it with `/preview`. Invalid visual values or syntax keep the last good image with a stale status. A missing program can still show up as an error while valid visuals update. Comments, keybindings and unchanged effective visuals skip capture.

The [integration report](IMPLEMENTATION_STATUS.md) compares startup and analysis against Phase 8.5 and records private GPU tests on Arch. Rebuild the native host after upgrading from a single-output version. Run `eidolon doctor --gpu` to see the selected build and verified render nodes.

If the viewer does not open, check the graphical session and system Python GTK bindings. `/preview` shows the private frame directory. `/refresh` retries after a failure. Check `eidolon doctor --preview` for native prerequisites. A separate `--backend simulated` session remains available. Preview settings are read when the workspace opens.

### Saving and recovery

Drafts cover the loaded include graph. Multiple paths to one canonical target share one draft. Includes still resolve beside their original source. New references to existing files are picked up on analysis. Creating arbitrary new destination files is outside the save workflow.

Review the changed files and diagnostics. Application starts on **Cancel** and requires typing `APPLY`. Eidolon rechecks original identities, content, graph and reviewed revision, stages every replacement and creates adjacent backups. Each rename is atomic individually. The set can be interrupted. A private journal in `$XDG_STATE_HOME/eidolon/transaction.json` (default `~/.local/state/eidolon`) identifies the exact staged writes and their backups. After an interrupted save, use `/recover`, inspect the paths and type `RESTORE`. Recovery skips unrelated changes and reports unresolved files. Preserve the journal and backups until they are reconciled.

Draft history is session-local. Normal shutdown removes the draft and frame directories. A hard kill can leave files under `$XDG_RUNTIME_DIR/eidolon/sessions` or the system temporary directory. Inspect and remove only abandoned session directories after checking no editor still needs them. Eidolon never auto-applies recovered data.

## Temporary appearance trial

Use `eidolon try PATH --root ROOT --timeout 30` for a file included by another root. Timeout is 5–120 seconds, default 15. Edit the temporary copy. Check the diff, type `TRY` and press Enter. At the countdown use `K` then Enter to keep or `R` then Enter to restore. Enter alone never confirms. An empty line waits for the deadline. End of input requests restoration. In the TUI choose **Try temporarily** from review or appearance, or use `/try` on a draft. `/try PATH` starts editing when there is no draft. Confirm with `/confirm` in that session or restore with `/rollback`.

```bash
lab=$(mktemp -d)
printf 'general:gaps_in=4\n' > "$lab/hyprland.conf"
env -u HYPRLAND_INSTANCE_SIGNATURE XDG_STATE_HOME="$lab/state" eidolon try "$lab/hyprland.conf" --editor 'sed -i s/=4/=8/'
XDG_STATE_HOME="$lab/state" eidolon history
```

The **entire** old and proposed graphs must contain only supported literal visual settings and simple unchanged .conf sources. Lua trials accept only canonical single-file `hl.config` lines generated by Eidolon. Commands, plugins, variables, conditional branches, monitors and arbitrary Lua are excluded. Use isolated preview for mixed graphs. A session signature requires a verifiable watched root. Reload checks the original PID, socket and peer. Without a signature the trial replaces files only. An external watcher can still react to disk changes.

From a second terminal with the same XDG state directory use `eidolon status`, `eidolon rollback`, `eidolon recover` for interrupted transactions and `eidolon history` for recent trial results. Draft undo affects private files. `eidolon undo PATH` restores a backup. A detached writer enforces the trial deadline after the controller exits. A conflicting file stays untouched and blocks further saves until resolved. Trial history keeps the latest 30 outcomes. Ordinary interrupted saves need explicit recovery. If it dies too, a subsequent ordinary invocation attempts matching trial recovery. Keep the journal and adjacent backups if a conflict is reported. Verify the session before manual reload. Lost storage and external side effects can prevent full recovery.

## Language server and local editors

Use `./install.sh lsp` for the editor-only variant, or `python -m pip install '.[tui,lsp]'` in a dedicated venv for both interfaces. Other clients can launch `eidolon lsp --stdio` in a Hyprland configuration folder. The server reads confined sources, combines unsaved buffers, debounces diagnostics and proposes versioned edits. Changes never trigger compositor startup, trial or application. Set `eidolon.severity` to `error`, `warning` (default) or `info` and `eidolon.disabledCategories` to a list such as `["Keybind"]`.

- **Neovim 0.11+**. With the executable on PATH, run `:luafile /path/to/Eidolon/editors/eidolon.lua` before opening a configuration. Check `:checkhealth vim.lsp`, then try `K`, `:EidolonPreview`, `:EidolonCompare` or `:EidolonCoverage`. The example reports the temporary PNG URI.
- **VS Code and Code-OSS**. From the checkout run `npm ci --ignore-scripts --prefix editors/vscode`. Start `code --user-data-dir "$(mktemp -d)" --extensions-dir "$(mktemp -d)" --extensionDevelopmentPath="$PWD/editors/vscode" "$lab"` or substitute `code-oss`. Open a trusted folder containing hyprland.conf or hyprland.lua. Set `eidolon.executable` in the test profile if needed and reload. Test completion and hover, then search the command palette for Eidolon. The interactive workspace opens the on-disk file. Editor preview uses unsaved text. No publishing or personal editor installation is necessary.

Clients target .conf and .lua files under a discovered Hyprland root. Prefer opening just that folder. Definitions and references use the static graph. Rename requires one resolved Hyprlang variable declaration and all affected buffers open. The server returns local PNG URIs for `eidolon.preview` and `eidolon.compare`, retaining up to six render directories for the server lifetime. `eidolon.coverage` returns record counts. Each command takes the open file URI as its sole argument.

## Traditional CLI

The traditional subcommands below work without Textual or tomlkit. Use `eidolon --help` for the full command list, `check -v` for individual findings or `check --json` for scripts. Checks exit with status 1 when errors are found.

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

```bash
eidolon coverage ~/.config/hypr/hyprland.lua --live
eidolon coverage ~/.config/hypr/hyprland.conf --details
eidolon coverage PATH --json
eidolon analyze PATH --root ROOT --json
```

When PATH is omitted, analysis, check, preview, coverage and edit search the XDG Hyprland directory. If both default roots exist, a unique Linux inotify watch on a candidate by the active instance can disambiguate them. Without that evidence specify PATH or `--root FILE`. For custom paths and symlinked layouts, specify the root explicitly if automatic discovery cannot reach the file.

Coverage counts records encountered in source order. This includes variables, repeated inclusions, expanded registrations and unsupported statements. Generated monitor summaries and inactive Hyprlang branches are excluded. A module table used as data contributes its uses, without counting every exported scalar as a separate option. Parsed counts records without reported syntax failures, with source resolution separate. Recognized counts known declaration shapes. Editable counts direct visual literals accepted by the edit guard. Visual and runtime candidates describe potential support, while --live reports actual comparable values. Registrations can have unknown callback effects. Static means resolved within the supported model. Checked counts concrete tests, including rejected values. Partial includes command lookup, monitor, shortcut and rule checks that cover only part of a declaration. Unknown means no applicable validation was established. Individual unknown findings can differ from the unknown record count. A skipped loop or function can produce an unknowable number of additional declarations. Runtime evaluation is disabled.

`--live` uses read-only IPC to compare effective shortcut multisets by submap, modifier mask, key and release flag. It also compares compatible scalar options. Actions, other flags, defaults, plugin effects and runtime edits can differ. Use `analyze --json` for effective locations, byte spans, dependencies, schema provenance, graph and findings. Its output may contain private configuration values.

### Language references

The legacy scanner supports nested and inline categories, assignments, quoted commas, escaped and doubled hashes, repeated directives, scoped rules, device blocks, monitorv2, shortcuts, submaps, reassignment, simple two-operand expressions, conditional pragmas, relative paths, tilde and ordered globs. Only selected path and user environment variables are expanded. Unexpected syntax remains visible. The noerror pragma is recorded without hiding independent diagnostics. Includes and module calls are bounded by depth, visit count and total bytes. Mixed-language and unsupported references remain unresolved.

Lua uses Tree-sitter with a bounded static interpreter. It follows simple scopes, aliases, literals, arithmetic, concatenation, conditions, numeric loops, ipairs, table updates, helper closures, returned tables and functions. Module lookup includes local `?.lua`, `?/init.lua` and statically known package.path entries within allowed configuration trees. Local dofile is analyzed statically. Loadfile records a reference only. Calls to commands, IO, imports of native code, live APIs and dynamic callbacks are never run. Registration of a callback can be known while its behavior remains unknown. Limits include 512 loop iterations, 16 nested helper calls, 60,000 evaluation steps and an 8 MiB tracked data budget. These bounds are safeguards for a syntax analyzer, not a sandbox for running Lua. There is no arbitrary Lua execution mode.

Metadata combines installed stubs and `hyprctl -j descriptions` for the running version. Offline reference data includes [Hyprland 0.54.0 option definitions](https://github.com/hyprwm/Hyprland/blob/v0.54.0/src/config/ConfigDescriptions.hpp) for legacy files and a 0.57.2 snapshot of Lua types, public API signatures and numeric bounds. The latter excludes current setting values. Legacy files keep the legacy reference when analyzed on the newer session. Review [Hyprland's legacy syntax](https://wiki.hypr.land/0.54.0/configuring/binds/), [Lua bindings](https://wiki.hypr.land/configuring/core/binds/) and [module loader](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/config/lua/ConfigManager.cpp). Hyprland metadata is covered by the [included BSD notice](eidolon/schema/LICENSE-Hyprland.txt).

Semantic review tracks effective values and dependencies, override and unbind state, generated shortcuts, source ordering and unresolved edits. Unknown behavior warrants checking the raw diff. Validation covers known types and bounds, common rule shapes, curves, monitor geometry, display safety, shortcuts and executable lookup. Plugins, arbitrary expressions, full rule evaluation and release-specific APIs remain partial. See [implementation status](IMPLEMENTATION_STATUS.md).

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

`--before` compares two configurations. `--compare` alone uses a sample baseline. `--output review.png` writes the comparison, `review-before.png`, `review-after.png` and a self-contained `review.html`. A single preview produces one PNG. Without an output path the command removes temporary files after display. Request retention with `--output`, `--open`, viewer mode or `keep_images`. Opened files without an explicit path are kept in the XDG preview cache. Edit sessions remove temporary images and HTML on exit unless `keep_images` is enabled. Use the viewer's Save links to retain individual images or the comparison. Choose unused output names.

| Backend or status | Meaning |
| --- | --- |
| `auto` | Try the private compositor. Explain failures and rerender both states using simulation if necessary. |
| `nested` | Require **COMPOSITOR RENDERED** output from a separate Hyprland process. Fail closed if isolation or capture fails. |
| `simulated` | **SIMULATED** Pillow approximation including multiple display positions and scales. Legacy `isolated` retains its old simulation behavior with a notice. |
| **PARTIAL** | Some changes have no representation in this scene. The report lists omissions. |
| **UNAVAILABLE** | No supported static effect, invalid geometry, no visible difference or an unavailable required backend. |
| **LIVE CAPTURE** | Only `eidolon screenshot OUTPUT.png` explicitly asks grim to capture the current desktop. Keep these files private. |

### Private compositor setup

Build after installation with the commands below. The packaged C source builds independently of the checkout or Python environment. The normal route uses the system's wlroots 0.20 pkg-config module.

```bash
eidolon setup native --check
eidolon setup native
eidolon doctor --gpu
eidolon doctor --preview
eidolon preview tests/fixtures/desktop.conf --backend nested --output sample.png
```

The build checks a C compiler (`CC` or cc, gcc, clang), pkg-config, wayland-scanner, stable xdg-shell XML, Wayland server, Pixman, libdrm, EGL, GLESv2 and wlroots. It generates the protocol header, compiles against the selected headers and checks ABI and eager symbol resolution before selecting the result. Other wlroots ABIs are unsupported. Use `--rebuild` to force compilation. Managed versions live under `${XDG_DATA_HOME:-$HOME/.local/share}/eidolon/native`.

On Arch x86_64 without system wlroots development files, use

```bash
eidolon setup native --arch-bundle --check
eidolon setup native --arch-bundle
eidolon setup native --arch-bundle --rebuild
```

Only explicit bundle setup uses the [Arch Linux Archive](https://archive.archlinux.org/packages/). Pinned packages are wlroots0.20 0.20.2-1 and libliftoff 0.5.0-1. [arch.py](eidolon/arch.py) pins SHA-256 and the corresponding signing fingerprints. Each extraction requires successful gpgv verification with the local pacman keyring and bsdtar. Both library licenses accompany private builds. Only these two libraries are bundled. Other compatible system libraries remain necessary, including libdisplay-info.so.3 for this pin. Use a [matching system build](https://archlinux.org/packages/extra/x86_64/wlroots0.20/) on hosts with newer ABIs. A failed download or checksum is a build failure. For a corrupt cache remove only the named cached archive and signature before retrying. No system library or global loader configuration changes.

The sandbox needs system Hyprland, hyprctl, grim, bubblewrap, GLES2 and DMA-BUF support, and system Python 3 with GTK 3, PyGObject, GtkLayerShell, Cairo and Pillow. The Arch packages detected here include `python-gobject`, `python-cairo`, `python-pillow` and `gtk-layer-shell`. The normal user must already have permission to use a render node and unprivileged namespaces.

`doctor --gpu` tests up to eight render nodes. Selection uses verified DRM character-device identity, sysfs, access, active compositor file descriptors and boot GPU information. Every genuine capture verifies real rendering. A comparison reuses the same selected node after rechecking access. For a specific node use `eidolon preview PATH --gpu /dev/dri/renderD129 --backend nested` or set `preview.gpu` to an available canonical node. This example is illustrative. The host never uses a primary card for display control. Devices are selected by capability, without vendor-specific guarantees. The current native backend has no verified software-only path.

Each one-shot state runs in a fresh bubblewrap mount, PID and network namespace. A small Wayland host supplies up to three surfaces and DMA-BUF feedback. Hyprland connects only to that host. Eidolon exposes the GPU render node, system libraries, fonts and read-only device metadata. It supplies private home, temporary and runtime directories. No host Wayland socket, D-Bus session, input devices, DRM card nodes, user profiles or startup scripts are mounted. The supervisor verifies socket peer credentials, checks the virtual output and configuration, waits for three mapped windows and runs grim against the child display. Static captures also wait for stable placement and focus. Animation capture starts as soon as the windows map. Timeouts terminate the dedicated process group. The PID namespace contains descendants. A render node still shares GPU resources and drivers with the system.

Only bounded visual literals from an explicit registry are serialized into new Lua. The sample clients receive synthetic data and an optional decoded local wallpaper. No source configuration, user Lua, executable directives, plugins or real application sessions are loaded. Choose a PNG, JPEG or WebP wallpaper up to 16 megapixels.

### Virtual displays and frame sequences

`eidolon preview PATH --monitor DP-1 --output selected.png` crops a combined layout to an enabled output. Omit the selector for the entire arrangement. Add `--before OLD` for comparison. The private host maps enabled outputs in source order to WAYLAND-1 through WAYLAND-3. Host connector names never enter generated Lua. Use `--backend nested` to require a real capture. Auto mode labels its fallback.

`eidolon preview PATH --frames NEW_DIRECTORY --before OLD` requests eight half-resolution PNG samples of the Files window opening for each version. Filenames include elapsed capture time. One private output up to 3 MP is required. Supported opening, fade, border and movement leaves can use simple bezier curves and selected styles. There is no continuous encoder, simulated recording or host-desktop fallback. Use a fresh directory without `--output` or `--monitor`. The Arch test used three virtual displays and a separate single-output animation capture.

### Coverage and limits

- The scene supports inner and outer gaps, border width and colors including gradients, rounding and rounding power, opacity, shadows, blur, inactive dimming and selected dwindle and master options. A fullscreen opacity change uses the Files window fullscreen. The terminal has a translucent background so blur is visible. The supported Hyprlang rule subset accepts exact titles, for example `windowrule = match:title Files, rounding 24`. Targets are Workspace, Terminal and Files. Effects are rounding or border_size.
- Nested rendering requests up to three virtual Wayland outputs. Mixed modes, scale and rotation must negotiate exactly. Multi-output capture uses a logical-pixel layout, up to 10 MP total physical, 12 MP logical and 7.5 MP including empty space. Nonintegral logical dimensions or failed placement require simulation. Mirroring is not implemented. Automatic modes use the active size if known or 1600×900, and automatic scale uses 1. Preview limits are 3840 per side, 5.2 million physical pixels, 8.5 million logical pixels and scales from 0.5 to 4. Nested windows need at least 640×360 logical pixels. A compositor may negotiate a different mode, in which case capture is rejected.
- A rendered mode says nothing about physical support. Check the independently reported monitor modes. A static screenshot cannot show refresh rate, timing, animations, input behavior or startup effects. Disabled effects, inactive layouts, unsupported rules and dynamic expressions can limit a comparison. A preview demonstrates the selected sample scene, not an exact replica of a shell, panel or personal workspace.

### Viewer and terminal

`--open` uses `xdg-open`. The HTML comparison works offline without a server. Left and right select individual states, Space toggles side by side and slider, S selects the slider, F toggles fullscreen, 0 fits the images and 1:1 restores original pixels. Drag the divider, drag the image to pan, and use the wheel or + and − to zoom. Escape exits fullscreen or closes the tab where allowed. The viewer cannot change a draft.

Kitty uses `kitten icat` after a terminal and protocol check. Wide terminals show the comparison, while narrower terminals stack individual images. Edit sessions remove their own image IDs. SSH, multiplexers, pipes, missing utilities and unsupported terminals use text and file paths. Set `display = "text"` to suppress inline images.

### Troubleshooting

`doctor` checks installed tools and read-only session information. `doctor --preview` also attempts one isolated screenshot. If the probe fails, check bubblewrap user namespace support, `eidolon doctor --gpu`, the system Python bindings and the native host build. Do not grant access to DRM card devices or the active desktop socket. Use `--backend simulated` when the required isolation or GPU access is unavailable.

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
debounce_ms = 130 # live save debounce, 50 to 2000
live_window = true # show GTK on startup of a live workspace
gpu = "" # automatic render-node selection
backend = "auto"
display = "auto" # auto, inline, viewer or text
comparison = "slider" # slider, side, before or after
open_image = false
auto_preview = true
keep_images = false
timeout = 15
wallpaper = ""

[ui]
theme = "tokyo-night" # Midnight, also native, light or mono
color = "auto" # auto, truecolor, 256, ansi, mono
root = ""
startup = "home" # home, check, composer
confirm_exit = false
mascot = true
animations = true
group = true
detail = "compact" # compact or detailed
show_acknowledged = false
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
ruff check .
mypy eidolon
python -m coverage run --branch --source=eidolon -m pytest -q
python -m coverage report
python -m build
python tools/verify-install.py
python tools/benchmark.py
python tools/measure.py
# Optional real GPU tests on a prepared Arch x86_64 machine
python tools/verify-install.py --arch-bundle
python tools/verify-previews.py
python tools/verify-live.py --repeat 50 --window
```

The optional Textual session lives in `eidolon/tui`. Install just the UI with `python -m pip install -e '.[tui]'` in a virtual environment. Hyprland parsing lives in `eidolon/adapters/hyprland`. File transactions are in `eidolon/storage.py`, AI providers in `eidolon/ai.py`, CLI flows in `eidolon/core.py` and `eidolon/cli.py`, and image generation in `eidolon/scene.py` and `eidolon/preview.py`.

## Privacy and limits

Normal use works offline without an API key. Desktop queries use read-only JSON commands. Preview reloads target only the verified private child socket. An explicitly armed trial can also reload its verified original compositor during application and recovery. The static analyzer does not execute configuration code. AI calls require explicit enablement. Live desktop screenshots require the explicit screenshot command. Eidolon reduces risk and reports uncertainty. Review proposed settings before applying them.

## License

MIT. See [LICENSE](LICENSE).
