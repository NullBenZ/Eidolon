# Reading Eidolon

Trace `eidolon check tests/fixtures/desktop.conf --json` first. Start with `cli.analyze` and `analysis.analyze`, follow one setting into `Loader.visit` and `Parser.add`, then find its result in `run_checks`. Next read `tests/test_reliability.py` beside `storage._publish` and `Workspace.commit`. Finish with the [live preview path](ARCHITECTURE.md#which-process-owns-what).

The rows give a suggested reading order under `eidolon/`. LOC counts physical lines including comments and blanks. For Python, **F/C/D/I** gives function definitions including methods and nested functions, highest Ruff McCabe score, deepest nested control statements and distinct import targets including local imports. A dash marks a different language. See [profiling notes](docs/phase-8.5.md) for measurement limits.

| Order | Path | LOC | F/C/D/I | Responsibility | Start here | Prerequisites |
| ---: | --- | ---: | --- | --- | --- | --- |
| 1 | [`__init__.py`](eidolon/__init__.py) | 6 | 0/0/0/0 | Package version | `__version__` | imports |
| 2 | [`cli.py`](eidolon/cli.py) | 502 | 9/33/5/27 | Choose a command and load its dependencies | `main, run, analyze` | argparse |
| 3 | [`paths.py`](eidolon/paths.py) | 43 | 6/3/2/2 | Choose XDG paths and private sessions | `base, sessions` | Linux permissions |
| 4 | [`settings.py`](eidolon/settings.py) | 88 | 1/3/2/6 | Validate TOML and overrides | `Settings, load_settings` | Pydantic |
| 5 | [`models.py`](eidolon/models.py) | 50 | 0/0/0/2 | Describe diagnostic results | `Finding, Severity` | dataclasses, enums |
| 6 | [`adapters/__init__.py`](eidolon/adapters/__init__.py) | 1 | 0/0/0/0 | Mark adapter namespace | `—` | packages |
| 7 | [`adapters/hyprland/__init__.py`](eidolon/adapters/hyprland/__init__.py) | 13 | 0/0/0/4 | Export the public parser and checks | `parse_config, run_checks` | exports |
| 8 | [`adapters/hyprland/models.py`](eidolon/adapters/hyprland/models.py) | 112 | 2/1/0/1 | Store sources, directives and effective values | `Directive, HyprlandConfig` | slots, inheritance |
| 9 | [`adapters/hyprland/loader.py`](eidolon/adapters/hyprland/loader.py) | 202 | 6/24/4/9 | Resolve includes, overlays and hashes | `load_config, Loader.visit` | paths, graph traversal |
| 10 | [`adapters/hyprland/hyprlang.py`](eidolon/adapters/hyprland/hyprlang.py) | 122 | 5/19/4/5 | Scan comments and evaluate restricted arithmetic | `scan, arithmetic` | tokens, expressions |
| 11 | [`adapters/hyprland/parser.py`](eidolon/adapters/hyprland/parser.py) | 441 | 8/25/5/6 | Track variables, sections and overrides | `Parser.parse, Parser.add` | state machines |
| 12 | [`adapters/hyprland/lua_values.py`](eidolon/adapters/hyprland/lua_values.py) | 163 | 13/7/2/5 | Represent partial Lua values and bound work | `Budget, binary` | recursion, limits |
| 13 | [`adapters/hyprland/lua.py`](eidolon/adapters/hyprland/lua.py) | 561 | 19/31/6/9 | Interpret supported syntax without running Lua | `parse_lua, Evaluator.expression` | Tree-sitter, scope |
| 14 | [`adapters/hyprland/lua_api.py`](eidolon/adapters/hyprland/lua_api.py) | 319 | 6/22/4/3 | Translate recognized Hyprland calls | `registration, config` | tables, dispatch |
| 15 | [`adapters/hyprland/schema.py`](eidolon/adapters/hyprland/schema.py) | 151 | 11/3/2/7 | Merge runtime, stub and bundled metadata | `attach, inherit` | versioning, caching |
| 16 | [`adapters/hyprland/geometry.py`](eidolon/adapters/hyprland/geometry.py) | 63 | 5/3/2/3 | Parse sizes and transforms | `mode, screen` | coordinates |
| 17 | [`adapters/hyprland/monitor_parser.py`](eidolon/adapters/hyprland/monitor_parser.py) | 31 | 2/8/4/3 | Read monitor text and shared mode tokens | `parse_mode, parse_hyprctl_monitors` | regex |
| 18 | [`adapters/hyprland/machine.py`](eidolon/adapters/hyprland/machine.py) | 105 | 4/9/4/6 | Read compositor state and watch hints | `query, watched` | JSON, procfs |
| 19 | [`adapters/hyprland/values.py`](eidolon/adapters/hyprland/values.py) | 184 | 4/31/3/4 | Validate literal values and bounds | `validate, gradient` | ranges |
| 20 | [`adapters/hyprland/rules.py`](eidolon/adapters/hyprland/rules.py) | 448 | 5/21/3/4 | Interpret bindings, actions and rules | `binding, rule` | grammars |
| 21 | [`adapters/hyprland/checks.py`](eidolon/adapters/hyprland/checks.py) | 548 | 10/38/5/15 | Generate findings from a snapshot | `run_checks, check_settings` | sets, PATH |
| 22 | [`adapters/hyprland/comparator.py`](eidolon/adapters/hyprland/comparator.py) | 296 | 13/21/3/6 | Compare effects and isolate new issues | `compare_configs, review_changes` | maps, grouping |
| 23 | [`diagnostics.py`](eidolon/diagnostics.py) | 111 | 7/5/2/3 | Index findings and clean terminal text | `Diagnostics, safe_text` | Unicode |
| 24 | [`coverage.py`](eidolon/coverage.py) | 290 | 3/14/5/12 | Measure recognized configuration constructs | `measure, compare_live` | aggregation |
| 25 | [`report.py`](eidolon/report.py) | 205 | 10/20/4/8 | Render CLI findings and effects | `summary, render_effect_view` | Rich |
| 26 | [`diff.py`](eidolon/diff.py) | 19 | 1/1/0/1 | Produce line differences | `compute_diff` | difflib |
| 27 | [`fixes.py`](eidolon/fixes.py) | 450 | 9/34/4/10 | Locate literal spans and offer safe alternatives | `alternatives, literal_change` | UTF-8 byte offsets |
| 28 | [`storage.py`](eidolon/storage.py) | 406 | 25/14/4/12 | Stage, lock, rename and recover files | `replace_many, _publish, recover` | inodes, fsync |
| 29 | [`core.py`](eidolon/core.py) | 481 | 16/25/5/25 | Drive interactive single-file review | `handle_edit, review, commit` | subprocesses |
| 30 | [`proposals.py`](eidolon/proposals.py) | 87 | 3/8/3/4 | Restrict candidate edits | `allowed, _apply_suggestion_to_content` | allowlists |
| 31 | [`ai.py`](eidolon/ai.py) | 426 | 22/12/3/10 | Redact input and validate provider replies | `get_provider, redact` | HTTP, structured data |
| 32 | [`tui/__init__.py`](eidolon/tui/__init__.py) | 0 | 0/0/0/0 | Keep optional UI import lightweight | `—` | packages |
| 33 | [`tui/session.py`](eidolon/tui/session.py) | 265 | 14/7/3/17 | Review temporary drafts | `Draft, Draft.commit` | object lifetimes |
| 34 | [`workspace.py`](eidolon/workspace.py) | 318 | 18/9/4/14 | Own multi-file drafts and revisions | `sync, adjust, commit` | locking, optimistic checks |
| 35 | [`tui/commands.py`](eidolon/tui/commands.py) | 84 | 2/4/2/0 | Define the command palette and matching | `COMMANDS, fuzzy` | ranking |
| 36 | [`tui/preferences.py`](eidolon/tui/preferences.py) | 123 | 4/11/3/9 | Persist UI settings and acknowledgements | `save, acknowledgements` | TOML, temporary files |
| 37 | [`tui/shell.py`](eidolon/tui/shell.py) | 727 | 36/29/5/23 | Handle terminal input, layout and jobs | `on_mount, handle, start` | Textual, async |
| 38 | [`tui/app.py`](eidolon/tui/app.py) | 1006 | 64/23/3/9 | Connect commands to review menus | `Eidolon.execute` | callbacks |
| 39 | [`tui/editor.py`](eidolon/tui/editor.py) | 179 | 13/5/2/8 | Edit temporary source buffers | `Editor, open_editor` | widget events |
| 40 | [`tui/appearance.py`](eidolon/tui/appearance.py) | 322 | 16/14/3/5 | Adjust visual literals and channels | `Controls.controls, channel` | ranges, color |
| 41 | [`tui/live.py`](eidolon/tui/live.py) | 568 | 32/27/3/15 | Connect live drafts to terminal actions | `open_live, live_apply, recovery` | worker handoff |
| 42 | [`visual.py`](eidolon/visual.py) | 198 | 7/11/3/3 | Generate restricted scene settings | `literal, config, rules` | escaping |
| 43 | [`scene.py`](eidolon/scene.py) | 326 | 10/17/3/5 | Draw the simulated desktop and sample assets | `wallpaper, desktop` | Pillow, alpha |
| 44 | [`preview.py`](eidolon/preview.py) | 528 | 14/27/4/13 | Choose backends and explain omitted effects | `display, generate, comparison` | image geometry |
| 45 | [`viewer.py`](eidolon/viewer.py) | 94 | 7/5/2/8 | Present local images or HTML | `inline, page` | Kitty protocol, escaping |
| 46 | [`viewer.html`](eidolon/viewer.html) | 73 | — | Show a local before and after comparison | `draw, magnify` | DOM, CSP |
| 47 | [`gpu.py`](eidolon/gpu.py) | 116 | 5/6/5/6 | Enumerate and validate render nodes | `discover, validate` | sysfs, device IDs |
| 48 | [`capabilities.py`](eidolon/capabilities.py) | 252 | 8/13/4/17 | Identify active root and available tools | `root, inventory, probe` | procfs, IPC |
| 49 | [`arch.py`](eidolon/arch.py) | 103 | 3/10/5/7 | Fetch and unpack pinned optional build inputs | `fetch, extract` | signatures, archives |
| 50 | [`native.py`](eidolon/native.py) | 233 | 9/8/3/13 | Build and locate a private host | `host, build, verify` | linkers, ABI |
| 51 | [`nested.py`](eidolon/nested.py) | 402 | 15/15/5/16 | Launch isolated capture and read frames | `command, LiveScene.frame` | namespaces, pipes |
| 52 | [`host.c`](eidolon/host.c) | 156 | — | Serve up to three private Wayland surfaces | `main, created, tick, destroy` | C ownership, wlroots |
| 53 | [`_sandbox.py`](eidolon/_sandbox.py) | 235 | 10/30/3/11 | Verify peers and coordinate child capture | `verify, main` | Unix sockets, PIDs |
| 54 | [`_clients.py`](eidolon/_clients.py) | 87 | 3/4/2/8 | Populate the nested desktop | `create, paint` | GTK, Cairo |
| 55 | [`live.py`](eidolon/live.py) | 405 | 16/27/5/15 | Coalesce saves and publish current frames | `Live.run, Live.update` | inotify, select |
| 56 | [`_live_viewer.py`](eidolon/_live_viewer.py) | 116 | 4/8/4/7 | Decode and paint live PNGs | `receive, painted` | GTK event loop |
| 57 | [`analysis.py`](eidolon/analysis.py) | 71 | 6/5/3/11 | Build shared snapshots and lazy indexes | `analyze, Analysis.index` | dataclasses, caching |
| 58 | [`trial.py`](eidolon/trial.py) | 445 | 24/11/3/17 | Arm the independent writer and enforce the deadline | `start, Watchdog.run, finish` | pipes, clocks, inode identity |
| 59 | [`language.py`](eidolon/language.py) | 301 | 6/32/4/8 | Answer questions about unsaved source graphs | `analyze, complete, occurrences` | overlays, byte offsets |
| 60 | [`lsp.py`](eidolon/lsp.py) | 679 | 38/119/4/19 | Serve editor requests over stdio | `serve, span, validate` | JSON-RPC, asyncio, cancellation |

For operating systems and concurrency, follow one rename through `storage._stage`, `live.relevant` and `Live.run`. For local networking and isolation, compare `machine.query` with `_sandbox.verify` and read the mounts in `nested.command`. For C and Wayland, pair each listener registration in `created` with its removal in `destroy`. For performance, compare the work done by `Analysis.__post_init__` and its lazy properties, then inspect shadow drawing in `scene.desktop`.


## Trace a feature across modules

- Follow `tests/test_trial.py::test_timeout_without_controller` from the controller's private pipes to `Watchdog.arm`. Look for the order of backup, journal creation, rename and reload. Compare a killed controller with a killed watchdog.
- Follow `tests/test_lsp.py::test_stdio` from a Unicode buffer to `lsp.span`. Compare UTF-8 byte offsets with editor positions. The Neovim example in [eidolon.lua](editors/eidolon.lua) starts the same server as the [VS Code extension](editors/vscode/extension.js).
- Compare `tools/verify-previews.py` with `tools/verify-live.py`. Trace physical dimensions, logical dimensions and encoded PNG size separately. A draft change can reuse the child. A changed layout requires a new scene.
- For the performance pass, inspect `check_exec_commands` and `schema.attach`. The first cache lasts one check. The second uses offline version information. Live option descriptions and pre-write file checks remain fresh.
