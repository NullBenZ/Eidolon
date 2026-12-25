# How Eidolon works

Start at [cli.py](eidolon/cli.py). The console script in [pyproject.toml](pyproject.toml) calls `eidolon.cli:main`. Running `python -m eidolon.cli` enters the same function. It scopes the SIGTERM handler to the call, then `run` asks `arguments` to parse the selected command. Help needs only the standard library. Each command imports its own dependencies.

## Follow one request

| Invocation | Execution path |
| --- | --- |
| `eidolon` | On a compatible terminal, start the optional Textual app. Otherwise print help. `Shell.on_mount` shows the home screen and starts `session.discover` on a worker. `Shell.discovered` handles the configured startup action. |
| `eidolon check PATH` | `cli.analyze → loader.load_config → schema.attach → checks.run_checks → comparator.compact`. JSON serializes the records directly. Text output groups diagnostics and calls the Rich reporter. An error finding returns status 1. |
| `eidolon edit PATH` | `core.handle_edit → run_editor → review`. Load the original and an overlay, compare effects and show the review choices. Approval goes through `core.commit → storage.replace`. |
| `eidolon watch PATH` | Start the same app with `launch_watch`. `Eidolon.execute → LiveShell.live_command → Workspace → open_live → Live.run`. Saving a draft causes analysis. Applying the reviewed revision goes through `Workspace.commit → storage.replace_many`. |
| `eidolon preview PATH` | `cli.preview_command → preview.display → generate`. Select nested capture or simulation, report omitted effects, optionally produce a comparison and present the result. |
| `eidolon undo PATH` | `core.handle_undo → storage.undo`. Restore an unused backup and preserve the displaced contents in a pre-undo backup. |
| TUI `/recover` | `LiveShell.recovery` shows the journal and requires confirmation and RESTORE. `storage.recover → _recover` checks the reviewed record and restores eligible files. |
| `eidolon try`, `eidolon rollback`, `eidolon lsp` | Absent from this checkout. There is no timed desktop trial, watchdog or language server. Undo and interrupted-write recovery have the narrower roles above. |

## What belongs to a snapshot

1. With no path, `capabilities.root` looks under the XDG Hyprland directory. If both roots exist, an inotify hint from the identified compositor can disambiguate them. Otherwise selection fails explicitly.
2. The [loader](eidolon/adapters/hyprland/loader.py) tracks include edges, canonical paths and content hashes. Overlays supply bytes for canonical targets while relative references keep their original context. Each analysis owns its parser. Include callbacks and Lua state are released after the traversal.
3. Hyprlang scanning and bounded static interpretation of a Tree-sitter Lua tree feed the same directive records. Source locations and unresolved expressions survive for review. Configuration code never runs. The schema combines bundled metadata with applicable local observations. Unchecked behavior stays unknown.
4. Checks produce findings. The CLI, TUI draft and workspace share `comparator.review_changes`. An interactive `Analysis` computes its diagnostic index and coverage on demand. New revisions get new analyses. Executable lookups last one check pass. File identities and reviewed bytes are checked again on writes.
5. Pydantic validates settings and provider replies. Internal directives, findings and reports are dataclasses. Consumers of Python internals should use attributes in place of Pydantic methods such as `model_dump()`. The check JSON still includes directive-specific fields.

## Which process owns what

- The terminal owns input, the transcript and approval. The editor works on temporary bytes. [Workspace](eidolon/workspace.py) owns the draft directory, canonical file map, revision and bounded edit history. A stale revision cannot approve a newer draft.
- [Live](eidolon/live.py) owns a worker, wakeup pipe, frame directory and optional scene and viewer. It waits on file events and child streams, coalesces bursts, skips identical visual states and checks revision and bytes before publishing. A failed draft keeps the previous frame. Refresh can rebuild an exited scene.
- Simulation uses Pillow. [Nested capture](eidolon/nested.py) accepts one enabled virtual output. Bubblewrap gives the private Wayland host, Hyprland and synthetic clients separate PID and network namespaces, a private runtime and one validated render node. Physical control nodes and the desktop socket stay outside. Only generated visual settings enter the scene. The supervisor checks peer credentials, captures with grim and sends a bounded frame with child identity. GTK and Kitty presentation run outside the sandbox.
- [Storage](eidolon/storage.py) serializes participating writers with a nonblocking directory lock. Stages live beside their targets. A multi-file save syncs backups and a private journal before renames. Recovery checks device, inode and hashes, preserves unrelated changes and keeps unresolved records. Each rename is atomic. Other applications can observe intermediate revisions and can still race the final filesystem checks.

See the [reading order](LEARNING_MAP.md) and [measurements and limits](IMPLEMENTATION_STATUS.md).
