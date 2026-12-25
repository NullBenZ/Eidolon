# Phase 8.5 engineering status

This audit began at `9495bfc`. The supplied 328-test baseline describes a different tree. The figures here compare the actual checkout with its updated code on one Arch desktop. See the [measurements, distributions and dependency audit](docs/phase-8.5.md), [architecture](ARCHITECTURE.md) and [learning order](LEARNING_MAP.md).

| Measure | Starting tree | Phase 8.5 |
| --- | ---: | ---: |
| Python modules / physical lines | 54 / 12,644 | 54 / 12,755 |
| C / Python test lines | 78 / 3,785 | 144 / 4,309 |
| Core direct / transitive dependencies on Python 3.14 | 5 / 7 | 5 / 7 |
| Installed package bytes, including bytecode | 1,286,841 | 1,299,062 |
| Package bytes without bytecode | 528,337 | 532,444 |
| CLI help / JSON check / text check | 356 / 433 / 437 ms | 92 / 169 / 208 ms |
| Interactive TUI ready | 580 ms | 537 ms |
| Warm Lua / Hyprlang analysis | 1.70 / 1.54 ms | 1.35 / 1.09 ms |
| 17-file desktop analysis | 51.18 ms | 40.47 ms |
| 1,000 bindings / 10,000 variables | 102 / 248 ms | 28 / 100 ms |
| Cold simulation / peak RSS | 1,007 ms / 116 MiB | 703 ms / 97 MiB |
| Native cold / warm PNG, legacy binary | 2,163 / 287 ms | 2,113 / 284 ms |
| Tests passing | 295 | 339 |
| Estimated statement / branch coverage | 77.25% / 60.40% | 78.41% / 61.14% |

Times are medians. Package size counts files under the installed `eidolon/` directory, excluding dependencies and distribution metadata. The two preview targets were met. Startup, coverage and the exploratory source size target remain open. Deferred imports, slotted records, fewer repeated lookups and bounded image work account for the largest gains. Maintaining readable command routing, explicit cleanup and conflict checks took more source. Replacing argparse or Textual solely to reduce startup, weakening capture stabilization or skipping conflict reads would be poor tradeoffs.

## Integration evidence and limits

- The active root was `~/.config/hypr/hyprland.lua`. The real graph contained 17 files, 406 settings and 426 compact findings. Baseline and updated check JSON and exit status agreed for this graph and two fixtures. The content and symlink fingerprints under `~/.config/hypr` matched before and after. All write, failure and recovery exercises used temporary files.
- Genuine nested tests used only `renderD128` and an existing private wlroots 0.20 host. Nine screenshot pairs, persistent updates, GTK paint, loss of the owned scene followed by refresh, and Textual Pilot appearance adjustment and undo worked. A separate Kitty session accepted a thumbnail and scoped deletion. No physical scanout was measured.
- The installed legacy host predates the revised `host.c`. Development headers for wlroots 0.20 were unavailable offline. Seven controlled cases with a real Wayland event loop and mocked wlroots and device calls passed GCC warnings as errors, ASan, UBSan and leak detection. This leaves the production build, real renderer teardown and the reported 456-byte leak unverified.
- This checkout has single-output native rendering and disables animation in generated scenes. It has no native multi-output capture, animation recorder, language server, timed trial or watchdog. No such features were added. `undo` and `/recover` handle backup restoration and interrupted writes.
- The source and installed wheel suites each passed 339 tests. Ruff, dependency checks, wheel and sdist builds, minimal installer repeats, standard, dev and independent AI and TUI installations passed offline. Mypy and coverage.py were unavailable. The separate coverage estimates use CPython monitoring. No AI provider or external service was contacted.

---

# Historical Phase 4 and 4.5 implementation status

The live workspace, visual controls and multi-file review run in the optional Textual app. Phase 3.6 was already committed at `ac4b48d`. Direct CLI commands and one-shot previews are still available. See the [walkthrough and captures](README.md#live-workspace).

## How a save reaches the screen

1. `workspace.py` uses the original loader to locate the graph. Each canonical target gets one temporary file, an original byte snapshot, an inode identity and a revision. The loader still visits original paths and substitutes bytes by canonical path. Static Lua modules and relative includes keep their original search rules.
2. `live.py` waits in `select` on Linux directory watches, a control pipe, the viewer and the sandbox. Inotify events for draft filenames survive rename-based saves. A burst becomes one rescan after 130 ms of quiet. Editor scratch files are ignored. If inotify cannot start, the fallback checks at 750 ms intervals. The worker reparses the bounded graph with session schema and monitor data. This keeps variables and includes consistent without an incremental parser.
3. A normalized visual snapshot includes output geometry, allowlisted values and supported rules. Equal snapshots reuse the frame. Syntax, unresolved visual expressions and invalid values keep the prior image. Nonvisual findings remain available. The single capture worker checks the revision and saved bytes again before publishing. Pending changes coalesce instead of building a queue of screenshots.
4. `nested.LiveScene` reuses the wlroots host and bubblewrap launch. Only restricted Lua generated by `visual.py` enters the read-only scene mount. The child has its own home, runtime, PID and network namespaces, a render node and three synthetic clients. No user configuration or host display socket is mounted. The supervisor in `_sandbox.py` checks both Wayland and IPC peer credentials against the spawned PID. It sends a fixed reload request on that exact verified socket. This handles removed options and whole visual snapshots with one request. It checks configuration errors, placement and focus, then runs grim on the private output. A length-prefixed PNG and timing metadata return over stdout. PID descriptors expose child exits while idle. Render failures can retry twice with backoff. Output geometry changes can start a new group.
5. `_live_viewer.py` runs in system Python with GTK 3. It receives status and frame notices through a pipe and displays private PNGs. No network service or polling capture loop is needed. The TUI, watcher and viewer remain separate so terminal editors can own the terminal while the other two continue.
6. `tui/appearance.py` and `tui/editor.py` use existing menus, TextArea and literal byte spans. A 120 ms key burst delay groups slider events. The workspace rechecks effective values before accepting a control edit. Saved changes use bounded draft history, up to 50 batches with a 32 MiB eviction threshold. The buffer, draft and applied file have separate lifetimes.
7. `storage.replace_many` locks the journal directory, stages all files, writes synced backups and revalidates the reviewed graph. The journal records target and backup paths, old and new hashes, and staged device/inode pairs. Recovery can identify a completed rename even if interrupted immediately afterward. Only matching writes are restored. Other changes remain unresolved for inspection. Different files can briefly hold different revisions. Readers and other applications do not participate in Eidolon's lock.

## Live measurements

Arch Linux, Python 3.14.10, Hyprland 0.57.2, Aquamarine 0.16.0, private wlroots 0.20.2, bubblewrap 0.13.1 and grim 1.5.0. Tests used one render node and one 1280×800 virtual output. The baseline one-shot median was 2.35 s across four individual renders, including approximately 0.95 s to initialize Hyprland, 1.04 s to populate and settle the clients and 0.14 s for grim. Keeping these processes alive removes both startup steps on ordinary saves. The nine separate 1920×1200 cold comparison tests passed with a median of 5.61 s for two captures.

The measured live run took 2.19 s to publish its first PNG, or 2.23 s including fixture analysis. It produced 64 frames with one child signature and PID. The following 60 timed visual saves include 50 repeated gap adjustments. The burst and history operations are excluded from the latency sample. Times use monotonic clocks in milliseconds. Percentiles are from individual observations, so do not add the columns.

| Stage | Median | p95 |
| --- | ---: | ---: |
| Start of file write to notification | 0.14 | 0.21 |
| Debounce | 130.44 | 130.72 |
| Parse and attach schema | 2.32 | 4.09 |
| Validation, grouping and coverage | 1.10 | 2.01 |
| Effective visual snapshot | 0.34 | 0.57 |
| Verified reload request | 2.07 | 2.75 |
| Stabilization and checks | 73.62 | 78.02 |
| Grim capture and encoding | 100.19 | 107.27 |
| Notification to PNG publication | 316.27 | 324.57 |
| Publication through GTK paint | 53.32 | 69.67 |
| File write through GTK paint | 369.64 | 388.51 |

GTK paint is a frame-clock callback. Physical display scanout was not measured. The live process group, viewer and measurement driver accumulated four 10 ms CPU ticks in five idle seconds. Summed RSS was about 687 MiB before the stress loop and 665 MiB afterward. Shared pages are counted more than once. No owned process remained after shutdown. These measurements establish behavior on this machine only.

The 17-file desktop graph was analyzed read-only. With schema and monitor data supplied, the median was 51.65 ms over 15 runs, including 41.63 ms parsing. The earlier baseline median was 58.6 ms over five samples. Including fresh IPC and discovery cost 138.6 ms at baseline. Full analysis remains practical. CLI help took 377 ms before and 374 ms after. PTY startup to the home prompt took 570 ms before and 591 ms after, with 64.2 and 65.0 MiB RSS respectively and no CPU ticks in either three-second idle sample.

## Verification and limits

The pre-change suite passed 272 tests. The new suite passes 295 tests. Tests exercise edits, aliases, overlays, coalesced saves, stale capture rejection, invalid drafts, failed starts, fallback, cancellation, source formatting, draft history, conflicts, interrupted transactions and Textual navigation. The host PTY test used a temporary root, Vim, a live nested scene, diff, discard and exit. SIGTERM exited with status 143. Read-only checksums of desktop files, active compositor instances and physical output geometry matched before and after.

Run `python tools/verify-live.py --window --repeat 50` for the synthetic GPU journey and save-to-PNG latency. It checks actual pixel differences, retains the last valid frame during a visual error, skips an unrelated binding edit, coalesces rapid saves and restores both test files using backups. The [video](docs/live-drafts.mp4) plays twelve of the captured frames at a fixed rate.

Production source under `eidolon/` grew from 10,504 to 12,795 physical lines, counting Python, C and HTML and excluding schema data, tests, documentation, build output and vendored code. Most of the increase implements the workspace and watcher, GTK display, Textual editor and visual controls. The rest covers child IPC, recoverable writes, settings and command integration. No new package dependency was added.

The original single-file workflow still uses one draft. Live editing supports multiple graph files, but does not create new original files. Missing includes may need a manual refresh after creation. Source controls deliberately refuse ambiguous expressions. The viewer displays static frames and cannot demonstrate animation timing, every layout effect, or fullscreen opacity in the tiled scene. Only one nested output is supported. Saved buffers trigger preview updates. There is no crash-persistent draft archive. A hard kill can leave private session or staging files. The recovery journal covers interrupted application only. Automatic timed rollback, LSP, new adapters and AUR publication remain future work.

## Phase 3.6 interactive terminal

The optional Textual app supports keyboard navigation, slash completion, a bounded transcript and composer, file and diagnostic inspection, local corrections, editor suspension, one-file draft review, isolated previews, settings, optional provider requests and backup recovery. Traditional subcommands keep the existing CLI. Minimal installation does not require the UI dependencies.

- `tui/shell.py` owns layout, input, scrolling, terminal suspension and a serialized background worker. `tui/commands.py` supplies the menu and help registry. `tui/app.py` connects selections to operations.
- `tui/session.py` uses the existing loader, schema, checks, comparator, coverage, proposals and preview backend. `core.commit` is the shared save and dependency verification path. The storage layer also checks the selected backup against reviewed bytes.
- `diagnostics.py` groups compact engine findings without changing JSON results. The observed Lua graph had 23 shortcut warnings, including 10 workspace shortcuts from shared origins, 9 media or brightness shortcuts and 4 other shortcuts. No finding was removed from the count.
- `tui/preferences.py` edits the existing TOML document and keeps acknowledgement hashes in XDG state. AI and preview preferences share the CLI models. The TUI never enables AI automatically.

### Verification and boundaries

The original 235 tests passed on the host before development. The final host run passed all 272 tests, including 37 new ones. Ruff, package builds, pip checks, two minimal installs and a fresh wheel installation with the AI and terminal extras passed. A clean-wheel PTY check verified terminal restoration on Ctrl+D and SIGTERM. The UI suite uses temporary configuration trees, mocked providers, controlled failures and Textual Pilot. A real pseudo-terminal journey on Arch with Hyprland 0.57.2 used a temporary two-file fixture, grouped missing programs, a staged correction, Vim, a genuine isolated before/after comparison, discard, coverage, theme selection and diagnostics. The separate apply, backup and restore tests also use temporary files. [Rendered captures](docs/terminal/) are from Textual with synthetic configuration data.

A PTY measurement from process start through the first home prompt took 0.59 seconds, including terminal emulation. The next three idle seconds used no measurable process CPU time at the resolution of /proc. Filtering the 26-command registry for `cvg` averaged 13 microseconds over 10,000 calls, excluding rendering. These are observations on one host.

The original workflow supports one active draft. A metadata lookup can only explain options present in the attached schema. Natural-language local transformations recognize a small set of numeric visual requests. AI proposals remain limited to allowed Hyprlang visual and monitor literals. External providers were not contacted. Kitty protocol guards and cleanup were tested with mocks. A real Kitty display and additional hardware still need verification. The serialized worker waits for synchronous reads and network timeouts when cancelling. Header detection performs no rendering test and does not cache a successful GPU probe across launches.

## Phase 3 native and analysis evidence

The native route and static frontends have been exercised on one Arch Linux x86_64 host. Coverage measures the records the scanner observed. It cannot count everything a dynamic program might register.

## Compatibility and evidence

| Environment | Status | Evidence and limits |
| --- | --- | --- |
| Arch Linux x86_64 | Tested successfully with the pinned private build | Python 3.14.10, Hyprland 0.57.2, Hyprlang 0.6.8, Aquamarine 0.16.0, Mesa 26.3.1, grim 1.5.0, bubblewrap 0.13.1, Intel Arc 130T family using i915. One isolated output. |
| Arch Linux system-linked host | Not tested here | System wlroots and libliftoff development files were absent. The default build checks pkg-config and the ABI. |
| [EndeavourOS](https://discovery.endeavouros.com/pacman-basic-commands/) and [CachyOS](https://wiki.cachyos.org/configuration/post_install_setup/) | Expected analysis compatibility, untested | Check system packages locally. The pinned bundle accepts only Arch x86_64. |
| [Fedora](https://packages.fedoraproject.org/pkgs/wlroots/wlroots/index.html) | Not tested | Check the actual development module and sandbox policy on the selected release. |
| [Debian](https://packages.debian.org/sid/libdevel/libwlroots-0.20-dev) and [Ubuntu](https://packages.ubuntu.com/stonking/libwlroots-0.20-dev) | Not tested | The linked suites list libwlroots-0.20-dev. This is not evidence for other releases. |
| openSUSE | Not tested | No verified package mapping. Check capabilities locally. |
| [NixOS](https://wiki.nixos.org/wiki/Hyprland) | Native layout unsupported, analysis untested | The compositor sandbox expects a conventional /usr tree. |
| Restricted Linux container | Partial | Static tests and simulation work. Socket permission tests can skip. No nested capture when namespaces or GPU devices are blocked. |

Other GPUs, hybrid laptops, additional CPU architectures and software-only native rendering need real-machine verification. PCI and driver IDs, permissions, session association and actual GLES capture determine selection. Integrated versus dedicated classification cannot be inferred reliably from a vendor ID. No other wlroots ABI is claimed. A replacement host passes compilation and a loader check before selection. Full GPU verification is a separate capture. Reinstalling a Python environment leaves the native directory intact.

## Reproduction

Use the commands in [README](README.md). The source checkout originally needed an editable environment containing a separately compiled host and manually extracted copies of wlroots and libliftoff. The previous extraction tree was absent. The new installer uses pip in a dedicated user environment. Development tools come from the dev extra. The optional HTTP client comes from the ai extra. The private compositor uses the distribution's GTK, Python bindings, fonts, driver stack and utilities. No native library is recovered from the old environment during a clean build.

`python tools/verify-install.py --arch-bundle` tests fresh minimal installs from source, repeated installation, compilation, rebuilding, isolated screenshots, deleting and recreating a disposable environment, native reuse and scoped cleanup. It downloads only Python dependencies and the signed Arch archives required for this route. `python tools/verify-previews.py` checks nine before/after pairs for 1920×1200 dimensions and a nonempty pixel difference. It removes the temporary captures. These checks do not establish pixel equivalence across GPUs or a perceptual quality threshold.

## Configuration results

Analysis on the same machine before and after the changes used read-only files and IPC. The active root was identified by the compositor's inotify watches. Validation columns are specific checks plus partial checks, including failed checks. Times are warm median parse and check times with monitor data supplied, excluding IPC and command startup. Baseline coverage was reconstructed by associating findings with parsed records from the original revision.

| Root | Files | Recognized / observed | Binds | Window rules | Specific + partial | Errors | Warnings | Unknown findings | ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Lua before | 15 | 477 / 504 | 96 | 30 | 285 + 39 | 6 | 3 | 180 | 24.46 |
| Lua after | 17 | 402 / 406 | 174 | 30 | 151 + 192 | 6 | 23 | 60 | 50.94 |
| Legacy before | 11 | 75 / 84 | 21 | 0 | 23 + 19 | 14 | 1 | 42 | 4.88 |
| Legacy after | 11 | 96 / 96 | 28 | 0 | 37 + 56 | 15 | 1 | 3 | 8.68 |

The old Lua count included 188 variable records, including returned data fields. The new count includes 27 variable records. Non-variable records rose from 316 to 379. The current Lua result has 347 statically resolved records. Of 174 registered bindings, 3 were unbound. All 171 effective shortcut identities matched live IPC, including multiplicity. Two additional release shortcuts existed only in IPC. Their origin is unconfirmed. Of 407 live option descriptions, 66 comparable configured scalar values matched.

The 23 warnings identify repeated shortcut groups also present in IPC. Multiple actions may be intentional. The six Lua errors are failed local executable lookups. The 60 unknown findings comprise 42 callbacks, nine live-dependent dispatcher arguments, two event bodies, two gesture callbacks, three file-operation helpers, unordered table traversal and one automatic monitor mode. The coverage command also classifies three unbound shortcuts without applicable validation as unknown records. The legacy root has eight unresolved sources, six failed executable lookups and one mode mismatch. Two one-field unbind directives and an option absent from the reference remain unchecked.

## Open work

- No Lua VM or optional runtime execution is exposed. Hyprland's [Lua configuration manager](https://github.com/hyprwm/Hyprland/blob/v0.57.2/src/config/lua/ConfigManager.cpp) opens standard libraries. The screenshot namespace intentionally contains tools and GPU access. It is unsuitable for executing untrusted scripts. A separately restricted interpreter, syscall policy, resource enforcement and adversarial verification are outstanding.
- Static interpretation does not model arbitrary mutation, metatables, coroutine behavior, multiple returns, unrestricted package loaders, callbacks, arbitrary shell expressions or full control flow. Some stale values can remain possible after indirect dynamic side effects. Limits are conservative. Restricted files and skipped paths appear in diagnostics. The static scanner does not call native Hyprlang handlers.
- Legacy reference metadata comes from the 325 option declarations in the [0.54.0 source](https://github.com/hyprwm/Hyprland/blob/v0.54.0/src/config/ConfigDescriptions.hpp). Current metadata uses 407 Lua stub fields and 158 numerical range or map records from 0.57.2. Additional release snapshots, removal and replacement histories, arbitrary plugin schemas, all dispatcher arguments, advanced monitor modes, rule conflict analysis, exact regular expression semantics and all animation styles are unfinished. Full multi-output nested rendering remains unavailable.
- GPU choice is reused for the two states of a comparison. Access is rechecked. Explicit doctor probes always rerun. There is no persistent GPU result cache. Reverify system-linked builds, distribution-specific dependencies, and actual Kitty graphics on additional systems. The automated terminal tests cover protocol guards and adaptive layout.
