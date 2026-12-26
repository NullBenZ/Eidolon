# How Eidolon works

Start at [cli.py](eidolon/cli.py). The console script in [pyproject.toml](pyproject.toml) calls `eidolon.cli:main`. Running `python -m eidolon.cli` enters the same function. It scopes the SIGTERM handler to the call, then `run` asks `arguments` to parse the selected command. Help needs only the standard library. Each command imports its own dependencies.

## Follow one request

| Invocation | Execution path |
| --- | --- |
| `eidolon` | On a compatible terminal, start the optional Textual app. Otherwise print help. `Shell.on_mount` shows the home screen and starts `session.discover` on a worker. `Shell.discovered` handles the configured startup action. |
| `eidolon check PATH` | `cli.analyze → analysis.analyze → loader.load_config → schema.attach → checks.run_checks → comparator.compact`. JSON serializes the records directly. Text output groups diagnostics and calls the Rich reporter. An error finding returns status 1. |
| `eidolon edit PATH` | `core.handle_edit → run_editor → review`. Load the original and an overlay, compare effects and show the review choices. Approval goes through `core.commit → storage.replace`. |
| `eidolon watch PATH` | Start the same app with `launch_watch`. `Eidolon.execute → LiveShell.live_command → Workspace → open_live → Live.run`. Saving a draft causes analysis. Applying the reviewed revision goes through `Workspace.commit → storage.replace_many`. |
| `eidolon preview PATH` | `cli.preview_command → preview.display → generate`. Select nested capture or simulation, report omitted effects, optionally produce a comparison and present the result. |
| `eidolon undo PATH` | `core.handle_undo → storage.undo`. Restore an unused backup and preserve the displaced contents in a pre-undo backup. |
| TUI `/recover` | `LiveShell.recovery` asks for RESTORE on an interrupted save. For a trial, it delegates to the trial state machine. `storage.recover → _recover` checks the reviewed record and restores eligible files. |
| `eidolon try PATH` | `trial.interactive → Draft → trial.start`. The detached writer handles the files and deadline. The terminal displays the countdown and accepts a decision. |
| `eidolon status`, `history`, `rollback`, `recover` | `trial.recover` distinguishes the two journal formats. An explicit rollback ends a pending trial. Recovery retries interrupted writes and inactive trials. |
| `eidolon lsp --stdio` | `lsp.serve → language.analyze → Loader.load → Analysis`. This path skips ordinary startup recovery. |

## What belongs to a snapshot

```mermaid
flowchart LR
  input[Root and optional overlays] --> load[Loader.visit]
  load --> conf[Hyprlang scan and Parser.parse]
  load --> lua[Tree-sitter and bounded Evaluator]
  lua --> api[Lua registration mapping]
  api --> add[Parser.add]
  conf --> add
  add --> include[Loader.include]
  include --> load
  add --> graph[HyprlandConfig]
  graph --> schema[schema.attach]
  schema --> checks[run_checks]
  graph --> compare[compare_configs]
  checks --> report[Analysis and Diagnostics]
  report --> fixes[Literal edit proposals]
```

1. With no path, `capabilities.root` looks under the XDG Hyprland directory. If both roots exist, an inotify hint from the identified compositor can disambiguate them. Otherwise selection fails explicitly.
2. The [loader](eidolon/adapters/hyprland/loader.py) tracks include edges, canonical paths and content hashes. Overlays supply bytes for canonical targets while relative references keep their original context. Each analysis owns its parser. Include callbacks and Lua state are released after the traversal.
3. Hyprlang scanning and bounded static interpretation of a Tree-sitter Lua tree feed the same directive records. Source locations and unresolved expressions survive for review. Configuration code never runs. The schema combines bundled metadata with applicable local observations. Unchecked behavior stays unknown.
4. Checks produce findings. The CLI, TUI draft and workspace share `comparator.review_changes`. The shared [Analysis](eidolon/analysis.py) snapshot computes its diagnostic index and coverage on demand. New revisions get new analyses. Executable lookups last one check pass. File identities and reviewed bytes are checked again on writes.
5. Pydantic validates settings and provider replies. Internal directives, findings and reports are dataclasses. Consumers of Python internals should use attributes in place of Pydantic methods such as `model_dump()`. The check JSON still includes directive-specific fields.

## Which process owns what

- The terminal owns input, the transcript and approval. The editor works on temporary bytes. [Workspace](eidolon/workspace.py) owns the draft directory, canonical file map, revision and bounded edit history. A stale revision cannot approve a newer draft.
- [Live](eidolon/live.py) owns a worker, wakeup pipe, frame directory and optional scene and viewer. It waits on file events and child streams, coalesces bursts, skips identical visual states and checks revision and bytes before publishing. A failed draft keeps the previous frame. Refresh can rebuild an exited scene.
- Simulation uses Pillow. [Nested capture](eidolon/nested.py) accepts one to three enabled virtual outputs. Bubblewrap gives the private Wayland host, Hyprland and synthetic clients separate PID and network namespaces, a private runtime and one validated render node. Physical control nodes and the desktop socket stay outside. Only generated visual settings enter the scene. The supervisor checks peer credentials, captures with grim and sends a bounded frame with child identity. GTK and Kitty presentation run outside the sandbox.
- [Storage](eidolon/storage.py) serializes participating writers with a nonblocking directory lock. Stages live beside their targets. A multi-file save syncs backups and a private journal before renames. Recovery checks device, inode and hashes, preserves unrelated changes and keeps unresolved records. Each rename is atomic. Other applications can observe intermediate revisions and can still race the final filesystem checks.

### Private rendering

```mermaid
flowchart TB
  parent[Preview process] -->|generated visual Lua and sample assets| bw[Bubblewrap]
  subgraph Private namespaces
    bw --> sup[_sandbox.py]
    sup --> host[host.c wlroots parent]
    sup --> child[Hyprland]
    child -->|parent Wayland socket| host
    sup -->|verified IPC socket| child
    gtk[_clients.py GTK samples] -->|child Wayland socket| child
    grim[grim] -->|child Wayland socket| child
  end
  sup -->|PNG or framed samples| parent
```

Each private surface has its own size and commit and destroy listeners. Loss of a surface ends the host. SIGTERM stops the event loop so the timer, signal source, clients, display, renderer and DRM descriptor can be released. The supervisor validates each negotiated mode, scale, transform and origin. A single output keeps physical resolution. Multiple outputs share a logical-pixel canvas. `--monitor` crops that canvas. `--frames` requests eight length-prefixed PNGs with elapsed times from a separate one-output scene.

## Temporary application

**eidolon try PATH** uses `trial.interactive`, `editor_bytes` and `Draft`. The TUI passes the same pair of analyses to `trial.start`. The whole graph must pass a conservative positive list because reload may replay unchanged commands. Private pipes carry the reviewed bytes. A detached unprivileged Python process runs `trial.worker` as the sole temporary writer. Only its parent can complete the initial two-way readiness handshake.

```mermaid
stateDiagram-v2
  [*] --> Prepared: all stages and backups synced
  Prepared --> Applying: ready acknowledged and controller arms
  Applying --> Pending: rename each file and check reload
  Pending --> Confirmed: matching ID before deadline
  Applying --> Restoring: error or restart
  Pending --> Restoring: timeout or rollback or watchdog loss
  Restoring --> Conflict: identity or bytes differ
  Conflict --> Restoring: manual recovery retry
  Restoring --> Restored: matching targets only
  Confirmed --> [*]
  Restored --> [*]
```

`storage.replace_many` locks the state directory, verifies all backups, journals and syncs each replacement. Renames are atomic individually. Other readers can observe mixed revisions. The watchdog releases the lock while waiting on CLOCK_BOOTTIME. It uses a boot ID and process start time to detect stale process identities. History keeps 30 results. Ordinary multi-file saves retain their earlier list-shaped interruption journal.

**eidolon rollback** calls `trial.recover` → `finish` → `storage._recover`. A rollback requires a matching staged inode, content and metadata plus a verified backup. An already restored file requires no write. Conflicts keep the journal. Confirmation checks the ID, live deadline and graph. Reload requires the original socket, process identity and peer. If IPC disappears, inspect history and reload manually after checking the session. The watchdog exits when the trial ends. When storage or the entire user session disappears, recovery depends on intact durable data and a later invocation. Inspect with status and retry with recover.

## Editor session

**eidolon lsp** calls `lsp.serve`. pygls handles JSON-RPC, initialization, document sync, position negotiation, cancellation and shutdown on stdio. Immutable copies of open buffers feed `language.analyze` within the selected workspace. A 75 ms delay coalesces edits. Two analysis threads work off the protocol loop. Only the current task publishes versioned diagnostics. Editor edits are proposals in versioned WorkspaceEdit records. Explicit preview requests use one capture worker and private temporary files. A newer edit cancels stale rendering. Shutdown cancels work and releases the preview directory. The server never invokes application, undo or trial recovery.

See the [reading order](LEARNING_MAP.md) and [measurements and limits](IMPLEMENTATION_STATUS.md).
